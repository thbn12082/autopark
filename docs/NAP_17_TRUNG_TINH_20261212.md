# Nạp 1.7 và kiểm trung tính với ESC tắt — 12/12/2026

> Sau đó đã bật ESC và thử một nhịp, worker đã đóng: [trạng thái mới nhất](MT6701_MOTOR_OBSERVED_20261212.md). Thông tin giữ USB và ESC tắt bên dưới là trạng thái trước lượt motor.

Đã nạp firmware motion trace 1.7; lượt trung tính pre04 đạt. Chưa chạy motor hoặc xác minh lỗi tốc độ sau STOP đã hết.

## Kết quả thực tế

| Mục | Kết quả |
|---|---|
| Bo | ESP32-S3, MAC 14:c1:9f:2e:bf:e4 |
| Ảnh ứng dụng | 325424 byte tại 0x10000; SHA-256 74cc74312faf09e34e972e4b071421611671a7faba1707c3a85a18783193c724 |
| Sao lưu trước nạp | 0x110000 byte; SHA-256 0f295ca9f0afb441e649fa2e90c3825a412ceafaf117e21c5a3b73c9471903ce |
| Xác minh | Readback toàn vùng sao lưu; mọi byte ngoài ảnh mới trong vùng này giữ nguyên, gồm bootloader và bảng phân vùng |
| Cửa sổ đo | 4 giây, boot ID 90957097 |
| RAW / CONTROL / EDGE | 4000 / 400 / 400; không mất mẫu, không guard, không lệnh bị từ chối |
| MT6701 | 400/400 tốc độ bằng 0 mm/s; lỗi đọc, nhảy góc, timing đều 0 |
| Điều khiển | DISARMED, effort 0, yêu cầu 1500 µs toàn cửa sổ |
| GPIO4 HIGH | 1496–1498 µs; chu kỳ 19999–20001 µs |
| Kiểm độc lập trên laptop | CRC/cấu trúc, PWM, mean→speed và chất lượng đều đạt |
| Hiệu chuẩn | Giữ +1, 220980 µm/vòng |
| Xác minh motor / giắc ESC | Chưa có; đo tại GPIO không chứng minh tín hiệu đến giắc |

Dữ liệu: [pre04](../runs/motion_trace_20261212/esc_off_e0c89e0a/pre04/).
SHA-256 capture: 850a16e8b00da4e0bb1460ede288a5d70785fea4c3d550b01e65619578d0e789.
Trong 854 mẫu giữ phiên sau capture tại thời điểm sao chép, tốc độ đều 0.

## Lỗi đã xử lý ở phần thu dữ liệu

- pre01 đầy đủ và MT ổn định, nhưng xung đầu xuất hiện trước CONTROL đầu nên đối chiếu báo unknown. Giữ nguyên kết quả không đạt. Đã căn thời điểm START dựa trên pha quan sát của cùng boot; pre04 đủ dữ liệu đối chiếu mọi xung, không bỏ mẫu hay nới ngưỡng.
- pre02 thiếu HELLO_ACK dù nhận telemetry phiên mới. pre03 sau thay đổi hút liên tục dữ liệu lúc mở cổng đã bắt tay được; chưa chứng minh riêng nguyên nhân mất ACK.
- pre03 đọc lại capture khớp nhưng việc giải mã/phân tích đồng bộ làm telemetry cũ. Sửa trong application: tác vụ thuần chạy ở luồng nền; luồng sở hữu phiên tiếp tục đọc USB/gửi PING. Trước chuẩn bị motor vẫn kiểm mẫu mới và chốt mất phiên. 78 test liên quan đạt; kiến trúc 0 vi phạm.
- Các capture thất bại, byte gốc và log được giữ. Không sửa firmware, dấu MT, ngưỡng hoặc thuật toán tốc độ để đạt pre04.

Gói host chạy trên Pi: host_live_io_v1.zip, SHA-256 d2f96ed0f3fb56b10acc8ee9952dd8b0973cd957813de0c432fa5a5dadace76e; chỉ thay application/motion_trace.py so với host.zip đã đóng gói. Bộ firmware release_candidate giữ nguyên.

## Ba agent được yêu cầu

Ba tiến trình GPT-6.3 Astra / ultra đều trả kết quả, exit 0: [hồ sơ](../runs/motion_trace_20261212/esc_off_e0c89e0a/astra63/).
Công cụ đọc tệp của agent bị lỗi hạ tầng; các đánh giá chỉ dựa trên nội dung được cấp, không gọi là kiểm mã độc lập đầy đủ. Agent chính trực tiếp đọc mã, sửa và kiểm thử; chỉ agent chính truy cập Pi.

## Trạng thái bàn giao

ESC tắt theo xác nhận mới nhất. Worker 2170 tại /home/xe/mt17_esc_off_e0c89e0a/pre04 giữ USB DISARMED, hạn 14:45:28 giờ Việt Nam ngày 12/12/2026. Phải đọc status.json và xác minh PID, boot, tuổi dữ liệu trước khi tiếp tục. Không mở cổng từ chương trình khác khi worker đang giữ.

Chưa có confirmed_once.json, chưa có lượt motor được cho phép/chạy. Cần xác nhận mới ESC bật, bánh vẫn kê cao, người ở cạnh và sẵn sàng quan sát bánh có nam châm trước một nhịp <=0,3 giây. Không tự quét hoặc tăng ga. Khi worker hết hạn hoặc lỗi, cần giữ ESC tắt trước khi mở lại USB.

Chưa commit/push, chưa đổi readiness. MT6701 đứng yên đạt trong lượt này; lỗi khi motor chạy/STOP còn cần kiểm thực tế.

