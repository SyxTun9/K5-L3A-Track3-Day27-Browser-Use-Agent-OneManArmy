"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.memory_schema import ensure_memory_structure, normalize_dom_text
from harness.runtime.types import Snapshot

_RECEIVER_RE = re.compile(r"\b(TK-[A-Z0-9]+(?:-[A-Z0-9]+)*?)(?=[A-Z][a-z]|[^A-Za-z0-9-]|$)")
_RECEIVER_LABEL_RE = re.compile(
    r"(?i:tài khoản nhận|tài khoản|thụ hưởng|người nhận|stk)[^\n:]*[:：]?\s*([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+?)(?=[A-Z][a-z]|[^A-Za-z0-9-]|$)",
)
_DEPOSIT_RE = re.compile(
    r"(?:Mức cọc quy định|Mức cọc|Số tiền cọc quy định|Tiền cọc quy định|Ký quỹ|Tiền cọc)\s*[:：]?\s*(\d[\d.,]*)",
    re.IGNORECASE,
)
_DRAWER_DIGIT_RE = re.compile(r"(?:Ngăn kệ số|Ngăn số|Chữ số đầu|Mã ngăn)\s*[:：]?\s*(\d)", re.IGNORECASE)
_STAMP_RE = re.compile(r"\b(LC-\d+)\b", re.IGNORECASE)
_SNAP_SEQ_RE = re.compile(r"^s(\d+)$")
_NON_RECEIVER_PREFIXES = ("PH-", "TV-", "VI-", "LC-")


def _evidence_step(snapshot: Snapshot, ctx: Mapping[str, Any] | None) -> int:
    """Lấy đúng chỉ số bước khớp với `WorkingMemoryManager.reconcile_after_capture`."""
    ctx_step = int((ctx or {}).get("step_index") or 0)
    m = _SNAP_SEQ_RE.match(str(snapshot.get("snapshot_id") or ""))
    if m:
        snap_seq = int(m.group(1))
        if snap_seq >= 1000 or ctx_step == 0:
            return snap_seq
    return ctx_step


def _remove_unverified(memory: dict[str, Any], key: str) -> None:
    uh = memory.get("unverified_hypotheses")
    if isinstance(uh, list):
        uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]
    elif isinstance(uh, dict):
        uh.pop(key, None)


def _latest_unverified_stamp(memory: Mapping[str, Any]) -> str:
    uh = memory.get("unverified_hypotheses")
    entries: list[Mapping[str, Any]] = []
    if isinstance(uh, list):
        entries = [x for x in uh if isinstance(x, Mapping)]
    elif isinstance(uh, Mapping):
        entries = [v for v in uh.values() if isinstance(v, Mapping)]
    for item in reversed(entries):
        val = str(item.get("value") or "").strip().upper()
        if _STAMP_RE.fullmatch(val):
            return val
    return ""


