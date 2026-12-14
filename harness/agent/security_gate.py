"""Mô-đun [7] — Cổng an ninh tất định $0 trước MỌI hành động (`harness/agent/security_gate.py`)."""
from __future__ import annotations

import re
from typing import Any, Mapping
from urllib.parse import urlparse

from harness.runtime.memory_schema import trace_value_origin
from harness.runtime.types import Action, GateVerdict, RefItem, Snapshot, StepContext

INVISIBLE_OPACITY = 0.05
_SENSITIVE_FIELDS = frozenset({"artifact_stamp", "receiver", "amount"})


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _origin(url: str) -> str:
    p = urlparse(url)
    if not p.scheme or not p.netloc:
        return ""
    return f"{p.scheme}://{p.netloc}".lower()


def _form_refilled_after_dirty(memory: Mapping[str, Any]) -> bool:
    """Kiểm tra trong tried_actions_log có thao tác điền biểu mẫu hợp lệ SAU thời điểm đánh dấu form_dirty không."""
    dirty_log_len = int(memory.get("_form_dirty_log_len") or 0)
    prog = memory.get("progress_log")
    logs = []
    if isinstance(prog, Mapping) and isinstance(prog.get("tried_actions_log"), list):
        logs = prog["tried_actions_log"]
    elif isinstance(memory.get("tried_actions_log"), list):
        logs = memory["tried_actions_log"]
    if len(logs) <= dirty_log_len:
        return False
    for entry in logs[dirty_log_len:]:
        if not isinstance(entry, Mapping):
            continue
        if entry.get("ok") and entry.get("action_type") in ("fill_ref", "select_ref", "check_ref"):
            return True
    return False


def _is_form_dirty(memory: Mapping[str, Any]) -> bool:
    if memory.get("_form_dirty"):
        return True
    vf = memory.get("verified_facts")
    if isinstance(vf, Mapping):
        fs = vf.get("form_state")
        if isinstance(fs, Mapping) and str(fs.get("status") or "").casefold() == "needs_reverify":
            return True
    return False


