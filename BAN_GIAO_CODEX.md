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

- **Lượt mới nhất khi người dùng vắng mặt:** đã kiểm thêm các lượt 120–300 s, đối chiếu byte ở Pi/laptop và tối ưu FSD 3D. Lượt cuối nhận 6.000 mẫu không thiếu số, nhưng ToF trước có 5 mẫu khoảng cách không hợp lệ, gồm 2 mẫu health không tốt; MT6701 −3…7 mm/s cùng biến động IMU ngắn. Hai lượt dài trước có 2 và 5 số thứ tự bị thiếu. Chưa xác định nguyên nhân các gián đoạn; không dùng riêng lượt đạt để kết luận đã hết lỗi. Chi tiết và tình trạng chốt: [báo cáo khi vắng mặt](docs/KIEM_KHI_VANG_MAT_20261210.md).

- Pi 4, ESP32-S3, C1, bốn camera qua hub nguồn riêng; bốn VL53L1X, BNO085 và MT6701 đã gá theo báo cáo người lắp. MT6701 đã có nam châm, thay TCRT5000.
- Firmware gần nhất xác nhận đã nạp: **1.5**. Bản **1.6 chỉ chuẩn bị, chưa nạp**; gói build khớp nguồn sau dọn mã ở `runs/threshold_prepare_cleanup_20261210/`, gói cũ vẫn giữ. Xem [gói thử ngưỡng ga](docs/THU_NGUONG_GA_20261210.md). Không suy bản đang nạp từ cấu hình build mặc định.
- Trạng thái mới nhất: người dùng cấp lại nguồn Pi và **xác nhận ESC đã tắt**. Đã kết nối `192.168.1.64`, đọc firmware **1.5**, đo đồng thời 120 s và kiểm hai vòng kết nối/ngắt qua các tab thật. Đồng bộ đạt. Lượt tích hợp đầu ghi ToF giữa mũi 0x33 mất phản hồi; **lượt đo lại mới nhất 30 s đã có 4/4 ToF hợp lệ 601/601, MT6701 giữ 0 mm/s, quan sát đạt** (`recheck_03/soak30/system_soak.json`). Chưa nâng readiness hoặc nghiệm thu chạy xe; lỗi trước và nhịp nhận trễ vẫn giữ trong lịch sử để theo dõi. [Báo cáo tích hợp](docs/KIEM_TICH_HOP_PI_20261210.md); bằng chứng `runs/live_integration_20261210/reconnected_01/`. Không ARM/chạy xe, phiên kiểm đã đóng. Mô tả Pi không phản hồi hoặc ESC bật bên dưới thuộc các lượt trước.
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
- **Tại thời điểm chốt riêng lượt FSD này**, ESC đã tắt nhưng Pi chưa kết nối được nên chưa kiểm tích hợp. Người dùng sau đó cấp lại nguồn; kết quả tích hợp mới nằm ở mục phần cứng đầu tệp và [báo cáo tích hợp](docs/KIEM_TICH_HOP_PI_20261210.md).

## Tối ưu xử lý hiệu chuẩn camera

- [Báo cáo camera 10/12](docs/TOI_UU_HIEU_CHUAN_CAMERA_20261210.md): Jacobian giải tích cho tinh chỉnh ngoại tham và cache lớp hướng dẫn chụp nội tham. Trên quan sát từ ảnh thật, riêng hàm tinh chỉnh nhanh 3–7,5 lần; lớp hướng dẫn nhanh 2,4–3 lần và trùng từng pixel. Không gọi đây là tốc độ toàn quy trình hoặc cải thiện độ chính xác vật lý tương ứng.
- Đã tái kiểm 106 ảnh nội tham và 12 ảnh ngoại tham. K/D khớp lại gần như trùng bản cũ. Nội tham kiểm trên ảnh giữ riêng RMS khoảng 0,125–0,309 px; camera 2 có điểm lệch 3,40 px. Nội tham live 1280×720 vẫn suy từ 640×480, phần rìa mở rộng cần chụp mới đúng mode và kiểm mốc sàn độc lập.
- **177 test liên quan đạt**, gồm năm ca mới; kiểm kiến trúc 0 vi phạm. Bằng chứng/hash: `runs/camera_calib_opt_20261210/completion.json`. Tệp `calibration/`, cấu hình xe và readiness giữ nguyên; chưa kiểm phần cứng hoặc thay hệ số. Bản camera và phần bỏ zoom ở tab Đỗ xe từ lượt trước đang ở máy, chưa commit/push.