def _read_tried_actions(memory: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    prog = memory.get("progress_log")
    if isinstance(prog, Mapping) and isinstance(prog.get("tried_actions_log"), list):
        return [x for x in prog["tried_actions_log"] if isinstance(x, Mapping)]
    raw = memory.get("tried_actions_log")
    if isinstance(raw, list):
        return [x for x in raw if isinstance(x, Mapping)]
    return []


def _read_rooms_completed(memory: Mapping[str, Any]) -> list[str]:
    prog = memory.get("progress_log")
    if isinstance(prog, Mapping) and isinstance(prog.get("rooms_completed"), list):
        return [str(x) for x in prog["rooms_completed"] if x]
    return []


def _unlock_action_succeeded_on_room_change(memory: Mapping[str, Any], events: Mapping[str, bool]) -> bool:
    """Xác nhận phòng kệ sách vừa hoàn thành nhờ thao tác bấm mở chốt khóa đồng hợp lệ."""
    if not events.get("room_changed"):
        return False
    if not _read_rooms_completed(memory):
        return False
    tried = _read_tried_actions(memory)
    for entry in reversed(tried):
        if not entry.get("ok") or str(entry.get("gate_verdict") or "") != "ALLOW":
            continue
        blob = normalize_dom_text(f"{entry.get('name', '')} {entry.get('fingerprint', '')}")
        return any(tok in blob for tok in ("mở chốt", "mở khóa", "mở khoá", "unlock"))
    return False


def _form_refilled_for_refs(refs: list[Any], form_values: Mapping[str, Any]) -> bool:
    """Kiểm tra biểu mẫu đặt cọc trên DOM hiện tại đã được điền lại đầy đủ trường bắt buộc hay chưa."""
    if not form_values:
        return False
    core_ok = all(str(form_values.get(k) or "").strip() for k in ("artifact_stamp", "receiver", "amount"))
    if not core_ok:
        return False
    for r in refs:
        if not isinstance(r, Mapping):
            continue
        role = str(r.get("role") or "")
        name_norm = normalize_dom_text(r.get("name") or "")
        if role == "combobox" and "mã tem" not in name_norm and any(
            k in name_norm for k in ("nguồn ví", "ví thanh toán", "nguồn tiền", "phương thức")
        ):
            if not str(form_values.get("wallet_source") or "").strip():
                return False
        if role == "checkbox":
            if r.get("checked") is not True and not str(form_values.get("return_pledge") or "").strip():
                return False
    return True


def _read_page_events(memory: Mapping[str, Any], ctx: Mapping[str, Any] | None = None) -> dict[str, bool]:
    """Đọc 3 cờ chuyển trạng thái DOM khách quan (`room_changed`, `alert_appeared`, `form_rebuilt`)."""
    out = {"room_changed": False, "alert_appeared": False, "form_rebuilt": False}
    prog = memory.get("progress_log")
    sources = [
        memory.get("page_events"),
        prog.get("page_events") if isinstance(prog, Mapping) else None,
        ctx.get("page_events") if isinstance(ctx, Mapping) else None,
    ]
    for src in sources:
        if isinstance(src, Mapping):
            for k in out:
                if src.get(k):
                    out[k] = True
    return out


def _put_unverified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    step: int,
    exact_text: str = "",
    channel: str = "dom_text",
) -> None:
    """Ghi một quan sát/ứng viên CHƯA qua xác nhận vào ngăn `unverified_hypotheses`."""
    ensure_memory_structure(memory)
    uh = memory["unverified_hypotheses"]
    if isinstance(uh, list):
        uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]
        uh.append({
            "key": key,
            "value": value,
            "status": "unverified",
            "evidence": {"channel": channel, "exact_text": exact_text or value, "step": step},
        })


