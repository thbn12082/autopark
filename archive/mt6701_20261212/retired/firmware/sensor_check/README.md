# Firmware kiểm tra cảm biến (mapping GPIO21/2 đã chốt)

Quét bus I²C 0 (bốn VL53L1X, XSHUT front GPIO21 / rear GPIO2 / trái GPIO18 / phải nối 3V3) và I²C 1 (MT6701), đọc mức dây XSHUT, khởi tạo con phải trước rồi front/rear/trái, đổi địa chỉ VL53L1X (0x30–0x33), đọc khoảng cách, góc MT6701 và yaw BNO085 qua SPI. **Không cấu hình GPIO4/5**: ESC và servo không nhận xung.

Env mặc định `diag` đã khớp dây thật, bỏ env GPIO1/17 và `diag_gpio2` cũ để không dùng nhầm. Front có pull-up đã xác minh: kéo LOW open-drain 60 ms, nhả INPUT Hi-Z, chờ ACK sau 20 ms trở lên (lần thử hữu hạn). Nếu vẫn thấy địa chỉ của con đang LOW thì đánh dấu cả bank không tin cậy, tránh báo sai hướng do trùng địa chỉ. Không in cache khi chưa có vòng đo mới. XSHUT của rear/trái giữ hành vi đã đo được. Đọc mức kéo xuống yếu không thay cho xác minh điện áp/pull-up bằng đồng hồ.

Bản thử lịch sử `diag_gpio21_retry.bin` đã quét đủ 0x30/31/32/33. Firmware chính hiện tại là MT6701 v1.3 chỉ đo hoặc v1.4 PWM. Bo gần nhất chạy bản thử motor MT6701 riêng. Xem [bảng đấu nối và kết quả mới nhất](../../README.md).

PlatformIO lỗi khi đường dẫn có dấu: chép thư mục này sang đường dẫn ASCII rồi `pio run -e diag`. Nạp từ Pi (ESP32 cắm USB vào Pi), chỉ thay ứng dụng ở 0x10000:

```
python3 -m esptool --chip esp32s3 --port /dev/ttyACM0 --baud 460800 --after no_reset write_flash -z --flash_mode keep --flash_freq keep --flash_size 16MB 0x10000 firmware.bin
```

Đọc kết quả ở 115200 baud sau khi reset. Khi có người giám sát, ngắt pin ESC, sao lưu app đang chạy trước khi nạp bản khác. Kiểm xong chỉ nạp lại **bản chỉ đo đúng GPIO21/2**, không chạy script nạp cũ nếu chưa đối chiếu mapping, chế độ PWM và hash tệp.

**Kiểm giao thức và driver của firmware chính:** env mặc định `esp32s3_16mb_sensor_only` trong `../esp32_vehicle/platformio.ini` báo HELLO v1.3 cùng vận tốc MT6701, health ToF và BNO085. Cấu hình này tắt `AP_ENABLE_PWM_OUTPUTS` và có chốt biên dịch tránh bật PWM nhầm. Phiên bản 1.4 dùng cùng cảm biến, hỗ trợ ga/lái mạch hở. Trong AutoPark, tab cảm biến đọc dữ liệu từ kết nối chung. Khi kiểm riêng, chọn **Firmware AutoPark chính** để gửi HELLO/PING.

## Kiểm MT6701 riêng

Env `diag_mt6701` đọc góc 14 bit tại 0x06 qua SDA GPIO8, SCL GPIO9. Nguồn module 3V3 và GND chung. In `MT_PROBE` khoảng 20 Hz và kết quả quét I²C ở 50/100 kHz. Góc thô được dùng để căn nam châm. Env chính `esp32s3_16mb_sensor_only` v1.3 gửi vận tốc cùng ToF/IMU cho ứng dụng.

08/12/2026: MT6701 đã gá nam châm, I²C1 SDA GPIO8 / SCL GPIO9, địa chỉ 0x06. Lượt motor 0,6 s thu 279/279 mẫu không lỗi, đo trung bình 98,7 RPM, tương đương 0,382 m/s với bánh 74 mm và tỉ lệ 1:1. Còn nghiệm thu dấu tiến/lùi và hiệu chuẩn quãng đường.
