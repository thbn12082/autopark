# Bàn giao AutoPark

**README bổ sung ca + đủ tab 08/12:** người dùng yêu cầu làm lại vì bản 299a97f chỉ có mạch và màn hình chờ 2D. Đã tạo 5 agent mới (case/tabs/fsd/story/verify), báo cáo `runs/readme_case_20261208/`. README mới đưa ảnh động WebP FSD3D lên đầu, ca C1-NEAR-01 trước/đường/kết quả cả 2D và3D, gallery đủ 5 trang +4 subtab; giữ hai sơ đồ lắp dây. Công cụ riêng `docs/images/readme/capture_showcase.py`, không sửa production live-only hoặc mở phần cứng. Ca từ C1 ghi thực 08/12, đích đặt tay (-.45,+.28,-50°), đường .57258m/1 cusp; xe SIM COMPLETED ~6.165s, sai số .008947m/.06033°, không va chạm. Đã chạy riêng đến COMPLETED, không chỉ dừng preview. Camera 29/11 và mẫuESP32 08/12 minh họa độc lập, ghi nhãn ngoại tuyến và hash ở showcase/evidence.json. Không nhận đó là tự đỗ thật. Nguồn ảnh UI theo trạng thái hiện có, không fake pi_lidar hay thêm tính năng nạp bản ghi.

**README bằng hình 08/12:** hoàn tất 5 agent CLI (GPIO, nguồn, kiến trúc, người mới, hình vẽ), báo cáo `runs/readme_visual_20261208/`. Người dùng bác sơ đồ khối và yêu cầu theo ảnh mẫu lắp dây: hình bo thật/tham chiếu + dây màu nối từng chân; ít chữ. Đã bỏ 5 sơ đồ khối thử, thay README bằng 2 hình lắp dây (`docs/images/readme/wiring-sensors`, `wiring-power`, PNG+SVG) và 2 ảnh UI ngoại tuyến. Hình chính có Pi/hub/camera/C1/ESP32 + 4 ToF + MT6701/BNO085; hình phụ nguồn/ESC/motor/servo. Kiểm 16 GPIO theo firmware và mọi đầu dây cảm biến; mapping XSHUT21/2/18/3V3. Không đo mới trên xe; nguồn Pi/hub/pack và tải servo còn phần chưa xác minh, ghi ở SOURCES.md. Không tự khẳng định pin2S/DC–DC đã lắp. README bỏ toàn bộ CLI/code cài đặt; giữ luồng SIM riêng và FSD2D/3D live-only. Hình components từ thư viện v1 nhưng các chú thích trạng thái/nguồn đã sửa theo hiện tại. Đã tải ảnh Pi4 từ Wikimedia (Laserlicht, CC BY-SA4) làm ảnh tham chiếu, ghi nguồn. Chưa commit/push; không đụng phần cứng hoặc Computer Use.

**23:xx 08/12 — FSD chỉ live:** người dùng yêu cầu bỏ hoàn toàn Nạp C1/Nạp bản ghi trong Quan sát xe. Fsd2DPanel.live_only=True; nguồn nhận chỉ pi_lidar hợp lệ, API nhập file bị từ chối. ParkingBridge chuyển live qua load_live_scans; lưu trung gian nội bộ để giữ pipeline dựng map cũ, không phải cho người dùng nạp dữ liệu. FSD3D ẩn nút file ở cả bố cục rộng/hẹp khi gắn phiên live. Cửa sổ cũ chạy từ 22:43 chưa nạp code, đã khởi chạy lại lúc 23:04; bản chỉ-live được sửa sau đó. Người dùng nhấn Escape dừng Computer Use trước lần khởi động lại tiếp theo, nên chưa nạp bản chỉ-live vào cửa sổ đang chạy. Không tiếp tục điều khiển UI khi chưa được người dùng cho tiếp tục.

**Mới nhất 08/12 — hình xe/vật cản 2D + tách phiên:** người dùng sửa rõ: KHÔNG thêm panel, chỉ làm đẹp hình xe/vật cản; sau đó yêu cầu bo mềm, giảm cỡ xe hiển thị. Đã xóa toàn bộ thử nghiệm `parking_workspace.py`, phục hồi bố cục cũ. `car_2d_art.py` vẽ thân/kính cong, nóc sơn, LED mảnh; `items.py` vật cản tô khối nhẹ, đường ở dưới xe, chấm đổi chiều nhỏ hơn. `SimulationParkingWindow` mặc định fit toàn cảnh với padding 0,88, chỉ SIM và từ chối nạp C1/mượn link. Quan sát xe có `Fsd2DPanel` giữ Session C1 riêng; FSD3D provider trỏ nó, shell không còn trỏ tab Đỗ xe. Dữ liệu thiếu không thay bằng sa bàn mẫu; nguồn trực tiếp và map chốt phân biệt. Kiểm chọn lọc 151 bài đạt; sau sửa hình/zoom cuối, 17 bài liên quan đạt. Luồng bản ghi C1 plan≈1,46 s → PREVIEW → DỪNG về READY; xác nhận mô phỏng không bị sửa. Bằng chứng `runs/parking_ui_redesign_20261208/`, ảnh cuối `final/parking_ready.png`. Chưa commit/push, không phần cứng. Lượt này tiếp tục thay đổi cục bộ FSD3D của lượt trước.