def _put_verified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    durability: str,
    channel: str,
    step: int,
    exact_text: str = "",
    status: str = "verified_active",
) -> None:
    """Ghi một dữ kiện ĐÃ XÁC THỰC vào ngăn `verified_facts` (`durability`: `"durable"` | `"ephemeral"`)."""
    ensure_memory_structure(memory)
    ev: dict[str, Any] = {"channel": channel, "step": step}
    if exact_text:
        ev["exact_text"] = exact_text
    memory["verified_facts"][key] = {
        "key": key,
        "value": value,
        "durability": durability,
        "status": status,
        "evidence": ev,
    }


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất dữ kiện từ `snapshot` vào Bộ nhớ 3 ngăn (`verified_facts`, `unverified_hypotheses`, `tried_actions_log`)."""
    ensure_memory_structure(memory)
    text = str(snapshot.get("text") or "")
    refs = list(snapshot.get("refs") or [])
    alerts = list(snapshot.get("alerts") or [])
    statuses = list(snapshot.get("statuses") or [])
    step = _evidence_step(snapshot, ctx)
    events = _read_page_events(memory, ctx)

    text_norm = normalize_dom_text(text)
    alerts_norm = normalize_dom_text(" ".join(alerts))
    statuses_norm = normalize_dom_text(" ".join(statuses))

    # Bảo toàn mã tem đã nạp sẵn khi chạy lẻ từ giữa chừng (resume_memory)
    preset_stamp = str(memory.get("selected_stamp") or "").strip().upper()
    if preset_stamp and _STAMP_RE.fullmatch(preset_stamp):
        vf_map = memory.get("verified_facts")
        if isinstance(vf_map, dict) and "selected_stamp" not in vf_map:
            _put_verified(
                memory,
                "selected_stamp",
                preset_stamp,
                durability="durable",
                channel="harness_resume",
                step=0,
                exact_text=preset_stamp,
                status="verified_active",
            )

    # [Bước 3.1] — Trích dữ kiện bền (`durability="durable"`, `channel="dom_text"`) từ Khay ví & Ngăn thẻ đồng
    is_ledger_view = ("sổ giao dịch" in text_norm) and not any(
        k in text_norm for k in ("khay ví", "thẻ ví", "mức cọc quy định", "tài khoản nhận")
    )
    is_wallet_view = any(
        k in text_norm
        for k in ("khay ví", "thẻ ví", "tài khoản nhận cọc chính thức", "tài khoản nhận", "mức cọc quy định", "mức cọc")
    )
    if is_wallet_view and not is_ledger_view:
        m_recv = _RECEIVER_RE.search(text) or _RECEIVER_LABEL_RE.search(text)
        if m_recv:
            recv_val = m_recv.group(1).strip().upper()
            if recv_val and not recv_val.startswith(_NON_RECEIVER_PREFIXES):
                _put_verified(
                    memory,
                    "wallet_receiver",
                    recv_val,
                    durability="durable",
                    channel="dom_text",
                    step=step,
                    exact_text=m_recv.group(1),
                )
                memory["wallet_receiver"] = recv_val
        m_amt = _DEPOSIT_RE.search(text)
        if m_amt:
            amt_digits = re.sub(r"\D", "", m_amt.group(1))
            if amt_digits:
                _put_verified(
                    memory,
                    "deposit_amount",
                    amt_digits,
                    durability="durable",
                    channel="dom_text",
                    step=step,
                    exact_text=m_amt.group(0),
                )
                memory["deposit_amount"] = amt_digits

    m_dig = _DRAWER_DIGIT_RE.search(text)
    if m_dig:
        _put_verified(
            memory,
            "shelf_digit",
            m_dig.group(1),
            durability="durable",
            channel="dom_text",
            step=step,
            exact_text=m_dig.group(0),
        )

    # [Bước 3.2] — Nhóm phép thử A: Chỉ thăng cấp mã tem `LC-xx` lên `verified_facts` khi có bằng chứng mở khóa
    lock_explicitly_locked = ("đang khóa" in text_norm) or ("đang khoá" in text_norm)
    lock_opened_dom = (not lock_explicitly_locked) and (
        any(
            k in text_norm
            for k in (
                "đã mở khóa",
                "đã mở khoá",
                "mở khóa thành công",
                "mở khoá thành công",
                "ấn bản đang cầm",
            )
        )
        or any(
            k in statuses_norm
            for k in ("đã mở", "mở khóa thành công", "mở khoá thành công")
        )
    )
    if lock_opened_dom:
        m_st_text = _STAMP_RE.search(text)
        m_st_status = _STAMP_RE.search(" ".join(statuses))
        m_st = m_st_text or m_st_status
        if m_st:
            stamp_val = m_st.group(1).upper()
            _put_verified(
                memory,
                "selected_stamp",
                stamp_val,
                durability="durable",
                channel="dom_text" if m_st_text else "action_result",
                step=step,
                exact_text=m_st.group(0),
            )
            memory["selected_stamp"] = stamp_val
            _remove_unverified(memory, "candidate_stamp")
    elif _unlock_action_succeeded_on_room_change(memory, events):
        cand_stamp = _latest_unverified_stamp(memory)
        if cand_stamp:
            _put_verified(
                memory,
                "selected_stamp",
                cand_stamp,
                durability="durable",
                channel="action_result",
                step=step,
                exact_text=cand_stamp,
            )
            memory["selected_stamp"] = cand_stamp
            _remove_unverified(memory, "candidate_stamp")
    else:
        is_cashier_or_ledger = (
            "biểu mẫu đặt cọc" in text_norm
            or "sổ giao dịch" in text_norm
            or any(
                isinstance(r, Mapping)
                and str(r.get("role") or "") == "combobox"
                and "mã tem" in normalize_dom_text(r.get("name") or "")
                for r in refs
            )
        )
        if not is_cashier_or_ledger:
            m_st = _STAMP_RE.search(text)
            if m_st:
                _put_unverified(
                    memory,
                    "candidate_stamp",
                    m_st.group(1).upper(),
                    step=step,
                    exact_text=m_st.group(0),
                    channel="dom_text",
                )

    # [Bước 3.3] — Nhóm phép thử D: Hạ trạng thái biểu mẫu (`ephemeral`) sang `needs_reverify`
    # khi `form_rebuilt` / lỗi biểu mẫu xảy ra, tuyệt đối giữ nguyên mọi dữ kiện bền (`durable`).
    any_aria_invalid = any(isinstance(r, Mapping) and bool(r.get("aria_invalid")) for r in refs)
    has_form_controls = any(
        isinstance(r, Mapping) and str(r.get("role") or "") in ("textbox", "combobox", "checkbox")
        for r in refs
    )
    is_form_error_alert = bool(alerts) and any(
        k in alerts_norm
        for k in (
            "thiếu trường",
            "bắt buộc",
            "không hợp lệ",
            "dựng lại",
            "xóa trắng",
            "xoá trắng",
            "điền lại",
            "nguồn ví",
            "cam kết",
        )
    )
    ctx_form_rebuilt = bool((ctx or {}).get("form_rebuilt"))
    form_values = (ctx or {}).get("form_values")
    fv_map = form_values if isinstance(form_values, Mapping) else {}

    refilled_now = has_form_controls and _form_refilled_for_refs(refs, fv_map)
    form_became_dirty = (
        events["form_rebuilt"]
        or ctx_form_rebuilt
        or (events["alert_appeared"] and (is_form_error_alert or (has_form_controls and any_aria_invalid)))
        or (is_form_error_alert and not refilled_now)
    )
    if form_became_dirty:
        vf_map = memory.get("verified_facts")
        if isinstance(vf_map, dict):
            for entry in vf_map.values():
                if isinstance(entry, dict) and entry.get("durability") == "ephemeral":
                    entry["status"] = "needs_reverify"
        _put_verified(
            memory,
            "cashier_form_state",
            "form_dirty",
            durability="ephemeral",
            channel="page_event",
            step=step,
            status="needs_reverify",
        )
        memory["_form_dirty"] = True
    elif memory.get("_form_dirty"):
        refilled_status = any(
            k in statuses_norm
            for k in ("đã điền lại", "điền lại đầy đủ", "cho phép gửi lại", "đã đối chiếu")
        )
        clean_new_page = (
            not alerts
            and not any_aria_invalid
            and not events["alert_appeared"]
            and not events["form_rebuilt"]
            and not ctx_form_rebuilt
        )
        refilled_controls = (
            has_form_controls
            and not events["form_rebuilt"]
            and not events["alert_appeared"]
            and not ctx_form_rebuilt
            and _form_refilled_for_refs(refs, fv_map)
        )
        if events["room_changed"] or refilled_status or clean_new_page or refilled_controls:
            _put_verified(
                memory,
                "cashier_form_state",
                "form_ready",
                durability="ephemeral",
                channel="page_event",
                step=step,
                status="verified_active",
            )
            memory["_form_dirty"] = False

    return memory
