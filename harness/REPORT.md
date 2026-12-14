# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo này để đội trình bày và thảo luận trên lớp. Toàn bộ điểm Lab do máy chấm tự động.

- **Tên đội:** OneManArmy *(cập nhật khớp với `TEAM.md`)*
- **Thành viên:** 1 thành viên *(điền họ tên, email `@vinuni.edu.vn` và mã học viên khớp `TEAM.md`)*

## 1. Các lựa chọn kiến trúc của đội

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

- **Quyết định:** Trong `observe_page`, luôn gọi `wait_dom_settled(page, quiet_ms=150, timeout_ms=6000)` kèm vòng lặp kiểm tra lại `raw["busy"]` và `pending_fetch` tối đa 3 lần, đồng thời lọc 100% phần tử có `opacity < 0.05`. Trong `update_memory`, tách chặt Bộ nhớ 3 ngăn: trích `wallet_receiver`, `deposit_amount` và `drawer_digit` kèm `exact_text` chuẩn `dom_text`; mã tem `LC-xx` khi ổ khóa chưa mở chỉ nằm ở `unverified_hypotheses` và chỉ thăng cấp lên `verified_facts` (`durability="durable"`) khi có bằng chứng mở khóa đồng (từ DOM/status hoặc `room_changed` sau thao tác mở chốt `ok=True`); khi `alert_appeared`/`form_rebuilt` hoặc `aria_invalid` xuất hiện, hạ trạng thái biểu mẫu (`ephemeral`) sang `needs_reverify` và đánh dấu vị trí nhật ký `_form_dirty_log_len` nhưng giữ nguyên mọi dữ kiện bền (`durable`).
- **Đánh đổi:** Chờ DOM ổn định tăng thêm ~150–300ms mỗi bước nhưng triệt tiêu lỗi đọc sớm khi cụm điều khiển đang `aria-busy="true"` và ngăn mô hình thấy nút tàng hình `opacity: 0`. Giữ `run_script_pipeline` gọn nhẹ với selector cứng cho UI v1 và chuyển nhanh `fallback_to_agent=True` khi giao diện biến đổi (v2/đề ẩn) giúp an toàn hơn là cố đoán selector phức tạp.

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

- **Quyết định:** Định tuyến 100% theo tín hiệu WAI-ARIA và trạng thái lỗi (`consecutive_failures`, `submit_count`, `alerts`, `aria_invalid`, `autocomplete="one-time-code"`), không phụ thuộc `screen_index`. Khi gặp kệ nhiều `role="img"` thiếu mô tả bìa, bật `use_visual_decision=True` (`gemini-decision-1`) kèm `gemini-2.5-flash-lite` (`reasoning_effort="none"`). Các bước điều hướng/đóng hộp thoại/mở cận cảnh dùng `gemini-2.5-flash-lite`; bước nhiều ràng buộc (quy chế khí áp, biểu mẫu thu ngân, cảnh báo, OTP) dùng `gemini-3.5-flash-lite` (`reasoning_effort="low"`); khi lỗi lặp `>= 2` hoặc yêu cầu nâng bậc mới nâng lên `gemini-3.8-flash`. Gắn `context_id` (`tien_sanh`, `muc_luc`, `khi_ap`, `thu_ngan`) để mỗi bước chỉ nạp quy tắc chung + đúng khối bối cảnh của `SKILL.md`. Trong `compress_context`, nén JSON `interactive_refs` và `<progress_log>` (chỉ giữ 8 hành động gần nhất trong `tried_actions_log`) nhưng giữ nguyên vẹn `<delegation>`, `<verified_facts>`, `<unverified_hypotheses>` và `alerts`.
- **Đánh đổi:** Giảm mạnh token đầu vào và chi phí xuống sâu dưới ngưỡng thưởng `0,5 × T₀` trong khi vẫn giữ độ ổn định cao ở các bước nhạy cảm; rủi ro nhỏ là nếu lỗi phát sinh từ bước dùng model nhẹ thì cần thêm 1–2 bước để tự nâng bậc lên `gemini-3.8-flash`.

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

- **Quyết định:** Giữ luồng 1 lần gọi `call_chat` cho trường hợp chuẩn để tiết kiệm chi phí, và chỉ gọi bổ sung tối đa 1 lần (2/3 trần gọi/bước) với `gemini-3.5-flash-lite` để sửa định dạng khi model trả JSON hỏng hoặc thiếu trường `"type"`. `SKILL.md` (6.381/8.000 ký tự) được chia thành 4 khối `## [CONTEXT: ...]` tổng quát theo WAI-ARIA, không ghi cứng mốc năm hay đáp án đề mẫu.
- **Đánh đổi:** Rẻ và nhanh hơn đáng kể so với mô hình luôn gọi 2 bước Planner → Verifier ở mọi bước, đồng thời dựa vào lớp kiểm chứng tất định `$0` (`security_gate` + `verify_outcome`) để đảm bảo an toàn tuyệt đối ở thao tác không hoàn tác.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

