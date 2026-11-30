# Firmware kiểm tra cảm biến (tạm thời)

Quét bus I²C 0 (bốn VL53L1X, XSHUT GPIO1/17/18, con phải nối 3V3) và I²C 1 (MT6701), đọc mức dây XSHUT, bật riêng từng XSHUT, đổi địa chỉ VL53L1X (0x30–0x33), đọc khoảng cách, góc MT6701 và yaw BNO085 qua SPI. **Không cấu hình GPIO4/5**: ESC và servo không nhận xung.

PlatformIO lỗi khi đường dẫn có dấu: chép thư mục này sang đường dẫn ASCII rồi `pio run -e diag`. Nạp từ Pi (ESP32 cắm USB vào Pi), chỉ thay ứng dụng ở 0x10000:

```
python3 -m esptool --chip esp32s3 --port /dev/ttyACM0 --baud 460800 --after no_reset write_flash -z --flash_mode keep --flash_freq keep --flash_size 16MB 0x10000 firmware.bin
```

Đọc kết quả ở 115200 baud sau khi reset. Kiểm xong **nạp lại firmware AutoPark**: `sh ~/thu_pwm/nap.sh`.
