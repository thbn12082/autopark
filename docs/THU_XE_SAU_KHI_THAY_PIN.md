# Chạy thử sau khi thay pin

Mở [thu_xe.cmd](../thu_xe.cmd) để kết nối Pi đã lưu và xem FSD 2D. Đổi IP trong **Kết nối xe** nếu cần.

Để đo một bảng ga cho cả hai tab FSD, chọn [Hiệu chuẩn chung](HIEU_CHUAN_GA_CHUNG.md) bằng **Ctrl+F7** sau khi dựng bản đồ. Hai bài 50 cm bên dưới vẫn dùng được để kiểm tra riêng.

1. **Trên gá** · Cố định xe, để bốn bánh rời sàn. Trong **Lái tay**, kiểm tiến bằng Space, lùi bằng W và đánh lái bằng phím mũi tên. Nhả ga, về giữa, bấm **DỪNG** và tắt ESC trước khi hạ xe.
2. **Trên sàn** · Dọn đường, kể cả vật thấp dưới mặt quét C1. Giữ ESC tắt và xe đứng yên. Vào **Quan sát xe → FSD 2D / 3D**, bấm vào bản đồ rồi nhấn **Ctrl+R**. Chờ dựng xong.
3. **Thử thẳng** · Nhấn **Ctrl+F5** để lập đường tiến 50 cm hoặc **Ctrl+F6** để lập đường lùi 50 cm. Có thể nhấp phải dòng trạng thái trong FSD 2D hoặc FSD 3D để chọn bài. Phím **Ctrl+Shift+F5** vẫn dùng được nếu hệ điều hành chuyển tổ hợp phím tới ứng dụng. Đối chiếu cùng tâm bánh sau trước và sau khi chạy.
4. **Đỗ xe** · [Xếp hai hộp](DEMO_HAI_HOP.md), quét lại, chọn ô hoặc kéo xe xanh và xoay nút tròn. Bấm **Lập đường**.
5. **Chạy** · Xem đúng quỹ đạo, hướng đầu xe và số lần đổi chiều trước khi bật ESC. Khi ở cạnh xe và đã sẵn sàng, chọn **Đi bám đường** để chạy ngay. **DỪNG** xuất hiện khi đang chạy. Kết thúc lượt, chọn **Đích mới** để chuẩn bị lượt sau.

Nền lưới có thể bao gồm phần C1 chưa quan sát được. Phần mềm luôn chặn vùng chưa biết khi lập đường.

**Bằng chứng chạy xe.** Mỗi lượt chạy thật từ FSD 2D hoặc FSD 3D ghi một tệp vào `runs/thu_xe/`. Tệp ghi đường truyền, firmware, kiểu đỗ, tư thế cuối theo C1 và xác nhận DISARM. Phần định vị ghi từng vòng quét, gồm tỷ lệ tia khớp, độ mơ hồ và kết quả kiểm chéo. Nếu xe dừng sớm, giữ nguyên bố trí để đọc lý do từ lượt đó. Vị trí và khoảng hở đo bên ngoài xe giúp đối chiếu kết quả C1.

**Ga tự động.** Kéo xe đích trong FSD 2D hoặc FSD 3D, chọn **Lập đường**, kiểm tra quỹ đạo rồi bấm **Đi bám đường**. Hai tab dùng chung một đích. Không cần chọn chế độ tải. Đặt đích và tính đường không phát ga.

| Giai đoạn | Tiến | Lùi |
|---|---:|---:|
| Khởi hành khi đủ khoảng dừng | 52 → tối đa 60% | 60 → tối đa 70% |
| Bám đường thông thường | ≤52% | ≤52% |
| Bù lực khi lăn chậm trên cung | ≤60% | ≤66% |

Khi lùi vào ô gần vuông góc, FSD ưu tiên cung trả lái dần nếu đủ chỗ. Trên cung phù hợp, bộ bám tự điều chỉnh góc theo tốc độ C1 và giảm tải trước vùng giảm ga. Nhật ký có trường `reverse_corner_reserve_m` dương khi dùng chế độ này. Nếu xe đã lăn rồi dừng vì không tiến gần đích, giữ xe yên. Khi xác nhận được đúng tư thế và bo đã ngắt lái, FSD quét lại rồi tính đường mới một lần tới đích cũ. Xem lại đường trước khi bấm **Đi bám đường**. Không tự phát ga. Khi người dùng dừng, mất kết nối hay có vật cản, cần kiểm tra lại hiện trường. Kiểm thử mô phỏng có lực cản nằm trong `tests/test_reverse_curve_control.py`.

Đây là phần trăm dải ga trực tiếp của bo 1.13. Bù lực trên cung chỉ áp dụng khi C1 xác nhận xe đang lăn đúng chiều, góc lái phù hợp với lệnh và đủ khoảng dừng. Khi tiến, C1 phải xác nhận dịch chuyển dọc từ 2 mm giữa hai vòng. Phần bù giảm khi đã lấy lại đà. Khi lùi, phần bù theo góc tăng dần từ 15° đến 21°, giảm khi xe đạt tốc độ yêu cầu hoặc gần vùng hãm. Cả hai tab FSD dùng chung chế độ này. Lúc khởi hành tăng 2 điểm phần trăm mỗi vòng C1 đủ điều kiện. Một số chặng lùi thẳng có thể tăng 4 điểm khi bo xác nhận ga trước và xe vẫn đứng yên. Lệnh bù hết hạn sau tối đa 100 ms. Xe dừng nếu không tiến triển trong 1 giây, không tự thử lại. Sau khi vào vùng dừng cuối, hệ thống giữ ga 0 và chấm sai số khi xe đứng yên.

**Đã thử trên sàn ngày 16/12/2026.** Ba lượt đích đặt tay sau khi sửa chốt dừng đạt dung sai, lần lượt tiến, lùi, tiến. Sai số vị trí theo C1 là 1,85 cm, 1,55 cm và 1,70 cm. Các lượt này dưới 30 cm, một chặng mỗi lượt. Chưa kiểm chứng bài nhiều lần đổi chiều trên sàn bằng bản này.

Kiểm lại luồng giao diện trên cổng nối tiếp giả 1.13 và C1 mô phỏng: cả hai bài 50 cm và ba bài đỗ đều kết thúc với bo xác nhận DISARM. [Kết quả kiểm khởi động và bám đường](measurements/khoi_dong_fsd_20261214.json).

Đã chạy 141 bài kiểm thử riêng biệt và lập hai quỹ đạo 50 cm trên bản ghi C1 của xe. [Kết quả kiểm phần mềm](measurements/thu_xe_pin_moi_20261213.json)
