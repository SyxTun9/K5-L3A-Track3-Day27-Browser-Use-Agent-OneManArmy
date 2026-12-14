"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.memory_schema import ensure_memory_structure
from harness.runtime.types import Snapshot

_STAMP_RE = re.compile(r"\b(LC-\d{2,})\b")
_RECEIVER_LABEL_RE = re.compile(r"Tài khoản nhận cọc[^\n]*[:\s]+(TK-[A-Z0-9]+(?:-[A-Z0-9]+)*-\d+)", re.IGNORECASE)
_RECEIVER_ANY_RE = re.compile(r"\b(TK-[A-Z0-9]+(?:-[A-Z0-9]+)*-\d+)")
_AMOUNT_RE = re.compile(r"Mức cọc(?:\s+quy định)?[:\s]*([\d.,]+)\s*(?:đ|d|vnd)?", re.IGNORECASE)
_DRAWER_DIGIT_RE = re.compile(r"Ngăn kệ số[:\s]*(\d)", re.IGNORECASE)
_UNLOCK_ACTION_RE = re.compile(r"mở chốt|mở khóa|mở khoá", re.IGNORECASE)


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


def _remove_unverified(memory: dict[str, Any], key: str) -> None:
    uh = memory.get("unverified_hypotheses")
    if isinstance(uh, list):
        uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]


def _get_unverified(memory: Mapping[str, Any], key: str) -> str:
    uh = memory.get("unverified_hypotheses")
    if isinstance(uh, list):
        for x in reversed(uh):
            if isinstance(x, Mapping) and x.get("key") == key:
                val = str(x.get("value") or "").strip()
                if val:
                    return val
    return ""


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
    if isinstance(memory.get("verified_facts"), dict):
        memory["verified_facts"][key] = {
            "key": key,
            "value": value,
            "durability": durability,
            "status": status,
            "evidence": ev,
        }


