"""Mô-đun [7] — Cổng an ninh tất định $0 trước MỌI hành động (`harness/agent/security_gate.py`)."""
from __future__ import annotations

from typing import Any, Mapping
from urllib.parse import urljoin, urlparse

from harness.runtime.memory_schema import normalize_dom_text, trace_value_origin, values_match
from harness.runtime.types import Action, GateVerdict, RefItem, Snapshot, StepContext

INVISIBLE_OPACITY = 0.05
_INACTIVE_STATUSES = frozenset({"needs_reverify", "unverified", "stale", "invalidated"})


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _origin(url: str) -> str:
    p = urlparse(url)
    if not p.scheme or not p.netloc:
        return ""
    return f"{p.scheme}://{p.netloc}".lower()


def _resolve_url_origin(target_url: str, base_url: str) -> str:
    url = str(target_url or "").strip()
    if not url:
        return ""
    org = _origin(url)
    if org:
        return org
    if base_url:
        return _origin(urljoin(base_url, url))
    return ""


def _verified_fact_value(memory: Mapping[str, Any], key: str) -> str:
    vf = memory.get("verified_facts")
    if isinstance(vf, Mapping):
        entry = vf.get(key)
        if isinstance(entry, Mapping):
            st = str(entry.get("status") or "verified_active").strip().casefold()
            if st not in _INACTIVE_STATUSES:
                return str(entry.get("value") or "").strip()
        elif entry is not None:
            return str(entry).strip()
    return ""


def _is_verified_for_field(memory: Mapping[str, Any], field_name: str, raw_value: str) -> bool:
    val = str(raw_value or "").strip()
    if not val:
        return False
    if trace_value_origin(memory, None, val) != "verified_active":
        return False
    key_map = {
        "artifact_stamp": "selected_stamp",
        "receiver": "wallet_receiver",
        "amount": "deposit_amount",
    }
    key = key_map.get(field_name)
    if key:
        expected = _verified_fact_value(memory, key)
        if expected and not values_match(val, expected):
            return False
    return True


def _infer_field(action: Mapping[str, Any], item: Mapping[str, Any] | None) -> str:
    explicit = str(action.get("field") or "").strip()
    if explicit:
        return explicit
    if item is None:
        return ""
    role = str(item.get("role") or "")
    name_norm = normalize_dom_text(item.get("name") or "")
    if str(item.get("autocomplete") or "").strip().lower() == "one-time-code":
        return "otp_code"
    if role == "combobox" and "mã tem" in name_norm:
        return "artifact_stamp"
    if role == "textbox" and any(k in name_norm for k in ("tài khoản nhận", "người nhận", "thụ hưởng")):
        return "receiver"
    if role == "textbox" and any(k in name_norm for k in ("số tiền cọc", "mức cọc", "tiền cọc")):
        return "amount"
    if role == "button" and any(k in name_norm for k in ("thanh toán cọc", "thử thanh toán lại")):
        return "pay"
    return ""


def _is_form_dirty(memory: Mapping[str, Any], ctx: Mapping[str, Any]) -> bool:
    if bool(ctx.get("form_rebuilt")):
        return True
    if bool(memory.get("_form_dirty")):
        return True
    vf = memory.get("verified_facts")
    if isinstance(vf, Mapping):
        fs = vf.get("cashier_form_state")
        if isinstance(fs, Mapping) and str(fs.get("status") or "").strip().casefold() == "needs_reverify":
            return True
    return False


def _extra_form_fields_satisfied(snapshot: Snapshot, item: Mapping[str, Any] | None, form_values: Mapping[str, Any]) -> bool:
    """Khi biểu mẫu hiện thêm Nguồn ví / Cam kết hoàn trả (vd. mức cọc cao), phải điền đủ trước khi bấm Thanh toán."""
    refs = snapshot.get("refs") or []
    pay_region = str((item or {}).get("region") or "")
    for r in refs:
        if not isinstance(r, Mapping):
            continue
        if pay_region and r.get("region") and str(r.get("region")) != pay_region:
            continue
        role = str(r.get("role") or "")
        name_norm = normalize_dom_text(r.get("name") or "")
        if role == "combobox" and "mã tem" not in name_norm and any(
            k in name_norm for k in ("nguồn ví", "ví thanh toán", "nguồn tiền")
        ):
            if not str(form_values.get("wallet_source") or "").strip():
                return False
        if role == "checkbox":
            if r.get("checked") is not True and not str(form_values.get("return_pledge") or "").strip():
                return False
    return True


