# MT6701: điều tra số đo âm và nhảy sau STOP · 11/12/2026

**Chưa xử lý dứt điểm nguồn nhiễu.** Đã xác nhận dao động nhỏ có ngay trong góc thô; chưa thấy lỗi tính dấu/nối vòng hoặc bằng chứng đổi cách đọc I²C sẽ chữa được. Cú nhảy lớn sau STOP của lượt chạy motor cũ chưa được tái hiện với ESC tắt. Không kết luận cảm biến hỏng, bánh thực sự quay ngược, hay nguồn yếu từ dữ liệu hiện có.

![Đối chứng góc thô, hai cách đọc và số đo sau STOP](images/diagnostics/mt6701_noise_20261211.png)

## Đã đo gì?

Người dùng xác nhận **ESC tắt** trước lượt này. Không ARM, không gửi lệnh chuyển động. Firmware chẩn đoán chỉ mở GPIO8/9 đọc MT6701; không cấu hình chân ESC/servo hoặc phát PWM.

| Phép kiểm | Kết quả thực đo |
|---|---|
| Firmware 1.6 ban đầu, 20 s / 50 Hz | 999 mẫu; −11…+10 mm/s, 112 mẫu vượt ±5 mm/s |
| Chẩn đoán 24 s | 2.400 lượt × 3 lần đọc = 7.200 lần đọc góc; đủ số thứ tự, không bỏ dòng |
| Hai cách đọc | Burst 2 byte A → đọc riêng 0x03/0x04 B → burst C đối chứng |
| Đối chứng tốc độ bus | 400 → 100 → 400 → 100 kHz; mỗi pha 600 lượt |
| Góc thô hợp lệ toàn lượt | 9.091…9.175 count, biên độ khoảng 1,85°; không phải phép đo trực tiếp góc bánh bằng dụng cụ độc lập |
| Phát lại cùng bộ tính vận tốc | Cả hai cách đọc đều còn khoảng −11…+11 mm/s; giảm bus không cho cải thiện rõ |
| Lỗi I²C | 1/7.200 lần đọc thiếu byte tại pha 100 kHz, mẫu số 1.890/A; giữ nguyên trong hồ sơ |
| Khôi phục firmware, 20 s / 20 Hz | 400 mẫu; −12…+10 mm/s, 68 mẫu vượt ±5 mm/s |
| Kiểm cuối, 10 s / 50 Hz | 499 mẫu; −10…+9 mm/s, 77 mẫu vượt ±5 mm/s |

Ba lượt telemetry đều DISARMED, tham chiếu/effort 0, không fault, không lỗi parser/link hoặc mất số thứ tự. Không dùng việc đường truyền tốt để suy rằng nguồn 3V3 hoặc từ trường tốt. Trong lượt này chưa có quan sát độc lập chứng minh bánh/nam châm hoàn toàn bất động.

## Điều có thể kết luận

