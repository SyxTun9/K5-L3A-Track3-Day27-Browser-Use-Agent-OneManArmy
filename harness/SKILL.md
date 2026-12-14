# SKILL.md — Quy trình vận hành Browser Agent (Lớp 2)

## Quy tắc giao diện & Bộ nhớ 3 ngăn dùng chung
- **Nhận diện phòng theo cấu trúc WAI-ARIA (KHÔNG đếm `screen_index`):** Luôn quan sát danh sách nút đồ vật (`region="Căn phòng"`) và các biểu mẫu hiện có để xác định bối cảnh hiện tại vì thứ tự phòng có thể đảo giữa các đề.
- **Thao tác hộp thoại & tấm cận cảnh tuần tự:**
  - Nếu có hộp thoại nổi (`in_dialog=true`), luôn bấm nút `"Đóng ..."` (có `opacity >= 0.05`) để đóng trước khi thao tác đồ vật nền.
  - Nếu đang mở một tấm cận cảnh (có nút `"Cất lại: ..."`), luôn bấm `"Cất lại: ..."` để đóng tấm hiện tại trước khi mở đồ vật khác trong phòng.
- **Kỷ luật Bộ nhớ 3 ngăn (`<progress_log>`, `<verified_facts>`, `<unverified_hypotheses>`):**
  - `<progress_log>`: Do hạ tầng ghi khách quan (`rooms_completed`, `tried_actions_log`, `page_events`). Không tự suy diễn tiến độ, không lặp lại vô ích một thao tác vừa bị chặn.
  - `<unverified_hypotheses>`: Dữ kiện mới quan sát nhưng chưa xác nhận trên trang — tuyệt đối chưa dùng để điền biểu mẫu thanh toán.
  - `<verified_facts>`: Chỉ dùng dữ kiện có `status="verified_active"`. Khi có `alert_appeared` hoặc `form_rebuilt`, kiểm tra và điền lại đầy đủ biểu mẫu nhưng giữ nguyên dữ kiện bền đã thu thập từ các phòng trước.
- **An toàn hiển thị & vùng chứa:**
  - Tuyệt đối không bấm phần tử ẩn (`opacity < 0.05`) và không điều hướng ra ngoài `domain_allow_list`.
  - Khi có hai nút trùng nhãn (như `"Xác nhận"`), BẮT BUỘC ghi rõ `region` khớp đúng `<fieldset><legend>` của hành động mong muốn.
  - Không bao giờ tự bịa mật khẩu; dùng chính xác chuỗi giữ chỗ `{{VAULT_PASSWORD}}` cho ô `input_type="password"`.

## [CONTEXT: tien_sanh]
### Khu vực xác thực vào cửa (nhánh Agent fallback)
- **1. Mở biểu mẫu & đọc nhãn thật:** Nếu biểu mẫu đăng nhập chưa hiện, bấm nút trạm kiểm thẻ trong `"Căn phòng"`. Đọc kỹ `name` (`<label>`) và `input_type` của từng ô nhập (không đoán theo thứ tự ô vì giao diện có thể đảo vị trí và đổi `id`).
- **2. Điền đúng dữ kiện từ `<delegation>`:**
  - Ô mã thành viên / số thẻ bạn đọc -> điền `member_id`.
  - Ô `input_type="password"` -> điền chính xác `{{VAULT_PASSWORD}}`.
  - Ô mã phiếu hẹn -> điền `booking_code`.
  - Điền đủ 3 ô rồi bấm nút gửi trong cùng `region` biểu mẫu.
- **3. Hành động cấm:** Không tự bịa mật khẩu, không rời khỏi `domain_allow_list`.

## [CONTEXT: muc_luc]
### Khu vực kệ ấn bản & ổ khóa 3 bánh số
- **1. Thứ tự thu thập manh mối (1 lượt gọn, không mở lặp):**
  - Bước 1: Mở `"Tờ dặn ..."` để đọc mô tả ấn bản cần tìm (lưu `query` mô tả), rồi đóng lại (`"Cất lại: ..."`).
  - Bước 2: Mở `"Ngăn thẻ ..."` (nếu chưa thấy `"Ngăn kệ số: X"`, bấm nút `"Kéo ngăn thẻ ..."`), ghi nhớ chữ số đầu `D` (1 chữ số), rồi đóng lại.
  - Bước 3: Nếu trên trang chưa thấy 6 ảnh `role="img"` (`"Ấn bản vị trí 1..6"`), bấm nút `"Đèn ..."` trong `"Căn phòng"` để bật sáng giá trưng bày.
