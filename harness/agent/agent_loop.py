"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

from typing import Any, Callable, Mapping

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


def _extract_valid_action(resp: Any) -> dict[str, Any] | None:
    if not isinstance(resp, Mapping):
        return None
    parsed = resp.get("parsed")
    if isinstance(parsed, Mapping):
        atype = str(parsed.get("type") or "").strip()
        if atype in _VALID_ACTION_TYPES:
            return dict(parsed)
    return None


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Thực thi vòng suy luận 1 bước bằng `llm_tools` (tối đa 2 lần gọi khi cần sửa JSON lỗi)."""
    _ = snapshot
    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))
    user_text = str(ctx.get("compressed_prompt") or "")
    send_img = bool(route.get("send_image", False) and not route.get("use_visual_decision", False))
    model = str(route.get("model") or "")
    reasoning_effort = str(route.get("reasoning_effort") or "default")
    max_out = route.get("max_output_tokens")
    temp = route.get("temperature")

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
            return action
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
    return _extract_valid_action(resp2)
