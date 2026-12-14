# Đấu dây bản chạy mô hình · 13/12/2026

Laptop → Wi-Fi → Raspberry Pi → USB → ESP32-S3. ESP32 phát ga/lái trực tiếp, đọc BNO085 qua SPI. Không dùng encoder hoặc cảm biến dò line.

![Cảm biến, Pi và camera](images/readme/wiring-sensors.png)

![Nguồn, motor và servo](images/readme/wiring-power.png)

| Thiết bị | Chân hiện hành |
|---|---|
| ESC QuicRun 1060 | Tín hiệu GPIO4; chiều tiến tăng xung trên 1500 µs |
| Servo lái | GPIO5, trung tính 1500 µs; giới hạn 1050–1950 µs |
| BNO085 | CS10, MOSI11, SCK12, MISO13, INT14, RST15, WAKE16; PS1 nối 3V3 |
| GPIO2, 6, 7, 8, 9, 18, 21 | Không dùng |
| C1 và bốn camera | USB về Pi; hub camera có nguồn riêng |

Firmware **1.13** dùng ga mạch hở. Ga 0–100% là phần trăm trong dải PWM 1500 ±125 µs, không phải vận tốc đo. Không có số đo vận tốc/quãng đường bánh trên ESP32.

**Cách chạy:** kết nối xe → Lái tay → Bật lái → giữ Space để tiến hoặc W để lùi. Nhả phím về trung tính; Esc/DỪNG tắt quyền lái. Mất liên lạc thì bo tự dừng và không tự chạy lại.

FSD dùng C1 khi tiến và lùi. Vật thấp hơn mặt quét khoảng 16 cm có thể bị bỏ sót.
