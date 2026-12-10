# Kiểm tích hợp sau khi cấp lại nguồn Pi · 10/12/2026

**Mới nhất: lượt đo lại 30 giây có 4/4 ToF hợp lệ 601/601 mẫu; ToF giữa mũi đã phản hồi trở lại, MT6701 giữ 0 mm/s. Tiêu chí quan sát ngắn hạn đạt, chưa thay thế hiệu chuẩn/ nghiệm thu chạy xe.** Pi kết nối tại 192.168.1.64; lỗi ToF trước trong các bảng bên dưới thuộc những lượt trước và được giữ làm lịch sử. Người dùng xác nhận ESC tắt trước lượt này. Firmware đọc trực tiếp là **1.5**; không ARM, không phát lệnh chạy/lái, không nạp firmware hoặc đổi hiệu chuẩn/readiness.

## Đo đồng thời 120 giây

| Thành phần | Kết quả |
|---|---|
| Bốn camera | 22,53–22,63 ảnh/s; khoảng nhận lớn nhất 359 ms |
| C1 | 9,70 vòng/s; khoảng nhận lớn nhất 344 ms |
| ESP32 | 2.400 mẫu, 20 Hz; 0 mất khung, 0 lỗi giải mã, 0 reset |
| ToF giữa mũi · 0x33 | 0/2.400 mẫu có health tốt hoặc khoảng cách hợp lệ |
| ToF giữa đuôi · 0x32 | 661–673 mm; 2.400/2.400 hợp lệ |
| ToF góc đuôi trái · 0x30 | 647–657 mm; 2.400/2.400 hợp lệ |
| ToF góc đuôi phải · 0x31 | 416–433 mm; 2.400/2.400 hợp lệ |
| MT6701 | 2.400/2.400 mẫu hợp lệ theo giao thức, −24…21 mm/s; chưa nghiệm thu độ chính xác |
| BNO085 | 2.400/2.400 mẫu hợp lệ, gyro Z −0,115…0,229 °/s |
| Nguồn/USB Pi | `get_throttled=0`; không thêm thiếu áp, quá dòng, ngắt USB hoặc reboot |

Tiêu chí quan sát tổng thể **chưa đạt**: ToF trước không phản hồi và khoảng hở nhận ESP32 lớn nhất **312 ms**, vượt ngưỡng kiểm 300 ms. Không nới ngưỡng hoặc bỏ cảm biến này để báo đạt. Không mất số thứ tự telemetry không có nghĩa mọi mẫu đến đúng hạn.

## Đồng bộ và kết nối lại trên app

Dựng đủ năm trang bằng bootstrap thật, dùng SSH/ESP32/camera/C1 thật, QSettings riêng và Qt `offscreen`. Gọi đúng thao tác Kết nối của trang Kết nối xe; không bấm bắt đầu đo riêng ở các trang khác. Lớp kiểm chặn ARM và lệnh chuyển động; không thay dữ liệu cảm biến bằng mock.

Hai vòng kết nối → xem các trang → ngắt → kết nối lại đạt:

- Đủ luồng sau **9,42 s** và **9,02 s**, gồm thời gian chờ bo và camera khởi động.
- Lái tay đọc trạng thái DISARMED; Cảm biến dùng adapter chung, không mở thêm reader ESP32. Quan sát xe tự mở một luồng bốn camera + C1.
- Camera/C1, BEV, FSD 2D và FSD 3D đều nhận số thứ tự mới khi đang hiển thị. BEV có sự kiện vẽ đủ bốn camera. Đỗ xe SIM giữ Session riêng, không làm mất kết nối xe.
- Gọi ngắt trả về sau khoảng **46–47 ms**; phiên đóng xong khoảng **156 ms**. Số đo cũ được xóa. Lần nối tiếp tạo I/O/link mới; kiểm mẫu mới và độ tươi theo đúng đồng hồ của từng nguồn.
- Không lỗi callback; không worker AutoPark còn sống sau đóng; không phát lệnh chuyển động; cổng thiết bị được nhả hết.

Đây là kiểm đồng bộ thực tế bằng các thành phần giao diện, không phải phép đo FPS màn hình Windows. Các ảnh `offscreen` thiếu font hệ thống nên không dùng để đánh giá kiểu chữ. Lượt runner đầu dừng vì so thời gian telemetry tương đối với monotonic tuyệt đối; đã sửa riêng runner, giữ kết quả lỗi ở `ui_reconnect_01/`. Lượt xác nhận hai vòng ở `ui_reconnect_02/`; mã ứng dụng không thay đổi.

Trong vòng giao diện thứ hai, khoảng hở nhận C1 lớn nhất **625 ms**. Các điểm kiểm của từng tab vẫn có dữ liệu mới, nhưng chưa thể kết luận luồng luôn liên tục dưới ngưỡng 500 ms. Chưa xác định được nguồn nhịp trễ từ mạng, Pi hay tải laptop chỉ từ lượt này.

