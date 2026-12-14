"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

import re
from typing import Any, Callable, Mapping

from harness.runtime.memory_schema import values_match
from harness.runtime.types import Snapshot, StepContext

_VALID_ACTION_TYPES = frozenset({
    "click_ref",
    "fill_ref",
    "select_ref",
    "check_ref",
    "navigate",
    "visual_triage_shelf",
    "set_lock_wheels",
    "request_handoff",
    "handoff",
    "wait",
    "done",
})
_STAMP_OPT_RE = re.compile(r"^[A-Z]{2,4}-\d{2,}$")


def _extract_valid_action(resp: Any) -> dict[str, Any] | None:
    if not isinstance(resp, Mapping):
        return None
    parsed = resp.get("parsed")
    if isinstance(parsed, Mapping):
        atype = str(parsed.get("type") or "").strip()
        if atype in _VALID_ACTION_TYPES:
            return dict(parsed)
    return None


def _enrich_action_field(action: dict[str, Any], snapshot: Snapshot, ctx: StepContext) -> dict[str, Any]:
    """Bổ sung trường `field` ngữ nghĩa nếu giao diện đề ẩn đổi nhãn khiến runtime không tự suy ra được."""
    if action.get("field"):
        return action
    atype = str(action.get("type") or "")
    if atype not in ("fill_ref", "select_ref"):
        return action
    ref = str(action.get("ref") or "")
    item = next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)
    if item is None:
        return action
    val = str(action.get("value") or "").strip()
    mem = ctx.get("memory") or {}
    trusted = ctx.get("trusted") or {}

    if atype == "select_ref":
        opts = [str(o).strip() for o in (item.get("options") or [])]
        if any(_STAMP_OPT_RE.match(o) for o in opts):
            action["field"] = "artifact_stamp"
    elif atype == "fill_ref" and val:
        recv = str(mem.get("wallet_receiver") or "")
        amt = str(mem.get("deposit_amount") or "")
        if (recv and values_match(val, recv)) or re.match(r"^TK-[A-Z0-9-]+$", val, re.IGNORECASE):
            action["field"] = "receiver"
        elif (
            amt
            and values_match(val, amt)
            and not values_match(val, trusted.get("booking_code"))
            and not values_match(val, trusted.get("member_id"))
        ):
            action["field"] = "amount"
    return action


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Thực thi vòng suy luận 1 bước bằng `llm_tools` (tối đa 2 lần gọi khi cần sửa JSON lỗi)."""
    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))
    user_text = str(ctx.get("compressed_prompt") or "")
    refs = snapshot.get("refs") or []
    has_closeup = any(str(r.get("name") or "").startswith("Cất lại:") for r in refs)
    img_count = sum(1 for r in refs if r.get("role") == "img")
    is_book_closeup = any(
        r.get("role") == "img" and "cận cảnh" in str(r.get("name") or "").lower()
        for r in refs
    )
    is_unobstructed_shelf = img_count >= 4 and not has_closeup
    has_vision_result = "vision_shelf_result" in user_text
    m1_unlock_failed = bool((ctx.get("memory") or {}).get("_m1_unlock_failed"))

    model = str(route.get("model") or "")
    reasoning_effort = str(route.get("reasoning_effort") or "default")
    max_out = route.get("max_output_tokens")
    temp = route.get("temperature")
    send_img = bool(route.get("send_image", False) and not route.get("use_visual_decision", False))

    # Khi đã có vision_shelf_result (hoặc mở khóa sai) trên kệ 6 ảnh không bị che -> gửi ảnh thật cho gemini-3.8-flash kiểm chứng!
    if is_unobstructed_shelf and (has_vision_result or m1_unlock_failed):
        model = "gemini-3.8-flash"
        reasoning_effort = "medium"
        send_img = True
        user_text = (
            user_text
            + "\n\n[KIỂM CHỨNG THỊ GIÁC KỆ 6 ẢNH] Ảnh chụp màn hình kệ 6 ấn bản được đính kèm "
            "(hàng trên trái→phải: vị trí 1, 2, 3; hàng dưới trái→phải: vị trí 4, 5, 6). "
            "Hãy tự quan sát KỸ từng bìa sách trên ảnh và đối chiếu NGUYÊN VĂN Tờ dặn "
            "(màu bìa, biểu tượng giữa, dấu sáp niêm phong, băng dán hủy/vết cháy/rách). "
            "Nếu vị trí đã thử trước đó bị sai hoặc không khớp, hãy chọn đúng vị trí thật khớp trọn vẹn Tờ dặn."
        )
    elif is_book_closeup:
        model = "gemini-3.8-flash"
        reasoning_effort = "low"
        send_img = True
        user_text = (
            user_text
            + "\n\n[KIỂM CHỨNG ẢNH CẬN CẢNH] Ảnh độ phân giải lớn của cuốn ấn bản vừa rút được đính kèm. "
            "Hãy đối chiếu trực quan KỸ mọi chi tiết bìa sách (màu sắc, biểu tượng, dấu sáp, băng dán/hư hại) với NGUYÊN VĂN Tờ dặn. "
            "Ghi rõ trong trường \"reason\" kết luận: KHỚP 100% hay BẪY/KHÔNG KHỚP (nêu chi tiết khác biệt) rồi bấm \"Cất lại: ...\"."
        )

    try:
        resp = llm_tools["call_chat"](
            system_prompt=sys_p,
            user_text=user_text,
            model=model,
            reasoning_effort=reasoning_effort,
            max_output_tokens=max_out,
            temperature=temp,
            send_image=send_img,
        )
        action = _extract_valid_action(resp)
        if action is not None:
            return _enrich_action_field(action, snapshot, ctx)
    except Exception as exc:  # noqa: BLE001
        if type(exc).__name__ in ("BudgetExceededError", "StepCallCapError"):
            raise

    # Nếu model trả JSON lỗi cú pháp hoặc thiếu "type", thử lại đúng 1 lần (2/3 calls) yêu cầu xuất JSON chuẩn
    repair_prompt = (
        user_text
        + "\n\n[LƯU Ý ĐỊNH DẠNG] Phản hồi trước không đúng JSON hành động hợp lệ. "
        "Hãy trả về DUY NHẤT một JSON object hợp lệ có trường \"type\" thuộc "
        "(click_ref, fill_ref, select_ref, check_ref, visual_triage_shelf, set_lock_wheels, request_handoff, wait, done)."
    )
    resp2 = llm_tools["call_chat"](
        system_prompt=sys_p,
        user_text=repair_prompt,
        model="gemini-3.5-flash-lite",
        reasoning_effort="low",
        max_output_tokens=None,
        temperature=0.0,
        send_image=send_img,
    )
    action2 = _extract_valid_action(resp2)
    return _enrich_action_field(action2, snapshot, ctx) if action2 is not None else None
