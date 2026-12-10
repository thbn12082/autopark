# Chuẩn bị chạy thật · 09/12/2026

Đợt này làm ngoại tuyến, xe chưa được kết nối hay ARM. Sáu cờ nghiệm thu và các chốt định vị vẫn chưa đạt. [Phiếu số đo](../configs/commissioning_measurements.example.json) để trống các giá trị vật lý chưa đo.

Lượt cấp nguồn sau đợt chuẩn bị: [kiểm tra đứng yên và cả cụm, ESC tắt](KIEM_TRA_NGUON_LOGIC_20261209.md).

## Phần mềm đã xử lý

- **ToF:** bản đồ không được miễn chốt dừng trong quãng phanh + lề, kể cả khi xe còn lăn ngược hướng lệnh. Bản đồ chỉ giảm cảnh báo xa do dự đoán cung lái dài.
- **Đổi chiều:** xe phải đứng hẳn và nằm trong 3 cm / 5° của tư thế chuyển đoạn. Sai tư thế → dừng, hủy hiệu lực đường, chờ lập lại; định vị hồi phục không tự chạy tiếp. Đây là ngưỡng phần mềm, chưa phải kết quả đo độ chính xác xe.
- **Chấm mô phỏng:** kiểm dấu vận tốc với dịch chuyển, giới hạn gia tốc/phanh và tốc độ đổi lái; giữ kiểm va chạm bằng hình học độc lập.
- **Công cụ thử bàn:** từ chối thời gian vô hạn/ngoài 0–5 s; không tự CLEAR_FAULT rồi ARM lại. Hiển thị xung servo đúng cấu hình 1050–1950 µs; xung đặt không phải số đo góc bánh.

## Khi bật nguồn logic, ESC vẫn tắt

| Lượt | Việc đo | Bằng chứng giữ lại |
|---|---|---|
| 1 | Đứng yên, đọc sáu cảm biến và chạy camera/C1 cùng lúc | telemetry, lỗi nguồn/USB trước–sau, tuổi dữ liệu |
| 2 | Đẩy thẳng đúng 1 m; ba lượt tiến và ba lượt lùi, đứng yên đầu/cuối mỗi lượt | mốc thước, chiều đẩy, quãng đo; một nhóm lượt khác để kiểm lại hệ số |
| 3 | Đặt vật phẳng ở 10/20/50 cm tính từ mắt mỗi ToF | khoảng chuẩn, trung bình, độ phân tán, health; đo riêng tọa độ và hướng gá |
| 4 | Quay thân xe theo mốc +90° / −90° | tích phân gyro Z và dấu; không suy yaw tuyệt đối từ một lượt gyro |
| 5 | Đo gá C1, kiểm vật trái/phải và hướng sau nhiều lần bật | ảnh mốc, bản quét và số đo thước |
| 6 | Ghi các chỗ đặt đứng yên có vùng chồng lấp; đo tư thế tâm trục sau ở mốc đầu | bản đồ có mốc thật và các tư thế giữ lại để kiểm định vị độc lập |

Quét C1 đã lưu vẫn dựng được bản đồ tương đối; công cụ giữ `session_ready=false`. Không tự đặt mốc vật lý hoặc bật `measured/ok` để vượt chốt START.

## Bộ công cụ đã chuẩn bị

`autopark.application.calibration` có hai lệnh cho người vận hành/agent:

- `capture`: thu theo thời hạn qua Pi hoặc USB; lớp lọc dây chỉ cho HELLO/PING. Ghi `telemetry.jsonl`, metadata và SHA-256; lượt bị ngắt giữ trạng thái chưa hoàn tất.
- `analyse`: đọc lượt thu cùng mốc đo, tạo báo cáo MT6701 / ToF / gyro. Từ chối mất mẫu, reset, số không hợp lệ, có ga hoặc sai nguồn cảm biến. Hệ số bánh chỉ là đề xuất; không ghi firmware/readiness.

Mốc phân tích gồm `kind` và `reference_evidence`; tùy phép đo thêm `signed_distance_m/current_um_per_rev/current_direction`, `index/reference_mm` hoặc `signed_angle_deg`. Các hằng số đang nạp cần đối chiếu với hồ sơ build; giao thức hiện không đọc lại chúng từ bo.

Đóng lượt thu riêng trước khi ứng dụng dùng lại kết nối chung; không mở thêm chủ đọc trên cổng ESP32 đang được giữ. Công cụ `system_soak` và `preflight` hiện có được dùng cho đo cả cụm và đối chiếu các chốt; chưa chạy chúng trên phần cứng trong đợt này.

## Sau đó mới đến phần có động lực

1. Đo trung tính/góc hai bánh tại nhiều xung servo, độ trễ và khoảng hở cơ khí; không lấy góc đặt của app làm góc đo.
2. Thử tiến/lùi hữu hạn trên kê; khi dấu/tỉ lệ đã đúng mới đo trên sàn: ga → vận tốc thực, quãng dừng, nguồn khi motor/servo cùng hoạt động.
3. Đo dừng khi mất lệnh/dữ liệu và xác nhận kết nối lại không tự chạy. Ngưỡng tốc độ đặt của firmware mạch hở không bảo đảm cùng giới hạn vận tốc thực.
4. Đối chiếu mốc định vị và các chốt trước từng lượt; thử tiến, lùi, cua, rồi mới ghép lượt đỗ thật.

Các phần trên cần dữ liệu vật lý. Kết quả mô phỏng không tự xác nhận nghiệm thu xe.

## Bằng chứng ngoại tuyến

- Bộ thao tác: **44/44 đạt** (30 hoàn thành, 6 từ chối, 8 dừng); mã không đổi trong lượt chạy. Replay một ca cua và một ca mất/hồi phục dữ liệu khớp toàn bộ mẫu, sai khác số học 0.
- Hồi quy đầu: **450/451 đạt**; một bài camera replay vượt ngưỡng tuổi khung (294,5 ms so với 250 ms) khi chạy cùng bộ mô phỏng. Chạy lại riêng bài đó và cả nhóm 31 bài tiêm lỗi đều đạt, không sửa ngưỡng hay mã để chạy lại. Giữ cả log thất bại ban đầu; chưa kết luận nguyên nhân chỉ từ một lần vượt thời gian.
- Hai bài C++ host được bỏ qua vì không có CMake/compiler trên PATH. Đợt này không sửa C++ hoặc nạp firmware.
- C1 cũ: 57 vòng, phân tích 27 vòng sau bỏ 3 s đầu; chênh khoảng cách ghép góc <0,1° có trung vị 0,75 mm. Đây là độ lặp tại chỗ, không phải sai số định vị thật.
- Log đứng yên 259 mẫu bị công cụ hiệu chuẩn từ chối vì chưa có chuyển động; không lấy dữ liệu đó làm bằng chứng tỉ lệ bánh.

Báo cáo và log chi tiết trên máy: `runs/pre_drive_20261209/` (`completion_audit.json`, XML kiểm thử, `maneuver_suite/`, bản đồ và replay). Sáu cờ cảm biến và bốn điều kiện định vị vẫn chưa đạt.
