# Chạy thử sau khi thay pin

**Mở [thu_xe.cmd](../thu_xe.cmd) trên laptop.** Ứng dụng mở Lái tay ở mức 60% dải điều khiển và kết nối một lần tới Pi đã lưu. Khi chưa lưu địa chỉ, app dùng 192.168.1.64. Nếu Pi đổi IP, mở Kết nối xe, nhập địa chỉ mới và bấm Kết nối.

1. **Trên gá.** Giữ ESC tắt, lắp và cố định pin LiPo 2S đã sạc, đúng cực và đúng giắc T. Giữ bốn bánh rời sàn. Bật Pi và ESP32 rồi mở app. Khi thấy **Đã kết nối · tắt lái**, bật ESC và chờ nó sẵn sàng ở trung tính. Nếu ESC lại nhấp nháy và motor im như lần trước, tắt ESC và dừng lượt ở đây.
2. **Thử tiến và lùi.** Bấm **Bật lái**, giữ ngắn **Space** cho bánh quay tiến, nhả và chờ bánh dừng. Giữ ngắn **W** để thử lùi rồi nhả. Bấm **DỪNG**. Kiểm tra hướng và trạng thái dừng ngay trên xe.
3. **Trên sàn.** Tắt ESC trước khi hạ xe. Dọn ít nhất 1 m theo chiều thử, kể cả vật thấp dưới mặt quét 16 cm của C1. Mở **FSD 2D**, giữ thân xe đứng yên tới khi có bản đồ. Chọn **Lập đường tiến 50 cm**. Xem chiều đi, bật ESC ở trung tính, rồi bấm **Đi bám đường** và xác nhận. Đứng cạnh công tắc ESC. Sau khi xe dừng, chờ bản đồ mới rồi dùng **Lập đường lùi 50 cm** cho lượt riêng.
4. **Đỗ vào ô.** Sau khi đã kiểm tiến, lùi, góc lái và quãng trôi, vào FSD, kéo xe đích vào ô trống và xoay đúng hướng. Bấm **Lập đường**, xem quỹ đạo rồi **Đi bám đường**.

Ứng dụng ghi mỗi lượt FSD đã bắt đầu vào `runs/thu_xe/`, gồm đích, chiều đầu, kết quả, lý do dừng, ACK tắt lái và sai số ước lượng từ C1 trong khoảng có phản hồi TRACK. Khi đang chạy, nút **Dừng** nằm trong tab FSD. Nếu xe đứng yên và C1 báo thiếu tiến triển, kết thúc lượt và xem lý do trong log.

**Giới hạn của lượt thử.** Tiến thẳng được bù tối đa 60% khi khởi hành. Riêng bài lùi thẳng 50 cm trong chế độ thử được bù tối đa 52%, theo từng mẫu C1 mới. Hai số là tỷ lệ dải điều khiển ESC. Phần mềm đã qua kiểm ngoại tuyến. Pin mới, phản ứng của ESC, lực khởi hành và quãng dừng trên sàn cần xác nhận tại xe.

Đã chạy 141 bài kiểm thử riêng biệt và lập hai quỹ đạo 50 cm trên bản ghi C1 của xe. [Kết quả kiểm phần mềm](measurements/thu_xe_pin_moi_20261213.json)
