# Firmware kiểm tra cảm biến (mapping GPIO21/2 đã chốt)

Quét bus I²C 0 (bốn VL53L1X, XSHUT front GPIO21 / rear GPIO2 / trái GPIO18 / phải nối 3V3) và I²C 1 (MT6701), đọc mức dây XSHUT, khởi tạo con phải trước rồi front/rear/trái, đổi địa chỉ VL53L1X (0x30–0x33), đọc khoảng cách, góc MT6701 và yaw BNO085 qua SPI. **Không cấu hình GPIO4/5**: ESC và servo không nhận xung.

Env mặc định `diag` đã khớp dây thật, bỏ env GPIO1/17 và `diag_gpio2` cũ để không dùng nhầm. Front có pull-up đã xác minh: kéo LOW open-drain 60 ms, nhả INPUT Hi-Z, chờ ACK sau 20 ms trở lên (lần thử hữu hạn). Nếu vẫn thấy địa chỉ của con đang LOW thì đánh dấu cả bank không tin cậy, tránh báo sai hướng do trùng địa chỉ. Không in cache khi chưa có vòng đo mới. XSHUT của rear/trái giữ hành vi đã đo được. Đọc mức kéo xuống yếu không thay cho xác minh điện áp/pull-up bằng đồng hồ.

Bản thử vật lý `diag_gpio21_retry.bin` quét đủ 0x30/31/32/33. Bo đang nạp firmware AutoPark v1.0 chỉ đo `runs/firmware_sensor_only/firmware_gpio21_front_retry_v1_0.bin`. Cả `diag` và firmware chính v1.1 đã tích hợp mapping/retry vào mã nguồn, nhưng **chưa nạp bản nguồn mới lên bo**. Xem [bảng đấu nối và kết quả mới nhất](../../README.md).

PlatformIO lỗi khi đường dẫn có dấu: chép thư mục này sang đường dẫn ASCII rồi `pio run -e diag`. Nạp từ Pi (ESP32 cắm USB vào Pi), chỉ thay ứng dụng ở 0x10000:

```
python3 -m esptool --chip esp32s3 --port /dev/ttyACM0 --baud 460800 --after no_reset write_flash -z --flash_mode keep --flash_freq keep --flash_size 16MB 0x10000 firmware.bin
```

Đọc kết quả ở 115200 baud sau khi reset. Khi có người giám sát, ngắt pin ESC, sao lưu app đang chạy trước khi nạp bản khác. Kiểm xong chỉ nạp lại **bản chỉ đo đúng GPIO21/2**, không chạy script nạp cũ nếu chưa đối chiếu mapping, chế độ PWM và hash tệp.

**Kiểm thử giao thức và driver của firmware chính mà chưa bật ga/lái:** env mặc định `esp32s3_16mb_sensor_only` trong `../esp32_vehicle/platformio.ini` báo health ToF 1.1 độc lập range-valid, giữ kích thước wire v1, tắt `AP_ENABLE_PWM_OUTPUTS`, bỏ chân ESC/servo và có chốt biên dịch tránh bật PWM nhầm. Bản v1.0 GPIO21/2 đã đo được cả sáu cảm biến; firmware 1.1 mới chưa nghiệm thu trên bo thật. Trong AutoPark chọn **Cảm biến ESP32 → Firmware AutoPark chính** để chỉ gửi HELLO/PING. Đây là bản chỉ đo, không dùng để lái xe.

## Kiểm hai mắt TCRT5000 chưa gá (06/12)

Env `diag_optical_ab` riêng chỉ cấu hình GPIO41/42 INPUT_PULLUP, không cấu hình chân ESC/servo hay PWM, không truy cập cảm biến khác. In ASCII `OPT_AB_V1 ... a=0/1 b=0/1 edges_a=... edges_b=...` mỗi 100 ms để đưa vật đen/trắng trước từng mắt và xác minh từng DO đổi mức. Đếm thay đổi chỉ phục vụ thao tác tay, không phải tốc độ/quadrature đã hiệu chuẩn. Mức không đổi một mình không chứng minh dây tốt. Build và phép thử trên bo thật 06/12 đã thành công: A 8 cạnh/B6 ở lượt A, B11 cạnh/A0 ở lượt B, mỗi lượt 151 mẫu, cả hai có mức 0/1. Sau đó khôi phục backup v1.0 đúng hash, kiểm 60 telemetry ToF/BNO. Binary/manifest/log/backup local `runs/firmware_optical_ab_probe_20261206/`. Nếu được phép nạp tạm, ngắt pin ESC, sao lưu ứng dụng đang chạy, kiểm cả hai DO ở mức 3,3 V, rồi khôi phục đúng bản chỉ đo hoặc nạp firmware encoder dự kiến theo quy trình có giám sát.
