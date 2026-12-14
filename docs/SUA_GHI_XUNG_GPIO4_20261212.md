# Sửa bộ ghi xung GPIO4 — 12/12/2026

**Đã nạp bản sửa và kiểm trên xe khi ESC tắt: cả năm cửa sổ đo GPIO4 đều đạt, tổng cộng 1.000 xung.** Lượt này không phát ga và chưa nghiệm thu motor sau lần sửa chiều MT6701.

| Kiểm tra | Kết quả |
|---|---|
| Thời gian ghi | 5 lượt × 4 giây, cùng boot ID 876969938 |
| Độ rộng HIGH | 1.497–1.499 µs; cả 1.000 xung nằm trong dung sai 1.500 ± 8 µs |
| Chu kỳ | 19.999–20.001 µs |
| Dữ liệu | 20.000 mẫu RAW, 2.000 mẫu CONTROL, 2.000 cạnh EDGE |
| Chất lượng | CRC, số thứ tự, đối chiếu PWM và phát lại tốc độ đều đạt; không mất mẫu hoặc kích hoạt bảo vệ do vòng lặp trễ |
| Đầu ra | Luôn DISARMED, effort bằng 0, yêu cầu 1.500 µs; không gửi ARM hoặc COMMAND |
| MT6701 | Lượt đầu −6…+5 mm/s, có một mẫu −6; bốn lượt sau, 1.600/1.600 mẫu bằng 0 |
| Kết thúc | USB đã đóng; không có tiến trình giữ cổng hoặc lượt motor chờ chạy |

Lượt đầu đạt chất lượng dữ liệu và PWM nhưng **không đạt điều kiện đứng yên ±5 mm/s** để chuẩn bị chạy motor. Mẫu −6 được giữ nguyên; chưa có quan sát cơ khí để giải thích dao động nhỏ này. Nhãn quality/all_passed trong công cụ thu không thay cho kiểm tra cho phép chạy xe.

[Đối chiếu độc lập trên laptop](../runs/gpio4_capture_20261212/final_audit.json) · [Các bản ghi gốc](../runs/gpio4_capture_20261212/final_snapshot/neutral01/).

## Thay đổi

Bộ ghi cũ lấy thời gian khi CPU xử lý ngắt GPIO. Đã chuyển riêng profile motion_trace sang MCPWM CAP0 để phần cứng chốt thời điểm cạnh tại cùng pad GPIO4. LEDC tiếp tục phát xung; không cần thêm dây hoặc chân mới.

CAP1 lấy mốc tham chiếu của cùng bộ đếm, không nối GPIO. Hàm thuần trong core/capture_clock.h chuyển bộ đếm 80 MHz sang thời gian esp_timer và xử lý tràn 32 bit. Khoảng lấy mốc phải không quá 4 µs; cạnh quá cũ hoặc mốc không đáng tin làm bản ghi báo lỗi, không bị bỏ qua âm thầm.

Bit 2 của HEADER, có giá trị 4, phân biệt nguồn timestamp phần cứng với dữ liệu ISR cũ. Decoder và báo cáo giữ rõ nguồn đo. Dung sai PWM ±8 µs, chiều MT −1, hệ số 220.980 µm/vòng và chiều ESC +1 đều giữ nguyên.

Kết quả xác nhận xung tại **GPIO4** ổn định trong các cửa sổ đã đo. Chưa đo tín hiệu tại giắc ESC. Do không đo đồng thời hai phương pháp trên cùng cạnh, chưa quy mọi sai lệch ISR lịch sử về một nguyên nhân duy nhất.

## Lượt thử đầu chưa đạt

Bản thử đầu thu được RAW/CONTROL nhưng không có EDGE. [Mã GPIO của ESP-IDF 4.4.7](https://github.com/espressif/esp-idf/blob/v4.4.7/components/driver/gpio.c) cho thấy gpio_set_direction(INPUT_OUTPUT) nối lại ngõ ra về GPIO_OUT, làm mất đường LEDC. Đây là lỗi tích hợp của bản thử.

Đã sửa bằng PIN_INPUT_ENABLE để chỉ bật ngõ vào, không đổi đường phát xung. Công cụ thu cũng được sửa để lưu rõ trường hợp danh sách xung rỗng. Dữ liệu lỗi vẫn được giữ; mọi thao tác diễn ra khi ESC tắt.

Một kiểm tra sao lưu cũ yêu cầu đuôi sector toàn FF không còn đúng sau khi bảo tồn đuôi ảnh ứng dụng. Đã bỏ riêng giả định này sau khi đối chiếu toàn bộ backup với readback trước đó; vẫn kiểm hash ảnh, bootloader và nội dung flash.

## Kiểm thử và gói đã nạp

- Firmware 1.7: 325.376 byte; SHA-256: 46fae9f2d9cfd0a18e15332f82e1a6115f00c45c76dc9ab74d8f75440bff2ce4.
- Backup trước nạp cuối: 6031671db14246309965ab38e58be08e26bff7407edbbf49e896c4d062f389ef. Readback vùng 0x110000 byte khớp; mọi byte ngoài ảnh mới trong vùng này giữ nguyên, gồm bootloader và bảng phân vùng.
- 133 kiểm thử Python liên quan đạt. Sau bổ sung nhãn nguồn cho báo cáo trung tính, 39 kiểm thử của bộ đó đạt; có kiểm thử lặp nên không cộng thành 172.
- C++ đạt 8/8 bộ, gồm 2.000 trường hợp độ trễ và tràn bộ đếm. Build ESP32-S3 thành công; kiến trúc không có vi phạm.
- Nguồn firmware đã chốt: pad_input_fix/source_snapshot.zip; SHA-256: 5fe44a2c2c15f1545abf559810d56399079eaae59798efd2fc53ec11d19ceb02.
- Host dùng trên Pi: host.zip; SHA-256: fc982803a6f89920b546886be8ab656f297efb29bc1e07ff73aa9915c1d26100. Bổ sung nhãn nguồn cho evaluator trung tính sau phép đo chỉ ảnh hưởng báo cáo.

Hồ sơ ở runs/gpio4_capture_20261212/. Trên Pi: /home/xe/gpio4_capture_20261212/pad_input_fix/. ESC vẫn tắt; USB đã nhả. Không đổi readiness, chưa commit hoặc push.
