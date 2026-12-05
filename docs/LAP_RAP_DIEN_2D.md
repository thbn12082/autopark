# Kết nối điện AutoPark — mục tiêu Laptop, Pi trên xe và ESP32

Ngày cập nhật thiết kế: 29/11/2026; hiện trạng đấu nối cập nhật 02/12/2026 lúc 20:42. Cấu hình: ESP32-S3-DevKitC-1 N16R8, Hobbywing QuicRun 1060 Brushed giắc T, Raspberry Pi 4 Model B RAM 8 GB, thẻ microSD 64 GB. Một MT6701 đo tốc độ (module 5 chân VDD, GND, Analog/PWM, SCL, SDA), một BNO085 và bốn VL53L1X **đã đấu vào ESP32, chưa gá hoàn chỉnh lên xe**; bốn VL53L1X chung I²C 0, MT6701 riêng I²C 1 và SPI cho IMU. Cả 6 cảm biến đã phản hồi trong 200 bản ghi: XSHUT trước chuyển GPIO21, sau GPIO2, trái GPIO18, phải 3V3. MT6701 chưa gắn nam châm. Từ 29/11/2026 không gá MT6701 ở cơ cấu lái: góc lái suy từ xung servo. Nguồn Pi/hub, đầu nối và gá còn phải chọn/đo kiểm.

**Đây là thiết kế kết nối và bản đồ chân đề xuất, chưa phải kết quả lắp chạy trên xe.** Hình dáng motor, cụm lái và bo gốc được đối chiếu với ảnh người dùng. Các linh kiện dự định mua được vẽ theo hình dáng tham chiếu; vị trí chân trên module cảm biến, đầu nối servo và điện áp servo vẫn cần đối chiếu với hàng thực nhận. Màu cam/nét đứt chỉ phần chờ xác minh, không phải dây đã được phép cấp điện.

**Kiến trúc mục tiêu:** laptop chạy AI trên bốn luồng camera, fusion, chọn ô đỗ và lập quỹ đạo. Pi thu LiDAR/camera, định vị cục bộ từ số đo, bám quỹ đạo và dừng vật cản ngay trên xe. ESP32 thực hiện ga/lái, đọc encoder và góc lái thực, dừng khi lệnh từ Pi hết hạn. Laptop ↔ Pi qua Wi-Fi LAN; Pi ↔ ESP32 qua USB ngắn trên xe. Pi nhận quỹ đạo, không nhận từng nhịp góc lái từ laptop; AI không trực tiếp điều khiển chấp hành. 4G chỉ là tùy chọn điều khiển từ xa về sau.

**Mã hiện có chưa triển khai đầy đủ kiến trúc này:** ứng dụng phục vụ mô phỏng, tự tìm ô đỗ trên bản đồ LiDAR và cho chọn ô trong giao diện; Pi bám quỹ đạo chưa được triển khai trên xe. Firmware đã bật PWM ESC/servo (env `esp32s3_16mb_pwm`, thử bàn 25/11/2026), driver MT6701 (chế độ chỉ đo), 4 × VL53L1X và BNO085 đã viết (30/11/2026). Cả sáu cảm biến đã phản hồi bằng firmware AutoPark thử chỉ đo GPIO21/2 lúc 20:42 ngày 02/12, chưa nghiệm thu gá/độ chính xác/cơ cấu. Các hình dưới đây phản ánh sơ đồ dây hiện tại cùng thiết kế mục tiêu, không phải một hệ đã lắp chạy hoàn chỉnh.

## Bảng linh kiện và ba bản vẽ

Trước khi xem dây nối, mở [bảng nhận diện linh kiện và các chân — SVG](hardware/wiring-v1/00-components.svg) hoặc [PNG](hardware/wiring-v1/00-components.png?v=db83fd7c902b).

1. [Kết nối tổng thể — SVG](hardware/wiring-v1/01-system.svg) · [PNG](hardware/wiring-v1/01-system.png?v=5d1da8580df6).
2. [Chi tiết tín hiệu và cảm biến — SVG](hardware/wiring-v1/02-signal-feedback.svg) · [PNG](hardware/wiring-v1/02-signal-feedback.png?v=24bd1ba088d9).
3. [Sạc pin tách khỏi xe — SVG](hardware/wiring-v1/03-charging.svg) · [PNG](hardware/wiring-v1/03-charging.png?v=ca0255dbb60a).

![Kết nối tổng thể](hardware/wiring-v1/01-system.png?v=5d1da8580df6)

![Chi tiết tín hiệu và cảm biến](hardware/wiring-v1/02-signal-feedback.png?v=24bd1ba088d9)

![Sạc pin tách khỏi xe](hardware/wiring-v1/03-charging.png?v=ca0255dbb60a)

