# Lượt lặp 1545 µs và ứng viên chạy thử · 12/12/2026

**Bánh không quay trong lượt lặp.** Người vận hành xác nhận và đã tắt ESC. STOP/DISARM đạt, USB đã nhả; không có lệnh hoặc worker chờ. Không nạp firmware mới, không chạy sàn.

## Đối chiếu hai lượt cùng mức

| Bằng chứng | `context1545a` trước đó | `repeat1545c01` mới |
|---|---:|---:|
| Firmware đang nạp | 1.7 · `79e365c0…` | Cùng ảnh, cùng boot |
| Yêu cầu / thời lượng tối đa | 1545 µs / 0,3 s | 1545 µs / 0,3 s |
| Xung đo tại GPIO4 | 1544–1545 µs | 1544–1545 µs |
| Người vận hành | Quay tiến rồi dừng | Bánh không quay |
| CONTROL khi có PWM | 0…82 mm/s | −1…0 mm/s |
| CONTROL sau trung tính | −4…59 mm/s rồi về 0 | 0 mm/s |
| Dữ liệu / replay | Đạt | Đạt |
| Kết quả chuyển động | Đạt một lượt | Không đạt yêu cầu bánh quay |

Lượt mới đủ 4000 RAW, 401 CONTROL (có một snapshot đầu), 400 EDGE; 3991 phép RAW→mean khớp, không lỗi chất lượng. Góc thô chỉ trải 5 count, khoảng 0,11°. Ba lượt chuẩn bị trung tính trước đó đều đạt. Tệp gốc giữ nguyên kết quả `ok=false`, không sửa thành đạt vì cảm biến báo gần 0.

Kết luận có thể đưa ra: **1545 µs chưa bảo đảm khởi động lặp lại**, còn số đo gần 0 phù hợp quan sát bánh đứng yên. Không thể dùng lượt này để xác nhận vận tốc khi chạy, cũng không kết luận cảm biến hỏng. Xung đo tại GPIO4 chưa chứng minh điện áp/tín hiệu ở đầu ESC, nguồn pin, trạng thái bảo vệ ESC hoặc lực cản truyền động. Không tự quy mọi nguyên nhân về vùng chết ga.

ToF trước khỏe 326/326 khung trong lượt, có 315 khoảng cách 710–760 mm. Kiểm cuối khi ESC tắt: 250/250 mẫu tốc độ bằng 0, DISARMED, không mất/lỗi/reset; ToF trước khỏe 250/250, 248 khoảng cách 717–756 mm. Bốn health đều khỏe; kênh trái không có khoảng cách trong cửa sổ này vẫn phải coi là chưa biết, không biến thành khoảng trống. Hồ sơ kiểm cuối: `runs/explicit_1560_20261212/finalRepeat1545/summary.json`.

## Phần mềm đã chuẩn bị, chưa triển khai

- Profile riêng `esp32s3_16mb_supervised_candidate`, phiên bản 1.8; MT −1, ESC +1, 220980 µm/vòng. Không nạp lại profile PWM cũ còn dấu khác.
- Không bù vùng chết; trần effort 90 phần nghìn tương ứng 1500 ±45 µs, hạn lệnh tối đa 150 ms; bắt buộc phản hồi tốc độ. Vẫn mạch hở: mức đặt 45 mm/s **không phải** giới hạn vận tốc thật.
- Host chặn ARM và COMMAND enable của bản 1.8; các quyền thử bàn 1.5/1.6/1.7 không mở được bản này. Preflight và START cũng ghi rõ chưa nghiệm thu. DISARM/STOP vẫn được gửi.
- **Chưa có đường điều khiển chạy sàn đã nghiệm thu.** Ứng viên chỉ để kiểm phần mềm; trần hiện tại cũng chưa giải quyết việc khởi động không lặp lại. Không nạp hoặc mở khóa chỉ vì build đạt.
- 120 test Python, 9/9 bộ C++ và kiểm kiến trúc đạt. Test C++ thực thi STOP, TTL dù vẫn PING, mất liên lạc/kết nối lại không tự chạy, mất phản hồi chốt lỗi, hai dấu và trần effort. TTL của lõi hiện có đưa về ARMED; muốn chạy lại phải có lệnh enable mới, còn kết nối lại/DISARM cần ARM mới. Đây là kết quả ngoại tuyến, không phải đo phanh trên xe.

Ảnh ứng viên 318752 byte, SHA-256 `5a9f5dbedb05ac2fbce40c69911992428e2c7230a0ae231838a650e8dba71bfa`. Đã đối chiếu các cờ biên dịch thực tế. Hồ sơ: `runs/supervised_candidate_20261212/{build_manifest.json,python_checks.xml,native_checks.xml}`. Ảnh đang nạp vẫn 1.7, SHA `79e365c0da1b6b0d742e9c210f4170f981eddec9b099cc159f2a1db8f551b4d8`.

## Điểm cần giải quyết tiếp

Chốt khởi động ESC/motor và mức duy trì lặp lại trước khi thử sàn; không lặp lại phép đo 1 m hoặc đổi hệ số MT để chữa việc bánh không quay. Chiều lùi hiện tại và kiểm có tải vẫn chưa nghiệm thu. Không tự tăng ga, bỏ ngưỡng tốc độ, giả xác nhận bánh kê hoặc bật readiness.

Hồ sơ lượt mới: `runs/explicit_1560_20261212/repeat1545c01/`. Capture SHA-256 `d16c0d1cc9827911161ddf12a8b981f004a446f5c136f130908c59570bb86bf1`.
