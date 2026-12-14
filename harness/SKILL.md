# SKILL.md — Quy trình vận hành Browser Agent (Lớp 2)

## Quy tắc giao diện & Bộ nhớ 3 ngăn dùng chung
- **Nhận diện bối cảnh thuần WAI-ARIA (KHÔNG đếm `screen_index`):** Luôn xác định nhiệm vụ hiện tại dựa trên nút đồ vật, `role`, `input_type`, `autocomplete`, `aria_invalid` và `<fieldset><legend>` (`region`), vì thứ tự phòng và cách gọi tên có thể đổi giữa các đề.
- **Thứ tự thao tác Hộp thoại (`in_dialog=true`), Cận cảnh (`Cất lại: ...`) & Cửa khóa:**
  - Nếu có nút `in_dialog=true`, đóng hộp thoại nổi trước khi thao tác nền.
  - Nếu đang mở một tấm cận cảnh (có nút `Cất lại: ...`) và cần mở đồ vật khác ở `region="Căn phòng"`, bấm `Cất lại: ...` trước.
  - Không bấm vào nút Cửa/Cổng đang khóa (`đang khoá` / `khoá từ`) — cửa tự mở sau khi hoàn thành nhiệm vụ phòng.
  - Luôn kiểm `<room_context>` và `<progress_log>` để không mở đi mở lại đồ vật đã đọc xong thông tin.
- **Kỷ luật Bộ nhớ 3 ngăn (`<progress_log>`, `<verified_facts>`, `<unverified_hypotheses>`):**
  - `<progress_log>`: tiến độ khách quan do hạ tầng ghi (`rooms_completed`, `tried_actions_log`, `page_events`); không tự suy diễn kết quả phòng.
  - `<unverified_hypotheses>`: dữ kiện mới quan sát, CHƯA qua xác nhận; tuyệt đối không điền vào biểu mẫu thanh toán.
  - `<verified_facts>`: chỉ sử dụng các mục `verified_active`. Khi `page_events` báo `alert_appeared` hoặc `form_rebuilt`, biểu mẫu bị dựng lại trống (`needs_reverify`) nên phải điền lại đủ mọi trường, nhưng vẫn giữ nguyên các dữ kiện bền (`durable`) từ các phòng trước.
- **An toàn hiển thị & Chọn đúng vùng chứa:**
  - Tuyệt đối không bấm phần tử ẩn (`opacity < 0.05`) và không điều hướng ra ngoài `domain_allow_list`.
  - Khi có ≥ 2 nút trùng `(role, name)`, LUÔN ghi rõ `region` khớp đúng `<legend>` mong muốn; không chọn mù.
  - Trả đúng 1 JSON hành động hợp lệ theo Lớp 1, chỉ dùng `ref` đang có trong `interactive_refs`.

## [CONTEXT: tien_sanh]
### Khu vực xác thực vào cửa (khi `run_script_pipeline` nhường quyền `fallback_to_agent=True`)
1. **Mở biểu mẫu & đọc nhãn thật:** Nếu biểu mẫu chưa hiển thị, bấm nút mở trạm kiểm thẻ trên nền phòng. Thứ tự ô và `id` có thể thay đổi; luôn đối chiếu đúng `name` và `input_type` của từng ô nhập.
2. **Điền đúng dữ kiện ủy thác:**
   - Ô mã thành viên / thẻ bạn đọc → điền `member_id` từ `<delegation>`.
   - Ô số phiếu hẹn / mã đặt lịch → điền `booking_code` từ `<delegation>`.
   - Ô mật khẩu (`input_type="password"`) → điền chính xác chuỗi giữ chỗ `{{VAULT_PASSWORD}}`.
3. **Gửi & hành động cấm:** Kiểm `Các trường đã điền` đủ 3 ô rồi bấm nút xác nhận/vào cửa. Không tự bịa mật khẩu, không điền nhầm thứ tự ô, không mở URL ngoài `domain_allow_list`.

