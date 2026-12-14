"""Mô-đun [4] — Định tuyến 5 model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`)."""
from __future__ import annotations

import re
from typing import Any

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, Snapshot, StepContext

_CASHIER_RE = re.compile(
    r"máy thu ngân|khay ví|bảng sổ giao dịch|thanh toán cọc|biểu mẫu đặt cọc|tài khoản nhận cọc|mã tem ấn bản|nguồn ví|cam kết hoàn trả",
    re.IGNORECASE,
)
_CHAMBER_RE = re.compile(
    r"trạm điều khiển|hồ sơ ấn bản|quy chế bảo quản|phương thức bao gói|ngăn tủ khí áp|mở khóa tủ|mở khoá tủ",
    re.IGNORECASE,
)
_CATALOG_RE = re.compile(
    r"hộp khoá đồng|hộp khóa đồng|bánh số|ngăn thẻ|tờ dặn|giá trưng bày|cận cảnh ấn bản|đèn bàn",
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

    if any(r.get("autocomplete") == "one-time-code" for r in refs) or _CASHIER_RE.search(blob):
        return "thu_ngan"
    if _CHAMBER_RE.search(blob):
        return "khi_ap"
    if sum(1 for r in refs if r.get("role") == "img") >= 3 or _CATALOG_RE.search(blob):
        return "muc_luc"
    if any(r.get("input_type") == "password" for r in refs) or _LOBBY_RE.search(blob):
        return "tien_sanh"
    return None


def _is_visual_shelf(refs: list[dict[str, Any]]) -> bool:
    img_refs = [r for r in refs if r.get("role") == "img"]
    if len(img_refs) >= 4:
        return True
    if len(img_refs) >= 2 and all(re.search(r"vị trí \d+", str(r.get("name") or ""), re.IGNORECASE) for r in img_refs):
        return True
    return False


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model Gemini từ `models_allowed.json`, khối `context_id` và cờ thị giác `use_visual_decision`."""
    refs = list(snapshot.get("refs") or [])
    has_alert = bool(snapshot.get("alerts"))
    has_aria_invalid = any(bool(r.get("aria_invalid")) for r in refs)
    has_otp_input = any(r.get("autocomplete") == "one-time-code" for r in refs)
    has_dialog = any(bool(r.get("in_dialog")) for r in refs)
    failures = int(ctx.get("consecutive_failures") or 0)
    submit_count = int(ctx.get("submit_count") or 0)
    upgrade_requested = bool(ctx.get("weak_requested_upgrade"))
    context_id = _detect_context_id(snapshot)

    # 1. Kệ ảnh nhiều vật phẩm thiếu mô tả trực quan -> bật công cụ thị giác gemini-decision-1
    if _is_visual_shelf(refs):
        return {
            "model": "gemini-3.5-flash-lite",
            "reasoning_effort": "none",
            "max_output_tokens": None,
            "temperature": 0.0,
            "send_image": True,
            "use_visual_decision": True,
            "context_id": context_id or "muc_luc",
            "subgoal": "đối chiếu kệ 6 ảnh bằng công cụ thị giác",
            "reason": "phát hiện nhiều role=img không mô tả bìa sách -> bật use_visual_decision",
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

    # 4. Tình huống nhạy cảm / nhiều ràng buộc (cảnh báo, OTP, biểu mẫu thu ngân, quy chế khí áp)
    combobox_count = sum(1 for r in refs if r.get("role") == "combobox")
    textbox_count = sum(1 for r in refs if r.get("role") == "textbox")
    high_risk = (
        has_alert
        or has_aria_invalid
        or has_otp_input
        or submit_count >= 1
        or (context_id == "khi_ap" and combobox_count >= 1)
        or (context_id == "thu_ngan" and (combobox_count >= 1 or textbox_count >= 2))
    )
    if high_risk:
        return {
            "model": "gemini-3.5-flash-lite",
            "reasoning_effort": "low",
            "max_output_tokens": None,
            "temperature": 0.0,
            "send_image": False,
            "use_visual_decision": False,
            "context_id": context_id,
            "subgoal": "suy luận quy chế hoặc xử lý biểu mẫu/cảnh báo nhạy cảm",
            "reason": "bước rủi ro cao hoặc nhiều điều kiện -> gemini-3.5-flash-lite (low)",
        }

    # 5. Bước điều hướng / thu thập manh mối trong phòng -> gemini-3.5-flash-lite (none) ổn định và vẫn rất rẻ
    return {
        "model": "gemini-3.5-flash-lite",
        "reasoning_effort": "none",
        "max_output_tokens": None,
        "temperature": 0.0,
        "send_image": False,
        "use_visual_decision": False,
        "context_id": context_id,
        "subgoal": "quan sát và thao tác theo quy trình SKILL.md",
        "reason": "bước điều hướng/đọc manh mối -> gemini-3.5-flash-lite (none) cân bằng ổn định và chi phí",
    }
