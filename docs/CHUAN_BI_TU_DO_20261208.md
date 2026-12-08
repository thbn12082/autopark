# Chuẩn bị lượt tự đỗ đầu — 08/12/2026, ESC tắt

*Báo cáo của lượt chuẩn bị phần cứng, trước đợt tối ưu FSD cùng ngày. Kết quả bản đồ/timeout bên dưới thuộc lượt này; trạng thái phần mềm mới hơn xem [README](../README.md) và [FSD beta](FSD_BETA.md).*

**Đã nạp firmware chính MT6701, sửa luồng quan sát và kiểm đồng thời toàn hệ thống 120 s thành công sau khi khởi động tuần tự.** Chưa đủ điều kiện chỉ bật ESC rồi tự đỗ: còn thiếu số đo hiệu chuẩn và bản đồ có mốc thật để xác nhận đường chạy. Sự cố nguồn khi khởi động đồng thời ban đầu được giữ trong bằng chứng bên dưới.

## Đã thực hiện

- Sao lưu/xác minh vùng flash hiện tại, xác nhận đúng bản thử MT6701; nạp app **v1.4 PWM mạch hở** tại 0x10000, verify thành công. So sánh 64 KiB đầu flash: bootloader/phân vùng không đổi. SHA256 app mới: `5c6a22928a8b811d8e58c31d9901eb9d10415e7f3e83937e7849b297c7d01e97`.
- HELLO 1.4 nhận nguồn tốc độ MT6701; giới hạn bo khớp `vehicle_measured.json`. Toàn bộ lượt đo giữ DISARMED/NONE. Không ARM hoặc gửi lệnh chuyển động.
- Đo tích hợp 12 s rồi đo riêng ESP32 90 s: lượt 90 s có **1.800 mẫu, ~20 Hz, 0 mất khung, 0 lỗi khung, 0 reset**, khoảng hở nhận lớn nhất 125 ms.
- DISARM trên bo được ACK; tham chiếu tốc độ/effort đều 0. Lệnh STOP disable thử ở DISARMED bị BAD_STATE, không có command echo. Đây không phải bằng chứng STOP khi đang chạy hoặc quãng phanh.
- **147 bài kiểm tra Python đạt**: 87 điều khiển/kết nối dùng chung/dừng/MT6701, 50 hồ sơ cảm biến/UI/preflight, 10 kiểm công cụ đo nguồn. Bộ tự đỗ mô phỏng **13/13** đúng kỳ vọng, dùng kích thước xe đo thật; không thay cho thử xe.
- Bổ sung phát hiện sự cố nguồn đã hồi phục: so cờ lịch sử và số sự kiện thiếu áp/quá dòng/ngắt USB trong kernel trước/sau phép đo, thay vì chỉ nhìn điện áp cuối lượt.
- Sửa dữ liệu tab Cảm biến bị ngừng cập nhật khi Đỗ xe giữ cổng: chủ đọc chuyển cùng lô telemetry đã giải mã cho màn hình; không mở cổng hay poll lần hai. Lỗi màn hình được ghi log, không ngắt xử lý điều khiển/dừng. Kiểm trên bo thật bằng phiên quan sát giữ cổng: 160/160 khung tới màn hình, không mất/lỗi, không gửi lệnh chạy; trả quyền vẫn giữ cổng chung mở.
- Kiểm tra phần sửa bổ sung: 102 bài liên quan phiên đỗ/dừng và 39 bài khởi động luồng/camera/ghi LiDAR/nguồn đạt; 6 bài kiểm đường nối UI đạt. Tính các báo cáo của cả đợt, loại trùng theo tên bài: **258 bài Python duy nhất đạt**, không cộng dồn các lượt trùng nhau.

| Cảm biến | Kết quả lượt 90 s | Số mẫu hợp lệ |
|---|---|---|
| ToF trước | 564–572 mm | 1.800/1.800 |
| ToF giữa đuôi | 461–468 mm | 1.800/1.800 |
| ToF góc sau trái | 266–274 mm | 1.800/1.800 |
| ToF góc sau phải | 137–144 mm | 1.800/1.800 |
| MT6701 | 0 mm/s ở độ phân giải telemetry 1 mm/s | 1.800/1.800 |
| BNO085 gyro Z | −0,229 đến +0,229 °/s | 1.800/1.800 |

