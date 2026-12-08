# Chốt nghiệm thu trước khi tự đỗ trên MN300

Hiện trạng 08/12/2026. 08/12/2026: MT6701 đã gá nam châm, I²C1 SDA GPIO8 / SCL GPIO9, địa chỉ 0x06. Lượt motor 0,6 s thu 279/279 mẫu không lỗi, đo trung bình 98,7 RPM, tương đương 0,382 m/s với bánh 74 mm và tỉ lệ 1:1. Còn nghiệm thu dấu tiến/lùi và hiệu chuẩn quãng đường.

| Điều kiện | Hiện trạng | Bằng chứng cần bổ sung |
|---|---|---|
| ToF trước/giữa đuôi | GPIO21/2; người lắp báo đã gá, 201/201 mẫu 05/12; giữa đuôi 263–269 mm khi báo đích 20 cm | Xác nhận khoảng cách đo từ mắt, thử vật chuẩn ở nhiều khoảng, đo vị trí và hướng gá, kiểm ổn định dài ngày |
| ToF hai góc đuôi | GPIO18/3V3; báo đã gá, 201/201 mẫu hợp lệ 05/12 | Thử vật phẳng khoảng cách biết trước, đo tọa độ/góc và cập nhật layout v1, kiểm vùng mù |
| Đo tốc độ MT6701 | Đã gá nam châm, đọc đủ 279 mẫu khi motor quay, 98,7 RPM trung bình | Xác minh dấu tiến/lùi và tỉ lệ quãng đường trên sàn; chu vi 232478 µm/vòng còn là danh định. |
| BNO085 | Có dữ liệu SPI, người lắp báo đã gá | Kiểm trục và hướng quay theo tham chiếu |
| Firmware | Đã nạp/verify v1.4 PWM mạch hở khi ESC tắt 08/12; 1.800 mẫu/90 s ở cả sáu cảm biến, DISARMED/NONE, không mất/lỗi/reset | Bản chính đã sẵn trên bo; còn kiểm điều khiển/cơ cấu khi có động lực. |
| LiDAR C1 | x=180 mm, y=+30 mm, z=160 mm đã đo; góc gá chưa đo | Chứng minh chiều góc p04 và hướng DV-2, ghi bằng chứng; không tự coi yaw giả định 0° là đã hiệu chuẩn |
| Bản đồ/định vị | Có bản xem thử từ C1 **thật** 1.203 vòng (8/8 holdout, 356/358 replay; gốc tương đối) | Thu các chỗ đặt chồng lấp bắt đầu từ mốc đo thật, neo sa bàn; kiểm định vị DV-1 so với thước |
| Nguồn và Wi-Fi | 08/12: ban đầu khởi động đồng thời gây thiếu áp/quá dòng USB; sau đổi thứ tự C1 rồi từng camera, toàn hệ thống 120 s đạt, 2.400 telemetry không lỗi và không có thêm sự kiện nguồn/USB | Xác nhận nguồn/dây thực tế và kiểm tải khi motor/servo hoạt động; không suy từ lượt tĩnh sang chạy xe |
| Phanh/điều khiển | Firmware 1.4 có PWM; đã đo motor hữu hạn với MT6701 trước đó; chưa có quãng dừng trên sàn. DISARM trên bo và 87 bài phần mềm đạt 08/12 | Đo tốc độ thực theo ga, chiều tiến/lùi, góc bánh và quãng dừng trên sàn khi được bật ESC |

## Thứ tự thực hiện

1. Hoàn thiện dây và nguồn, ESC ngắt; kiểm cảm biến **độc lập** và cả cụm. Health hợp lệ không đồng nghĩa vật ở ngoài tầm là an toàn. Nếu front/sau hoặc ToF khác lỗi, giữ `ready=false`.
2. Hiệu chuẩn cảm biến chuyển động và gá LiDAR. Giữ ảnh/đo đạc/log làm bằng chứng, cập nhật `configs/sensor_readiness.json` và `configs/dinh_vi_lidar_v0.json` đúng theo kết quả (không suy từ mô phỏng).
3. Ghi C1 từng vị trí khi xe đứng yên, ghép bản đồ thử, replay bản ghi giữ lại/độc lập; sau đó dựng bản đồ có mốc sa bàn đo thật. Preview luôn `session_ready=false`, pose tâm C1 tương đối không phải pose thân xe.
4. Chạy preflight chỉ đọc với firmware và nguồn tốc độ đã nghiệm thu, bản đồ đã chứng minh mốc. Còn mục CHƯA thì không điều khiển tự động. Tất cả dữ liệu cần mới; không nới chốt vì đã đỗ được trong mô phỏng.
5. Chỉ sau khi đạt các điều kiện trên, chuẩn bị nghiệm thu cơ cấu/phanh có giám sát và vùng thử kín, ở tốc độ đã đo; xác minh dừng độc lập khi mất nguồn dữ liệu. Không dùng ToF hay LiDAR đơn nguồn để giả định mọi vật đều nhìn thấy.
6. Sau mỗi lượt nghiệm thu thật, lưu cả lượt đạt/không đạt và số đo đối chiếu. Hồi phục dữ liệu hoặc Wi-Fi không tự bật lái lại. Quyền quyết định chuyển sang lượt mới là của người vận hành.

Tham chiếu: [Lắp ráp điện](LAP_RAP_DIEN_2D.md), [Vận hành/preflight](VAN_HANH.md), [Kiểm thử](KIEM_THU_VA_LO_TRINH.md). Bộ thử mô phỏng 13/13 và 132/132 là bằng chứng phần mềm, không thay thế các điều kiện trong bảng này.
