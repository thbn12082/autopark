# Chuẩn bị kiểm ga duy trì · 11/12/2026

**Cập nhật:** [lượt đo thật 21:46](THU_GA_DUY_TRI_20261211_214605.md) đã hoàn tất, đủ 16 mẫu/300 ms đánh giá nhưng mức duy trì 1470 µs không giữ chuyển động. Đã STOP/DISARM; chưa có xác nhận tắt ESC sau lượt đó. Phần dưới là hồ sơ chuẩn bị trước phép đo.

**ESC đã tắt theo xác nhận mới của người dùng. Phiên này hoàn toàn ngoại tuyến: không mở Pi/serial, không ARM, không phát ga hoặc nạp firmware. Đã chuẩn bị phép kiểm tiếp theo; chưa đo độ ổn định trên xe bằng phép kiểm mới.**

Lượt kê cố định 21:35 đã hạ ga và đạt đỉnh số đo 0,052 m/s, nhưng bo chỉ có 4 mẫu/60 ms ở mức duy trì. Nhịp cũ 300 ms dành khoảng 187 ms để khởi động, rồi còn trễ gửi/nhận và thời gian đổi mức ga. Lặp nguyên nhịp đó không bảo đảm thu đủ đoạn duy trì. Đánh giá lại log cũ vẫn báo thiếu dữ liệu, không sửa kết quả gốc.

## Phép kiểm tiếp theo đã chuẩn bị

| Giới hạn / tiêu chí | Giá trị |
|---|---|
| Chọn chế độ | `--check-hold`, riêng trên firmware thử 1.6; chỉ chiều tiến |
| Tổng nhịp dự kiến tối đa | **0,6 s**; chế độ thử ngưỡng cũ vẫn tối đa 0,3 s |
| Ga khởi động → duy trì | **1455 → 1470 µs**, lệnh logic +45 → +30 mm/s, effort 90 → 60‰ |
| Hạn khởi động | Tối đa **220 ms**, kể cả hạn hiệu lực của lệnh ga khởi động cuối |
| Phản hồi bánh bắt đầu quay | Hạ ga một lần; không tăng lại, đổi chiều hoặc tự thử lại |
| Chốt bảo vệ | Giữ dự báo dừng và giới hạn tốc độ đo 0,15 m/s; trần effort 120‰; tuổi mẫu tối đa 250 ms; hạn lệnh tối đa 150 ms |
| Cách lấy đoạn đánh giá | Bo phải báo tham chiếu và effort đúng mức thấp; bỏ 100 ms đầu, dùng toàn bộ phần còn lại trước STOP |
| Bằng chứng tối thiểu | Ít nhất **11 mẫu liên tục / 200 ms**, chu kỳ bo 20 ms |
| Mức dao động cho phép trong cửa sổ thử | Chênh lớn nhất–nhỏ nhất ≤10 mm/s; chênh trung bình hai nửa cửa sổ ≤5 mm/s; mọi mẫu còn quay đúng chiều >5 mm/s |
| Kết thúc | STOP/DISARM và xác nhận đứng yên; không lập lịch thêm nhịp |

Các mức dao động là **tiêu chí kỹ thuật cho cửa sổ thử bàn ngắn**, không phải thông số hãng hoặc nghiệm thu ổn định dài hạn. Không dùng tốc độ lệnh 30 mm/s làm chuẩn tốc độ thật vì firmware hiện mạch hở. Không ghép mẫu sau STOP, không ghép các đoạn đứt quãng, không chọn riêng cửa sổ đẹp để bỏ mẫu xấu.

Đây là **bước kiểm mới có thời gian dài hơn**, chưa thực hiện trên xe. Kế hoạch 0,6 s chỉ được chạy sau khi người vận hành bật ESC, ở cạnh xe và giữ xe kê cố định/bánh rời sàn. Không tự dùng lại xác nhận ESC bật của lượt 21:35. Mốc thời gian laptop/hạn lệnh không phải phép đo PWM hoặc bảo đảm thời gian cơ khí tuyệt đối khi có độ trễ.

## Kiểm phần mềm

- **396 test liên quan đạt**, không lỗi/bỏ qua; kiểm kiến trúc 0 vi phạm. Kiểm riêng trường hợp đứng yên, sai chiều, mất mẫu, quá tốc, trễ vòng gửi, mẫu trùng, đổi mức tham chiếu, dao động và dữ liệu sau STOP.
- Mô phỏng đúng application/giao thức/firmware tham chiếu trên **72 bộ tham số giả định**: mọi ca giữ giới hạn lệnh và kết thúc DISARMED/effort 0. Chỉ **2/72** ca đạt cửa sổ ổn định; 48 ca không khởi động kịp, 16 ca bị chốt dự báo dừng. Đây không phải 72 phép đo thực.
- Mô hình trễ lớn vẫn có đỉnh thật giả định 0,521 m/s dù đã yêu cầu STOP. Vì vậy không dùng mô phỏng để bảo đảm tốc độ thật luôn dưới ngưỡng, không suy hệ số ga/PI hoặc cho chạy trên sàn.
- Bản thử ngưỡng 300 ms, các chốt cũ và dữ liệu thất bại vẫn giữ. Không đổi firmware, hệ số MT6701 +1/220980 µm/vòng, góc lái 25,8° hoặc readiness.

`control/startup_taper.py` giữ quyết định hạ ga, `evaluation/hold_stability.py` đánh giá thuần từ telemetry, `application/motion_bench.py` sở hữu phiên/I/O và đóng phiên. Không thêm luật điều khiển vào widget.

Hồ sơ: `runs/hold_stability_prepare_20261211/`, gồm bản trước sửa, `prepared_plan.json`, `previous_trial_evaluation.json`, `simulation_01/`, `final_tests.xml` và `completion.json`. Mã chưa commit/push. Kết quả hiện tại là **sẵn sàng thử có giám sát**, chưa phải ga duy trì trên xe đã ổn định.
