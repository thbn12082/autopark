# Chốt cách chẩn đoán ESC và MT6701 · 12/12/2026

**Cập nhật sau triển khai:** đã làm và kiểm ngoại tuyến [bộ ghi trung tính](BO_GHI_CHAN_DOAN_20261212.md); chưa nạp lên xe. Các đoạn “chưa triển khai” bên dưới mô tả thời điểm chốt phương án, trước lượt triển khai này. Bản mới chỉ phục vụ kiểm tĩnh; không có đường thử motor.

**Dừng quét ga và đổi dấu theo suy đoán. Phương án được chốt là đo riêng đường điều khiển ESC và đường đo MT6701, rồi đối chiếu với chuyển động thật. Chưa xác định được linh kiện gây lỗi, chưa sửa xong phần cứng.**

Lượt này đã đọc đủ ba báo cáo độc lập, kiểm mã nguồn và tính lại 358 mẫu của lượt gần nhất. Chỉ làm ngoại tuyến: không SSH/Pi/serial, không ARM, không nạp, không thay cấu hình hoặc readiness. ESC vẫn được ghi nhận **BẬT** theo xác nhận cuối, không có thử motor mới được lên lịch. Trạng thái cuối của lượt cũ là STOP/DISARM và đã nhả serial; đây không phải phép đo trạng thái xe hiện tại.

## 1. Điều đã biết và điều chưa biết

| Bằng chứng | Kết luận được phép rút ra |
|---|---|
| 194 mẫu trong bài yêu cầu 1500→1545 µs đều 0 mm/s; không lỗi truyền thông | Lệnh tới được phần mềm bo; **chưa chứng minh có PWM tương ứng ở giắc ESC hoặc bánh thực sự quay**. |
| 151 mẫu pha dừng, −3…+37 mm/s | Có biến động số đo. Không đủ để gọi là quay ngược, hỏng chip, hoặc sai chiều ESC. |
| Đỉnh ở 371303 ms; pha dừng bắt đầu 371203 ms; ref/effort lần đầu cùng bằng 0 ở 371243 ms | Đỉnh cách nhãn pha 100 ms, nhưng cách mốc ref/effort=0 chỉ 60 ms. Cả hai đều không phải phép đo PWM vật lý. |
| `SpeedEstimatorConfig.window_samples=5`, nhịp điều khiển 10 ms; góc trung bình 10 mẫu ở 1 kHz | Cửa sổ tốc độ 50 ms, toàn chuỗi dùng dữ liệu trải trên khoảng 59 ms; độ trễ nhóm danh định 29,5 ms. Chưa cộng lịch tác vụ và telemetry. Không thể lấy lọc làm lời giải cho chuyển động đều đủ lớn bị giấu suốt 3,9 s. |
| Hiệu chuẩn độc lập trước đây: lùi 0,99415 m, tiến 1,00305 m cho mốc 1 m | Giữ MT direction +1 và 220980 µm/vòng. Không bắt đo lại 1 m hoặc góc lái để chữa lỗi đang xét. |
| Bỏ quạt làm nhiễu giảm rõ; sau đó đứng yên 3000 mẫu đều 0 | Có tác nhân liên quan quạt; góc gá thay đổi giữa hai lượt và không có lượt ON kiểm ngược nên chưa xác định duy nhất cơ chế. Không yêu cầu lấy lại quạt. |

Bản threshold bỏ bù vùng chết 100‰ của cấu hình thường. Bài gần nhất chỉ yêu cầu lệch trung tính tối đa 45 µs (90‰). **Không có số đo nào chứng minh mức này đủ khởi động ESC hiện tại.** Vì vậy, không quay cũng chưa chứng minh motor hỏng. Giá trị 1400/1600 µs trong chương trình mẫu cũ không phải bằng chứng thử thành công trên xe này.

Một mẫu ở 371223 ms đã báo DISARMED nhưng ref còn 15 mm/s và effort còn 30‰: mã hiện tại hạ tham chiếu theo dốc khi disarm, chỉ fault mới ép tham chiếu về 0 ngay. Đây là hành vi có trong mã, không phải bằng chứng lỗi cảm biến. Phải xác định thời điểm trung tính bằng cạnh PWM; không dùng riêng nhãn DISARMED/pha dừng. Lượt này không thay đổi hành vi STOP.

## 2. Thứ tự thực hiện đã chốt

### A. Chuẩn bị bộ ghi ngoại tuyến; chỉ nạp khi ESC được xác nhận tắt

