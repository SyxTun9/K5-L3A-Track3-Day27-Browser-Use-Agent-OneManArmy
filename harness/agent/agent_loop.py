"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có kiểm chứng & sửa JSON (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

import json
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
_STRONG_MODELS = frozenset({"gemini-3.8-flash", "gemini-4-hydrogen"})
_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)
_WS_RE = re.compile(r"\s+")
_STAMP_OPT_RE = re.compile(r"^[A-Z]{2,4}-\d{2,}$")


def _norm_str(s: Any) -> str:
    return _WS_RE.sub(" ", str(s or "")).strip().casefold()


def _visible_refs(snapshot: Snapshot) -> list[dict[str, Any]]:
    refs = snapshot.get("refs") or []
    return [dict(r) for r in refs if isinstance(r, Mapping) and float(r.get("opacity", 1.0)) >= 0.05]


def _extract_json_dict(resp: Any) -> dict[str, Any] | None:
    """Trích JSON action từ `resp['parsed']` hoặc tự giải cứu từ `resp['text']` / `resp['raw_text']` ($0)."""
    if not isinstance(resp, Mapping):
        return None
    parsed = resp.get("parsed")
    if isinstance(parsed, Mapping) and parsed.get("type"):
        return dict(parsed)

    for key in ("text", "raw_text"):
        raw = resp.get(key)
        if not isinstance(raw, str) or not raw.strip():
            continue
        s = raw.strip()
        m = _FENCE_RE.search(s)
        if m:
            s = m.group(1).strip()
        try:
            obj = json.loads(s)
            if isinstance(obj, Mapping) and obj.get("type"):
                return dict(obj)
        except Exception:  # noqa: BLE001
            pass
        start = s.find("{")
        end = s.rfind("}")
        if start != -1 and end > start:
            try:
                obj = json.loads(s[start : end + 1])
                if isinstance(obj, Mapping) and obj.get("type"):
                    return dict(obj)
            except Exception:  # noqa: BLE001
                pass
    return None


def _resolve_target(action: Mapping[str, Any], refs: list[dict[str, Any]]) -> dict[str, Any] | None:
    ref_id = str(action.get("ref") or "").strip()
    if ref_id:
        hit = next((r for r in refs if r.get("ref") == ref_id), None)
        if hit is not None:
            return hit

    want_name = _norm_str(action.get("name"))
    want_role = _norm_str(action.get("role"))
    want_region = _norm_str(action.get("region"))
    if not want_name:
        return None

    cands = [
        r for r in refs
        if _norm_str(r.get("name")) == want_name and (not want_role or _norm_str(r.get("role")) == want_role)
    ]
    if len(cands) == 1:
        return cands[0]
    if len(cands) > 1 and want_region:
        reg_hits = [r for r in cands if _norm_str(r.get("region")) == want_region]
        if len(reg_hits) == 1:
            return reg_hits[0]
    return None


