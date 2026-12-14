# Hiệu chuẩn chuyển động · 11/12/2026

**Đã chốt chiều/tỉ lệ quãng đường MT6701 và sửa chiều ESC. Giữ góc lái tối đa 25,8° đã được người vận hành xác nhận. Ga thấp chưa đủ lặp lại để chốt; độ trễ mới có quan sát trên kê; chưa đo phanh trên sàn.** ESC đã tắt theo xác nhận cuối, Pi vẫn bật, bo DISARMED. Không bật readiness.

Bo hiện giữ firmware **1.6 thử ngưỡng**, `MT6701_DIRECTION=+1`, `UM_PER_REV=220980`, `ESC_DIRECTION=-1`; SHA-256 **`02c7cd3fbb794b0c0ec115b1ce804277f97e37254975bbda53706e843b46676b`**. Đây chưa phải bản vận hành tự đỗ; app lái/đỗ thường vẫn chặn ARM profile thử. Các bản 1.5 và 1.6 trước sửa chiều bên dưới là lịch sử trong phiên.

## MT6701 đã thực hiện

- Sửa dấu `AP_MT6701_DIRECTION` từ **−1 → +1**: bản cũ báo tiến âm/lùi dương, đã đối chiếu cả hai chiều trên xe.
- Sáu chặng dùng khớp hệ số: **3 tiến + 3 lùi**, mỗi chặng chuẩn 1 m. Số đo trước sửa tỉ lệ: tiến **1,05325 / 1,04860 / 1,04780 m**; lùi **1,04350 / 1,06500 / 1,05405 m** theo trị tuyệt đối.
- `AP_MT6701_UM_PER_REV`: **232478 → 220980**. Lấy tổng quãng đường chuẩn chia tổng trị tuyệt đối quãng đường đo; không khớp thêm vào lượt kiểm độc lập.
- Đã nạp và xác minh bộ nhớ bản **1.5 ga thấp**, SHA-256 `71ae5215290c7c15f1cacbece50ab8e3995f217e987b6547a0987c812690aed3`. Sao lưu và kiểm bootloader/phân vùng giữ nguyên. Ga, watchdog và vòng điều khiển giữ nguyên; chưa ARM trong bước MT6701.

| Kiểm độc lập sau nạp | Mốc thực | Đo được | Sai số trị tuyệt đối |
|---|---:|---:|---:|
| Lùi | 1,000 m | 0,99415 m | −5,85 mm (−0,585%) |
| Tiến | 1,000 m | 1,00305 m | +3,05 mm (+0,305%) |

Hai chặng đạt mục tiêu đặt trước **±20 mm trên 1 m**, đủ mẫu tốc độ và không mất/lỗi gói trong đoạn ghi. Đây là kiểm quãng đường ở mốc do người vận hành xác nhận, chưa phải phép đo vận tốc tức thời độc lập hoặc nghiệm thu động lực.

## Giữ nguyên những lượt không đạt

- `forward_01`: người vận hành sửa lại cách lấy mốc: bánh trước ở 0, bánh sau ở 1 m; quãng đường lớn hơn 1 m. Giữ báo cáo cũ và `reference_correction.json`, không dùng lượt này để khớp hệ số.
- `reverse_01`: dừng khi sửa cách lấy mốc, không có chuyển động.
- `reverse_02`, `repeat_batch_02/leg_01`: có mẫu tốc độ không hợp lệ; không dùng khớp.
- `forward_02`: có đoạn tốc độ đảo dấu dù người vận hành xác nhận chỉ tiến; không dùng khớp.
- `reverse_03_sign_fixed`: báo cáo tự động từ chối vì một lỗi giải mã; log cũ không định vị được thời điểm lỗi, giữ nguyên kết quả.
- `forward_04_sign_fixed`: bộ ghi đóng do hết thời gian chờ xác nhận. Xác nhận của người vận hành đến sau đó; dữ liệu có đủ hành trình, **7,4 s đứng yên cuối**, không lỗi/mất mẫu. Biên bản `late_confirmation_review.json` kiểm độc lập hash, trạng thái và hai đầu rồi cho dùng lượt này. Metadata `complete=false` và báo cáo từ chối gốc vẫn giữ nguyên.

Recorder có vết byte/lỗi đã bắt được CRC tại pha `connect`, trước cửa sổ đo, trong các lượt `repeat_batch_02` và `holdout_01`. Bộ đếm khởi tạo và bộ đếm trong đoạn đo được lưu riêng; không suy điều này là nguyên nhân của mọi lỗi lịch sử. Các lần tốc độ thiếu hoặc đảo dấu khi lăn vẫn cần theo dõi; không bật toàn bộ readiness từ hai lượt kiểm đạt.

## Bằng chứng

Trong `runs/motion_calibration_20261211/`: `session.json`, `wheel_fit.json`, `wheel_validation.json`, `validation_plan.json`, các `capture.json`, `telemetry.jsonl`, `wire.bin`, `parser_events.jsonl`, biên bản mốc và báo cáo từng chặng. Chia chặng theo đoạn đứng yên ít nhất 2 s; giữ mọi mẫu, chỉ chung một mẫu ở ranh giới. Metadata chặng lưu hash phiên gốc và chỉ số hàng.

Build/sao lưu/nạp trong `scale_candidate/`; bản chỉ sửa dấu trước đó vẫn giữ riêng. Hai lượt kiểm Python liên quan trước nạp đều **54 đạt**.

## Góc lái và bước tiếp