- Dấu âm nhỏ xuất hiện khi góc thô giảm giữa hai thời điểm. Phát lại **7.200 lần cập nhật** bằng lõi C++ và Python cho cùng độ hợp lệ, vận tốc và quãng đường. Kiểm tiến/lùi, qua mốc 0/16.383 và lõi firmware đều đạt; chưa thấy lỗi toán học giải thích cú nhảy.
- Cách đọc burst không tạo sai lệch rõ so với đọc riêng trong phép kiểm này. Hình 20 của [datasheet MagnTek MT6701 Rev.1.8](https://www.magntek.com.cn/upload/pdf/202407/MT6701_Rev.1.8.pdf) minh họa đọc riêng; khác hình minh họa chưa đủ chứng minh burst sai.
- Cửa sổ tính vận tốc danh định 50 ms biến dao động góc thành vận tốc dương/âm. Đây giải thích dao động nhỏ đã đo được, **chưa giải thích đầy đủ đỉnh +270 mm/s sau STOP**. Log motor cũ không có góc thô đồng bộ và người dùng không quan sát rõ bánh ở thời điểm đó.
- Nguồn gây góc dao động còn cần phân biệt: rung/lệch hoặc trượt nam châm/gá, từ trường không phù hợp/nhiễu, nguồn hoặc đường dây. Chưa đủ chứng cứ quy lỗi riêng cho một mục. Các bit chất lượng từ trường trong datasheet nằm ở giao tiếp SSI; cấu hình I²C hiện tại không cung cấp số đo này.

## Đã sửa phần nào?

Thêm bộ tổng hợp thuần `autopark/evaluation/stop_observation.py`, ghép vào vòng đời thử ở `autopark/application/motion_bench.py`:

- Lưu riêng min/max có dấu, số lần đổi dấu vượt ±5 mm/s, mẫu ngược chiều lệnh và mẫu vượt ngưỡng trong **toàn bộ đoạn sau STOP**.
- Giữ lỗi đầu tiên, đồng thời ghi cả bất thường xảy ra sau lỗi đó. Đứng yên ở cuối chỉ xác nhận dừng; không xóa bất thường hoặc cho lượt có đảo dấu sau STOP đạt.
- Lượt cũ được phân tích lại vào hồ sơ mới: **52 mẫu sau STOP, 15 mẫu ngược chiều lệnh, 17 lần đổi dấu, 1 mẫu +270 mm/s vượt 150 mm/s**. Đó là số đo, chưa phải xác nhận chuyển động vật lý.

**Đây là sửa phần đánh giá/báo cáo, không phải chữa xong tín hiệu cảm biến.** Không lấy trị tuyệt đối thay tốc độ có dấu, không ép tốc độ về 0 khi DISARMED, không đổi hệ số/chiều, không lọc để che đỉnh cũ. Firmware điều khiển và bộ ước lượng được giữ nguyên.

Kiểm phần sửa: **220 test liên quan đạt**, gồm 8 test mới; 97 test cảm biến/giao thức/bộ tính đã đạt trước phần sửa. Kiến trúc 0 vi phạm. Host C++: 2/2 bài đạt, gồm đối chứng 7.200 cập nhật góc thật. Các lỗi cấu hình trình biên dịch trước khi dùng đúng môi trường MSVC được giữ ở `cpp_failed_attempt*`; không phải test đạt.

## Trạng thái bàn giao và bước còn thiếu

Firmware **1.6 threshold** gốc đã được sao lưu, nạp chẩn đoán tạm rồi khôi phục và xác minh flash. Ảnh khôi phục 317.232 byte, SHA-256 `02c7cd3fbb794b0c0ec115b1ce804277f97e37254975bbda53706e843b46676b`. Bootloader/phân vùng không đổi. Hệ số MT6701 vẫn **220.980 µm/vòng, chiều +1**; chiều ESC −1, các cờ readiness không đổi.

ESC vẫn tắt theo xác nhận gần nhất. Cuối phiên bo DISARMED, tham chiếu/effort 0 nhưng tốc độ đo **còn dao động**; không ghi nhận đã đứng yên đạt chuẩn. Cổng serial đã nhả, Pi `throttled=0x0`. Không lên lịch chạy motor.

Để chốt nguyên nhân cú nhảy lớn cần đối chứng góc thô đồng bộ với quan sát bánh/nam châm lúc motor dừng, hoặc kiểm gá/từ trường/nguồn trực tiếp. Chưa thể nghiệm thu đo ga thấp từ lượt ESC tắt này. Không yêu cầu đo lại mốc 1 m hay góc lái 25,8°.

Hồ sơ đầy đủ: `runs/mt6701_noise_investigation_20261211/`. Log quét cũ và toàn bộ cấu hình/hiệu chuẩn đã bảo vệ giữ nguyên dấu băm. Các sửa của lượt này ở máy, chưa commit/push.