Cả bốn ToF báo health khỏe trong toàn bộ 1.800 mẫu. Số đo ổn định chứng minh khả năng đọc; chưa chứng minh độ chính xác tuyệt đối hoặc hướng gá.

## Sự cố nguồn toàn tải

Lúc **18:48 giờ Việt Nam**, mở bốn camera và C1 làm kernel Pi ghi `Undervoltage detected!`, tám dòng `over-current change` và bảy dòng `USB disconnect` (gồm hub, camera, C1, ESP32). Cờ nguồn trước lượt là 0, sau lượt là 0x50000. Điện áp sau đó hồi phục nhưng lượt đo toàn tải đã thất bại.

Đây là sự cố USB/nguồn có bằng chứng kernel, khác với reset ESP32 khi mở/đóng USB serial đã biết. Chưa xác định chắc do adapter Pi, nguồn hub camera, dây cấp nguồn hay tổ hợp tải; vẫn cần xác nhận cách cấp nguồn thực tế.

Lượt ESP32 riêng sau đó ổn định 90 s. Lượt C1 riêng 30 s thu 280 vòng, health OK, không reset/mất vòng/lệch byte; so kernel trước/sau **không phát sinh** thiếu áp, quá dòng hay ngắt USB. Các lượt riêng không chứng minh toàn hệ thống đủ nguồn.

**Kiểm tiếp theo, cùng ngày:** bốn camera chạy riêng đều đạt 186 khung/8 s. Tăng dần 1→2→3→4 camera, giữ cả bốn 12 s, không phát sinh sự kiện nguồn/USB. Sau đó thử C1 ổn định trước, mở từng camera sau khi có mẫu đầu và chờ 0,5 s: toàn hệ thống chạy **120 s đạt**, 2.400 mẫu ESP32, camera 23,77–23,81 fps, C1 10,02 Hz, không mất khung/lỗi/reset; sáu cảm biến hợp lệ 100%. Khoảng hở ESP32 tối đa 219 ms, camera/C1 tối đa 359 ms. Kernel không thêm sự kiện thiếu áp/quá dòng/ngắt USB.

Đã đưa cách khởi động này vào `remote_view_sender.start_workers`: C1 trước, lần lượt camera, có thời hạn và kiểm nguồn/hủy trong lúc chờ. Thử nghiệm cho thấy thứ tự mới hoạt động ổn ở tải đo hiện tại; chưa đủ để kết luận đã xác định nguyên nhân điện hoặc nguồn ổn khi motor/servo chạy. Firmware ESP32 không đổi.

**Xác minh đúng mã chính sau sửa:** lượt toàn hệ thống 60 s tiếp theo đạt; metadata xác nhận `lidar_then_cameras_after_first_sample`. ESP32 1.200 mẫu/20 Hz, không mất/lỗi/reset, khoảng hở tối đa 79 ms; bốn camera 23,73–23,80 fps, C1 10 Hz. Không thêm sự kiện thiếu áp/quá dòng/ngắt USB, các cổng đã được nhả sau đo. Không thay thế hoặc xóa lượt thất bại ban đầu.

## Bản đồ đã chuẩn bị

Đã ghi C1 hiện tại và dựng bản xem thử lưới **2 cm**: 187 vòng dựng, 81 vòng giữ lại sau bỏ warmup. Tám vòng được chọn kiểm khớp đều đạt; độ phân tán tương đối lớn nhất ~1,05 mm và 0,019°. Replay 79/81 vòng có vị trí; hai vòng đầu xác nhận, sau đó 100% giữ được vị trí, p95 tính toán ~85,3 ms.

Bản đồ ở hệ tâm C1 tương đối, `session_ready=false`; chưa có đối chiếu thước hoặc mốc sa bàn. Số trên là độ lặp tại cùng chỗ đặt, không phải sai số định vị thật.

