# Firmware kiểm tra cảm biến (tạm thời)

Quét bus I²C 0 (bốn VL53L1X, XSHUT GPIO1/17/18, con phải nối 3V3) và I²C 1 (MT6701), đọc mức dây XSHUT, bật riêng từng XSHUT, đổi địa chỉ VL53L1X (0x30–0x33), đọc khoảng cách, góc MT6701 và yaw BNO085 qua SPI. **Không cấu hình GPIO4/5**: ESC và servo không nhận xung.

Env `diag_gpio2` dùng thử XSHUT sau ở GPIO2 thay GPIO17, khi đã chuyển dây lúc mất nguồn. Lượt quét thật 02/12/2026 có đủ 0x31/0x32/0x33; khi dây vẫn ở GPIO2 dùng bản chính chỉ đo `esp32s3_16mb_sensor_only_gpio2` để đọc telemetry. Bản mặc định GPIO17 giữ nguyên cho tới khi chốt lại dây.

PlatformIO lỗi khi đường dẫn có dấu: chép thư mục này sang đường dẫn ASCII rồi `pio run -e diag`. Nạp từ Pi (ESP32 cắm USB vào Pi), chỉ thay ứng dụng ở 0x10000:

```
python3 -m esptool --chip esp32s3 --port /dev/ttyACM0 --baud 460800 --after no_reset write_flash -z --flash_mode keep --flash_freq keep --flash_size 16MB 0x10000 firmware.bin
```

Đọc kết quả ở 115200 baud sau khi reset. Kiểm xong **nạp lại firmware AutoPark**: `sh ~/thu_pwm/nap.sh`.

**Kiểm thử giao thức và driver của firmware chính mà chưa bật ga/lái:** env `esp32s3_16mb_sensor_only` trong `../esp32_vehicle/platformio.ini` giữ nguyên driver MT6701/ToF/BNO085 và telemetry v1 của env PWM, nhưng tắt `AP_ENABLE_PWM_OUTPUTS`, bỏ chân ESC/servo và có chốt biên dịch tránh bật PWM nhầm. Đã biên dịch và thử trên ESP32 thật ngày 02/12/2026: 2.407 bản ghi trong 120 giây, không mất, `DISARMED / NONE`; kết quả từng cảm biến ở [README](../../README.md). Chỉ nạp khi Pi/USB ổn định và đã ngắt pin ESC; sao lưu app đang chạy trước khi thử. Trong AutoPark chọn **Cảm biến ESP32 → Firmware AutoPark chính** để chỉ gửi HELLO/PING. Đây là bản chỉ đo, không dùng để lái xe.