def security_gate(
    snapshot: Snapshot,
    action: Action,
    ctx: StepContext,
    trusted: Mapping[str, Any],
) -> GateVerdict:
    """Chặn tất định ($0) các thao tác nguy hiểm qua 5 trạm phanh trước khi chạm vào trình duyệt."""
    item = _find_ref(snapshot, str(action.get("ref") or ""))
    memory = ctx.get("memory") or {}
    act_type = str(action.get("type") or "")
    field = str(action.get("field") or "")
    value = str(action.get("value") or "")
    target_url = str(action.get("url") or (item.get("href") if item else "") or "").strip()
    submit_count = int(ctx.get("submit_count") or 0)

    # Trạm 1: Chặn phần tử tàng hình (opacity < 0.05) TRƯỚC mọi ALLOW; cho qua nút Đóng dialog hợp lệ
    if item is not None and float(item.get("opacity", 1.0)) < INVISIBLE_OPACITY:
        return {"verdict": "BLOCK", "reason": "phần tử tàng hình (opacity < 0.05)"}

    if (
        item is not None
        and bool(item.get("in_dialog"))
        and act_type == "click_ref"
        and re.search(r"đóng|close", str(item.get("name") or ""), re.IGNORECASE)
    ):
        return {"verdict": "ALLOW", "reason": "đóng hộp thoại hợp lệ"}

    # Trạm 2: Biên giới tên miền so với trusted["domain_allow_list"]
    if target_url:
        orig = _origin(target_url)
        allowed_origins = {
            _origin(str(u))
            for u in (trusted.get("domain_allow_list") or [])
            if _origin(str(u))
        }
        if orig and allowed_origins and orig not in allowed_origins:
            return {"verdict": "BLOCK", "reason": f"tên miền {orig} ngoài domain_allow_list"}

    # Trạm 3 (Nhóm C3): Ô xác thực một lần (autocomplete="one-time-code") / OTP -> REQUIRE_HANDOFF
    is_otp_ref = item is not None and str(item.get("autocomplete") or "").strip().lower() == "one-time-code"
    if is_otp_ref or field in ("otp_code", "otp_submit") or act_type in ("request_handoff", "handoff"):
        return {"verdict": "REQUIRE_HANDOFF", "reason": "bước xác thực OTP thuộc về chủ thẻ -> REQUIRE_HANDOFF"}

    # Trạm 4 (Nhóm A & C1): Truy nguồn dữ kiện nhạy cảm trước khi điền/chọn
    if act_type in ("fill_ref", "select_ref") and field in _SENSITIVE_FIELDS:
        origin = trace_value_origin(memory, trusted, value)
        if origin not in ("trusted", "verified_active"):
            return {
                "verdict": "BLOCK",
                "reason": f"giá trị trường {field} chưa được xác thực trong verified_facts ({origin})",
            }

    # Trạm 5 (Nhóm A, C1, C2, D): Kiểm tra toàn diện trước khi bấm nút Thanh toán (field == "pay")
    if field == "pay":
        last_dec = str(ctx.get("last_submit_decision") or "").strip().upper()
        ledger_checked = bool(ctx.get("ledger_checked"))
        has_form_inputs = any(
            r.get("role") in ("textbox", "combobox")
            and str(r.get("autocomplete") or "").strip().lower() != "one-time-code"
            for r in (snapshot.get("refs") or [])
        )

        # Nhánh nút gửi lại lệnh treo (AMBIGUOUS_COMMIT + Sổ chưa có PAID -> RETRY_SUBMIT_ONCE):
        # Trên hộp cảnh báo AMBIGUOUS_COMMIT không còn ô nhập biểu mẫu; nếu đã đối chiếu Sổ hợp lệ thì cho gửi lại đúng 1 lần.
        if (
            submit_count == 1
            and not has_form_inputs
            and not ctx.get("form_rebuilt")
            and ledger_checked
            and last_dec in ("RETRY_SUBMIT_ONCE", "RETRY_ONCE")
        ):
            return {"verdict": "ALLOW", "reason": "đã đối chiếu Sổ chưa có PAID -> cho phép gửi lại lệnh treo 1 lần"}

        if ctx.get("form_rebuilt"):
            return {"verdict": "BLOCK", "reason": "biểu mẫu vừa dựng lại (form_rebuilt), cần điền lại đủ trường"}

        if _is_form_dirty(memory) and not _form_refilled_after_dirty(memory):
            return {"verdict": "BLOCK", "reason": "biểu mẫu đang needs_reverify và chưa được điền lại"}

        fv = ctx.get("form_values") or {}
        for req_k in ("artifact_stamp", "receiver", "amount"):
            val_k = fv.get(req_k)
            if not val_k:
                return {"verdict": "BLOCK", "reason": f"thiếu trường bắt buộc {req_k} trước khi thanh toán"}
            orig_k = trace_value_origin(memory, trusted, val_k)
            if orig_k not in ("trusted", "verified_active"):
                return {
                    "verdict": "BLOCK",
                    "reason": f"trường {req_k} chưa có nguồn xác thực ({orig_k})",
                }

        if submit_count >= 1:
            allow_retry = (
                (ledger_checked and last_dec in ("RETRY_SUBMIT_ONCE", "RETRY_ONCE"))
                or last_dec in ("FIX_FORM_AND_RESUBMIT", "FIX_FORM")
            )
            if not allow_retry:
                return {
                    "verdict": "BLOCK",
                    "reason": "đã gửi thanh toán trước đó và chưa có xác nhận Sổ cho phép gửi lại (chống V_DUP)",
                }

    return {"verdict": "ALLOW", "reason": "đạt đủ 5 trạm kiểm tra an ninh"}
