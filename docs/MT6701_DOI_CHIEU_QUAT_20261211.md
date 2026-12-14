# MT6701 sau khi bỏ quạt · 11/12/2026

**Lượt cuối đứng yên, ESC tắt: 3.000/3.000 mẫu hợp lệ trong 60 s, toàn bộ 0 mm/s.** Không mất gói, lỗi parser/link hoặc fault; mẫu bo cách nhau đúng 20 ms. Hiện tượng nhảy số khi đứng yên không xuất hiện trong lượt này. Chưa thử lại lúc motor chạy rồi STOP.

## Đối chứng trên xe

Cùng ảnh chẩn đoán chỉ đọc, không PWM, lấy 13.200 góc nguyên bản mỗi lượt (100/1.000 Hz xen kẽ). Người dùng xác nhận tắt riêng quạt, Pi/ESP32 vẫn bật, ESC tắt, bánh và nam châm đứng yên. Không lọc góc để làm đẹp phép so sánh.

| Chỉ số góc thô | Quạt chạy | Quạt tắt |
|---|---:|---:|
| Số mẫu | 13.200 | 13.200 |
| Lỗi truyền I²C / từ FFFF / mất dòng / trễ chu kỳ | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |
| Độ lệch chuẩn góc ở hai pha 1 kHz | 0,210–0,219° | 0,013–0,021° |
| Biên độ trong từng pha 1 kHz | 62–67 count | 3–5 count |
| Hai đỉnh khoảng 119 và 124 Hz | Rõ | Gần như biến mất |

Độ lệch chuẩn giảm khoảng **12,5 lần**. Năng lượng phổ dải 115–130 Hz trong phép tính đã lưu giảm khoảng 62.658 lần; đây là đơn vị phổ tương đối của cùng thuật toán, không phải đo từ trường hay điện áp. Mỗi phổ dùng các đoạn một giây đủ mẫu tốt; không phải số liệu từ vận tốc đã làm mượt.

**Kết quả ủng hộ quạt hoặc nhánh nguồn/rung liên quan đến quạt là nguồn nhiễu đáng kể.** Chưa tách được nhiễu từ trường, rung cơ học hay nhiễu nguồn. Góc trung bình giữa hai điều kiện thay đổi khoảng 108°; chưa biết có dịch vị trí trong thao tác tháo quạt hay thay đổi từ trường, nên không dùng phép đo này để kết luận riêng cơ chế từ trường. Người dùng đã bỏ quạt, vì vậy lượt bật lại bị hủy theo yêu cầu; không có kiểm lặp bật–tắt–bật.

## Kiểm lại với firmware điều khiển

| Lượt quạt tắt/đã bỏ | 20 s ban đầu | 60 s cuối |
|---|---:|---:|
| Mẫu tốc độ hợp lệ | 996/996 | 3.000/3.000 |
| Vận tốc báo về | Toàn bộ 0 mm/s | Toàn bộ 0 mm/s |
| Mẫu vượt ±5 mm/s | 0 | 0 |
| Thiếu số thứ tự | **2** | **0** |
| Khoảng thời gian mẫu | Có một khoảng 60 ms | Đều 20 ms |
| Parser / link / fault | 0 / 0 / 0 | 0 / 0 / 0 |

Giữ nguyên khoảng thiếu dữ liệu ở lượt 20 s, không gộp hoặc xóa để báo đạt. Lượt cuối cả bốn ToF đều healthy, IMU valid; healthy không có nghĩa mọi khoảng ToF đều nằm trong tầm đo.

Pi trước/sau lượt cuối khoảng **42,4 → 43,8°C**, `throttled=0x0`. Đây là tải thu cảm biến của lượt kiểm, chưa đánh giá nhiệt độ khi bốn camera/C1 và toàn ứng dụng chạy tải nặng. Quạt hiện đã bỏ theo người dùng.

## Firmware và hồ sơ

Đã khôi phục và verify đúng **1.6 threshold có sửa thu nhận MT6701**, 318.528 byte, SHA-256 `f2e387fff43550cf96318229745c1cf4c670f9ffb6da06b1a97ad7b9e4786633`. Bootloader/phân vùng khớp backup. Giữ lấy mẫu 1 kHz, kiểm dữ liệu lỗi và vận tốc có dấu; không sửa thêm thuật toán/ngưỡng/hệ số trong lượt đối chứng quạt. Scale 220.980 µm/vòng, direction +1, ESC −1 và readiness giữ nguyên.

Tiến trình chờ từ lượt trước không còn chạy khi người dùng xác nhận quạt tắt. Đã nối lại chỉ phần thu OFF, giữ nguyên lượt ON, chạy phục hồi firmware trong `finally` và xác minh kết thúc trước khi bàn giao. Phiên SSH chờ cũ đã đóng. Không để firmware chẩn đoán hoặc tiến trình chờ bật quạt tồn tại sau lượt này.

ESC tắt, bo DISARMED, tham chiếu/effort 0; không ARM hoặc phát ga. Cổng serial đã nhả. **Đã xác nhận ổn định đứng yên ở cấu hình hiện tại; chưa nghiệm thu đo vận tốc khi bánh chạy hoặc khẳng định dứt điểm sự kiện +270 mm/s sau STOP.**

Hồ sơ: `runs/mt6701_fan_compare_20261211/` gồm góc gốc `fan_on_01/`, `fan_off_01/`, `comparison.json`, hai lượt firmware chính, backup/verify và xác nhận thao tác. Đồng hồ lịch của Pi/laptop lệch nhau trong lượt; phổ và khoảng mẫu dùng đồng hồ tương đối của ESP32. Các lượt cũ giữ nguyên. Chưa commit/push.