## Những bộ phận được giữ và thay

| Bộ phận | Vai trò trong bản thiết kế |
|---|---|
| Laptop chạy AutoPark | Mục tiêu: AI bốn camera, fusion, chọn ô và lập quỹ đạo; trao đổi dữ liệu với Pi qua Wi-Fi LAN |
| Raspberry Pi 4 Model B — RAM 8 GB, microSD 64 GB | Mục tiêu: thu cảm biến, định vị cục bộ, bám quỹ đạo, kiểm hành lang và dừng vật cản; làm USB host cho ESP32, C1 và hub camera |
| ESP32-S3-DevKitC-1 N16R8 | Mục tiêu: nhận lệnh ngắn hạn từ Pi, phát ga/lái, đọc tốc độ/góc lái thực, watchdog dừng khi lệnh hết hạn |
| Nguồn ổn áp cho Pi — chờ chọn | Nhánh riêng từ pin 2S; nguồn đúng yêu cầu Pi và tải USB C1/ESP32, qua cổng nguồn đúng model; không dùng BEC 6 V |
| Nguồn hub — chờ chọn | Nhánh riêng từ pin 2S; chỉ cấp DC-in được hãng hub hỗ trợ, đúng điện áp/cực/dòng cho bốn camera; kiểm không cấp ngược USB về Pi |
| QuicRun 1060 Brushed bản T | Điều khiển công suất cho motor kéo |
| Motor 280–60T trên xe | Giữ motor và truyền động hiện có |
| Cụm lái gốc nối ba dây | Giữ; đã chạy bằng GPIO5 và BEC 6 V của ESC trên bàn thử (24–25/11/2026) |
| MT6701 — tốc độ | Module 5 chân (VDD, GND, Analog/PWM, SCL, SDA), không có chân A/B; I²C 1 riêng để suy ra tốc độ từ góc trục/bánh; **đã đấu nối và đọc được I²C, chưa gắn nam châm** |
| 4 × VL53L1X — ToF | Bo breakout 6 chân (VIN, GND, SCL, SDA, GPIO1, XSHUT); trước, sau, trái, phải; chung I²C 0; **cả bốn đã đọc được; XSHUT 21/2/18/3V3; chưa gá hoàn chỉnh** |
| BNO085 (GY-BNO08X) | IMU đo góc quay thân xe; **đã đấu nối, phản hồi qua SPI; chưa gá cố định** |
| LiDAR C1, adapter USB, bốn camera và hub | C1 → adapter USB → Pi; bốn camera USB → hub → Pi. Hub cũ chưa xác minh DC-in, cần chọn hub có nguồn phù hợp nếu không đạt; phải hiệu chuẩn và đo vị trí gá |
| Pin LiPo 2S 7,4 V, 1.500 mAh, giắc T | Pin dự định dùng; tối đa 8,4 V khi đầy, kích thước phải vừa xe |
| Sạc B3 Pro | Sạc riêng qua giắc cân bằng 2S; không nối trong lúc chạy xe |
| XL1986RT | Tháo khỏi đường điều khiển trong phương án này và cất riêng; không nối song song đầu motor với ESC mới |

Theo lựa chọn của người dùng, sơ đồ không bố trí nút dừng khẩn, phần tử ngắt động lực độc lập hoặc cầu chì bổ sung. IMU và ToF đã đấu nối nhưng chưa gá hoàn chỉnh. Do đó bản này không có đường ngắt động lực độc lập khi bộ điều khiển lỗi. Tay điều khiển nguyên bản không còn điều khiển ga/lái theo sơ đồ này.

## Nguồn điện và các nhánh trên xe

**Nhánh pin và nguồn motor:** pin 2S qua đầu T chung tới bộ dây chia đúng cực: một nhánh ESC, một nhánh nguồn Pi, một nhánh nguồn hub. Trên Tờ 1, nhãn `P3+`/`P3−` ở hai vùng hình là sự tiếp tục của cùng nhánh pin; không phải một pin khác hoặc pinout giắc mới. Hai đầu ra motor của ESC nối vào motor 280 qua dây chuyển đúng loại. Không cho dòng motor đi qua chân ESP32, dây tín hiệu hoặc breadboard. Hai dây motor không phải dây nguồn cố định +/−: ESC đảo cực để đổi chiều quay. Công tắc trên ESC không ngắt nguồn hai nhánh Pi/hub.

Dòng khởi động/kẹt trục của motor, dòng servo và định mức dây/giắc thực nhận chưa được đo hoặc xác nhận. Các số dòng công bố của ESC hay pin không thay cho bước đối chiếu tải và đầu nối thực tế.

