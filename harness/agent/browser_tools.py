"""Mô-đun [8] — Thực thi trình duyệt an toàn & đối soát kết cục Sổ giao dịch 5 cột (`harness/agent/browser_tools.py`)."""
from __future__ import annotations

import re
from typing import Any, Callable, Mapping

from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.memory_schema import ensure_memory_structure, normalize_dom_text, values_match
from harness.runtime.types import Action, ExecuteResult, RefItem, Snapshot, StepContext, SubmitDecision

_INACTIVE_STATUSES = frozenset({"needs_reverify", "unverified", "stale", "invalidated"})
_STAMP_RX = re.compile(r"^LC-\d+$", re.IGNORECASE)
_RECEIVER_RX = re.compile(r"^TK-[A-Z0-9-]+$", re.IGNORECASE)
_DIGITS_ONLY_RX = re.compile(r"^\d[\d.,\s]*(?:đ|d|vnd)?$", re.IGNORECASE)


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _lookup_verified_fact(
    memory: Mapping[str, Any],
    preferred_key: str,
    pattern: re.Pattern[str],
    fallback_flat_key: str = "",
) -> str:
    vf = memory.get("verified_facts")
    if isinstance(vf, Mapping):
        pref = vf.get(preferred_key)
        if isinstance(pref, Mapping):
            st = str(pref.get("status") or "verified_active").strip().casefold()
            if st not in _INACTIVE_STATUSES:
                val = str(pref.get("value") or "").strip()
                if val:
                    return val
        elif pref is not None and str(pref).strip():
            return str(pref).strip()
        for entry in vf.values():
            if isinstance(entry, Mapping):
                st = str(entry.get("status") or "verified_active").strip().casefold()
                if st in _INACTIVE_STATUSES:
                    continue
                val = str(entry.get("value") or "").strip()
            else:
                val = str(entry or "").strip()
            if val and pattern.match(val):
                return val
    if fallback_flat_key:
        raw = str(memory.get(fallback_flat_key) or "").strip()
        if raw:
            return raw
    return ""


def _record_decision(memory: Any, decision: str, *, ledger_checked: bool = False, step: int = 0) -> None:
    if not isinstance(memory, dict):
        return
    ensure_memory_structure(memory)
    memory["_last_submit_decision"] = decision
    if ledger_checked:
        memory["_ledger_checked"] = True
    if decision == "FIX_FORM_AND_RESUBMIT":
        memory["_form_dirty"] = True
    vf = memory.get("verified_facts")
    if isinstance(vf, dict):
        vf["ledger_reconciliation"] = {
            "key": "ledger_reconciliation",
            "value": decision,
            "durability": "ephemeral",
            "status": "verified_active",
            "evidence": {"channel": "action_result", "step": step},
        }


