# Encoder quang thay MT6701 trên MN300 (TCRT5000, hai kênh A/B)

**Phương án thử bàn được chọn ngày 05/12/2026, chưa gá và chưa nghiệm thu.** Dùng hai mắt hồng ngoại phản xạ đọc chung một vòng đen/trắng gắn vào bánh sau. Mắt đọc đứng yên so với vỏ cầu, vòng sọc quay cùng bánh. Mục tiêu là đo chiều quay và vận tốc thực, không ước lượng từ tín hiệu ga. Bốn VL53L1X, BNO085 và cách bố trí VL53L1X hai góc đuôi vẫn giữ nguyên.

## 1. Cần mua và chuẩn bị

| Số lượng | Linh kiện / vật liệu | Yêu cầu chọn |
|---:|---|---|
| 2 | Module TCRT5000 phản xạ **cùng loại**, có chân `DO` (digital output) | Module so sánh có chỉnh ngưỡng riêng; ưu tiên loại hoạt động với nguồn **3,3 V** và `DO` tương thích GPIO 3,3 V. Không phải chỉ mua hai linh kiện TCRT5000 thô bốn chân. |
| 1 | Vòng 20 cặp đen/trắng (bản in bên dưới) | Giấy trắng mờ/tem mờ, in đen rõ, không để băng bóng che mặt đọc. Kiểm thực tế: có mực nhìn đen nhưng phản xạ hồng ngoại mạnh. |
| 1 | Đế phẳng mỏng, nhẹ nếu mặt vành xe không phẳng | Tấm nhựa mỏng hoặc chi tiết in 3D phù hợp; vòng phải quay cứng cùng bánh, không cạ lốp/gầm. Không dán các sọc trực tiếp lên mặt lốp cao su mềm. |
| 1 | Giá đỡ có thể chỉnh khe và góc cho 2 module | Nhôm/nhựa cứng, pát chữ L, lỗ dài hoặc kẹp phù hợp vỏ cầu sau; vít, đệm cách điện, dây rút giữ dây. Đo khoảng trống thực tế trước khi làm pát. |
| 1 bộ | Dây tín hiệu + nguồn/GND cho 2 module, thước cặp/thước thẳng, thước đo góc | Có đồng hồ đo điện để xác nhận `DO` trước khi cắm ESP32; logic analyzer hai kênh nếu có để kiểm tra chuỗi A/B. |

Từ khóa mua hàng: **`module TCRT5000 LM393 DO 3.3V có biến trở chỉnh ngưỡng`**, chọn hai module giống nhau. Tên hàng không bảo đảm mức logic: phải kiểm thông số module cụ thể và đo chân `DO`. Không cần nam châm, không mua đĩa từ cho phương án này. Nếu module chỉ chạy 5 V hoặc `DO` lên 5 V, không nối thẳng vào ESP32; cần mạch chuyển mức hoặc chọn module 3,3 V phù hợp hơn. Không dựa vào việc trên bo dùng LM393 để mặc định điện áp `DO` an toàn.

## 2. Mẫu vòng encoder in 1:1

- **[Tải mẫu A4 PDF](hardware/optical-encoder/vong-encoder-20cap-A4.pdf)**.
- [Bản vector SVG](hardware/optical-encoder/vong-encoder-20cap-A4.svg) và [mã sinh bản in](hardware/optical-encoder/generate_templates.py).

Mỗi vòng có đúng **20 chu kỳ quang/vòng**, mỗi chu kỳ gồm một sọc đen và một sọc trắng (40 vùng quang). Mỗi module tạo 40 cạnh mức logic khoảng cách góc 9°; khi lệch pha đúng và giải mã x4 hai kênh tổng cộng 80 cạnh/vòng. Các mẫu sau chỉ là các kích thước ứng viên, không phải số đo mặt vành MN300:

| Đường kính ngoài / trong vòng | Bán kính giữa vùng sọc `R` | Rộng cung mỗi sọc tại `R` |
|---|---:|---:|
| Ø38 / Ø22 mm | 15 mm | 2,36 mm |
| Ø48 / Ø32 mm | 20 mm | 3,14 mm |
| Ø58 / Ø42 mm | 25 mm | 3,93 mm |
| Ø68 / Ø52 mm | 30 mm | 4,71 mm |

Trước khi in, đo đường kính phần mặt **vành phẳng quay cùng bánh**, vùng trung tâm bị che bởi ốc bánh, bậc/gân của vành và khoảng trống khi hệ treo nhún. Giá trị Ø74 mm đang dùng là đường kính **lốp** tạm tính cho quãng đường, không phải đường kính mặt vành phẳng. Chọn vòng lớn nhất có thể đặt trọn trên một mặt cứng phẳng, để mắt đọc có sọc rộng dễ phân biệt hơn. Nếu không mẫu nào vừa, đo rồi sinh lại vòng theo kích thước thật; không thu nhỏ hình tùy ý mà bỏ qua bề rộng sọc và khoảng trống quang học.