Người vận hành xác nhận góc lớn nhất **25,8°** đã đo trước đó. Giữ `max_steer_deg=25.783` trong cấu hình (làm tròn 25,8°); không suy đây là một phép đo mới bằng phần mềm.

Đã thử giữ trung tính, mọi lệnh ga bằng 0, sau khi người vận hành xác nhận ESC bật và bốn bánh kê cao. Công cụ tự STOP/DISARM khi xuất hiện mẫu tốc độ 6 mm/s; xác nhận dừng đạt. Chưa xác định do chạm xe hay nguyên nhân khác. Bằng chứng `steering_neutral_01/`. Phần bổ sung giữ lái không còn cần đã bỏ khỏi mã chính; đúng phiên bản đã chạy và kiểm thử được giữ ở `steering_experiment/`.

Gói `threshold_calibrated/` đã nạp firmware **1.6** với hệ số MT6701 mới sau xác nhận ESC tắt. Hai nhịp đối chiếu cho thấy dấu điều khiển ESC ngược mốc sàn: xung 1550 µs cho số đo âm, 1450 µs cho số đo dương. Cả hai tự STOP/DISARM khi sai dấu. Giữ nguyên dấu MT6701 đã kiểm và sửa riêng dấu xuất xung ESC thành −1. Gói cuối `threshold_direction_fixed/` đã sao lưu, nạp, kiểm flash/bootloader và HELLO; log nạp `deployment_defff666/`.

## Thử ga trên kê sau sửa chiều

Người vận hành xác nhận ESC bật, cả bốn bánh kê cao và không chạm bánh. Mỗi nhịp tối đa **0,3 s**, giữ ngưỡng dừng tốc độ **0,15 m/s**, tuổi mẫu 0,25 s, hạn lệnh 0,15 s; kết thúc bằng STOP/DISARM. Không thử chạy trên sàn trong giai đoạn này.

| Chiều / xung yêu cầu | Tốc độ quy đổi đỉnh đã ghi | Nhận xét |
|---|---:|---|
| Tiến 1465 µs | 0 | Chưa quay trong nhịp 0,3 s |
| Tiến 1460 µs, 2 lượt | 0,049–0,070 m/s | Có chuyển động, chỉ hai mẫu chuyển động trong đoạn ga |
| Tiến 1455 µs, 4 lượt | 0–0,052 m/s | Một lượt đạt, ba lượt 0; chưa lặp lại ổn định |
| Tiến 1450 µs | 0 | Chưa quay trong lượt này |
| Tiến 1445 µs | 0,015 m/s | Chỉ có chuyển động ngắn |
| Tiến 1440 µs | 0,330 m/s | Tự ngắt khi phát hiện 0,226 m/s; đỉnh tiếp tục tăng trong đoạn dừng |
| Lùi 1535 µs | 0 | Chưa quay trong nhịp 0,3 s |
| Lùi 1540 µs | 0,143 m/s | Đủ mẫu, dừng xác nhận đạt |
| Lùi 1545 µs, 2 lượt | 0,080–0,113 m/s | Cùng chiều đúng; một lượt chưa đủ ba mẫu trong đoạn ga |

Tất cả **14 lượt sau sửa chiều** đều xác nhận STOP/DISARM; không xóa lượt chưa quay, thiếu số mẫu hoặc vượt ngưỡng. Ở `forward_1455_observed_04`, người vận hành nhìn riêng bánh có nam châm và xác nhận **không quay**; log toàn 0 khớp quan sát trong riêng lượt này. Lượt `observed_03` không nhìn kịp nên không dùng làm đối chiếu vật lý.

Không chốt 35–40 µs là một ngưỡng cố định: quan sát ban đầu trong vùng này chưa lặp lại khi thử tiếp. Chưa xác định đầy đủ ảnh hưởng của trạng thái ESC, lực cản/tải hoặc nguồn động lực. Không gán hệ số ga–vận tốc hay nâng readiness từ các nhịp ngắn này.

Các lượt có chuyển động cho thời gian từ **gửi lệnh tới nhận mẫu chuyển động đầu tiên khoảng 0,104–0,208 s**. Số này gồm truyền thông và bộ lọc tốc độ, nhịp báo khoảng 50 ms; không phải trễ cơ khí tách riêng hoặc giới hạn trễ đã nghiệm thu. Quãng bánh quay trên kê không được dùng làm quãng phanh trên sàn.

## Kết thúc lượt làm việc

- ESC đã tắt theo người vận hành; Pi vẫn bật. Kiểm cuối **100/100 mẫu tốc độ 0**, DISARMED, tham chiếu tốc độ và effort đều 0; không mất/lỗi gói. Cổng ESP32 đã giải phóng, không còn lệnh đang chạy.
- Kiểm liên quan bản sửa chiều: **147 đạt**. Sau bổ sung thời gian gửi/nhận vào log, nhóm liên quan **93 đạt**; không cộng hai lượt thành tổng test khác nhau. Kiểm kiến trúc **0 vi phạm**.
- Hồ sơ cuối: `bench_summary.json`, `esc_polarity_findings.json`, `wheel_validation.json`, `final_stationary_01/summary.json`, `session.json` trong thư mục phiên. `whole_motion_calibration_complete=false`.
- Còn phải xử lý khả năng khởi động ga thấp lặp lại, kiểm với tải thực rồi mới đo bảng ga–vận tốc và quãng phanh trên sàn. Không đo lại góc tối đa 25,8° hoặc các mốc MT6701 đã chốt nếu gá không thay đổi.
