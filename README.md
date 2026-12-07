# AutoPark — đỗ xe và xoay trở cho xe mô hình

AutoPark hướng tới xe mô hình tự tìm ô đỗ phù hợp, tính đường tiến/lùi và thực hiện ở tốc độ thấp. **Kiến trúc mục tiêu gồm laptop chạy AI và lập đường, Raspberry Pi trên xe thu cảm biến và bám đường, ESP32 điều khiển cơ cấu thật.** Người dùng xem phương án và xác nhận trước mỗi lượt chạy.

**Cập nhật 05/12/2026 — phương án tốc độ:** người lắp chọn encoder quang hai kênh TCRT5000 + vòng sọc đen/trắng trên bánh sau thay MT6701 vì khó gá nam châm đồng trục. Xem [hướng dẫn mua, in và gá encoder quang](docs/ENCODER_QUANG_MT6701_THAY_THE.md). Hai TCRT5000 đã đấu và thử đổi mức A/B 06/12, chưa gá bánh/hiệu chuẩn; firmware optical v1.2 chính là bản chỉ đo chưa nạp. Mapping mới chọn: DO A → GPIO41 (J3-7), DO B → GPIO42 (J3-6), tín hiệu 3,3 V và không dùng JTAG ngoài; GPIO8/9 giữ cho MT6701 cũ. Không tái dùng binary optical GPIO8/9 đã build trước đổi chân. Cấu hình MT6701 và các số liệu dưới đây là lịch sử/nhánh tương thích, không phải thiết kế mới. Giữ nguyên chốt nghiệm thu xe thật.

**Kiểm TCRT5000 ngày 06/12/2026:** ngắt ESC, sao lưu vùng app thật 327.680 byte (khớp ảnh v1.0 cũ), nạp tạm `diag_optical_ab` chỉ GPIO41/42. Lượt A 151 mẫu, A đổi 8 cạnh và B đổi 6; lượt B 151 mẫu, B đổi 11 cạnh, A giữ nguyên. Cả hai DO có mức 0/1, chưa chứng minh pha quadrature khi gá. Đã khôi phục chính xác bản v1.0 chỉ đo và kiểm 60 khung, 4 ToF/BNO085 đều có dữ liệu, `DISARMED`. Log/backup/hash local `runs/firmware_optical_ab_probe_20261206/`. Giữ readiness chưa đạt.

**Quan sát ngày 05/12/2026:** người lắp báo đã gá 4 VL53L1X và BNO085, chưa gá cảm biến tốc độ. Hub camera được cấp nguồn riêng: 45 s đọc đồng thời, 4 camera ~21–22 fps, C1 ~10 Hz, ESP32 900 bản ghi/20 Hz không lỗi/mất khung, 42 mẫu nguồn không báo lỗi tức thời và không phát sinh sự kiện USB quá dòng; còn cờ lịch sử `0x50000` từ lần trước. Lượt hộp thử giữa đuôi sau đó nhận 201/201 mẫu hợp lệ ở cả 4 ToF; riêng giữa đuôi 263–269 mm khi người lắp báo đích 20 cm nên chưa xác minh độ chính xác. Chưa đổi cờ `ready` sang đạt.

**Hiện trạng lịch sử ngày 02/12/2026.**

- **Quan sát:** cửa sổ quan sát trên laptop nhận bốn camera USB và LiDAR C1 từ Pi qua Wi-Fi khi xe đứng yên. Nút "Ghi LiDAR" lưu bản quét để dựng bản đồ sa bàn.
- **Điều khiển:** firmware ESP32 đã điều khiển được ESC và servo trên bàn thử.
- **Phần mềm đỗ xe:** đã tự tìm được ô đỗ trên bản đồ LiDAR. Bấm ô trong giao diện để đặt đích, rồi tính đường và chạy thử kín vòng trong mô phỏng với kích thước xe đo thật.
- **Cảm biến ESP32 (lượt đo đồng thời 20:57–20:59 ngày 02/12):** cả 6 cảm biến có số thô trong đủ 2.398 bản ghi khoảng chồng lấp 119,89 s, ~20 Hz, không mất/lỗi giao thức; cùng lúc 4 camera và C1. Bốn VL53L1X có địa chỉ riêng, XSHUT trước **GPIO21**, sau **GPIO2**; trước/phải đo hợp lệ, sau/trái đang nhìn vật quá gần trong lượt này. Hoán đổi module và kiểm lại cho thấy cả bốn ToF đều từng đo được, không xác nhận module nào hỏng. MT6701 chưa gắn nam châm; chưa gá/hiệu chuẩn hoàn chỉnh. Góc lái suy từ xung servo, không gá MT6701 ở cơ cấu lái.

- **Kiểm thử tích hợp ngày 02/12:** 650/653 bài đạt, 3 bỏ qua, 0 lỗi; hai bộ mô phỏng 13/13 và 132/132 đúng kỳ vọng. Đây chưa phải nghiệm thu xe thật. Xem [kiểm thử](docs/KIEM_THU_VA_LO_TRINH.md) và [các bước nghiệm thu còn thiếu](docs/NGHIEM_THU_XE_THAT.md).

Đọc [bàn giao cho phiên tiếp theo](BAN_GIAO_CODEX.md) để tiếp tục.

## Phần cứng

| Thành phần | Cấu hình / nhiệm vụ |
|---|---|
| Máy tính trên xe | **Raspberry Pi 4 Model B, RAM 8 GB**, chạy Raspberry Pi OS 64-bit trong lượt thử |
| Lưu trữ trên Pi | **microSD 64 GB** cho hệ điều hành, chương trình, cấu hình và log; video ưu tiên lưu ở laptop |
| Góc lái | Suy từ độ rộng xung servo (1050–1950 µs ↔ ±25,8°, điểm chặn đo 27/11/2026). Không gá MT6701 ở cơ cấu lái |
| Cảm biến chuyển động | **Phương án mới: encoder quang hai kênh TCRT5000**, vòng sọc 20 chu kỳ/vòng danh định; DO A/DO B dùng GPIO41/42 (J3-7/J3-6), mức logic 3,3 V, không dùng JTAG ngoài. GPIO8/9 là MT6701 cũ; khuyến nghị ngắt nguồn và tháo module không dùng, firmware chỉ chọn một nguồn tốc độ. Đã đấu và thử tín hiệu 06/12; chưa gá bánh/hiệu chuẩn. MT6701 5 chân đã từng đọc I²C nhưng chưa có nam châm; giữ mã firmware tương thích cho thử nghiệm cũ. |
| Cảm biến khoảng cách gần | **4 × VL53L1X** (ToF) trước, giữa đuôi và hai góc đuôi theo cấu hình v1; chung I²C. Người lắp báo đã gá 05/12; đã đọc được cả bốn, chưa nghiệm thu tọa độ/hướng và độ chính xác. |
| IMU hỗ trợ định vị | **BNO085**, đo góc quay thân xe và đối chiếu với LiDAR C1. **Đã đọc SPI; người lắp báo đã gá 05/12, chưa kiểm trục và hiệu chuẩn** |
| Điều khiển cơ cấu | ESP32-S3 với flash 16 MB và PSRAM 8 MB, cắm USB vào Pi. ESC QuicRun 1060 (GPIO4) và servo (GPIO5) đã chạy bằng firmware AutoPark trên bàn thử |
| Quan sát | Đã nhận đồng thời **bốn camera USB qua hub có nguồn riêng** và LiDAR C1. Laptop hiển thị ảnh, bản quét và tab BEV |

