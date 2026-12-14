# ESP32-S3 trên xe mô hình

- Bản 1.13 nhận ga và góc lái trực tiếp qua USB, đọc BNO085 bằng SPI. [Bản nạp ngày 13/12](../../docs/measurements/pwm_ramp_113_20261213.json) tăng 30‰ ga mỗi 10 ms, hạ và dừng 15‰ mỗi 10 ms.
- Bản 1.14 chỉ đo trên bàn, không bật PWM.
- Giữ cấu trúc khung v1 để đọc bản ghi lịch sử. Chín byte khoảng cách cũ luôn bằng 0, không dùng để điều khiển.
- GPIO4 điều khiển ESC, GPIO5 điều khiển servo. Giữ giới hạn lệnh, STOP, DISARM và watchdog.

C1 kết nối với Pi. Laptop nhận vòng quét mới để định vị, tính vận tốc và kiểm vùng xe sắp đi qua.

[Đấu dây](../../docs/LAP_RAP_DIEN_2D.md) · [Kiểm tra](../../docs/NGHIEM_THU_XE_THAT.md)