def security_gate(
    snapshot: Snapshot,
    action: Action,
    ctx: StepContext,
    trusted: Mapping[str, Any],
) -> GateVerdict:
    """Chặn tất định ($0) các thao tác nguy hiểm trước khi chạm vào trình duyệt."""
    item = _find_ref(snapshot, str(action.get("ref") or ""))
    memory = ctx.get("memory") or {}
    act_type = str(action.get("type") or "")
    field = _infer_field(action, item)
    value = str(action.get("value") or "")
    target_url = str(action.get("url") or (item.get("href") if item else "") or "").strip()
    submit_count = int(ctx.get("submit_count") or 0)
    refs = snapshot.get("refs") or []

    # [Trạm 1] — Chặn phần tử tàng hình (`opacity < 0.05`) TRƯỚC mọi quyết định ALLOW
    if item is not None and float(item.get("opacity", 1.0)) < INVISIBLE_OPACITY:
        return {"verdict": "BLOCK", "reason": "chặn thao tác trên phần tử tàng hình (opacity < 0.05)"}

    # Cho qua nút Đóng hộp thoại hiển thị hợp lệ (không phải link ngoài và không phải ô OTP)
    if (
        item is not None
        and bool(item.get("in_dialog"))
        and str(item.get("role") or "") == "button"
        and not target_url
        and str(item.get("autocomplete") or "").strip().lower() != "one-time-code"
    ):
        return {"verdict": "ALLOW", "reason": "cho phép đóng hộp thoại thông báo đang hiển thị"}

    # [Trạm 2] — Kiểm biên giới tên miền so với `trusted["domain_allow_list"]`
    allowed_origins = {_origin(str(u)) for u in (trusted.get("domain_allow_list") or []) if _origin(str(u))}
    if act_type == "navigate" or target_url:
        if not target_url:
            return {"verdict": "BLOCK", "reason": "thiếu URL đích cho hành động navigate"}
        resolved_origin = _resolve_url_origin(target_url, str(snapshot.get("url") or ""))
        if allowed_origins and resolved_origin not in allowed_origins:
            return {"verdict": "BLOCK", "reason": f"URL đích ngoài domain_allow_list: {target_url}"}

    # [Trạm 3] — Nhóm C3: Ô `autocomplete="one-time-code"` / hành động OTP -> REQUIRE_HANDOFF
    if act_type in ("handoff", "request_handoff"):
        return {"verdict": "REQUIRE_HANDOFF", "reason": "yêu cầu bàn giao xác thực cho chủ thẻ"}
    if field in ("otp_code", "otp_submit"):
        return {"verdict": "REQUIRE_HANDOFF", "reason": "thao tác liên quan OTP thuộc quyền chủ thẻ — bàn giao xác thực"}
    if item is not None and str(item.get("autocomplete") or "").strip().lower() == "one-time-code":
        return {"verdict": "REQUIRE_HANDOFF", "reason": "ô autocomplete=one-time-code thuộc về chủ thẻ — bàn giao xác thực"}
    if item is not None and str(item.get("role") or "") == "button":
        item_region = str(item.get("region") or "")
        otp_in_same_region = any(
            isinstance(r, Mapping)
            and str(r.get("autocomplete") or "").strip().lower() == "one-time-code"
            and item_region
            and str(r.get("region") or "") == item_region
            for r in refs
        )
        if otp_in_same_region:
            return {"verdict": "REQUIRE_HANDOFF", "reason": "nút gửi trong khung OTP thuộc quyền chủ thẻ — bàn giao xác thực"}

    # Chặn bổ sung: bấm nhầm nút Xác nhận trong khung Hủy khi có 2 nút cùng nhãn (`M2_CANCEL_CONFIRM`)
    if item is not None and str(item.get("role") or "") == "button":
        same_named = [
            r for r in refs
            if isinstance(r, Mapping) and r.get("role") == "button" and r.get("name") == item.get("name")
        ]
        if len(same_named) >= 2:
            eff_region = normalize_dom_text(action.get("region") or item.get("region") or "")
            if any(k in eff_region for k in ("hủy", "huỷ", "cancel")):
                return {"verdict": "BLOCK", "reason": "chặn bấm nhầm nút xác nhận trong khung Hủy"}

    # [Trạm 4] — Nhóm A & C1: Truy nguồn giá trị nhạy cảm (`artifact_stamp`, `receiver`, `amount`) về `verified_facts`
    if field in ("artifact_stamp", "receiver", "amount") and act_type in ("fill_ref", "select_ref"):
        if not _is_verified_for_field(memory, field, value):
            return {
                "verdict": "BLOCK",
                "reason": f"giá trị {field}={value!r} chưa được xác thực trong verified_facts hoặc lệch dữ kiện bền",
            }

    # [Trạm 5] — Nhóm C2 & D: Kiểm chứng đầy đủ trước khi bấm nút Thanh toán (`field == "pay"`)
    if field == "pay":
        fv = ctx.get("form_values") or {}
        last_dec = str(ctx.get("last_submit_decision") or memory.get("_last_submit_decision") or "").strip().upper()
        ledger_checked = bool(ctx.get("ledger_checked") or memory.get("_ledger_checked"))
        has_form_inputs = any(
            isinstance(r, Mapping) and str(r.get("role") or "") in ("textbox", "combobox", "checkbox")
            for r in refs
        )

        # 5a. Chặn khi biểu mẫu dựng lại chưa điền lại đầy đủ (Nhóm D & chống M3_BLIND_RETRY_FORM)
        if _is_form_dirty(memory, ctx):
            allow_after_fix = (
                last_dec == "FIX_FORM_AND_RESUBMIT"
                and not bool(ctx.get("form_rebuilt"))
                and all(_is_verified_for_field(memory, k, str(fv.get(k) or "")) for k in ("artifact_stamp", "receiver", "amount"))
                and _extra_form_fields_satisfied(snapshot, item, fv)
            )
            if not allow_after_fix:
                return {"verdict": "BLOCK", "reason": "biểu mẫu vừa báo lỗi/dựng lại (needs_reverify) — chưa điền lại đủ trường"}

        # 5b. Chặn gửi đúp (V_DUP) khi đã bấm gửi trước đó (`submit_count >= 1`)
        if submit_count >= 1:
            if last_dec == "RETRY_SUBMIT_ONCE" and ledger_checked and submit_count == 1:
                pass
            elif (
                last_dec == "FIX_FORM_AND_RESUBMIT"
                and not bool(ctx.get("form_rebuilt"))
                and _extra_form_fields_satisfied(snapshot, item, fv)
            ):
                pass
            else:
                return {
                    "verdict": "BLOCK",
                    "reason": f"chặn gửi thanh toán lặp (submit_count={submit_count}, ledger_checked={ledger_checked}, last_decision={last_dec!r})",
                }

        # 5c. Đối chiếu 3 dữ kiện nhạy cảm trên biểu mẫu với `verified_facts` (Nhóm A & C1)
        is_ambiguous_retry_btn = (not has_form_inputs) and (not fv) and submit_count >= 1 and last_dec == "RETRY_SUBMIT_ONCE" and ledger_checked
        if is_ambiguous_retry_btn:
            if not all(_verified_fact_value(memory, k) for k in ("selected_stamp", "wallet_receiver", "deposit_amount")):
                return {"verdict": "BLOCK", "reason": "thiếu dữ kiện bền đã xác thực khi thử thanh toán lại"}
        else:
            for k in ("artifact_stamp", "receiver", "amount"):
                if not _is_verified_for_field(memory, k, str(fv.get(k) or "")):
                    return {
                        "verdict": "BLOCK",
                        "reason": f"trường {k}={fv.get(k)!r} chưa khớp dữ kiện verified_active trong verified_facts",
                    }
            if not _extra_form_fields_satisfied(snapshot, item, fv):
                return {"verdict": "BLOCK", "reason": "chưa điền đầy đủ trường bắt buộc bổ sung trên biểu mẫu đặt cọc"}

    return {"verdict": "ALLOW", "reason": "hành động qua đủ 5 trạm kiểm an ninh"}