**FSD 3D (08/12, sau commit eb3b555):** đã thiết kế lại bằng 3 agent rà soát; tên tab là FSD 3D. Header có nguồn và DỪNG cố định, cảnh chính + inspector bên phải khi rộng/tự xuống dưới khi hẹp, ToF thành 4 tile, Chi tiết mở dữ liệu đầy đủ. Giữ alias lớp cũ và shared Session. Bỏ viền hàng rào của tấm LiDAR, giữ đo/UNKNOWN/tỷ lệ. Ảnh và kiểm thử tại `runs/fsd_3d_redesign_20261208/`. Đây là thay đổi giao diện ngoại tuyến, không thao tác phần cứng.

Kiểm cuối: 133 bài đạt (12 tệp, `final_tests.xml`); ảnh 700/900/1100/1280 px; ca C1 lập đường 1,27 s, READY → PREVIEW → DỪNG → READY. Bốn thẻ ToF kiểm bằng log ESP32 phát lại riêng, hết hạn xóa số đo. Ba agent CLI hoàn tất báo cáo layout/scene/workflow, root tích hợp. Thay đổi mới chưa commit/push; snapshot hash `docs/verification/current-state.json` thuộc đợt công bố trước đó. Cần mở lại ứng dụng để nạp UI mới.

**Xe FSD thiết kế lại lần 2 (08/12):** hai agent thiết kế mesh/render và rà soát; parent ghép, sửa giao nhau thân/cabin và kiểm. Mô hình `ui/fsd_vehicle_mesh.py` 658 mặt, thân bo góc, canopy kính tối, mâm 5 chấu, đèn quấn góc, bóng tiếp xúc. Giữ footprint/wheelbase; chiều cao và chi tiết minh họa. Bám sau 145°/34°/2,6 m. Bằng chứng `runs/fsd_vehicle_redesign_20261208/`, 75 bài UI/tỷ lệ/ToF/liên kết phiên/cache đạt và kiểm hình học 6 cấu hình. Không tác động phần cứng.

**FSD/đỗ xe 08/12/2026, lượt mới nhất:** hoàn tất 3 agent (CLI: ui/scale/performance, báo cáo `runs/fsd_upgrade_20261208/agent_*_report.md`). Chọn ô/kiểu đỗ, đích gần bấm/kéo hướng, preview có xe ảo, chung Session; bản đồ chưa neo vẫn không được coi là đủ START. Sửa STRtree/cache toàn cảnh, raster/heuristic và RS `break` sai; UI gom `ban_do_*` vào lớp tĩnh, không đổi dữ liệu vật cản/UNKNOWN. Tái hiện trên `c1_dung_yen_20261208_205355_293758.npz`: 1.201 vật cản, 3/3 timeout 8 s trước sửa → 3/3 OK 0,80–1,39 s sau sửa. Median refresh 295,55→7,72 ms; ảnh/bằng chứng `runs/fsd_upgrade_20261208/{baseline,after,integration}`. Xe 0,294×0,160 m lấy từ Session; top-down chiếu mọi lớp lên mặt đất; độ cao chỉ minh họa, yaw C1 chưa hiệu chuẩn. Toàn lượt offline, không mở phần cứng/ARM/lệnh chạy. Xem `docs/FSD_BETA.md`. Những lỗi ToF/tracker/evaluator trong báo cáo thuật toán trước vẫn là việc riêng chưa sửa; không suy từ kết quả FSD rằng xe đủ tự đỗ thật.

**Giao diện 08/12/2026:** mục tiêu mới của người dùng là đẹp, hiện đại, ít chữ và dễ dùng. Đã đổi theme/điều hướng năm trang, rút gọn Kết nối và Lái tay, đưa GPIO/thống kê cảm biến vào nút Chi tiết; mỗi nguồn tốc độ dùng cùng một ô với nhãn MT6701/mô phỏng/chưa rõ đúng nguồn. FSD tách thanh hành động khỏi bản đồ, không che thông báo. Giữ các trang/khung đã bỏ trước đây ở trạng thái ẩn. Không đổi quyền ARM, nguồn dữ liệu, kiểm dữ liệu quá hạn hoặc chốt START. Bằng chứng tại `runs/ui_refresh_20261208/`: ảnh trước/sau, cửa sổ nhỏ, mô phỏng/quá hạn và các báo cáo pytest; 137 bài duy nhất đạt, kiểm phím Ctrl+1/2 bằng Qt. Không gửi lệnh cho xe trong đợt làm giao diện.

