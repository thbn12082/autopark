# Chốt nghiệm thu trước khi tự đỗ trên MN300

**Hiện trạng 10/12/2026:** MT6701 đã gá nam châm, SDA8/SCL9, địa chỉ 0x06. Firmware gần nhất xác nhận trên bo là **1.5**; **1.6 chỉ chuẩn bị, chưa nạp**. Sáu cờ cảm biến trong [sensor_readiness.json](../configs/sensor_readiness.json) còn `false`. Các phép đo dưới đây chưa được thay bằng kết quả mô phỏng hoặc suy ra từ việc nhận được telemetry.

| Điều kiện | Hiện trạng | Bằng chứng cần bổ sung |
|---|---|---|
| ToF trước/giữa đuôi | Đã dò lại: trước 0x33/3V3, giữa đuôi 0x32/GPIO18; lượt riêng cuối 10/12 có 1200/1200 mẫu khoảng cách | Xác nhận khoảng cách đo từ mắt, thử vật chuẩn ở nhiều khoảng, đo vị trí và hướng gá |
| ToF hai góc đuôi | Trái 0x30/GPIO21, phải 0x31/GPIO2; thứ tự logic so với kênh trên dây `[3,2,0,1]` | Thử vật phẳng khoảng cách biết trước, đo tọa độ/góc và kiểm vùng mù |
| Đo tốc độ MT6701 | Lượt cuối đứng yên: 1200/1200 mẫu bằng 0. Thử ga thấp 1.5 chưa ghi nhận đủ chuyển động để nghiệm thu; các lượt trước có số đo đổi chiều chưa giải thích được | Xác minh dấu tiến/lùi và tỉ lệ quãng đường trên sàn; đối chiếu chuyển động bánh độc lập. Chu vi danh định chưa phải hệ số đã đo. |
| BNO085 | Có dữ liệu SPI, người lắp báo đã gá | Kiểm trục và hướng quay theo tham chiếu |
| Firmware | Bản gần nhất xác nhận **1.5 ga thấp**; gói 1.6 chưa nạp | Kiểm đúng phiên bản/năng lực bo trước mỗi lượt; không suy bản đang nạp từ cấu hình build |
| LiDAR C1 | x=180 mm, y=+30 mm, z=160 mm đã đo; góc gá chưa đo | Chứng minh chiều góc p04 và hướng DV-2, ghi bằng chứng; không tự coi yaw giả định 0° là đã hiệu chuẩn |
| Bản đồ/định vị | Có bản xem thử từ C1 **thật** 1.203 vòng (8/8 holdout, 356/358 replay; gốc tương đối) | Thu các chỗ đặt chồng lấp bắt đầu từ mốc đo thật, neo sa bàn; kiểm định vị DV-1 so với thước |
| Nguồn và Wi-Fi | Camera đã có nguồn riêng theo người vận hành; lượt đồng thời 120 s ngày 10/12 đạt liên lạc, nhưng có biến động tốc độ/ToF/gyro khi DISARMED | Kiểm ngắt/kết nối lại khi ESC tắt; kiểm tải động lực có giám sát và mốc đo độc lập |
| Phanh/điều khiển | Chưa có quãng dừng trên sàn đã nghiệm thu; giới hạn bộ bám gần điểm dừng vẫn ghi trong bàn giao | Đo tốc độ theo ga, chiều, góc bánh và quãng dừng; dùng lượt giữ lại độc lập để kiểm, không bật `ready` từ phép mô phỏng |

## Thứ tự thực hiện

[Bộ chuẩn bị đo hiện tại](KE_HOACH_HIEU_CHUAN_20261210.md) ghi rõ dụng cụ, phép đo, dữ liệu cần lưu và mẫu đầu vào chưa điền. Nguồn hiện trạng: [bàn giao](../BAN_GIAO_CODEX.md), [thử bàn 10/12](THU_BAN_VA_WIFI_20261210.md), [ánh xạ ToF](../configs/tof_channels.json).

1. Hoàn thiện dây và nguồn, ESC ngắt; kiểm cảm biến **độc lập** và cả cụm. Health hợp lệ không đồng nghĩa vật ở ngoài tầm là an toàn. Nếu front/sau hoặc ToF khác lỗi, giữ `ready=false`.
2. Hiệu chuẩn cảm biến chuyển động và gá LiDAR. Giữ ảnh/đo đạc/log làm bằng chứng, cập nhật `configs/sensor_readiness.json` và `configs/dinh_vi_lidar_v0.json` đúng theo kết quả (không suy từ mô phỏng).
3. Ghi C1 từng vị trí khi xe đứng yên, ghép bản đồ thử, replay bản ghi giữ lại/độc lập; sau đó dựng bản đồ có mốc sa bàn đo thật. Preview luôn `session_ready=false`, pose tâm C1 tương đối không phải pose thân xe.
4. Chạy preflight chỉ đọc với firmware và nguồn tốc độ đã nghiệm thu, bản đồ đã chứng minh mốc. Còn mục CHƯA thì không điều khiển tự động. Tất cả dữ liệu cần mới; không nới chốt vì đã đỗ được trong mô phỏng.
5. Chỉ sau khi đạt các điều kiện trên, chuẩn bị nghiệm thu cơ cấu/phanh có giám sát và vùng thử kín, ở tốc độ đã đo; xác minh dừng độc lập khi mất nguồn dữ liệu. Không dùng ToF hay LiDAR đơn nguồn để giả định mọi vật đều nhìn thấy.
6. Sau mỗi lượt nghiệm thu thật, lưu cả lượt đạt/không đạt và số đo đối chiếu. Hồi phục dữ liệu hoặc Wi-Fi không tự bật lái lại. Quyền quyết định chuyển sang lượt mới là của người vận hành.

Tham chiếu: [Lắp ráp điện](LAP_RAP_DIEN_2D.md), [Vận hành/preflight](VAN_HANH.md), [Kiểm thử](KIEM_THU_VA_LO_TRINH.md). Bộ thử mô phỏng 13/13 và 132/132 là bằng chứng phần mềm, không thay thế các điều kiện trong bảng này.