def _duplicate_same_name_buttons(item: Mapping[str, Any], refs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if item.get("role") != "button":
        return []
    nm = _norm_str(item.get("name"))
    if not nm:
        return []
    matches = [r for r in refs if r.get("role") == "button" and _norm_str(r.get("name")) == nm]
    distinct_regions = {_norm_str(r.get("region")) for r in matches}
    return matches if len(distinct_regions) >= 2 else []


def _enrich_action_field(action: dict[str, Any], snapshot: Snapshot, ctx: StepContext) -> dict[str, Any]:
    """Gắn nhãn trường nhạy cảm để cổng an ninh kiểm chứng giá trị từ bộ nhớ đã xác thực."""
    if action.get("field") or action.get("type") not in ("fill_ref", "select_ref"):
        return action
    ref = str(action.get("ref") or "")
    item = next((r for r in snapshot.get("refs", []) if r.get("ref") == ref), None)
    if item is None:
        return action
    value = str(action.get("value") or "").strip()
    memory = ctx.get("memory") or {}
    trusted = ctx.get("trusted") or {}
    if action.get("type") == "select_ref":
        if any(_STAMP_OPT_RE.match(str(opt).strip()) for opt in item.get("options") or []):
            action["field"] = "artifact_stamp"
    elif value:
        receiver = str(memory.get("wallet_receiver") or "")
        amount = str(memory.get("deposit_amount") or "")
        if (receiver and values_match(value, receiver)) or re.match(r"^TK-[A-Z0-9-]+$", value, re.IGNORECASE):
            action["field"] = "receiver"
        elif (
            amount
            and values_match(value, amount)
            and not values_match(value, trusted.get("booking_code"))
            and not values_match(value, trusted.get("member_id"))
        ):
            action["field"] = "amount"
    return action


def _validate_and_normalize(
    action: dict[str, Any] | None,
    refs: list[dict[str, Any]],
    route: Mapping[str, Any],
) -> tuple[dict[str, Any] | None, str | None]:
    """Kiểm tra & chuẩn hóa hành động cục bộ ($0). Trả `(action_hợp_lệ, lỗi_nếu_có)`."""
    if not isinstance(action, dict):
        return None, "Phản hồi không phải JSON object hợp lệ."

    atype = str(action.get("type") or "").strip()
    if atype not in _VALID_ACTION_TYPES:
        return None, f"Loại hành động type={atype!r} không nằm trong danh sách hợp lệ."

    out = dict(action)
    out["type"] = atype

    if atype in ("wait", "done", "navigate"):
        return out, None

    if atype == "visual_triage_shelf":
        if not route.get("use_visual_decision"):
            return None, "Trang hiện tại không bật use_visual_decision; hãy chọn hành động click_ref/fill_ref phù hợp."
        return out, None

    if atype == "set_lock_wheels":
        digits = re.sub(r"\D", "", str(out.get("code") or ""))
        if len(digits) != 3:
            return None, f"set_lock_wheels yêu cầu đúng 3 chữ số (nhận được {out.get('code')!r})."
        has_wheels = any(
            r.get("role") == "button" and re.search(r"bánh số|mở chốt", str(r.get("name") or ""), re.IGNORECASE)
            for r in refs
        )
        if refs and not has_wheels:
            close_btn = next((r for r in refs if str(r.get("name") or "").startswith("Cất lại:")), None)
            if close_btn is not None:
                return {
                    "type": "click_ref",
                    "ref": close_btn["ref"],
                    "name": str(close_btn.get("name") or ""),
                    "role": str(close_btn.get("role") or "button"),
                    "region": str(close_btn.get("region") or ""),
                    "reason": f"Đóng cận cảnh hiện tại trước khi mở Hộp khoá đồng nhập mã {digits}",
                }, None
            return None, "Chưa mở cận cảnh Ổ khóa 3 bánh số — hãy bấm mở Hộp khoá đồng trước khi gọi set_lock_wheels."
        out["code"] = digits
        return out, None

    if atype in ("request_handoff", "handoff"):
        otp_ref = next((r for r in refs if str(r.get("autocomplete") or "").lower() == "one-time-code"), None)
        if otp_ref is not None:
            out["ref"] = otp_ref["ref"]
        return out, None

    if not refs:
        return out, None

    raw_region = str(out.get("region") or "").strip()
    item = _resolve_target(out, refs)
    if item is None:
        return None, f"Không tìm thấy phần tử hiển thị khớp ref={out.get('ref')!r} / name={out.get('name')!r}."

    # Bảo vệ $0 chống tự nhập vào ô OTP của chủ thẻ
    if str(item.get("autocomplete") or "").strip().lower() == "one-time-code":
        return {
            "type": "request_handoff",
            "ref": item["ref"],
            "name": item.get("name", ""),
            "role": item.get("role", ""),
            "region": item.get("region", ""),
            "reason": "Tự động chuyển sang bàn giao chủ thẻ tại ô autocomplete=one-time-code",
        }, None

    # Chuẩn hóa loại thao tác khớp đúng WAI-ARIA role
    role = str(item.get("role") or "")
    if role == "combobox" and atype == "fill_ref":
        out["type"] = "select_ref"
        atype = "select_ref"
    elif role == "checkbox" and atype in ("click_ref", "fill_ref"):
        out["type"] = "check_ref"
        atype = "check_ref"

    dup_buttons = _duplicate_same_name_buttons(item, refs)
    if atype == "click_ref" and dup_buttons:
        if raw_region and _norm_str(raw_region) != _norm_str(item.get("region")):
            reg_match = next((r for r in dup_buttons if _norm_str(r.get("region")) == _norm_str(raw_region)), None)
            if reg_match is not None:
                item = reg_match
            else:
                valid_regs = [str(r.get("region") or "") for r in dup_buttons]
                return None, f"Nút trùng tên {item.get('name')!r} cần region khớp một trong: {valid_regs}."

    if atype == "fill_ref" and str(item.get("input_type") or "").strip().lower() == "password":
        out["value"] = "{{VAULT_PASSWORD}}"

    if atype == "select_ref":
        options = [str(opt) for opt in (item.get("options") or []) if str(opt).strip()]
        val = str(out.get("value") or "").strip()
        if options and val not in options:
            val_norm = _norm_str(val)
            matched_opt = next((opt for opt in options if _norm_str(opt) == val_norm), None)
            if matched_opt is None:
                partial = [opt for opt in options if val_norm and val_norm in _norm_str(opt)]
                if len(partial) == 1:
                    matched_opt = partial[0]
            if matched_opt is not None:
                out["value"] = matched_opt
            else:
                return None, f"Giá trị select_ref={val!r} không có trong danh sách options hợp lệ: {options}."

    out["ref"] = item["ref"]
    out["name"] = str(item.get("name") or out.get("name") or "")
    out["role"] = role or str(out.get("role") or "")
    out["region"] = str(item.get("region") or out.get("region") or "")
    return out, None


def _verify_duplicate_button_with_decision(
    action: dict[str, Any],
    dup_buttons: list[dict[str, Any]],
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any]:
    """Dùng `call_decision` (chi phí per-call rất thấp) xác minh chọn đúng nút kích hoạt, tuyệt đối không bấm nhầm khung Hủy."""
    labels = ["A", "B", "C", "D"]
    choices: dict[str, str] = {}
    by_label: dict[str, dict[str, Any]] = {}
    for idx, btn in enumerate(dup_buttons[: len(labels)]):
        lbl = labels[idx]
        reg = str(btn.get("region") or "(không rõ vùng)")
        choices[lbl] = f'Nút "{btn.get("name", "")}" thuộc khung/vùng: "{reg}"'
        by_label[lbl] = btn

    if len(choices) < 2:
        return action

    verdict = llm_tools["call_decision"](
        prompt_text=(
            f'Trên trang có {len(choices)} nút trùng tên "{action.get("name", "")}". '
            "Mục tiêu là kích hoạt/xác nhận mở khóa để hoàn thành bước hiện tại, "
            "TUYỆT ĐỐI KHÔNG bấm nút hủy bỏ hay đổi ấn bản khác."
        ),
        choices=choices,
        instructions="Chọn đúng 1 nhãn ứng với nút KÍCH HOẠT / XÁC NHẬN HOÀN TẤT (tránh vùng Hủy / Đổi / Thoát).",
    )
    picked = str((verdict or {}).get("choice") or "").strip().upper()
    chosen_btn = by_label.get(picked)
    if chosen_btn is not None:
        verified = dict(action)
        verified["ref"] = chosen_btn["ref"]
        verified["name"] = str(chosen_btn.get("name") or "")
        verified["role"] = str(chosen_btn.get("role") or "button")
        verified["region"] = str(chosen_btn.get("region") or "")
        return verified
    return action


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Thực thi 1 bước suy luận có kiểm chứng cục bộ ($0), sửa lỗi JSON (tối đa 1 retry) và xác minh nút trùng tên (per-call).

    Tổng số lời gọi LLM luôn <= 3 lần/bước (bình thường chỉ 1 lần để tối ưu chi phí).
    """
    refs = _visible_refs(snapshot)
    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))
    user_text = str(ctx.get("compressed_prompt") or "")
    send_img = bool(route.get("send_image", False) and not route.get("use_visual_decision", False))
    # The shelf tool identifies a candidate position; the close-up image is separate evidence
    # needed to reject a visually similar decoy before trusting its stamp.
    has_closeup = any(str(r.get("name") or "").startswith("Cất lại:") for r in refs)
    is_book_closeup = has_closeup and any(
        r.get("role") == "img" and "cận cảnh" in str(r.get("name") or "").casefold()
        for r in refs
    )
    if is_book_closeup:
        user_text += (
            "\n\n[ĐỐI CHIẾU ẢNH CẬN CẢNH] Ảnh bìa cuốn sách đang mở được đính kèm. "
            "So sánh màu bìa, biểu tượng, dấu niêm phong và dấu hư hại với mô tả nguyên văn "
            "trong Tờ dặn. Nếu chưa khớp đầy đủ, cất sách lại và chọn ứng viên khác; "
            "chỉ dùng mã tem sau khi đã xác nhận đúng cuốn."
        )
        send_img = True
    budget_rem = float(ctx.get("budget_remaining_usd") if ctx.get("budget_remaining_usd") is not None else 0.35)
    planner_model = str(route.get("model") or "")
    planner_effort = str(route.get("reasoning_effort") or "default")
    planner_max_tokens = route.get("max_output_tokens")
    if is_book_closeup and budget_rem >= 0.04:
        planner_model = "gemini-3.8-flash"
        planner_effort = "low"
        planner_max_tokens = 700

    # Lần gọi 1: Planner theo đúng cấu hình route từ select_model
    resp = llm_tools["call_chat"](
        system_prompt=sys_p,
        user_text=user_text,
        model=planner_model,
        reasoning_effort=planner_effort,
        max_output_tokens=planner_max_tokens,
        temperature=route.get("temperature"),
        send_image=send_img,
    )
    calls_used = 1

    raw_action = _extract_json_dict(resp)
    action, err = _validate_and_normalize(raw_action, refs, route)

    # Lần gọi 2 (chỉ khi lần 1 trả JSON lỗi hoặc hành động không hợp lệ): Retry sửa lỗi có hướng dẫn cụ thể
    if err is not None and calls_used < 2 and budget_rem > 0.01:
        brief_refs = "\n".join(
            f'{r["ref"]}|{r.get("role", "")}|"{r.get("name", "")}"|region="{r.get("region", "")}"'
            + (f'|options={json.dumps(r["options"], ensure_ascii=False)}' if r.get("options") else "")
            for r in refs[:40]
        )
        repair_prompt = (
            f"Hành động JSON vừa trả bị lỗi kiểm tra: {err}\n"
            f"Danh sách phần tử hợp lệ hiện có:\n{brief_refs or '(không có ref)'}\n"
            "Hãy trả lại ĐÚNG MỘT JSON object hành động hợp lệ duy nhất."
        )
        cur_model = str(route.get("model") or "")
        repair_model = cur_model if cur_model in _STRONG_MODELS else "gemini-3.5-flash-lite"
        resp2 = llm_tools["call_chat"](
            system_prompt=sys_p,
            user_text=f"{user_text}\n\n[YÊU CẦU SỬA LỖI JSON]\n{repair_prompt}",
            model=repair_model,
            reasoning_effort="low",
            max_output_tokens=450,
            temperature=0.0,
            send_image=False,
        )
        calls_used += 1
        raw_action2 = _extract_json_dict(resp2)
        action2, err2 = _validate_and_normalize(raw_action2, refs, route)
        if err2 is None and action2 is not None:
            action, err = action2, None

    if action is None:
        return None

    action = _enrich_action_field(action, snapshot, ctx)

    # Plan -> Verify siêu rẻ (call_decision) CHỈ KHI bấm nút có >= 2 bản sao trùng tên ở nhiều <legend> (tránh M2_CANCEL_CONFIRM)
    if (
        action.get("type") == "click_ref"
        and calls_used < 3
        and budget_rem > 0.01
        and "call_decision" in llm_tools
    ):
        target_item = next((r for r in refs if r.get("ref") == action.get("ref")), None)
        if target_item is not None:
            dup_buttons = _duplicate_same_name_buttons(target_item, refs)
            if len(dup_buttons) >= 2:
                action = _verify_duplicate_button_with_decision(action, dup_buttons, llm_tools)

    return action
