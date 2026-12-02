# Chốt nghiệm thu trước khi tự đỗ trên MN300

Hiện trạng 02/12/2026. Tài liệu này phân biệt phần mềm đã kiểm mô phỏng với bằng chứng cần có trên xe thật. Không đánh dấu đạt dựa trên số đo tạm hoặc bản đồ tương đối.

| Điều kiện | Hiện trạng | Bằng chứng cần bổ sung |
|---|---|---|
| ToF trước/sau | Trước GPIO21/sau GPIO2 đã tách địa chỉ, 200/200 bản ghi hợp lệ lúc 20:42 | Cố định dây, thử với vật chuẩn, xác nhận vị trí và hướng gá, kiểm ổn định dài ngày |
| ToF trái/phải | Có số đo trong lượt bàn thử, chưa gá hoàn chỉnh | Thử vật phẳng khoảng cách biết trước, kiểm góc nhìn/vùng mù, độ ổn định cả bus |
| MT6701 | Có giao tiếp, chưa gắn nam châm | Gá đúng tâm/khe, kiểm dấu và tỉ lệ quãng đường từ phép đo độc lập, xác minh đứng yên |
| BNO085 | Có dữ liệu SPI | Gá cố định, kiểm trục và hướng quay theo tham chiếu |
| Firmware | ESP32 hiện chạy 1.0 sensor-only GPIO21/2 + retry; mã nguồn 1.1 canonical đúng GPIO21/2 đã build, chưa nạp | Khi người lắp có mặt, nguồn/dây chắc, thử 1.1 không PWM; kiểm health và tuổi dữ liệu, đo timing I²C thực tế |
| LiDAR C1 | x=180 mm, y=+30 mm, z=160 mm đã đo; góc gá chưa đo | Chứng minh chiều góc p04 và hướng DV-2, ghi bằng chứng; không tự coi yaw giả định 0° là đã hiệu chuẩn |
| Bản đồ/định vị | Có bản xem thử từ C1 **thật** 1.203 vòng (8/8 holdout, 356/358 replay; gốc tương đối) | Thu các chỗ đặt chồng lấp bắt đầu từ mốc đo thật, neo sa bàn; kiểm định vị DV-1 so với thước |
| Nguồn và Wi-Fi | Soak 120 s đồng thời đủ bộ thiết bị: Pi `0x0`, 20 Hz ESP32/10 Hz C1/23,8 fps bốn camera, max telemetry gap 141 ms | Lặp dài hơn sau khi gá hoàn chỉnh, xác minh nguồn và độ trễ khi chuyển động/thử phanh |
| Phanh/điều khiển | Firmware hiện không PWM, chưa nghiệm thu phản hồi tốc độ/quãng dừng thật | Đo riêng cơ cấu và phản hồi trong điều kiện bàn thử an toàn trước khi thử trên sa bàn |

## Thứ tự thực hiện

1. Hoàn thiện dây và nguồn, ESC ngắt; kiểm cảm biến **độc lập** và cả cụm. Health hợp lệ không đồng nghĩa vật ở ngoài tầm là an toàn. Nếu front/sau hoặc ToF khác lỗi, giữ `ready=false`.
2. Hiệu chuẩn cảm biến chuyển động và gá LiDAR. Giữ ảnh/đo đạc/log làm bằng chứng, cập nhật `configs/sensor_readiness.json` và `configs/dinh_vi_lidar_v0.json` đúng theo kết quả (không suy từ mô phỏng).
3. Ghi C1 từng vị trí khi xe đứng yên, ghép bản đồ thử, replay bản ghi giữ lại/độc lập; sau đó dựng bản đồ có mốc sa bàn đo thật. Preview luôn `session_ready=false`, pose tâm C1 tương đối không phải pose thân xe.
4. Chạy preflight chỉ đọc với firmware 1.1 đã đo thật, bản đồ đã chứng minh mốc. Còn mục CHƯA thì không điều khiển tự động. Tất cả dữ liệu cần mới; không nới chốt vì đã đỗ được trong mô phỏng.
5. Chỉ sau khi đạt các điều kiện trên, chuẩn bị nghiệm thu cơ cấu/phanh có giám sát và vùng thử kín, ở tốc độ đã đo; xác minh dừng độc lập khi mất nguồn dữ liệu. Không dùng ToF hay LiDAR đơn nguồn để giả định mọi vật đều nhìn thấy.
6. Sau mỗi lượt nghiệm thu thật, lưu cả lượt đạt/không đạt và số đo đối chiếu. Hồi phục dữ liệu hoặc Wi-Fi không tự bật lái lại. Quyền quyết định chuyển sang lượt mới là của người vận hành.

Tham chiếu: [Lắp ráp điện](LAP_RAP_DIEN_2D.md), [Vận hành/preflight](VAN_HANH.md), [Kiểm thử](KIEM_THU_VA_LO_TRINH.md). Bộ thử mô phỏng 13/13 và 132/132 là bằng chứng phần mềm, không thay thế các điều kiện trong bảng này.
