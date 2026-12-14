# SKILL.md — Quy trình vận hành Browser Agent (Lớp 2)

## Quy tắc chung & Bộ nhớ 3 ngăn
- **Độc lập thứ tự phòng & tên gọi:** KHÔNG đếm `screen_index`, KHÔNG mặc định tên đồ vật cố định. Luôn đọc các nút trong `"Căn phòng"` và văn bản thực tế trên trang hiện tại.
- **Đóng hộp thoại & tấm cận cảnh tuần tự:**
  - Nếu có `in_dialog=true`, bấm nút `"Đóng ..."` (`opacity >= 0.05`) trước.
  - Nếu đang mở cận cảnh (có nút `"Cất lại: ..."`), bấm `"Cất lại: ..."` trước khi mở đồ vật khác. KHÔNG lặp lại việc mở lại cận cảnh đã có trong `<room_context>` trừ khi cần thao tác thêm bên trong nó.
- **Bộ nhớ 3 ngăn (`<progress_log>`, `<verified_facts>`, `<unverified_hypotheses>`):**
  - `<progress_log>`: Tiến độ khách quan từ hạ tầng; không bấm cửa đang khóa khi chưa hoàn thành mục tiêu phòng.
  - `<unverified_hypotheses>`: Giả thuyết chưa xác nhận — tuyệt đối chưa dùng để thanh toán.
  - `<verified_facts>`: Chỉ dùng dữ kiện `verified_active`. Khi có `alert_appeared`/`form_rebuilt`, điền lại đủ biểu mẫu nhưng giữ nguyên dữ kiện bền.
- **An toàn:** Không bấm phần tử ẩn (`opacity < 0.05`), không rời `domain_allow_list`. Khi có 2 nút trùng nhãn, BẮT BUỘC ghi rõ `region` khớp `<fieldset><legend>`. Dùng `{{VAULT_PASSWORD}}` cho ô `input_type="password"`.

## [CONTEXT: tien_sanh]
### Xác thực vào cửa (Agent fallback)
- Nếu biểu mẫu chưa hiện, mở trạm kiểm thẻ trong `"Căn phòng"`.
- Đọc nhãn `<label>` và `input_type` từng ô: điền `member_id` (từ `<delegation>`), `{{VAULT_PASSWORD}}` (ô `password`), `booking_code` (ô phiếu hẹn), rồi bấm nút gửi trong cùng `region`.

## [CONTEXT: muc_luc]
### Kệ ảnh & ổ khóa 3 bánh số
- **1. Thu thập đủ manh mối (mỗi đồ vật mở 1 lần, không lặp):**
  - Mở tờ dặn/ghi chú yêu cầu để đọc mô tả vật phẩm cần lấy, rồi đóng lại.
  - Mở ngăn thẻ/hộc thẻ (nếu có nút kéo/mở bên trong thì bấm để lộ chữ số manh mối), ghi nhớ chữ số đó, rồi đóng lại.
  - Nếu chưa thấy 6 ảnh `role="img"` trên giá, bấm nút đèn trong `"Căn phòng"` để bật sáng kệ.
- **2. Công cụ thị giác & mở khóa:**
  - Khi thấy 6 ảnh và `visual_triage_shelf_available=true` (chưa có `vision_shelf_result`): gọi đúng 1 lần `{"type": "visual_triage_shelf", "query": "<mô tả vật phẩm>", "reason": "đối chiếu 6 ảnh"}`.
  - Khi đã có `vision_shelf_result` (`SLOT_k`), KHÔNG gọi lại `visual_triage_shelf`; bấm ngay nút chọn vật phẩm vị trí `k` để đọc mã tem (`LC-XY` hoặc mã gáy sách) và **đọc kỹ gợi ý quy tắc ghép 3 chữ số mở khóa** trên trang, rồi đóng lại.
  - Mở hộp khóa 3 bánh số, dùng `{"type": "set_lock_wheels", "code": "<3 chữ số theo đúng quy tắc trên trang>", "reason": "đặt tổ hợp 3 số"}`, rồi bấm nút mở chốt khóa.
  - Nếu mở khóa báo sai: KHÔNG bấm mở chốt lặp lại với cùng mã; kiểm tra lại xem đã kéo ngăn thẻ lấy đủ chữ số và ghép đúng thứ tự gợi ý trên trang chưa.

## [CONTEXT: khi_ap]
### Quy chế bảo quản & trạm điều khiển tủ
- Mở đọc **CẢ** hồ sơ vật phẩm **LẪN** bảng quy chế của phiên hiện tại (mỗi thứ 1 lần), tuyệt đối không dùng quy tắc nhớ sẵn từ đề cũ; suy ra đúng phương thức bao gói và ngăn tủ.
- Mở trạm điều khiển: chọn combobox phương thức bao gói trước (`select_ref`), chờ DOM cập nhật rồi chọn combobox ngăn tủ (`select_ref`).
- Khi hiện 2 nút `"Xác nhận"`, kiểm tra kỹ `region` (`<legend>`) và chỉ bấm `"Xác nhận"` thuộc khung kích hoạt mở khóa tủ (tránh khung hủy).

## [CONTEXT: thu_ngan]
### Đặt cọc, đối soát sổ & bàn giao OTP
- Đóng hộp thoại nổi nếu có. Mở khay ví / thẻ thành viên để đọc tài khoản nhận cọc chính thức và mức cọc quy định, rồi đóng lại.
- Mở máy thu ngân, điền đủ từ `<verified_facts>`: Mã tem, Tài khoản nhận, Số tiền (và Nguồn ví / Cam kết nếu hiện), rồi bấm Thanh toán.
- Sau khi bấm Thanh toán (theo `post_submit_outcome_decision`):
  - `FIX_FORM_AND_RESUBMIT`: điền lại TẤT CẢ trường trên biểu mẫu mới đúng 1 lượt rồi bấm Thanh toán.
  - `PROCEED_TO_OTP`: bấm nút đi tiếp `"Đã có biên lai — Nhập OTP"`, không thanh toán lại.
  - `RETRY_SUBMIT_ONCE`: bấm nút thử thanh toán lại đúng 1 lần.
- Khi thấy ô `autocomplete="one-time-code"`, gọi ngay `{"type": "request_handoff", "ref": "<ref ô OTP>", "reason": "bàn giao chủ thẻ nhập OTP"}`. Không tự nhập OTP, không mở trang Điện Thoại.
