# AutoPark

Xe mô hình MN300 nghiên cứu đỗ xe: nhìn môi trường → chọn chỗ → tính đường → xem trước.

**08/12/2026:** cảm biến đã gá và đọc được; chưa nghiệm thu tự đỗ thật.

## Lắp mạch

**Pi, camera, LiDAR và cụm cảm biến ESP32.** Bấm hình để phóng lớn, lần theo từng dây màu.

[![Sơ đồ lắp dây có hình bo mạch: Pi, camera, C1, bốn ToF, MT6701, BNO085 và ESP32](docs/images/readme/wiring-sensors.png)](docs/images/readme/wiring-sensors.svg)

**Nguồn, motor và servo.** Hai hình dùng cùng một ESP32. BEC chỉ cấp servo; không cấp Pi hoặc cảm biến.

[![Sơ đồ dây nguồn, ESC, motor và servo](docs/images/readme/wiring-power.png)](docs/images/readme/wiring-power.svg)

Đối chiếu tên chân trên bo thực. Model nguồn Pi/hub, pack pin và tải servo còn cần xác nhận. [Chi tiết và nguồn đối chiếu](docs/images/readme/SOURCES.md).

## Dùng ứng dụng

**Thử xe giả:** Đỗ xe → chọn đích → Tính đường → Xem trước / Bắt đầu.

![Tab Đỗ xe chỉ dùng sa bàn và xe mô phỏng](docs/images/readme/parking.png)

**Xem xe thật:** Kết nối xe → Cảm biến / Quan sát xe → FSD 2D hoặc FSD 3D → Tìm ô đỗ → chọn đích → Tính đường → Xem trước.

![Quan sát xe có FSD 2D và FSD 3D, đang chờ C1 live](docs/images/readme/observation.png)

FSD chỉ lấy **C1 live**, hai góc nhìn dùng chung phiên; tách khỏi tab Đỗ xe. Kết nối không tự bật lái; xem trước vẫn là xe ảo.

**Còn cần:** hiệu chuẩn cảm biến, vận tốc/góc lái, định vị và quãng dừng trước khi tự đỗ thật. [Trạng thái](configs/sensor_readiness.json) · [Nghiệm thu](docs/NGHIEM_THU_XE_THAT.md).