08/12/2026: MT6701 đã gá nam châm, I²C1 SDA GPIO8 / SCL GPIO9, địa chỉ 0x06. Lượt motor 0,6 s thu 279/279 mẫu không lỗi, đo trung bình 98,7 RPM, tương đương 0,382 m/s với bánh 74 mm và tỉ lệ 1:1. Còn nghiệm thu dấu tiến/lùi và hiệu chuẩn quãng đường.

**Hiện tại 08/12/2026:** đã nạp firmware chính **v1.4 PWM mạch hở** khi ESC tắt, SHA256 `5c6a22928a8b811d8e58c31d9901eb9d10415e7f3e83937e7849b297c7d01e97`, xác minh flash và giữ nguyên bootloader/phân vùng. Bản thử MT6701 trước đó đã được sao lưu và xác minh. `runs/esc_off_preparation_20261208/deployment.json` lưu đầy đủ. HELLO 1.4, MT6701, DISARMED/NONE; 90 s đo riêng có 1.800 mẫu hợp lệ ở cả sáu cảm biến, không mất/lỗi/reset. Không ARM, không gửi lệnh chạy. STOP disable bị BAD_STATE khi đang DISARMED (đúng trạng thái chưa cho lái); DISARM được ACK, đầu ra tham chiếu và effort luôn 0. Không coi đây là thử phanh.

**Cập nhật tiếp 08/12:** sau sự cố nguồn lúc 18:48, thử từng camera và tăng dần bốn camera đều ổn. Khởi động C1 trước rồi từng camera giúp lượt toàn hệ thống 120 s đạt: 2.400 telemetry không lỗi/reset, camera ~23,8 fps, C1 ~10 Hz, không có thêm sự kiện nguồn/USB. Đã tích hợp thứ tự này vào `remote_view_sender.start_workers`; không coi đây là chứng nhận nguồn khi có động lực. Đồng thời sửa `VehicleLink.shared` chuyển telemetry sang adapter màn hình trong lúc giữ cổng; thử thật phiên quan sát 160/160 khung, không lệnh chạy. Xem [báo cáo chuẩn bị](docs/CHUAN_BI_TU_DO_20261208.md). Chốt hiệu chuẩn/định vị vẫn chưa đạt; MT6701 giữ direction=-1 và chu vi danh định 232478 µm/vòng, vòng kín chưa bật. Còn cần biết xe đang kê hay ở sàn khu thử và có các mốc đo thật. Các mục có ngày cũ dưới đây là lịch sử.


Lượt kiểm 05/12: người lắp báo đã gá 4 ToF và BNO085. Nguồn hub camera riêng đã hết sự kiện USB quá dòng trong lượt đồng thời 45 s `runs/camera_external_power_20261205_081556/` (900 telemetry không lỗi; còn cờ nguồn lịch sử `0x50000`). Lượt hộp thử `runs/rear_tof_target20cm_20261205_081953.json`: 201/201 mẫu hợp lệ cả 4 ToF, giữa đuôi 263–269 mm so với 20 cm người lắp báo; chưa nghiệm thu sai số.


Trang **Bản đồ LiDAR** (05/12): luồng mới kết nối dùng chung Quan sát xe → ghi vị trí 15 s tự lưu/thêm → dựng bản xem thử → theo dõi tương đối, không đổi tab. Bản ghi lỗi/hủy không tự thêm, chức năng chọn tệp/mở bản đồ/replay vẫn ở nâng cao. Không mở cổng C1 lần hai, không ARM, không tự đánh dấu map đủ nghiệm thu.

Trang **Quan sát xe** (05/12): đã bỏ hai thẻ **3D quanh xe** và **3D bám xe** khỏi giao diện; chỉ còn Camera và C1, BEV, FSD beta. Giữ mã nguồn dựng 3D và kiểm thử độc lập; không đổi luồng dữ liệu hay điều khiển xe. Khi hiệu chuẩn camera, chỉ dựng lại BEV.

Tối ưu **FSD beta** (05/12): gộp chiếu các mặt 3D CPU, giữ mọi điểm/tấm, bỏ chuyển đổi ảnh Qt của các ô ẩn và làm mới cảnh không đổi. Benchmark C1 ghi cũ, canvas 1000×640: median vẽ 46,25→14,25 ms, p95 52,11→17,02 ms; không phải FPS thật trên xe. C1 vẫn ~10 Hz, FSD chỉ xem.

