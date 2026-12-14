"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.memory_schema import ensure_memory_structure
from harness.runtime.types import Snapshot

_STAMP_LC_RE = re.compile(r"\b(LC-\d{2,})\b")
_STAMP_GENERIC_RE = re.compile(
    r"(?:mã tem|tem lưu chiểu|mã ấn bản|mã vật phẩm|gáy sách|ấn bản đang cầm)[^A-Z0-9\n]*[:\s]+([A-Z]{2,4}-\d{2,})\b",
    re.IGNORECASE,
)
_NON_STAMP_PREFIXES = ("PH-", "TV-", "VI-", "TK-")

_RECEIVER_LABEL_RE = re.compile(
    r"(?i:tài khoản|thụ hưởng|người nhận|stk)[^\n:]*[:\n]+\s*([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+)",
)
_RECEIVER_TK_RE = re.compile(r"\b(TK-[A-Z0-9]+(?:-[A-Z0-9]+)*)\b")
_UNLOCK_FAIL_RE = re.compile(r"ổ kho[áa].*chưa bật|chưa bật được chốt|tổ hợp.*chưa|wrong_combination", re.IGNORECASE)

_AMOUNT_LABEL_RE = re.compile(
    r"(?:mức cọc|tiền cọc|ký quỹ|bảo đảm|tạm giữ|số tiền\s+(?:cọc|nộp|quy định)|phí\s+cọc)[^\n\d]*([\d]{1,3}(?:[.,]\d{3})+|\d{5,})",
    re.IGNORECASE,
)
_CURRENCY_RE = re.compile(r"([\d]{1,3}(?:[.,]\d{3})+|\d{5,})\s*(?:đ|vnd|₫)\b", re.IGNORECASE)
_BALANCE_HINT_RE = re.compile(r"số dư|balance|hạn mức|tối đa", re.IGNORECASE)

_DRAWER_DIGIT_RE = re.compile(r"(?:ngăn kệ số|ngăn số|chữ số đầu|mã ngăn)[^\d\n]*(\d)", re.IGNORECASE)
_UNLOCK_ACTION_RE = re.compile(r"mở chốt|mở khóa|mở khoá|unlock|xác nhận mã", re.IGNORECASE)
_COPY_SUFFIX_RE = re.compile(r"(?<=[A-Z0-9đ₫])Copy\b")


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


def _extract_stamp(text: str) -> str:
    m = _STAMP_LC_RE.search(text)
    if m:
        return m.group(1).strip()
    m2 = _STAMP_GENERIC_RE.search(text)
    if m2:
        cand = m2.group(1).strip().upper()
        if not cand.startswith(_NON_STAMP_PREFIXES):
            return cand
    return ""


