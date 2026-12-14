# Thử xác nhận quay liên tục · 11/12/2026, 22:19

Người dùng xác nhận ESC bật, xe kê cố định, bánh rời sàn, ở cạnh và không chạm xe. Lượt 22:18 chỉ đọc bị thiếu hai số thứ tự, có một khoảng mẫu 60 ms, nên **chưa ARM hoặc phát ga**. Người dùng ngắt chat rồi yêu cầu **“làm lại”**; đã giữ nguyên lượt lỗi và mở hồ sơ mới.

**Lượt làm lại đã phát một nhịp khởi động, nhưng dừng do chưa đủ xác nhận trước hạn 220 ms. Chưa gửi mức duy trì 1465 µs; không hoàn tất nhịp dự kiến 0,6 s.**

| Kiểm / đại lượng | Kết quả |
|---|---|
| Đứng yên lại 10 s | 499/499 mẫu đúng 0 mm/s, khoảng bo đều 20 ms, không lỗi/mất gói |
| Trung tính | Đạt, 35 mẫu tốc độ 0, STOP/DISARM xác nhận |
| Mức ga đã gửi trong nhịp tiến | Chỉ +45 mm/s logic / effort yêu cầu 90‰, tương ứng 1455 µs |
| Xác nhận trước hạn đề | **3 mẫu / 40 ms**, chưa đủ 4 mẫu / 60 ms |
| Mẫu thứ tư | Tới laptop khoảng **230,9 ms** từ đầu nhịp, sau hạn 220 ms nên không được dùng để hạ ga |
| Lệnh khởi động cuối | Bắt đầu gửi khoảng 210,4 ms, hạn hiệu lực **9 ms**; không cấp thêm nguyên 150 ms |
| Yêu cầu STOP | Khoảng **231,0 ms** theo đồng hồ phiên laptop |
| Đỉnh tốc độ bánh quy đổi | **0,090 m/s**, không vượt ngưỡng đo 0,15 m/s, không kích chốt dự báo |
| Kết thúc | STOP/DISARM, tham chiếu/effort 0, xác nhận đứng yên 100 ms; mẫu cuối 1 mm/s trong dung sai; cổng giải phóng |

Các mẫu trên 5 mm/s trước cleanup:

| Giờ laptop nhận từ đầu nhịp | Tốc độ đo | Khoảng trên đồng hồ bo từ mẫu đầu |
|---:|---:|---:|
| 168,7 ms | 6 mm/s | 0 ms |
| 189,4 ms | 28 mm/s | 20 ms |
| 210,3 ms | 75 mm/s | 40 ms |
| 230,9 ms | 90 mm/s | 60 ms — đã muộn khi xử lý |

`startup_confirmation.confirmed=false`, `hold_command_sent=false`, `taper_stop_reason=startup_timeout`. Bản ghi có bốn mẫu chuyển động, nhưng chỉ ba mẫu được tiếp nhận trước hạn đề; không sửa điều kiện hoặc thời gian để biến lượt này thành đạt. Không kết luận thêm về khả năng giữ ga 1465 µs từ lượt chưa đi tới pha đó.

Lượt tiến nhận 35 mẫu, đồng hồ bo đều 20 ms; CRC/lỗi link/thiếu số/lệnh bị từ chối đều 0. Phiên trung tính có **1 CRC tổng phiên**, chưa xác định thời điểm; lỗi này vẫn được giữ trong hồ sơ. Hai gói thiếu của lượt chỉ đọc trước cũng không bị bỏ khỏi lịch sử.

Các mốc laptop gồm truyền thông/xử lý và tốc độ đã lọc; không đồng nhất với thời điểm cơ khí hoặc phép đo PWM ngoài. Chỉ xác nhận nhánh **không hạ ga khi chưa đủ mẫu trước hạn** đã kích hoạt trên xe ở lượt này; chưa nghiệm thu nhánh chuyển sang duy trì hoặc tốc độ ổn định.

Không thử nhịp thứ hai, không đổi ga/giới hạn, firmware, hệ số hay readiness. **ESC vẫn bật theo xác nhận gần nhất**, bo đã DISARMED; không có nhịp motor nào được lên lịch.

Hồ sơ lượt lỗi trước: `runs/continuous_startup_live_20261211_221810/`. Hồ sơ làm lại: `runs/continuous_startup_retry_20261211_221956/`, gồm `stationary_01/`, `neutral_01/`, `forward_hold_01/`, `session.json`, `summary.json`, `port_check.txt`. Mã/config/firmware khớp hash trước và sau.