In trên A4 ở **Actual size / 100%**; tắt Fit to page. Đo hai vạch của thước in: ngang 100 mm, dọc 20 mm. Nếu sai, chỉnh lại thiết lập in. Cắt theo hai đường tròn, dùng dấu `+` để căn tâm trước khi cắt phần giữa. Không vẽ thêm đường tâm lên dải sọc. Bề rộng dải đọc là 8 mm; lắp sao cho mắt vẫn nằm trong dải khi bánh quay đủ vòng và khi nhún. Không đè băng dính bóng lên sọc.

## 3. Gá cơ khí tại bánh sau

```text
Nhìn cạnh (sơ đồ nguyên lý, không phải kích thước lắp thật)

 vỏ cầu sau không quay ──[pát chỉnh]──┬── [TCRT A] ---> | sọc | bánh quay
                                    └── [TCRT B] ---> | sọc | bánh quay
                                          khe hở quang, mặt phẳng song song
```

Hai mắt đi trên cùng dải sọc nhưng ở hai vị trí theo chiều vòng bánh; **không phải đặt một mắt nhìn bánh trái và mắt còn lại nhìn bánh phải**. Chọn một bánh sau, gá pát vào phần **vỏ cầu sau không quay**, nhún cùng bánh, không buộc pát cứng vào khung thân gây thay đổi khe qua hành trình treo. Hai mắt không cần đúng tâm trục như encoder từ: chúng phải nhìn cùng bán kính đọc, vuông góc với mặt sọc; vòng sọc phải đủ đồng tâm và phẳng để không chạy ra ngoài vùng đọc. Đảm bảo pát, đầu vít, dây và mắt đọc không chạm lốp/vành suốt vòng quay, kể cả khi xe nhún. Chừa khe dây ở cầu nhưng giữ dây xa bánh và trục quay.

