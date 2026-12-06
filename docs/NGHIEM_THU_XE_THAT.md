# Chốt nghiệm thu trước khi tự đỗ trên MN300

Hiện trạng 05/12/2026 (cập nhật sau lượt gá và chọn nguồn tốc độ quang). Tài liệu này phân biệt phần mềm đã kiểm mô phỏng với bằng chứng cần có trên xe thật. Không đánh dấu đạt dựa trên số đo tạm hoặc bản đồ tương đối.

| Điều kiện | Hiện trạng | Bằng chứng cần bổ sung |
|---|---|---|
| ToF trước/giữa đuôi | GPIO21/2; người lắp báo đã gá, 201/201 mẫu 05/12; giữa đuôi 263–269 mm khi báo đích 20 cm | Xác nhận khoảng cách đo từ mắt, thử vật chuẩn ở nhiều khoảng, đo vị trí và hướng gá, kiểm ổn định dài ngày |
| ToF hai góc đuôi | GPIO18/3V3; báo đã gá, 201/201 mẫu hợp lệ 05/12 | Thử vật phẳng khoảng cách biết trước, đo tọa độ/góc và cập nhật layout v1, kiểm vùng mù |
| Đo tốc độ (encoder quang TCRT5000; đổi 05/12) | Đã chọn phương án hai kênh thay MT6701; mapping mới A/B GPIO41/42 (J3-7/J3-6), không dùng JTAG ngoài, chỉ logic 3,3 V; 06/12 hai mắt đã đấu, đọc được 0/1 từng kênh bằng diag tạm, đã khôi phục v1.0; chưa gá và hiệu chuẩn | [Cách chuẩn bị](ENCODER_QUANG_MT6701_THAY_THE.md); kiểm 3,3 V, hai tín hiệu lệch pha, dấu tiến/lùi, tỉ lệ quãng đường độc lập, đứng yên và lỗi/mất phản hồi. Không coi không có xung là tự chứng minh dây khỏe. |
| BNO085 | Có dữ liệu SPI, người lắp báo đã gá | Kiểm trục và hướng quay theo tham chiếu |
| Firmware | Bo thật lần cuối vẫn chạy 1.0 sensor-only GPIO21/2 + retry; firmware MT 1.1 đã build; phương án encoder quang dùng bản riêng sensor-only 1.2 với mapping mới GPIO41/42, chưa nạp; binary optical GPIO8/9 cũ không dùng được với dây mới | Khi người lắp có mặt, nguồn/dây chắc, thử bản optical không PWM; kiểm health ToF, tuổi dữ liệu, đo xung và tốc độ thực tế. Chưa có firmware optical nghiệm thu để lái. |
| LiDAR C1 | x=180 mm, y=+30 mm, z=160 mm đã đo; góc gá chưa đo | Chứng minh chiều góc p04 và hướng DV-2, ghi bằng chứng; không tự coi yaw giả định 0° là đã hiệu chuẩn |
| Bản đồ/định vị | Có bản xem thử từ C1 **thật** 1.203 vòng (8/8 holdout, 356/358 replay; gốc tương đối) | Thu các chỗ đặt chồng lấp bắt đầu từ mốc đo thật, neo sa bàn; kiểm định vị DV-1 so với thước |
| Nguồn và Wi-Fi | 05/12 sau cấp nguồn riêng camera: 45 s đồng thời, 900 telemetry không lỗi, 4 camera 21–22 fps, C1 10 Hz, không phát sinh lỗi nguồn/USB; cờ lịch sử `0x50000` | Lặp dài hơn, xác minh nguồn và độ trễ khi chuyển động/thử phanh |
| Phanh/điều khiển | Firmware hiện không PWM, chưa nghiệm thu phản hồi tốc độ/quãng dừng thật | Đo riêng cơ cấu và phản hồi trong điều kiện bàn thử an toàn trước khi thử trên sa bàn |

## Thứ tự thực hiện

1. Hoàn thiện dây và nguồn, ESC ngắt; kiểm cảm biến **độc lập** và cả cụm. Health hợp lệ không đồng nghĩa vật ở ngoài tầm là an toàn. Nếu front/sau hoặc ToF khác lỗi, giữ `ready=false`.
2. Hiệu chuẩn cảm biến chuyển động và gá LiDAR. Giữ ảnh/đo đạc/log làm bằng chứng, cập nhật `configs/sensor_readiness.json` và `configs/dinh_vi_lidar_v0.json` đúng theo kết quả (không suy từ mô phỏng).
3. Ghi C1 từng vị trí khi xe đứng yên, ghép bản đồ thử, replay bản ghi giữ lại/độc lập; sau đó dựng bản đồ có mốc sa bàn đo thật. Preview luôn `session_ready=false`, pose tâm C1 tương đối không phải pose thân xe.
4. Chạy preflight chỉ đọc với firmware và nguồn tốc độ đã nghiệm thu, bản đồ đã chứng minh mốc. Còn mục CHƯA thì không điều khiển tự động. Tất cả dữ liệu cần mới; không nới chốt vì đã đỗ được trong mô phỏng.
5. Chỉ sau khi đạt các điều kiện trên, chuẩn bị nghiệm thu cơ cấu/phanh có giám sát và vùng thử kín, ở tốc độ đã đo; xác minh dừng độc lập khi mất nguồn dữ liệu. Không dùng ToF hay LiDAR đơn nguồn để giả định mọi vật đều nhìn thấy.
6. Sau mỗi lượt nghiệm thu thật, lưu cả lượt đạt/không đạt và số đo đối chiếu. Hồi phục dữ liệu hoặc Wi-Fi không tự bật lái lại. Quyền quyết định chuyển sang lượt mới là của người vận hành.

Tham chiếu: [Lắp ráp điện](LAP_RAP_DIEN_2D.md), [Vận hành/preflight](VAN_HANH.md), [Kiểm thử](KIEM_THU_VA_LO_TRINH.md). Bộ thử mô phỏng 13/13 và 132/132 là bằng chứng phần mềm, không thay thế các điều kiện trong bảng này.
