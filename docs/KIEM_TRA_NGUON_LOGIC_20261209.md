# Đo sau khi bật nguồn logic · 09/12/2026

Người dùng đã bật Pi/ESP32/cảm biến, **ESC tắt**. Pi `192.168.1.64`; firmware 1.4, nguồn vận tốc MT6701. Không ARM, không gửi ga/lái hay nạp firmware.

## Lượt đứng yên 20 giây

Đủ **400 mẫu**, khoảng thời gian bo giữa hai mẫu 50 ms; không mất khung, lỗi giải mã hoặc lỗi liên lạc. Bo giữ DISARMED, tham chiếu tốc độ và effort bằng 0.

| Cảm biến | Số đo | Mẫu hợp lệ |
|---|---:|---:|
| ToF trước | 332–338 mm | 400/400 |
| ToF giữa đuôi | 986–1003 mm | 400/400 |
| ToF góc đuôi trái | 80–87 mm | 400/400 |
| ToF góc đuôi phải | 131–136 mm | 400/400 |
| MT6701 | 0 mm/s | 400/400 |
| BNO085 gyro Z | −0,229 đến +0,229°/s | 400/400 |

Health cả bốn ToF khỏe ở mọi mẫu. Số đo chứng minh đọc ổn định trong lượt đứng yên, chưa đối chiếu khoảng cách chuẩn hoặc tỉ lệ bánh.

## Toàn hệ thống 60 giây

- ESP32: **1.200 mẫu, 20 Hz**, 0 mất/lỗi/reset; khoảng hở nhận lớn nhất 94 ms. Cả sáu cảm biến có dữ liệu hợp lệ 100%.
- Bốn camera: **23,73–23,83 fps**, không mất số thứ tự; khoảng hở nhận lớn nhất 359 ms.
- C1: **601 vòng trong thời gian đo, 10,02 Hz**, không mất số thứ tự; khoảng hở nhận lớn nhất 328 ms.
- Kernel Pi không thêm thiếu áp, quá dòng hoặc ngắt USB; cờ nguồn trước/sau bằng 0, boot ID Pi không đổi.
- Phiên thu đã kết thúc và nhả thiết bị. Có cảnh báo bộ giải mã MJPEG về APP fields lúc khởi động; luồng ảnh vẫn đạt các tiêu chí quan sát nêu trên.

Lượt này không thử tải motor/servo. Sáu cờ nghiệm thu vẫn chưa đạt; chưa xác nhận tốc độ thực, dấu tiến/lùi, quãng dừng, hướng gá hay mốc định vị.

## Bước tiếp theo

Chuẩn bị hai mốc cách nhau đúng 1 m. Giữ ESC tắt; chỉ đẩy xe khi lượt ghi MT6701 đã bắt đầu, sau đó dừng đúng mốc và giữ yên. Cần các lượt tiến/lùi riêng và lượt kiểm độc lập trước khi áp dụng hệ số.

Bằng chứng cục bộ: `runs/power_on_20261209/`: `probe_before.json`, `stationary_01/` (raw telemetry, hash và metadata), `stationary_report.json`, `system_01/system_soak.json`, `system_01/lidar_overlap.npz`. Không dùng bản quét tương đối thay cho bản đồ đã đo mốc.