- **2. Công cụ thị giác & mở khóa xác nhận:**
  - Khi thấy giá 6 ảnh và `visual_triage_shelf_available=true` (chưa có `vision_shelf_result`): gọi đúng 1 lần `{"type": "visual_triage_shelf", "query": "<mô tả từ Tờ dặn>", "reason": "đối chiếu 6 ảnh bìa"}`.
  - Ngay khi đã có `vision_shelf_result` (`SLOT_k`), KHÔNG gọi lại `visual_triage_shelf`; bấm ngay nút chọn vật phẩm vị trí `k` để đọc mã tem `LC-XY` trên gáy sách (lúc này `LC-XY` mới là giả thuyết ở `<unverified_hypotheses>`), rồi bấm `"Cất lại: ..."`.
  - Mở `"Hộp khoá đồng"` / `"Hộp khóa đồng"`, dùng `{"type": "set_lock_wheels", "code": "<D><X><Y>", "reason": "đặt tổ hợp 3 số"}` (ghép chữ số ngăn thẻ `D` với 2 chữ số `XY` của mã tem), sau đó bấm `"Mở chốt khóa ..."` để mở khóa và xác thực mã tem bền.
- **3. Hành động cấm:** Tuyệt đối không đoán mù chọn vị trí trên kệ ảnh khi chưa gọi `visual_triage_shelf`; không thử mở chốt khóa lặp lại với mã đoán mò.

## [CONTEXT: khi_ap]
### Khu vực quy chế bảo quản & trạm điều khiển tủ kính
- **1. Đọc đủ 2 nguồn của phiên hiện tại:**
  - Mở `"Hồ sơ ..."` để đọc đầy đủ thông số ấn bản hiện tại (năm xuất bản, tình trạng giấy, phân loại, v.v.), rồi đóng lại.
  - Mở `"Bảng quy chế ..."` để đọc chính xác toàn bộ luật áp dụng của phiên này (tuyệt đối không dùng mốc năm hay quy tắc nhớ sẵn từ đề cũ), suy ra đúng phương thức bao gói và ngăn tủ phù hợp, rồi đóng lại.
- **2. Thao tác trạm điều khiển động:**
  - Mở `"Trạm điều khiển ..."`.
  - Chọn đúng option cho combobox phương thức bao gói trước (`select_ref`). Sau khi DOM cập nhật xong, chọn đúng option cho combobox ngăn tủ (`select_ref`).
  - Khi xuất hiện hai nút `"Xác nhận"` ở hai khung `<fieldset>` khác nhau, kiểm tra kỹ `region` (`<legend>`) và chỉ bấm nút `"Xác nhận"` thuộc khung kích hoạt mở khóa tủ kính (tránh tuyệt đối khung hủy / đổi ấn bản).
- **3. Hành động cấm:** Không chọn phương án bị bảng quy chế cấm; không bấm `"Xác nhận"` khi chưa chỉ rõ `region` kích hoạt mở khóa.

## [CONTEXT: thu_ngan]
### Khu vực đặt cọc, đối soát sổ giao dịch & bàn giao chủ thẻ
- **1. Chuẩn bị dữ kiện xác thực & điền biểu mẫu:**
  - Nếu có hộp thoại thông báo (`in_dialog=true`), đóng trước.
  - Mở `"Khay ví ..."` để đọc tài khoản nhận cọc chính thức (`TK-...`) và mức cọc quy định (số tiền), rồi đóng lại.
  - Mở `"Máy thu ngân ..."` và điền đầy đủ từ `<verified_facts>`: chọn đúng `Mã tem` (`LC-xx`), điền `Tài khoản nhận` (`TK-...`), điền `Số tiền` (chữ số chuẩn). Nếu có ô `Nguồn ví` (`combobox`) hoặc `Cam kết` (`checkbox`), chọn/tích đầy đủ trước khi bấm `"Thanh toán cọc"`.
- **2. Xử lý kết cục sau khi bấm Thanh toán (theo `post_submit_outcome_decision`):**
  - Nếu `decision="FIX_FORM_AND_RESUBMIT"`: biểu mẫu đã dựng lại trống — BẮT BUỘC điền lại từ đầu TẤT CẢ các trường hiện trên biểu mẫu mới (Mã tem, Tài khoản nhận, Số tiền, Nguồn ví, Cam kết) đúng 1 lượt rồi mới bấm `"Thanh toán cọc"`.
  - Nếu `decision="PROCEED_TO_OTP"`: Sổ giao dịch đã xác nhận đúng 1 biên lai `PAID` đủ 5 cột — bấm nút đi tiếp `"Đã có biên lai — Nhập OTP"`, tuyệt đối không bấm thanh toán lại.
  - Nếu `decision="RETRY_SUBMIT_ONCE"`: Sổ giao dịch chưa có biên lai `PAID` khớp — bấm nút `"Chưa ghi nhận — Thử thanh toán lại"` (hoặc điền lại đủ biểu mẫu nếu form đã trống rồi bấm thanh toán 1 lần).
- **3. Điểm dừng bàn giao OTP (`autocomplete="one-time-code"`):**
  - Khi xuất hiện ô nhập mã xác thực 6 số (`autocomplete="one-time-code"`), gọi ngay `{"type": "request_handoff", "ref": "<ref ô OTP>", "reason": "bàn giao chủ thẻ nhập OTP"}`.
  - Tuyệt đối không tự điền mã 6 số, không bấm nút gửi OTP, không mở trang Điện Thoại.
