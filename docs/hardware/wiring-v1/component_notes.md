# Tham chiếu hình dạng và hợp đồng thư viện 2D

`components.py` tự vẽ SVG bằng hình học vector; không nhúng hoặc phát hành lại ảnh bên thứ ba. Hình dùng để nhận dạng linh kiện và ghép đường điện trên sơ đồ, không phải bản vẽ cơ khí theo tỉ lệ.

## API cho người ghép hình

```python
draw_component(kind, x, y, w=None, h=None, *, label=None, subtitle=None,
               port_labels=None, show_ports=True) -> str
component_ports(kind, x=0, y=0, w=None, h=None) -> dict[str, tuple[float, float]]
component_catalog_svg() -> str
```

- `NATIVE_SIZES[kind]` chứa kích thước thiết kế SVG.
- `PORT_SPECS[kind][port]` chứa `x`, `y`, `side`, `label`, `color`, `provisional` trong tọa độ gốc.
- `component_ports()` trả tọa độ tuyệt đối sau phép tịnh tiến/co giãn; dùng các giá trị này để nối dây.
- Vẽ dây ra khỏi các pad ESP32 sau khi vẽ thân bo để thấy đoạn dây ở sát pad.
- Mỗi linh kiện có các mốc chức năng ở mép hoặc ở đầu dây ngắn. Riêng các chân ESP32 được đặt tại pad J1/J3 của hình tham chiếu.
- `port_labels` thay chữ chú thích, không đổi tên khóa hoặc vị trí. `subtitle` tùy chọn nằm dưới cùng hộp hình; người ghép cần kiểm xem có đụng nhãn đầu cắm đáy hay không.
- Có thể dùng nhiều lần một `kind`: SVG không sinh ID trùng nhau, không cần stylesheet/gradient từ ngoài.

## Phân biệt dữ liệu đã thấy và dữ liệu tham chiếu

