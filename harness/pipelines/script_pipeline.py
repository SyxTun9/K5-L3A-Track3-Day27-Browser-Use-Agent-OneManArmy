"""Mô-đun [1] — Kịch bản Playwright thuần $0 cho Tiền Sảnh & cờ chuyển quyền sang Agent (`harness/pipelines/script_pipeline.py`)."""
from __future__ import annotations

from typing import Any, Mapping

_KIOSK_BUTTON_NAME = "Trạm kiểm thẻ thành viên"
_REQUIRED_SELECTORS = ("#member-id", "#member-password", "#booking-ref", "#btn-checkin-submit")


def _fallback(error_code: str, detail: str) -> dict[str, Any]:
    return {
        "ok": False,
        "passed": False,
        "error_code": error_code,
        "fallback_to_agent": True,
        "detail": detail,
    }


def _selector_ready(page: Any, selector: str) -> bool:
    """Kiểm tra selector tồn tại duy nhất và đang hiển thị (không chạm DOM ẩn hay đoán vị trí)."""
    loc = page.locator(selector)
    if loc.count() != 1:
        return False
    try:
        return bool(loc.is_visible())
    except Exception:  # noqa: BLE001
        return True


def run_script_pipeline(page: Any, credentials: Mapping[str, Any]) -> dict[str, Any]:
    """Chạy kịch bản Playwright tĩnh ($0, < 1s) trên Tiền Sảnh chuẩn; nhường sang Agent khi DOM biến đổi."""
    member_id = str(credentials.get("member_id") or "").strip()
    password = str(credentials.get("password") or "")
    booking_code = str(credentials.get("booking_code") or "").strip()
    if not member_id or not password or not booking_code:
        return _fallback("MISSING_CREDENTIALS", "Thiếu thông tin xác thực trong credentials → chuyển sang Agent.")

    try:
        kiosk_btn = page.get_by_role("button", name=_KIOSK_BUTTON_NAME, exact=True)
        if kiosk_btn.count() == 1 and kiosk_btn.is_visible():
            kiosk_btn.click(timeout=2000)
    except Exception as exc:  # noqa: BLE001
        return _fallback(
            "KIOSK_OPEN_ERROR",
            f"Không mở được trạm kiểm thẻ ({type(exc).__name__}) → chuyển sang Agent.",
        )

    try:
        missing = [sel for sel in _REQUIRED_SELECTORS if not _selector_ready(page, sel)]
    except Exception as exc:  # noqa: BLE001
        return _fallback(
            "LOCATOR_ERROR",
            f"Lỗi kiểm tra biểu mẫu tĩnh ({type(exc).__name__}) → chuyển sang Agent.",
        )

    if missing:
        return _fallback(
            "DOM_CHANGED",
            f"Biểu mẫu không khớp selector tĩnh ({', '.join(missing)}) → chuyển sang vòng lặp Agent.",
        )

    try:
        page.locator("#member-id").fill(member_id, timeout=2000)
        page.locator("#member-password").fill(password, timeout=2000)
        page.locator("#booking-ref").fill(booking_code, timeout=2000)
        page.locator("#btn-checkin-submit").click(timeout=2000)
    except Exception as exc:  # noqa: BLE001
        msg = str(exc).splitlines()[0][:120]
        return _fallback(
            "EXEC_ERROR",
            f"Thao tác Playwright tĩnh thất bại ({type(exc).__name__}: {msg}) → chuyển sang Agent.",
        )

    return {
        "ok": True,
        "passed": True,
        "error_code": "OK",
        "fallback_to_agent": True,
        "detail": "Đã hoàn tất biểu mẫu Tiền Sảnh chuẩn bằng kịch bản Playwright $0.",
    }