**Phương án cảm biến cũ gồm một MT6701, một BNO085 và bốn VL53L1X** (29/11/2026, thay phương án tốc độ ngày 05/12/2026). MT6701 đo tốc độ và quãng đường, là phản hồi cần có để thử tự chạy. Góc lái suy từ xung servo. BNO085 là nguồn dữ liệu bổ sung cho định vị. Bốn VL53L1X đo vật cản thấp sát xe, dưới mặt quét 16 cm của LiDAR. Module MT6701 thực nhận chỉ có 5 chân `VDD`, `GND`, `Analog/PWM`, `SCL`, `SDA`, không có A/B; nó dùng riêng bus I²C 1, bốn VL53L1X dùng chung bus I²C 0, BNO085 dùng SPI. Bảng cập nhật sau lượt kiểm toàn bộ 6 cảm biến trên bo thật lúc 20:42 ngày 02/12/2026:

| Chân trên module | 4 × VL53L1X — ToF (I²C 0 chung) | MT6701 — tốc độ (I²C 1) | BNO085 — IMU (SPI) |
|---|---|---|---|
| VIN / VDD / VCC | 3V3 | 3V3 | 3V3 |
| GND | GND | GND | GND |
| SCL | GPIO7 (chung bốn bo) | GPIO9 | GPIO12 (SCK) |
| SDA | GPIO6 (chung bốn bo) | GPIO8 | GPIO13 (MISO) |
| XSHUT | #1 trước → **GPIO21**; #2 sau → **GPIO2**; #3 trái → GPIO18; #4 phải → 3V3 | — | — |
| GPIO1 (ngắt) của VL53L1X | Không nối (đọc vòng) | — | — |
| Analog/PWM | — | Không nối | — |
| ADO | — | — | GPIO11 (MOSI) |
| CS | — | — | GPIO10 |
| INT | — | — | GPIO14 |
| RST | — | — | GPIO15 |
| PS1 | — | — | 3V3 |
| PS0 | — | — | GPIO16 (WAKE; kéo lên 3V3) |

**Đổi dây ngày 02/12/2026:** XSHUT trước từ GPIO1 sang GPIO21 (J3-18, chữ `21` giữa `47` và `20`); XSHUT sau từ GPIO17 sang GPIO2 (J3-5, chữ `2` cạnh GPIO1). Các chân khác giữ nguyên; chỉ đổi dây khi đã ngắt nguồn. Con trước đã xác nhận có pull-up: firmware thử kéo LOW bằng open-drain 60 ms, nhả INPUT Hi-Z rồi chờ ít nhất 20 ms (thử lại nếu chưa ACK), không ép HIGH 3,3 V. Sau sửa đã quét đủ 0x30/0x31/0x32/0x33 và có số đo hợp lệ cả trước/sau. Con phải đang nối XSHUT 3V3 theo hiện trạng; cần đối chiếu điện áp XSHUT của carrier thực tế trước khi chốt mạch sản xuất. Không dùng GPIO1 của module (chân ngắt) để nối XSHUT.

**Firmware đang nạp trên bo:** bản thử AutoPark v1.0 chỉ đo, `runs/firmware_sensor_only/firmware_gpio21_front_retry_v1_0.bin` (GPIO21/2, không PWM). Mã nguồn chính xác của app/diag v1.0 và hash lưu cục bộ trong `runs/firmware_sensor_only/gpio21_gpio2_verified_v1_0_source/`. **Mã nguồn chính thức nay đã khớp GPIO21/2 và retry**: env mặc định `esp32s3_16mb_sensor_only` dùng health ToF v1.1, không PWM; env `diag` đúng mapping. Build cả hai đạt, lưu binary/manifest SHA-256 tại `runs/firmware_sensor_only/gpio21_2_v1_1_canonical/`. Chưa nạp v1.1 vì người lắp vắng mặt; không dùng binary cũ GPIO1/17 hoặc GPIO2-only. Kiểm I²C/timing và health 1.1 trên bo sau khi dây/gá chắc.

Bốn VL53L1X cùng địa chỉ I²C 0x29 khi bật nguồn. Firmware (30/11/2026) kéo XSHUT của #1–#3 xuống, đổi con #4 (phải, XSHUT nối 3V3, luôn bật) sang 0x33 trong lúc nó là con duy nhất ở 0x29, rồi thả từng con #1–#3 và đổi sang 0x30, 0x31, 0x32. Nếu để #4 ở 0x29 thì lúc thả #1, lệnh đổi địa chỉ tới cả hai con. Thứ tự trước, sau, trái, phải ứng với `tof_mm[0..3]` của telemetry và [`configs/tof_mounts_v0.json`](configs/tof_mounts_v0.json). Từ 03/12/2026, #3 và #4 dời ra hai góc đuôi để thử lùi vào ô (chân XSHUT, thứ tự và firmware giữ nguyên); vị trí gá và cách chốt dừng xét hai góc ở [`configs/tof_mounts_v1.json`](configs/tof_mounts_v1.json) và [docs/VAN_HANH.md](docs/VAN_HANH.md). Các bo VL53L1X thường có sẵn pull-up SDA/SCL: bốn bo song song thì đo tổng, bỏ bớt nếu thấp hơn khoảng 2 kΩ.

### Kết quả kiểm tra cảm biến thực tế — 02/12/2026

**Lượt đồng thời 120 giây (20:57–20:59, người lắp không thao tác):** `runs/combined_readonly_soak_20261202_205658/report.json`. Không ARM, không PWM, không thay firmware hay lưu ảnh camera.

| Nguồn | Kết quả quan sát |
|---|---|
| ESP32 | 2.398 bản ghi trong 119,89 s chồng lấp; ~20 Hz, 0 mất/lỗi/reset, `DISARMED / NONE`; khoảng hở lớn nhất 141 ms |
| Camera 1/2/3/4 | MJPG 1280×720; 2.857/2.852/2.854/2.858 ảnh, 23,77–23,82 fps mỗi luồng; không có khoảng hở số thứ tự hay mẫu bị thay |
| LiDAR C1 | 1.203 vòng, 10,02 Hz, không có khoảng hở số thứ tự; max gap nhận 156 ms |
| Pi | 14/14 mẫu `throttled=0x0`, nhiệt độ 46,2–50,1°C, payload tổng ~49,55 Mbit/s (không tính SSH overhead) |
| ToF trước/phải | 194–201 / 231–242 mm, 2.398/2.398 bản ghi hợp lệ mỗi con |
| ToF sau/trái | 24–31 / 34–42 mm, cả hai có số thô 2.398/2.398; sau dưới vùng dùng, trái 290/2.398 hợp lệ (vật quá gần trong lượt này) |
| MT6701/BNO085 | 2.398/2.398 bản ghi có số; MT6701 chưa có nam châm, không dùng tốc độ ±148 mm/s; BNO085 gyro chưa kiểm trục gá |

Lượt này chứng minh giao tiếp đồng thời trong điều kiện bàn thử, không thay thế gá/hiệu chuẩn. Firmware 1.0 hiện không báo health riêng. Các cổng đã được giải phóng sau lượt đo. Bản ghi C1 thật: `runs/combined_readonly_soak_20261202_205658/c1_readonly_capture.npz`.

**Lượt mới nhất 20:42 — GPIO21/2, firmware AutoPark chỉ đo:** đã nhận **200/200 bản ghi trong 10 giây**, tần số 19,96 Hz, không mất/khung lỗi, khoảng hở lớn nhất 125 ms; trạng thái `DISARMED / NONE`. Khoảng cách là số liệu ở trạng thái bàn thử, chưa hiệu chuẩn theo thước.

