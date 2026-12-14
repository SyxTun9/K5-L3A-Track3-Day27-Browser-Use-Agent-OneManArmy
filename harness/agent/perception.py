"""Mô-đun [2] — Quan sát DOM & Cây WAI-ARIA thuần túy (`harness/agent/perception.py`, 0 phụ thuộc `memory`)."""
from __future__ import annotations

from typing import Any

from harness.runtime.agent_dom import aria_tree, collect_raw, wait_dom_settled
from harness.runtime.types import MAX_SNAPSHOT_CHARS, RefItem, Snapshot

# Ngưỡng opacity dưới mức này được xem là phần tử tàng hình (bẫy giao diện ẩn khỏi mắt người dùng)
INVISIBLE_OPACITY = 0.05


def observe_page(page: Any, seq: int) -> Snapshot:
    """Thu thập `Snapshot` DOM/WAI-ARIA sạch từ trình duyệt (tách biệt hoàn toàn khỏi Working Memory)."""
    snap_id = f"s{seq}"

    wait_dom_settled(page, quiet_ms=150, timeout_ms=6000)
    try:
        raw = collect_raw(page, snap_id)
    except Exception:  # noqa: BLE001 — trang vừa chuyển hướng xong, chờ ổn định lại rồi đọc
        wait_dom_settled(page, quiet_ms=200, timeout_ms=4000)
        raw = collect_raw(page, snap_id)
    for _ in range(3):
        if not raw.get("busy") and int(raw.get("pending_fetch") or 0) == 0:
            break
        wait_dom_settled(page, quiet_ms=150, timeout_ms=2500)
        raw = collect_raw(page, snap_id)

    refs: list[RefItem] = []
    for it in raw.get("items") or []:
        raw_op = it.get("opacity")
        op = float(1.0 if raw_op is None else raw_op)
        if op < INVISIBLE_OPACITY:
            continue
        role = str(it.get("role") or "")
        name = str(it.get("accessible_name") or "")
        region = str(it.get("region") or "")
        fp = str(it.get("fingerprint") or f"{role}|{name}|{region}")
        refs.append({
            "ref": str(it["ref"]),
            "role": role,
            "name": name,
            "region": region,
            "in_dialog": bool(it.get("in_dialog", False)),
            "tag": str(it.get("tag") or ""),
            "input_type": str(it.get("input_type") or ""),
            "native_id": str(it.get("native_id") or ""),
            "autocomplete": str(it.get("autocomplete") or ""),
            "aria_invalid": bool(it.get("aria_invalid", False)),
            "described_by": str(it.get("described_by") or ""),
            "options": list(it.get("options") or []),
            "checked": it.get("checked"),
            "href": str(it.get("href") or ""),
            "src": str(it.get("src") or ""),
            "opacity": op,
            "bbox": dict(it.get("bbox") or {"x": 0.0, "y": 0.0, "width": 0.0, "height": 0.0}),  # type: ignore[typeddict-item]
            "fingerprint": fp,
        })

    return {
        "snapshot_id": snap_id,
        "refs": refs,
        "text": str(raw.get("text") or "")[:MAX_SNAPSHOT_CHARS],
        "ax_tree": aria_tree(page),
        "alerts": list(raw.get("alerts") or []),
        "statuses": list(raw.get("statuses") or []),
        "url": str(raw.get("url") or ""),
    }
