# Thử motor sau sửa GPIO4 — 12/12/2026

Đã chạy đúng một lượt được người vận hành xác nhận. Lệnh kéo dài tối đa 0,3 giây; sau đó STOP/DISARM được xác nhận, thu hơn 3 giây sau dừng. **Đính chính mới nhất: người vận hành chưa nhìn kỹ nên không chắc bánh có quay. Quan sát “Đã quay” trước đó không còn đủ chắc chắn để làm mốc đối chiếu.** MT6701 gần như đứng yên; số đo này có thể đúng nếu bánh chưa quay. Chưa kết luận cảm biến đọc sai, motor hỏng hoặc hệ thống đã chạy ổn định. ESC vẫn bật theo xác nhận cuối; cổng USB đã nhả, không có lượt tiếp theo được cấp.

## Bằng chứng

- Firmware 1.7: 46fae9f2d9cfd0a18e15332f82e1a6115f00c45c76dc9ab74d8f75440bff2ce4; boot ID 876969938 không đổi. MT direction −1, hệ số 220980 µm/vòng, ESC direction +1.
- Xung yêu cầu mức giữ 1545 µs; MCPWM đo tại pad GPIO4 là **1543–1544 µs**, khớp dung sai. Chưa đo tín hiệu hoặc điện áp tại giắc ESC.
- Đủ 4000 RAW, 400 CONTROL, 400 EDGE; CRC, số thứ tự, đối chiếu PWM và phát lại tốc độ đều đạt. Không có lỗi đọc/timing/guard/mất bản ghi mới.
- Bộ đếm glitch là 1 từ đầu tới cuối capture, không tăng. Lần tăng trước cửa sổ chưa có dữ liệu góc thô để giải thích.
- Telemetry 50 Hz trong nhịp báo 0 mm/s. CONTROL 100 Hz có 395 mẫu bằng 0 và 5 mẫu +1 mm/s, không mẫu vượt 5 mm/s.
- Góc trung bình đầu 2639, cuối 2632 count, đổi khoảng −0,154°. Chưa đủ bằng chứng xác nhận bánh quay.
- Sau dừng, telemetry ghi đủ 3020 ms, toàn bộ tốc độ bằng 0; không vượt tốc hoặc đổi dấu.
- Một ARM, 14 lệnh chạy, một STOP và một DISARM. Lệnh chạy 0,3 giây; vùng yêu cầu PWM khác trung tính dài khoảng **330 ms**, có phần dốc giảm sau STOP. Không gọi thời gian lệnh là thời gian xung thực.

Kết quả tự động không đạt do thiếu mẫu chuyển động. Không tự tăng ga, kéo dài nhịp, sửa dấu hoặc chạy lại. Kết quả GPIO4 đạt không đồng nghĩa motor hoặc đường nối tới ESC đạt.

Lượt xoay tay trước đo được khoảng 89°, trong khi lượt motor này chỉ đổi góc khoảng 0,15°. Vì quan sát bánh quay đã được đính chính thành chưa chắc, không dùng sự khác biệt này làm bằng chứng trượt gá, nam châm không quay, nhiễu từ hoặc cảm biến hỏng. Giữ operator_observation.json như lịch sử; operator_observation_correction.json là quan sát hiện hành. Cần một lượt có quan sát rõ chuyển động của đúng bánh để kiểm vận tốc, sau đó kiểm độ lặp lại. Video hỗ trợ nếu khó quan sát, không phải yêu cầu bắt buộc mới. Không cần làm lại phép khớp hệ số 1 m chỉ vì lượt này chưa kết luận được.

[Audit](../runs/gpio4_capture_20261212/motor_run01/trial_audit.json) · [Capture và phân tích](../runs/gpio4_capture_20261212/motor_run01/observed/).
SHA-256 capture: 1ad284c582a08522b5c270fd6672c91864839f308ff9aebfa19ef8c2787516e7.

Pi: /home/xe/gpio4_capture_20261212/pad_input_fix/motorready01/. Worker 2941 đã đóng và xác nhận stopped_confirmed=true. Không tái dùng confirmed_once.json. Chưa commit/push; readiness giữ nguyên.