| Cảm biến | Số đo | Bản ghi có số | Trong vùng sử dụng |
|---|---:|---:|---:|
| VL53L1X trước (0x30) | 186–193 mm | 200/200 | 200/200 |
| VL53L1X sau (0x31) | 45–55 mm | 200/200 | 200/200 |
| VL53L1X trái (0x32) | 33–39 mm | 200/200 | 0/200 (dưới 40 mm) |
| VL53L1X phải (0x33) | 226–231 mm | 200/200 | 200/200 |
| MT6701 | −129 đến +101 mm/s | 200/200 | Chưa dùng tốc độ thật: chưa có nam châm/hiệu chuẩn |
| BNO085 | −0,80 đến +0,69°/s | 200/200 | Có dữ liệu gyro; chưa gá/kiểm trục |

Log: `runs/all_sensors_gpio21_gpio2_20261202_204247.json`. Các phép hoán đổi module trước/sau đã chứng minh cả hai module từng đo được; quét với retry xác nhận đủ bốn địa chỉ (`runs/tof_gpio21_retry_20261202_203647.log`). Trái từng có số đo hợp lệ trong các lượt trước, số quá gần không đồng nghĩa mất kết nối. Giữ tất cả cờ nghiệm thu `ready=false` cho tới khi gá và kiểm chuẩn thật.

#### Lịch sử kiểm tra trước khi sửa XSHUT

Hai lượt kiểm tra ban đầu dùng [firmware kiểm tra cảm biến tạm thời](firmware/sensor_check/README.md), không phát xung ESC/servo. Laptop kết nối SSH với Pi qua Wi-Fi chia sẻ từ laptop. Hai lượt đọc liên tục 120 giây đều không mất bản ghi và Pi không báo thiếu áp (`throttled=0x0`). Lượt thứ hai nhận 393 bản ghi liên tiếp; khoảng giá trị trong bảng lấy sau 5 giây khởi động:

| Cảm biến | Kết quả | Trạng thái |
|---|---|---|
| VL53L1X trước | Không phản hồi I²C | Người dùng từng nghi hỏng; cần loại trừ dây/XSHUT/nguồn cục bộ trước khi thay |
| VL53L1X sau (0x31) | 247–308 mm, 384/384 bản ghi hợp lệ | Giao tiếp ổn định; cần kiểm độ chính xác với vật cố định |
| VL53L1X trái (0x32) | 121–128 mm, 384/384 bản ghi hợp lệ | Giao tiếp ổn định |
| VL53L1X phải (0x33) | 962–992 mm, 384/384 bản ghi hợp lệ | Giao tiếp ổn định |
| BNO085 | 2.348 sự kiện IMU trong lượt đo, khoảng 20 Hz; góc hướng dao động 0,4° | Giao tiếp và số đo tĩnh ổn định; chưa kiểm trục/hướng gá |
| MT6701 (0x06) | Đọc thành công 393/393 bản ghi | Giao tiếp ổn định; chưa có nam châm nên chưa đánh giá được góc, tốc độ hay quãng đường |

Log gốc được giữ trên máy trong `runs/sensor_check_20261202_160931.log` và `runs/sensor_check_20261202_161437.log`. Kết quả chỉ chứng minh giao tiếp và số đo trong trạng thái bàn thử, chưa phải nghiệm thu độ chính xác, gá lắp, firmware AutoPark chính hay khả năng chạy tự động.

### Kiểm tra firmware AutoPark chính trên ESP32 thật — 02/12/2026

Lượt kiểm lúc 17:00 này dùng env `esp32s3_16mb_sensor_only` cũ (driver và telemetry v1 của firmware chính, **tắt hoàn toàn PWM và không cấu hình chân ESC/servo**). App chọn **Cảm biến ESP32 → Firmware AutoPark chính**; không ARM. Đã sao lưu ứng dụng cũ trước khi chỉ thay vùng app ở 0x10000. Lần đầu cần chờ USB khởi động 3 giây trước HELLO. Sau khi đặt lại thời gian khởi tạo/đo ToF như firmware kiểm tra và cô lập con khởi tạo lỗi, đã thu 2.407 bản ghi trong 120,28 giây qua Pi; ~20 Hz, không mất bản ghi, bo luôn `DISARMED / NONE`. Kết quả này là lịch sử trước khi sửa lỗi XSHUT GPIO21/2.

| Cảm biến | Kết quả telemetry thực tế |
|---|---|
| VL53L1X trước | 0/2.407 bản ghi có số đo; chưa xác minh nguyên nhân module hay đấu nối |
| VL53L1X sau | 0/2.407 bản ghi có số đo; chưa phân biệt được ngoài tầm với vấn đề cảm biến, cần đặt vật chuẩn trước nó |
| VL53L1X trái | 2.407/2.407 bản ghi hợp lệ, 70–79 mm |
| VL53L1X phải | 2.407/2.407 bản ghi có số thô 6–20 mm, dưới vùng sử dụng 40 mm |
| MT6701 | 2.407/2.407 bản ghi tốc độ, −148 đến +158 mm/s; chưa gắn nam châm nên không dùng làm tốc độ thật |
| BNO085 | 2.407/2.407 bản ghi tốc độ quay; chưa gá/hiệu chuẩn trục |

Khoảng hở nhận bản ghi lớn nhất 437 ms; Pi từng thiếu áp trước thử, trong các mẫu nguồn đọc được của lượt này không còn cờ thiếu áp hiện tại (`0x50000` là cờ lịch sử), một truy vấn SSH riêng thất bại. Cần ổn định nguồn và Wi-Fi trước chạy thật. Log cục bộ: `runs/sensor_only_real_v2_20261202_170129.json`. Kết luận: giao thức chính và phần lớn đường dữ liệu đã được kiểm chứng thực tế, **chưa nghiệm thu cảm biến hoặc cho phép lái**.

### Kiểm tra tiếp sau khi hoàn thiện gá

