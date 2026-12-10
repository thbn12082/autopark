# Bàn giao AutoPark · 10/12/2026

Tệp này mô tả trạng thái hiện tại. Các lượt đo cũ nằm trong tài liệu có ngày và `runs/`; không dùng nhãn cảm biến hoặc firmware của log cũ làm hiện trạng.

**Tái cấu trúc 10/12:** [kiến trúc hiện hành](docs/KIEN_TRUC.md) dùng `bootstrap.AppServices` để ghép/cấp một kết nối, `application.ParkingService` và `ParkingWorkspacePort` để tách nghiệp vụ FSD khỏi widget, `QtParkingWorkspace` giữ luồng giao diện tương thích. `domain.readings.Reading` và `geometry.spatial_query.point_has_clearance` là định nghĩa chung; caller cũ còn alias. Mọi phần mới có comment/docstring tiếng Việt. `tools/check_architecture.py` và `tests/test_architecture_*.py` kiểm ranh giới; không đổi phân bố laptop/Pi/ESP32 hoặc các chốt nghiệm thu.

## Ứng dụng

- Năm trang: **Đỗ xe**, **Kết nối xe**, **Lái tay**, **Cảm biến**, **Quan sát xe**. Điểm vào: `run_app.py` → `bootstrap.desktop.run_cli` → `run_application` → `build_window` → `ui.shell.ShellWindow`.
- **Đỗ xe** dùng sa bàn/xe mô phỏng riêng, có bảng giải thích thuật toán. Không dùng chung Session với xe thật.
- **Quan sát xe** có Camera/C1, BEV, FSD 2D và FSD 3D. FSD nhận C1 trực tiếp; không có nút nạp bản ghi. Hai góc nhìn dùng chung phiên C1 và xe đích kéo/thả, tách khỏi sa bàn mô phỏng.
- **Kết nối xe** chia sẻ telemetry ESP32 và một luồng Pi cho các trang. Kết nối không tự ARM. Laptop hiện lập/bám đường; Pi thu và chuyển dữ liệu; ESP32 đọc cảm biến và xuất PWM.
- Mã hình học 3D, calibration, replay và công cụ chẩn đoán còn cần. Panel `chase_3d_panel.py` đã bỏ vì không còn caller; không xóa helper dùng bởi FSD chỉ vì tên cũ.

## Phần cứng và trạng thái nghiệm thu

- Pi 4, ESP32-S3, C1, bốn camera qua hub nguồn riêng; bốn VL53L1X, BNO085 và MT6701 đã gá theo báo cáo người lắp. MT6701 đã có nam châm, thay TCRT5000.
- Firmware gần nhất xác nhận đã nạp: **1.5**. Bản **1.6 chỉ chuẩn bị, chưa nạp**; gói build khớp nguồn sau dọn mã ở `runs/threshold_prepare_cleanup_20261210/`, gói cũ vẫn giữ. Xem [gói thử ngưỡng ga](docs/THU_NGUONG_GA_20261210.md). Không suy bản đang nạp từ cấu hình build mặc định.
- Trạng thái mới nhất ở lượt kiểm tích hợp 10/12: **người dùng xác nhận ESC đã tắt**. Pi chưa phản hồi tại địa chỉ đã lưu và các địa chỉ cũ; người dùng nghi sạc dự phòng hết pin. Chưa xác nhận nguyên nhân nguồn từ thiết bị, chưa mở cổng cảm biến hoặc bắt đầu lượt kiểm. Bằng chứng: `runs/live_integration_20261210/`. Các mô tả ESC bật bên dưới thuộc những lượt trước.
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

