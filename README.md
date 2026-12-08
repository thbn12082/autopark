# AutoPark

Xe MN300: quan sát môi trường → chọn đích → tính đường → xem xe ảo thực hiện.

![Ca thao tác đỗ nhìn trong FSD 3D: xe ảo di chuyển tới đích](docs/images/readme/showcase/case-motion.webp)

*Ảnh động từ một ca ngoại tuyến trên dữ liệu C1 đã ghi. Xe trắng là vị trí lúc quét; xe tím là xe ảo. Ứng dụng vận hành vẫn chỉ nhận C1 live.*

## Một ca cụ thể: tới vị trí chéo phía sau

**Kéo xe xanh tới chỗ muốn đỗ, kéo nút tròn để xoay đầu xe.** FSD 2D và 3D dùng chung đích. Trong ca này: **45 cm phía sau, 28 cm sang trái, hướng −50°**; xe tiến chỉnh góc rồi lùi về đích.

| 1 · Đặt đích trong FSD 2D | 2 · Tính đường trong FSD 3D |
|---|---|
| [![Đặt đích 2D](docs/images/readme/showcase/case-before-2d.png)](docs/images/readme/showcase/case-before-2d.png) | [![Đường đi 3D](docs/images/readme/showcase/case-plan-3d.png)](docs/images/readme/showcase/case-plan-3d.png) |

| 3 · Xe ảo đã tới đích — 2D | Cùng kết quả — 3D |
|---|---|
| [![Kết quả 2D](docs/images/readme/showcase/case-result-2d.png)](docs/images/readme/showcase/case-result-2d.png) | [![Kết quả 3D](docs/images/readme/showcase/case-result-3d.png)](docs/images/readme/showcase/case-result-3d.png) |

**Kết quả mô phỏng:** đường **0,57 m**, **1 lần đổi chiều**, hoàn tất sau **6,2 s**, sai số **0,9 cm / 0,06°**, không va chạm. [Số liệu của ca](docs/images/readme/showcase/evidence.json).

## Năm trang chính

| **1 · Đỗ xe** — xe giả, theo dõi thuật toán và lý do chuyển nấc | **2 · Kết nối xe** — kết nối chung Pi/ESP32 hoặc mô phỏng |
|---|---|
| [![Đỗ xe](docs/images/readme/showcase/tab-parking.png)](docs/images/readme/showcase/tab-parking.png) | [![Kết nối xe](docs/images/readme/showcase/tab-connection.png)](docs/images/readme/showcase/tab-connection.png) |
| **3 · Lái tay** — vô lăng, tiến, lùi, dừng | **4 · Cảm biến** — bốn ToF, MT6701, BNO085 và tình trạng |
| [![Lái tay](docs/images/readme/showcase/tab-manual.png)](docs/images/readme/showcase/tab-manual.png) | [![Cảm biến ESP32](docs/images/readme/showcase/tab-sensors.png)](docs/images/readme/showcase/tab-sensors.png) |

**5 · Quan sát xe** có đủ bốn chế độ xem:

| **Camera và C1** — bốn camera cùng bản quét | **Nhìn từ trên (BEV)** — ghép ảnh quanh xe |
|---|---|
| [![Camera và C1](docs/images/readme/showcase/tab-camera.png)](docs/images/readme/showcase/tab-camera.png) | [![BEV](docs/images/readme/showcase/tab-bev.png)](docs/images/readme/showcase/tab-bev.png) |
| **FSD 2D** — bản đồ, đích và đường đi | **FSD 3D** — nhìn phối cảnh, theo dõi xe ảo |
| [![FSD 2D đang xem trước](docs/images/readme/showcase/case-preview-2d.png)](docs/images/readme/showcase/case-preview-2d.png) | [![FSD 3D đang xem trước](docs/images/readme/showcase/case-preview-3d.png)](docs/images/readme/showcase/case-preview-3d.png) |

*Các ảnh ghi rõ mô phỏng/ngoại tuyến. Camera thử bàn và số đo ESP32 là ví dụ riêng, không đồng bộ với ca C1. Bấm ảnh để xem lớn.*

**Dùng xe:** Kết nối xe → kiểm số đo → Quan sát xe → FSD 2D/3D → kéo / xoay xe đích → Tính đường → Xem trước. Bản đồ tự dựng khi đủ vòng C1 lúc xe đứng yên; xe đích nháp chưa phải xác nhận đỗ. Tab Đỗ xe giữ sa bàn mô phỏng riêng. Kết nối không tự bật lái.

## Lắp mạch

**Pi, camera, C1 và cảm biến ESP32 — lần theo dây màu.**

[![Lắp dây cảm biến, Pi và camera](docs/images/readme/wiring-sensors.png)](docs/images/readme/wiring-sensors.svg)

**Nguồn, motor, servo — cùng một ESP32; BEC chỉ cấp servo.**

[![Lắp dây nguồn, motor và servo](docs/images/readme/wiring-power.png)](docs/images/readme/wiring-power.svg)

**Hiện trạng 08/12/2026:** cảm biến đã gá và đọc được; **chưa nghiệm thu tự đỗ thật**. [Nguồn hình và dữ liệu](docs/images/readme/SOURCES.md) · [Hiệu chuẩn/nghiệm thu](docs/NGHIEM_THU_XE_THAT.md).