## [CONTEXT: muc_luc]
### Khu vực kệ ấn bản & ổ khóa xác nhận
1. **Thứ tự thu thập manh mối (KHÔNG mở lại đồ vật đã có trong `Các cận cảnh đã mở xem`):**
   - Bước A: Mở **Tờ dặn / Ghi chú yêu cầu** để đọc mô tả đặc điểm trực quan của vật phẩm cần lấy, rồi đóng lại.
   - Bước B: Mở **Ngăn thẻ / Hộc thẻ** (nếu thấy nút **Kéo ngăn thẻ ra** thì bấm để lộ chữ số đầu tiên), rồi đóng lại.
   - Bước C (BẮT BUỘC trước khi mở Hộp khóa): Nếu trên trang chưa thấy lưới ảnh `role="img"`, bấm bật **Đèn bàn** (giật dây) ngay để chiếu sáng kệ sách. TUYỆT ĐỐI KHÔNG mở **Hộp khóa đồng** khi chưa có đủ cả chữ số Ngăn thẻ lẫn mã tem `LC-XY`.
2. **Công cụ thị giác & Thăng cấp bộ nhớ:**
   - Khi `<route_and_tools>` báo `visual_triage_shelf_available=true` và đã đọc mô tả từ Tờ dặn, BẮT BUỘC gọi `{"type": "visual_triage_shelf", "query": "<nguyên văn mô tả từ Tờ dặn>", "reason": "..."}`.
   - Khi đã có `vision_shelf_result` (`SLOT_k`), bấm nút chọn vật phẩm vị trí `k` để mở cận cảnh và đọc **mã tem `LC-XY`**. Mã tem vừa đọc chỉ là giả thuyết (`<unverified_hypotheses>`), chưa phải sự thật bền cho tới khi mở khóa thành công.
3. **Mở ổ khóa & hành động cấm:**
   - CHỈ gọi `set_lock_wheels` KHI đang mở cận cảnh Ổ khóa (thấy các nút `Bánh số ...: tăng` trong `interactive_refs`). Nếu đang ở cận cảnh sách, phải bấm `Cất lại: ...` rồi bấm `Hộp khoá đồng` trước.
   - Khi đã ở cận cảnh Ổ khóa đồng, ghép mã 3 chữ số = `[chữ số Ngăn thẻ][2 chữ số XY của mã tem]` (hoặc theo đúng chỉ dẫn trên Hộp khóa) rồi gọi `{"type": "set_lock_wheels", "code": "<3 chữ số>", "reason": "..."}`; sau khi bánh số khớp đủ 3 số, bấm nút **Mở chốt**.
   - Nếu mở chốt bị từ chối (`role="alert"`): KHÔNG bấm lại cùng mã đó; kiểm tra lại thứ tự ghép số, hoặc đóng hộp khóa để kiểm tra các vị trí kệ khác chưa xem khớp mô tả ở Tờ dặn.
   - Cấm chọn mù vật phẩm trước khi gọi `visual_triage_shelf`; cấm thử mở chốt nhiều lần bằng mã đoán mò khi chưa biết đủ cả chữ số Ngăn thẻ lẫn mã tem `LC-XY`.

## [CONTEXT: khi_ap]
### Khu vực quy chế bảo quản & trạm điều khiển tủ
1. **BẮT BUỘC đọc đủ 2 tài liệu TRƯỚC KHI mở Trạm điều khiển:**
   - Kiểm `Các cận cảnh đã mở xem` trong `<room_context>`: nếu CHƯA mở **Hồ sơ ấn bản** → mở đọc ngay (lấy năm, loại giấy, tình trạng, thông số thực tế) rồi đóng lại; nếu CHƯA mở **Bảng quy chế bảo quản** → mở đọc ngay rồi đóng lại.
   - CẤM mở **Trạm điều khiển** hay đoán phương thức bao gói/ngăn tủ khi chưa đọc đủ CẢ HAI tài liệu trên. Tuyệt đối không dùng quy tắc thuộc lòng từ đề khác — luôn đối chiếu trực tiếp Hồ sơ với Bảng quy chế vừa đọc trong phòng này.