Đã hoàn tất đọc/sửa/kiểm thử offline. Không kết nối Pi/SSH/serial/camera, không ARM/ga/lái, không flash/reset và không bật readiness. Đợt dọn mã đã commit/push lên `main` tại `6f32b3a4e25765782f8b2dcc20aa1d8753068016`; đây là mốc gốc của đợt kiến trúc bên dưới. Creep floor gần điểm dừng còn có thể vượt giới hạn phanh tính theo trễ; phương án cap trực tiếp chưa hội tụ nên chưa sửa controller. Năm nghi vấn phụ ở công cụ replay/hiệu chuẩn/train/xuất nhãn chưa tái hiện được ghi rõ trong báo cáo; không tính là lỗi đã xác nhận.

## Kết thúc đợt kiến trúc 10/12

- Hai agent đã hoàn tất tách nghiệp vụ đỗ xe, tập trung khởi tạo/kết nối và review chéo. Root tích hợp, gỡ phụ thuộc ngược và bổ sung bộ kiểm ranh giới kiến trúc.
- Tổng hợp theo định danh test, lấy kết quả mới nhất: **3.192 đạt, 30 bỏ qua, không còn lỗi chưa xử lý**. Lượt toàn bộ đầu có một lỗi mock hợp đồng đặt đích; đã sửa kỳ vọng và chạy lại. Lượt tích hợp cuối: **478 đạt, 2 bỏ qua**, mã không đổi trong lúc chạy. Đây là tổng hợp nhiều lượt, không phải một lượt full mới đạt hết.
- Demo qua bootstrap thật với I/O giả: dựng đủ năm trang, dùng chung kết nối cho bốn trang xe, SIM có Session riêng; ca cua 90° kết thúc `COMPLETED`, không va chạm. Không truy cập thiết bị thật.
- [Hồ sơ kiểm chứng](docs/KIEM_CHUNG_KIEN_TRUC_20261210.md), [bài trình bày/demo](docs/TRINH_BAY_KIEN_TRUC.md), [quy tắc thêm mã](docs/QUY_TAC_KIEN_TRUC.md). Bằng chứng gốc: `runs/architecture_redesign_20261210/`; `baseline.zip` là mã tại commit gốc, `completion.json` ghi kết quả/hàm băm cuối.
- Tại thời điểm kết thúc riêng đợt kiến trúc, thay đổi chưa commit/push; sau đó được gom vào đợt chốt bên dưới. Không đổi `configs/`, `firmware/`, chốt an toàn hoặc trạng thái nghiệm thu. Ảnh/slide không liên quan, dữ liệu và log cũ được giữ nguyên. `MainWindow`, `SlotPicker`, `CarConnection` và CLI cũ vẫn có luồng tương thích qua adapter; chưa tách hết mọi cửa sổ.



## Rà soát tiếp sau kiến trúc

- Đã sửa nhận kết quả nền cũ, đóng worker và ngắt kết nối gây chờ UI; kiểm thêm đổi nguồn C1 khi đang dựng bản đồ và thử lại cho nguồn mới. Tính toán tìm ô ở `application/slot_search.py`; giữ tương thích CLI và các chốt điều khiển.
- Tổng hợp kiểm chứng: **3,284 đạt, 12 bỏ qua do dữ liệu thật thiếu**. Có CPU Torch/ONNX, MSVC, QEMU và OpenGL riêng; không cộng trùng. 100 lần đổi trang, 12 lần hủy/lập lại; SIM hoàn tất, không va chạm.
- [Báo cáo và giới hạn](docs/RA_SOAT_SAU_KIEN_TRUC_20261210.md); bằng chứng `runs/architecture_review_20261210/completion.json`. Giữ các log lỗi trước sửa.
- Người dùng trả lời ESC vẫn bật hoặc chưa kiểm tra được: **chưa thử ngắt/kết nối lại Pi thật**, không mở serial/SSH/camera thật hoặc nạp firmware. QEMU chạy bản sao riêng. Cấu hình/firmware/readiness giữ nguyên. Các thay đổi được gom tiếp vào đợt chốt bên dưới.

## Đợt chốt mã và chuẩn bị hiệu chuẩn