## FSD 2D và thời gian xem trước

- [Báo cáo FSD 2D](docs/TOI_UU_FSD_2D_20261210.md): đồng hồ giao diện giữ phần lẻ nano giây; bản đồ vẽ nhóm 16 đa giác, giữ từng pixel trong các ca đối chiếu và giữ dữ liệu va chạm. Trường hợp trong suốt/ghép màu đặc biệt dùng cách vẽ cũ.
- Windows 1280×800, bản ghi C1: kéo/zoom **40,37 → 48,93 tư thế/s**, khoảng ngắt lớn nhất **80,65 → 51,55 ms**, số khoảng >50 ms **18 → 1**. Xem trước trong khoảng 20 s thực tiến **19,38 → 20,00 s**. Vẫn lấy mẫu 50 Hz; chưa đo cùng Pi/bốn camera thật.
- **591 test liên quan đạt**, gồm 34 ca mới; kiến trúc 0 vi phạm, nguồn không đổi khi kiểm. Bằng chứng `runs/fsd_2d_opt_20261210/completion.json`. Giữ trần tick 0,1 s; VehicleIO thời gian thực vẫn dùng đồng hồ I/O riêng.
- Đã rà 30 ca đường thẳng về phanh, có trễ và lượng tử lệnh. Ứng viên chặn rồi làm tròn xuống đạt cận lệnh trong nhóm đó, nhưng chưa kiểm đủ đường cua/đổi chiều/ESC thật; DONE trong runner không phải nghiệm thu đỗ xe. **Controller, firmware và các ngưỡng giữ nguyên; hạn chế ga bò gần điểm dừng chưa được chốt sửa.**
- Đợt FSD 2D cùng các sửa camera/bỏ zoom trước đó vẫn ở máy, chưa commit/push. Không truy cập phần cứng trong lượt này.

## Kết quả lượt tối ưu và kiểm ngoại tuyến

- Người dùng yêu cầu tiếp tục tối ưu khi **chưa có xe**, kiểm xong toàn bộ rồi báo. Đã kết thúc lượt kiểm phần mềm đã lên kế hoạch, không kết nối Pi/thiết bị hoặc thử chuyển động. [Báo cáo tổng hợp](docs/TOI_UU_NGOAI_TUYEN_20261210.md) và `runs/offline_optimization_20261210/completion.json` ghi kết quả và giới hạn; không đồng nghĩa hết khả năng tối ưu hoặc đủ điều kiện tự đỗ thật.
- BEV chỉ remap/trộn pixel có đóng góp và cache mẫu sọc có giới hạn. 200 khung so trước/sau trùng từng pixel; thời gian renderer đủ camera giảm khoảng 31–36% trong bài thử ảnh tổng hợp đúng kích thước. Không phải FPS toàn ứng dụng hoặc phép đo trên xe thật.
- Đã sửa metadata khung cũ khi mất camera và đếm đúng camera có ảnh hợp lệ. **180 test liên quan đạt**, gồm 17 ca mới; kiến trúc 0 vi phạm. Nguồn/hash/bằng chứng ở `runs/offline_optimization_20261210/bev_completion.json`.
- Nội/ngoại tham, cấu hình/readiness, firmware, controller và các sửa trước được giữ nguyên. Nhánh điều khiển, tác vụ nền/tìm đường và kiểm hồi quy đã có kết quả bên dưới. Các thay đổi vẫn ở máy, chưa commit/push.

### Tiếp tục: điều khiển và tìm đường

