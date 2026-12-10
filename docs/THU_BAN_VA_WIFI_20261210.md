# Thử ga thấp và sửa đỗ qua Wi-Fi · 10/12/2026

**Đã thử lệnh motor trên xe kê cao, nhưng chưa ghi nhận chuyển động đủ để nghiệm thu vận tốc. Lỗi đổi chiều trong ca Wi-Fi mô phỏng đã được sửa và kiểm trên 16 lượt. Chưa đủ điều kiện tự đỗ trên sàn.**

## Xe thật

Người dùng xác nhận ESC bật, bánh kê cao và xe đã cố định; cho phép thử bánh quay khi không ở cạnh xe. Giữ firmware **1.5**, không nạp/reset, không đổi hệ số MT6701 hoặc cờ nghiệm thu. Mỗi lượt là một lệnh thử riêng; đọc kết quả và xác nhận DISARMED trước lượt kế. Không có vòng quét ga tự động.

| Phép thử | Kết quả |
|---|---|
| Đọc trước thử, 10 s | 200/200 mẫu tốc độ bằng 0; DISARMED, không lỗi |
| Trung tính 1500 µs, 0,4 s | Đạt; không có chuyển động trên telemetry |
| Tiến: 1505 / 1510 / 1520 / 1530 / 1540 µs | Mỗi nhịp 0,6 s; bo nhận ga đúng, tốc độ đọc đều 0 |
| Lùi: 1495 / 1490 / 1480 / 1470 / 1460 µs | Mỗi nhịp 0,6 s; chưa đủ mẫu chuyển động; một lượt có số đo tới 2 mm/s |
| Kết thúc 11 lượt | Tất cả xác nhận STOP + DISARM; 231/231 mẫu có tốc độ, không fault, không reset |
| Đọc riêng sau thử, 60 s | 1200/1200 mẫu bằng 0; ga/tham chiếu bằng 0, không mất/lỗi khung |

Các giá trị µs là **yêu cầu phần mềm**, chưa đo bằng thiết bị ngoài. Trần effort vẫn ±80 phần nghìn; hạn lệnh 0,15 s, tuổi mẫu tối đa 0,25 s và ngưỡng số đo 0,15 m/s giữ nguyên. Không tăng vượt dải 1460–1540 µs.

Chưa thể phân biệt ngưỡng khởi động ESC, nguồn/tín hiệu tới ESC, cơ cấu truyền động hay phản hồi bánh chỉ từ việc nhận lệnh nhưng đọc 0. Không kết luận MT6701 hỏng hoặc motor chắc chắn không quay. Cần xác nhận chuyển động bánh độc lập trước khi dùng số đo để hiệu chuẩn.

## Camera, C1 và cảm biến

Lượt sau thử chạy đồng thời đủ **120 s**, đạt tiêu chí liên lạc hiện có:

| Nguồn | Kết quả |
|---|---|
| Bốn camera | 22,87–23,62 hình/s; khoảng hở nhận lớn nhất 156 ms |
| C1 | 9,97 vòng/s; khoảng hở lớn nhất 266 ms |
| ESP32 | 2399 mẫu; không mất/lỗi/reset; khoảng hở lớn nhất 156 ms |
| Nguồn Pi/USB | Cờ nguồn 0; không thêm thiếu áp, quá dòng hoặc ngắt USB |

Trong lượt đồng thời, MT6701 có số đo −264…222 mm/s dù bo DISARMED; gyro và khoảng cách ToF cũng thay đổi. Chưa có quan sát độc lập để xác định nguyên nhân, nên **lượt này chỉ đạt tiêu chí liên lạc**, không chứng minh xe đứng yên hay cảm biến tốc độ ổn định. Lượt riêng 60 s sau đó có đủ 1200 mẫu tốc độ bằng 0; giữ cả hai kết quả.

Khoảng cách cuối lượt riêng: trước **229–238 mm**, giữa đuôi **348–356 mm**, góc đuôi trái **596–624 mm**, góc đuôi phải **476–484 mm**; mỗi kênh 1200/1200 mẫu có khoảng cách. Thứ tự đã gán `[3, 2, 0, 1]`; đây là quan sát, chưa có mốc thước để hiệu chuẩn.

Lượt 120 s trước đó trong `unattended_prepare_20261210/esc_on_readonly` **không đạt**: thiếu 2 khung ESP32 và khoảng ngắt 313 ms vượt 300 ms. Lượt mới đạt không xóa kết quả cũ hoặc chứng minh nguyên nhân của lần hụt mẫu. Các cổng cuối cùng đều đã nhả.

## Sửa lỗi Wi-Fi trong mô phỏng

Ca cũ phanh muộn, dừng cách tư thế đổi chiều **44,08 mm**, vượt giới hạn 30 mm. Bộ bám nay giảm tốc sớm, chừa thêm quãng đi trong thời gian trễ: `v × trễ + v² / (2 × giảm tốc)`. Profile Pi dùng dự phòng **0,25 s**, chưa phải trễ đo thật. Lập kế hoạch, xem trước, chạy, snapshot và replay cùng dùng profile hiệu lực; không sửa ngầm thiết lập người dùng.

| Kiểm trên cùng đường đã lưu | Kết quả |
|---|---|
| 10 seed Wi-Fi gốc + 3 seed trễ nhẹ + 3 seed trễ nặng | 16/16 hoàn thành, không va chạm |
| Sai số cuối | 5,77–8,44 mm; hướng lớn nhất 2,73° |
| 48 lần đổi chiều | Tốc độ thật của mô phỏng và tốc độ quan sát đều bằng 0 |
| Sai số lớn nhất tại điểm đổi chiều | 9,94 mm / 2,65° |
| Phát lại ca seed 3 | Khớp; giữ đúng dự phòng 0,25 s |

Giữ nguyên giới hạn đổi chiều **30 mm / 5°**, tuổi dữ liệu, watchdog và chốt dừng. Đây là bằng chứng mô phỏng trên một đường với nhiều mẫu mạng; không phải kết quả tự đỗ xe thật.

Kiểm thử cuối: **296/296 bài hồi quy** (bộ bám, phiên chạy, Wi-Fi, replay, định vị mô phỏng và chốt an toàn) cùng **74/74 bài công cụ thử/giới hạn ga** đều đạt, không bỏ qua. XML và log giữ trong thư mục bằng chứng; không cộng lặp các lượt kiểm trung gian vào số này.

## Còn cần số đo thật

- Xác nhận bánh quay theo lệnh và dấu MT6701; sau đó đối chiếu quãng đường bằng thước, có lượt kiểm độc lập.
- Đo góc bánh, vị trí/hướng gá, khoảng cách chuẩn ToF và góc quay chuẩn IMU.
- Khi xe xuống sàn: đo ga–vận tốc, quãng phanh và mốc định vị độc lập.

Phiếu `configs/commissioning_measurements.example.json` giữ nguyên các số chưa đo; sáu cờ `ready` vẫn false. Firmware thử 1.5 vẫn bị chặn ARM từ ứng dụng lái/đỗ thông thường.

Bằng chứng trên máy: `runs/raised_wheel_resume_20261210/` (lệnh, telemetry, kết quả từng nhịp, hai lượt đọc riêng, soak và probe cuối); `runs/unattended_prepare_20261210/` (chẩn đoán trước sửa, ma trận Wi-Fi và kiểm thử hồi quy).
