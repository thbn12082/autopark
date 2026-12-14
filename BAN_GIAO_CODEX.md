# AutoPark · 13/12/2026

Bản hiện hành dùng C1 cho bản đồ, định vị, vận tốc dọc và kiểm vật cản cả hai chiều. ESP32-S3 chạy firmware 1.13 đã xác minh bằng đọc lại, đo BNO085 qua SPI và nhận ga/lái trực tiếp. Bốn camera dùng cho quan sát và BEV. Chín byte cự ly cũ để trống trong giao thức v1 để giữ khả năng đọc bản ghi trước đây.

- [DV-1 tĩnh](docs/NGHIEM_THU_XE_THAT.md) đạt hai lượt sáu mốc từ bản ghi có thước và ngoại tham camera sau đã đo. Không yêu cầu đẩy lại hay hiệu chuẩn thêm khi giữ nguyên gá.
- [Kiểm tích hợp](docs/measurements/c1_only_20261213.json) khi ESC tắt. Không ARM, không điều khiển động cơ. Bản sao và dữ liệu cục bộ ở `runs/c1_only_20261213/`.
- [Bài 50 cm](docs/FSD_C1_50CM.md) đã thử ba lượt trên sàn, [48%](docs/measurements/floor50_01_20261213.json) và [52%](docs/measurements/floor50_02_20261213.json). Xe chưa tiến. Cả ba lượt đều kết thúc DISARMED.
- [Bản khởi hành mới](docs/measurements/launch60_c1_20261213.json) chỉ tăng trần khi xuất phát tiến thẳng lên 60%, trần bám vẫn 52%. [Lượt ba](docs/measurements/floor50_03_20261213.json) đã ghi nhận ga 60% trên bo nhưng xe vẫn chưa tiến, không có lệnh bị từ chối mới. Mỗi lượt cần xác nhận trực tiếp của người giám sát và kiểm lại đường trống từ cản trước, kể cả vật thấp.
- FSD 2D và 3D dùng chung phiên C1 trực tiếp. Ctrl+F5 chỉ lập đường. Trang Đỗ xe chỉ mô phỏng.

**Cập nhật sau lượt thử trên gá** · [Lượt 60% trước khi sửa](docs/measurements/bench60_01_20261213.json) không quay. Đã nạp và đọc lại [bản 1.13 tăng ga như 1.7](docs/measurements/pwm_ramp_113_20261213.json), kiểm HELLO và trung tính khi ESC tắt. Trường dốc tăng phải là 3000‰/s. [Đã thử 60% trên gá sau sửa](docs/measurements/bench60_02_20261213.json). ESP32 đạt mức đặt nhanh hơn, bánh đứng yên và motor im lặng. Đã STOP, DISARMED và xác nhận ga 0. Sau đó người vận hành đã tắt ESC và rút giắc pin cho phép đo dưới đây.

**Lái tay và tín hiệu ESC** · Tab Lái tay đã nhận Bật lái và Space. Log USB có 96 phản hồi khớp lệnh ga dương, cuối phiên DISARMED, ga 0. [Đo GPIO4](docs/measurements/gpio4_pad_113_20261213.json) khi pin ESC đã rút, dùng bản đo tạm 1.113 dựa trên 1.13. Trong 248 chu kỳ liên tiếp ở 50 Hz, xung trung tính là 1.499 µs, mức 60% đạt 1.575 µs trong 10 chu kỳ rồi về 1.499 µs. Đã khôi phục 1.13, so khớp toàn bộ 1.114.112 byte đã sao lưu, kiểm 155 mẫu DISARMED. Chưa đo tại giắc ESC, điện áp pin dưới tải hoặc xác nhận motor quay. Không dùng trạng thái DISARMED để suy ra công tắc nguồn. Giữ log ở `runs/c1_only_20261213/pad_113/`.

**Khởi động ESC sau khôi phục** · Sau khi bật ESC, người vận hành báo “không bíp, đèn esc nhấp nháy”. Chưa xác nhận ESC nhận trung tính. Không có lệnh ga trong lượt kiểm khởi động này. Ưu tiên kiểm đường tín hiệu GPIO4 và GND chung tại giắc ESC khi đã ngắt nguồn. Chưa xác định chính xác biến thể ESC, nhịp nháy hoặc điện áp pin. Đã đề nghị tắt ESC và rút pin, chưa có xác nhận.

**Bộ thử tiến và lùi ngoại tuyến** · [Báo cáo và quỹ đạo](docs/BAO_CAO_THU_NGHIEM_NGOAI_TUYEN.md). Hai bản ghi C1, bảy ca hoàn tất và ba đích từ chối đúng. Khởi hành lùi từ trạng thái đứng yên, cua lùi trái/phải và tái khởi hành sau đổi chiều đã đạt trong mô hình ma sát dùng cổng giả. Khi pin mới về, đo quãng trôi trên sàn và kiểm chiều lùi thực tế.

**Chuẩn bị pin mới** · [Quy trình tại xe](docs/THU_XE_SAU_KHI_THAY_PIN.md). Chế độ thu_xe mở Lái tay ở 60% và yêu cầu kết nối Pi. Bài lùi thẳng 50 cm được bù theo C1 tối đa 52% ở chế độ này. Các ca khởi hành lùi lên 60% chỉ thuộc mô phỏng. Chờ xác nhận motor quay bằng pin mới và quãng dừng trên sàn.
