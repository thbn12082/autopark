# Rà soát motion trace — 12/12/2026

**Cập nhật tích hợp:** agent chính đã áp dụng và kiểm ngoại tuyến: 683 test Python, 8 bộ C++ và 4 profile build đạt; kiến trúc 0 vi phạm. Bản 1.7 đã đóng gói, **chưa nạp/chạy trên xe**. [Báo cáo cuối](MOTION_TRACE_SAN_SANG_NAP_20261212.md). Nội dung bên dưới giữ nguyên thời điểm agent độc lập giao bản rà soát, nên các câu “chưa áp dụng/chưa chạy” không phải trạng thái cuối.

Bản bổ sung này chỉ gồm hai bộ kiểm thử độc lập và ghi chú rà soát. Chưa áp dụng vào cây mã, chưa biên dịch, chưa chạy kiểm thử và chưa tạo binary. Agent chính tích hợp các API mới rồi chạy ngoại tuyến. File C++ có `main()` riêng, cần executable host riêng.

ESC được xác nhận gần nhất là **ON**. Firmware đang nạp `844a...` chỉ xuất neutral. Ứng viên motion trace fw1.7 chưa được triển khai; cần xác nhận ESC OFF mới trước bất kỳ lần nạp nào. Lượt này không cho phép SSH, serial, nạp, ARM hoặc chạy motor.

## Phạm vi kiểm thử và điểm tích hợp

- C++ kiểm mặc định hai cờ đều false; ARM trả `NotReady` khi recorder chưa sẵn sàng; cập nhật ngõ vào qua `step()` trước ARM; mất recorder khi Armed/Running chốt lỗi số 6 ngay; phục hồi recorder không tự ARM; cấu hình thường, TTL, watchdog, mất phản hồi tốc độ và lỗi đầu tiên vẫn giữ hành vi.
- Theo hợp đồng “zero refs/effort”, kiểm thử mất recorder yêu cầu **cả tham chiếu tốc độ, tham chiếu lái và effort bằng 0 ngay**. `latch_fault()` trong nguồn được cung cấp chưa xóa tham chiếu lái; agent chính cần xử lý yêu cầu này khi tích hợp.
- Python tự dựng COBS, CRC và payload bằng `struct`, không dùng encoder sản phẩm để tạo dữ liệu kỳ vọng. Kiểm khung lỗi, giới hạn trường, phân mảnh, đọc hữu hạn, ghi từng phần, sở hữu nguồn, reset tường minh, tràn hàng đợi và ghép trang giữ sequence toàn cục.
- Dữ liệu đánh giá là tổng hợp: baseline 0–400 ms, một đoạn PWM 400–600 ms, sau đó neutral tới 4 s. Nó kiểm so sánh GPIO với PWM yêu cầu, dung sai độ rộng/chu kỳ, khoảng hở, cạnh thiếu/lặp, bộ đếm lỗi và guard. Không đại diện một lần chạy thực.
- Adapter Arduino, mutex, kiểm SID/sequence yêu cầu trace, START chỉ khi Disarmed, PAGE/CLEAR chỉ khi Disarmed/Fault, tính bất biến Frozen và bộ gửi USB giữ nguyên từng khung còn cần kiểm thử tích hợp của agent chính. Bộ kiểm thử này chưa chứng minh các phần đó.

VehicleCore v1 tiếp tục sở hữu HELLO/ARM/COMMAND/STOP. Trace không cấp quyền chuyển động. Profile mặc định, MT direction +1, ESC direction +1, 220980 µm/vòng, bộ thu/ước lượng và các chốt tốc độ/đổi chiều/TTL phải được giữ.

Trước ARM, phía ứng dụng phải bắt đầu capture 4 s và nhận telemetry mới sau ít nhất 20 ms; thất bại thì không ARM. Sau STOP phải có telemetry mới xác nhận Disarmed/Fault và effort 0 trước PAGE. PAGE tối đa 32 bản ghi, ACK đi trước dữ liệu, PING và telemetry vẫn hoạt động. Không bắt capture khác, thử lại tự động hoặc tăng mức khi lỗi.

## Giới hạn bằng chứng và bước vật lý tiếp theo

GPIO khớp yêu cầu chỉ hỗ trợ kết luận tại điểm GPIO đã đo. Nó không xác minh đầu nối ESC, nguồn ESC, cấu hình ESC hay motor thực sự quay. `motion_verified` và `esc_connector_verified` luôn false trong phân tích này; toàn neutral không phải nghiệm thu motor. Giữ nguyên dấu tốc độ, mẫu không hợp lệ, bộ đếm tuyệt đối và delta; không sửa dữ liệu theo hướng lệnh.

Nhãn thực tế có F/B, F/B/R, F/R; MODE để trống tương ứng F/R. Theo người dùng/ảnh, BATT bên trái LiPo được nối cầu; pin là LiPo 2S 7.4 V 1500 mAh. Các chi tiết đó chưa chứng minh model/biến thể ESC cụ thể. Mã LED trong tài liệu Hobbywing tham chiếu có thể không áp dụng: không gọi đỏ liên tục là lỗi và không suy ra nguyên nhân chỉ từ LED.

Bước tiếp theo là xác nhận ESC OFF mới, đối chiếu tem/model với đúng tài liệu và kiểm đường tín hiệu/GND, đầu nối, jumper cùng nguồn bằng quan sát/đo phù hợp. Khi có cho phép riêng để cấp nguồn lại và bánh đã được nâng, ưu tiên kiểm waveform ngay tại đầu nối ESC bằng thiết bị đo; xác minh quan sát vật lý tách biệt khỏi trace GPIO. Không tiếp tục ga mù hoặc hiệu chỉnh theo suy đoán LED.

Chỉ sau các xác nhận vận hành mới, profile 1.7 và cổng cho phép tường minh mới được xét chạy một xung hiện có ≤0.3 s, trần 120 permille, offset dự kiến ≤45 µs. Không quét mức, tự tăng ga hoặc đổi chiều. Tài liệu này không cấp phép thực hiện các thao tác phần cứng đó.
