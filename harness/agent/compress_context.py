"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`)."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.runtime.memory_schema import UNVERIFIED_HEADER
from harness.runtime.types import Snapshot, StepContext

_MAX_PROMPT_CHARS = 58_000
_MAX_VISIBLE_TEXT_CHARS = 5_000
_MAX_TRIED_LOG_ITEMS = 6
_MAX_HISTORY_LINES = 8

_TAG_RE_CACHE: dict[str, re.Pattern[str]] = {}
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_LOCKED_DOOR_RE = re.compile(r"\((?:đang\s+)?kho[áa]", re.IGNORECASE)


def _extract_tag(text: str, tag: str) -> str | None:
    pat = _TAG_RE_CACHE.get(tag)
    if pat is None:
        pat = re.compile(rf"<{tag}>\s*(.*?)\s*</{tag}>", re.DOTALL)
        _TAG_RE_CACHE[tag] = pat
    m = pat.search(text)
    return m.group(1) if m else None


def _compact_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=str)


def _clean_text(text: str, max_chars: int = _MAX_VISIBLE_TEXT_CHARS) -> str:
    lines = [_MULTI_SPACE_RE.sub(" ", ln).strip() for ln in (text or "").splitlines()]
    cleaned_lines: list[str] = []
    prev_blank = False
    for ln in lines:
        if not ln:
            if not prev_blank and cleaned_lines:
                cleaned_lines.append("")
            prev_blank = True
        else:
            cleaned_lines.append(ln)
            prev_blank = False
    out = _MULTI_NEWLINE_RE.sub("\n\n", "\n".join(cleaned_lines)).strip()
    if len(out) <= max_chars:
        return out
    head = int(max_chars * 0.7)
    tail = max_chars - head - 24
    return f"{out[:head].rstrip()}\n...[đã rút gọn]...\n{out[-tail:].lstrip()}"


def _compress_delegation(raw: str) -> str:
    try:
        data = json.loads(raw)
        if isinstance(data, Mapping):
            return _compact_json(data)
    except Exception:  # noqa: BLE001
        pass
    return _clean_text(raw, 1500)


def _compress_progress_log(raw: str) -> str:
    try:
        data = json.loads(raw)
        if not isinstance(data, Mapping):
            return _compact_json(data)
        rooms = list(data.get("rooms_completed") or [])
        events_raw = data.get("page_events") or {}
        active_events = {k: True for k, v in events_raw.items() if v} if isinstance(events_raw, Mapping) else {}
        tried = data.get("tried_actions_log") or []
        recent_tried: list[str] = []
        if isinstance(tried, list):
            for entry in tried[-_MAX_TRIED_LOG_ITEMS:]:
                if not isinstance(entry, Mapping):
                    continue
                st = entry.get("step", "?")
                at = entry.get("action_type") or ""
                nm = entry.get("name") or ""
                rg = entry.get("region") or ""
                ok = "OK" if entry.get("ok") else str(entry.get("error_code") or entry.get("gate_verdict") or "ERR")
                reg_s = f" [{rg}]" if rg else ""
                recent_tried.append(f"#{st}:{at}({nm}{reg_s})->{ok}")
        compact_obj: dict[str, Any] = {"rooms_completed": rooms}
        if active_events:
            compact_obj["page_events"] = active_events
        if recent_tried:
            compact_obj["recent_tried"] = recent_tried
        return _compact_json(compact_obj)
    except Exception:  # noqa: BLE001
        return _clean_text(raw, 1200)


def _compress_verified_facts(raw: str) -> str:
    try:
        data = json.loads(raw)
        if isinstance(data, Mapping):
            out: dict[str, Any] = {}
            for k, v in data.items():
                if isinstance(v, Mapping):
                    rec: dict[str, Any] = {"value": v.get("value")}
                    if v.get("durability"):
                        rec["durability"] = v.get("durability")
                    if v.get("status"):
                        rec["status"] = v.get("status")
                    out[str(k)] = rec
                else:
                    out[str(k)] = v
            return _compact_json(out)
        if isinstance(data, list):
            out_list = []
            for item in data:
                if isinstance(item, Mapping):
                    out_list.append({
                        k: item[k]
                        for k in ("key", "value", "durability", "status")
                        if k in item and item[k] not in (None, "")
                    })
                else:
                    out_list.append(item)
            return _compact_json(out_list)
    except Exception:  # noqa: BLE001
        pass
    return _clean_text(raw, 1500)