**Đây là đặc tả cần triển khai, chưa có bộ ghi mới trên xe.** Dùng cùng đồng hồ thiết bị để ghi:

- Hai byte góc MT trước lọc, kết quả giải mã, góc sau trung bình, thời điểm mẫu và thời điểm đọc, tổng đếm có dấu, tốc độ, validity.
- Lỗi I²C/FFFF, bước nhảy, sai nhịp, khoảng trống, tràn bộ đệm; các lần output guard ép trung tính và reset.
- PWM yêu cầu và cạnh PWM đo tại GPIO4. Có thể khảo sát input interrupt trên chính chân LEDC với Arduino 2.0.17, không yêu cầu nối thêm GPIO41/42. **Chưa kiểm trên bo**; không đổi chân sang INPUT, không ngắt LEDC, ISR chỉ lưu cạnh/thời điểm, không in serial. `ledcRead` không thay thế đo cạnh.
- Dấu bánh và dấu phần quay mang nam châm, bằng video nhìn rõ hoặc quan sát trực tiếp. Quan sát trực tiếp xác nhận quay/chiều; không đủ xác định độ trễ vài chục ms.

Bộ ghi phải có giới hạn dung lượng, báo tràn/mất mẫu và không làm đổi nhịp điều khiển. Nghiệp vụ/phiên kết nối ở `application`; xử lý số và đánh giá ở lớp thuần; I/O ở adapter. Phát lại dữ liệu bằng đúng thuật toán để tìm tầng đầu tiên sai; không chỉnh dấu/ép số 0 theo lệnh ga.

### B. Một lần kiểm tĩnh, ESC tắt

Gom việc cơ khí và điện vào một lần: ghi đúng model/mode/jumper của ESC, xem dây signal–GND và đầu motor, đánh dấu bánh cùng phần quay mang nam châm. Không thay mode hoặc nối dây khi đang cấp nguồn.

Quay tay chậm bánh có nam châm một vòng theo mỗi chiều, dừng ở vài vị trí và đối chiếu góc thô với dấu cơ khí. **Không đo lại hệ số quãng đường**. Tiêu chí là dấu bánh và nam châm đi cùng nhau, góc nối vòng đúng chiều và trở lại gần góc đầu, không có nhảy/đóng băng/lỗi thu nhận ngoài nhiễu đứng yên đã đo. Nếu không quan sát rõ hoặc bộ ghi thiếu mẫu thì không coi đạt.

Đồng thời xác nhận PWM trung tính tại pad: chu kỳ danh định 20 ms, độ rộng khoảng 1500 µs, sai số phải giải thích được bằng lượng tử LEDC khoảng 1,22 µs và sai số phép đo đã kiểm. Không có khoảng mất xung. Đo tại pad không chứng nhận biên độ hoặc dây tới ESC; nếu pad đúng mà ESC không nhận thì cần đo tại giắc ESC bằng thiết bị phù hợp.

### C. Chỉ xét thử có motor khi B đạt và ESC sẵn sàng thật

Với đúng QuicRun 1060 theo tài liệu nhà sản xuất: neutral phải có trước khi bật ESC; chờ khoảng 3 giây và dấu hiệu hoàn tất tự kiểm. `ARMED` của ESP32 không thay xác nhận này. F/B/R có trình tự phanh–trung tính–lùi; F/R đảo trực tiếp. Gate đổi chiều trong firmware không tự thay thế trình tự của ESC. Chọn cách điều khiển phù hợp mode đã xác nhận; không đổi mode tùy tiện.

Nếu có dấu hiệu bảo vệ, kiểm pin và điện áp ngay đầu ESC theo loại pin thực tế. Pi `throttled=0x0` không đo nguồn ESC; đồng hồ chậm cũng không loại được sụt áp ngắn.

Chỉ sau các bước trên mới thiết kế **một lượt ghi đồng bộ có mục tiêu rõ**: PWM, góc thô, tốc độ, dấu bánh/nam châm và trạng thái ESC. Giữ toàn bộ chốt hiện có (tốc độ 0,15 m/s, sai chiều, validity, TTL, STOP/DISARM), không tăng trần hoặc thời gian để cứu kết quả. Nếu vẫn không quay thì chuyển sang kiểm đường công suất, không lặp quét 5 µs. **Lượt này không tạo lệnh chạy hoặc lịch thử mới.**

## 3. Kết quả nào thì sửa chỗ đó

