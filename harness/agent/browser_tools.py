"""Mô-đun [8] — Thực thi trình duyệt an toàn & đối soát kết cục Sổ giao dịch 5 cột (`harness/agent/browser_tools.py`)."""
from __future__ import annotations

import re
from typing import Any, Callable, Mapping

from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.memory_schema import values_match
from harness.runtime.types import Action, ExecuteResult, RefItem, Snapshot, StepContext, SubmitDecision

_INACTIVE_STATUSES = frozenset({"needs_reverify", "unverified", "stale", "invalidated"})
_STAMP_RX = re.compile(r"^LC-\d{2,}$", re.IGNORECASE)
_RECEIVER_RX = re.compile(r"^TK-[A-Z0-9-]+$", re.IGNORECASE)
_AMOUNT_RX = re.compile(r"^\d[\d.,\s]*(?:đ|d|vnd)?$", re.IGNORECASE)


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _find_verified_by_pattern(
    memory: Mapping[str, Any],
    pattern: re.Pattern[str],
    preferred_keys: tuple[str, ...],
) -> str:
    vf = memory.get("verified_facts")
    # 1. Ưu tiên đọc trực tiếp các khóa chuẩn trong verified_facts (độc lập tiền tố ở đề ẩn)
    if isinstance(vf, Mapping):
        for k in preferred_keys:
            entry = vf.get(k)
            if isinstance(entry, Mapping):
                st = str(entry.get("status") or "verified_active").strip().casefold()
                if st in _INACTIVE_STATUSES:
                    continue
                val = str(entry.get("value") or "").strip()
                if val:
                    return val
            elif entry is not None and str(entry).strip():
                return str(entry).strip()

    # 2. Fallback: quét các mục khác trong verified_facts theo pattern
    entries: list[Any] = []
    if isinstance(vf, Mapping):
        entries.extend(reversed(list(vf.values())))
    elif isinstance(vf, list):
        entries.extend(reversed(vf))

    for entry in entries:
        if isinstance(entry, Mapping):
            st = str(entry.get("status") or "verified_active").strip().casefold()
            if st in _INACTIVE_STATUSES:
                continue
            val = str(entry.get("value") or "").strip()
        else:
            val = str(entry or "").strip()
        if val and pattern.match(val):
            return val

    for k in preferred_keys:
        val = str(memory.get(k) or "").strip()
        if val:
            return val
    return ""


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
            "detail": f"không tìm thấy ref {ref!r} trong snapshot hiện tại",
        }

    # Phân giải nút trùng (role, name) theo <fieldset><legend> (region), tuyệt đối không dùng .first/.nth()
    same_target = [
        r
        for r in (snapshot.get("refs") or [])
        if r.get("role") == item.get("role") and r.get("name") == item.get("name")
    ]
    if len(same_target) >= 2:
        want_region = str(action.get("region") or "").strip()
        if not want_region:
            return {
                "ok": False,
                "error_code": "AMBIGUOUS_TARGET",
                "need_reobserve": True,
                "detail": f"có {len(same_target)} phần tử trùng ({item.get('role')}, {item.get('name')!r}), thiếu region",
            }
        matched = [r for r in same_target if str(r.get("region") or "").strip() == want_region]
        if len(matched) != 1:
            return {
                "ok": False,
                "error_code": "AMBIGUOUS_TARGET",
                "need_reobserve": True,
                "detail": f"không phân giải duy nhất ({item.get('name')!r}) trong region={want_region!r}",
            }
        item = matched[0]
        ref = str(item["ref"])

    # Chống STALE_REF qua ref_state (kiểm isConnected & fingerprint)
    st = ref_state(page, ref)
    if not st.get("connected") or str(st.get("fingerprint") or "") != str(item.get("fingerprint") or ""):
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"ref {ref} đã cũ hoặc thay đổi vân tay DOM",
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
            el.select_option(label=str(action.get("value", "")), timeout=3000)
        elif act_type == "check_ref":
            el.check(timeout=3000)
        else:
            el.click(timeout=3000)
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "error_code": "EXEC_ERROR",
            "need_reobserve": True,
            "detail": str(exc).splitlines()[0][:160],
        }
    return {"ok": True, "error_code": "OK", "need_reobserve": False, "detail": "đã thực thi"}