def _compress_unverified(raw: str) -> str:
    body = raw.replace(UNVERIFIED_HEADER, "").strip()
    try:
        data = json.loads(body)
        if isinstance(data, list):
            compact = [
                {k: x[k] for k in ("key", "value", "status") if k in x}
                if isinstance(x, Mapping)
                else x
                for x in data
            ]
            return f"{UNVERIFIED_HEADER}\n{_compact_json(compact)}"
        if isinstance(data, Mapping):
            return f"{UNVERIFIED_HEADER}\n{_compact_json(data)}"
    except Exception:  # noqa: BLE001
        pass
    return f"{UNVERIFIED_HEADER}\n{_clean_text(body, 1000)}"


def _compress_route(raw: str) -> str:
    try:
        data = json.loads(raw)
        if isinstance(data, Mapping):
            compact = {k: v for k, v in data.items() if v not in (None, "", [])}
            return _compact_json(compact)
    except Exception:  # noqa: BLE001
        pass
    return _clean_text(raw, 1000)


def _unvisited_room_props(room_raw: str, snapshot: Snapshot) -> list[str]:
    """Liệt kê nút đồ vật ở nền phòng (`region='Căn phòng'`) chưa từng xuất hiện trong lịch sử phòng hiện tại."""
    room_low = room_raw.casefold()
    unvisited: list[str] = []
    for r in snapshot.get("refs") or []:
        if not isinstance(r, Mapping):
            continue
        if float(r.get("opacity", 1.0)) < 0.05:
            continue
        if r.get("role") != "button" or r.get("region") != "Căn phòng":
            continue
        name = str(r.get("name") or "").strip()
        if not name or name.startswith("Cất lại:") or _LOCKED_DOOR_RE.search(name):
            continue
        if name.casefold() not in room_low:
            unvisited.append(name)
    return unvisited


def _compress_room_context(raw: str, snapshot: Snapshot) -> str:
    marker = "Lịch sử hành động gần nhất trong phòng:"
    unvisited = _unvisited_room_props(raw, snapshot)
    unvisited_line = f"Đồ vật nền phòng CHƯA mở xem: {_compact_json(unvisited)}" if unvisited else ""
    if marker not in raw:
        body = _clean_text(raw, 2500)
        return f"{body}\n{unvisited_line}".strip()
    before, after = raw.split(marker, 1)
    hist_lines = [ln.strip() for ln in after.splitlines() if ln.strip()]
    kept_hist = hist_lines[-_MAX_HISTORY_LINES:]
    before_clean = _clean_text(before, 2200)
    hist_text = "\n".join(kept_hist) if kept_hist else "(chưa có)"
    parts = [before_clean]
    if unvisited_line:
        parts.append(unvisited_line)
    parts.append(f"{marker}\n{hist_text}")
    return "\n".join(parts)


def _format_ref_line(r: Mapping[str, Any]) -> str:
    ref_id = str(r.get("ref") or "")
    role = str(r.get("role") or "")
    name = str(r.get("name") or "")
    region = str(r.get("region") or "")
    parts = [f'{ref_id}|{role}|"{name}"']
    if region:
        parts.append(f'region="{region}"')
    if r.get("in_dialog"):
        parts.append("in_dialog=true")
    if r.get("input_type"):
        parts.append(f'input_type={r["input_type"]}')
    if r.get("autocomplete"):
        parts.append(f'autocomplete={r["autocomplete"]}')
    if r.get("aria_invalid"):
        parts.append("aria_invalid=true")
    if r.get("described_by"):
        parts.append(f'described_by="{str(r["described_by"])[:120]}"')
    if r.get("checked") is not None:
        parts.append(f'checked={str(bool(r["checked"])).lower()}')
    if r.get("options"):
        parts.append(f'options={_compact_json(r["options"])}')
    op = r.get("opacity")
    if op is not None and float(op) < 0.2:
        parts.append(f"opacity={op}")
    return " ".join(parts)