| Kết quả phân biệt | Cách xử lý |
|---|---|
| Xung sai/mất ngay tại GPIO4 | Sửa khởi tạo LEDC, kênh/timer hoặc tranh chấp output guard theo trace; bổ sung kiểm kết quả khởi tạo. |
| GPIO4 đúng, tín hiệu tại giắc ESC sai | Sửa dây, đầu nối, GND hoặc mức tín hiệu; không sửa MT6701. |
| ESC chưa ready hoặc nguồn sụt/bảo vệ | Sửa trình tự neutral/arming, cấu hình đúng mode/pin, nguồn hoặc tiếp xúc theo số đo. |
| Motor quay nhưng bánh không quay, hoặc bánh quay mà nam châm không đi cùng | Sửa truyền động hoặc liên kết gá/nam châm. |
| Nam châm quay đúng nhưng góc thô đứng/nhảy/méo | Kiểm kiểu từ hóa, tâm/khe, nguồn cảm biến và I²C. Đối chiếu byte đọc trực tiếp với dữ liệu được công bố trước khi kết luận hỏng chip. |
| Góc thô đúng nhưng tốc độ tính sai | Phát lại trên máy, sửa tầng đầu tiên sai: giải mã, nối vòng, timestamp, reset cửa sổ hoặc estimator; giữ dấu hiệu chuẩn. |
| Bánh và nam châm đứng thật nhưng góc thô biến đổi | Điều tra chuyển động tương đối của gá hoặc nhiễu điện/từ; không dùng giá trị tuyệt đối hay ép tốc độ về 0 để che. |
| Bánh đứng, góc thô đứng, PWM ở ESC đúng | Chưa phân biệt được dưới ngưỡng, ESC công suất, motor hay kẹt cơ khí. Cần đối chứng nguồn/đầu ra motor và truyền động; không tự kết luận chỉ cần tăng ga. |

MT6701 yêu cầu nguồn từ hai cực theo **đường kính**; datasheet nêu nam châm khuyến nghị Ø6×2,5 mm, khe 0,5–2 mm. Chưa biết chính xác nam châm đang gắn nên không kết luận loại 15×2 mm là thủ phạm. Hiệu chuẩn trước đây cũng không chứng nhận gá hiện tại không trượt khi motor chạy.

**Điều kiện đóng lỗi:** xác nhận quay và chiều bằng quan sát độc lập; raw khớp cơ khí, tốc độ khớp phát lại, xung/nguồn/ESC đáp ứng đúng và hậu kiểm STOP không còn biến động chưa giải thích. `ok=true`, build/upload thành công hoặc đứng yên bằng 0 không đủ nghiệm thu motor. Mức ga bò và khả năng chạy dưới tải chỉ chốt sau khi đường điều khiển và đường đo được xác nhận.

## 4. Trạng thái và bằng chứng giữ lại

- Firmware trên xe theo lần nạp cuối: ứng viên 1.6 ESC +1, SHA `c7e3bd7b7ed727a92e1c7d38944d3bbfd087e4a5278d93be950d002404baa8aa`; nguồn mặc định vẫn ESC −1. Không promote ứng viên hoặc đảo MT để khớp lệnh.
- Ba báo cáo: `runs/mt6701_diagnostic_strategy_20261212/reviews/{esc_chain,encoder,diagnostic_design}_result.txt`. Đã đọc và tổng hợp; bổ sung N=5 từ mã nguồn mà báo cáo agent chưa có.
- Đối chiếu tính lại: `runs/mt6701_diagnostic_strategy_20261212/synthesis_audit.json`; dữ liệu gốc: `runs/esc_direction_positive_20261212/motor_test_01/events.jsonl`.
- Giữ nguyên mọi lượt thất bại, gồm hai mẫu 169/178 mm/s sau STOP trong đối chứng cũ; lượt mới không xóa được bằng chứng đó.
- [Manual Hobbywing HW-SMA304DUL01](https://www.hobbywing.com/en/uploads/file/20240315/e8525a6a27f4e1dcbe3af554c06deac0.pdf), bản PDF và trích xuất đã lưu trong `runs/mt6701_diagnostic_strategy_20261212/sources/`; MT6701 Rev.1.8 mục 6 ở `sources/mt6701_magnet_page9.txt` cùng thư mục.
- Không thay firmware, cấu hình, readiness; chưa commit/push. Việc chuẩn bị bộ ghi và kiểm thử ngoại tuyến làm được không cần xe; nạp/kiểm cơ khí cần xác nhận ESC tắt mới. Phần tại giắc ESC/nguồn không thể được chứng nhận chỉ bằng phần mềm.