- [Tối ưu tìm đường](docs/TOI_UU_TIM_DUONG_20261210.md): chỉ mục không gian cho SAT ở cảnh đông, cache tám cảnh so giá trị để tránh băm toàn bộ mỗi bước. Giữ kiểm vùng quét/rollout, ngân sách và dung sai. 58 test hình học/cache đạt; kiến trúc 0 vi phạm. Hai cảnh +1.200 vật cản giảm trung vị 28–48%; cảnh nhỏ gần như không đổi.
- Ma trận bộ bám mở rộng 126 ca: ứng viên chặn theo cận tới dải dừng hết thời gian ở 18/42 điều kiện; ứng viên chặn tới đích vẫn vi phạm cận ban đầu. **Không ứng viên nào được nhận vào controller**. Bằng chứng: `runs/offline_optimization_20261210/control/`.
- Hồi quy đầy đủ đã kết thúc: **3.388 đạt, 18 bỏ qua**; sau các nhóm planner-budget/host/GPU/QEMU chạy riêng, tổng theo định danh là **3.399 đạt, 8 bỏ qua vì thiếu dữ liệu lịch sử, không còn test lỗi**. `verified_tests.json` liệt kê chính xác tám ca; không thay dữ liệu giả để báo đạt.
- Thử tải bootstrap thật/I/O giả: **100 lần đổi trang**, **12 lần hủy/lập đường lại**, SIM hoàn tất không va chạm, 16 đoạn FSD 2D/3D không lỗi callback. Chuyển trang lớn nhất 36,77 ms; đóng 26,09 ms, không còn worker AutoPark/slot finder. FSD 3D `offscreen` vẫn chỉ 21–27 lượt Paint/s và có hai nhịp heartbeat >100 ms (lớn nhất 168,07 ms); chưa thể gọi là hết giật hoặc đạt 60 FPS.
- `final_audit.json` xác nhận **447 tệp nguồn/test/tool** không đổi sau lượt kiểm, 33 cấu hình + 13 hiệu chuẩn + controller trùng hash cũ, nguồn firmware dùng cho host/QEMU khớp, kiến trúc 0 vi phạm. Đã cập nhật `work_status.json` và `planning/checkpoint.json`; không có tiến trình kiểm đang chạy cần theo dõi.
- Còn mở: hiệu năng FSD 3D, thiết kế/kiểm chứng bộ bám gần điểm dừng, tám ca thiếu dữ liệu, kiểm tích hợp và hiệu chuẩn xe thật. Phần kiểm đã xong không chứng minh các hạng mục này đã đạt. Chưa commit/push các thay đổi sau `35c5bd3`.

## Kiểm và tối ưu khi người dùng vắng mặt

- Đã kiểm đủ luồng Pi/bốn camera/C1/ESP32 và các tab với ESC tắt; không ARM, không phát lệnh chạy. Các phiên đã đóng, không còn cổng bị lượt kiểm giữ. Firmware vẫn 1.5; không nâng readiness.
- FSD 3D tái dùng hình xe đứng yên khi C1 cập nhật tường; xem trước xe ảo giữ cache tường riêng để không bị chậm. Cảnh live đã đo giảm 25–42% thời gian vẽ; chuyển động xe ảo gần như không đổi, ảnh trùng bản trước. Đối chứng vẽ từng mặt của cảnh live trùng pixel; không tuyên bố tất cả ảnh trước/sau cache đều trùng hoặc đạt 60 FPS.
- Bộ kiểm cuối liên quan FSD/kết nối **286/286 đạt**, nguồn không đổi. Tổng hợp các lượt theo định danh **3.421 đạt, 8 bỏ qua do dữ liệu gốc thiếu**; không gọi đây là một lượt full mới. Kiến trúc 0 vi phạm; hệ số hiệu chuẩn/config/firmware/controller được giữ nguyên.
- Ứng viên controller mới đạt 42 ca lý tưởng nhưng chỉ 6/36 ca với vùng chết giả định; không nhận vào app. Đã tìm thêm trên Pi, vẫn không có các bản ghi gốc cho tám ca lịch sử. Bản C1 mới được giữ riêng để kiểm độ lặp, không thay dữ liệu cũ.
- [Báo cáo chốt](docs/KIEM_KHI_VANG_MAT_20261210.md), [kế hoạch còn cần thao tác vật lý](docs/KE_HOACH_HIEU_CHUAN_20261210.md). Bằng chứng và biên nhận Git ở `runs/unattended_full_20261210/`; lượt này chốt cùng các tối ưu camera/BEV/FSD 2D/tìm đường và bỏ zoom SIM đã kiểm trước đó. Không đưa `picture/`, slide PPTX, mô hình, dữ liệu hoặc log đo vào Git.