Tìm được bốn ô gợi ý cách vị trí xe giả định 3,24–3,57 m, đều có biên chưa quan sát rõ. Thử lập đường cho ba ô gần nhất với ngân sách 8 s mỗi lượt đều TIMEOUT; ô thứ tư chưa kiểm đường. Chưa có đường đủ cơ sở để gửi cho xe. Tư thế xe dùng gá C1 (0,18; 0,03 m), yaw 0° chưa đo; không phải vị trí xe đã xác minh.

## Còn cần để chạy thật

| Việc | Làm được khi ESC tắt? | Dữ liệu còn thiếu |
|---|---|---|
| Khởi động và nguồn toàn tải | Có | Đã đạt quan sát 120 s với khởi động tuần tự; nguồn/dây thực tế vẫn cần xác nhận, tải động lực chưa thử |
| Hiệu chuẩn MT6701 | Có, cần người dịch chuyển xe theo mốc | Đẩy đúng quãng đường đã đo để kiểm dấu và tỉ lệ; chưa suy tỉ lệ từ lượt quay trên kê |
| ToF/BNO085 và gá C1 | Có, cần mốc vật lý | Tọa độ/hướng ToF, vật chuẩn đo từ mắt; chiều quay IMU; hướng C1 theo thân xe |
| Sa bàn và ô đỗ đầu | Có, cần đặt xe/mốc thật | Quét các vị trí chồng lấp tại khu thử, neo bản đồ, đối chiếu vị trí/hướng, chọn ô và xác minh đường |
| Phản hồi khi có động lực | Không | Chiều xe/góc lái, quan hệ ga–vận tốc trên sàn và quãng dừng; sau đó mới lượt tự đỗ có giám sát |

`AP_MT6701_DIRECTION=-1`, `AP_MT6701_UM_PER_REV=232478` còn chờ đối chiếu. `AP_CLOSE_SPEED_LOOP=0`: tốc độ đặt bị kẹp không có nghĩa tốc độ thực được kẹp đúng cùng giá trị. Không tự bật vòng kín từ một lượt quay trên kê. Sáu cờ readiness và các chốt định vị giữ chưa đạt.

## Bằng chứng trên máy

Tất cả ở `runs/esc_off_preparation_20261208/` (thư mục runs không đưa lên Git):

- `deployment.json`, log flash/verify, `backup_flash_prefix.bin`, `backup_app_1mb.bin`.
- `integrated_check.json`, `integrated_telemetry.jsonl`, `sensor_only_soak.json`, `sensor_only_samples.jsonl`.
- `soak/system_soak.json`: lượt toàn tải thất bại, không được thay bằng kết quả lượt riêng.
- `kernel_after_soak_failure.txt`, `power_probe.json`, `final_probe.json`.
- `c1_only.npz/json`, `c1_power_check.json`, `map_preview/`, `slots_preview/`.
- `control_tests.xml`, `profile_tests.xml`, `power_diagnostic_tests.xml`, `parking_simulation/summary.json`.
- `cameras_individual.json`, `cameras_staged.json`: tải camera từng bước; không mở C1/ESP32.
- `staged_system_soak_02/system_soak.json`: thử toàn hệ thống 120 s đạt với thứ tự mới.
- `production_staged_soak/system_soak.json`: xác minh mã chính 60 s đạt, 1.200 mẫu ESP32.
- `live_shared_monitor.json`, `parking_monitor_tests.xml`, `parking_monitor_ui_tests.xml`, `staged_startup_tests.xml`, `verification_manifest.json`.
- `preflight_current.json/txt`: cảm biến có dữ liệu nhưng 11 mục gá/hiệu chuẩn/định vị còn thiếu. Kiểm nguồn toàn tải được ghi riêng; lượt tĩnh không chứng minh nguồn ổn khi có động lực.

Các cổng đã được nhả; C1 gửi STOP khi kết thúc. Không có phiên thử tự chạy lại.
