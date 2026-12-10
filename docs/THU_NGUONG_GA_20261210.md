# Chuẩn bị tăng ga thử · 10/12/2026

**Chưa nạp, chưa thử ga mạnh hơn trên xe.** Người dùng yêu cầu tăng ga sau khi bản 1.5 nhận lệnh nhưng chưa có mẫu chuyển động đủ rõ. ESC vẫn đang bật theo xác nhận gần nhất; cần tắt ESC trước bước nạp lại ESP32.

**Sau rà soát mã 10/12:** chú thích firmware đã được sửa cho đúng hiện trạng, nên hash nguồn khác gói ban đầu. Cả bốn profile đã build lại offline; gói chuẩn bị hiện dùng là `runs/threshold_prepare_cleanup_20261210/`. Bản 1.6 mới: 317232 byte, SHA-256 `3b42623f7578ef1cdbdbc7367a3a24f133ea72a680d0b482d57ef6240604fa7d`. Kiểm host C++ đạt 977 + 4592 kiểm tra và `deploy.py` dry-run đã kiểm khớp hash; không mở thiết bị, không nạp. Chỉ thay chú thích, không thay chân, thuật toán điều khiển hoặc giới hạn. Gói `threshold_prepare_20261210/` và số liệu bên dưới giữ nguyên để đối chiếu lịch sử.

| | Bản 1.5 đang nạp | Bản thử 1.6 đã chuẩn bị |
|---|---|---|
| Trần effort | ±80 phần nghìn | ±120 phần nghìn |
| Dải xung ESC yêu cầu | 1460–1540 µs | 1440–1560 µs |
| Bù vùng chết | 0 | 0 |
| Vòng tốc độ | Mạch hở | Mạch hở |
| Thời gian tối đa mỗi nhịp qua công cụ | 0,6 s | 0,3 s |
| ARM từ ứng dụng lái/đỗ thông thường | Chặn | Chặn |

Lượt đầu dự kiến: kiểm trung tính, rồi một nhịp tiến **1550 µs, tối đa 0,3 s**. Giá trị `50 mm/s` trong lệnh chỉ dùng để yêu cầu effort 100 phần nghìn, không phải vận tốc đã hiệu chuẩn. Nếu có lỗi, quá tốc độ danh định, sai dấu hoặc mất dữ liệu thì kết thúc lượt, không tự tăng ga hay thử lại.

Giữ ngưỡng dừng số đo **0,15 m/s**, tuổi mẫu tối đa **0,25 s**, hạn lệnh **0,15 s**, các watchdog và STOP/DISARM. Kiểm mọi mẫu trong lô, kể cả mẫu sau STOP. Mỗi lượt cần năm mẫu đứng yên trước ARM và ba mẫu dừng mới sau DISARM. Profile 1.6 cần quyền ARM riêng, không dùng nhầm lựa chọn 1.5; kết nối lại, DISARM hoặc đóng cổng thu hồi quyền đó.

Gói `runs/threshold_prepare_20261210/` gồm firmware, hash, log build/test, kế hoạch lệnh và `deploy.py`. Công cụ nạp mặc định chỉ in kế hoạch, không mở kết nối. Chế độ thực thi yêu cầu xác nhận ESC tắt, kiểm hash bản 1.5 hiện tại, sao lưu/xác minh flash, chỉ ghi app tại `0x10000`, kiểm bootloader/phân vùng không đổi và thu HELLO/PING sau nạp. Không tự ARM sau nạp.

Nguồn mặc định vẫn là bản chỉ đo 1.3; 1.4 và 1.5 giữ profile riêng. Không thay dây, hệ số MT6701, góc lái hoặc các cờ nghiệm thu. Tăng trần là phép thử phân biệt nguyên nhân, chưa chứng minh sẽ làm motor quay hay giải quyết số đo vận tốc.

Kiểm chứng đã hoàn tất: **441/441 bài Python đạt**, không bỏ qua; C++ đạt **977 kiểm tra vector** và **4592 kiểm tra hai profile 1.5/1.6**. Cả bốn môi trường 1.3/1.4/1.5/1.6 biên dịch thành công. Gói 1.6 có 317232 byte, SHA-256 `55733f76a54c67f55f4912c26cae214449a2d63f5b64139f8972a91de54bc5a4`.

Các lượt kiểm ban đầu có lỗi fixture gia tốc và kỳ vọng lịch sử cảm biến cũ; đã sửa kiểm thử theo cấu hình bo và số đo mới, giữ log lỗi ban đầu. Một lần khởi tạo môi trường build Windows lỗi trích dẫn đường dẫn đã được sửa trước khi biên dịch; không có thao tác phần cứng trong các bước này. Trạng thái cuối: `PREPARED_NOT_FLASHED_AWAITING_ESC_OFF`.
