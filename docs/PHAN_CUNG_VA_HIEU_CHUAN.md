# Phần cứng bản chạy mô hình

Xe MN300 dùng Raspberry Pi, ESP32-S3, LiDAR C1, bốn camera và BNO085. Không dùng encoder.

- **Lái tay:** ga/lái trực tiếp, không yêu cầu cảm biến vận tốc hoặc hiệu chuẩn quãng đường để Bật lái.
- **Số liệu hiển thị:** mức ga %, góc đặt servo và IMU. C1 cung cấp bản đồ và ước lượng vận tốc cho FSD. Không suy mức ga thành số đo vận tốc thật.
- **Đỗ xe/FSD:** mô phỏng và quan sát giữ riêng với chạy tay. Tự dừng theo quãng đường cần nguồn định vị được xác nhận; chưa công bố đạt 50 cm hoặc tự đỗ thật.

[Sơ đồ lắp dây hiện hành](LAP_RAP_DIEN_2D.md) · [Kiến trúc](KIEN_TRUC.md).

Firmware 1.13 đã nạp và đọc lại với ESC tắt. [Kết quả đo](NGHIEM_THU_XE_THAT.md). Khi tiến hoặc lùi, C1 quét ở độ cao khoảng 16 cm nên có thể bỏ sót vật thấp.