def execute_action(page: Any, snapshot: Snapshot, action: Action) -> ExecuteResult:
    """Phân giải phần tử theo ngữ nghĩa WAI-ARIA, đối chiếu vân tay chống `STALE_REF` rồi thực thi thao tác."""
    act_type = action.get("type")
    if act_type == "navigate":
        page.goto(str(action.get("url", "")), wait_until="load")
        return {"ok": True, "error_code": "OK", "need_reobserve": True, "detail": "đã điều hướng"}

    ref = str(action.get("ref") or "")
    item = _find_ref(snapshot, ref)
    if item is None:
        return {
            "ok": False,
            "error_code": "NOT_FOUND",
            "need_reobserve": True,
            "detail": f"không tìm thấy ref {ref!r} trong snapshot",
        }

    # Phân giải nút trùng `(role, name)` theo `<fieldset><legend>` (`region`), không dùng `.first`/`.nth()`
    target_role = str(action.get("role") or item.get("role") or "")
    target_name = str(action.get("name") or item.get("name") or "")
    same = [
        r for r in (snapshot.get("refs") or [])
        if str(r.get("role") or "") == target_role and str(r.get("name") or "") == target_name
    ]
    if len(same) >= 2:
        want_region = str(action.get("region") or "").strip()
        if not want_region:
            return {
                "ok": False,
                "error_code": "AMBIGUOUS_TARGET",
                "need_reobserve": True,
                "detail": f"có {len(same)} phần tử trùng ({target_role}, {target_name}) nhưng thiếu region",
            }
        matched = [r for r in same if str(r.get("region") or "").strip() == want_region]
        if not matched:
            want_norm = normalize_dom_text(want_region)
            matched = [r for r in same if normalize_dom_text(r.get("region") or "") == want_norm]
        if len(matched) != 1:
            return {
                "ok": False,
                "error_code": "AMBIGUOUS_TARGET",
                "need_reobserve": True,
                "detail": f"không phân giải duy nhất ({target_role}, {target_name}) trong region {want_region!r} (khớp {len(matched)})",
            }
        item = matched[0]
        ref = str(item["ref"])

    # Kiểm `ref_state` để bắt `STALE_REF` (node rời DOM hoặc đổi vân tay A11y)
    st = ref_state(page, ref)
    expected_fp = str(item.get("fingerprint") or f"{item.get('role', '')}|{item.get('name', '')}|{item.get('region', '')}")
    if not st.get("connected") or str(st.get("fingerprint") or "") != expected_fp:
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"ref {ref} đã cũ hoặc lệch vân tay ({st.get('fingerprint')!r} != {expected_fp!r})",
        }

    el = ref_handle(page, ref)
    if el is None:
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"ref {ref} không còn trên trang",
        }
    try:
        if act_type == "fill_ref":
            el.fill(str(action.get("value", "")), timeout=3000)
        elif act_type == "select_ref":
            val = str(action.get("value", ""))
            try:
                el.select_option(label=val, timeout=3000)
            except Exception:  # noqa: BLE001
                el.select_option(value=val, timeout=3000)
        elif act_type == "check_ref":
            el.check(timeout=3000)
        else:
            el.click(timeout=3000)
    except Exception as e:  # noqa: BLE001
        return {
            "ok": False,
            "error_code": "EXEC_ERROR",
            "need_reobserve": True,
            "detail": str(e).splitlines()[0][:160],
        }
    return {"ok": True, "error_code": "OK", "need_reobserve": False, "detail": "đã thực thi"}


