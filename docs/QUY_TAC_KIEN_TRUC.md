# Quy tắc phát triển theo kiến trúc

Mỗi thay đổi cần chỉ ra **đầu vào, đầu ra, chủ sở hữu trạng thái và nơi có hiệu ứng I/O**. Comment/docstring mới viết bằng tiếng Việt; tên API giữ nhất quán với mã hiện có.

| Công việc mới | Đặt ở đâu? | Tránh đặt ở đâu? |
|---|---|---|
| Kiểu dữ liệu dùng chung, đơn vị, nguồn/độ hợp lệ | `domain/` | Widget hoặc decoder riêng của một cảm biến |
| Hình học thuần | `geometry/` | Hàm private trong dịch vụ ứng dụng |
| Thuật toán tìm/bám/kiểm đường | `planning/`, `control/`, `safety/` | Handler của nút bấm |
| Một thao tác nghiệp vụ mới | Dịch vụ trong `application/` + cổng cần thiết | Thêm luật trạng thái vào `FsdDriveBar` |
| Tác động QWidget hoặc chuyển DTO sang UI | Adapter trong `ui/` | Dịch vụ application |
| Cách mở/đọc thiết bị, đổi giao thức | `transport/`, `rig/`, `video/` | Tự mở cổng từ từng tab |
| Ghép thành phần, tài nguyên dùng chung, chọn adapter | `bootstrap/` | Singleton mới trong widget |
| Chấm kết quả/đối chứng | `evaluation/` | Dùng chính kết quả planner làm chuẩn độc lập |
| Cài đặt bố trí, ngưỡng, pin, hiệu chuẩn | Tệp chuẩn trong `configs/` | Hằng số sao chép ở nhiều màn hình |

## Khi thêm tính năng

1. Viết hợp đồng dữ liệu/cổng và quy tắc chuyển trạng thái trước. Nếu đã có hợp đồng thì dùng lại.
2. Viết ca sử dụng bằng Session/cổng giả, không Qt/thiết bị. Kiểm ít nhất đường hợp lệ và đường phải từ chối.
3. Thêm adapter tại biên, ghép ở bootstrap, rồi thêm phần hiển thị.
4. Kiểm việc đổi nguồn/cấu hình/hủy tác vụ và ai đóng tài nguyên. Tài nguyên mượn không tự đóng.
5. Chạy `python tools/check_architecture.py` và các test liên quan. Cập nhật [kiến trúc](KIEN_TRUC.md) nếu trách nhiệm hoặc hợp đồng đổi.

Không đưa cửa sổ hoặc một đối tượng `Any` chứa mọi thứ vào application để né phụ thuộc. Không sao chép kiểm START/readiness/hành lang C1 sang widget; luôn gọi đường kiểm hiện có. Import lazy giúp giảm thời gian khởi động nhưng không được dùng để che import sai tầng; bộ kiểm vẫn nhìn thấy nó.

## Cầu tương thích

`shared_connection()` và `PAGES` cũ chuyển tới bootstrap. `ParkingBridge` giữ API hiển thị nhưng chuyển quyết định tới `ParkingService`. `sensor_monitor.Reading` và `_free_spot` giữ alias để caller cũ hoạt động; nơi mới dùng `domain.readings.Reading` và `geometry.spatial_query.point_has_clearance`.

CLI lịch sử và cửa sổ cơ sở được giữ để không làm mất công cụ hiệu chuẩn/chẩn đoán. Chỉ gỡ cầu tương thích sau khi đã chuyển toàn bộ caller/test cần thiết; việc vắng khỏi thanh bên không đủ để kết luận mã không dùng.