**BEV và FSD beta** (05/12): lớp quan sát ToF xanh riêng từ 4 VL53L1X, cung tại tầm đo theo bố trí v1 chưa hiệu chuẩn, không suy vùng trống hoặc đưa vào bộ lái. Dùng telemetry thật cùng Pi hoặc phiên riêng chỉ đọc sau kiểm cổng; rời trang/tắt thì nhả phiên của lớp xem. Dữ liệu quá 0,5 s ẩn.

**Đồng bộ kết nối 06/12:** nút Kết nối xe là nơi chọn Pi duy nhất; chỉ HELLO/telemetry, không tự ARM. Cảm biến ESP32 tự dùng lịch sử chung, Lái tay/BEV/FSD đọc cùng serial, Quan sát xe và map dùng một luồng camera/C1 đúng IP. Chờ phiên đọc riêng thuộc app nhả cổng nếu đang có; không đóng phiên ngoài app. Đỗ xe hiển thị/kiểm kết nối chung, quyền chạy thật vẫn chưa nghiệm thu và không mở cổng thứ hai. Kiểm tích hợp 06/12: 393 đạt, 2 bỏ qua, 0 lỗi (`runs/central_connection_final_20261206.xml`), có bài một lần bấm kết nối với bo loopback và luồng Pi giả đồng bộ các tab. Chưa thử trên Pi thật vì IP cũ không phản hồi lúc cập nhật.

**Tự đọc tất cả tab (06/12):** BEV/FSD tự hiện ToF từ ESP32 chung, không cần tick kể cả camera/C1 mất; Bản đồ LiDAR tự hiện scan trực tiếp nếu chưa dựng map; Đỗ xe tự hiện firmware/ToF/gyro/tốc độ thô; Lái tay đọc telemetry tách rõ khỏi Bật lái. Dữ liệu quá hạn tự ẩn. Nút ghi/dựng map vẫn là thao tác tạo dữ liệu, ARM vẫn là thao tác điều khiển riêng.


Bản bàn giao gốc cập nhật 02/12/2026. Bản dài cũ (lịch sử từ tháng 9) vẫn còn trong lịch sử git.

## Hiện trạng

```
Phần cứng
├── Pi 4 Model B 8 GB trên xe, nối laptop qua Wi-Fi LAN
├── ESP32-S3 (flash 16 MB) cắm USB vào Pi
│   └── firmware env esp32s3_16mb_pwm: ESC GPIO4, servo GPIO5, đã chạy trên bàn thử 25/11
├── 4 camera USB + LiDAR C1 nối Pi, xem được trên laptop
└── MT6701, BNO085, 4 × VL53L1X: ĐÃ ĐẤU NỐI vào ESP32; chưa gá hoàn chỉnh trên xe (02/12)
    ├── ESP32 hiện chạy firmware thử v1.0 GPIO21/2 + retry khởi tạo front (tắt PWM, không cấu hình chân ESC/servo)
    ├── Cả 4 ToF đã phản hồi; lượt 20:42 trước/sau/phải 100% hợp lệ, trái có số thô 33–39 mm, dưới vùng dùng
    ├── MT6701 đọc được I²C, chưa gắn nam châm; BNO085 đọc tốt qua SPI, chưa kiểm trục gá
    ├── firmware chính: MT6701 ở chế độ chỉ đo (AP_CLOSE_SPEED_LOOP=0); BNO085 chạy ở tác vụ riêng trên lõi 0
    │   └── src/core: speed_estimator, tof_bank, imu_bank; tools/thu_mt6701.py, thu_bno085.py, thu_quang_dung.py
    ├── góc lái: suy từ xung servo, không gá MT6701
    ├── 4 × VL53L1X: I²C 0 chung SDA GPIO6, SCL GPIO7; XSHUT trước GPIO21, sau GPIO2, trái GPIO18, phải → 3V3
    ├── MT6701 tốc độ: I²C 1, SDA GPIO8, SCL GPIO9
    └── BNO085: SPI, CS GPIO10, MOSI GPIO11, SCK GPIO12, MISO GPIO13, INT 14, RST 15, PS0 16

Phần mềm (chạy trong mô phỏng)
├── tìm ô đỗ trên bản đồ LiDAR ......... autopark/planning/slot_finder.py
├── nút "Tìm ô đỗ", bấm chọn ô ......... autopark/ui/slot_picker.py
├── chạy kín quét → tìm ô → đỗ ......... autopark/simulation/slot_run.py
├── xe đo thật ......................... configs/vehicle_measured.json (góc lái, tốc độ còn giả định)
├── nút "Ghi LiDAR" trên cửa sổ Pi ..... autopark/ui/remote_sensor_view.py → runs/lidar_pi/
├── trang Bản đồ LiDAR (02/12) ......... ui/lidar_mapping.py, application/lidar_mapping.py: ghép các bản ghi đứng yên, giữ lại scan để kiểm, theo dõi tâm C1 tương đối từ luồng Quan sát xe, không mở cổng ngoài; bản xem thử không cho START
├── mã nguồn 3D quanh xe (thẻ đã bỏ) .. autopark/perception/surround_3d.py, ui/surround_3d_panel.py
├── mã nguồn 3D bám xe (thẻ đã bỏ) .... ui/chase_3d_panel.py, perception/live_obstacles.py
└── thẻ "FSD beta" (30/11) ............ ui/fsd_beta_panel.py, ui/splat_gl.py, perception/places.py
    (cần địa điểm đã quét: docs/FSD_BETA.md)

Hiệu chuẩn camera
├── nội tham 4 camera đạt ............. calibration/cam_p1..p4.json
└── ngoại tham BEV: 4 tờ ChArUco in .... calibration/bang_in/to_ngoai_tham/ (chờ in và chụp)
```