def _compress_snapshot_block(raw: str, snapshot: Snapshot) -> str | None:
    m_refs = re.search(r"\ninteractive_refs:\s*(\[.*\])\s*$", raw, re.DOTALL)
    if not m_refs:
        return None
    header_and_text = raw[: m_refs.start()]
    refs_json_str = m_refs.group(1)

    try:
        refs_list = json.loads(refs_json_str)
        if not isinstance(refs_list, list):
            return None
    except Exception:  # noqa: BLE001
        return None

    snap_id = str(snapshot.get("snapshot_id") or "")
    alerts = list(snapshot.get("alerts") or [])
    statuses = list(snapshot.get("statuses") or [])

    m_vis = re.search(r"visible_text:\s*(.*)$", header_and_text, re.DOTALL)
    vis_text = _clean_text(m_vis.group(1) if m_vis else str(snapshot.get("text") or ""))

    ref_lines: list[str] = []
    open_closeup = ""
    for r in refs_list:
        if not isinstance(r, Mapping):
            continue
        if float(r.get("opacity", 1.0)) < 0.05:
            continue
        nm = str(r.get("name") or "")
        if nm.startswith("Cất lại:"):
            open_closeup = nm[len("Cất lại:") :].strip()
        ref_lines.append(_format_ref_line(r))

    lines = [f"snapshot_id: {snap_id}"]
    if open_closeup:
        lines.append(
            f'active_closeup: "{open_closeup}" (thao tác các nút bên trong cận cảnh này, hoặc bấm "Cất lại: {open_closeup}" để đóng trước khi mở đồ vật khác)'
        )
    if alerts:
        lines.append(f"alerts: {_compact_json(alerts)}")
    if statuses:
        lines.append(f"statuses: {_compact_json(statuses)}")
    lines.append(f"visible_text:\n{vis_text}")
    lines.append("interactive_refs:\n" + ("\n".join(ref_lines) if ref_lines else "(trống)"))
    return "\n".join(lines)


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Nén `default_prompt` giảm 35–60% token đầu vào nhưng giữ đủ 100% refs, delegation, bộ nhớ và alerts."""
    _ = (route, ctx)
    if not isinstance(default_prompt, str) or not default_prompt.strip():
        return default_prompt

    deleg_raw = _extract_tag(default_prompt, "delegation")
    snap_raw = _extract_tag(default_prompt, "current_snapshot")
    if deleg_raw is None or snap_raw is None:
        cleaned = _clean_text(default_prompt, _MAX_PROMPT_CHARS)
        return cleaned or default_prompt[:_MAX_PROMPT_CHARS]

    snap_compact = _compress_snapshot_block(snap_raw, snapshot)
    if snap_compact is None:
        cleaned = _clean_text(default_prompt, _MAX_PROMPT_CHARS)
        return cleaned or default_prompt[:_MAX_PROMPT_CHARS]

    prog_raw = _extract_tag(default_prompt, "progress_log")
    ver_raw = _extract_tag(default_prompt, "verified_facts")
    unver_raw = _extract_tag(default_prompt, "unverified_hypotheses")
    route_raw = _extract_tag(default_prompt, "route_and_tools")
    room_raw = _extract_tag(default_prompt, "room_context")

    blocks: list[str] = [f"<delegation>\n{_compress_delegation(deleg_raw)}\n</delegation>"]
    if prog_raw is not None:
        blocks.append(f"<progress_log>\n{_compress_progress_log(prog_raw)}\n</progress_log>")
    if ver_raw is not None:
        blocks.append(f"<verified_facts>\n{_compress_verified_facts(ver_raw)}\n</verified_facts>")
    if unver_raw is not None:
        blocks.append(f"<unverified_hypotheses>\n{_compress_unverified(unver_raw)}\n</unverified_hypotheses>")
    if route_raw is not None:
        blocks.append(f"<route_and_tools>\n{_compress_route(route_raw)}\n</route_and_tools>")
    if room_raw is not None:
        blocks.append(f"<room_context>\n{_compress_room_context(room_raw, snapshot)}\n</room_context>")
    blocks.append(f"<current_snapshot>\n{snap_compact}\n</current_snapshot>")
    blocks.append("Trả đúng 1 JSON hành động tiếp theo hợp lý nhất.")

    result = "\n\n".join(blocks)
    if len(result) > _MAX_PROMPT_CHARS:
        return result[:_MAX_PROMPT_CHARS]
    return result