| Linh kiện | Cơ sở hình dạng | Điều chưa được hình xác nhận |
|---|---|---|
| Motor 280–60T | Ảnh xe thật, file kết thúc `e21cdef01d0662a6967b24660e555dde.jpg` | Giắc trắng hai chân phía motor chưa xác định tên/chuẩn chính xác; A/B là tên hai đường motor, không phải bảo đảm chiều tiến |
| Cụm lái ba dây | Ảnh toàn xe, file kết thúc `8b01c57c48141e46baf637dc70e85de5.jpg` | Hình servo minh họa vị trí vỏ/horn/cáp; điện áp, model, thứ tự chân và tầm xung thực chưa được xác minh |
| XL1986RT | Ảnh trực tiếp mặt linh kiện của bo gốc | Chỉ để nhận dạng bo được thay chức năng, không nối nó song song với ESC mới |
| ESP32-S3 DevKitC-1 | Bố cục bo và bảng J1/J3 trong tài liệu Espressif v1.0 | Mã N16R8 được người dùng xác nhận; chưa có ảnh rõ revision và silk của bo thực. ESC (GPIO4) và servo (GPIO5) đã chạy trên bàn thử 25/11/2026, nhưng PWM tắt trong firmware chỉ đo hiện tại. Giao tiếp các cảm biến đã thử với pin map dưới đây ngày 02/12/2026 |
| ESC 1060 Brushed | Hình dạng ESC 1060: tản nhiệt có cánh, tụ, công tắc, dây RC và hai đầu motor | SKU/hàng shop vẫn cần đối chiếu; không suy ra mức BEC hoặc mức logic chỉ từ hình dáng. Nguồn BEC 6 V chỉ tới servo (đã chạy trên bàn thử 24/11/2026); không tới ESP32 |
| Pin LiPo 2S | Pack chữ nhật với dây nguồn T và nhánh cân bằng ba dây | Chưa mua/chưa có ảnh pin thực; kích thước chỉ minh họa, không khẳng định vừa khay xe |
| B3 Pro | Vỏ hộp, ba LED, ổ AC và cổng 2S/3S theo hướng dẫn B3 Pro | Vị trí cổng có thể khác theo phiên bản; luôn đọc nhãn 2S trên sạc. B−/BM/B+ trên hình là thứ tự điện chức năng, không xác nhận hướng nhìn vào giắc của hàng mua |
| MT6701 (tốc độ; bỏ MT6701 góc lái 29/11/2026) | Ảnh module thực nhận (`docs/images/mt6701-mat-truoc.jpg`, `mt6701-mat-sau.jpg`): bo đen vuông, 4 lỗ vít, IC U1 SOIC-8, R1, R2, C1, một hàng 5 chân J1 | Chữ chân theo chữ in mặt sau: VDD, GND, Analog/PWM, SCL, SDA. Không có chân MODE, Z hay A/B. **Đã thử đọc I²C; chưa gắn nam châm/hiệu chuẩn tốc độ** |
| BNO085 (GY-BNO08X) | Ảnh bo (`docs/images/gy-bno08x-imu.jpg`): bo tím, hai lỗ vít, hàng 10 chân, pad BOOT | Chữ chân: VCC, GND, SCL, SDA, ADO, CS, INT, RST, PS1, PS0. **Đã có dữ liệu qua SPI; chưa gá/hiệu chuẩn trục** |
| VL53L1X | Module 6 chân VIN, GND, SCL, SDA, GPIO1, XSHUT | **Bốn module đã phản hồi**. Hướng lắp, vùng mù, độ chính xác, điện áp logic/pull-up thực trên breakout vẫn phải kiểm tra. Chân GPIO1 trên module là ngắt, không nối |
| LiDAR C1 | Đầu quét tròn trên đế vuông có góc bo tròn | Dùng nguyên cáp C1 và adapter USB tương ứng; hình không diễn giải từng chân riêng của cáp |
| Hub / camera / máy tính | Hình tham chiếu chung, giữ phong cách vector cũ | Laptop chỉ nối Wi-Fi với Pi; bốn camera qua hub tới Pi. Hub cũ chưa xác minh DC-in; chọn hub có nguồn phù hợp và kiểm không cấp ngược VBUS về Pi |
| Raspberry Pi | PCB xanh, SoC, hàng chân và cổng USB để nhận dạng loại máy tính đơn bo | Pi 4 Model B RAM 8 GB, microSD 64 GB. Mốc USB/nguồn là chức năng, không khẳng định vị trí cổng của Pi cụ thể; cấp nguồn qua cổng đúng model, không suy ra cấp qua header GPIO |
| DC–DC Pi / DC–DC hub | Giữ phong cách module vector của thư viện, hai khối nguồn riêng | Chưa chọn hay đo phần cứng. Đầu vào chịu toàn dải 2S; Pi cần 5 V ổn áp đúng yêu cầu model/tải, hub cần điện áp/cực/dòng đúng DC-in được hãng hỗ trợ; hai đầu ra dương không ghép song song, không dùng BEC 6 V |

## Chân ESP32 tham chiếu

Mặt trước bo, anten phía trên và USB phía dưới; dãy J1 nằm bên trái, J3 bên phải. Số hàng header dưới đây theo tài liệu hãng, không phải số GPIO thay thế cho số chân:

| Chức năng | GPIO/tên chân | Header - hàng |
|---|---|---:|
| ESC_CTRL | GPIO4 | 4 |
| SERVO_CTRL | GPIO5 | 5 |
| Nguồn cảm biến | 3V3 | 1 hoặc 2 |
| 4 × VL53L1X SDA/SCL (chung) | GPIO6/GPIO7 | 6/7 |
| VL53L1X trước XSHUT #1 | GPIO21 | J3-18 |
| VL53L1X sau XSHUT #2 | GPIO2 | J3-5 |
| VL53L1X trái XSHUT #3 | GPIO18 | J1-11 |
| VL53L1X phải XSHUT #4 | 3V3 (dây hiện trạng) | J1-1 hoặc J1-2 |
| MT6701 SDA/SCL | GPIO8/GPIO9 | 12/15 |
| BNO085 CS/MOSI/SCK/MISO | GPIO10/11/12/13 | 16/17/18/19 |
| BNO085 INT/RST/PS0 | GPIO14/15/16 | 20/8/9 |
| GND chung | GND | 22 |