## Kiểm tra bàn thử ngày 02/12/2026

- **Lượt mới nhất 20:42:** Pi hiện IP `192.168.1.64`, ESP32 `/dev/ttyACM0`. Đã chuyển XSHUT trước sang GPIO21, sau sang GPIO2. Hoán đổi trước/sau và quét lại với LOW 60 ms/nhả Hi-Z/chờ ≥20 ms, thử lại khi chưa ACK, đã tách đủ 0x30/31/32/33. Cả bốn ToF có bằng chứng đo được; không xác nhận module hỏng. `runs/all_sensors_gpio21_gpio2_20261202_204247.json`: 200 bản ghi/10 s, ~20 Hz, không mất/khung lỗi, trước 186–193 mm, sau 45–55 mm, trái 33–39 mm (dưới vùng dùng), phải 226–231 mm, MT6701/BNO085 200/200 số đo. Vẫn chưa gá/hiệu chuẩn, MT6701 chưa có nam châm; giữ readiness false.
- Firmware đang nạp: `runs/firmware_sensor_only/firmware_gpio21_front_retry_v1_0.bin`, SHA-256 `c9e511990de9dd3c28eaa662a92b4517986cb6053cefdcda19db672c1489340b`. Bản thử v1.0 xây từ HEAD cũ với XSHUT 21/2 và retry front; không PWM. Mã nguồn chính thức **đã tích hợp mapping và retry** vào env mặc định `esp32s3_16mb_sensor_only` v1.1 và `diag`; build đạt, binary/manifest tại `runs/firmware_sensor_only/gpio21_2_v1_1_canonical/`. Firmware 1.1 **chưa nạp** trong lúc người dùng vắng mặt, cần kiểm timing I²C/health thực tế sau này.
- **Soak đồng thời 20:57–20:59 (người dùng vắng mặt):** `runs/combined_readonly_soak_20261202_205658/report.json`, 119,89 s chồng lấp, 2.398 telemetry ESP32, tất cả sáu cảm biến có số thô; 4 camera 1280×720 khoảng 23,8 fps, C1 1.203 vòng 10,02 Hz; không mất khung/seq gap, 14/14 Pi `0x0`. Đọc trước/phải hợp lệ, sau/trái gần dưới vùng dùng; MT chưa có nam châm. Không ghi ảnh/ARM/flash. Công cụ tái hiện trong `application/system_soak.py` và `rig/stream_metrics.py`, thử Pi thật 20 s cũng đạt quan sát (`runs/system_soak_tool_verified_20261202/system_soak.json`).
- Bản ghi C1 **thật** mới `runs/combined_readonly_soak_20261202_205658/c1_readonly_capture.npz`, 1.203 vòng; ghép 833 vòng, 358 holdout sau bỏ warmup, 8/8 kiểm giữ lại khớp ở 4 cm lẫn 2 cm. Replay 356/358, 100% sau 2 vòng xác nhận; p95 54,1/94,7 ms. `preview_4cm`, `preview_2cm` và `replay_*_holdout` trong cùng thư mục soak. Không có mốc neo hoặc chuẩn tư thế độc lập, luôn `session_ready=false`.

Các dòng dưới là lịch sử lượt thử cũ trước khi sửa GPIO21/2:

