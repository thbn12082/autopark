# Trung tính khi ESC bật · 12/12/2026

**Đính chính sau khi có ảnh ESC thực:** nhãn MODE trên chiếc này xếp F/B – F/B/R – F/R, khác thứ tự F/B/R – F/B – F/R trong tài liệu Hobbywing đã tham chiếu. Chưa xác minh đúng thương hiệu/biến thể, nên phần so sánh LED bên dưới chỉ là đối chiếu với tài liệu đó, **không chứng minh đèn đỏ sáng liên tục trên chiếc này là lỗi hoặc đang nhận ga tối đa**. Nhãn BATT thực vẫn xác nhận cặp trái là LiPo; vị trí người dùng báo đã cắm phù hợp. Không kết luận hàng giả, không yêu cầu đổi dây khi chưa có bằng chứng.

**Cập nhật sau phép đo:** người dùng đã xác nhận ESC tắt và đấu đúng bản thiết kế, không thêm linh kiện. Giữ nguyên dây; chưa có bằng chứng đấu sai. Mode/Batt là các jumper/chọn chế độ có sẵn trên ESC, không phải linh kiện yêu cầu lắp thêm. Các mô tả ESC bật bên dưới là trạng thái trong phép đo đã lưu.

**Xác nhận thêm:** người dùng nhìn thấy chân kim loại trần và cho biết đã vứt miếng chụp jumper. Manual WP-1060 xác định MODE để trống là F/R, không tự coi đó là lỗi. BATT chỉ có hai cấu hình LiPo/NiMH với miếng chụp; trạng thái để trống không được tài liệu quy định. Cần thay mũ jumper đúng cỡ và chọn theo pin thực, không đoán vị trí từ sơ đồ pin dự kiến. Chưa khẳng định đây là nguyên nhân motor không quay.

**Đã ghi 4 s trung tính trên cùng phiên USB trước/sau bật ESC, không phát ga. Phía GPIO4/MT6701 đạt chất lượng dữ liệu trong cửa sổ đo; trạng thái nhận trung tính của ESC chưa chốt vì người dùng báo bíp dài và đèn đỏ sáng liên tục.**

Người dùng xác nhận ESC bật, bánh kê cao và người ở cạnh. Worker đang giữ cổng từ khi ESC tắt được kiểm còn sống, chưa hết hạn, đúng boot ID; sau đó mới nhận xác nhận nguồn bật. Không mở lại cổng, không nạp/reset hoặc ARM. Chờ trung tính thêm 3,5 s rồi ghi 4 s.

## Số đo thực

| Mục | ESC tắt, hai cửa sổ nền 1 s | ESC bật, cửa sổ 4 s |
|---|---|---|
| Boot ID | 3751248472 | **3751248472**, không đổi |
| RAW / CONTROL / EDGE | Mỗi lượt 1000 / 100 / 100 | **4000 / 400 / 400**, tất cả hợp lệ |
| GPIO4 HIGH, µs | 1494–1498 và 1495–1498 | **1495–1498**, trung vị 1497 |
| Chu kỳ, µs | 19998–20001 | **19998–20002**, trung vị 20000 |
| Yêu cầu PWM / effort | 1500 µs / 0‰ | **1500 µs / 0‰**, toàn bộ |
| Trạng thái bo | DISARMED | **400/400 DISARMED** |
| Tốc độ | Mỗi lượt 100/100 mẫu bằng 0 | **399 mẫu 0 mm/s, 1 mẫu −1 mm/s** |
| Lỗi mới trong từng cửa sổ | 0 | **0** |
| Mất bản ghi / overflow / guard | 0 | **0** |
| Replay mean→speed, CRC/sequence/footer | Đạt | **Đạt** |

Không chứng minh mức điện áp hoặc dây từ GPIO4 tới giắc ESC bằng phép đo ISR tại pad. Đây cũng không phải kiểm motor đang quay hoặc khả năng chịu tải nguồn.

## Giữ rõ bất thường ngoài cửa sổ

Giữa cuối cửa sổ nền và đầu lượt nguồn bật, counter `glitches` tăng **0→65**, góc trung bình đổi khoảng **−154,22°**. Counter không tăng thêm trong 4 s đo; tổng lỗi lúc đo là 66 gồm 65 jump và 1 timing có trước.

Khoảng chuyển tiếp không được ghi RAW. Người dùng đã xác nhận **có xoay bánh hoặc chạm nam châm** trong khoảng này. Vì vậy không lấy 65 lần jump, thay đổi góc hoặc khác biệt SD để kết luận nhiễu do bật ESC. Vẫn giữ toàn bộ counter và giá trị góc trong audit, không xóa hoặc ép tốc độ về 0.

## Chỉ báo ESC chưa khớp

Người dùng báo: **“bíp dài, đèn đỏ sáng liên tục”**. Theo [manual Hobbywing HW-SMA304DUL01](https://www.hobbywing.com/en/uploads/file/20240315/e8525a6a27f4e1dcbe3af554c06deac0.pdf), bíp dài là chỉ báo hoàn tất tự kiểm; LED đỏ tắt trong vùng trung tính, nháy ở đầu vào một phần và sáng liên tục ở mức tối đa tiến/phanh/lùi. Bản manual/trích xuất đã được lưu từ lượt trước; không suy đèn sáng là lỗi thấp áp vì hướng dẫn mô tả bảo vệ bằng đèn nháy.

Hai quan sát hiện tại cần đối chiếu với chiếc ESC thực: đúng LED nào, đúng model/biến thể nào, và ESC thực sự nhận tín hiệu thế nào tại giắc. **Không kết luận đang có ga tối đa, motor hỏng hoặc ESC hỏng chỉ từ đèn báo**, và không tăng ga để thử đoán. GitHub đã xác nhận model dự kiến và sơ đồ; không có ảnh xác nhận Mode/Batt thực tế trong các hồ sơ đã đọc.

Bước cần người dùng: tắt ESC, gửi ảnh cận rõ mặt trên/nhãn, vị trí LED và hai cụm Mode/Batt của chiếc ESC. Xác định đúng thiết bị/chỉ báo trước khi chọn phép đo đường tín hiệu/nguồn tiếp theo. Chưa thực hiện phép đo ở giắc ESC hoặc điện áp pin.

## Kết thúc và bằng chứng

- Firmware trên xe vẫn là bản chỉ đo `844a9441500977090eb7408b0cd374f2762a0f445f1b33ee5618bb703e330b9f`; không có đường ga.
- Worker **2407 đã hoàn tất**, cổng đã nhả; không tái dùng `power_on.json` hoặc giả định phiên cũ còn giữ USB. Không còn lượt đo hoặc thử ga chờ chạy.
- **ESC vẫn BẬT theo xác nhận gần nhất**; yêu cầu tắt cho bước kiểm tiếp chưa phải xác nhận đã tắt.
- Pi `throttled=0x0`, khoảng 41,8°C lúc kết thúc; không thay phép đo nguồn động lực.
- Bằng chứng gốc: `runs/diagnostic_recorder_20261212/neutral_power_watch/powered_snapshot/`.
- Đối chiếu độc lập trên laptop: `powered_audit.json`, kết quả khớp phân tích trên Pi; trạng thái chốt tại `powered_completion.json` cùng thư mục cha.
- SHA dump nguồn bật: `ad856206147462085539762448c285b3e9deb1bb6e12a196ea111d11c6600ff5`.
- Không đổi hiệu chuẩn/readiness, chưa commit/push.