- [Báo cáo đợt chốt](docs/CHOT_DU_AN_20261210.md): tối ưu vùng vẽ và cơ sở chiếu, giữ hình học/che khuất; event loop 3D từ 38,15 lên 45,01 lượt vẽ/s, tư thế khác nhau từ 38,15 lên 41,46/s trong cảnh phát lại đã đo. Chưa đạt 60 FPS.
- Khôi phục dữ liệu gốc cho 4 test WoodScape/RoadAnomaly21/DROW, còn 8 test thiếu dữ liệu lịch sử. Không thay dữ liệu giả để báo đạt; bản sao `frozen_splits` giữ riêng với đúng loại.
- [Hồ sơ đo](docs/KE_HOACH_HIEU_CHUAN_20261210.md) và mẫu MT6701/ToF/IMU đã chuẩn bị. Sửa tài liệu cũ còn ghi sai ToF, firmware và nơi chạy bộ bám; không đổi cấu hình đo/điều khiển.
- Người dùng tiếp tục xác nhận ESC vẫn bật hoặc chưa kiểm tra được: phần Pi thật, góc lái, phanh và hiệu chuẩn vật lý còn chờ. Không nạp firmware, không ARM/chạy motor.
- Đợt này được người dùng yêu cầu commit/push lên `thbn12082/autopark`; mã nguồn, kiểm thử và tài liệu được chốt cùng nhau. Kết quả hash/kiểm chứng Git nằm tại `runs/finalize_project_20261210/completion.json`; không đưa `picture/`, slide PPTX, dữ liệu, môi trường Python và log đo vào commit.

Kết quả cuối đợt chốt: **3,301 test đạt, 8 bỏ qua** (tổng hợp không đếm trùng); nhóm tích hợp cuối 626 đạt và GPU được kiểm riêng.

## Tối ưu tiếp FSD ngoại tuyến

- [Báo cáo lượt tiếp 10/12](docs/TOI_UU_FSD_TIEP_20261210.md): tái dùng lệnh đường liền, bóng tối đa bốn tư thế và điểm LiDAR đã chiếu; dữ liệu mới/góc nhìn/thân xe thay đổi được làm mới. Nét đứt/không khử răng cưa và khi kéo/xoay vẫn vẽ trực tiếp. Không đổi hình học, chốt an toàn hoặc phiên mô phỏng.
- So với `c1bffc4`, event loop offline bản cuối: **44,00 → 45,61 lượt Paint/s**, **40,66 → 41,61 tư thế khác nhau/s**. Đo vẽ xen kẽ giảm trung vị 5,6–8,0% ở ba góc nhìn; chưa chứng minh tốc độ trên xe thật hoặc đạt 60 FPS.
- Lượt kiểm liên quan cuối: **344 đạt, 0 lỗi/bỏ qua**, gồm 20 ca mới; nguồn không đổi trong lúc chạy, kiểm kiến trúc 0 vi phạm. Không tính đây là lượt full thay cho tổng hợp 3,301 cũ. Tám ca lịch sử kiểm riêng vẫn bỏ qua vì thiếu dữ liệu gốc; không thay dữ liệu/kỳ vọng.
- Git, Drive, danh mục ZIP dự án và GitHub release/artifact chưa cung cấp đúng dữ liệu còn thiếu. Danh sách và phạm vi tra cứu: `runs/fsd_followup_20261210/data_search_report.json`; kết quả cuối/hash/ảnh: `completion.json` trong cùng thư mục. Người dùng đã yêu cầu chốt/push; kết quả xuất bản và đối chiếu commit nằm ở `publish.json` cùng thư mục.
- **Hiện tại ESC đã được người dùng xác nhận tắt; Pi ở lượt kiểm gần nhất chưa kết nối được.** Chưa mở cổng thiết bị hoặc làm kiểm tích hợp/hiệu chuẩn mới. Tiếp theo cấp lại nguồn Pi rồi kiểm Pi + bốn camera + C1 + ESP32, thử ngắt/kết nối và dữ liệu mới ở các tab, trước khi hiệu chuẩn.
