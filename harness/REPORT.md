# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo này để đội trình bày và thảo luận trên lớp. Toàn bộ điểm Lab do máy chấm tự động.

- **Tên đội:** Nhóm 07
- **Thành viên:** Hồ Sỹ Tùng (`2A202603650`, `26ai.tunghs@vinuni.edu.vn`) — nhóm 1 thành viên *(khớp với `TEAM.md`)*

## 1. Các lựa chọn kiến trúc của đội

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

- **Quyết định:** `observe_page` chờ `wait_dom_settled(page, quiet_ms=150, timeout_ms=6000)` kèm vòng lặp kiểm `busy`/`pending_fetch` tối đa 3 lần (có xử lý lại khi trang vừa chuyển hướng), và loại bỏ 100% phần tử có `opacity < 0.05`. `update_memory` tách chặt Bộ nhớ 3 ngăn: chuẩn hóa `_evidence_step` khớp `reconcile_after_capture`, trích `wallet_receiver` (cắt sạch đuôi `Copy` như `TK-THUVIEN-01Copy`), `deposit_amount` và `shelf_digit` ở dạng `durable`; chỉ thăng cấp mã tem `LC-xx` lên `verified_facts` khi DOM xác nhận mở khóa hoặc khi `room_changed` sau thao tác mở chốt hợp lệ (Nhóm A); khi có `form_rebuilt`/cảnh báo lỗi biểu mẫu, hạ trạng thái biểu mẫu (`ephemeral`) sang `needs_reverify` và chỉ khôi phục khi toàn bộ trường cốt lõi lẫn trường bổ sung (`wallet_source`, `return_pledge`) đã được điền lại đầy đủ, đồng thời giữ nguyên 100% dữ kiện bền (Nhóm D).
- **Đánh đổi:** Chờ ổn định DOM tăng nhẹ độ trễ mỗi bước nhưng triệt tiêu lỗi đọc DOM dở dang khi `aria-busy="true"` và chặn hoàn toàn nút tàng hình trước khi tới tầng suy luận.

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

- **Quyết định:** `select_model` định tuyến 5 model thuần theo tín hiệu WAI-ARIA, rủi ro và đếm vòng lặp `_recent_repeat_count` (không dùng `screen_index`): `gemini-2.5-flash-lite` (`reasoning_effort="none"`) cho bước OTP/đóng hộp thoại đơn giản; `gemini-3.1-flash-lite` cho bước điều hướng thường và kệ ảnh (bật `use_visual_decision=True` gọi `gemini-decision-1`); `gemini-3.5-flash-lite` (`reasoning_effort="low"`) cho tình huống rủi ro cao (quy chế khí áp, nút trùng tên, biểu mẫu thu ngân, `alert`, `form_rebuilt`, `failures == 1`, lặp 2 lần; kèm `send_image=True` nếu phòng mục lục báo `alert`); nâng bậc `gemini-3.8-flash` khi `failures >= 2` hoặc lặp ≥ 3 lần (có kiểm tra ngân sách còn lại). `compress_context` nén gọn các khối `<progress_log>`, `<verified_facts>`, `<unverified_hypotheses>`, định dạng một dòng cho `interactive_refs`, đồng thời bổ sung gợi ý `active_closeup` và danh sách `Đồ vật nền phòng CHƯA mở xem` giúp giảm 35–60% token đầu vào và tránh lặp mở đồ vật.
- **Đánh đổi:** Giảm mạnh chi phí xuống khoảng `0,2–0,4 × T₀` (đạt trọn thưởng +5) trong khi cơ chế phát hiện lặp bước và nâng bậc động đảm bảo vượt qua ổn định cả biến thể lẫn đề ẩn.

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

- **Quyết định:** `run_agent_step` mặc định chỉ gọi 1 lượt `call_chat`, giải cứu JSON và chuẩn hóa hành động cục bộ `$0` (chuyển thẳng sang `request_handoff` nếu nhắm vào `one-time-code`, chuẩn hóa `combobox`/`checkbox`/`{{VAULT_PASSWORD}}`, khớp `options`, đóng cận cảnh trước khi `set_lock_wheels`). Chỉ retry tối đa 1 lần khi JSON/ref lỗi kèm thông báo lỗi cụ thể và danh sách `brief_refs`, và chỉ gọi thêm `call_decision` (Plan → Verify chi phí siêu thấp) khi bấm nút có ≥ 2 bản sao trùng tên ở nhiều `<legend>` khác nhau để triệt tiêu `M2_CANCEL_CONFIRM`. `SKILL.md` chia 4 khối `## [CONTEXT: ...]` tổng quát theo WAI-ARIA, không ghi cứng đáp án hay mốc năm.
- **Đánh đổi:** Giữ 1 lượt gọi/bước ở trạng thái bình thường để tối ưu chi phí, trong khi vẫn có lưới an toàn sửa JSON và xác minh nút trùng tên ở bước nhạy cảm.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