Vishay công bố điểm thu mạnh điển hình của linh kiện TCRT5000 ở 2,5 mm; dải 0,2–15 mm trong datasheet là theo tiêu chí dòng quang tương đối và điều kiện phản xạ thử, **không phải cam kết module sẽ phân biệt mực đen/trắng ở 15 mm**. Gá thử khoảng 2,5 mm rồi chỉnh trong vùng khoảng 2,5–4 mm nếu mức đen/trắng vẫn tách rõ trên chính bản in. Căn trước khi siết, thử trên toàn vòng quay. Chỉnh riêng biến trở trên mỗi module cho tín hiệu sạch, không rung ngưỡng. Nếu có cản vật lý hoặc bản in không đủ tương phản, dừng và sửa gá/vật liệu, không cho xe tự chạy. [Datasheet Vishay TCRT5000](https://www.vishay.com/docs/83760/tcrt5000.pdf).

### Hai mắt A/B lệch pha thế nào?

Một cặp đen + trắng dài 18° quanh tâm bánh. Để lệch pha 90° điện, góc cơ khí giữa hai tâm đọc là 4,5° cộng số nguyên chu kỳ 18° (hoặc 13,5° cộng số nguyên chu kỳ 18° để đảo thứ tự pha). Cách viết gọn: **bội số lẻ của 4,5°**. Không nhất thiết gá sát nhau 4,5°, vì thân module có thể vướng.

Ví dụ có thể thử góc 40,5° hoặc 49,5°, chọn theo kích thước bo và khoảng trống. Với `R = 25 mm`, khoảng thẳng từ tâm mắt A đến tâm mắt B lần lượt khoảng 17,3 mm hoặc 20,9 mm (`2R sin(góc/2)`). Đây là vị trí quang học, không phải khoảng giữa hai mép bo. Nếu hai bo vẫn vướng, chọn góc lẻ 4,5° lớn hơn có chỗ gá. Cả hai phải hướng vào mặt sọc và có cùng bán kính `R`.

Kiểm bằng tay khi ESC chưa có nguồn:

1. Tô dấu mốc trên phần quay **ngoài** dải đọc. Quay bánh rất chậm: mỗi kênh lần lượt phải chuyển 0/1 khi đen/trắng đi qua. Tín hiệu phải ổn định cả trên một vùng đen lẫn trắng.
2. Xem cả hai `DO` bằng đồng hồ/LED trạng thái hoặc tốt nhất bằng logic analyzer 3,3 V. Khi quay đều một chiều, chuỗi hợp lệ là `00 → 01 → 11 → 10 → 00` hoặc ngược lại (tùy cực tính và gá); **mỗi bước chỉ một bit đổi**. Khi quay ngược phải đảo thứ tự bước. Nếu hai bit thường cùng đổi, chỉnh vị trí góc/khe/ngưỡng; không chỉ sửa công thức tốc độ để che lỗi.
3. Quay đúng một vòng vật lý: mỗi kênh phải có 20 xung hoàn chỉnh (40 cạnh) và tổng hai kênh 80 cạnh; lặp cả chiều thuận và nghịch. Kiểm lại nhiều vòng và ở các tốc độ tay khác nhau, kể cả gần dừng/đảo chiều, với ánh sáng sa bàn thực tế.

## 4. Đấu dây ESP32-S3 (mapping mới GPIO41/42)

**05/12/2026: đổi chân encoder quang sang GPIO41 và GPIO42**, thay cho phương án GPIO8/9 ban đầu. Trên ESP32-S3-DevKitC-1, hai chân này kề nhau ở header J3, vị trí J3-7 (41) và J3-6 (42). Chúng có chức năng phụ MTDI/MTMS (JTAG), chỉ dùng cho encoder khi không gắn/điều khiển JTAG ngoài ở các chân này. Xem [bảng chân chính thức Espressif](https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32s3/esp32-s3-devkitc-1/user_guide_v1.0.html#header-block). Đối chiếu chữ `41`, `42` in trên bo thật, không đếm theo sơ đồ xoay. Không thay đổi GPIO4/5, GPIO6/7, GPIO10–16, GPIO18, GPIO19/20 (USB), GPIO21 hay GPIO2.

Ngắt pin ESC và tắt nguồn logic trước khi đấu. GPIO8/9 vẫn dành cho MT6701 trong firmware cũ, không dùng cho DO encoder. Không bắt buộc tháo dây MT6701 để tránh xung đột chân nữa; tuy vậy khuyến nghị ngắt nguồn và tháo module MT6701 không dùng để tránh tải/phản hồi nhầm. Firmware chỉ chọn **một nguồn tốc độ** (encoder quang hoặc MT6701), không chạy cả hai. Trước khi cắm DO, xác nhận firmware optical sensor-only đúng mapping 41/42 và hai chân là đầu vào; khi nạp thử, giữ DO ngắt và pin ESC ngắt. Không dùng lại binary optical 1.2 GPIO8/9 đã build trước khi đổi chân.

| Chân trên module mới | Nối vào ESP32-S3 |
|---|---|
| A `VCC`, B `VCC` | Nguồn 3,3 V phù hợp với module (đã xác minh mức, tải nguồn) |
| A `GND`, B `GND` | GND chung ESP32 |
| A `DO` | **GPIO41 (J3-7)** |
| B `DO` | **GPIO42 (J3-6)** |
| `AO` (nếu có) | Không nối vào ESP32 ở phương án này |

Trước khi cắm hai `DO`, cấp nguồn đúng cho module và đo mức cao/thấp khi đổi mặt đen/trắng. GPIO ESP32-S3 phải nhận mức logic 3,3 V an toàn; không nối DO 5 V. Bốn VL53L1X/BNO085 và dây của chúng không phải thay. Kiểm nguồn Pi, camera và ESP32 dưới tải sau khi thêm module; lần thử 05/12 đã từng báo quá dòng USB khi camera chưa cấp riêng, không được dùng nguồn mới gây quá tải.

Firmware mới có môi trường `esp32s3_16mb_optical_sensor_only` (giao thức HELLO v1.2), dành cho **thử chỉ đọc, PWM tắt**; chưa nạp lên bo xe. MT6701 cũ vẫn còn môi trường build riêng để đối chiếu, không tự chuyển đổi khi chưa có phần cứng. Các thông số cấu hình đã đề xuất: `AP_OPTICAL_PIN_A=41`, `AP_OPTICAL_PIN_B=42`, `AP_OPTICAL_EDGES_PER_REV=80`; `AP_OPTICAL_UM_PER_REV=232478` là chu vi bánh tạm tính theo Ø74 mm, chưa hiệu chuẩn; `AP_OPTICAL_DIRECTION=1` chỉ là dấu mặc định. Nếu dùng vòng khác 20 cặp, phải đổi số cạnh thành `4 × số cặp` và nghiệm thu lại, không tự coi tỉ lệ cũ còn đúng. Không bật vòng kín tốc độ hoặc PWM trong lượt này.

## 5. Kiểm và hiệu chuẩn sau khi có encoder

Ở bánh Ø74 mm, chu vi tạm tính 232,48 mm; nếu đúng 80 cạnh/vòng thì một cạnh tương ứng 2,91 mm lăn của bánh. Quãng đường hiệu dụng còn tùy lốp/sàn/tải. Nếu xe chạy 0,10 m/s, lý tưởng có khoảng 34,4 cạnh/s (mỗi cạnh cách ~29 ms); ở 0,03 m/s chỉ còn khoảng 10,3 cạnh/s (mỗi cạnh cách ~97 ms). Do lượng tử hóa, ước lượng ở tốc độ rất thấp/đảo chiều sẽ chậm và nhiễu hơn. Đứng yên và hỏng dây đều có thể không phát cạnh; không coi không phát cạnh là chứng minh encoder khỏe hoặc xe dừng thật. Driver thử chỉ đọc có thể báo tốc độ không hợp lệ lúc đứng yên, chờ đủ cạnh đúng chiều, có cạnh trái quy luật hoặc dữ liệu quá cũ; điều này là chủ ý, không bỏ chốt an toàn để làm đẹp số.

1. Kiểm tín hiệu A/B và số cạnh từng vòng bằng tay như trên; phát hiện đảo chiều phải đúng.
2. Kê bánh khi cần thao tác; để pin ESC ngắt, firmware chỉ đo. Đẩy xe thẳng **bằng tay** tiến/lùi trên sàn có mốc, cùng tải thực tế. Khi đẩy tiến, tốc độ phải dương; khi lùi, âm. Nếu dấu ngược và A/B đã đúng dạng, đổi một lần `AP_OPTICAL_DIRECTION` sau kiểm tra.
3. Đẩy thẳng đoạn đo chuẩn 1 m nhiều lần và đếm tổng cạnh bằng hai kênh độc lập (ví dụ logic analyzer; hiện giao thức chỉ báo tốc độ, chưa có trường raw counts/quãng đường encoder). Công thức tính lại `um_per_rev = (L_mm × 1000 × edges_per_rev) / |số cạnh|`. Với số tạm tính, 1 m khoảng 344 cạnh. Dùng trung bình nhiều lượt có sai lệch nhỏ; ghi cả tiến/lùi. Không dùng số thiết kế 232478 để tự kết luận đã hiệu chuẩn.
4. Một encoder ở bánh sau đo tốc độ **bánh đó**, chưa phải chính xác vận tốc điểm giữa cầu sau khi rẽ (vi sai/quỹ đạo hai bánh khác nhau). Cần đối chiếu với LiDAR và phép đo độc lập, kiểm vùng góc lái, hệ số trượt và ngưỡng phản hồi thật; không bỏ qua sự khác biệt này.
5. Chỉ sau khi có bằng chứng đầy đủ về gá, pha, dấu, tỉ lệ, phản hồi mới/đứt dây, vướng pát, nguồn, dừng an toàn và định vị thì cập nhật readiness. Hiện trạng chưa đạt không được mở chốt chạy xe thật. Không cần và không được nạp/bật PWM chỉ vì mua đủ linh kiện.

## 6. Kiểm chứng phần mềm trước khi đổi GPIO41/42 (05/12/2026)

- Build PlatformIO thành công cả env encoder quang 1.2 chỉ đo và env MT6701 1.1 tương thích. Binary thử optical GPIO8/9 315.456 byte và manifest SHA-256 ở `runs/firmware_optical_sensor_only/` (local, không nạp) là bản trước đổi chân; không dùng để đo với dây GPIO41/42. Chỉ sử dụng bản build mới có đúng mapping.
- Native C++: 1.165 kiểm tra, 0 lỗi; Python nhóm tích hợp `runs/optical_encoder_integrated_20261205.xml`: 463 đạt, 2 bỏ qua, 0 lỗi; nhóm chốt/giao thức sau kiểm nguồn cuối 52 đạt. Các nhóm có bài trùng nhau nên không cộng.
- 06/12 kiểm hai TCRT5000 chưa gá trên bo thật bằng `diag_optical_ab` (ESC ngắt): 151 mẫu/lượt, A đổi 8 cạnh và B6 ở lượt A; B đổi 11 cạnh và A0 ở lượt B. Cả hai DO đọc được 0/1; không chứng minh pha/dấu/tỉ lệ khi gá. Đã khôi phục bản chỉ đo 1.0; chưa cho ARM/START, firmware optical 1.2 chính chưa nạp.

**Kiểm lại sau đổi chân GPIO41/42:** build optical và MT sensor-only đều thành công; 1.165 kiểm tra C++ không lỗi, 27 kiểm thử firmware Python và 43 kiểm thử host đạt. Binary mới 315.456 byte tại `runs/firmware_optical_sensor_only_gpio41_42/firmware_1_2_optical_gpio41_42_not_flashed.bin`, SHA-256 `8cc4bd545dad5b54e851bc8b4d9f72145c33e809e5ae1316090b8907dc10902c`. Chưa nạp, chưa đo chân thật.

**Việc người lắp cần làm trước:** mua hai module đúng mức logic, đo/chụp mặt vành bánh sau và khoảng trống bên vỏ cầu, in 1:1 chọn vòng phù hợp, chuẩn bị pát chỉnh. Các phép đo phần mềm và firmware thử chỉ đọc sẽ được dùng sau khi phần cơ khí/điện đã an toàn.