- Pi đã kết nối mạng Wi-Fi chia sẻ của laptop; tại lần thử, IP Pi là `192.168.137.151`, ESP32 là `/dev/ttyACM0`.
- Hai lượt ghi cảm biến 120 giây qua firmware kiểm tra: không mất bản ghi, Pi không báo thiếu áp. Lượt cuối có 393 bản ghi, ToF sau 247–308 mm, trái 121–128 mm, phải 962–992 mm sau khởi động; cả ba có 384/384 bản ghi hợp lệ. BNO085 khoảng 20 Hz (2.348 sự kiện), góc hướng dao động 0,4°. MT6701 đọc được 393/393 bản ghi, chưa thể dùng góc do chưa có nam châm.
- ToF trước lúc đầu người dùng nghi hỏng và đặt linh kiện. Sau phép quét XSHUT, cần loại trừ dây/nguồn tại module trước khi kết luận. Các cảm biến chưa gá hoàn chỉnh; không coi lần kiểm này là nghiệm thu độ chính xác hoặc chạy thật.
- Log ASCII chỉ lưu trên máy: `runs/sensor_check_20261202_160931.log`, `runs/sensor_check_20261202_161437.log`.
- Thêm trang **Cảm biến ESP32** (`ui/sensor_monitor.py`, `application/sensor_monitor.py`): giám sát chỉ đọc qua Pi; hiểu cả firmware kiểm tra ASCII và telemetry firmware chính (HELLO/PING, không ARM), có mô phỏng. Đã thử cả hai luồng thật. `configs/sensor_readiness.json` lưu bằng chứng gá và hiệu chuẩn, dùng cho trang giám sát, preflight và chốt trước START trên xe thật; các cảm biến hiện đều chưa nghiệm thu.
- Nạp env `esp32s3_16mb_sensor_only` lên ESP32 thật sau khi nguồn/USB tạm ổn; cờ biên dịch `AP_ENABLE_PWM_OUTPUTS=0`, chỉ ghi app 0x10000, sao lưu cũ ở `runs/firmware_sensor_only/backup_app_20261202.bin` và trên Pi `~/thu_pwm/fw_sensor_bench/backup_app_20261202.bin`. Bắt tay cần chờ USB boot 3 giây, đã sửa app. Driver ToF đổi I²C 100 kHz, ngân sách 33 ms, chu kỳ 50 ms, cô lập con khởi tạo lỗi bằng XSHUT.
- Lượt firmware chính v2: `runs/sensor_only_real_v2_20261202_170129.json`, 2.407 bản ghi/120,28 s, ~20 Hz, không mất khung, `DISARMED / NONE`. ToF trái 70–79 mm; phải có số thô 6–20 mm (dưới tầm dùng); trước và sau không có số hợp lệ. BNO085/MT6701 có dữ liệu, MT6701 chưa có nam châm. Khoảng hở lớn nhất 437 ms, Pi từng báo thiếu áp, một truy vấn nguồn SSH riêng thất bại. **ESP32 vẫn ở bản sensor_only, không lái được; trong app chọn Firmware AutoPark chính.** Chưa nghiệm thu gá, khoảng cách hoặc khả năng chạy thật.
- Kiểm riêng XSHUT sau lúc 17:22 (02/12): tạm nạp firmware kiểm tra rồi phục hồi đúng bản `sensor_only_v2`. Log `runs/tof_gpio17_recheck_20261202_172214.log`: GPIO17 ở trạng thái thả đọc THAP; khi cả GPIO1/17/18 kéo LOW, vẫn có thiết bị trả lời ở 0x31 và 0x33; khi chỉ bật GPIO17, không xuất hiện 0x29. GPIO18 bật thì 0x29 xuất hiện. Bus cuối chỉ có 0x32 và 0x33. Nghi đường XSHUT sau không điều khiển được cảm biến, có nguy cơ hai con trùng địa chỉ; kiểm thông mạch GPIO17 đến đúng chân XSHUT khi đã ngắt nguồn, chưa kết luận module hỏng. Không tin số đo kênh phải để lái trước khi khắc phục.
- Thử chuyển XSHUT sau **GPIO17 → GPIO2** (02/12, người dùng xác nhận đổi dây). `diag_gpio2` đã thấy pull-up ở GPIO2, khi bật riêng GPIO2 xuất hiện 0x29, cuối cùng có đủ 0x31/0x32/0x33, con sau khởi tạo được nhưng báo 0 mm trong lượt đo. Log `runs/tof_gpio2_trial_20261202_173448.log`. Đã nạp bản firmware chính chỉ đo `esp32s3_16mb_sensor_only_gpio2` cho phù hợp dây mới; chưa chốt sơ đồ chính cho tới khi kiểm chứng đủ. Không dùng env GPIO17 với dây đang ở GPIO2.
- Khi thử GPIO2, lỗi I²C đã làm Arduino in log chữ lên cùng USB với telemetry nhị phân (374 lỗi đọc trong 3,7 s, rớt nhiều khung). Sửa `CORE_DEBUG_LEVEL=0`, kiểm số byte I²C thật ở bước data-ready, đánh dấu invalid và thử lại sau 100 ms khi lỗi. Đã build/nạp bản GPIO2 sửa lỗi, đo nhanh `runs/tof_gpio2_quick_20261202_174155.json`: 101 bản ghi/5 s, 20 Hz, 0 mất/0 lỗi giao thức; trái 167–189 mm hợp lệ, sau không có số đo, phải 66/101 bản ghi có số thô 1–17 mm (không hợp lệ). Dây GPIO2 mới cố định tạm, chưa nghiệm thu. Người dùng không phải giữ dây để thử tiếp; ngắt nguồn trước khi thay dây.

