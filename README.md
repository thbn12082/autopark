# AutoPark

[Lõi C++17 và cách kiểm thử](native/README.md) · Bản phát lại chạy độc lập trên Windows và Linux ARM64. Dịch vụ điều khiển xe trên Pi vẫn cần Python.

**Nấc ga 10%** · Lái tay chọn từ 0% đến 100%. Khi đỗ tự động, lệnh khởi hành đủ điều kiện là 90% cả tiến và lùi. Khi xe đã lăn, bộ điều khiển bám đường điều chỉnh ga theo vận tốc đo và khoảng hãm, tối đa 80%. Độ lớn lệnh được làm tròn lên nấc 10%, giữ nguyên chiều và ga 0. Xe vẫn giảm ga khi hãm hoặc lệnh hết hạn. Đây là phần trăm dải ga của bo. Phản hồi thực có thể đi qua mức trung gian khi bo tăng hoặc hạ ga.

**Đỗ xe với LiDAR C1** · Mở [thu_xe.cmd](thu_xe.cmd) → kéo xe xanh, xoay nút tròn → **Lập đường** → **Đi bám đường** → xác nhận.

**FSD 2D và 3D** dùng chung dữ liệu C1 trực tiếp và cùng một đích. Nhấn **Ctrl+R** để quét lại khi đổi vị trí. Nền lưới giữ tỷ lệ. Vùng chưa quét vẫn chặn đường.

**Demo trước lớp** · [Sơ đồ hai hộp](docs/DEMO_HAI_HOP.md) · [Thử 50 cm](docs/THU_XE_SAU_KHI_THAY_PIN.md) · [34 bài kiểm thử](docs/TINH_HUONG_C1.md). Danh sách tình huống nằm ở tab Đỗ xe mô phỏng.

**Bản chạy mô hình hiện tại:** ga/lái trực tiếp qua ESP32, không dùng encoder. Kết nối xe → Lái tay → Bật lái; giữ Space để tiến, W để lùi, nhả để dừng. Thanh **Mức ga %** không phải vận tốc đo. Đã nạp và đọc lại firmware 1.13 ngày 13/12/2026.

**Kiến trúc để trình bày:** [Hình tổng quan và luồng xử lý](docs/KIEN_TRUC.md) · [Bản nói/demo 3 phút](docs/TRINH_BAY_KIEN_TRUC.md) · [Quy tắc đặt mã](docs/QUY_TAC_KIEN_TRUC.md).

![Ca thao tác đỗ nhìn trong FSD 3D: xe ảo di chuyển tới đích](docs/images/readme/showcase/case-motion.webp)

*Ảnh động từ một ca ngoại tuyến trên dữ liệu C1 đã ghi. Xe trắng là vị trí lúc quét; xe tím là xe ảo. Ứng dụng vận hành vẫn chỉ nhận C1 live.*

**Kết quả trước khi chạy sàn** · Hai bản đồ C1 đã ghi, 7 ca mô phỏng đỗ đạt và 3 đích bị từ chối đúng hình học. Ca lùi thẳng đi 64,2 cm, dừng cách đích 0,86 cm. [Xem kết quả từng ca](docs/BAO_CAO_THU_NGHIEM_NGOAI_TUYEN.md)

[![Quỹ đạo tiến và lùi trong các ca đỗ](docs/measurements/offline_parking_20261213/parking.png)](docs/BAO_CAO_THU_NGHIEM_NGOAI_TUYEN.md)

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

| **1 · Đỗ xe** — xe giả, theo dõi thuật toán và lý do chuyển nấc | **2 · Kết nối xe** — kết nối xe thật qua Raspberry Pi và ESP32 |
|---|---|
| [![Đỗ xe](docs/images/readme/showcase/tab-parking.png)](docs/images/readme/showcase/tab-parking.png) | [![Kết nối xe](docs/images/readme/showcase/tab-connection.png)](docs/images/readme/showcase/tab-connection.png) |
| **3 · Lái tay** — mức ga %, vô lăng, tiến, lùi, dừng | **4 · Cảm biến** — BNO085 trên ESP32 |
| [![Lái tay](docs/images/readme/showcase/tab-manual.png)](docs/images/readme/showcase/tab-manual.png) | [![Cảm biến ESP32](docs/images/readme/showcase/tab-sensors.png)](docs/images/readme/showcase/tab-sensors.png) |

**5 · Quan sát xe** có đủ bốn chế độ xem:

| **Camera và C1** — bốn camera cùng bản quét | **Nhìn từ trên (BEV)** — ghép ảnh quanh xe |
|---|---|
| [![Camera và C1](docs/images/readme/showcase/tab-camera.png)](docs/images/readme/showcase/tab-camera.png) | [![BEV](docs/images/readme/showcase/tab-bev.png)](docs/images/readme/showcase/tab-bev.png) |
| **FSD 2D** — bản đồ, đích và đường đi | **FSD 3D** — nhìn phối cảnh, theo dõi xe ảo |
| [![FSD 2D đang xem trước](docs/images/readme/showcase/case-preview-2d.png)](docs/images/readme/showcase/case-preview-2d.png) | [![FSD 3D đang xem trước](docs/images/readme/showcase/case-preview-3d.png)](docs/images/readme/showcase/case-preview-3d.png) |

*Các ảnh ghi rõ mô phỏng/ngoại tuyến. Camera thử bàn và số đo ESP32 là ví dụ riêng, không đồng bộ với ca C1. Bấm ảnh để xem lớn.*

**Dùng xe:** Kết nối xe → kiểm số đo → Quan sát xe → FSD 2D/3D → kéo / xoay xe đích → Lập đường → kiểm tra đường trên bản đồ. Chỉ chọn **Đi bám đường** khi sẵn sàng cho lượt chạy có giám sát. Bản đồ tự dựng khi đủ vòng C1 lúc xe đứng yên; xe đích nháp chưa phải xác nhận đỗ. Tab Đỗ xe giữ sa bàn mô phỏng riêng. Kết nối không tự bật lái.

## Lắp mạch

**Pi, camera, C1 và cảm biến ESP32 — lần theo dây màu.**

[Vị trí cảm biến](docs/images/readme/rig.svg) · C1 quét quanh xe ở độ cao 16 cm. Bốn camera cung cấp ảnh quan sát, BNO085 đo tốc độ quay.

[![Lắp dây cảm biến, Pi và camera](docs/images/readme/wiring-sensors.png)](docs/images/readme/wiring-sensors.svg)

**Nguồn, motor, servo — cùng một ESP32; BEC chỉ cấp servo.**

[![Lắp dây nguồn, motor và servo](docs/images/readme/wiring-power.png)](docs/images/readme/wiring-power.svg)

**Bản 1.13 ngày 13/12/2026** dùng LiDAR C1 để dựng bản đồ, định vị, ước lượng vận tốc và kiểm vật cản khi tiến lẫn lùi. Vật thấp dưới mặt quét có thể bị bỏ sót. Bài 50 cm chỉ thử trên sa bàn trống có người giám sát.

[Đấu dây](docs/LAP_RAP_DIEN_2D.md) · [Định vị DV-1](docs/NGHIEM_THU_XE_THAT.md) · [Hiệu chuẩn ga chung](docs/HIEU_CHUAN_GA_CHUNG.md) · [Bài 50 cm](docs/FSD_C1_50CM.md) · [Nguồn hình](docs/images/readme/SOURCES.md)
