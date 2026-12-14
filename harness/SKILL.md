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
  - Mở tờ dặn/ghi chú yêu cầu để đọc **NGUYÊN VĂN** mô tả vật phẩm cần lấy, rồi đóng lại.
  - Mở ngăn thẻ/hộc thẻ (bấm nút kéo/mở bên trong nếu chưa hiện chữ số manh mối), ghi nhớ chữ số đó (`drawer_digit`), rồi đóng lại.
  - Nếu chưa thấy 6 ảnh `role="img"` trên giá, bấm nút đèn trong `"Căn phòng"` để bật sáng kệ.
- **2. Công cụ thị giác, kiểm chứng ảnh cận cảnh & mở khóa:**
  - Khi thấy 6 ảnh và `visual_triage_shelf_available=true` (chưa có `vision_shelf_result`): gọi đúng 1 lần `{"type": "visual_triage_shelf", "query": "<CHÉP NGUYÊN VĂN 100% mô tả từ Tờ dặn>", "reason": "đối chiếu 6 ảnh"}`.
  - Khi đã có `vision_shelf_result` (`SLOT_k`) kèm ảnh chụp kệ sách (hàng trên trái→phải: vị trí 1, 2, 3; hàng dưới trái→phải: vị trí 4, 5, 6): KHÔNG gọi lại `visual_triage_shelf`; đối chiếu ảnh chụp kệ sách với nguyên văn Tờ dặn rồi bấm chọn vị trí khớp nhất.
  - Khi mở **Cận cảnh ấn bản** (có ảnh bìa lớn đính kèm): đối chiếu trực quan từng chi tiết bìa sách với nguyên văn Tờ dặn (màu bìa, biểu tượng giữa, dấu sáp, băng dán/hư hại) rồi bấm `"Cất lại: ..."`. Nếu là bẫy/không khớp, KHÔNG mở khóa bằng mã đó mà bấm kiểm tra vị trí khớp khác trên kệ!
  - Khi đã xác nhận đúng ấn bản (mã tem `LC-XY` khớp ảnh bìa) và có đủ `drawer_digit` (`D`), mở hộp khóa 3 bánh số; CHỈ sau khi nhìn thấy `Bánh số 1: tăng`, dùng `{"type": "set_lock_wheels", "code": "<3 chữ số theo đúng quy tắc trên trang>", "reason": "đặt tổ hợp 3 số"}` (KHÔNG tự bấm lẻ từng nút tăng/giảm), sau đó bấm nút mở chốt khóa.
  - Nếu mở chốt khóa bị từ chối: đóng hộp khóa ngay (`"Cất lại: ..."`), xem ảnh chụp kệ 6 sách để chọn lại đúng vị trí khác khớp Tờ dặn (tránh vị trí/mã đã thử sai), đọc mã tem mới rồi thử mở khóa lại (tuyệt đối không thử sai tới lần thứ 3).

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
