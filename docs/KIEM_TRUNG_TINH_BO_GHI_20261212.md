# Đã nạp bộ ghi và kiểm trung tính · 12/12/2026

**Đạt phép kiểm trung tính tại GPIO4 trong cửa sổ 4 giây, ESC tắt. Không ARM, không thử ga.** Đây chưa phải nghiệm thu motor, nguồn ESC hoặc tín hiệu tại giắc ESC.

Người dùng xác nhận: “Đã tắt ESC, Pi và ESP32 vẫn bật. Nạp bộ ghi chẩn đoán rồi kiểm trung tính đi, đừng thử ga.” Pi kết nối được, serial không bị tiến trình khác giữ.

## Nạp và sao lưu

- Đã đọc và verify vùng flash `0…0x110000`. Ảnh ứng dụng cũ 318528 byte khớp SHA `c7e3bd7b7ed727a92e1c7d38944d3bbfd087e4a5278d93be950d002404baa8aa`.
- Đã nạp và verify app tại `0x10000`: **322400 byte**, SHA **`844a9441500977090eb7408b0cd374f2762a0f445f1b33ee5618bb703e330b9f`**, profile `esp32s3_16mb_diagnostic_neutral`.
- Đọc lại vùng `0…0x10000`, bootloader và phân vùng không đổi. Không khôi phục ảnh lái cũ; trên xe đang giữ bản chẩn đoán trung tính.
- MT vẫn direction +1, 220980 µm/vòng; readiness và thuật toán đo không đổi.

## Kết quả thật trên bo

| Phép đo trong 4 giây | Kết quả |
|---|---|
| Góc thô / điều khiển / cạnh GPIO4 | **4000 / 400 / 400**, không mất bản ghi, không tràn |
| Validity | 4000/4000 RAW và 400/400 CONTROL hợp lệ |
| Xung HIGH GPIO4 qua ISR | **1495–1499 µs**, trung vị **1498 µs**, 199 xung đầy đủ |
| Chu kỳ GPIO4 | **19997–20003 µs**, trung vị **20000 µs**, 199 khoảng |
| PWM yêu cầu / effort | Toàn bộ **1500 µs / 0‰** |
| MT6701, tốc độ | **−1…+1 mm/s**: 390 mẫu bằng 0, 6 mẫu −1, 4 mẫu +1 |
| Góc thô | 13948–13953 count, khoảng **306,475–306,584°**, SD **0,0196°** |
| I²C / jump | 0 lỗi đọc, 0 bước nhảy bất thường |
| Timing counter | Đã là **1 ở đầu capture**, vẫn 1 cuối capture: có một lỗi nhịp trước cửa sổ, không có lỗi nhịp mới trong 4 s |
| Guard / lệnh bị từ chối | 0 / 0 |
| Replay mean→speed | Khớp; CRC, thứ tự, số lượng và footer hợp lệ; `data_quality_ok=true` |

Lượt bắt đầu tại uptime 548892 µs, boot ID 4223228511: **89 mẫu BOOT và 311 mẫu DISARMED**; mẫu cuối DISARMED, speed/ref effort đo trong bản ghi: speed 0, effort 0, PWM yêu cầu 1500. Không tuyên bố cả cửa sổ đã DISARMED. Độ rộng ở pad là phép đo thời gian bằng ISR, không phải oscilloscope hoặc đo biên độ tại giắc ESC. Vẫn cần quan sát độc lập để xác nhận chuyển động cơ khí; `motion_verified=false`, `pwm_connector_verified=false`.

## Lỗi bắt tay đã xử lý, không che bằng chứng

Lượt đầu dừng trước CAPTURE vì nhận `ESP-ROM:esp32s3-20210327` thay cho lời chào. Log TX xác nhận chỉ gửi HELLO; không có lượt motor hoặc cửa sổ đo thất bại bị bỏ đi.

Probe riêng chỉ HELLO xác nhận firmware đang IDLE và `pwm_setup_ok=1`. Đã sửa phiên thu trên laptop/Pi để giữ dữ liệu mở đầu vào `.startup.bin`, chờ tối thiểu 0,5 s và khoảng yên trước HELLO mới. Không dùng `reset_input_buffer` để xóa dấu vết, không thay firmware/ga. **161 test liên quan đạt** sau sửa, có ca dòng ROM trước handshake. Lượt tiếp theo thu đủ dữ liệu; nguyên bản lỗi đầu, probe và cả hai phiên đều được giữ.

Phần mở đầu có `USB_UART_CHIP_RESET`, và capture bắt đầu khoảng 0,55 s sau boot. Vì vậy không coi mở cổng USB là chắc chắn không reset bo chỉ vì chương trình không gọi esptool. Bản chẩn đoán khóa trung tính, ESC đã tắt trong toàn bộ thao tác; hành vi mở USB này phải được tính đến trước mọi kiểm động lực sau này.

## Bằng chứng và trạng thái kết thúc

- Sao lưu, verify, ảnh trước/sau, log lỗi bắt tay: `runs/diagnostic_recorder_20261212/remote_snapshot01/`.
- Dữ liệu thật và log TX/RX: `runs/diagnostic_recorder_20261212/capture02/remote_snapshot/`.
- Tính lại độc lập trên laptop: `runs/diagnostic_recorder_20261212/neutral_measurement_audit.json`; kết quả khớp evaluator chạy trên Pi.
- SHA dữ liệu: `1388baf9ba66204fd88804d1ce8f158f221b424d82aae951d3c3b2a67e222a40` (174089 byte), khớp giữa Pi và laptop.
- Chuỗi gửi trong lượt đo: **HELLO → CAPTURE 4000 → STATUS → DUMP**. Chốt độc lập từ chối mọi chuỗi khác; không có ARM, COMMAND hoặc CLEAR.
- Serial đã nhả; `fuser` cuối lượt không báo tiến trình giữ cổng. Pi `throttled=0x0`, khoảng **41,3°C** trong tải kiểm này.
- **ESC giữ tắt. Firmware đang trên xe là bản chẩn đoán chỉ đo, không dùng giao thức lái v1 của các tab thông thường.** Không có bài ga chạy hoặc được lên lịch. Chưa commit/push.