**Nguồn Pi:** chọn bộ DC–DC riêng có đầu vào chịu toàn dải pin 2S, đầu ra ổn áp theo đúng model Pi, cổng nguồn/cáp phù hợp và đủ dòng cho Pi cùng C1/ESP32 qua USB. Ký hiệu `+5 V`/GND trong hình tách hai lõi của cáp nguồn để đọc đường điện, không chỉ định cấp qua header GPIO. Phải kiểm sụt áp lúc khởi động/tải đồng thời, nhiễu motor, nhiệt và cách nhận nguồn USB-C nếu model yêu cầu. BEC 6 V của ESC không nối Pi. Pi đã chốt là Pi 4 Model B, dùng nguồn USB-C ổn áp 5,1 V/3 A theo khuyến nghị hãng. Tổng tải USB trực tiếp tối đa 1,2 A; phải cộng tải C1 và ESP32, không coi 3 A đầu nguồn là 3 A cho USB. Thẻ microSD 64 GB chứa hệ điều hành/chương trình; RAM 4 GB không thay thẻ. Yêu cầu nguồn và giới hạn tải USB tùy model được nêu trong [tài liệu nguồn Raspberry Pi](https://www.raspberrypi.com/documentation/computers/getting-started.html#power-supply).

**Nguồn hub và bốn camera:** nguồn DC–DC thứ hai cấp đúng điện áp/cực/dòng vào DC-in mà nhà sản xuất hub hỗ trợ, đủ tải cả bốn camera. Không mặc định hub hiện có nhận nguồn phụ hoặc nhận 5 V. Chọn hub có nguồn phù hợp nếu hub cũ không đáp ứng; không tự đấu nguồn vào dây USB. Kiểm đường upstream không cấp ngược VBUS về Pi, không ghép song song đầu ra dương nguồn hub với nguồn Pi. Băng thông USB/Wi-Fi, FPS, độ trễ và đồng bộ thời gian của bốn camera phải đo trên cấu hình cuối.

**Nguồn ESP32:** nguồn và dữ liệu đi qua USB ngắn từ Pi tới cổng USB native của DevKitC-1. Cổng này phải được đối chiếu bằng chữ in trên bo và cấu hình USB CDC; không dựa vào vị trí trái/phải của hình minh họa. Không đồng thời cấp thêm nguồn vào chân 5V hoặc 3V3 của ESP32 theo sơ đồ này. Các chân 3V3 chỉ cấp cho module cảm biến 3,3 V đã xác minh và trong giới hạn nguồn của bo.

**Nguồn servo — bản sửa dùng BEC của ESC:** dây BEC dương của QuicRun 1060 cấp tới chân nguồn dương của servo; dây GND servo về GND của ESC/BEC. Mẫu 1060 tham chiếu có BEC 6 V/3 A. **Chỉ nối nhánh nguồn này sau khi xác nhận servo hỗ trợ 6 V, điện áp BEC thực đúng và khả năng cấp dòng đáp ứng tải lái.** Servo gốc hiện vẫn chưa xác minh model/điện áp; chọn phương án này không đồng nghĩa đã xác nhận tương thích.

Bản này không dùng bộ ổn áp servo rời. Servo nhận nguồn BEC có điều kiện; hai bộ DC–DC mới chỉ dành cho Pi và hub. Nhánh chia pin mới không cấp trực tiếp servo, không lấy từ giắc cân bằng và không nối đầu ra BEC với đầu ra các DC–DC.

**Giắc điều khiển ESC cần được tách đúng chức năng:** Signal của ESC nhận ga từ GPIO4; BEC dương và GND cấp nguồn servo; Signal của servo nhận lái riêng từ GPIO5. Không cắm nguyên giắc ba chân ESC vào giắc servo hoặc dùng dây Y ba lõi nối chung hai Signal. Có thể dùng bộ dây chuyển làm sẵn đúng sơ đồ. **BEC dương không nối vào chân 3V3, 5V hoặc GPIO của ESP32**, và không ghép song song với nguồn servo khác.

Các GND của ESP32, ESC, module cảm biến và servo phải có cùng tham chiếu. Dòng hồi servo đi về ESC/BEC bằng dây nguồn phù hợp; nhánh GND tới ESP32 chỉ làm tham chiếu tín hiệu, không dẫn dòng tải servo xuyên qua bo ESP32. Chọn DC–DC không cách ly cho phương án này và kiểm IN−/OUT− cùng tham chiếu; Pi/ESP/hub còn liên hệ GND qua cáp USB. Dòng tải motor/servo vẫn phải hồi trên dây nguồn riêng, không qua cáp USB. Kiểm liên hệ GND tín hiệu với cực âm nguồn ESC trên hàng thực nhận.

## Bản đồ chân ESP32 đề xuất

Các số J1 dưới đây đối chiếu header DevKitC-1 chính thức. Hình bo nhìn từ phía linh kiện, nhưng khi lắp vẫn phải đọc chữ in trên bo thực. Chỉ áp dụng bảng khi bo đúng DevKitC-1 và các chân đó còn trống.

| Chức năng | Chân ESP32 đề xuất | Vị trí header tham chiếu | Đầu bên kia | Trạng thái |
|---|---|---|---|---|
| `ESC_CTRL` | GPIO4 | J1-4 | Signal của giắc điều khiển ESC | Đã chạy trên bàn thử 25/11/2026 |
| `SERVO_CTRL` | GPIO5 | J1-5 | Signal của servo | Đã chạy trên bàn thử 25/11/2026 |
| Nguồn cảm biến | 3V3 | J1-1 hoặc J1-2 | VDD của MT6701, VCC và PS1 của BNO085, VIN của bốn VL53L1X, XSHUT của VL53L1X #4 | Đề xuất |
| I²C 0 SDA/SCL | GPIO6 / GPIO7 | J1-6 / J1-7 | SDA/SCL chung của bốn VL53L1X | Đề xuất |
| XSHUT ToF #1 trước | **GPIO21** | J3-18 | VL53L1X #1 XSHUT | Đã kiểm pull-up và giao tiếp với LOW/Hi-Z retry |
| XSHUT ToF #2 sau | **GPIO2** | J3-5 | VL53L1X #2 XSHUT | Đã đo được trên bo thật |
| XSHUT ToF #3 trái | GPIO18 | J1-11 | VL53L1X #3 XSHUT | Đã đọc được |
| I²C 1 SDA/SCL (phương án cũ) | GPIO8 / GPIO9 | J1-12 / J1-15 | MT6701 SDA/SCL | Firmware tương thích MT6701 |
| Encoder quang A (phương án mới 05/12) | **GPIO41** | J3-7 | TCRT5000 A DO (3,3 V) | Đề xuất, chưa gá/nạp/kiểm; không dùng JTAG ngoài |
| Encoder quang B (phương án mới 05/12) | **GPIO42** | J3-6 | TCRT5000 B DO (3,3 V) | Đề xuất, chưa gá/nạp/kiểm; không dùng JTAG ngoài |
| SPI CS | GPIO10 | J1-16 | BNO085 CS | Đề xuất |
| SPI MOSI | GPIO11 | J1-17 | BNO085 ADO | Đề xuất |
| SPI SCK | GPIO12 | J1-18 | BNO085 SCL | Đề xuất |
| SPI MISO | GPIO13 | J1-19 | BNO085 SDA | Đề xuất |
| Ngắt | GPIO14 | J1-20 | BNO085 INT | Đề xuất |
| Reset | GPIO15 | J1-8 | BNO085 RST | Đề xuất |
| Chọn SPI/WAKE | GPIO16 | J1-9 | BNO085 PS0 (pull-up) | Đề xuất |
| Tham chiếu logic | GND | J1-22 | GND chung | Đối chiếu thông mạch khi chưa cấp nguồn |

GPIO4/5 là lựa chọn chân của firmware AutoPark (env `esp32s3_16mb_pwm`). Firmware phải cấu hình chúng tương ứng. Không dùng GPIO19/20 cho các tín hiệu trên vì dành cho USB native; không dùng chân strapping hoặc chân bộ nhớ của biến thể N16R8 trong bảng này.

## Cảm biến: đấu nối đề xuất

Các module dưới đây là sơ đồ lịch sử của 29/11/2026. Riêng encoder quang TCRT5000 A/B GPIO41/42 được chọn 05/12, chưa được thể hiện trong tờ 02 cũ, xem [hướng dẫn đấu dây mới](ENCODER_QUANG_MT6701_THAY_THE.md#4-đấu-dây-esp32-s3-mapping-mới-gpio4142). Tờ 02 có MT6701 GPIO8/9 là phương án tương thích cũ, không dùng chân đó cho DO encoder. Firmware chỉ chọn một nguồn tốc độ. Tờ 02 vẽ từng dây màu liên tục từ chân ESP32 tới chân module. Nguồn 3V3 (đỏ) và GND (đen) chia nhánh cho mọi bo; chấm tròn là điểm nối điện, giao cắt không chấm không nối. Các module được xoay để hàng chân hướng về ESP32, không đảo thứ tự chân.

| Module | Chân theo chữ in trên bo thật | Ghi chú |
|---|---|---|
| 4 × VL53L1X — ToF | VIN → 3V3; GND → GND; SCL → GPIO7 (chung); SDA → GPIO6 (chung); GPIO1 trên module → không nối; XSHUT: #1 trước → **GPIO21**, #2 sau → **GPIO2**, #3 trái → GPIO18, #4 phải → 3V3 | I²C controller 0; 0x29 khi bật, firmware đổi #4 sang 0x33 trước, rồi #1–#3 sang 0x30–0x32 |
| MT6701 — tốc độ (cũ) | VDD → 3V3; GND → GND; Analog/PWM → không nối; SCL → GPIO9; SDA → GPIO8 | I²C controller 1, địa chỉ mặc định 0x06; khuyến nghị ngắt nguồn và tháo khi không dùng |
| 2 × TCRT5000 — encoder quang (mới) | A/B VCC → 3V3, GND → GND, A DO → GPIO41, B DO → GPIO42, AO không nối | DO phải tương thích 3,3 V; không dùng JTAG ngoài. Chưa gá/nạp/kiểm firmware thật. |
| BNO085 (bo GY-BNO08X) | VCC → 3V3; GND → GND; SCL → GPIO12; SDA → GPIO13; ADO → GPIO11; CS → GPIO10; INT → GPIO14; RST → GPIO15; PS1 → 3V3; PS0 → GPIO16 | SPI mode 3; gắn cố định lên khung |

- **VL53L1X:** cùng địa chỉ 7 bit `0x29` khi bật. Lúc khởi động firmware kéo XSHUT #1–#3 xuống (giữ các con đó ở reset), đổi #4 (XSHUT nối 3V3, luôn bật) sang `0x33` khi nó là con duy nhất ở `0x29`, rồi thả lần lượt từng con #1–#3 và ghi địa chỉ mới `0x30`, `0x31`, `0x32`. Mỗi lần ESP32 khởi động lại, kéo XSHUT xuống là đưa ba con về `0x29`; #4 không bị reset nên có thể còn ở `0x33`, firmware đưa nó về `0x29` rồi làm lại. Các bo thường có sẵn pull-up SDA/SCL (và trên XSHUT): bốn bo song song thì đo điện trở tổng, bỏ bớt nếu thấp hơn khoảng 2 kΩ. GPIO1 (ngắt) để trống, firmware đọc theo chu kỳ.
- GPIO21 của con trước đã kiểm bằng LOW open-drain 60 ms rồi nhả INPUT Hi-Z, chờ 20 ms trở lên, thử lại khi chưa ACK. Không ép mức HIGH lên XSHUT khi chưa xác minh carrier. GPIO2 thay GPIO17 của con sau. Kiểm tra bằng cách đọc chữ in trên bo, không đếm chân theo hình xoay. Con phải nối 3V3 là hiện trạng đang thử; giữ ghi chú kiểm điện áp XSHUT trên carrier thực tế. Bản firmware v1.0 đang nạp khớp GPIO21/2; env chính thức `esp32s3_16mb_sensor_only` v1.1 và `diag` đã cập nhật đúng mapping/retry, build thành công nhưng chưa nạp lên bo. Không dùng binary cũ GPIO1/17 hay GPIO2-only.
- **MT6701:** bus I²C 1 riêng, địa chỉ mặc định 7 bit `0x06` mà không cần ghi EEPROM. Cần một cặp pull-up SDA/SCL lên 3V3 (khoảng 4,7 kΩ nếu bo chưa có); kiểm điện trở có sẵn trước khi thêm. Không nối Analog/PWM.
- **BNO085:** ưu tiên SPI vì đã ghi nhận vấn đề tương thích I²C trên ESP32-S3. Theo pinout BNO08X, chân in ADO (AD0) là MOSI, SDA là MISO, SCL là SCK. PS1 nối 3V3, PS0/WAKE nối GPIO16 và kéo lên 3V3 qua 10 kΩ nếu bo chưa có pull-up. PS0 và PS1 phải ở mức cao từ trước reset đến hết lần INT đầu tiên; kiểm cấu hình điện trở kéo sẵn trên module (nếu có pull-down cần bảo đảm lại mức cao, không mắc thêm pull-up cùng trị số rồi mặc định là mức cao). Sau đó PS0 có thể điều khiển WAKE mức thấp. Giữ CS/RST ở mức cao khi khởi động (pull-up 10 kΩ nếu thiếu); INT và RST tích cực mức thấp. Không kéo pad BOOT xuống GND khi khởi động thường.
- **Nguồn:** tháo pin ESC trước khi đi dây. Cấp ESP32 qua USB, kiểm GND chung, điện áp 3V3 và khả năng cấp dòng của bo; đối chiếu sơ đồ/chân thực của GY-BNO08X và các điện trở trên module. Không cấp 5 V hoặc BEC 6 V vào cảm biến hay GPIO. Thử lần lượt từng module khi chưa nối động lực.

Bản vẽ trước ngày 26/11/2026 nối MT6701 theo A/B, MODE, Z/CSN; cách nối đó không khớp module thực nhận và đã bỏ. Bản 26/11/2026 có thêm MT6701 #1 đo góc lái ở GPIO6/7; bản 29/11/2026 bỏ cảm biến đó và dành I²C 0 cho bốn VL53L1X.

Tham chiếu: [MagnTek MT6701 Rev.1.8, mục 7.7](https://www.magntek.com.cn/upload/pdf/202407/MT6701_Rev.1.8.pdf#page=20), [CEVA BNO08X, mục 1.2.4](https://www.ceva-ip.com/wp-content/uploads/BNO080_085-Datasheet.pdf#page=18), [ESP32-S3-DevKitC-1 — bảng chân Espressif](https://docs.espressif.com/projects/esp-idf/en/v4.4.3/esp32s3/hw-reference/esp32s3/user-guide-devkitc-1.html), [ghi nhận tương thích BNO085/ESP32-S3 I²C](https://github.com/adafruit/Adafruit_CircuitPython_BNO08x/issues/53). Nguồn Pi/USB: [Raspberry Pi — phần cứng và nguồn](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html).

## Các giắc dễ nhầm

| Đầu nối | Cách dùng trong sơ đồ |
|---|---|
| T/Deans hai cực | Pin → bộ dây chia ESC / nguồn Pi / nguồn hub; đúng cặp đầu nối và cực. Rút tại đầu pin chung sẽ tách mọi tải khi sạc |
| Giắc cân bằng LiPo 2S ba chân | Chỉ tới cổng 2S của B3 khi pin đã tách khỏi xe; là các điểm cell, không phải Signal/nguồn/GND của servo |
| Ba dây nhỏ của ESC | Signal → GPIO4; GND → servo/GND chung; BEC dương 6 V → nguồn servo (đã chạy trên bàn thử) |
| Ba dây của servo | Signal → GPIO5 riêng biệt với Signal của ESC; nguồn → BEC dương; GND → ESC/BEC và GND chung. Đối chiếu chân thực trước khi nối |
| Bullet ở đầu motor ESC | Nối sang giắc motor hai chân bằng dây chuyển được xác nhận; chiều tiến/lùi được kiểm và hiệu chuẩn sau |
| USB C1 | C1 giữ adapter USB đang có; adapter nối Pi trên xe. Không nối UART của C1 sang chân ESP trong phương án này |
| USB camera | Bốn camera nối hub rồi tới Pi. CAM1…CAM4 là số minh họa, chưa xác nhận tương ứng trước/sau/trái/phải |
| USB Pi–ESP32 | Cáp ngắn trên xe: nguồn + dữ liệu qua USB native/CDC của ESP32 |
| Wi-Fi LAN laptop–Pi | Dữ liệu hai chiều; laptop gửi quỹ đạo/xác nhận, Pi gửi ảnh/scan/pose/trạng thái. Không phải dây điện, không cấp nguồn xe |

Nếu ESC hoặc servo không nhận mức tín hiệu 3,3 V, cần chọn mạch đệm/chuyển mức đúng loại rồi cập nhật đường Signal. Sơ đồ không tự giả định 5 V hoặc 6 V là mức tín hiệu hợp lệ cho ESP32.

## Lắp cơ khí và phản hồi

MT6701 đo góc của nam châm gắn trên trục hoặc bánh; tốc độ và quãng đường suy ra từ đổi góc theo thời gian, tỷ số truyền, đường kính bánh (lốp Ø 74 mm) và chiều quay đã đo. Module thực nhận chỉ đưa ra I²C và Analog/PWM, không có xung A/B.

Góc lái không đo bằng cảm biến riêng (29/11/2026): suy từ độ rộng xung servo theo điểm chặn đã đo (1500 ± 450 µs ↔ ±25,8°). Gá MT6701 phải giữ khoảng cách/hướng nam châm đúng yêu cầu cảm biến và hiệu chuẩn ra quãng đường bánh.

Bốn VL53L1X gá thấp ở mũi, đuôi và hai hông, nhìn ra ngoài, để thấy vật thấp hơn mặt quét 16 cm của LiDAR. Cửa sổ kính của cảm biến phải không bị thân xe hay dây che; vị trí và hướng thật ghi lại vào `configs/tof_mounts_v0.json` (hiện là số giả định). Đường nét đứt giữa nam châm và trục/cảm biến biểu diễn liên hệ cơ khí/từ trường, không phải dây điện.

Hub hiện có chưa được xác nhận model và khả năng nhận nguồn phụ. Chỉ dùng cổng nguồn phụ nếu đúng thiết kế của hub, đúng điện áp và cách cấp nguồn; không tự ghép nguồn vào dây USB. Gá LiDAR/camera chắc chắn rồi đo vị trí, hướng, vùng che và hiệu chuẩn trước khi dùng làm tư thế/vật cản cho xe thật.

## Dừng và lập lại quỹ đạo — yêu cầu mục tiêu

Pi phải dừng và giữ dừng khi vật cản làm hành lang quỹ đạo không an toàn, dữ liệu cảm biến/tư thế/quỹ đạo quá cũ hoặc mất liên kết laptop. ESP32 phải dừng khi lệnh từ Pi hết hạn hay mất USB; Wi-Fi không được nằm trong vòng xuất từng nhịp chấp hành. Gói tin cần dấu thời gian, thời hạn hiệu lực và phiên/lượt chạy để loại lệnh cũ. Các ngưỡng phải được thiết kế và kiểm trên xe; bản vẽ chưa xác nhận triển khai này.

Không tự chạy lại khi vật cản biến mất hoặc liên kết trở lại. Khi đã dừng, lấy **tư thế mới đo được**, gửi về laptop để fusion/chọn ô nếu cần và lập quỹ đạo mới; kiểm lại dữ liệu, đường đi rồi xác nhận lượt chạy mới. Không tiếp tục mù quỹ đạo cũ hoặc coi tư thế mô phỏng là tư thế xe thật.

## Trình tự lắp và kiểm tra

1. Ghi lại bo, ESC, servo, module cảm biến và tất cả đầu giắc thực nhận. Đối chiếu chữ in chân và dấu cực; tách pin khỏi xe trong lúc đi dây.
2. Bố trí cơ khí motor/servo giữ nguyên, gá các cảm biến. Xác định tuyến dây để tránh trục quay, bánh và hệ treo.
3. Chuẩn bị bộ dây chia T cho ESC / DC–DC Pi / DC–DC hub và dây chuyển motor. Chọn đầu vào DC–DC chịu toàn dải 2S, dây/giắc đủ tải; giữ pin tách mọi tải trong lúc đi dây. Nhánh BEC → servo cũng để rời tới khi đã xác minh servo hỗ trợ 6 V và kiểm nguồn.
4. Đấu dây chuyển tách Signal ga và Signal lái theo bảng chân; đo thông mạch khi chưa cấp điện. BEC dương chỉ có đích tới nguồn servo, không tới nguồn/GPIO ESP32; hai Signal không nối chung.
5. Khi động lực chưa nối, kiểm riêng điện áp/cực/tải của nguồn Pi và nguồn hub trước khi cắm thiết bị. Xác nhận hub không cấp ngược Pi qua upstream, rồi kiểm C1 và bốn camera đồng thời về Pi. Cấp ESP32 bằng USB từ Pi, hoàn thiện và kiểm firmware: đọc cảm biến đúng chiều/dấu/đơn vị, đo xung ga/lái và điện áp tín hiệu.
6. Với motor và servo còn tách, kiểm điện áp BEC theo hướng dẫn của ESC. Khi nguồn, định mức servo, tín hiệu và firmware đã được xác minh, kết nối từng bộ chấp hành rồi thử với bánh kê khỏi mặt bàn. Hiệu chuẩn trung tính ga, chiều quay, hành trình servo và giới hạn cơ khí.
7. Sau đó mới đo tốc độ thấp, phanh, tư thế thực và phản hồi khi mất Wi-Fi, mất USB, lệnh/dữ liệu hết hạn hoặc xuất hiện vật cản trong hành lang. Kiểm xe giữ dừng khi liên kết trở lại; chỉ chạy lượt mới sau khi laptop lập lại từ tư thế mới và có xác nhận. Sơ đồ này không chứng minh xe đã đạt các phép đo đó.

### Trạng thái firmware tại lúc vẽ

Theo lựa chọn bỏ E-stop, firmware có nhánh cấu hình riêng (25/11/2026): env `esp32s3_16mb_pwm` đặt `AP_PIN_ESC=4`, `AP_PIN_SERVO=5`, `AP_PIN_ESTOP=-1` và `AP_ALLOW_NO_ESTOP=1`. Không gán chân giả nào cho E-stop. Xe dừng nhờ lệnh có hạn 200 ms, ngắt khi mất liên lạc 500 ms và bộ canh vòng lặp của firmware. Env mặc định `esp32s3` vẫn tắt PWM.

Phần đọc cảm biến thật trong `read_inputs()` chưa hoàn thiện. Phần mềm hiện tại còn yêu cầu số đo tốc độ/góc lái và nguồn tư thế thật hợp lệ trước START. Giới hạn tốc độ mô phỏng 0,10 m/s cũng chưa tự thay các hằng số giới hạn trong firmware bo. Phân vai laptop–Pi trong tài liệu là mục tiêu cần triển khai, không có nghĩa vòng bám hiện đã chuyển sang Pi. Đợt cập nhật bản vẽ không sửa hoặc bật firmware điều khiển xe.

## Sạc pin: sơ đồ riêng, không chạy xe đồng thời

1. Ngắt đầu T chung của pin khỏi ESC và cả hai nhánh nguồn Pi/hub; không chỉ tắt công tắc ESC. Tắt Pi đúng quy trình trước khi ngắt nguồn khi có thể.
2. Kết nối nguồn AC của B3 theo hướng dẫn bộ sạc; AC không đi tới ESP32 hay ESC.
3. Nối giắc cân bằng ba chân của pin LiPo 2S vào đúng cổng 2S. Cổng 3S để trống. Giắc T của pin không dùng trong sơ đồ sạc B3 và được giữ tránh chạm chập.
4. Chỉ nối một pack mỗi lần; pin phải cho phép dòng sạc của chiếc B3 thực nhận. Theo dõi quá trình sạc và ngắt khi hoàn tất theo chỉ báo của bộ sạc.

Không coi giắc cân bằng ba chân là SM3P nguồn chỉ vì có cùng số chân. Không dùng sơ đồ này để sạc khối Li-ion 18650 nguyên bản: bản vẽ sạc dành riêng cho pack LiPo 2S đang chọn.

## Nguồn tham khảo và phạm vi xác nhận

- [Espressif — ESP32-S3-DevKitC-1 v1.1](https://documentation.espressif.com/api/resource/path/docs/projects/esp-dev-kits/en/latest/esp32s3/esp32-s3-devkitc-1/user_guide_v1.1.html): header và các lựa chọn nguồn. Hình bo là tham chiếu; đối chiếu lại PCB thực.
- [Hobbywing — QuicRun 1060 Brushed](https://www.hobbywingdirect.com/products/quicrun-10-brushed-esc): giắc T, motor chổi than, nguồn 2S/3S và BEC 6 V/3 A của model được công bố.
- [Hobbywing — hướng dẫn 1625/1060/860](https://www.hobbywing.com/en/uploads/file/20240315/e8525a6a27f4e1dcbe3af554c06deac0.pdf): dây motor/nguồn, chế độ F/R và thao tác hiệu chuẩn. Chưa tìm thấy ngưỡng đầu vào chứng minh 3,3 V cho chiếc ESC thực nhận.
- [B3 Pro — hướng dẫn của imaxRC, bản lưu tại RC Factory](https://www.rc-factory.cz/assets/docs/da21c8a03bc75ae73c4b5362c3acef7c/1321-1/b3-pro-manual.pdf): hai cổng cân bằng 2S/3S và dòng công bố. Tên trên gian hàng không tự xác nhận chất lượng chiếc sạc.
- [MagnTek — MT6701](https://www.magntek.com.cn/136/108) và [datasheet Rev1.8](https://www.magntek.com.cn/upload/pdf/202407/MT6701_Rev.1.8.pdf): cảm biến góc từ, các kiểu đầu ra và PPR theo biến thể; module 5 chân dùng hai bus I²C riêng theo thiết kế, nam châm và gá vẫn chờ thử thực tế.
- [SLAMTEC — RPLIDAR C1](https://www.slamtec.com/en/c1/spec): giao tiếp của cảm biến; hệ thống này dùng adapter USB hiện có.
- Ảnh xe người dùng tại thư mục `ảnh mạch/`: xác nhận nhãn 280–60T, bo XL1986RT và vị trí cụm lái. Ảnh gốc không được nhúng vào bản vẽ hay tự đưa lên GitHub.

## Tệp nguồn và kiểm tra

Bản vẽ được dựng bằng SVG từ mã Python, sau đó xuất PNG để đọc trên GitHub. Các pad có tọa độ xác định giúp đối chiếu nét dây và đầu nối; đây không phải mô phỏng điện hoặc mô phỏng mạch đã chạy.

- Thư viện hình linh kiện: [components.py](hardware/wiring-v1/components.py).
- Ghép sơ đồ: [build_wiring.py](hardware/wiring-v1/build_wiring.py).
- Danh sách mạng dây: [wiring_spec.json](hardware/wiring-v1/wiring_spec.json).
- Ghi chú linh kiện: [component_notes.md](hardware/wiring-v1/component_notes.md).
- Ghi chú tự kiểm của tác giả, chờ nhóm kiểm độc lập: [REVIEW.md](hardware/wiring-v1/REVIEW.md).

Kết quả kiểm tra hình và cách dựng lại được ghi trong thư mục nguồn cùng bản vẽ.