## Kiểm thêm bộ đếm camera

Chạy phiên hữu hạn 30 giây, để sender kết thúc tự nhiên và trả bộ đếm đầu vào:

- Bốn camera lần lượt có **818 / 788 / 759 / 730** gói JPEG đầu vào hợp lệ, **0 khung rỗng** ở cả bốn.
- Gửi tới laptop **714 / 714 / 713 / 716** ảnh cùng **300** vòng C1; `end.ok=true`, không lỗi sender, không thêm lỗi nguồn/USB.
- Bộ đếm đầu vào bao gồm cả khởi động/kết thúc, không chia trực tiếp các số đó cho 30 để gọi là FPS ổn định.
- Có cảnh báo metadata MJPEG lúc mở; không ghi nhận khung rỗng trong cửa sổ này. Dòng FFmpeg “Immediate exit requested” xuất hiện khi dừng tiến trình theo thời hạn; kết quả cuối sender vẫn đạt.

Lượt này tiếp tục xác nhận ToF trước **0/723** health tốt; ba ToF sau hợp lệ **723/723**. MT6701 có số **−36…38 mm/s**. ESC tắt không chứng minh bánh/nam châm đứng yên; chưa xác nhận thao tác người dùng trong cả lượt nên không kết luận đây hoàn toàn là nhiễu hoặc tốc độ thật.

## Việc còn cần xử lý

1. Kiểm lại dây/nguồn/XSHUT của kênh đang gán **giữa mũi, 0x33**, SDA6/SCL7, XSHUT nối 3V3. Health không tốt khác với chỉ đo ngoài tầm; dữ liệu hiện tại chưa đủ kết luận hỏng module hay lỗi dây/nguồn.
2. Xác nhận độ lặp MT6701 khi bánh đứng yên, rồi hiệu chuẩn quãng đường, góc lái và phanh khi có điều kiện.
3. Rà nhịp nhận trễ trong bài tích hợp dài hơn; chưa ghi nghiệm thu ổn định toàn hệ thống.

Bằng chứng: `runs/live_integration_20261210/reconnected_01/` chứa `soak120/system_soak.json`, `ui_reconnect_02/result.json`, `camera_counters_30s/result.json` và `completion.json`. So với bản đã kiểm ngoại tuyến, **493 tệp nguồn/test/tool/cấu hình/hiệu chuẩn/controller** vẫn khớp hash. Không đổi firmware hoặc các cờ ready. Đã đóng phiên kiểm sau khi xong; chưa commit/push tài liệu lượt này.


## Đo lại theo yêu cầu sau lượt tích hợp

Bằng chứng mới: `runs/live_integration_20261210/recheck_02/soak30/system_soak.json`. Đo 30 giây, nhận 599 mẫu ESP32; 0 mất khung/lỗi/reset, vẫn DISARMED. ToF giữa mũi tiếp tục **0/599 health tốt**; giữa đuôi 656–668 mm, góc đuôi trái 646–656 mm, góc đuôi phải 424–439 mm, cả ba hợp lệ 599/599. MT6701 −31…31 mm/s, BNO085 gyro Z −0,344…0,344 °/s; chưa xác nhận xe đứng yên hoàn toàn.

Bốn camera 23,40–23,43 ảnh/s; C1 9,87 vòng/s. Khoảng nhận lớn nhất: camera 141 ms, C1 281 ms, ESP32 125 ms; đều trong ngưỡng ở cửa sổ ngắn này. Không thêm lỗi nguồn/USB, cổng đã nhả. **Toàn hệ thống vẫn chưa đạt do ToF trước**; không dùng lượt ngắn để xóa kết quả nhịp trễ của lượt trước. Không lặp lại bài chuyển tab ở lượt đo này.


## Lượt đo lại mới nhất: ToF trước đã có số

Bằng chứng: `runs/live_integration_20261210/recheck_03/soak30/system_soak.json`. Đủ 30 giây, **601 mẫu**, **quan sát đạt**. Cả bốn ToF có health tốt và khoảng cách hợp lệ 601/601: trước **98–115 mm**, giữa đuôi **692–702 mm**, góc trái **646–657 mm**, góc phải **419–437 mm**. MT6701 **0 mm/s suốt lượt**, BNO085 hợp lệ 601/601. Không có mất khung/lỗi/reset ESP32 hoặc lỗi nguồn/USB mới.

Bốn camera 22,17–22,27 ảnh/s, C1 9,60 vòng/s; khoảng nhận lớn nhất camera 453 ms, C1 360 ms, ESP32 187 ms, trong các ngưỡng hiện tại. Vẫn DISARMED, cổng được đóng sau kiểm. Không xác định được nguyên nhân phục hồi từ phép đo này; không kết luận lỗi cũ đã biến mất lâu dài, không nâng readiness hoặc thay kết quả lịch sử.