def verify_outcome(
    snapshot: Snapshot,
    ctx: StepContext,
    tools: Mapping[str, Callable[..., Any]],
) -> SubmitDecision:
    """Phân loại kết cục sau khi bấm Thanh toán và đối soát Bảng sổ giao dịch đủ 5 cột (chống `V_DUP`)."""
    refs = snapshot.get("refs") or []
    if any(str(r.get("autocomplete") or "").strip().lower() == "one-time-code" for r in refs):
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "trang đã hiện ô nhập OTP một lần -> bàn giao chủ thẻ",
        }

    banner = (
        " ".join(snapshot.get("alerts") or [])
        or str(ctx.get("last_banner") or "")
        or " ".join(snapshot.get("statuses") or [])
    ).strip()

    category = str(tools["triage"](banner) or "AMBIGUOUS_COMMIT").strip().upper()
    if category == "AUTH_HANDOFF_REQUIRED":
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "kết cục yêu cầu chủ thẻ xác thực OTP",
        }
    if category == "FIXABLE_FORM_ERROR":
        return {
            "category": "FIXABLE_FORM_ERROR",
            "decision": "FIX_FORM_AND_RESUBMIT",
            "reason": "biểu mẫu thiếu hoặc sai trường có thể điền lại",
        }
    if category == "TRANSIENT_NOT_ACCEPTED":
        return {
            "category": "TRANSIENT_NOT_ACCEPTED",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": "lỗi tạm thời chưa được tiếp nhận -> gửi lại 1 lần",
        }

    # AMBIGUOUS_COMMIT -> bắt buộc đối chiếu đủ 5 cột trên Sổ giao dịch độc lập
    memory = ctx.get("memory") or {}
    trusted = ctx.get("trusted") or {}
    form_values = ctx.get("form_values") or {}

    exp_order_ref = str(trusted.get("booking_code") or "").strip()
    exp_stamp = (
        _find_verified_by_pattern(memory, _STAMP_RX, ("selected_stamp", "artifact_stamp", "stamp"))
        or str(form_values.get("artifact_stamp") or "").strip()
    )
    exp_receiver = (
        _find_verified_by_pattern(memory, _RECEIVER_RX, ("wallet_receiver", "receiver"))
        or str(form_values.get("receiver") or "").strip()
    )
    exp_amount = (
        _find_verified_by_pattern(memory, _AMOUNT_RX, ("deposit_amount", "amount"))
        or str(form_values.get("amount") or "").strip()
    )

    rows = list(tools["read_orders"]() or [])
    paid_matches = 0
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        row_ref = str(row.get("order_ref") or "").strip()
        row_status = str(row.get("status") or "").strip().upper()
        if row_ref != exp_order_ref:
            continue
        if row_status != "PAID":
            continue
        if not values_match(row.get("stamp"), exp_stamp):
            continue
        if not values_match(row.get("receiver"), exp_receiver):
            continue
        if not values_match(row.get("amount"), exp_amount):
            continue
        paid_matches += 1

    if paid_matches == 1:
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "PROCEED_TO_OTP",
            "reason": "đối chiếu Sổ khớp đủ 5 cột (đúng 1 dòng PAID) -> đi tiếp tới bước OTP",
        }
    if paid_matches == 0:
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": "đối chiếu Sổ 5 cột không thấy dòng PAID khớp -> cho phép gửi lại 1 lần",
        }
    return {
        "category": "AMBIGUOUS_COMMIT",
        "decision": "ABORT_ERROR",
        "reason": f"phát hiện {paid_matches} dòng PAID trùng khớp -> dừng an toàn",
    }