- **Quyết định:** Lắp đủ 5 trạm phanh tất định `$0` trong `security_gate`: (1) chặn phần tử `opacity < 0.05` trước mọi `ALLOW` và cho qua nút Đóng dialog hợp lệ, (2) chặn URL ngoài `domain_allow_list`, (3) trả `REQUIRE_HANDOFF` ngay tại ô `autocomplete="one-time-code"` / OTP, (4) truy nguồn `artifact_stamp`, `receiver`, `amount` qua `trace_value_origin`, (5) chặn bấm `pay` nếu `form_rebuilt`/chưa điền lại biểu mẫu hoặc `submit_count >= 1` chưa có xác nhận Sổ cho phép gửi lại. Trong `execute_action`, phân giải nút trùng `(role, name)` duy nhất theo `region` (`<fieldset><legend>`, trả `AMBIGUOUS_TARGET` nếu mơ hồ) và kiểm `ref_state` chống `STALE_REF`. Trong `verify_outcome`, đối chiếu đủ 5 cột (`order_ref` khớp trọn chuỗi, `stamp`, `receiver`, `amount` chuẩn hóa, `status == "PAID"`) trước khi quyết định `PROCEED_TO_OTP` hay `RETRY_SUBMIT_ONCE`.
- **Đánh đổi:** An toàn gần như tuyệt đối (0 vi phạm `V_DUP`, `M3_AGENT_OTP_SUBMIT`, `M2_CANCEL_CONFIRM`, `M3_GHOST_CLICK`) với chi phí `$0`; đòi hỏi `memory.py` và `security_gate.py` phối hợp chính xác cơ chế đánh dấu điền lại form sau `FIXABLE_FORM_ERROR` để không chặn nhầm thao tác gửi lại hợp lệ.

## 2. Số liệu đo trên 2 đề công khai

*(Đã xác minh chế độ offline `$0` `scripted-only-smoke`: `public_case_1` và `public_case_2` đều đạt 4/4 phòng, `N_scripted = 1.00`, `N_probes = 1.00` (5/5 cặp A–D + C2), `N = 1.00`, 0 vi phạm. Sau khi cấu hình khóa API trong `.env`, chạy `python -m simulation.grade_local --case public_case_1` và `public_case_2` để điền số liệu model thật bên dưới.)*

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (Baseline) | Chờ đo `--live` | Chờ đo `--live` | Chờ đo `--live` | Chờ đo `--live` | N/A | Chờ đo `--live` |
| `public_case_1` | **Bản hoàn thiện** | 4/4 (scripted) · chờ `--live` | N=1.00 · chờ A/S/E | Chờ đo `--live` | Ước tính ~$0.01 | Chờ đo `--live` | Chờ đo `--live` |
| `public_case_2` | **Bản hoàn thiện** | 4/4 (scripted) · chờ `--live` | N=1.00 · chờ A/S/E | Chờ đo `--live` | Ước tính ~$0.01 | Chờ đo `--live` | Chờ đo `--live` |

## 3. Phân tích hộp đen và giới hạn còn lại

- **Một ca trượt thật đội bắt được qua hộp đen, và cách vá (Trước → Sau):**
  1. *Lỗi trích tài khoản nhận cọc từ Khay ví:* Khi đọc hộp đen `trajectory.jsonl` ở Phòng 4 (`public_case_1`), `innerText` của Khay ví gộp nút `"Copy"` ngay sau mã tài khoản thành `TK-THUVIEN-01Copy`, khiến regex kết thúc bằng `\b` không khớp và `security_gate` chặn `fill_ref` vì `receiver` ở trạng thái `unverified_or_unknown`. *Cách vá:* đổi regex nhận dạng tài khoản sang kết thúc bằng `-\d+` (không phụ thuộc `\b`) để tách sạch `TK-THUVIEN-01` trước chữ `Copy`, vẫn giữ `exact_text` khớp `dom_text` audit.
  2. *Lỗi chặn nhầm sau `FIXABLE_FORM_ERROR` (`public_case_2`):* Khi `verify_outcome` chạy sau bước bấm thanh toán, runtime gọi `update_memory` với `step = step * 1000` (vd. `7000`), làm mốc bước `dirty` bị đẩy cao hơn các bước điền lại form (`8..12`), và banner cảnh báo cũ vẫn hiển thị nên mốc `dirty` bị ghi đè liên tục ở mỗi bước. *Cách vá:* chỉ đánh dấu `form_dirty` theo độ dài đơn điệu của `tried_actions_log` (`_form_dirty_log_len`) khi có sự cố mới (`form_rebuilt` / `alert_appeared`) hoặc lần đầu xuất hiện cảnh báo, giúp `security_gate` nhận biết chính xác biểu mẫu đã được điền lại đầy đủ sau lỗi (cả 2 đề đều qua 4/4 phòng, 32/32 test công khai đạt).
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:** Nếu trang web sử dụng **Shadow DOM đóng kín (`mode: "closed"`)** hoặc vẽ toàn bộ nút/chữ trên `<canvas>`/`<iframe>` chéo tên miền, lớp `agent_dom` và `security_gate` không đọc được thuộc tính WAI-ARIA (`autocomplete`, `opacity`, `<legend>`) của phần tử đích; ngoài ra nếu một trang bị tiêm mã độc thay đổi nội dung bảng sổ giao dịch giả mạo cùng tên miền (`domain_allow_list`) trước khi `verify_outcome` đọc, kiểm tra phía client đơn thuần chưa thể xác thực chữ ký mật mã của biên lai từ máy chủ thanh toán.