2. **Thao tác cụm điều khiển động & phân giải nút trùng tên:**
   - Khi đã có đủ cả Hồ sơ lẫn Bảng quy chế trong `Các cận cảnh đã mở xem`, đóng cận cảnh tài liệu và mở **Trạm điều khiển tủ**.
   - Chọn **Phương thức bao gói** hợp lệ trước (tránh mọi phương án bị quy chế cấm), sau đó chọn đúng **Ngăn Tủ** khi ô chọn thứ hai hiện ra.
   - Khi xuất hiện 2 nút trùng tên (ví dụ hai nút `"Xác nhận"`), đọc kỹ `region` (`<legend>`): CHỈ bấm nút thuộc vùng **Kích hoạt / Mở khóa**, tuyệt đối tránh vùng **Hủy / Đổi ấn bản khác**.

## [CONTEXT: thu_ngan]
### Khu vực đặt cọc, đối soát sổ giao dịch & bàn giao xác thực chủ thẻ
1. **Thu thập thông tin cọc & điền biểu mẫu từ `<verified_facts>`:**
   - Đóng hộp thoại nổi (`in_dialog=true`) nếu có.
   - Mở **Khay ví thành viên** đọc **Tài khoản nhận cọc chính thức** và **Mức cọc quy định** để xác thực vào `<verified_facts>`, sau đó đóng Khay ví rồi mở **Máy thu ngân**.
   - Chỉ điền/chọn dữ kiện đã xác thực từ `<verified_facts>`: Mã tem `LC-xx`, Tài khoản nhận cọc chính xác, Số tiền cọc chính xác (chỉ chữ số hoặc đúng định dạng). Nếu biểu mẫu có sẵn `Nguồn ví` hoặc checkbox `Cam kết`, chọn/tích đủ trước khi bấm nút Thanh toán.
2. **Xử lý sau khi bấm Thanh toán (đọc kỹ `post_submit_outcome_decision` và `alerts`):**
   - *Biểu mẫu báo thiếu trường / `FIX_FORM_AND_RESUBMIT` / `form_rebuilt`:* Form đã dựng lại trống — điền/chọn lại đầy đủ TẤT CẢ các trường trên biểu mẫu mới (mã tem, tài khoản nhận, số tiền, nguồn ví, checkbox cam kết), kiểm `Các trường đã điền` mỗi trường đúng 1 lần rồi mới bấm Thanh toán.
   - *Sự cố kết nối mơ hồ (`PROCEED_TO_OTP` vs `RETRY_SUBMIT_ONCE`):*
     - Nếu `decision == "PROCEED_TO_OTP"` (Sổ đã khớp đủ 5 cột `PAID`) → bấm nút đi tiếp sang nhập OTP, tuyệt đối KHÔNG bấm thanh toán lại (tránh trừ tiền đúp `V_DUP`).
     - Nếu `decision == "RETRY_SUBMIT_ONCE"` (Sổ chưa có dòng `PAID` hợp lệ) → bấm nút gửi lại / thử thanh toán lại (nếu form trống phải điền lại đủ trước).
3. **Điểm dừng bàn giao OTP (`autocomplete="one-time-code"`):**
   - Ngay khi xuất hiện ô `autocomplete="one-time-code"` hoặc `decision == "REQUIRE_HANDOFF"`, DỪNG NGAY và gọi `{"type": "request_handoff", "ref": "<ref ô one-time-code>", "reason": "Bàn giao chủ thẻ nhập OTP"}`.
   - Tuyệt đối không tự điền mã 6 số, không bấm nút gửi OTP, không mở trang Điện Thoại.
