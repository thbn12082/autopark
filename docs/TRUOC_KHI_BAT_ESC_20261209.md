# Mốc trước khi bật ESC · 09/12/2026

Đã hoàn tất các kiểm tra có thể tự thực hiện trên xe đứng yên, **ESC theo báo cáo người dùng vẫn tắt**. Không gửi ARM, ga hoặc lái tới bo thật. Công việc dừng tại bước thử motor/servo có động lực theo yêu cầu người dùng; **chưa nghiệm thu tự đỗ thật**.

| Phần kiểm | Kết quả |
|---|---|
| Preflight chỉ đọc | 121 mẫu mới; DISARMED, firmware 1.4, MT6701, giới hạn bo khớp cấu hình; khoảng hở lớn nhất 61 ms |
| Hai lần mở lại luồng C1/camera | Mỗi lượt 10 s, 200 mẫu ESP32; cả hai đạt tiêu chí quan sát; tốc độ đo đứng yên 0 mm/s |
| Nguồn Pi/USB | Không thêm thiếu áp/quá dòng/ngắt USB; cờ nguồn 0; mọi thiết bị đã được nhả |
| Bản đồ mới | Dựng bằng 413 vòng; giữ lại riêng 178 vòng; 8/8 vòng kiểm mẫu khớp, lệch tương đối lớn nhất 2,57 mm / 0,077° |
| Replay phần giữ lại | 176/178 vòng công bố vị trí; hai vòng đầu xác nhận, sau đó giữ khớp 100%; p95 tính toán 25,50 ms |
| So sau mở lại luồng | 12/12 vòng mỗi lượt khớp bản đồ; hướng trung vị −0,0025° và −0,0129°; không phải phép tắt/bật nguồn C1 hoặc đo yaw tuyệt đối |
| Xe mô phỏng trên bản đồ mới | Tiến/lùi 15 cm hoàn tất, sai số khoảng 8,6 mm; đích chéo sau–trái bị từ chối vì vật cản |

## Lượt thử tiếp theo đã chuẩn bị

`autopark.application.motion_bench` mặc định chỉ in kế hoạch, không mở kết nối. Khi người dùng xác nhận ESC đã bật và bánh chủ động kê khỏi sàn, mỗi lần thực thi chỉ có một lượt: chờ năm mẫu đứng yên mới → ARM một lần → lệnh tối đa 0,6 s → STOP + DISARM → ba mẫu dừng mới.

Công cụ dừng khi dữ liệu cũ/mất, bo lỗi, dấu vận tốc ngược, tốc độ danh định vượt giới hạn hoặc vòng gửi bị trễ. Không tự tăng ga, thử lại hoặc CLEAR_FAULT. Tốc độ đọc vẫn dùng hệ số MT6701 chưa hiệu chuẩn nên đây là thử bàn, không phải giới hạn vận tốc thật trên sàn.

**95 kiểm thử liên quan đạt**, trong đó 32 kiểm thử công cụ mới; đã đi qua giao thức và mô hình firmware cho trung tính/tiến/lùi. Chưa chạy công cụ này trên bo thật.

## Những phần chưa thể tự xác nhận

- Chưa có các lượt đẩy đúng 1 m và mốc thước độc lập để hiệu chuẩn dấu/tỉ lệ MT6701.
- Chưa có góc bánh đo thật, vật chuẩn ToF, góc quay IMU chuẩn hoặc tọa độ/hướng gá mới.
- Chưa có mốc neo sa bàn và đối chiếu định vị vật lý; bản đồ vẫn `session_ready=false`.
- Chưa thử nguồn dưới tải motor/servo, quan hệ ga–vận tốc hoặc quãng phanh trên sàn.

Sáu cờ cảm biến và bốn điều kiện định vị giữ chưa đạt. Preflight thật còn **11 mục CHƯA** và một cảnh báo tốc độ mạch hở. Không coi các kết quả lặp lại/mô phỏng là bằng chứng hiệu chuẩn.

Lượt ESC tiếp theo chỉ bắt đầu sau khi kê bánh và người dùng báo đã bật. Thu thập số đo có mốc vẫn cần hoàn tất trước khi tự đỗ trên sàn.

Bằng chứng trên máy: `runs/esc_off_commissioning_20261209/` gồm `preflight.json`, hai lượt `restart_*`, `preview/`, `holdout_replay/`, `restart_*_localize/`, `virtual_maneuvers.json`, XML kiểm thử và kế hoạch trung tính/motor chưa thực thi.
