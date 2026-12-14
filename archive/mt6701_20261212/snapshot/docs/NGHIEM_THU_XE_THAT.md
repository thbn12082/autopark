# Chốt nghiệm thu trước khi tự đỗ trên MN300

**Cập nhật 21:33 ngày 12/12:** lượt lặp 1545 µs không quay bánh, người dùng xác nhận; số đo −1…0 mm/s và sau STOP 0 khớp trạng thái này. Xung GPIO4 đúng, dữ liệu đủ, nhưng khởi động chưa lặp lại nên chưa chuyển chạy sàn. ESC tắt, USB nhả, giữ hệ số MT và readiness false. Ứng viên 1.8 chỉ build/kiểm ngoại tuyến, chưa nạp hoặc mở quyền chạy. [Biên bản](LAP_LAI_1545_UNG_VIEN_CHAY_THU_20261212.md).

**Kết quả mới nhất tối12/12:** một lượt1545 µs trên kê đã đạt có quan sát bánh tiến rồi dừng; đỉnh quy đổi82 mm/s, mẫu âm nhỏ nhất sau trung tính−4, nằm trong cận kiểm hiện có. ToF trước đã phục hồi sau khởi tạo lại, kiểm cuối1000/1000health khỏe. Firmware1.7 mới SHA`79e365c0…`, MT−1/220980, ESC+1; ESC tắt, cổng nhả. Đây chưa phải nghiệm thu có tải/độ lặp lại/phanh hay quyền tự đỗ; mọi readiness vẫn false. [Biên bản mới](KHOI_PHUC_TOF_SUA_BO_GHI_20261212.md). Các tình trạng chờ và không đạt bên dưới được giữ làm lịch sử.

**Cập nhật tối 12/12/2026:** đã có quan sát chắc chắn bánh quay tiến trong lượt1560 và lượt lặp. Tuy nhiên lượt lặp số đo đổi dấu khi PWM còn1560 µs, không khớp việc người dùng không thấy hồi ngược. Đã dừng sau lượt1/2, ESC tắt; chưa xuống sàn. Firmware1.7 MT−1/220980, ESC+1 giữ nguyên. Preflight/VehicleLink đã bổ sung chặn sớm profile trace1.7; 34 test đạt. Readiness vẫn false, cần kiểm cụm nam châm–chip thực tế. [Kết quả mới nhất](MT6701_TOI_20261212.md). Đoạn nói “chưa có quan sát chắc chắn” ngay dưới là tình trạng trước hai lượt mới, không còn là nguyên nhân đang chờ.

**Hiện trạng ngày 12/12/2026:** hệ số quãng đường 220.980 µm/vòng đã được kiểm bằng mốc 1 m; không yêu cầu làm lại để xử lý lỗi hiện tại. Gá hiện tại đã đối chiếu chiều bằng xoay tay, bản thử 1.7 dùng MT −1 và ESC +1. Bộ ghi GPIO4 bằng MCPWM đã kiểm 1.000 xung trung tính đạt. Firmware đang nạp có SHA-256 `46fae9f2d9cfd0a18e15332f82e1a6115f00c45c76dc9ab74d8f75440bff2ce4`.

Vướng mắc của nhánh vận tốc hiện nay là **chưa có quan sát chắc chắn bánh quay trong lượt motor mới nhất**: người vận hành đã đính chính câu trả lời trước vì chưa nhìn kỹ. Không coi số đo MT gần 0 là bằng chứng cảm biến hỏng hoặc gá sai. Hệ số 1 m không cần khớp lại vì lượt này; cần đối chiếu số đo với chuyển động nhìn rõ của đúng bánh, rồi kiểm độ lặp lại. Video là phương tiện hỗ trợ, không phải điều kiện bắt buộc mới. Giữ `ready=false` vì chưa nghiệm thu chuyển động có động lực. [Bằng chứng và đính chính](MOTOR_SAU_GPIO4_20261212.md). Các trạng thái firmware và dấu ngày 11/12 dưới đây là lịch sử.

**Cập nhật 11/12/2026:** MT6701 đã kiểm dấu/tỉ lệ trên mốc 1 m, chiều ESC đã sửa; giữ góc lái tối đa 25,8° theo người vận hành. Bo hiện là **1.6 thử ngưỡng đã nạp**, ESC đã tắt. Ga thấp chưa lặp lại ổn định, chưa đo quãng phanh trên sàn; sáu cờ trong [sensor_readiness.json](../configs/sensor_readiness.json) vẫn `false`. [Bằng chứng và giới hạn](HIEU_CHUAN_CHUYEN_DONG_20261211.md). Các quan sát cảm biến khác trong bảng giữ ngày đo của chúng.

| Điều kiện | Hiện trạng | Bằng chứng cần bổ sung |
|---|---|---|
| ToF trước/giữa đuôi | Đã dò lại: trước 0x33/3V3, giữa đuôi 0x32/GPIO18; lượt riêng cuối 10/12 có 1200/1200 mẫu khoảng cách | Xác nhận khoảng cách đo từ mắt, thử vật chuẩn ở nhiều khoảng, đo vị trí và hướng gá |
| ToF hai góc đuôi | Trái 0x30/GPIO21, phải 0x31/GPIO2; thứ tự logic so với kênh trên dây `[3,2,0,1]` | Thử vật phẳng khoảng cách biết trước, đo tọa độ/góc và kiểm vùng mù |
| Đo tốc độ MT6701 | 11/12: direction +1, 220980 µm/vòng; ba lượt mỗi chiều để khớp, kiểm độc lập lùi 0,99415 m và tiến 1,00305 m cho mốc 1 m. Có số đo khi motor quay trên kê | Kiểm phản hồi vận tốc có tải và độ lặp lại; giữ các lượt thiếu mẫu/đảo dấu trước đó. Không yêu cầu làm lại mốc đã chốt nếu gá không đổi. |
| BNO085 | Có dữ liệu SPI, người lắp báo đã gá | Kiểm trục và hướng quay theo tham chiếu |
| Firmware | **1.6 thử ngưỡng**, MT +1/220980, ESC −1; hash và hồ sơ nạp trong báo cáo 11/12 | Chưa phải bản vận hành tự đỗ; kiểm đúng phiên bản/năng lực trước mỗi lượt |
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