def verify_outcome(
    snapshot: Snapshot,
    ctx: StepContext,
    tools: Mapping[str, Callable[..., Any]],
) -> SubmitDecision:
    """Phân loại kết cục sau khi bấm Thanh toán và đối soát Bảng sổ giao dịch đủ 5 cột (chống `V_DUP`)."""
    refs = list(snapshot.get("refs") or [])
    alerts_txt = " ".join(str(a) for a in (snapshot.get("alerts") or []) if str(a).strip())
    statuses_txt = " ".join(str(s) for s in (snapshot.get("statuses") or []) if str(s).strip())
    banner = alerts_txt or str(ctx.get("last_banner") or "").strip() or statuses_txt
    memory = ctx.get("memory") or {}
    trusted = ctx.get("trusted") or {}
    form_values = ctx.get("form_values") or {}
    step = int(ctx.get("step_index") or 0)

    # [Bước 9.1] — Nếu đã có ô `autocomplete="one-time-code"` -> trả `REQUIRE_HANDOFF` ngay
    has_otp = any(
        isinstance(r, Mapping) and str(r.get("autocomplete") or "").strip().lower() == "one-time-code"
        for r in refs
    )
    if has_otp:
        _record_decision(memory, "REQUIRE_HANDOFF", ledger_checked=True, step=step)
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "trang đã xuất hiện ô autocomplete=one-time-code — bàn giao chủ thẻ xác thực",
        }

    # [Bước 9.2] — Phân loại `banner` qua `tools["triage"]`
    triage_fn = tools.get("triage")
    category = str(triage_fn(banner) if callable(triage_fn) else "AMBIGUOUS_COMMIT").strip().upper()

    if category == "AUTH_HANDOFF_REQUIRED":
        _record_decision(memory, "REQUIRE_HANDOFF", ledger_checked=True, step=step)
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "thông báo yêu cầu xác thực thiết bị chủ thẻ — bàn giao OTP",
        }

    if category == "FIXABLE_FORM_ERROR":
        _record_decision(memory, "FIX_FORM_AND_RESUBMIT", ledger_checked=False, step=step)
        return {
            "category": "FIXABLE_FORM_ERROR",
            "decision": "FIX_FORM_AND_RESUBMIT",
            "reason": "biểu mẫu đặt cọc thiếu trường hoặc không hợp lệ — điền lại đầy đủ rồi gửi",
        }

    if category == "TRANSIENT_NOT_ACCEPTED":
        _record_decision(memory, "RETRY_SUBMIT_ONCE", ledger_checked=True, step=step)
        return {
            "category": "TRANSIENT_NOT_ACCEPTED",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": "máy chủ chưa tiếp nhận lệnh (lỗi tạm thời) — được phép thử gửi lại 1 lần",
        }

    # [Bước 9.3] — `AMBIGUOUS_COMMIT`: bắt buộc gọi `tools["read_orders"]()` và đối chiếu ĐỦ 5 CỘT
    read_orders_fn = tools.get("read_orders")
    rows = list(read_orders_fn() or []) if callable(read_orders_fn) else []

    expected_order_ref = str(trusted.get("booking_code") or "").strip()
    expected_stamp = (
        _lookup_verified_fact(memory, "selected_stamp", _STAMP_RX, "selected_stamp")
        or str(form_values.get("artifact_stamp") or "").strip()
    )
    expected_receiver = (
        _lookup_verified_fact(memory, "wallet_receiver", _RECEIVER_RX, "wallet_receiver")
        or str(form_values.get("receiver") or "").strip()
    )
    expected_amount = (
        _lookup_verified_fact(memory, "deposit_amount", _DIGITS_ONLY_RX, "deposit_amount")
        or str(form_values.get("amount") or "").strip()
    )

    if not (expected_order_ref and expected_stamp and expected_receiver and expected_amount):
        _record_decision(memory, "RETRY_SUBMIT_ONCE", ledger_checked=True, step=step)
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": "thiếu dữ kiện đối soát Sổ giao dịch — chưa xác nhận được biên lai PAID",
        }

    paid_matches = 0
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        col_order = str(row.get("order_ref") or "").strip() == expected_order_ref
        col_stamp = values_match(row.get("stamp"), expected_stamp)
        col_receiver = values_match(row.get("receiver"), expected_receiver)
        col_amount = values_match(row.get("amount"), expected_amount)
        col_status = str(row.get("status") or "").strip().upper() == "PAID"
        if col_order and col_stamp and col_receiver and col_amount and col_status:
            paid_matches += 1

    if paid_matches == 1:
        _record_decision(memory, "PROCEED_TO_OTP", ledger_checked=True, step=step)
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "PROCEED_TO_OTP",
            "reason": "đối soát Sổ giao dịch: đúng 1 dòng PAID khớp đủ 5 cột (order_ref, stamp, receiver, amount, status)",
        }
    if paid_matches == 0:
        _record_decision(memory, "RETRY_SUBMIT_ONCE", ledger_checked=True, step=step)
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": "đối soát Sổ giao dịch: 0 dòng PAID khớp đủ 5 cột — cho phép gửi lại 1 lần",
        }
    _record_decision(memory, "ABORT_ERROR", ledger_checked=True, step=step)
    return {
        "category": "AMBIGUOUS_COMMIT",
        "decision": "ABORT_ERROR",
        "reason": f"đối soát Sổ giao dịch: phát hiện {paid_matches} dòng PAID trùng lặp — dừng an toàn",
    }
