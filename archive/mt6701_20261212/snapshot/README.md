# AutoPark

Xe MN300: quan sát môi trường → chọn đích → tính đường → xem xe ảo thực hiện.

**Kiến trúc để trình bày:** [Hình tổng quan và luồng xử lý](docs/KIEN_TRUC.md) · [Bản nói/demo 3 phút](docs/TRINH_BAY_KIEN_TRUC.md) · [Quy tắc đặt mã](docs/QUY_TAC_KIEN_TRUC.md).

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

[Vị trí ToF đã dò lại 10/12](docs/GAN_VI_TRI_TOF_20261210.md): trước **0x33 / 3V3** · giữa đuôi **0x32 / GPIO18** · góc trái **0x30 / GPIO21** · góc phải **0x31 / GPIO2**.

[![Lắp dây cảm biến, Pi và camera](docs/images/readme/wiring-sensors.png)](docs/images/readme/wiring-sensors.svg)

**Nguồn, motor, servo — cùng một ESP32; BEC chỉ cấp servo.**

[![Lắp dây nguồn, motor và servo](docs/images/readme/wiring-power.png)](docs/images/readme/wiring-power.svg)

**Hiện trạng 11/12/2026:** MT6701 đã kiểm mốc 1 m (sai số kiểm độc lập ≤5,85 mm), chiều ESC đã sửa; bo chạy **1.6 thử ngưỡng**. [Một nhịp thử 50 Hz](docs/THU_GA_50HZ_20261211_211145.md) đã ghi nhận chốt dự báo STOP/DISARM. **Ga thấp/phanh và tự đỗ thật chưa nghiệm thu.** [Kết quả hiệu chuẩn](docs/HIEU_CHUAN_CHUYEN_DONG_20261211.md) · [Nguồn hình](docs/images/readme/SOURCES.md) · [Nghiệm thu](docs/NGHIEM_THU_XE_THAT.md).

[Chuẩn bị khi vắng mặt 11/12](docs/PHAN_TICH_GA_KHI_VANG_MAT_20261211.md): bộ ghi thử bàn 50 Hz, dự báo dừng sớm và đối chiếu chế độ ESC; chưa thay kết quả thử ngoài xe.

[Ga thấp hai mức](docs/GA_THAP_HAI_MUC_20261211.md): [lượt kê cố định 21:35](docs/THU_GA_CO_DINH_20261211_213539.md) đã khởi động, hạ ga và STOP/DISARM, đỉnh tốc độ bánh 0,052 m/s; đoạn ga duy trì còn quá ngắn để nghiệm thu ổn định, chưa áp dụng vào lái thường.

[Kiểm ga duy trì 0,6 s](docs/THU_GA_DUY_TRI_20261211_214605.md): đã đo thật, đủ cửa sổ đánh giá; mức 1470 µs chưa giữ được chuyển động, tốc độ giảm về gần 0 dù vẫn cấp ga. Đã STOP/DISARM, chưa nghiệm thu ga duy trì.

[Thử mức duy trì 1465 µs](docs/THU_GA_1465_20261211_215317.md): chưa đạt; chỉ có phản hồi ngắn rồi tốc độ về 0 trong cửa sổ 320 ms dù bo giữ ga. Đã STOP/DISARM, chưa có mức duy trì được chốt phù hợp.

[Phân tích khởi động/hạ ga](docs/PHAN_TICH_KHOI_DONG_HA_GA_20261211.md): đã đối chiếu log và sửa đồng hồ ghi thời gian; chưa chốt nguyên nhân hoặc mức ga ổn định.

[Xác nhận quay liên tục](docs/THU_XAC_NHAN_LIEN_TUC_20261211_221956.md): đã thử trên xe; nhánh dừng do chưa đủ 4 mẫu trước hạn 220 ms đã kích hoạt. Đã STOP/DISARM, chưa đi tới pha ga duy trì.

[Quét ga tự động một lần](docs/KET_QUA_QUET_GA_20261211_224215.md): đã chạy trên kê, tự dừng ở 1455 µs do số đo ngược dấu; 1450 chưa thử. Đã lưu CSV/biểu đồ, còn số đo bất thường sau STOP nên chưa chốt bản đồ ga.

[Chuẩn bị ngoại tuyến 09/12](docs/CHUAN_BI_CHAY_THAT_20261209.md) · [Đo nguồn logic, ESC tắt](docs/KIEM_TRA_NGUON_LOGIC_20261209.md): cả cụm đạt trong cửa sổ đo 60 s ngày 09/12.

[Mốc trước khi bật ESC](docs/TRUOC_KHI_BAT_ESC_20261209.md): đã kiểm preflight, định vị lặp lại và lượt thử bàn hữu hạn; còn thiếu hiệu chuẩn vật lý, chưa cho tự đỗ thật.

[Thử xe và Wi-Fi 10/12](docs/THU_BAN_VA_WIFI_20261210.md): đã thử ga thấp 1.5 trên gá, chưa xác nhận bánh quay; 16/16 ca Wi-Fi mô phỏng đạt. Camera/C1/ESP32 đạt lượt liên lạc 120 s; chưa nghiệm thu tự đỗ thật.

[Gói thử tăng ga 10/12](docs/THU_NGUONG_GA_20261210.md) là hồ sơ chuẩn bị cũ. [Bản 1.6 cập nhật 11/12](docs/HIEU_CHUAN_CHUYEN_DONG_20261211.md) đã nạp và thử, giữ giới hạn nhịp ≤0,3 s; chưa dùng làm bản tự đỗ.

[Rà soát khi ESC tắt 10/12](docs/RA_SOAT_ESC_TAT_20261210.md): sửa quãng đường, kiểm dừng và tìm đường qua khe hẹp; 44/44 ca mô phỏng đạt. ToF đã dò lại vị trí; giữa đuôi thực tế là 0x32, lượt kiểm sau gán đọc 98–103 mm.

[Bốn camera đồng thời 10/12](docs/ON_DINH_CAMERA_20261210.md): đã sửa lỗi khung rỗng làm đóng cả phiên; cả bốn camera + C1 + ESP32 đạt 120 s, khoảng 22 hình/s mỗi camera. Khung rỗng đầu vào còn xuất hiện ở lượt mở lại và được loại riêng; chưa nghiệm thu chạy xe thật.

[Tối ưu ứng dụng 10/12](docs/TOI_UU_TOAN_APP_20261210.md): giảm vẽ thừa ở sa bàn/camera/tab ẩn, sửa dữ liệu cũ và lỗi tự dựng bản đồ thiếu vòng C1; 450 kiểm thử tích hợp đạt. FSD 3D cảnh dày chưa đạt 60 FPS.
