# Kiểm tra bộ bản vẽ điện 2D AutoPark

Ngày cập nhật: **02/12/2026**. Revision: **`pi4_tof4_enc_imu_v9`**.

## Thay đổi so với `pi4_tof4_enc_imu_v8`

- Cập nhật XSHUT VL53L1X trước từ GPIO1 sang GPIO21 (J3-18), sau từ GPIO17 sang GPIO2 (J3-5), trái giữ GPIO18 (J1-11), phải nối 3V3 như dây hiện trạng. Cả hai chân mới ở hàng J3 bên phải, đi dây trên hai tuyến riêng, không trùng đường USB.
- SCL/SDA I²C 0 vẫn GPIO7/GPIO6. Địa chỉ vận hành đã thấy khi quét: 0x30/0x31/0x32/0x33 (phải được đổi sang 0x33 trước khi nhả XSHUT các con còn lại). GPIO1 trên module là ngắt, không nối.
- Firmware kiểm tra trước GPIO21 dùng kéo LOW 60 ms rồi thả Hi-Z với pull-up module và chờ ≥20 ms trước khi khởi tạo, thử lại khi chưa phản hồi. Đã có đủ bốn địa chỉ I²C.
- Lượt đọc cuối 02/12: 200/200 khung ở 20 Hz, không mất khung/lỗi giao tiếp, cả sáu cảm biến phản hồi. ToF trước/sau/phải có khoảng cách hợp lệ; trái 33–39 mm dưới tầm sử dụng. MT6701 chưa gắn nam châm. Chưa gá/hiệu chuẩn cảm biến, chưa nghiệm thu xe thật, PWM motor/servo tắt trong firmware thử hiện tại.

## Thay đổi so với `pi4_sensors_routed_v7`

- **Bỏ MT6701 ở cơ cấu lái**: góc lái suy từ độ rộng xung servo (điểm chặn đo 27/11/2026). Loại hình `mt6701_steer` bỏ khỏi thư viện.
- **Thêm bốn VL53L1X** (bo 6 chân `VIN`, `GND`, `SCL`, `SDA`, `GPIO1`, `XSHUT`) trước, sau, trái, phải, chung I²C 0 (SDA GPIO6, SCL GPIO7) vẽ bằng hai đường chia nhánh có chấm nối. XSHUT #1 → GPIO1 (hàng chân phải của DevKitC-1), #2 → GPIO17, #3 → GPIO18, #4 → 3V3 (giữ 0x29); GPIO1 của cảm biến để trống. Thứ tự theo `tof_mm[0..3]` và `configs/tof_mounts_v0.json`.
- MT6701 tốc độ giữ I²C 1 (GPIO8/9); BNO085 giữ SPI (GPIO10–16).

Đây là kiểm tra tài liệu và ảnh thiết kế, không phải nghiệm thu điện hoặc chạy xe thật.

## Thay đổi so với `pi4_sensors_unwired_v5`

- **Tờ 02 đi dây liên tục** (v7): xoay hai MT6701 và BNO085 để hàng chân hướng về ESP32. Mỗi dây tín hiệu có tuyến riêng, nguồn 3V3 và GND là hai đường chia nhánh có chấm nối. Không đổi bản đồ GPIO của v6; không dùng nhãn rời để thay đường dây.
- **MT6701 vẽ lại theo module thực nhận**: bo đen, một hàng 5 chân `VDD`, `GND`, `Analog/PWM`, `SCL`, `SDA` theo chữ in mặt sau. Bản cũ vẽ module 6 chân có `MODE`, `Z/CSN`, A/B và nối #1 vào GPIO6/7 (MODE, Z lên 3V3), #2 vào GPIO8/9 theo A/B (MODE về GND). Module thật không có các chân đó nên cách nối cũ sai và đã bỏ.
- **Thêm BNO085** (bo GY-BNO08X, 10 chân `VCC`, `GND`, `SCL`, `SDA`, `ADO`, `CS`, `INT`, `RST`, `PS1`, `PS0`).
- **Thêm dây cảm biến đề xuất vào tờ 2**: MT6701 #1 dùng I²C 0 (SDA GPIO6, SCL GPIO7), #2 dùng I²C 1 (SDA GPIO8, SCL GPIO9), địa chỉ mặc định 0x06 trên mỗi bus. Analog/PWM không nối. BNO085 dùng SPI (CS GPIO10, ADO/MOSI GPIO11, SCL/SCK GPIO12, SDA/MISO GPIO13, INT GPIO14, RST GPIO15, PS0/WAKE GPIO16, PS1 3V3). Nguồn 3V3 và GND chung. Chưa đấu thử; kiểm pull-up theo hướng dẫn điện.
- ESC (GPIO4), servo (GPIO5) và BEC 6 V cấp servo vẽ nét liền: đã chạy trên bàn thử 24–25/11/2026.
- Pi 4 Model B RAM 8 GB (bản cũ ghi 4 GB).

## Các phép kiểm của bản dựng

| Hạng mục | Phép kiểm |
|---|---|
| Danh mục | 18 mục hình; một MT6701 module 5 chân, một BNO085, một hình VL53L1X và một hình camera, mỗi loại dùng bốn lần |
| Netlist | Cổng tồn tại, GPIO không trùng hoặc đụng USB/flash/strapping; tất cả chân cảm biến có net hoặc ghi NC; hai I²C riêng; PS1 vào 3V3, PS0 tới GPIO16 có pull-up |
| Tuyến dây tờ 02 | 12 dây tín hiệu có polyline liền tới đúng hai pad; bốn đường chia nhánh (3V3, GND, SDA 0, SCL 0) tới đúng chân ESP32 và module; kiểm tọa độ đầu dây sau khi xoay bo |
| Giao tiếp | 7 cáp USB, một cáp C1 gốc và Wi-Fi |
| Nguồn | BEC dương chỉ tới servo; hai DC–DC không nối song song đầu ra; USB Pi 4 có giới hạn tổng 1,2 A |
| Ảnh | Dựng lại bốn tờ từ mã SVG; kiểm XML, kích thước PNG |

## Những phần vẫn phải xác minh

Kiểm cách đấu MT6701, BNO085 và bốn VL53L1X trên bo thật (cả đổi địa chỉ qua XSHUT, tổng pull-up I²C 0), nguồn/pull-up, driver, cách đo tốc độ, vị trí gá và nam châm, quan hệ góc cảm biến–góc bánh; nguồn Pi/cáp/tải USB, nguồn hub/chống cấp ngược; dòng servo khi chạy trên sàn; tải motor, nhiễu và sụt áp; hiệu chuẩn LiDAR/camera và băng thông bốn luồng.

Nguồn: [MagnTek MT6701 Rev.1.8](https://www.magntek.com.cn/upload/pdf/202407/MT6701_Rev.1.8.pdf), [Raspberry Pi — phần cứng và nguồn](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html). Chi tiết lắp ở [hướng dẫn điện](../../LAP_RAP_DIEN_2D.md).