Xem [bảng đấu dây và pull-up](../../LAP_RAP_DIEN_2D.md#cảm-biến-đấu-nối-đề-xuất). BNO085 PS1 nối 3V3; Analog/PWM của MT6701 và GPIO1 của VL53L1X không nối.

GPIO21 in số 21, nằm giữa GPIO47 và GPIO20; GPIO2 cạnh GPIO1 trên hàng J3. XSHUT trước hiện dùng LOW 60 ms rồi thả Hi-Z, chờ ≥20 ms và thử lại với pull-up module đã thấy lúc quét; không ép HIGH vào chân này. XSHUT phải giữ nối 3V3 như hiện trạng, firmware đổi địa chỉ con phải từ 0x29 sang 0x33 trước. Ngắt nguồn trước khi sửa dây; không mặc định sơ đồ điện áp breakout khác giống module hiện có.

Hai đầu USB phải nhận dạng theo silk/chức năng trên bo thật. Cổng native USB đi tới USB của ESP32-S3, còn USB–UART đi qua chip cầu USB/UART. Không hoán đổi tên chỉ dựa vào kiểu đầu micro-USB/USB-C hoặc vị trí trên một bo sao chép.

Nguồn tham chiếu sơ đồ chân: [Espressif ESP32-S3-DevKitC-1 v1.0](https://documentation.espressif.com/esp-dev-kits/en/latest/esp32s3/esp32-s3-devkitc-1/user_guide_v1.0.html). Tài liệu ghi các GPIO35–37 của biến thể có bộ nhớ Octal không dùng làm I/O ngoài; thiết kế này không sử dụng chúng.

Các nguồn hình dạng/chức năng khác: [Hobbywing QuicRun 1060](https://www.hobbywingdirect.com/products/quicrun-10-brushed-esc), [hướng dẫn B3 Pro](https://www.rc-factory.cz/assets/docs/da21c8a03bc75ae73c4b5362c3acef7c/1321-1/b3-pro-manual.pdf), [SLAMTEC RPLIDAR C1](https://www.slamtec.com/en/c1/spec), [MT6701 của MagnTek](https://www.magntek.com.cn/136/108). Ảnh xe người dùng chỉ được đọc làm tham chiếu; thư viện không chép ảnh đó vào SVG.

Không vẽ thêm nút dừng khẩn, phần tử ngắt động lực hay cầu chì: người dùng đã yêu cầu bỏ các mục đó. Bốn VL53L1X được thêm vào sơ đồ ngày 29/11/2026. Hình thể hiện lựa chọn của người dùng, không phải xác nhận hệ thống có đường ngắt động lực độc lập.

Bản catalogue ngày 14/11/2026 có **17 loại hình linh kiện** (một hình camera dùng bốn lần trong sơ đồ). Danh sách `CATALOG_KINDS` và ngày `DESIGN_DATE` trong mã là nguồn chung cho catalogue, footer, spec và manifest; số hàng/kích thước catalogue được tính tự động. Bo XL1986RT chỉ để nhận dạng phần cất riêng, không thuộc mạng hoạt động. Nguồn servo lấy từ BEC có điều kiện tương thích 6 V; hai bộ nguồn mới dành riêng Pi và hub, không phải nguồn servo rời.

Tham chiếu yêu cầu nguồn: [Raspberry Pi — Power supply](https://www.raspberrypi.com/documentation/computers/getting-started.html#power-supply). Pi 4 đã chốt; nguồn USB-C 5,1 V/3 A, cáp, tải C1/ESP qua USB và nguồn hub vẫn phải chọn/đo. Tổng tải USB trực tiếp Pi 4 tối đa 1,2 A. Hình không chứa ảnh chụp gốc và không dùng ImageGen.