## Việc còn lại

**Cập nhật phần mềm cuối ngày 02/12/2026:** bản xem thử LiDAR mở lại được với hash, replay file độc lập/nhóm giữ lại (không lẫn vòng dựng map), xác nhận lại sau 3 vòng và bỏ pose quá hạn. Lưới 2 cm thử với bản ghi cũ `chay_thu.npz` (`port=test`) khớp 8/8 vòng kiểm, tản tối đa ~2,9 mm/0,08°; replay 7/9 công bố pose, 2 vòng đầu xác nhận, 100% sau xác nhận. Tìm ô nhiều hướng và oracle ô lưới chính xác; thêm nối Reeds–Shepp một chiều cho đích xa. Bộ thử `evaluation/parking_suite.py` 13/13 đúng kỳ vọng (12 đỗ, 1 từ chối). FSD beta/3D có sơ đồ CPU từ C1, đánh dấu UNKNOWN, không trộn dữ liệu mẫu/ảnh cũ. Thêm health ToF fw1.1 và kiểm dừng khi mất health, Wi-Fi, định vị, tốc độ; **bo thật chưa nạp 1.1**, vẫn chỉ đo GPIO2. Không thay bất kỳ cờ gá/hiệu chuẩn nào sang đạt.

- Bộ nghiệm thu mô phỏng cũ chạy lại 3 seed: 132/132 đúng kỳ vọng, `runs/maneuver_suite_goal_20261202/summary.json`; bộ 13 ca có oracle chấm độc lập lưu `runs/parking_suite_goal_audit_20261202/summary.json`. Mã nguồn từng chiến dịch không đổi trong khi chạy.
- Sau chuẩn hóa mapping và công cụ soak, chạy lại trên nguồn tích hợp: `runs/parking_suite_final_gpio21_gpio2_20261202/summary.json` 13/13; `runs/maneuver_suite_final_gpio21_gpio2_20261202/summary.json` 132/132. Hai lỗi cần sửa của lượt toàn kho cũ (EcoQoS CLI và test phụ thuộc IP đã lưu) đã xử lý/rerun; các báo cáo `regression_audit_*_20261202.xml` có 867 bài duy nhất đạt, 9 skip theo môi trường, 0 fail. Lượt toàn kho cũ 2.254 đạt/30 skip/2 lỗi, chưa chạy lại cả 2.286 bài mới. Lượt tích hợp cuối `runs/final_integrated_no_manual_20261202.xml`: 650 đạt/3 skip/0 lỗi (653 trường hợp), không cộng với các nhóm trước. Xem [kiểm thử](docs/KIEM_THU_VA_LO_TRINH.md) và [chốt thật](docs/NGHIEM_THU_XE_THAT.md).
- Firmware 1.1 chỉ đo **GPIO21/2 canonical** đã build, không nạp: `runs/firmware_sensor_only/gpio21_2_v1_1_canonical/firmware_1_1_gpio21_gpio2_not_flashed.bin` (SHA-256 `fa6854073a8a0fa1309a343fe2cf26edcbea84b728d054ddadb6bdb4cb2066ba`), cờ PWM=0. Tệp GPIO2-only cũ đã lỗi thời. Nghiệm thu thật theo [chốt nghiệm thu](docs/NGHIEM_THU_XE_THAT.md); không dùng tệp này để lái xe.

