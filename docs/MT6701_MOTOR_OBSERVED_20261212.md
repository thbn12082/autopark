# Một nhịp motor có quan sát — 12/12/2026

> Cập nhật sau đó: đã tắt ESC, xoay tay kiểm chiều và nạp bản MT−1; [trạng thái mới nhất](SUA_CHIEU_MT6701_20261212.md). Các số đo dưới đây là lượt motor trước sửa chiều.

**Lần này bánh có nam châm đã quay tiến theo người vận hành; MT6701 ghi chiều âm. Chưa nghiệm thu vận tốc.** Xe tự dừng vì dấu tốc độ không khớp. Đã xác nhận STOP/DISARM, ghi hơn 3 giây sau dừng, USB đã nhả. ESC vẫn BẬT theo xác nhận cuối.

## Bằng chứng

- Firmware 1.7, boot 90957097 giữ nguyên từ kiểm trung tính tới lượt chạy. Ảnh ứng dụng 74cc74312faf09e34e972e4b071421611671a7faba1707c3a85a18783193c724.
- Một ARM; 9 COMMAND chạy, một STOP và một DISARM. Không tự thử lại.
- Cửa sổ có PWM khác trung tính khoảng 220 ms, từ t=53,877 ms đến t=273,875 ms trong capture. Yêu cầu tăng theo dốc 1515→1530→1545 µs rồi về 1500.
- HIGH đo tại GPIO4 khi yêu cầu 1545: 1541–1546 µs, khớp dung sai; chỉ chứng minh tại GPIO, chưa đo điện áp/xung tại giắc ESC.
- Đủ 4000 RAW / 400 CONTROL / 400 EDGE trong 4 s. CRC, số thứ tự, chất lượng PWM, mean→speed đều đạt; không lỗi đọc/jump/timing, mất mẫu, guard hoặc lệnh bị từ chối.
- Vận tốc ở CONTROL 100 Hz: −54…+7 mm/s. Telemetry 50 Hz nhận đỉnh âm −52 mm/s. Không lẫn hai nhịp này.
- Âm vượt −5 mm/s đã xuất hiện lúc t=223,875 ms, khi PWM vẫn yêu cầu 1545, sớm hơn mẫu trung tính 50 ms. Đây không phải số âm chỉ phát sinh sau STOP.
- Góc trung bình từ 8223 xuống 7859 count, giảm khoảng 8°. Đối chiếu 3991 cửa sổ RAW→mean có đủ 10 mẫu: 0 sai lệch; mean→speed khớp.
- Từ t=0,5 s tới hết capture, cả 350 CONTROL tốc độ bằng 0.
- Người vận hành trả lời: “Bánh quay theo chiều tiến”. Đủ xác nhận có chuyển động ở lượt này, chưa là phép đo vận tốc tức thời độc lập.

## Kết luận và bước kế

Tốc độ âm phản ánh góc thô giảm; không có bằng chứng cần sửa phép tính dấu trong lượt này. Quan sát bánh tiến mâu thuẫn với dấu +1 đã kiểm hai chiều trên sàn ngày 11/12. Chưa tự đảo dấu encoder hoặc đổi chiều ESC để phù hợp lệnh. Giữ hiệu chuẩn +1/220980 µm/vòng và readiness, giữ toàn bộ log.

Cần đối chiếu chiều cơ thực với biến thiên góc ở cùng gá hiện tại, ESC tắt, một chuyển động ngắn biết chắc chiều; không cần làm lại mốc 1 m. Chưa phân biệt thay đổi gá/quan sát chiều/chuyển động bánh trên kê với ảnh hưởng từ trường khi motor chạy. Không kết luận motor hoặc cảm biến hỏng.

Worker PID2170 đã kết thúc; thư mục phiên /home/xe/mt17_esc_off_e0c89e0a/pre04/status.json báo closed, stopped_confirmed=true. Không dùng lại confirmed_once.json, không mở USB khi ESC đang bật. Chưa có nhịp tiếp theo được cấp.

[Bản ghi và kiểm trên laptop](../runs/motion_trace_20261212/esc_off_e0c89e0a/motor_snapshot01/trial_audit.json). Capture SHA-256 97e95fbf5c6206c9356a384612b219cc0838193997e2bc28c91a5c2f109cfd1a. Bản gốc và kết quả lỗi tự động vẫn giữ nguyên; xác nhận của người vận hành lưu riêng trong trial_audit.json. Chưa commit/push.

