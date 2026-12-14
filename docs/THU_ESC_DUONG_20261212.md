# Thử bản đối chứng ESC +1 · 12/12/2026

**Đã chạy hết bài quét và STOP/DISARM; chưa xác nhận motor/bánh duy trì quay khi cấp ga.** `ok=true` và `sweep_completed=true` chỉ có nghĩa hoàn tất phép đo, không phải nghiệm thu chuyển động.

Người dùng xác nhận bật lại ESC sau khi nạp ứng viên; giữ thiết lập xe kê chắc, bánh rời sàn, người ở cạnh/không chạm xe. Một ARM, quét1500→1545µs, bước5µs/0,4s, trung tính0,3s; tổng kế hoạch3,9s. Chốt tốc độ đo/dự báo0,15m/s, sai chiều, dữ liệu, effort120‰ và TTL150ms giữ nguyên. Sau STOP/DISARM tiếp tục ghi cùng kết nối3s.

| Đoạn | Kết quả |
|---|---|
| Chuẩn bị / chờ ARMED | 11+2 mẫu tốc độ0 |
| Pha quét | **194 mẫu hợp lệ, toàn bộ0mm/s**; bo có xác nhận các mức ref/effort |
| Ghi sau STOP | **151 mẫu /3.000ms**, −3…+37mm/s, 4 mẫu trên5mm/s |
| Đỉnh phản hồi sau dừng | +37mm/s ở mẫu371303ms, 100ms sau mẫu đầu pha xác nhận dừng; lúc này ref/effort0 |
| Kết thúc | DISARMED, tốc độ/ref/effort0, xác nhận gần đứng yên2.860ms; không lệnh ga nào sauSTOP |
| Giao tiếp | 358 mẫu telemetry, đều20ms; không CRC/parser/mất gói/bad value/link error/reject/queue drop |

Không có mẫu vượt150mm/s hoặc mẫu ngược chiều lệnh lớn hơn5mm/s trong riêng lượt này. Không dùng điều đó để khẳng định đã sửa được hướng quay vật lý: chưa có đoạn chuyển động được xác nhận trong pha cấp ga. Phản hồi sau dừng không thay thế được dữ liệu motor đang chạy. Nhãn pha theo lúc công cụ nhận mẫu; đối chiếu thêm state/ref/effort của từng mẫu, không coi mọi mẫu nhận sau lệnhSTOP là đã hoàn toàn trung tính.

Các mức1540/1545 được bo báo lần lượt23/16 mẫu; có độ trễ phản hồi lệnh tối đa khoảng104ms trong bộ đếm host. Không mất số thứ tự và TTL không hết trong lượt; chưa có phép đo PWM thực tại chân/giắcESC. Không kết luận nguyên nhân duy nhất là thời gian giữ ga, ESC hay MT6701 từ dữ liệu này.

Firmware vẫn **1.6 ứng viên ESC+1**, SHA `c7e3bd7b7ed727a92e1c7d38944d3bbfd087e4a5278d93be950d002404baa8aa`, bootID1009793769. Không flash/reset hoặc đổi dấu/hệ số/chốt/readiness trong lượt. Nguồn firmware mặc định vẫn−1; chưa promote ứng viên. Giữ log các lượt trước và giá trị âm sauSTOP.

Cổng đã nhả, Pi `throttled=0x0`, khoảng41,9°C. **ESC vẫn bật theo xác nhận gần nhất; không có nhịp thử tiếp đang chạy hoặc lên lịch.** Hồ sơ `runs/esc_direction_positive_20261212/motor_test_01/` gồm result, events, bảng mức, audit và completion. Chưa commit/push.
