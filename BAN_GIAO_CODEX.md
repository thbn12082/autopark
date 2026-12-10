# Bàn giao AutoPark · 10/12/2026

Tệp này mô tả trạng thái hiện tại. Các lượt đo cũ nằm trong tài liệu có ngày và `runs/`; không dùng nhãn cảm biến hoặc firmware của log cũ làm hiện trạng.

## Ứng dụng

- Năm trang: **Đỗ xe**, **Kết nối xe**, **Lái tay**, **Cảm biến**, **Quan sát xe**. Điểm vào: `run_app.py` → `autopark/ui/shell.py`.
- **Đỗ xe** dùng sa bàn/xe mô phỏng riêng, có bảng giải thích thuật toán. Không dùng chung Session với xe thật.
- **Quan sát xe** có Camera/C1, BEV, FSD 2D và FSD 3D. FSD nhận C1 trực tiếp; không có nút nạp bản ghi. Hai góc nhìn dùng chung phiên C1 và xe đích kéo/thả, tách khỏi sa bàn mô phỏng.
- **Kết nối xe** chia sẻ telemetry ESP32 và một luồng Pi cho các trang. Kết nối không tự ARM. Laptop hiện lập/bám đường; Pi thu và chuyển dữ liệu; ESP32 đọc cảm biến và xuất PWM.
- Mã hình học 3D, calibration, replay và công cụ chẩn đoán còn cần. Panel `chase_3d_panel.py` đã bỏ vì không còn caller; không xóa helper dùng bởi FSD chỉ vì tên cũ.

## Phần cứng và trạng thái nghiệm thu

- Pi 4, ESP32-S3, C1, bốn camera qua hub nguồn riêng; bốn VL53L1X, BNO085 và MT6701 đã gá theo báo cáo người lắp. MT6701 đã có nam châm, thay TCRT5000.
- Firmware gần nhất xác nhận đã nạp: **1.5**. Bản **1.6 chỉ chuẩn bị, chưa nạp**; gói build khớp nguồn sau dọn mã ở `runs/threshold_prepare_cleanup_20261210/`, gói cũ vẫn giữ. Xem [gói thử ngưỡng ga](docs/THU_NGUONG_GA_20261210.md). Không suy bản đang nạp từ cấu hình build mặc định.
- Trạng thái vật lý gần nhất người dùng báo: **ESC bật, bánh chủ động kê cao; người dùng không ở cạnh**. Lượt tối ưu app trước kết thúc DISARMED và nhả cổng. Đây không phải phép xác nhận trạng thái trực tiếp lúc đọc tệp.
- Mọi cờ `ready` trong [sensor_readiness.json](configs/sensor_readiness.json) còn **false**. Chưa nghiệm thu dấu/tỉ lệ MT6701, quãng phanh/độ trễ, góc lái, hướng IMU, tọa độ ToF và định vị đủ điều kiện tự đỗ thật. Liên lạc ổn không thay thế hiệu chuẩn.

| Vị trí ToF | Kênh trên dây (0-based) | Địa chỉ | XSHUT |
|---|---:|---|---|
| Giữa mũi | 3 | 0x33 | 3V3 |
| Giữa đuôi | 2 | 0x32 | GPIO18 |
| Góc đuôi trái | 0 | 0x30 | GPIO21 |
| Góc đuôi phải | 1 | 0x31 | GPIO2 |

Nguồn chuẩn: [tof_channels.json](configs/tof_channels.json), thứ tự logic `[3,2,0,1]`. Chỉ ánh xạ tại đầu vào laptop; không đổi dây/firmware. ToF SDA/SCL = GPIO6/7; MT6701 = GPIO8/9, 0x06. BNO085 SPI: CS10, MOSI11, SCK12, MISO13, INT14, RST15, PS0/WAKE16. ESC4, servo5.

## Tài liệu và bằng chứng cần đọc

- [README bằng hình](README.md); [sơ đồ cảm biến hiện tại](docs/images/readme/wiring-sensors.png), [sơ đồ nguồn](docs/images/readme/wiring-power.png). Generator hiện tại: `build_pictorial.py` và `capture_showcase.py` trong `docs/images/readme/`.
- [Dò lại vị trí ToF](docs/GAN_VI_TRI_TOF_20261210.md), [kiểm camera](docs/ON_DINH_CAMERA_20261210.md), [tối ưu app](docs/TOI_UU_TOAN_APP_20261210.md).
- Lượt tối ưu trước: `runs/app_optimization_20261210/completion.json`, 450 test tích hợp đạt. Không thay kết quả lịch sử bằng kết quả đợt dọn mã.
- [Rà soát/dọn mã 10/12](docs/RA_SOAT_MA_NGUON_20261210.md): đủ 471/471 tệp, 5 tệp cũ đã bỏ. Ba agent chia UI/perception, core, devices; devices đọc bổ sung 5 test UI và root kiểm tích hợp. Danh mục/tác giả duyệt từng tệp ở `runs/code_cleanup_20261210/coverage.json`. Tổng hợp 3.113 test đạt, 30 bỏ qua; lượt tích hợp cuối 444 đạt, 3 bỏ qua, source không đổi khi chạy. Các lượt lỗi trước sửa vẫn giữ trong log, không coi đây là một lượt full cuối đạt hết.
- `source_baseline.zip` giữ mã trước đợt dọn, bao gồm thay đổi chưa commit. Không reset/clean hoặc xóa ảnh, slide đồ án, dữ liệu hiệu chuẩn, mô hình, log đo, firmware và bản sao lưu.

## Phạm vi đợt dọn mã

Đã hoàn tất đọc/sửa/kiểm thử offline. Không kết nối Pi/SSH/serial/camera, không ARM/ga/lái, không flash/reset và không bật readiness. Chưa commit hoặc push trong nhiệm vụ này. Creep floor gần điểm dừng còn có thể vượt giới hạn phanh tính theo trễ; phương án cap trực tiếp chưa hội tụ nên chưa sửa controller. Năm nghi vấn phụ ở công cụ replay/hiệu chuẩn/train/xuất nhãn chưa tái hiện được ghi rõ trong báo cáo; không tính là lỗi đã xác nhận.
