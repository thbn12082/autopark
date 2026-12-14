# Thử đỗ ngoại tuyến với hai bản ghi LiDAR C1

**Xe mô phỏng vào được cả 7 ô khả thi. Ba đích có thân xe chồng lên vật cản được từ chối trước khi chạy.** Hai bản ghi được dùng để dựng lưới 2 cm. Các ô đỗ là tình huống thử được thêm vào bản đồ bằng hai vật cản chữ nhật. Kích thước xe 294 × 160 mm, chiều dài cơ sở 210 mm, giới hạn góc lái 25,783°.

![Các quỹ đạo tiến và lùi trên bản đồ phòng](measurements/offline_parking_20261213/parking.png)

## Kết quả trên bản đồ phòng

| Bài đỗ | Đi lùi / tổng quãng đường | Đổi chiều | Thời gian di chuyển | Lệch vị trí | Lệch góc |
|---|---:|---:|---:|---:|---:|
| Song song | 63,8 / 74,0 cm | 2 | 7,24 s | 1,09 cm | 1,85° |
| Vuông góc | 22,7 / 107,0 cm | 2 | 10,68 s | 0,91 cm | 0,17° |
| Chéo 45° | 65,8 / 71,0 cm | 1 | 7,46 s | 1,05 cm | 2,18° |
| Ô rộng 21 cm | 0 / 34,2 cm | 0 | 4,54 s | 0,90 cm | 0,20° |
| Lùi thẳng vào ô | 64,2 / 64,2 cm | 0 | 6,44 s | 0,86 cm | 0,80° |
| Ô rộng 14 cm | Từ chối | — | — | — | — |

Trên bản đồ sàn, xe hoàn tất hai ca ô rộng 21 cm và lùi thẳng. Ô rộng 14 cm và đích song song chồng lên vùng bị chặn ở bản đồ sàn. Cùng một đích song song đã được chấp nhận trên bản đồ phòng. Mười yêu cầu này là các tình huống cố định để phát hiện lỗi hồi quy. Tỷ lệ đạt trên các sa bàn khác cần bộ dữ liệu độc lập.

### Cách chấm

Mốc vị trí là tâm trục sau. Bộ chấm so tư thế dừng với đích, tính sai số góc qua mốc ±180°, cộng độ dài các đoạn giữa mẫu và đếm lần đổi dấu tốc độ vượt 5 mm/s. Quãng lùi lấy dấu vận tốc trung bình giữa hai mẫu. Thời gian tính theo đồng hồ mô phỏng. Thời gian lập đường trên laptop được ghi riêng.

Một lượt đạt khi bộ bám hoàn tất, xe đứng yên, sai số trong 5 cm và 5°, bốn góc thân xe nằm trong ô và phép kiểm hình học độc lập ở các mẫu cũng đạt. Các ô chưa quét được coi là chặn theo quy tắc bản đồ hiện hành, với ngoại lệ vùng dưới thân xe lúc bắt đầu. Kiểm hình học lấy mẫu có giới hạn giữa hai mẫu liên tiếp. Đích bị từ chối chỉ đạt kỳ vọng nếu thân xe tại đích thực sự đè lên biên hoặc vật cản. [Bảng CSV](measurements/offline_parking_20261213/results.csv) · [Tư thế đích, biên ô và kết quả từng ca](measurements/offline_parking_20261213/results.json) · [Nguồn bản ghi và SHA-256](../scenarios/recorded_c1/cases.json)

## Kiểm bộ điều khiển tiến và lùi

Một phép thử riêng dùng C1 tổng hợp 10 Hz, giao thức 1.13 và mô hình xe có ma sát lúc khởi hành. Mỗi chiều chạy 50 cm ở năm ngưỡng lực cản giả định. Ở ngưỡng 145‰, bản cũ đứng yên khi lùi. Cùng đích lùi 50 cm, bản mới đi được 48,29 cm và vào dung sai. Bộ điều khiển tăng từng nấc theo mẫu vị trí mới, dừng bù khi bánh bắt đầu lăn. Khi vượt trần 150‰, bộ bám dừng và bo giả trả DISARMED. Ca đổi chiều đòi trung tính tối thiểu 0,20 s và xác nhận xe đã dừng. Các bài cua thử cả hướng trái và phải khi tiến và lùi. [Số liệu trước và sau](measurements/offline_parking_20261213/breakaway.json)

Phép bù khi lùi, cua và khởi hành lại sau đổi chiều được bật trên cổng giả. Trên xe thật, giới hạn khởi hành đã thử là 60% dải bo cho đường toàn tiến thẳng, trần bám 52%. Khi có pin mới, thực hiện lái tay trên gá, tiến 50 cm trên sàn rồi đo chiều lùi, quãng trôi và phản ứng đổi chiều trước khi đưa hệ số mới vào xe.

**156 ca kiểm thử liên quan đã đạt**, gồm thử hết hạn lệnh ga âm, định vị mất mẫu, dừng ở cuối đoạn và xuất gói phiên. [Danh sách test](measurements/offline_parking_20261213/tests.json)

## Xem lại và tái lập

Trong tab **Đỗ xe**, chọn ca mô phỏng rồi lưu phiên sau khi dừng. Gói kết quả chứa `parking_metrics.json`. Với phiên FSD qua C1, chỉ số lấy từ các mẫu quan sát từ TRACK đầu đến TRACK cuối. Quãng trôi sau lệnh cuối cần kiểm riêng khi chạy xe thật.

Từ thư mục dự án, chạy bộ phát lại bằng `.venv\Scripts\python.exe -m autopark.evaluation.parking_rehearsal --out runs/kiem_do_c1_moi` và chọn thư mục đầu ra mới cho mỗi lần chạy. Tệp CSV cho phép so sánh các lượt. JSON liên kết tới chuỗi mẫu thời gian, x, y, hướng (rad) và tốc độ (m/s). Khi bảo vệ, dùng ảnh động ca C1 làm phương án trình diễn nếu xe chưa sẵn sàng. [Kịch bản bảo vệ 3 phút](TRINH_BAY_KIEN_TRUC.md)
