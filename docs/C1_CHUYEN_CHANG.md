# Giữ bản đồ C1 khi đổi chiều

[Xem kết quả mới về ga và phối hợp nhiều cung](C1_GA_NHIEU_CUNG.md). Các kết quả dưới đây thuộc lần thử giữ bản đồ trước đó.

Mỗi phiên FSD dùng một bản đồ gốc. Sau khi duyệt đường, các chặng dùng chung lưới định vị và quỹ đạo. Xe vẫn đọc các vòng C1 để biết vị trí, tốc độ dọc, trạng thái đứng yên và vật cản mới. Khi người lái chọn đích khác trong cùng phiên, Pi lấy tư thế đứng yên mới nhất trong hệ bản đồ cũ. Ctrl+R yêu cầu thu lại bản đồ khi xe đứng yên. Mất kết nối không tự cấp lại quyền chạy.

## Đối chiếu nhật ký ngày 19/12/2026

Đã xem 13 tệp trong các thư mục `build/field39/actual`, `build/field41/actual` và `build/field42/actual`. Mẫu định vị cuối cùng của cả 13 tệp có trạng thái `TRACKING`, kết quả khớp bản đồ `OK`. Các lệnh có số chặng đều thuộc chặng đầu. Những dữ liệu này chưa xác nhận C1 mất kết nối khi vào chặng hai.

| Mã dừng | Số lượt | Giờ ghi |
|---|---:|---|
| C1_NO_PROGRESS | 8 | 13:25:59, 13:30:21, 13:30:47, 13:37:45, 13:38:23, 13:47:31, 13:48:04, 13:49:08 |
| C1_COMMAND_GAP | 2 | 13:10:21, 13:11:14 |
| C1_WRONG_DIRECTION | 1 | 13:11:50 |
| C1_OBSTACLE | 1 | 13:26:36 |
| CUSP_POSE_ERROR | 1 | 13:27:47 |

Lúc 13:48:04 xe đứng cách điểm đổi chiều khoảng 3,6 cm. Phép chiếu lên chặng lùi cho thấy còn 0,62918 m. Trước đây bộ kiểm dùng 0,42 m để chỉnh hướng, chỉ còn 0,20918 m cho trả lái. Bản mới dành đủ 0,21 m cho trả lái rồi kiểm lại độ cong trên phần còn lại. Hình học này đạt khi dùng hệ số lái đã ghi. Chưa chạy lại tình huống này bằng xe thật.

## Kiểm tra trên mô hình

Trước khi sửa, trong mô phỏng tiến 40 cm rồi lùi, xe đã nhả ga và dừng cách điểm đổi chiều khoảng 5,5 cm. Bộ bám đợi tiến thêm rồi báo hết hạn tiến độ. Bản mới giảm ga khi vận tốc đo vượt tốc độ yêu cầu ở đoạn thẳng gần điểm dừng. Nếu đã lăn, hãm, có xác nhận trung tính và đứng yên trên chính đoạn thẳng trùng nhau, bộ bám có thể chuyển chặng tại đó. Không áp dụng quy tắc đoạn trùng cho cung cong, nhánh giao nhau hoặc đoạn còn thiếu quãng dự phòng.

Bộ thử `tests/test_fixed_map_legs.py` kiểm tiến rồi lùi, lùi rồi tiến, ba chặng, mất C1, lệnh DỪNG và vật cản mới. Bộ thử `tests/test_c1_map_session.py` kiểm dùng lại bản đồ, độ trễ vẽ và hình học đã ghi. Chương trình vẫn giữ các điều kiện dừng khi mất định vị, mất liên lạc, không tiến triển, sai hướng hoặc gặp cản.

## Kết quả và giới hạn

- 21/21 bài trong nhóm kiểm tra bản dựng ARM64 qua QEMU đạt, với 27 mô-đun đã nạp. Bảy nhóm kiểm thử lõi C++ độc lập trên Windows đều đạt.
- Bộ mở rộng trên Windows có 159 bài đạt, 2 bài bỏ qua, 25 bài lỗi. Trong 23 bài về thử lại C1, 19 bài gọi hàm cũ `_pending_tracking` đã bị loại bỏ và 4 bài còn mong gói chờ 80 ms hoặc một gói trung tính khi mẫu mới đã sẵn sàng. Bốn trường hợp này cần đối chiếu với quy tắc hiện tại của Pi. Hạn ga kéo không được tăng.
- Hai ca mô phỏng còn dừng là cua tiến giữa hai chặng lùi có bù lái và tiến rồi lùi với ma sát khởi động cao. Chưa có kết quả nghiệm thu trên xe thật. Gói ARM64 được dựng để kiểm thử ngoại tuyến.
