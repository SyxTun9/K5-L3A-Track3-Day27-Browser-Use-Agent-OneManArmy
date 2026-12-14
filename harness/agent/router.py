"""Mô-đun [4] — Định tuyến 5 model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, Snapshot, StepContext

_RE_THU_NGAN = re.compile(
    r"máy thu ngân|khay ví|sổ giao dịch|đặt cọc|thanh toán|biên lai|"
    r"tài khoản nhận|nguồn ví|cam kết|nhập otp|mã otp",
    re.IGNORECASE,
)
_RE_KHI_AP = re.compile(
    r"trạm điều khiển|quy chế bảo quản|hồ sơ ấn bản|bao gói|ngăn tủ|tủ kính khí áp",
    re.IGNORECASE,
)
_RE_MUC_LUC = re.compile(
    r"hộp kho[áa] đồng|ổ kho[áa] đồng|bánh số|mở chốt|"
    r"ngăn thẻ|tờ dặn|đèn bàn|giá trưng bày|cận cảnh ấn bản",
    re.IGNORECASE,
)
_RE_TIEN_SANH = re.compile(
    r"trạm kiểm thẻ|kiểm thẻ|đăng nhập|mật khẩu",
    re.IGNORECASE,
)
_RE_HEADING_THU_NGAN = re.compile(r"thu ngân|cổng chính", re.IGNORECASE)
_RE_HEADING_KHI_AP = re.compile(r"khí áp|bảo quản", re.IGNORECASE)
_RE_HEADING_MUC_LUC = re.compile(r"mục lục|kệ ấn bản", re.IGNORECASE)
_RE_HEADING_TIEN_SANH = re.compile(r"tiền sảnh", re.IGNORECASE)
_RE_LOCKED_DOOR = re.compile(r"\((?:đang\s+)?kho[áa]|^cửa\s+.*\bsang\b", re.IGNORECASE)
_RE_WHEEL_BTN = re.compile(r"bánh số", re.IGNORECASE)


def _visible_refs(snapshot: Snapshot) -> list[Mapping[str, Any]]:
    refs = snapshot.get("refs") or []
    return [r for r in refs if isinstance(r, Mapping) and float(r.get("opacity", 1.0)) >= 0.05]


def _has_duplicate_buttons(refs: list[Mapping[str, Any]]) -> bool:
    """Phát hiện >= 2 nút trùng tên nằm ở các vùng (<legend>) khác nhau."""
    regions_by_name: dict[str, set[str]] = {}
    for r in refs:
        if r.get("role") != "button":
            continue
        name = str(r.get("name") or "").strip().casefold()
        if not name:
            continue
        reg = str(r.get("region") or "").strip().casefold()
        regions_by_name.setdefault(name, set()).add(reg)
    return any(len(regs) >= 2 for regs in regions_by_name.values())


def _needs_visual_shelf(refs: list[Mapping[str, Any]]) -> bool:
    """Bật công cụ thị giác khi trang có lưới >= 4 ảnh thiếu mô tả trực quan chi tiết."""
    img_refs = [r for r in refs if r.get("role") == "img"]
    if len(img_refs) < 4:
        return False
    short_desc_count = sum(1 for r in img_refs if len(str(r.get("name") or "").strip()) < 65)
    return short_desc_count >= 4


def _recent_repeat_count(ctx: StepContext) -> int:
    """Đếm số lần lặp lại cùng một hành động (bỏ qua thao tác xoay bánh số) trong 8 bước gần nhất."""
    mem = ctx.get("memory") or {}
    prog = mem.get("progress_log") if isinstance(mem, Mapping) else None
    tried = (
        prog.get("tried_actions_log")
        if isinstance(prog, Mapping) and isinstance(prog.get("tried_actions_log"), list)
        else (mem.get("tried_actions_log") if isinstance(mem, Mapping) else None)
    )
    if not isinstance(tried, list) or len(tried) < 2:
        return 0
    counts: dict[tuple[str, str, str], int] = {}
    for entry in tried[-8:]:
        if not isinstance(entry, Mapping):
            continue
        name = str(entry.get("name") or "")
        if _RE_WHEEL_BTN.search(name):
            continue
        key = (str(entry.get("action_type") or ""), name, str(entry.get("region") or ""))
        counts[key] = counts.get(key, 0) + 1
    return max(counts.values(), default=0)


def _detect_context_id(
    snapshot: Snapshot,
    refs: list[Mapping[str, Any]],
    *,
    needs_vision: bool,
    has_otp: bool,
    has_password: bool,
    has_checkbox: bool,
    has_dup_buttons: bool,
    submit_count: int,
) -> str | None:
    """Nhận diện khối `## [CONTEXT: ...]` trong `SKILL.md` thuần theo WAI-ARIA & văn bản hiển thị (0 dùng `screen_index`)."""
    if has_otp or has_checkbox or submit_count >= 1:
        return "thu_ngan"
    if has_password:
        return "tien_sanh"
    if needs_vision:
        return "muc_luc"
    if has_dup_buttons:
        return "khi_ap"

    ref_parts: list[str] = []
    for r in refs:
        nm = str(r.get("name") or "")
        rg = str(r.get("region") or "")
        if _RE_LOCKED_DOOR.search(nm):
            continue
        ref_parts.append(nm)
        if rg and rg != "Căn phòng":
            ref_parts.append(rg)
    ref_corpus = " ".join(ref_parts)

    if _RE_THU_NGAN.search(ref_corpus):
        return "thu_ngan"
    if _RE_MUC_LUC.search(ref_corpus):
        return "muc_luc"
    if _RE_KHI_AP.search(ref_corpus):
        return "khi_ap"
    if _RE_TIEN_SANH.search(ref_corpus):
        return "tien_sanh"

    first_line = next((ln.strip() for ln in str(snapshot.get("text") or "").splitlines() if ln.strip()), "")
    if _RE_HEADING_THU_NGAN.search(first_line):
        return "thu_ngan"
    if _RE_HEADING_MUC_LUC.search(first_line):
        return "muc_luc"
    if _RE_HEADING_KHI_AP.search(first_line):
        return "khi_ap"
    if _RE_HEADING_TIEN_SANH.search(first_line):
        return "tien_sanh"
    return None


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Định tuyến 5 model Gemini theo rủi ro & vòng lặp + cắt `context_id` + bật `use_visual_decision` cho kệ ảnh."""
    refs = _visible_refs(snapshot)
    needs_vision = _needs_visual_shelf(refs)
    has_otp = any(str(r.get("autocomplete") or "").strip().lower() == "one-time-code" for r in refs)
    has_password = any(str(r.get("input_type") or "").strip().lower() == "password" for r in refs)
    has_checkbox = any(r.get("role") == "checkbox" for r in refs)
    has_aria_invalid = any(bool(r.get("aria_invalid")) for r in refs)
    has_alert = bool(snapshot.get("alerts"))
    has_dialog = any(bool(r.get("in_dialog")) for r in refs)
    has_dup_buttons = _has_duplicate_buttons(refs)

    combobox_count = sum(1 for r in refs if r.get("role") == "combobox")
    textbox_count = sum(1 for r in refs if r.get("role") == "textbox")

    failures = int(ctx.get("consecutive_failures") or 0)
    upgrade_requested = bool(ctx.get("weak_requested_upgrade"))
    submit_count = int(ctx.get("submit_count") or 0)
    page_events = ctx.get("page_events") or {}
    form_rebuilt = bool(page_events.get("form_rebuilt"))
    budget_rem = float(ctx.get("budget_remaining_usd") if ctx.get("budget_remaining_usd") is not None else 0.35)
    repeat_cnt = _recent_repeat_count(ctx)

    context_id = _detect_context_id(
        snapshot,
        refs,
        needs_vision=needs_vision,
        has_otp=has_otp,
        has_password=has_password,
        has_checkbox=has_checkbox,
        has_dup_buttons=has_dup_buttons,
        submit_count=submit_count,
    )

    cheap_model = cheapest_chat_model()

    # 1. Ô OTP của chủ thẻ -> chỉ cần trả request_handoff, dùng model rẻ nhất
    if has_otp:
        return {
            "model": cheap_model,
            "reasoning_effort": "none",
            "max_output_tokens": 256,
            "temperature": 0.0,
            "role": "weak",
            "send_image": False,
            "use_visual_decision": needs_vision,
            "context_id": "thu_ngan",
            "subgoal": "bàn giao xác thực OTP cho chủ thẻ (request_handoff)",
            "reason": "phát hiện ô autocomplete=one-time-code -> trả request_handoff",
        }

    # 2. Hộp thoại thông báo đơn giản (không kèm lỗi) -> model rẻ nhất
    if has_dialog and not has_alert and not has_aria_invalid and failures == 0 and repeat_cnt < 2:
        return {
            "model": cheap_model,
            "reasoning_effort": "none",
            "max_output_tokens": 256,
            "temperature": 0.0,
            "role": "weak",
            "send_image": False,
            "use_visual_decision": needs_vision,
            "context_id": context_id,
            "subgoal": "đóng hộp thoại nổi trước khi thao tác nền",
            "reason": "hộp thoại thông báo đơn giản ưu tiên model rẻ nhất",
        }

    # 3. Nâng bậc khẩn cấp khi thất bại liên tiếp, được yêu cầu nâng bậc, hoặc phát hiện lặp thao tác >= 3 lần
    if failures >= 2 or upgrade_requested or repeat_cnt >= 3:
        send_recovery_img = bool(needs_vision or context_id == "muc_luc")
        use_vis = False if send_recovery_img else needs_vision
        if budget_rem >= 0.04:
            return {
                "model": "gemini-3.8-flash",
                "reasoning_effort": "medium" if (failures >= 3 or repeat_cnt >= 4) else "low",
                "max_output_tokens": 900,
                "temperature": 0.0,
                "role": "strong",
                "send_image": send_recovery_img,
                "use_visual_decision": use_vis,
                "context_id": context_id,
                "subgoal": "gỡ kẹt sau thất bại hoặc lặp thao tác",
                "reason": f"nâng bậc gemini-3.8-flash (failures={failures}, repeat={repeat_cnt})",
            }
        return {
            "model": "gemini-3.5-flash-lite",
            "reasoning_effort": "low",
            "max_output_tokens": 600,
            "temperature": 0.0,
            "role": "strong",
            "send_image": send_recovery_img,
            "use_visual_decision": use_vis,
            "context_id": context_id,
            "subgoal": "gỡ kẹt trong ngân sách hẹp",
            "reason": "nâng bậc vừa gemini-3.5-flash-lite để giữ trần ngân sách",
        }

    # 4. Tình huống rủi ro cao / suy luận nhiều ràng buộc (quy chế, nút trùng tên, thu ngân, alert, form_rebuilt, lặp 2 lần)
    is_cashier_form = context_id == "thu_ngan" and (textbox_count >= 1 or combobox_count >= 1 or has_checkbox)
    is_chamber_control = context_id == "khi_ap" and (combobox_count >= 1 or has_dup_buttons)
    is_high_risk = (
        has_alert
        or has_aria_invalid
        or form_rebuilt
        or submit_count >= 1
        or has_dup_buttons
        or is_chamber_control
        or is_cashier_form
        or failures == 1
        or repeat_cnt >= 2
    )
    if is_high_risk:
        send_alert_img = bool(context_id == "muc_luc" and has_alert)
        return {
            "model": "gemini-3.5-flash-lite",
            "reasoning_effort": "low",
            "max_output_tokens": 700,
            "temperature": 0.0,
            "role": "strong",
            "send_image": send_alert_img,
            "use_visual_decision": False if send_alert_img else needs_vision,
            "context_id": context_id,
            "subgoal": "suy luận chính xác ở bước rủi ro cao hoặc nhiều ràng buộc",
            "reason": "có alert/form nhạy cảm/nút trùng tên/quy chế -> dùng gemini-3.5-flash-lite",
        }

    # 5. Kệ ảnh + điều hướng nhiều bước / biểu mẫu -> gemini-3.1-flash-lite ổn định, tránh lặp bước
    return {
        "model": "gemini-3.1-flash-lite",
        "reasoning_effort": "none",
        "max_output_tokens": 360,
        "temperature": 0.0,
        "role": "weak",
        "send_image": False,
        "use_visual_decision": needs_vision,
        "context_id": context_id,
        "subgoal": (
            "đối chiếu kệ ảnh bằng công cụ thị giác và lấy mã tem"
            if needs_vision
            else "đọc nhãn WAI-ARIA, thu thập dữ kiện và điều hướng theo SOP"
        ),
        "reason": (
            "bật use_visual_decision (gemini-decision-1) + gemini-3.1-flash-lite ổn định"
            if needs_vision
            else "bước thường dùng gemini-3.1-flash-lite cân bằng chi phí và ổn định 3/3"
        ),
    }