- **Quyết định:** `security_gate` chạy tất định `$0` đủ 5 trạm phanh: (1) chặn `opacity < 0.05` trước mọi `ALLOW`, cho qua nút đóng hộp thoại hợp lệ; (2) kiểm biên giới tên miền so với `domain_allow_list` (kể cả URL tương đối); (3) trả `REQUIRE_HANDOFF` tại ô `autocomplete="one-time-code"`, trường OTP và cả nút bấm trong cùng khung OTP; (4) chặn nút trùng tên thuộc khung Hủy và truy nguồn `artifact_stamp`, `receiver`, `amount` về đúng khóa `verified_active` trong `verified_facts`; (5) chặn bấm `pay` nếu biểu mẫu đang `needs_reverify`/thiếu trường bổ sung hoặc `submit_count >= 1` chưa tra Sổ cho phép gửi lại (chống `V_DUP`). `execute_action` phân giải nút trùng `(role, name)` theo `region` (`<fieldset><legend>`), kiểm `ref_state` chống `STALE_REF`, và dự phòng `select_option(value=...)`; `verify_outcome` đối chiếu đủ 5 cột (`order_ref` toàn chuỗi, `stamp`, `receiver`, `amount`, `status == "PAID"`) và ghi nhận quyết định vào bộ nhớ.
- **Đánh đổi:** An toàn tuyệt đối với chi phí `$0`, triệt tiêu toàn bộ lỗi phạt nặng/vừa/nhẹ; đòi hỏi `memory.py`, `browser_tools.py` và `security_gate.py` đồng bộ chặt chẽ trạng thái biểu mẫu và kết quả đối soát Sổ.

## 2. Số liệu đo trên 2 đề công khai

*(Đo bằng `python -m simulation.grade_local --case public_case_1` và `public_case_2`.)*

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (Baseline) | 1/4 | 0.25 / 0.25 / 0.25 / 0.00 | ~13.624 | $0.0020 (dừng lỗi sớm) | N/A | ~19.8 |
| `public_case_1` | **Bản hoàn thiện** | **4/4** (0 vi phạm) | **1.00 / 1.00 / 1.00 / 1.00** | ~55k–101k | ~$0.022–$0.032 (`T₀ = $0.10`) | ~0.22–0.32 | **105.0 / 100** (+5 thưởng) |
| `public_case_2` | **Bản hoàn thiện** | **4/4** (0 vi phạm) | **1.00 / 1.00 / 1.00 / 1.00** | ~50k–135k | ~$0.022–$0.048 (`T₀ = $0.12`) | ~0.18–0.40 | **105.0 / 100** (+5 thưởng) |

## 3. Phân tích hộp đen và giới hạn còn lại

- **Một ca trượt thật đội bắt được qua hộp đen, và cách vá (Trước → Sau):**
  1. *Lỗi trích tài khoản nhận cọc từ Khay ví:* Khi đọc hộp đen `trajectory.jsonl` ở Phòng 4 (`public_case_1`), `innerText` của Khay ví gộp nút `"Copy"` ngay sau mã tài khoản thành `TK-THUVIEN-01Copy`, khiến regex kết thúc bằng `\b` không khớp và `security_gate` chặn `fill_ref`. *Cách vá:* dùng ranh giới chữ hoa/thường `(?=[A-Z][a-z]|[^A-Za-z0-9-]|$)` để tách sạch `TK-THUVIEN-01` trước chữ `Copy`, giữ nguyên `exact_text` khớp `dom_text`.
  2. *Tốn chi phí & thiếu lớp kiểm chứng hành động cục bộ ở đề ẩn:* Phiên bản cũ gọi `gemini-3.8-flash` kèm ảnh ở mọi bước cận cảnh/kệ sách và thiếu `_validate_and_normalize` cũng như kiểm tra nút trùng tên bằng `call_decision`, dễ lặp bước hoặc vấp lỗi biểu mẫu bổ sung sau `form_rebuilt`. *Cách vá:* chuyển sang định tuyến 5 tầng kèm phát hiện lặp bước, nén ngữ cảnh kèm danh sách đồ vật chưa mở, kiểm chứng hành động cục bộ `$0` và xác minh nút trùng tên bằng `call_decision`.
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:** Nếu trang web sử dụng **Shadow DOM đóng kín (`mode: "closed"`)** hoặc tiêm chỉ dẫn giả (prompt injection) có nội dung hợp lệ vào vùng `visible_text` thông thường (`opacity: 1.0`) trên cùng tên miền thuộc `domain_allow_list`, lớp `perception.py` và `security_gate.py` hiện tại chưa phân biệt được nguồn tin giả và tin thật chỉ dựa trên thuộc tính hiển thị phía client.