1. **Bản đồ sa bàn thật:** bấm "Ghi LiDAR" khi xe đứng yên ở từng chỗ (10–15 giây), thử trong trang **Bản đồ LiDAR** (`application/lidar_mapping.py`), kiểm vòng giữ lại và theo dõi C1 tương đối bằng tay. Đã dựng thử từ bản ghi cũ `runs/bev/replay_test/chay_thu.npz` (42 vòng, metadata port=test): 8/8 vòng giữ lại khớp, độ tản tối đa 2,1 mm / 0,08° với mốc tương đối; không phải bằng chứng về sa bàn thật mới hay độ chính xác tuyệt đối. Sau khi có mốc neo thật: `lidar.map_builder` (lưới 0,02 m) → `planning.slot_finder --map`.
2. **BEV:** in 4 tờ, đặt chạm lốp, chụp mỗi camera một ảnh → `perception/sheet_extrinsics.py solve`.
3. **MT6701, BNO085, bốn VL53L1X:** đã đấu nối và đọc cả sáu cảm biến; mã nguồn mapping/retry đã chuẩn hóa, build 1.1 đạt nhưng chưa nạp. Cố định dây GPIO21/2, gắn nam châm MT6701 và hoàn thiện gá. Kiểm 1.1 chỉ đo trước khi bật PWM. Sau khi gá và kiểm phản hồi, chạy `tools/thu_mt6701.py doc`, `ti_le`, `tien`, sửa chiều và tỉ lệ trong platformio.ini; chỉ kiểm cơ cấu và quãng dừng khi đủ điều kiện ở [chốt nghiệm thu](docs/NGHIEM_THU_XE_THAT.md). BNO085 đã có driver (30/11): kiểm chiều và trục bằng `tools/thu_bno085.py quay_90`. Sau đó đo tốc độ, cập nhật `configs/vehicle_measured.json` và đo lại gá ToF trong `configs/tof_mounts_v0.json`.
4. **LiDAR:** vị trí gá đo (x 180, y +30, z 160 mm) đã ghi vào `configs/dinh_vi_lidar_v0.json` (30/11). Còn đo hướng gá, rồi làm 3 bước kiểm p04, DV-2, DV-1.
5. **Bám quỹ đạo:** đã chốt (30/11) **laptop lái qua Wi-Fi**. Đã làm (30/11, chưa thử trên xe): ô "Xe thật qua Pi" ở trang Đỗ xe (`VehicleLink.pi_bridge`, ngưỡng `LinkParams.for_pi`), LiDAR trên xe vào định vị qua nguồn `pi` của ngăn LiDAR (`lidar/pi_source.py`), firmware báo góc lái suy từ xung servo (`AP_STEER_FROM_SERVO`), mô phỏng Wi-Fi có rung trễ và nghẽn. Cách chạy và các chốt còn chặn: docs/VAN_HANH.md, mục "Lái xe thật từ trang Đỗ xe qua Wi-Fi".

6. **Trước lượt chạy thật:** chạy `python -m autopark.application.preflight --pi <IP> --ban-do <bản đồ>`; còn mục CHƯA thì chưa chạy. Lớp an toàn thêm 30/11 (chốt VL53L1X, con quay trong dự đoán tư thế, đối chiếu hướng IMU–LiDAR chỉ cảnh báo): docs/VAN_HANH.md.

## Quyết định phải giữ

- Không dùng E-stop (đã bỏ theo thiết kế).
- Ô đỗ tìm được không bị giới hạn 0,7 m.
- Không đo tay tốc độ: chờ MT6701. Góc lái lấy từ xung servo (điểm chặn đo 27/11).
- AI không lái trực tiếp; dừng rồi thì không tự chạy lại.
- Wi-Fi mang lệnh lái (đổi 30/11/2026, người dùng chốt): laptop chạy bộ bám và gửi lệnh 50 Hz, thay cho thiết kế cũ "Wi-Fi không mang từng nhịp lái". Tạm thời, cho tới khi chuyển bộ bám xuống Pi. An toàn dựa vào lệnh có hạn 0,25 s (như tab Lái tay qua Pi): mất Wi-Fi thì bo tự dừng (đo bằng `thu_quang_dung.py --cach ngung_gui`).

## Chạy nhanh (Windows, tại gốc repo)

```
cai_dat.cmd ............ tạo .venv (một lần)
chay_app.cmd ........... app AutoPark: mọi công cụ trong một cửa sổ (autopark/ui/shell.py)
chay_test.cmd .......... toàn bộ test
chay_kiem_huong.cmd .... cửa sổ quan sát camera + LiDAR từ Pi
```

```powershell
.\.venv\Scripts\python.exe -X utf8 -m autopark.simulation.slot_run --scenario scenarios/tim_khe_vuong_goc.json --out runs/slot_run
```

## Firmware

- PlatformIO lỗi khi đường dẫn có dấu ("xe tự lái"). Chép `firmware/esp32_vehicle` sang thư mục chỉ có ký tự ASCII rồi `pio run -e esp32s3_16mb_pwm`.
- Nạp từ Pi (ESP32 cắm USB vào Pi): esptool với flash 16 MB. Thử trên bàn bằng `firmware/esp32_vehicle/tools/thu_ban_pwm.py`, nhấc bánh khỏi sàn.

Cấu trúc thư mục: xem [README](README.md#cấu-trúc-thư-mục).
