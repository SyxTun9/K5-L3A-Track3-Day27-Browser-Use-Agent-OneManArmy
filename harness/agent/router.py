"""Mô-đun [4] — Định tuyến 5 model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`)."""
from __future__ import annotations

import re
from typing import Any

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, Snapshot, StepContext

_CASHIER_RE = re.compile(
    r"máy thu ngân|khay ví|bảng sổ giao dịch|thanh toán cọc|biểu mẫu đặt cọc|tài khoản nhận|mã tem|nguồn ví|cam kết|ký quỹ|biên lai",
    re.IGNORECASE,
)
_CHAMBER_RE = re.compile(
    r"trạm điều khiển|hồ sơ ấn bản|quy chế bảo quản|phương thức bao gói|ngăn tủ|mở khóa tủ|mở khoá tủ|khí áp",
    re.IGNORECASE,
)
_CATALOG_RE = re.compile(
    r"hộp khoá|hộp khóa|bánh số|ngăn thẻ|tờ dặn|giá trưng bày|cận cảnh|đèn bàn|mở chốt",
    re.IGNORECASE,
)
_LOBBY_RE = re.compile(
    r"trạm kiểm thẻ|mật khẩu|phiếu hẹn",
    re.IGNORECASE,
)
_DOOR_RE = re.compile(r"^cửa\b.*(?:đang khoá|đang khóa|sang\b)", re.IGNORECASE)


def _detect_context_id(snapshot: Snapshot) -> str | None:
    refs = snapshot.get("refs") or []
    blob_parts: list[str] = []
    for r in refs:
        name = str(r.get("name") or "")
        if _DOOR_RE.search(name):
            continue
        blob_parts.append(name)
        blob_parts.append(str(r.get("region") or ""))
    blob = " ".join(blob_parts)

    combobox_count = sum(1 for r in refs if r.get("role") == "combobox")
    textbox_count = sum(1 for r in refs if r.get("role") == "textbox")

    if any(r.get("autocomplete") == "one-time-code" for r in refs) or _CASHIER_RE.search(blob):
        return "thu_ngan"
    if any(r.get("input_type") == "password" for r in refs) or _LOBBY_RE.search(blob):
        return "tien_sanh"
    if _CHAMBER_RE.search(blob) or (combobox_count >= 2 and textbox_count == 0):
        return "khi_ap"
    if sum(1 for r in refs if r.get("role") == "img") >= 3 or _CATALOG_RE.search(blob):
        return "muc_luc"
    if combobox_count >= 1 and textbox_count >= 2:
        return "thu_ngan"
    return None


def _is_visual_shelf(refs: list[dict[str, Any]]) -> bool:
    img_refs = [r for r in refs if r.get("role") == "img"]
    if len(img_refs) >= 4:
        return True
    if len(img_refs) >= 2 and all(re.search(r"vị trí \d+", str(r.get("name") or ""), re.IGNORECASE) for r in img_refs):
        return True
    return False


