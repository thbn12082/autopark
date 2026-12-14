# FSD 3D tối giản — 12/12/2026

Đã tích hợp ba đánh giá độc lập về vùng quan sát, hình thức cảnh và thanh thao tác. Các agent đọc gói mã nguồn được cung cấp; agent chính áp dụng thay đổi và chạy kiểm thử. Không truy cập Pi/ESP32 hoặc phát lệnh điều khiển xe trong công việc giao diện này.

## Giao diện

- Hai nút chính: **Lập đường**, **Đi bám đường**.
- Dừng xuất hiện khi phiên có tác vụ có thể dừng, gồm lập đường, xem trước hoặc chạy. Vẫn gọi đúng đường STOP của phiên.
- Bỏ khỏi giao diện FSD 3D các nút nhập bản ghi, tìm/cập nhật bản đồ, xem trước, chuẩn bị, chi tiết và các nút góc nhìn. API cũ giữ để luồng tự dựng bản đồ và các nơi khác không bị mất chức năng.
- C1 trực tiếp vẫn tự dựng bản đồ khi gom đủ vòng quét và đạt điều kiện đứng yên của FSD 2D. Người dùng kéo/xoay xe đích rồi lập đường.
- Hiện rõ MÔ PHỎNG / QUAN SÁT / XE THẬT bên cạnh thao tác. Đi bám đường gọi cùng dịch vụ và kiểm START hiện có, không tự chuyển chế độ hoặc ARM.
- Giữ bốn thẻ ToF gọn hơn, bao gồm số thô, lỗi và hết hạn. Không thay bố cục riêng của FSD 2D hoặc tab Đỗ xe.

## Cách thể hiện LiDAR

Bề mặt vật có màu kín và bóng theo hướng, thay tấm gần trong suốt chỉ thấy viền. Không dựng thêm thể tích giả phía sau bề mặt; chiều cao vẫn là minh họa.

Nền mặc định gạch chéo là **chưa quan sát**, bao gồm phần sau phản hồi và góc thiếu tia. Vùng sáng chỉ minh họa khoảng trước các tia đo hợp lệ, không xác nhận toàn bộ mặt sàn có thể đi được. Các nhãn này hiện ngay trên cảnh.

Hình học chỉ nối hai tia sát nhau, giữ vị trí tia lỗi, dùng phản hồi gần nhất và không nối qua khe góc lớn. Phản hồi trùng hướng dùng khoảng cách gần nhất. Bỏ phần mặt vẽ dư khi quá 720 tam giác thay vì mở rộng vùng quan sát. Dữ liệu hết hạn xóa lớp này. Không đưa lớp hiển thị vào costmap/planner hoặc đổi kích thước xe.

## Kiểm chứng

- 112 kiểm thử đạt: vùng thiếu tia/che khuất, phản hồi trùng hướng, dữ liệu hết hạn, chọn đích, đồng bộ hai FSD, luồng lập/chạy/dừng và cache che khuất.
- Kiểm kiến trúc: không vi phạm. Không commit hoặc push.
- Đã xem ảnh Qt ở 1240×820 và 500×760, dùng dữ liệu tổng hợp có nhãn rõ. Chưa kiểm giao diện mới với nguồn C1 đang chạy trên xe.
- Bản tô đầu tiên gây chậm khoảng 328 ms/khung. Đã gộp quạt kề nhau thành đường bao giữ nguyên diện tích và khe thiếu tia. Đo lại ngoại tuyến: vòng quét mới trung vị 23,29 ms, p95 25,11 ms; xe ảo chuyển động 10,50 / 11,57 ms; vẽ lại ảnh cache 0,57 / 0,76 ms. Đây là thời gian render cô lập, không phải cam kết FPS toàn ứng dụng.

Ảnh: [khung rộng](../runs/fsd3d_redesign_20261212/preview_1240.png), [khung hẹp](../runs/fsd3d_redesign_20261212/preview_500.png).
Kết quả agent, XML kiểm thử, script dựng ảnh và benchmark: runs/fsd3d_redesign_20261212/.

