# Kiểm motor/MT6701 bằng ba agent và bài gộp · 12/12/2026

**Chưa nghiệm thu MT6701 khi chạy. Đã xác định sự không khớp giữa chiều lệnh và chiều số đo; chưa xác nhận hướng bánh bằng quan sát độc lập.** Tất cả lượt đã STOP/DISARM, cuối lượt ga/ref/tốc độ 0. ESC vẫn bật theo xác nhận gần nhất; không có bài thử tiếp đang chờ chạy.

| Bài thực tế | Kết quả |
|---|---|
| Kiểm tĩnh ESC bật | 498/498 mẫu 0, không lỗi/mất gói |
| 1455 µs lần đầu, tối đa 0,3 s | Dừng sau khoảng 126 ms vì số đo −16 mm/s ngược lệnh tiến; sau STOP −29…+7 mm/s rồi 0 |
| 1455 µs lặp theo yêu cầu để nhìn bánh | 0–1 mm/s; người dùng xác nhận bánh MT không quay |
| 1450 µs, 0,3 s | 0–1 mm/s; chưa có xác nhận chuyển động vật lý |
| Bài gộp một ARM, 1500→1450, mỗi nấc 5 µs/0,4 s | Hoàn tất 4,3 s, không ghi nhận chuyển động; 380 mẫu đều 20 ms, không lỗi/mất gói; quan sát sau STOP 3.020 ms chỉ 0–1 mm/s |
| Đối chứng chiều còn lại, yêu cầu lùi −50 mm/s → 1550 µs | Báo **+12 mm/s** ngược lệnh, tự dừng ở khoảng147 ms; sau STOP **−20…+178 mm/s**, hai mẫu169/178 vượt ngưỡng150; sau đó0, xác nhận dừng; không thử lại |

Thời gian STOP ở bảng là mốc yêu cầu trên đồng hồ I/O laptop, không phải phép đo độ rộng/thời lượng PWM tại chân ESC. Số đo sau STOP được giữ nguyên, kể cả khi vượt ngưỡng và đã có lỗi đầu tiên. Không gọi toàn lượt nằm dưới ngưỡng.

## Ba agent

Ba vai trò chạy song song qua Codex CLI chỉ đọc: ESC/ánh xạ ga, pipeline MT6701, thiết kế bài thử. Lượt đầu công cụ đọc file của agent lỗi hạ tầng; lượt sau được cấp trực tiếp nguồn có số dòng và log, không gọi công cụ. Kết luận lưu trong `runs/fast_motor_review_20261212/source_review/`. Agent không mở Pi/serial; chỉ agent chính thực hiện I/O xe.

- Ánh xạ số trong mã đúng công thức: hiện direction ESC −1, reference +50 cho effort+100‰ và xung yêu cầu1450. Telemetry xác nhận reference/effort; **chưa đo PWM thực ở giắc ESC**.
- Không thấy phép lấy trị tuyệt đối/ép 0 theo DISARM hoặc lỗi nối vòng làm đảo chiều chuyển động đơn điệu trong pipeline được cấp. Góc bị đứng nhưng giao dịch vẫn thành công vẫn có thể báo0 hợp lệ; cần đối chứng vật lý để loại trừ.
- Dùng một sweep, giữ nguyên ngưỡng và ghi đủ sau STOP; không coi `ok=true` của sweep là nghiệm thu bánh quay.

## Phần đã làm và giới hạn

Đã thêm tùy chọn `observe_after_stop_s`/`--observe-after-stop-s` trong công cụ laptop, 0–5 s, giữ cùng kết nối sau STOP/DISARM. Không kéo dài thời gian phát ga hoặc phát lại ga. Cần đủ cả thời gian máy và khoảng mẫu bo. **231 test đạt**, gồm kiểm sự kiện muộn, không phát lệnh sau STOP và từ chối tham số sai; kiến trúc0 vi phạm. Lượt kiểm ban đầu phát hiện cửa sổ bo chỉ2940ms khi máy đã đợi3s; đã sửa điều kiện phải đủ3.000ms, không hạ tiêu chí.

Bản mới lấy góc1kHz và việc bỏ quạt cải thiện tĩnh, nhưng các lượt motor vẫn có phản hồi không khớp dấu. Hai chiều có phản hồi đối nhau là bằng chứng để kiểm lại ánh xạ ESC, **chưa đủ kết luận lỗi duy nhất là ESC direction**, hoặc loại trừ rung/từ trường do motor. Không đổi dấu/hệ số MT6701 để ép kết quả đạt.

Đã build **ứng viên đối chứng**, chỉ đổi `AP_ESC_DIRECTION=-1` thành `+1` trong bản sao tạm; giữ MT+1, 220980µm/vòng, cap120‰, vòng tốc độ hở và profile1.6. Ảnh `firmware_1_6_esc_positive_candidate.bin`, 318528byte, SHA `c7e3bd7b7ed727a92e1c7d38944d3bbfd087e4a5278d93be950d002404baa8aa`. Diff nằm trong `candidate_change.diff`. **Chưa nạp, chưa sửa cấu hình gốc, chưa xem đây là hiệu chuẩn được chấp nhận.** Cần ESC tắt trước khi nạp vì ESP32 sẽ reset. Không nới chốt sai chiều/quá tốc hoặc tiếp tục phát ga sau đối chứng bất thường.

Firmware hiện trên xe vẫn SHA `f2e387fff43550cf96318229745c1cf4c670f9ffb6da06b1a97ad7b9e4786633`. Các cấu hình/hiệu chuẩn/readiness và firmware nguồn trong snapshot giữ nguyên hash. Hồ sơ pulse ở `runs/mt6701_motor_stop_20261211/`, bài gộp/đối chứng/agent/ứng viên ở `runs/fast_motor_review_20261212/`. Chưa commit/push.