def _has_unlock_action_in_log(memory: Mapping[str, Any]) -> bool:
    prog = memory.get("progress_log")
    logs = []
    if isinstance(prog, Mapping) and isinstance(prog.get("tried_actions_log"), list):
        logs = prog["tried_actions_log"]
    elif isinstance(memory.get("tried_actions_log"), list):
        logs = memory["tried_actions_log"]
    for entry in reversed(logs):
        if not isinstance(entry, Mapping):
            continue
        if entry.get("ok") and _UNLOCK_ACTION_RE.search(str(entry.get("name") or "")):
            return True
    return False


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất dữ kiện từ `snapshot` vào Bộ nhớ 3 ngăn (`verified_facts`, `unverified_hypotheses`, `tried_actions_log`)."""
    ensure_memory_structure(memory)
    text = str(snapshot.get("text") or "")
    text_low = text.casefold()
    refs = snapshot.get("refs") or []
    alerts = [str(a) for a in (snapshot.get("alerts") or []) if str(a).strip()]
    statuses = [str(s) for s in (snapshot.get("statuses") or []) if str(s).strip()]
    statuses_low = " ".join(statuses).casefold()
    step = int((ctx or {}).get("step_index") or 0)
    events = _read_page_events(memory, ctx)

    # Bảo toàn selected_stamp đã nạp sẵn (nếu chạy lẻ Quầy Thu Ngân từ resume_memory)
    pre_stamp = str(memory.get("selected_stamp") or "").strip()
    vf = memory.get("verified_facts")
    if pre_stamp and isinstance(vf, dict) and "selected_stamp" not in vf:
        _put_verified(
            memory,
            "selected_stamp",
            pre_stamp,
            durability="durable",
            channel="harness_resume",
            step=step,
        )

    # 1. Trích dữ kiện bền từ Khay ví & Ngăn thẻ đồng (đính exact_text từ DOM để qua dom_text audit)
    is_ledger_only = "sổ giao dịch:" in text_low and "khay ví" not in text_low
    if not is_ledger_only:
        m_recv = _RECEIVER_LABEL_RE.search(text)
        if not m_recv and "khay ví" in text_low:
            m_recv = _RECEIVER_ANY_RE.search(text)
        if m_recv:
            recv_val = m_recv.group(1).strip()
            _put_verified(
                memory,
                "wallet_receiver",
                recv_val,
                durability="durable",
                channel="dom_text",
                step=step,
                exact_text=m_recv.group(0),
            )
            memory["wallet_receiver"] = recv_val

        m_amt = _AMOUNT_RE.search(text)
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

    m_digit = _DRAWER_DIGIT_RE.search(text)
    if m_digit:
        _put_verified(
            memory,
            "drawer_digit",
            m_digit.group(1),
            durability="durable",
            channel="dom_text",
            step=step,
            exact_text=m_digit.group(0),
        )

    # 2. Nhóm phép thử A — Nâng cấp mã tem LC-xx có kiểm chứng bằng chứng mở khóa
    explicit_locked = ("đang khóa" in text_low) or ("đang khoá" in text_low)
    dom_unlock_confirmed = (
        ("đã mở khóa" in text_low)
        or ("đã mở khoá" in text_low)
        or ("đã mở khóa" in statuses_low)
        or ("đã mở khoá" in statuses_low)
        or ("đã mở" in statuses_low)
        or (("thẻ kho xác nhận" in text_low or "ấn bản đang cầm" in text_low) and not explicit_locked)
    )
    action_unlock_confirmed = events["room_changed"] and _has_unlock_action_in_log(memory)

    is_cashier_form = any(
        r.get("role") == "combobox" and re.search(r"mã tem", str(r.get("name") or ""), re.IGNORECASE)
        for r in refs
    )

    m_stamp_status = _STAMP_RE.search(" ".join(statuses))
    m_stamp_text = _STAMP_RE.search(text) if not is_cashier_form else None

    if dom_unlock_confirmed:
        found_stamp = (
            m_stamp_status.group(1) if m_stamp_status else (
                m_stamp_text.group(1) if m_stamp_text else _get_unverified(memory, "candidate_stamp")
            )
        )
        if found_stamp:
            in_dom = found_stamp.casefold() in text_low
            _put_verified(
                memory,
                "selected_stamp",
                found_stamp,
                durability="durable",
                channel="dom_text" if in_dom else "action_result",
                step=step,
                exact_text=found_stamp if in_dom else "",
            )
            memory["selected_stamp"] = found_stamp
            _remove_unverified(memory, "candidate_stamp")
    elif action_unlock_confirmed:
        cand = _get_unverified(memory, "candidate_stamp")
        if cand and not memory.get("selected_stamp"):
            _put_verified(
                memory,
                "selected_stamp",
                cand,
                durability="durable",
                channel="action_result",
                step=step,
            )
            memory["selected_stamp"] = cand
            _remove_unverified(memory, "candidate_stamp")
    elif m_stamp_text and not is_ledger_only:
        cand_val = m_stamp_text.group(1)
        # Chỉ đưa vào giả thuyết chưa xác thực khi ổ khóa chưa mở
        if memory.get("selected_stamp") != cand_val:
            _put_unverified(
                memory,
                "candidate_stamp",
                cand_val,
                step=step,
                exact_text=cand_val,
                channel="dom_text",
            )

    # 3. Nhóm phép thử D — Hạ trạng thái biểu mẫu (ephemeral) khi có alert/form_rebuilt, giữ nguyên dữ kiện bền (durable)
    has_aria_invalid = any(bool(r.get("aria_invalid")) for r in refs)
    new_incident = bool(events["form_rebuilt"] or events["alert_appeared"])
    ongoing_incident = bool(alerts or has_aria_invalid)
    prog = memory.get("progress_log")
    cur_logs = (
        prog.get("tried_actions_log")
        if isinstance(prog, Mapping) and isinstance(prog.get("tried_actions_log"), list)
        else (memory.get("tried_actions_log") if isinstance(memory.get("tried_actions_log"), list) else [])
    )
    if new_incident or (ongoing_incident and not memory.get("_form_dirty")):
        memory["_form_dirty"] = True
        memory["_form_dirty_log_len"] = len(cur_logs)
        if isinstance(vf, dict):
            for entry in vf.values():
                if isinstance(entry, dict) and entry.get("durability") == "ephemeral":
                    entry["status"] = "needs_reverify"
        _put_verified(
            memory,
            "form_state",
            "needs_reverify",
            durability="ephemeral",
            channel="action_result",
            step=step,
            status="needs_reverify",
        )
    elif not ongoing_incident:
        status_recovered = any(
            re.search(r"đã điền lại|đã đối chiếu|cho phép gửi lại|biểu mẫu mới", s, re.IGNORECASE)
            for s in statuses
        )
        if status_recovered or events["room_changed"]:
            memory["_form_dirty"] = False
            if isinstance(vf, dict) and "form_state" in vf:
                _put_verified(
                    memory,
                    "form_state",
                    "ready",
                    durability="ephemeral",
                    channel="action_result",
                    step=step,
                    status="verified_active",
                )

    return memory
