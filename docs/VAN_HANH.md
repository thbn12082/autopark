# Vận hành

**Bản 13/12/2026** · Xe thật dùng FSD 2D hoặc 3D trong Quan sát xe. Trang Đỗ xe chỉ mô phỏng. Pi gửi ảnh và C1 cho laptop. Laptop lập đường, định vị và bám đường. ESP32-S3 1.13 nhận lệnh và đọc BNO085. Xem [bài 50 cm](FSD_C1_50CM.md) và [kiểm định vị](NGHIEM_THU_XE_THAT.md).

## Trình tự thao tác

1. Chọn tình huống, kiểm vị trí xe và vật cản.
2. Đặt vị trí và hướng đích gần.
3. Tính thao tác; sửa đầu bài nếu bị từ chối.
4. Xem trước nếu muốn kiểm đường và vùng quét.
5. Xác nhận thực hiện; yêu cầu dừng khi cần.
6. Đợi xe đứng yên rồi chọn đích tiếp.

![Luồng của một lượt thao tác gần](images/luong-do-xe.svg)

*Xem trước là mô phỏng, chưa làm xe thật chuyển động. Yêu cầu dừng bắt đầu quá trình phanh và chờ phản hồi xác nhận đứng yên.*

![Mô phỏng xe đã lùi vào khe](images/giao-dien-lui-vao-khe.png)

*Lần mô phỏng trong ảnh đã dừng tại đích; đường lập dài 40 cm, sai số vị trí cuối khoảng 0,9 cm.*

## Các chế độ

| Chế độ | Ý nghĩa |
|---|---|
| Mô phỏng | Xe và phản hồi được tạo trên máy tính |
| Điều khiển qua bo | Phần mềm gửi yêu cầu chuyển động và nhận số đo từ liên kết điều khiển |
| Quan sát | Người lái điều khiển; phần mềm chỉ tính toán và ghi nhận |

Nhánh sử dụng xe thật còn thiếu điều kiện phản hồi và đo đạc. Thay xe, đích hoặc vật cản làm phương án cũ không còn đủ điều kiện để tiếp tục dùng.

## Đọc kết quả đánh giá

Bộ thử chạy nhiều tình huống hoặc một tình huống riêng. Báo cáo giữ đầu bài, cấu hình và mọi kết quả, kể cả lượt không đạt.

| Kết quả | Cách hiểu |
|---|---|
| Hoàn thành | Xe đến đích trong sai số cho phép và đứng yên |
| Từ chối đúng | Đầu bài vi phạm điều kiện, xe chưa được phép chuyển động |
| Dừng đúng | Xe dừng theo đúng yêu cầu hoặc nguyên nhân lỗi và trong giới hạn đã đặt |
| Không đạt | Kết quả thực tế không đáp ứng kỳ vọng của tình huống |
| Chưa có số đo | Thiếu thông tin hoặc đại lượng không áp dụng; không được hiểu là bằng không |

Không gộp dừng và từ chối thành đến đích thành công. Thời gian chuyển động trong mô phỏng khác thời gian máy tính dùng để tính toán.

## Lưu và phát lại

Bản ghi giữ vị trí, hướng, tốc độ, góc lái và sự kiện. Khi lưu thất bại, bản cũ được giữ; nơi lưu chỉ đổi sau khi ghi thành công.

Phát lại đối chiếu đường và sự kiện đã ghi, kể cả một lượt thất bại. Tìm đường lại từ đầu bài cũ là phép thử mới, có thể cho kết quả khác.

Bản ghi camera và LiDAR được phát lại riêng; cần giữ đúng cấu hình và mốc thời gian. Dữ liệu xuất hiện trở lại sau lỗi không tự cho phép xe chạy tiếp.

## Bản đồ LiDAR xem thử và theo dõi tương đối (không bật lái)

1. Nếu đã bấm Kết nối tại tab **Kết nối xe**, mở **Bản đồ LiDAR** sẽ tự lấy luồng C1 hiện có và hiện scan trực tiếp khi chưa có bản đồ; không cần bấm kết nối lại. Khi chỉ làm map độc lập, có thể nhập IP và kết nối riêng ở trang này. Scan trực tiếp chưa phải bản đồ.
2. Giữ xe đứng yên, bấm ghi vị trí 15 giây. Trang đếm ngược, tự lưu và thêm tệp vào danh sách khi đủ dữ liệu; bản ghi hủy hoặc ngắt trước khi đủ điều kiện không tự thêm. Tệp chưa đạt vẫn lưu trong `runs/lidar_pi/partial/`; không nằm trong danh sách tự động. Di chuyển bằng tay tới vị trí tiếp theo, giữ vùng quét chồng lấp, ghi 3–4 vị trí.
3. Dựng bản đồ xem thử với mặc định 4 cm; 30% vòng cuối mỗi chỗ đặt được giữ lại để kiểm độ lặp lại, không tham gia dựng. Kết quả không thay thế đối chiếu thước/góc gá.
4. Khi kiểm đạt, đặt C1 tại chỗ đầu tiên và bắt đầu theo dõi trực tiếp. Trang chỉ nghe cùng luồng đang có, ẩn vị trí khi mất khớp/quá hạn, xác nhận sau 3 vòng. Không đổi luồng để tiếp tục tracking tự động, chỉ di chuyển xe bằng tay.
5. Phần nâng cao: chọn tệp `.npz` đã có, mở lại bản đồ đã lưu, đổi độ phân giải 2/4/5 cm hoặc replay. Nếu file phát lại là file dựng map (kể cả bản sao cùng hash), chỉ dùng vòng giữ lại. Báo cáo `trajectory.csv`, `trajectory.png`, `replay_report.json` giữ cả lần không khớp, không nối vệt qua mất dữ liệu.

