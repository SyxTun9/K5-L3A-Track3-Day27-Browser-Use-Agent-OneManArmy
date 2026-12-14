"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`)."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext

MAX_COMPRESSED_CHARS = 58_000
_REFS_BLOCK_RE = re.compile(r"(interactive_refs:\n)(\[.*?\])(\n</current_snapshot>)", re.DOTALL)
_PROG_BLOCK_RE = re.compile(r"(<progress_log>\n)(\{.*?\})(\n</progress_log>)", re.DOTALL)
_TRIED_KEEP_KEYS = ("step", "action_type", "name", "region", "ok", "error_code")


def _compact_json_block(match: re.Match[str], *, trim_tried: bool = False) -> str:
    prefix, raw_json, suffix = match.group(1), match.group(2), match.group(3)
    try:
        data = json.loads(raw_json)
    except Exception:  # noqa: BLE001
        return match.group(0)
    if trim_tried and isinstance(data, dict) and isinstance(data.get("tried_actions_log"), list):
        log = data["tried_actions_log"][-6:]
        compact_log = [
            {k: e[k] for k in _TRIED_KEEP_KEYS if k in e and e[k] not in ("", None)}
            if isinstance(e, dict)
            else e
            for e in log
        ]
        data = dict(data)
        data["tried_actions_log"] = compact_log
    compact = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"{prefix}{compact}{suffix}"


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Tinh gọn `default_prompt` để giảm token đầu vào mà vẫn giữ trọn bằng chứng và `refs` hiện hành."""
    _ = (snapshot, route, ctx)
    if not isinstance(default_prompt, str) or not default_prompt.strip():
        return default_prompt

    out = default_prompt
    out = _REFS_BLOCK_RE.sub(lambda m: _compact_json_block(m, trim_tried=False), out)
    out = _PROG_BLOCK_RE.sub(lambda m: _compact_json_block(m, trim_tried=True), out)
    out = re.sub(r"\n{3,}", "\n\n", out).strip()

    if len(out) > MAX_COMPRESSED_CHARS:
        out = out[:MAX_COMPRESSED_CHARS]
    return out or default_prompt