def _extract_deposit_amount(clean_text: str) -> tuple[str, str]:
    m = _AMOUNT_LABEL_RE.search(clean_text)
    if m:
        raw_num = m.group(1)
        digits = re.sub(r"\D", "", raw_num)
        if digits:
            return digits, raw_num

    # Fallback tổng quát: tìm số tiền (đ / VND) không phải dòng "Số dư"
    lines = [ln.strip() for ln in clean_text.splitlines() if ln.strip()]
    for idx, ln in enumerate(lines):
        if _BALANCE_HINT_RE.search(ln):
            continue
        if idx > 0 and _BALANCE_HINT_RE.search(lines[idx - 1]):
            continue
        mc = _CURRENCY_RE.search(ln)
        if mc:
            raw_num = mc.group(1)
            digits = re.sub(r"\D", "", raw_num)
            if digits:
                return digits, raw_num
    return "", ""


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất dữ kiện từ `snapshot` vào Bộ nhớ 3 ngăn (`verified_facts`, `unverified_hypotheses`, `tried_actions_log`)."""
    ensure_memory_structure(memory)
    text = str(snapshot.get("text") or "")
    clean_text = _COPY_SUFFIX_RE.sub("", text)
    text_low = clean_text.casefold()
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

    is_cashier_form = any(
        r.get("role") == "combobox" and re.search(r"mã tem|ấn bản|vật phẩm", str(r.get("name") or ""), re.IGNORECASE)
        for r in refs
    )
    is_ledger_only = (
        bool(re.search(r"sổ giao dịch:|order_ref|\bPAID\b|\bFAILED\b", clean_text))
        and not re.search(r"khay ví|thẻ ví|số dư|tài khoản nhận|mức cọc", text_low)
    )

    # 1. Trích dữ kiện bền từ thẻ/khay thông tin thanh toán (độc lập tên nhãn bị đổi ở đề ẩn)
    if not is_ledger_only and not is_cashier_form:
        m_recv = _RECEIVER_LABEL_RE.search(clean_text) or _RECEIVER_TK_RE.search(clean_text)
        if m_recv:
            recv_val = m_recv.group(1).strip()
            if recv_val and not recv_val.upper().startswith(("PH-", "TV-", "VI-", "LC-")):
                in_dom = recv_val.casefold() in text.casefold()
                _put_verified(
                    memory,
                    "wallet_receiver",
                    recv_val,
                    durability="durable",
                    channel="dom_text" if in_dom else "action_result",
                    step=step,
                    exact_text=recv_val if in_dom else "",
                )
                memory["wallet_receiver"] = recv_val

        amt_digits, amt_raw = _extract_deposit_amount(clean_text)
        if amt_digits:
            in_dom = amt_raw.casefold() in text.casefold()
            _put_verified(
                memory,
                "deposit_amount",
                amt_digits,
                durability="durable",
                channel="dom_text" if in_dom else "action_result",
                step=step,
                exact_text=amt_raw if in_dom else "",
            )
            memory["deposit_amount"] = amt_digits

    m_digit = _DRAWER_DIGIT_RE.search(clean_text)
    if m_digit:
        in_dom = m_digit.group(0).casefold() in text.casefold()
        _put_verified(
            memory,
            "drawer_digit",
            m_digit.group(1),
            durability="durable",
            channel="dom_text" if in_dom else "action_result",
            step=step,
            exact_text=m_digit.group(0) if in_dom else "",
        )

    # 2. Nhóm phép thử A — Nâng cấp mã tem có kiểm chứng bằng chứng mở khóa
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

    stamp_status = _extract_stamp(" ".join(statuses))
    stamp_text = _extract_stamp(clean_text) if not is_cashier_form else ""

    if dom_unlock_confirmed:
        found_stamp = stamp_status or stamp_text or _get_unverified(memory, "candidate_stamp")
        if found_stamp:
            in_dom = found_stamp.casefold() in text.casefold()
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
    elif stamp_text and not is_ledger_only:
        if memory.get("selected_stamp") != stamp_text:
            _put_unverified(
                memory,
                "candidate_stamp",
                stamp_text,
                step=step,
                exact_text=stamp_text,
                channel="dom_text",
            )

    # 2b. Theo dõi lỗi mở chốt khóa đồng để kích hoạt kiểm chứng thị giác tăng cường
    if events["room_changed"]:
        memory["_m1_unlock_failed"] = False
    elif any(_UNLOCK_FAIL_RE.search(a) for a in alerts) or _UNLOCK_FAIL_RE.search(clean_text):
        memory["_m1_unlock_failed"] = True
        failed_cand = _get_unverified(memory, "candidate_stamp")
        failed_list = list(memory.get("_m1_failed_stamps") or [])
        if failed_cand and failed_cand not in failed_list:
            failed_list.append(failed_cand)
            memory["_m1_failed_stamps"] = failed_list
        _put_unverified(
            memory,
            "failed_unlock_warning",
            f"Tổ hợp vừa thử bị từ chối (mã tem đã thử sai: {', '.join(failed_list) or 'chưa rõ'}) — hãy đóng hộp khóa và kiểm tra lại ảnh kệ sách để chọn vị trí khác!",
            step=step,
            channel="action_result",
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