Lưu bản đồ, thống kê ô và báo cáo kiểm tra trong `runs/lidar_maps/preview_*`. Mở bằng dòng lệnh: `python -m autopark.application.lidar_mapping --recording <A.npz> --recording <B.npz>`. Phát lại: `python -m autopark.application.lidar_mapping --map <preview_dir> --replay <C.npz>`. Không tạo mốc sa bàn giả; `session_ready=false` nên không nạp được làm nguồn tư thế của lượt đỗ thật. Kiểm hồi quy ngoại tuyến 05/12 dùng 150 vòng từ bản ghi C1 thật ngày 02/12 để thử luồng ghi mới (không mở phần cứng): ghi đủ, dựng thành công, 8/8 vòng giữ lại khớp; kết quả ở `runs/lidar_wizard_final_replay_20261205_112155/`.

## Kết nối chung và giám sát ESP32

Bấm **Kết nối** ở tab Kết nối xe một lần (chỉ HELLO/PING, không ARM). Cảm biến ESP32 tự nhận telemetry chung, không mở cổng riêng hay bắt đầu đo lần hai; Quan sát xe dùng đúng IP, BEV/FSD và Bản đồ LiDAR dùng luồng chung. **Lái tay** chỉ bật quyền điều khiển khi bấm Bật lái riêng. Ngắt kết nối chung sẽ ngắt luồng được tạo bởi yêu cầu đó và ẩn số đo cũ. Nếu chưa có kết nối chung, phép đo riêng hoặc bản đồ chỉ đọc vẫn có thể mở bằng thao tác riêng; khi chuyển sang kết nối chung, app tự chờ phiên riêng thuộc mình nhả cổng. Không tắt phiên ngoài app. Thống kê 120 giây và tuổi dữ liệu vẫn là thời điểm nhận trên laptop, không phải độ trễ đầu cuối đã hiệu chuẩn.

Trang cảm biến hiển thị BNO085. Phiên bản 1.13 dùng ga trực tiếp, FSD ước lượng vận tốc từ vị trí C1.

### Kiểm tra đồng thời camera, C1 và ESP32 không bật lái

Chạy `python -m autopark.application.system_soak --pi <IP Pi> --giay 120 --ghi-lidar --out runs/soak_<ngay>`. Probe chỉ đọc nguồn/ID USB/thiết bị đang bận; nếu có phiên đang mở camera/C1/ESP32 thì từ chối, không tắt phiên đó. Tool tự mở hai luồng chỉ đọc, đo packet đã giải mã của bốn camera + C1 và bản ghi telemetry cùng khoảng thời gian, không ghi ảnh. Tùy chọn `--ghi-lidar` lưu `.npz` C1 (chưa xác minh xe đứng yên bằng tham chiếu độc lập). `system_soak.json` có số mẫu/Hz, sequence gap (có thể do Pi thay mẫu, không phải mất gói TCP), gián đoạn, nguồn trước/sau và tỷ lệ cảm biến có số hoặc health; tiêu chí quan sát không phải tiêu chí cho phép lái.

### Trước khi chạy: một lệnh kiểm tất cả

```powershell
.\.venv\Scripts\python.exe -X utf8 -m autopark.application.preflight --pi <IP Pi> --ban-do runs\lidar_maps\<ngay>_<ten>
```

Xe phải đứng yên. Công cụ không ARM, chỉ HELLO và PING (`autopark/application/preflight.py`), rồi in bảng **ĐẠT / CHƯA / CẢNH BÁO** cho các nhóm:

- **Bo:** liên lạc, trạng thái, khoảng hở telemetry qua Wi-Fi, giới hạn bo so với `vehicle_measured.json`.
- **Cảm biến** gồm phản hồi góc đặt servo và số đo BNO085. FSD ước lượng vận tốc theo dữ liệu C1.
- **Định vị:** các chốt của `dinh_vi_lidar_v0.json`, bản đồ sa bàn.

Mã thoát 0 khi không còn mục CHƯA. Thử công cụ mà không cần xe: thêm `--mo-phong` thay cho `--pi`.

### Lớp an toàn thêm trong lúc chạy

Đã kiểm trên mô phỏng. Chưa nghiệm thu vận hành động cơ trên sàn.

- **C1** kiểm điểm đo nằm trong vùng xe sắp đi qua. Lúc đổi chiều, kiểm cả chiều lệnh và chiều xe còn trôi. Khi mất dải quét theo hướng di chuyển, dừng thay vì giả định đường trống. LiDAR có thể bỏ sót vật nằm hoàn toàn dưới mặt quét 16 cm.
- **FSD** dùng vận tốc từ C1. Tùy chọn `predict_with_gyro` tắt trong luồng này.
- **Đối chiếu hướng xe giữa IMU và LiDAR** (`safety/imu_check.py`): lệch quá max(6°, 25 %) trong 0,5–3 s thì ghi IMU_POSE_DISAGREE vào `events.csv`. Hiện **chỉ cảnh báo**: chỉnh ngưỡng trên xe rồi mới cho dừng.
- **`telemetry.csv` ghi IMU,** để phát lại tái hiện được các quyết định trên. Log cũ thiếu các cột này vẫn đọc được.