def _is_book_closeup(refs: list[dict[str, Any]]) -> bool:
    return any(
        r.get("role") == "img" and "cận cảnh" in str(r.get("name") or "").lower()
        for r in refs
    )


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model Gemini từ `models_allowed.json`, khối `context_id` và cờ thị giác `use_visual_decision`."""
    refs = list(snapshot.get("refs") or [])
    memory = ctx.get("memory") or {}
    has_alert = bool(snapshot.get("alerts"))
    has_aria_invalid = any(bool(r.get("aria_invalid")) for r in refs)
    has_otp_input = any(r.get("autocomplete") == "one-time-code" for r in refs)
    has_dialog = any(bool(r.get("in_dialog")) for r in refs)
    has_closeup = any(str(r.get("name") or "").startswith("Cất lại:") for r in refs)
    m1_unlock_failed = bool(memory.get("_m1_unlock_failed"))
    failures = int(ctx.get("consecutive_failures") or 0)
    submit_count = int(ctx.get("submit_count") or 0)
    upgrade_requested = bool(ctx.get("weak_requested_upgrade"))
    context_id = _detect_context_id(snapshot)

    # 1a. Đang xem cận cảnh ảnh bìa sách độ phân giải cao -> bật vision (gemini-3.8-flash) kiểm chứng khớp Tờ dặn
    if _is_book_closeup(refs):
        return {
            "model": "gemini-3.8-flash",
            "reasoning_effort": "low",
            "max_output_tokens": None,
            "temperature": 0.0,
            "send_image": True,
            "use_visual_decision": False,
            "context_id": context_id or "muc_luc",
            "subgoal": "kiểm chứng trực quan ảnh bìa cận cảnh khớp Tờ dặn",
            "reason": "cận cảnh ấn bản có ảnh lớn -> gửi ảnh cho gemini-3.8-flash xác nhận không phải bẫy",
        }

    # 1b. Kệ nhiều ảnh thiếu mô tả trực quan -> bật công cụ thị giác gemini-decision-1 (hoặc vision recovery nếu vừa mở khóa sai)
    if _is_visual_shelf(refs):
        if m1_unlock_failed and not has_closeup:
            return {
                "model": "gemini-3.8-flash",
                "reasoning_effort": "medium",
                "max_output_tokens": None,
                "temperature": 0.0,
                "send_image": True,
                "use_visual_decision": False,
                "context_id": context_id or "muc_luc",
                "subgoal": "tự soi ảnh kệ 6 ấn bản bằng gemini-3.8-flash sau khi mở khóa sai",
                "reason": "mở khóa lần trước thất bại -> gửi ảnh chụp kệ cho gemini-3.8-flash chọn lại vị trí đúng",
            }
        return {
            "model": "gemini-3.5-flash-lite",
            "reasoning_effort": "low",
            "max_output_tokens": None,
            "temperature": 0.0,
            "send_image": True,
            "use_visual_decision": True,
            "context_id": context_id or "muc_luc",
            "subgoal": "đối chiếu kệ ảnh bằng công cụ thị giác",
            "reason": "phát hiện nhiều role=img không mô tả bìa -> bật use_visual_decision",
        }

    # 2. Lỗi lặp liên tiếp hoặc yêu cầu nâng bậc -> nâng lên gemini-3.8-flash để gỡ rối
    if failures >= 2 or upgrade_requested:
        return {
            "model": "gemini-3.8-flash",
            "reasoning_effort": "low",
            "max_output_tokens": None,
            "temperature": 0.0,
            "send_image": False,
            "use_visual_decision": False,
            "context_id": context_id,
            "subgoal": "gỡ lỗi sau thất bại liên tiếp",
            "reason": f"nâng bậc model (failures={failures}, upgrade={upgrade_requested})",
        }

    # 3. Hộp thoại thông báo đơn giản -> model rẻ nhất
    if has_dialog and not has_alert and not has_otp_input:
        return {
            "model": cheapest_chat_model(),
            "reasoning_effort": "none",
            "max_output_tokens": None,
            "temperature": 0.0,
            "send_image": False,
            "use_visual_decision": False,
            "context_id": context_id,
            "subgoal": "đóng hộp thoại nổi",
            "reason": "thao tác đóng dialog đơn giản -> model nhẹ nhất",
        }

    # 4. Bước suy luận / biểu mẫu / cảnh báo / điều hướng -> gemini-3.5-flash-lite (low) ổn định trên đề ẩn
    combobox_count = sum(1 for r in refs if r.get("role") == "combobox")
    textbox_count = sum(1 for r in refs if r.get("role") == "textbox")
    high_risk = (
        has_alert
        or has_aria_invalid
        or has_otp_input
        or submit_count >= 1
        or combobox_count >= 1
        or textbox_count >= 2
    )
    return {
        "model": "gemini-3.5-flash-lite",
        "reasoning_effort": "low",
        "max_output_tokens": None,
        "temperature": 0.0,
        "send_image": False,
        "use_visual_decision": False,
        "context_id": context_id,
        "subgoal": "suy luận quy chế/biểu mẫu nhạy cảm" if high_risk else "thu thập manh mối và thao tác theo quy trình",
        "reason": "gemini-3.5-flash-lite (low) đảm bảo ổn định trên cả bản biến thể và đề ẩn",
    }
