# Bốn camera chạy đồng thời · 10/12/2026

**Đã sửa lỗi một khung rỗng làm đóng cả phiên camera/C1.** Cả bốn camera, C1 và ESP32 đã chạy đồng thời đủ **120 giây**, đạt tiêu chí quan sát hiện có. ESC tắt; không gửi ARM, ga hoặc lái.

| Nguồn | Mẫu trong 120 s | Tần số trung bình |
|---|---:|---:|
| Camera 1 | 2666 | 22,22 hình/s |
| Camera 2 | 2662 | 22,18 hình/s |
| Camera 3 | 2665 | 22,21 hình/s |
| Camera 4 | 2700 | 22,50 hình/s |
| C1 | 1176 | 9,80 vòng/s |
| ESP32 | 2400 | 20,00 mẫu/s |

ESP32 không mất khung/lỗi giải mã/reset trong cửa sổ 120 s. Pi không thêm cờ thiếu áp, quá dòng hoặc ngắt USB. Khoảng hở nhận lớn nhất: camera 0,359 s, C1 0,391 s, ESP32 0,188 s. Các khoảng nhảy số thứ tự camera/C1 do bộ gửi có thể thay ảnh cũ bằng ảnh mới; không gọi đó là đo mất gói TCP.

## Nguyên nhân phần mềm và cách sửa

Trước sửa, bộ đọc coi `Content-length: 0` là lỗi cấu trúc MPJPEG và dừng toàn bộ phiên. FFmpeg có thể phát gói không có dữ liệu khi V4L2 đánh dấu buffer hỏng; đó là mất một khung, không đồng nghĩa ranh giới các gói sau bị hỏng. [Nguồn xử lý V4L2 của FFmpeg](https://github.com/FFmpeg/FFmpeg/blob/master/libavdevice/v4l2.c).

Bản mới nhận diện đúng gói rỗng, đếm và bỏ riêng khung đó. Không phát ảnh rỗng lên laptop, không tăng số mẫu hợp lệ hoặc làm mới thời điểm nhận ảnh. Header sai, chiều dài thiếu/không hợp lệ, dữ liệu bị cắt vẫn bị từ chối. Timeout khởi động và kiểm mất ảnh kéo dài vẫn giữ nguyên.

Không hạ độ phân giải **1280 × 720**, không đổi codec, thứ tự camera, gá/hiệu chuẩn, nguồn, driver kernel hay firmware ESP32. Bộ gửi vẫn mở tuần tự như trước; có thêm bộ đếm ảnh đầu vào trong gói kết thúc để kiểm lại.

## Đối chiếu và giới hạn

- Bốn tổ hợp ba camera đều thu 143/143 gói không rỗng mỗi chiếc. Hai lượt bốn camera mở cách nhau 0,5 s cũng không có gói rỗng; một lượt mở sát nhau có camera chỉ còn 1/143 gói có ảnh. Điều này không xác định riêng một camera bị hỏng hoặc chứng minh nguyên nhân điện/USB.
- Phiên ứng dụng trước sửa thất bại lúc khởi động camera 4 vì gói dài 0. Sau sửa, lượt 30 s đầu đạt, rồi lượt 120 s nêu trên đạt.
- Mở lại một phiên 30 s tới khi Pi kết thúc tự nhiên: cả bốn vẫn có ảnh, số gói gửi/nhận khớp. Camera 1–3 khoảng 23,7–23,9 hình/s; camera 4 khoảng 17,8 hình/s.
- **Khung rỗng đầu vào chưa biến mất hoàn toàn:** lượt mở lại ghi camera 4 có 185 gói rỗng xen kẽ, chuỗi liên tiếp lớn nhất 1; 545 gói không rỗng, trong đó 535 ảnh được gửi sau warmup. Ba camera kia không có gói rỗng trong lượt đó. Bản sửa ngăn một khung mất làm sập cả phiên, không tuyên bố đã loại được mọi lỗi tầng USB/camera.
- Bộ đếm ESP32 của toàn phiên mở lại (gồm khởi động) có 2 khung thiếu, 1 khung sai và 0 reset. Không dùng lượt này để báo ESP32 không lỗi; phép đối chiếu ổn định là cửa sổ 120 s riêng, có 2400 mẫu và ba bộ đếm đều 0.

## Kiểm thử và bằng chứng

Ở lượt sửa camera ban đầu, kiểm hồi quy **117/118 bài đạt**. Bài chưa đạt là mô phỏng đỗ qua Wi-Fi có jitter: dừng tại `CUSP_POSE_ERROR / WAIT_REPLAN`. Chạy riêng và chạy với bộ gửi camera nguyên bản đều tái hiện lỗi; không thuộc thay đổi xử lý camera. Nhóm mới kiểm gói rỗng/header/timeout cùng startup và soak có 30 bài đạt.

**Cập nhật sau đó:** đã sửa giảm tốc sớm để chừa quãng trễ Wi-Fi, giữ nguyên chốt 30 mm / 5° và watchdog. Ca cũ đã đạt, thêm 16/16 lượt mạng trên đường lưu hoàn thành và 296/296 bài hồi quy đạt. [Kết quả thử xe, lượt đo đồng thời mới và giới hạn](THU_BAN_VA_WIFI_20261210.md). Các kết quả này không xóa log lỗi lịch sử.

Bằng chứng trên máy: `runs/camera_fix_20261210/` gồm ma trận camera, log trước/sau, `all_four_120s/system_soak.json`, `natural_end_repeat/result.json`, số liệu input/drop, XML kiểm thử và bản nguồn FFmpeg/Linux dùng đối chiếu. Một lần định mở phép đo phụ khi lượt 120 s còn giữ cổng đã được probe chặn trước khi mở thiết bị; giữ log đó riêng.

Sau kiểm, mọi cổng đã được nhả. Sáu cờ nghiệm thu cảm biến vẫn false. Kết nối lại trang quan sát hoặc mở lại ứng dụng để gửi bản xử lý mới sang Pi; chưa có thử tải motor/servo trong đợt này.