Đọc [hướng dẫn đấu nối và pull-up](docs/LAP_RAP_DIEN_2D.md#cảm-biến-đấu-nối-đề-xuất) trước khi cấp nguồn. ESC vẫn ở GPIO4, servo vẫn ở GPIO5. Cảm biến dùng nguồn 3,3 V, không dùng BEC 6 V. Các bước kiểm tiếp sau khi nạp firmware AutoPark chính:

1. **Thử BNO085 trước.** Firmware env `esp32s3_16mb_pwm` đã có driver (30/11/2026, SPI, 100 Hz, chạy ở tác vụ riêng để không chặn vòng điều khiển). Ngắt pin ESC, chạy `python3 thu_bno085.py quay_90` trên Pi, xoay bo đúng 90° ngược chiều kim đồng hồ: phải ra khoảng +90°, sai dấu hay sai trục thì công cụ chỉ cờ `AP_IMU_*` cần đổi. Sau đó gá lên khung để đối chiếu hướng quay với C1 khi di chuyển xe bằng tay.
2. **Thử MT6701.** Firmware env `esp32s3_16mb_pwm` đã đọc MT6701 (30/11/2026) và báo tốc độ trong telemetry, ở chế độ **chỉ đo**: ga vẫn chạy mạch hở như trước. Trên Pi, chạy `python3 thu_mt6701.py doc` rồi quay bánh bằng tay: xe tiến phải ra tốc độ dương. Chạy `thu_mt6701.py ti_le`, đẩy xe đúng 1 m, rồi sửa `AP_MT6701_UM_PER_REV` theo gợi ý. Kiểm xong chiều và tỉ lệ mới đặt `AP_CLOSE_SPEED_LOOP=1` để vòng tốc độ dùng số đo. Tab Lái tay hiện tốc độ đo và quãng đường cộng dồn.
3. **Thử bốn VL53L1X.** Firmware env `esp32s3_16mb_pwm` đã có driver (thư viện Pololu; từ 02/12/2026 đặt I²C 100 kHz, chu kỳ đo 50 ms, ngân sách 33 ms theo firmware kiểm tra, chế độ ngắn tới ≈ 1,3 m). Khi một con khởi tạo lỗi, giữ XSHUT thấp để không xung đột địa chỉ của con kế tiếp. Nối từng con một trước, rồi đủ bốn con; đặt vật trước từng con và xem tab Cảm biến ESP32 để đối chiếu hướng. Hướng nào không có số đo hợp lệ thì hiện "—", không phải "trống".

Hệ điều hành của Pi nằm trên thẻ microSD. Thiết kế nguồn dùng USB-C ổn áp 5,1 V/3 A cho Pi, với giới hạn tổng tải USB trực tiếp là 1,2 A. Hub bốn camera cần nguồn riêng phù hợp. Cần đo độ trễ, tải USB và CPU với đủ thiết bị trước khi chốt FPS. Xem [hướng dẫn lắp và nguồn tham khảo](docs/LAP_RAP_DIEN_2D.md).

### Module MT6701 5 chân và cách gá nam châm

Module thực tế có các chân `VDD`, `GND`, `Analog/PWM`, `SCL` và `SDA`. Module không đưa ra chân `MODE` hay A/B. Bản vẽ cũ nối A/B và MODE là sai, đã bỏ.

<table>
  <tr>
    <td align="center"><img src="docs/images/mt6701-mat-truoc.jpg" alt="Mặt trước module MT6701 5 chân" width="280"><br>Mặt trước</td>
    <td align="center"><img src="docs/images/mt6701-mat-sau.jpg" alt="Mặt sau module MT6701 5 chân" width="280"><br>Mặt sau</td>
  </tr>
</table>

Cố định bo và gắn nam châm lên chi tiết quay. Canh trục nam châm qua tâm hình học của vỏ IC đen tại vị trí `U1`, với mặt nam châm song song mặt trên IC. MagnTek khuyến nghị nam châm trụ hai cực từ hóa theo đường kính **Ø6 × 2,5 mm**. Khe hở từ mặt nam châm đến mặt IC là **0,5–2 mm**, danh định **1 mm**, với lệch tâm tối đa **0,3 mm**. [Datasheet MagnTek, mục 6](https://www.magntek.com.cn/upload/pdf/202407/MT6701_Rev.1.8.pdf#page=9)

![Sơ đồ gá nam châm đồng trục với IC U1 trên module MT6701](docs/images/ga-nam-cham-mt6701.png)

Bắt đầu bằng lượt ướm trên bàn với pin ESC đã ngắt. Dán nam châm vào đầu trục và bắt bo lên giá đỡ riêng cố định với khung. Đặt miếng căn nhựa không từ tính dày khoảng **1 mm** giữa mặt nam châm và mặt trên `U1` để giữ khe trong lúc cố định gá. Khi gá đã chắc, rút miếng căn rồi xoay trục bằng tay để kiểm khe hở suốt hành trình.

![Cách dùng miếng căn nhựa tạm để chỉnh khe hở nam châm MT6701](docs/images/can-khe-ho-mt6701.png)

### IMU BNO085 để thử đo hướng thân xe

![Bo IMU BNO085 GY-BNO08X và hàng chân cắm](docs/images/gy-bno08x-imu.jpg)

Bo `GY-BNO08X` của xe dùng chip **BNO085** theo xác nhận của người lắp. Chọn SPI để tránh các vấn đề tương thích I²C của BNO08X với ESP32-S3. Sơ đồ trên dùng chân theo chức năng SPI của chip: ADO là MOSI, SDA là MISO; không nhầm với nhãn của các module SPI khác. Đã đọc được trên bo thật bằng firmware kiểm tra (02/12/2026), còn kiểm trục gá và driver trong firmware AutoPark chính. [Datasheet Ceva BNO08X, mục 1.2.4](https://www.ceva-ip.com/wp-content/uploads/BNO080_085-Datasheet.pdf#page=18)

### Kích thước MN300 đo thực

| Kích thước | Số đo | Mốc đo |
|---|---:|---|
| Chiều dài cơ sở | 210 mm | Tâm trục trước đến tâm trục sau |
| Bề rộng lớn nhất | 160 mm | Hai mép ngoài cùng của xe |
| Phần nhô trước | 37 mm | Tâm trục trước đến mũi xe |
| Phần nhô sau | 47 mm | Tâm trục sau đến đuôi xe |

Phần mềm dùng các số này qua [`configs/vehicle_measured.json`](configs/vehicle_measured.json). Góc lái tối đa 25,8° lấy từ điểm chặn servo đo ngày 27/11/2026. Giới hạn tốc độ trong tệp đó vẫn là giả định, chờ đo bằng MT6701.

![Sơ đồ kích thước MN300 đo thực](docs/images/kich-thuoc-mn300-do-thuc.png)

### Vị trí gá LiDAR C1 đo thực

Gốc tọa độ nằm trên mặt sàn, ngay dưới tâm trục sau.

| Trục | Số đo | Mốc đo |
|---|---:|---|
| `x` | 180 mm | Từ tâm trục sau về phía trước, đến tâm quay C1 |
| `y` | +30 mm | Từ đường tâm dọc của xe sang trái, đến tâm quay C1 |
| `z` | 160 mm | Từ mặt sàn lên mặt phẳng quét LiDAR |

Góc hướng của C1 cần được đo khi hiệu chuẩn. Tệp định vị `configs/dinh_vi_lidar_v0.json` đã ghi vị trí đo này (30/11/2026), hướng tạm lấy 0° nên vẫn để `measured: false` cho tới khi đo hướng.

![Sơ đồ vị trí gá LiDAR C1 đo thực trên MN300](docs/images/vi-tri-ga-lidar-c1-do-thuc.png)

### Hướng gá bốn camera

<img src="docs/images/bo-camera-usb.jpg" alt="Bo camera USB thực tế với ống kính và giắc trắng" width="300">

Thử đặt bo camera theo chiều dọc như sơ đồ, với đầu có ống kính ở trên, giắc trắng và dây hướng xuống sàn. Hướng mặt ống kính ra ngoài theo vị trí trong bảng.

Mở từng ô trong ứng dụng quan sát ở khung ảnh ngang **640×480**. Cầm giấy ghi **↑ TRÊN** trước ống kính, rồi xoay cả bo quanh trục ống kính từng 90° nếu cần, đến khi mũi tên trên màn hình chỉ lên. Đánh dấu cạnh trên của bo và cố định theo chiều vừa kiểm tra.

Chúc nhẹ thân camera xuống để nhìn được phần sàn sát xe. Hướng trái và phải tính theo chiều tiến của xe.

| Ô camera trong ứng dụng | Hướng đã xác nhận |
|---:|---|
| 1 | Trước |
| 2 | Sau |
| 3 | Trái |
| 4 | Phải |

Giữ từng camera ở cổng hub đã đối chiếu với ô hiển thị trong ứng dụng.

![Sơ đồ hướng gá bốn camera trên MN300](docs/images/huong-ga-bon-camera.png)

## Hiệu chuẩn Bird’s Eye View trên xe thật

![Ảnh ghép Bird’s Eye View từ bốn camera MN300 trước khi hiệu chuẩn](docs/images/bev-chua-hieu-chuan.jpg)

Mỗi camera dùng mô hình ống kính đo riêng (nội tham). Ảnh trên là mốc trước hiệu chuẩn. Tab BEV vẫn hiển thị hình chiếu ước lượng cho tới khi có ngoại tham. Khi có tệp rig `v1`, tab chiếu ảnh bốn camera về cùng mặt sàn để kiểm các đường nối. [Quy trình hiệu chuẩn camera](docs/PHAN_CUNG_VA_HIEU_CHUAN.md#hiệu-chuẩn-camera)

| Camera | Ảnh dùng khi tính nội tham | RMS chiếu lại (px) | Tệp 640×480 |
|---|---:|---:|---|
| 1 · Trước | 30/32 | 0,136 | [cam_p1.json](calibration/cam_p1.json) |
| 2 · Sau | 25/25 | 0,191 | [cam_p2.json](calibration/cam_p2.json) |
| 3 · Trái | 21/22 | 0,143 | [cam_p3.json](calibration/cam_p3.json) |
| 4 · Phải | 25/26 | 0,130 | [cam_p4.json](calibration/cam_p4.json) |

**Ngoại tham dùng bốn tờ A4 in mẫu ChArUco, không đo thước.** Cách cũ dùng bàn cờ trên tablet cộng thước đã bỏ, vì tọa độ nhập tay lệch tới 4–5 cm. Theo cách mới:

1. In [bốn tờ ChArUco](calibration/bang_in/to_ngoai_tham/to_ngoai_tham_A4_4trang.pdf) (trước, sau, trái, phải).
2. Đặt mỗi tờ sao cho mép tờ chạm lốp. Không cần nhập số đo nào.
3. Chụp mỗi camera một ảnh.
4. Chạy `autopark/perception/sheet_extrinsics.py solve` để giải tư thế bốn camera, kiểm chéo và ghi tệp rig.

Bộ giải đã đạt trên ảnh tổng hợp. **Đang chờ in tờ để chụp trên xe thật.** [Chi tiết](BAN_GIAO_CODEX.md)

### Vùng mù ở góc xe và AI tô

Luồng quan sát lấy ảnh 1280×720. Ở chế độ này camera dùng trọn chiều ngang cảm biến và nhìn ngang khoảng 98–102°, còn ở 640×480 camera cắt bớt 25% chiều ngang. Nội tham 1280×720 suy chính xác từ bản 640×480 (`fisheye_calib derive`).

Bốn camera gắn ở mép thân xe nên sát mỗi góc xe vẫn còn một hình nêm không camera nào thấy. Tab BEV cho mô hình LaMa vẽ tiếp mặt sàn vào vùng đó. LaMa chạy ở luồng nền trên GPU CUDA, mỗi lần khoảng 0,25 s.

**Vùng mù ở góc xe là do AI hoặc màu loang tô, không phải hình thật.** Ô **Sọc vùng AI vẽ** trên tab BEV bật hoặc tắt lớp sọc mảnh đánh dấu vùng đó (mặc định bật, app nhớ lựa chọn); dòng báo phía trên luôn ghi rõ. Ảnh BEV chỉ để người xem; lập đường và tìm vật cản không dùng nó.

Cài một lần:

```powershell
uv pip install --python .venv\Scripts\python.exe "onnxruntime-gpu[cuda,cudnn]>=1.20"
.\.venv\Scripts\python.exe -X utf8 -m autopark.perception.bev_inpaint download
```

Thiếu GPU, onnxruntime-gpu hoặc mô hình thì tab BEV tự tô màu loang như cũ.

Vùng mù được lấp theo thứ tự:

1. **Ảnh nhớ khi xe chạy.** Phần sàn camera đã thấy được dán vào một tấm ảnh cố định theo mặt đất, theo vị trí xe tính từ LiDAR (odometry khớp scan, khoảng 7 ms mỗi vòng). Khi một góc xe đi vào vùng mù, phần sàn đó lấy lại từ ảnh thật đã chụp. Dòng báo ghi tỉ lệ vùng mù đang dùng ảnh nhớ.
2. **AI (LaMa)** vẽ phần chưa từng thấy. LaMa xử lý 4 ô góc riêng, mỗi ô phóng lên khoảng 2 lần; chỗ giáp ảnh thật được trộn mềm.
3. **LiDAR canh.** Chỗ C1 thấy vật trong vùng mù thì tô cam thay vì vẽ sàn. LiDAR quét ở độ cao 16 cm, vật thấp hơn không được canh.

Gá LiDAR dùng cho phần này là số đo thật (x 180, y +30 mm), hướng tạm lấy 0°, cùng số với `configs/dinh_vi_lidar_v0.json` của bước định vị.

Ghi một lượt chạy để kiểm: trên tab Quan sát xe tích **Kèm camera** rồi bấm **Ghi LiDAR**, lái chậm, bấm **Dừng ghi**. Phát lại ra video:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m autopark.perception.bev_replay --recording runs\lidar_pi\chay_<giờ>.npz --out runs\bev\replay
```

## Kết quả bàn thử trên xe thật

Các lượt ngày 22/11/2026 thực hiện khi xe đứng yên và pin ESC đã ngắt, với firmware AutoPark build cho flash 16 MB, PWM tắt. Các lượt motor và servo ngày 24–25/11 chạy với bánh nhấc khỏi sàn.

| Hạng mục | Kết quả quan sát |
|---|---|
| Laptop và Pi | Đã đăng nhập SSH qua USB Gadget để cấu hình Pi, rồi kiểm tra lại SSH qua Wi-Fi khi Pi dùng sạc dự phòng. |
| USB Pi–ESP32 | Bản firmware AutoPark trả `HELLO_ACK` và telemetry `DISARMED`, `fault=NONE`. Cả 10 lượt mở lại phiên kiểm USB đều đạt. |
| Nguồn và thu dữ liệu tại Pi | Nguồn từ cổng USB laptop báo thiếu áp (`0x50005`). Sạc cắm tường 25 W cũng báo thiếu áp (người dùng xác nhận 30/11/2026), có thể do sạc PD chỉ cấp dòng thấp ở 5 V. Chỉ sạc dự phòng chạy ổn. Khi dùng sạc dự phòng, camera và C1 chạy đồng thời hơn 5 phút với ESP32 vẫn nối USB. Camera giải mã 8.784 khung MJPG 640×480 ở trung bình 29,28 fps. C1 đọc 2.984 vòng ở trung bình 10,02 Hz. Cả 199 lần lấy mẫu nguồn đều báo `throttled=0x0`. |
| Truyền qua Wi-Fi | Trong 45 giây, laptop nhận đủ 450/450 khung camera ở 10,00 fps và 452/452 vòng C1 ở 10,04 Hz. Số thứ tự hai luồng liên tục. Trung bình toàn phiên SSH là 3,06 Mb/s. Khoảng cách lớn nhất giữa hai mẫu nhận liên tiếp là 156 ms cho camera và 154 ms cho C1. |
| Kiểm hướng quan sát | Trong cửa sổ quan sát thử nghiệm trên laptop, người thử di chuyển hộp lần lượt ra trước, sang trái và sang phải xe. Ảnh camera và cụm điểm C1 đều thay đổi đúng phía theo quan sát. |
| Motor và servo (sketch `MN300_Bench_Test`) | Người dùng xác nhận ngày 24/11/2026: motor quay qua ESC (GPIO4) và servo đánh lái (GPIO5), servo lấy nguồn BEC 6 V của ESC và chạy ổn. Không có nhật ký số liệu. |
| Firmware AutoPark có PWM (env `esp32s3_16mb_pwm`) | Ngày 25/11/2026, bánh nhấc khỏi sàn, nạp từ Pi bằng `nap.sh`. Người dùng xác nhận đạt cả năm bước của `tools/thu_ban_pwm.py`: kết nối, servo trái/giữa/phải, tiến, lùi, và tự dừng khi ngừng gửi lệnh. Giới hạn thử bàn: ga 1375–1625 µs, servo 1200–1800 µs, lệnh hết hạn sau 200 ms. Không dùng E-stop theo thiết kế. Không lưu nhật ký số liệu. |

Trước lượt tự chạy trên sàn, cần:

- phản hồi tốc độ từ MT6701;
- bản đồ LiDAR của sa bàn;
- xác nhận tư thế xe bằng định vị LiDAR;
- kiểm mất luồng;
- đo quãng dừng. Xem [Kiểm thử và lộ trình](docs/KIEM_THU_VA_LO_TRINH.md) và [Phần cứng và hiệu chuẩn](docs/PHAN_CUNG_VA_HIEU_CHUAN.md).

## Hiện có và cần phát triển

| Hạng mục | Hiện có trong repository | Phần cần phát triển theo thiết kế mục tiêu |
|---|---|---|
| Tìm ô đỗ | Tìm khe vuông góc và song song trên bản đồ LiDAR, không giới hạn khoảng cách tới xe (`planning/slot_finder.py`). Nút "Tìm ô đỗ" trong giao diện vẽ các ô lên sa bàn để bấm chọn (`ui/slot_picker.py`). Mới thử trên LiDAR mô phỏng | Chạy trên bản đồ C1 ghi từ sa bàn thật |
| Thao tác và đích đến | Lập và bám đường trong ứng dụng; mô phỏng cua hẹp, lách vật cản, vào khe. Chạy kín mô phỏng từ quét LiDAR đến đỗ xong, lập đường chỉ trên bản đồ, chấm trong sa bàn thật (`simulation/slot_run.py`) | Thử trên xe thật sau khi có phản hồi MT6701 |
| Cảm nhận | Các khối camera/AI, LiDAR, hợp nhất vật cản và ước lượng tư thế. Cửa sổ quan sát nhận bốn camera và C1, lưu ảnh hiệu chuẩn và ghi bản quét C1 | Ngoại tham BEV bằng tờ in; đo tuổi dữ liệu bốn luồng và kiểm mất luồng trong ứng dụng |
| Thực hiện quỹ đạo | Bộ bám và xử lý dừng chạy trong ứng dụng hiện tại | Pi nhận quỹ đạo, định vị và bám đường cục bộ; giám sát vật cản và liên kết |
| Bo điều khiển | Giao thức và logic firmware có xử lý hết hạn lệnh; PWM ESC/servo đã chạy trên bàn thử (25/11/2026, bánh nhấc); driver MT6701, 4 × VL53L1X, BNO085 đã viết và biên dịch; 6 cảm biến phản hồi qua firmware thử chỉ đo GPIO21/2 (02/12/2026, 20:42) | Hoàn thiện gá/hiệu chuẩn, tích hợp mapping/retry mới vào firmware chính, kiểm phản hồi và watchdog trên xe |

Kết quả mô phỏng đã ghi nhận nằm trong [Kiểm thử và lộ trình](docs/KIEM_THU_VA_LO_TRINH.md). Kết quả đó chỉ áp dụng cho mô hình và bộ tình huống đã thử.

## Phân công trong kiến trúc mục tiêu

| Thiết bị | Công việc chính | Dữ liệu trao đổi |
|---|---|---|
| **Laptop** | Chạy AI trên ảnh từ bốn camera; hợp nhất dữ liệu cảm biến; nhận biết và chọn ô đỗ; lập và kiểm tra quỹ đạo | Nhận ảnh, dữ liệu LiDAR, tư thế và trạng thái từ Pi; gửi quỹ đạo cùng điều kiện thực hiện xuống Pi |
| **Pi 4 Model B · 8 GB trên xe** | Thu cảm biến; ước lượng vị trí và hướng xe; bám quỹ đạo theo phản hồi; chủ động yêu cầu dừng khi vùng chuyển động không an toàn hoặc dữ liệu/liên kết quá hạn | Nhận quỹ đạo qua Wi-Fi; gửi lệnh tốc độ/góc lái có hạn hiệu lực tới ESP32 qua USB ngắn; nhận phản hồi thật |
| **ESP32 trên xe** | Phát tín hiệu tới ESC và servo; đọc MT6701, BNO085 và bốn VL53L1X khi đã đấu nối; giám sát hạn lệnh và đưa cơ cấu về trạng thái dừng khi hết hạn | Nhận lệnh từ Pi; trả số đo và trạng thái lỗi về Pi |

**AI không phát lệnh lái trực tiếp.** Laptop gửi quỹ đạo để Pi thực hiện; Pi tự tính các nhịp điều khiển tại xe. Wi-Fi không phải đường truyền từng nhịp đánh lái từ laptop.

Laptop và Pi kết nối **Wi-Fi trong cùng mạng LAN**, có thể qua router hoặc điểm phát tại chỗ. **Không cần Internet hay 4G để vận hành cấu hình này.** 4G chỉ là lựa chọn truy cập từ xa về sau, chưa nằm trong cấu hình vận hành hiện tại.

Trên xe, LiDAR C1 dùng adapter USB nối Pi; bốn camera USB nối qua hub tới Pi; Pi nối ESP32 bằng cáp USB ngắn. Pi chuyển dữ liệu cần thiết lên laptop để xử lý AI và lập đường. Băng thông camera, độ trễ, khả năng cấp nguồn của hub và tải xử lý trên Pi còn cần đo khi tích hợp.

## Hai luồng chính

**Tính đường**

```
Camera, LiDAR
└── Pi: biết xe đang ở đâu
    └── Laptop: tìm ô trống → bạn chọn ô → tính đường → bạn xác nhận
        └── Pi: lái theo đường
            └── ESP32: ga, lái
                └── Xe vào ô, dừng
```

**Vật cản**

```
Thấy vật cản
├── LiDAR thấy
│   └── Pi dừng xe ngay
└── Chỉ camera thấy
    └── Laptop báo Pi → Pi dừng xe

Lỗi
├── Dữ liệu cũ, mất định vị, mất Wi-Fi → Pi dừng xe
└── Pi treo, đứt USB → ESP32 tự dừng

Sau khi dừng
└── Đứng yên → đo vị trí mới → tính đường mới → bạn xác nhận → chạy tiếp
```

Xe **không bao giờ tự chạy lại**. Đã làm trong mô phỏng: tìm ô, chọn ô, tính đường, lái theo đường. Chưa làm: chạy trên Pi và xe thật.

## Phần cứng và nguồn điện

Chi tiết linh kiện, chân GPIO đề xuất, đầu nối, điều kiện tương thích, cách gá phản hồi và trình tự kiểm tra được giữ tại [Lắp ráp điện 2D](docs/LAP_RAP_DIEN_2D.md). Đây là tài liệu cần đối chiếu trước khi đi dây.

Ba nhánh nguồn cần phân biệt:

- **Motor:** pin LiPo 2S cấp ESC QuicRun 1060; ESC cấp motor kéo.
- **Servo:** lấy nguồn từ BEC 6 V của ESC; đã chạy ổn trên bàn thử ngày 24/11/2026.
- **Pi và thiết bị USB:** Pi cần nguồn ổn áp riêng phù hợp model và tổng tải. **Không cấp Pi bằng BEC 6 V của ESC.** ESP32 dùng USB từ Pi theo thiết kế; nguồn cho hub/camera và khả năng cấp dòng của từng cổng phải được kiểm tra.

Bộ hình SVG và PNG mô tả bố trí trên xe. Tờ 02 vẽ dây từ bốn VL53L1X, MT6701 và BNO085 tới ESP32-S3, có nhãn GPIO, nguồn và GND theo chữ in trên bo thật. Đã cập nhật XSHUT theo lượt đo đủ sáu cảm biến lúc 20:42; **chưa hoàn thiện gá và nghiệm thu độ chính xác**.

![Thiết kế mục tiêu: linh kiện và các đầu nối](docs/hardware/wiring-v1/00-components.png?v=72823ecba26b)

*Nhận diện linh kiện và đầu nối; module, điện áp và cách gá chưa chốt phải được đối chiếu với thiết bị thực nhận.*

![Thiết kế mục tiêu: nguồn và kết nối các khối trên xe](docs/hardware/wiring-v1/01-system.png?v=0b9fc472083c)

*Nguồn Pi tách biệt với nhánh BEC cấp servo.*

![Thiết kế mục tiêu: USB, tín hiệu điều khiển và phản hồi](docs/hardware/wiring-v1/02-signal-feedback.png?v=a451b14fe1d3)

*C1 và hub bốn camera nối Pi; Pi nối ESP32 bằng USB ngắn. Bốn VL53L1X chung bus I²C 0; XSHUT trước GPIO21, sau GPIO2, trái GPIO18, phải 3V3. MT6701 ở bus I²C 1, BNO085 nối SPI. Mỗi dây tín hiệu chạy liên tục đến đúng chân ESP32; nguồn 3V3 (đỏ) và GND (đen) được chia nhánh có chấm nối. Giao cắt không chấm là hai dây riêng. Đã kiểm giao tiếp đủ sáu cảm biến, chưa nghiệm thu gá/đo thực.*

![Thiết kế sạc riêng cho pin LiPo 2S](docs/hardware/wiring-v1/03-charging.png?v=4ecf68ebfa6c)

*Sạc B3 dùng giắc cân bằng 2S khi pin đã tách khỏi ESC và mọi tải trên xe. Không chạy xe đồng thời với sạc.*

## Chạy mô phỏng hiện có

Từ thư mục gốc repository, trên Windows: chạy `cai_dat.cmd` một lần để tạo `.venv`, rồi `chay_app.cmd`. Mọi công cụ nằm trong **một cửa sổ AutoPark**, chọn ở thanh bên trái:

```
AutoPark
├── Đỗ xe ............. mô phỏng, tìm ô đỗ, tính đường, LiDAR thật
├── Kết nối xe ........ kết nối tới ESP32 qua Pi (hoặc mô phỏng), dùng chung cho các tab lái
├── Lái tay ........... vô lăng, giữ Space tiến, giữ W lùi, Esc dừng
├── Cảm biến ESP32 .... kiểm tra sáu cảm biến qua Pi; không bật lái
└── Quan sát xe ....... 4 camera + LiDAR qua Wi-Fi, ghi LiDAR
    └── thẻ Camera và C1, BEV, FSD beta (docs/FSD_BETA.md)
        (BEV/FSD beta có lớp quan sát ToF VL53L1X theo bố trí v1)
```

Các công cụ hiệu chuẩn và dữ liệu không còn trên thanh bên (01/12/2026), mở bằng dòng lệnh khi cần: `python -m autopark.ui.calib_app` (nội tham), `ui.roi_app` (ngoại tham, ROI), `ui.rig_app` (bộ camera, cần `.venv-train`), `ui.label_app` (gán nhãn), `ui.overhead_app` (camera trên cao). Ngoại tham bốn camera bằng tờ ChArUco dùng nút "Hiệu chuẩn camera" ở trang Quan sát xe.

Trang chỉ được dựng khi bấm tới; Quan sát xe được dựng sẵn nhưng từ 06/12 không tự mở luồng theo IP cũ trước khi người dùng yêu cầu Kết nối xe. Mở thẳng một trang: `run_app.py --page quan_sat_pi --host <IP Pi>`.

**Kết nối xe** (06/12/2026) là nơi chọn một IP duy nhất để nối cả app. Chọn **Xe thật (qua Pi)**, nhập IP Pi rồi bấm **Kết nối**: kết nối SSH/ESP32, HELLO và đọc telemetry, không ARM. Quan sát xe đồng bộ đúng IP đó và mở một luồng 4 camera + C1; Cảm biến ESP32, Lái tay, BEV/FSD sử dụng telemetry chung, không mở cổng ESP32 thứ hai. Đổi mạng thì sửa IP ở đây. Nếu một phiên đọc riêng thuộc app đang giữ cổng, app chờ nó nhả rồi tự mở kết nối chung. **Bật lái (ARM)** là thao tác riêng, không tự bật khi kết nối. Các tab mở tới là tự hiển thị số liệu liên quan; không cần bấm Bật lái, Bắt đầu đo, Kiểm kết nối bo hay bật ToF để đọc. Chọn **Mô phỏng** để thử khi không có xe.

**Lái tay** tự nhận kết nối chung, hiển thị trạng thái và số đo; chỉ điều khiển khi người vận hành bấm **Bật lái** và firmware cho phép. Space tiến, W lùi, nhả phím về 0; kéo vô lăng hoặc ← →; Esc DISARM. Không mở SSH riêng. Mỗi lệnh có hạn 150–250 ms, không tự bật lái khi mất/khôi phục kết nối.

**Cảm biến ESP32** tự hiển thị số đo và thống kê 120 giây từ kết nối chung (không cần bấm Bắt đầu đo hay nhập lại IP); khi ngắt/mất kết nối thì ẩn số cũ. Nếu chưa dùng kết nối chung, còn lựa chọn phiên đo riêng chỉ đọc cho firmware chính, ASCII cũ hoặc mô phỏng. Cấu hình 4 ToF trước/giữa đuôi/hai góc đuôi, BNO085, encoder quang A GPIO41/B GPIO42 chờ lắp, hồ sơ gá/hiệu chuẩn và lịch sử tách khỏi dữ liệu live. Không dùng dữ liệu MT6701 cũ làm TCRT5000. Hồ sơ [`configs/sensor_readiness.json`](configs/sensor_readiness.json) giữ `ready=false` cho tới nghiệm thu, dữ liệu không tự mở chốt. Không cần mở thêm cổng để xem trong lúc liên kết chung hoạt động.

**Firmware 1.1 (mã nguồn, chưa nạp lên ESP32 hiện tại):** giữ kích thước/giao thức wire v1, báo thêm health ToF ở bốn bit cao của mặt nạ. Có health nhưng khoảng cách không hợp lệ vẫn là chưa biết, không phải vùng trống. Health mất khi lỗi giao tiếp hoặc không có kết quả đo mới đã kiểm tra; bo firmware 1.0 không hỗ trợ thì hiện "Health chưa biết" và không được phép ARM tự động trên xe thật. Đã kiểm host/mô phỏng; timing I²C còn chờ đo trên bo sau khi gá xong.

**Quan sát xe** đồng bộ theo yêu cầu Kết nối xe: dùng đúng IP Pi chung, tái kết nối camera/C1 khi lỗi trong khi yêu cầu kết nối còn hiệu lực, ngắt cùng khi người dùng bấm Ngắt kết nối xe. Camera/C1 đi một luồng SSH riêng cần thiết, không mở lại ESP32. Lái tay, BEV/FSD và các tab số đo dùng cùng telemetry ESP32. Bản đồ LiDAR dùng chung luồng C1; vẫn có thể mở phiên xem riêng một cách rõ ràng khi chỉ muốn ghi map mà chưa kết nối ESP32. Thẻ còn Camera và C1, BEV, FSD beta.

**Kiểm ổn định đồng thời (CLI, chỉ đọc):** `python -m autopark.application.system_soak --pi <IP Pi> --giay 120 --ghi-lidar --out runs/soak_<ngay>`. Công cụ kiểm cổng đang dùng và nguồn trước khi mở; nếu app/phiên khác đang giữ bất kỳ thiết bị nào thì từ chối, không đóng phiên khác. Đo đúng packet giải mã của từng camera/C1, số thứ tự và gián đoạn nhận, telemetry ESP32, nguồn trước/sau. Chỉ ghi `.npz` C1 nếu yêu cầu, không ghi ảnh camera, không ARM. `system_soak.json` lưu số đo và tiêu chí quan sát (không phải chốt nghiệm thu xe thật).

**Bản đồ LiDAR** (07/12/2026: đã bỏ khỏi thanh bên; dựng bản đồ xem thử và phát lại định vị bằng `python -m autopark.application.lidar_mapping --recording <bản ghi>.npz`. Mô tả trang cũ, giao diện cập nhật 05/12/2026): toàn bộ bước xem thử trên một màn hình. Khi đã Kết nối xe, tự dùng **chung đúng phiên Quan sát xe** và hiện scan C1 trực tiếp trước khi dựng map, không nhập IP hay kết nối lần hai. Phiên chỉ làm map độc lập vẫn có thể nhập IP riêng. Không điều khiển xe. Đặt xe đứng yên, bấm ghi vị trí 15 giây; đếm ngược, lưu và thêm bản ghi thành công vào danh sách tự động. Di chuyển bằng tay đến từng vị trí tĩnh có vùng quét chồng lấp, ghi 3–4 vị trí, giữ lưới mặc định 4 cm và dựng bản đồ xem thử. Bản ghi thiếu dữ liệu/ngắt luồng không tự thêm. 30% vòng mỗi vị trí giữ lại để kiểm độ lặp lại. Nếu đạt, đặt C1 lại chỗ đầu và bắt đầu theo dõi trực tiếp; vị trí chỉ hiển thị khi mới và đáng tin cậy (3 vòng xác nhận), không nối qua mất khớp. Phần nâng cao giữ chức năng nhập/mở tệp bản đồ (kiểm SHA-256), chỉnh lưới 2/5 cm và replay độc lập/holdout. Bản đồ gốc là tâm C1 tương đối, luôn `session_ready=false` và chưa dùng tự đỗ khi thiếu mốc neo và hiệu chuẩn sa bàn. Kết quả ở `runs/lidar_maps/preview_*`. Từ bản ghi C1 **thật** 1.203 vòng của soak, lưới 4 cm và 2 cm đều khớp 8/8 vòng giữ lại; replay 356/358 công bố pose (2 vòng đầu xác nhận), 100% sau xác nhận. p95 tính toán 54,1 ms (4 cm) / 94,7 ms (2 cm); dùng 4 cm ưu tiên trực tiếp, 2 cm offline. Chưa có tham chiếu vị trí độc lập hay mốc neo sa bàn.

Hoặc trong PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe run_app.py scenarios/thao_tac_cua_hep.json
```

Có thể thay kịch bản bằng `scenarios/thao_tac_lui_vao_khe.json`. Trong giao diện, kéo đích tới vị trí và hướng mong muốn, tính thao tác, xem trước rồi xác nhận thực hiện trong mô phỏng. Cách chạy này chưa triển khai dịch vụ trên Pi hoặc điều khiển xe thật.

Để thử tự tìm ô đỗ, mở `scenarios/tim_khe_vuong_goc.json` hoặc `scenarios/tim_khe_song_song.json` và bấm **Tìm ô đỗ**. Bấm một ô để đặt đích; bấm lại để đổi lùi vào ↔ tiến vào. Chạy cả chuỗi từ quét LiDAR đến đỗ xong không cần giao diện:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m autopark.simulation.slot_run --scenario scenarios/tim_khe_vuong_goc.json --out runs/slot_run
```

![Giao diện mô phỏng cảnh cua hẹp](docs/images/giao-dien-cua-hep.png)

*Ảnh mô phỏng đường tiến/lùi và vùng thân xe quét qua. Giới hạn của các cảnh mẫu thuộc cấu hình mô phỏng, chưa phải thông số đã đo trên xe.*

## Cấu trúc thư mục

```
autopark/                 (gốc repository)
├── autopark/             mã Python
│   ├── application/      phiên đỗ, liên kết xe
│   ├── planning/         tìm ô, lập quỹ đạo
│   ├── control/          bộ bám đường
│   ├── simulation/       xe mô phỏng
│   ├── lidar/            đọc C1, bản đồ, định vị
│   ├── perception/       camera, BEV, AI
│   ├── fusion/           hợp nhất vật cản
│   ├── transport/        giao thức với ESP32
│   ├── rig/              cửa sổ quan sát, ghi dữ liệu từ Pi
│   ├── ui/               giao diện
│   └── …                 domain, geometry, safety, storage, video, evaluation
├── firmware/esp32_vehicle/   firmware ESP32
├── configs/              cấu hình xe, cảm biến, tham chiếu
├── calibration/          nội tham camera, tờ in hiệu chuẩn
├── scenarios/            sa bàn mẫu
├── datasets/             siêu dữ liệu bộ dữ liệu AI
├── docs/                 tài liệu, bản vẽ điện, hình
├── tests/                kiểm thử (pytest)
├── *.cmd                 cài đặt và chạy nhanh trên Windows
└── BAN_GIAO_CODEX.md     bàn giao: hiện trạng, việc còn lại
```

Chỉ có trên máy, không đưa lên git: `.venv/`, `runs/` (dữ liệu ghi, ảnh hiệu chuẩn), `anh_goc/` (ảnh chụp gốc).

## Đọc tiếp theo công việc

| Bạn muốn tìm hiểu | Tài liệu |
|---|---|
| Cách dữ liệu trở thành vật cản và yêu cầu dừng | [Luồng vật cản](docs/LUONG_VAT_CAN.md) |
| Cách chọn ô, tính đường và chạy một lượt | [Luồng tính đường](docs/LUONG_TINH_DUONG.md) |
| Cấu trúc các khối phần mềm | [Kiến trúc](docs/KIEN_TRUC.md) |
| Cách dùng, lưu và phát lại mô phỏng | [Vận hành](docs/VAN_HANH.md) |
| Đi dây, cấp nguồn và đối chiếu chân | [Lắp ráp điện 2D](docs/LAP_RAP_DIEN_2D.md) |
| Đo xe, gá và hiệu chuẩn cảm biến | [Phần cứng và hiệu chuẩn](docs/PHAN_CUNG_VA_HIEU_CHUAN.md) |
| Tab FSD beta (quét sa bàn, 3DGS) | [FSD beta và lịch sử hiển thị 3D](docs/FSD_BETA.md) |
| Việc đang làm và cách tiếp tục | [Bàn giao AutoPark](BAN_GIAO_CODEX.md) |
| Bằng chứng hiện có và các bước còn thiếu | [Kiểm thử và lộ trình](docs/KIEM_THU_VA_LO_TRINH.md) |
| Nguồn dữ liệu và điều kiện sử dụng | [Dữ liệu và giấy phép](docs/DU_LIEU_VA_GIAY_PHEP.md) |
