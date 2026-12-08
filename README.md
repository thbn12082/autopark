# AutoPark

Ứng dụng nghiên cứu đỗ xe cho xe mô hình MN300: tìm ô, chọn tư thế đích, lập đường tiến/lùi và xem trước chuyển động. Giao diện Python/Qt dùng chung kết nối với Raspberry Pi và ESP32-S3.

**Trạng thái đối chiếu ngày 08/12/2026: đã đọc được hệ cảm biến và chạy mô phỏng; chưa nghiệm thu tự đỗ trên xe thật.** Sáu cảm biến đã gá nhưng vẫn `ready=false`. Hướng gá LiDAR, hiệu chuẩn vận tốc/góc lái, bản đồ neo mốc và quãng dừng còn cần xác minh.

![FSD beta hiện tại, phát lại bản ghi C1 và chọn ô trên bản đồ](docs/images/current/fsd-beta.png)

*Ảnh chụp từ mã hiện tại bằng bản ghi C1 ngày 08/12; không kết nối hoặc điều khiển xe khi tạo ảnh. Xe 3D là hình minh họa theo kích thước mặt bằng của xe.*

## Trạng thái hiện tại

| Hạng mục | Đã có | Giới hạn còn lại |
|---|---|---|
| Kết nối chung | Một lần kết nối tại **Kết nối xe**, các trang dùng cùng Pi/telemetry | Kết nối không tự ARM hoặc cho phép tự đỗ |
| Cảm biến ESP32 | 4 × VL53L1X, MT6701 và BNO085 đã gá, đã ghi nhận dữ liệu | Đã gá/đọc được chưa đồng nghĩa đã hiệu chuẩn |
| Tốc độ bánh | **MT6701 + nam châm**, I²C1, nguồn tốc độ duy nhất | Chưa nghiệm thu dấu tiến/lùi và tỉ lệ quãng đường; không dùng TCRT5000 |
| Quan sát | 4 camera USB qua hub nguồn riêng, LiDAR C1, BEV và FSD beta | ToF là lớp hiển thị riêng; không tự suy vùng trống hay hợp nhất vào bản đồ |
| Đỗ xe / FSD | Tìm ô, chọn kiểu đỗ, đặt đích gần, tính đường, xem trước xe ảo | Bản đồ C1 tương đối chưa đủ điều kiện chạy thật |
| Firmware đã quan sát trên bo | **1.4**, PWM mạch hở, `AP_CLOSE_SPEED_LOOP=0` | Tốc độ đặt không phải tốc độ thực đã hiệu chuẩn |

Nguồn trạng thái: [hồ sơ cảm biến](configs/sensor_readiness.json), [gá và chốt định vị C1](configs/dinh_vi_lidar_v0.json), [bằng chứng đã xuất bản](docs/verification/current-state.json).

## Chạy nhanh trên laptop

Dự án khai báo **Python ≥3.11**; đợt kiểm hiện tại dùng **Python 3.12.10 trên Windows**. Ví dụ PowerShell, dành cho Python 3.12 đã cài:

```powershell
git clone https://github.com/thbn12082/autopark.git
cd autopark
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[lidar,dev]"
.\.venv\Scripts\python.exe run_app.py
```

Extra `lidar` cung cấp OpenCV và pyserial mà giao diện cần; `dev` phục vụ kiểm thử. Mô phỏng và FSD sơ đồ CPU không cần Pi, CUDA hoặc mô hình AI. Các chức năng camera cục bộ/AI có phụ thuộc bổ sung trong [pyproject.toml](pyproject.toml); mô hình và dữ liệu lớn không đi kèm repository.

Chọn một kịch bản khác:

```powershell
.\.venv\Scripts\python.exe run_app.py --scenario scenarios/tim_khe_vuong_goc.json
```

Ứng dụng có năm trang:

| Trang | Công việc |
|---|---|
| **Đỗ xe** | Chọn đích, tìm ô, lập đường, mô phỏng và xem trước |
| **Kết nối xe** | Chọn Pi hoặc chế độ mô phỏng; quản lý kết nối chung |
| **Lái tay** | Thao tác lái và dừng, dùng kết nối chung |
| **Cảm biến ESP32** | Số đo, tuổi dữ liệu, trạng thái gá/hiệu chuẩn; nút Chi tiết xem chân và thống kê |
| **Quan sát xe** | Camera và C1, Nhìn từ trên (BEV), FSD beta |

![Trang Đỗ xe hiện tại trong mô phỏng](docs/images/current/parking.png)

*Ảnh mô phỏng kịch bản `thao_tac_cua_hep.json`. Sa bàn mặc định phủ khung nhưng giữ tỷ lệ: lăn chuột zoom, giữ chuột phải/giữa để kéo, nút căn cảnh chuyển về xem toàn bản đồ.*

## Kết nối xe và sử dụng FSD beta

1. Cấp nguồn hệ quan sát, để xe đứng yên. Laptop và Pi phải liên lạc được qua mạng, SSH đã cấu hình. Vào **Kết nối xe**, nhập IP hiện tại của Pi và bấm kết nối.
2. **Cảm biến ESP32**, **Lái tay** và **Quan sát xe** dùng kết nối chung; không mở thêm cổng ESP32 bằng công cụ khác cùng lúc. Quan sát khởi động C1 trước rồi lần lượt camera. Đọc dữ liệu không tự bật lái.
3. Trong **Quan sát xe → FSD beta**, bấm **Tìm ô đỗ** để dùng các vòng C1 vừa nhận khi xe đứng yên; hoặc **Bản đồ LiDAR…** để nạp bản ghi `.npz`.
4. Chọn **Ô đỗ** và **Kiểu đỗ**: tiến vào/lùi vào với ô vuông góc, song song với ô song song. Hoặc bật **Đặt đích gần**, bấm vị trí và kéo để chọn hướng đầu xe.
5. Bấm **Tính đường → Xem trước**. Đường xanh là tiến, cam là lùi; xe ảo màu tím. Các lựa chọn và trạng thái đồng bộ với trang Đỗ xe.
6. Nút **Chạy xe ảo** dành cho mô phỏng. Nhánh qua bo hiển thị **Yêu cầu START** và vẫn phải vượt các chốt sẵn sàng/định vị. **DỪNG** hủy tính đường/xem trước hoặc gọi cùng lối dừng của phiên đang chạy.

FSD beta là tên giao diện thử nghiệm của dự án. Bản đồ dựng từ bản ghi C1 có gốc tương đối; chưa neo mốc thì không đủ `session_ready`. Vùng LiDAR chưa thấy (UNKNOWN) vẫn chặn đường. Xem [hướng dẫn FSD](docs/FSD_BETA.md) và [vận hành](docs/VAN_HANH.md).

## Kiến trúc đang chạy

![Kiến trúc hiện tại: laptop lập và bám đường, Pi thu/chuyển dữ liệu, ESP32 đọc cảm biến và xuất PWM](docs/images/current/architecture.svg)

- **Laptop:** giao diện Qt, quản lý Session, dựng bản đồ, tìm ô, lập đường và bộ bám quỹ đạo; gửi tham chiếu qua kết nối tới xe.
- **Raspberry Pi 4:** thu camera/C1 và chuyển dữ liệu qua Wi-Fi/SSH; làm cầu nối USB tới ESP32. Bộ bám hiện chưa được chuyển xuống Pi.
- **ESP32-S3:** đọc cảm biến, trả telemetry, xử lý lệnh có thời hạn và xuất PWM ESC/servo trong bản PWM.

Bộ lập đường thử nối Reeds–Shepp trực tiếp, lattice/Hybrid A* tiến–lùi, RRT-Connect/Reeds–Shepp và Hybrid A* mịn. Đường được kiểm vùng quét thân xe và chạy thử bộ bám trước khi nhận. Ngân sách mặc định là 8 giây; timeout không chứng minh đích vô nghiệm. Mã: [portfolio](autopark/planning/portfolio.py), [Session](autopark/application/session.py), [bộ bám](autopark/control/tracker.py).

## Phần cứng và đấu nối

| Thành phần | Cấu hình hiện tại |
|---|---|
| Xe MN300 | Dài 294 mm, rộng 160 mm, cơ sở 210 mm; nhô trước/sau 37/47 mm |
| Máy tính trên xe | Raspberry Pi 4 Model B, RAM 8 GB |
| Bo điều khiển | ESP32-S3 N16R8; ESC QuicRun 1060 và servo lái |
| Cảm biến | MT6701 tại bánh, BNO085, 4 VL53L1X; LiDAR C1 và 4 camera USB |
| Nguồn quan sát | Pi và hub camera có nguồn riêng; tải khi motor/servo chạy chưa nghiệm thu |

Kích thước phần mềm lấy từ [vehicle_measured.json](configs/vehicle_measured.json). Góc lái telemetry suy từ xung servo, không có cảm biến đo góc lái riêng. Chu vi quy đổi MT6701 hiện là `232478 µm/vòng`, chiều `-1`; đây chưa phải hiệu chuẩn quãng đường trên sàn.

![Sơ đồ đấu nối hiện tại của ESP32-S3, MT6701, BNO085 và bốn ToF](docs/images/current/wiring.svg)

| Thiết bị | Bus/chân ESP32-S3 | Địa chỉ / chân bổ sung |
|---|---|---|
| ToF trước, `tof_mm[0]` | I²C0: SDA6 / SCL7 | `0x30`, XSHUT GPIO21 |
| ToF giữa đuôi, `tof_mm[1]` | Chung I²C0 | `0x31`, XSHUT GPIO2 |
| ToF góc sau trái, `tof_mm[2]` | Chung I²C0 | `0x32`, XSHUT GPIO18 |
| ToF góc sau phải, `tof_mm[3]` | Chung I²C0 | `0x33`, XSHUT nối 3V3 theo hiện trạng |
| MT6701 | I²C1: SDA8 / SCL9 | `0x06`; Analog/PWM không nối |
| BNO085 | SCK12, MISO13, MOSI11, CS10 | INT14, RST15, PS0/WAKE16; PS1 nối 3V3 |
| ESC / servo | GPIO4 / GPIO5 | PWM; GND tín hiệu chung |

Cảm biến dùng 3V3 và GND chung. Tên chân BNO085 trên carrier: SCL→SCK, SDA→MISO, ADO→MOSI. Đây là sơ đồ kết nối hiện tại; cần đối chiếu carrier thực tế, đặc biệt XSHUT nối 3V3, trước khi thay/đấu module khác. Không đưa BEC 6 V vào đường 3V3. Chi tiết: [lắp ráp điện](docs/LAP_RAP_DIEN_2D.md), [cấu hình firmware](firmware/esp32_vehicle/platformio.ini).

![Bố trí ToF ở mũi và ba vị trí đuôi, cùng vị trí LiDAR đã đo](docs/images/current/sensor-layout.svg)

Bốn ToF hiện ở **giữa mũi, giữa đuôi, góc đuôi trái và góc đuôi phải**. Tọa độ/hướng trong [tof_mounts_v1.json](configs/tof_mounts_v1.json), gồm góc ±145°, vẫn là giả định cần đo lại. LiDAR có vị trí đã đo `(x,y,z)=(180,30,160) mm` tính từ trục sau; yaw 0° chưa được đo, nên cờ `mount.measured` vẫn false.

## Firmware

Hai môi trường được dùng hiện nay:

| Môi trường PlatformIO | Phiên bản báo | Công dụng |
|---|---|---|
| `esp32s3_16mb_sensor_only` — mặc định | 1.3 | Chỉ đọc cảm biến, không cấu hình chân ESC/servo, không PWM |
| `esp32s3_16mb_pwm` | 1.4 | PWM mạch hở, đọc MT6701; bản đã được ghi nhận nạp trên xe ngày 08/12 |

Build chỉ biên dịch, không nạp vào xe:

```powershell
.\.venv\Scripts\python.exe -m pip install platformio
.\.venv\Scripts\python.exe -m platformio run -d firmware/esp32_vehicle -e esp32s3_16mb_sensor_only
.\.venv\Scripts\python.exe -m platformio run -d firmware/esp32_vehicle -e esp32s3_16mb_pwm
```

Trên Windows, đặt bản build ở đường dẫn **không dấu**, ví dụ `C:\src\autopark`: toolchain Xtensa hiện lỗi khi đường dẫn chứa tiếng Việt. Bản PWM đặt `AP_CLOSE_SPEED_LOOP=0` và không dùng đầu vào E-stop cứng (`AP_PIN_ESTOP=-1`). Không bật vòng tốc độ hoặc thay cờ nghiệm thu chỉ vì build thành công. Xem [phần cứng và hiệu chuẩn](docs/PHAN_CUNG_VA_HIEU_CHUAN.md).

## Kiểm chứng và việc còn lại

Đợt đối chiếu README ngày 08/12/2026:

- **334 bài Python đạt, 1 bài cần GPU thật được bỏ qua**, trên 31 tệp kiểm tra liên quan thay đổi. Đây là tập kiểm có chọn lọc, không phải toàn bộ repository.
- Build thành công cả bản cảm biến 1.3 và PWM 1.4 từ bản sao nguồn ở đường dẫn ASCII; không flash, không ARM, không gửi lệnh chạy.
- Vẽ lại sơ đồ theo cấu hình và chụp giao diện hiện tại. Ảnh Đỗ xe là mô phỏng; ảnh FSD phát lại C1, không phải trạng thái online của xe.

Bằng chứng phần cứng gần nhất được giữ trong báo cáo ngày 08/12: sau khởi động tuần tự, lượt 120 s thu **2.400 mẫu ESP32**, bốn camera khoảng 23,8 fps và C1 khoảng 10 Hz; lượt xác minh mã chính 60 s thu 1.200 mẫu. Không ghi nhận thêm lỗi nguồn/USB ở hai lượt này, với **ESC tắt và không lệnh chuyển động**. Lượt khởi động đồng thời trước đó đã gặp thiếu áp/quá dòng USB; chưa xác nhận nguồn khi có tải động lực. Xem [báo cáo thử khi ESC tắt](docs/CHUAN_BI_TU_DO_20261208.md).

Trước tự đỗ thật vẫn cần:

1. Kiểm dấu và hiệu chuẩn quãng đường MT6701; đo quan hệ ga–vận tốc, góc bánh, độ trễ và quãng dừng.
2. Đo tọa độ/hướng, khoảng cách chuẩn ToF; kiểm trục/dấu BNO085 và yaw gá C1.
3. Dựng bản đồ neo mốc tại khu thử, đối chiếu vị trí độc lập và hoàn tất các chốt START.
4. Xử lý các mục phần mềm còn mở: bỏ qua vật gần đã có trên bản đồ trong ToF guard, kiểm sai số tại điểm đổi chiều, và tính độc lập của bộ chấm tự đỗ. Lỗi duyệt Reeds–Shepp/cache đã được sửa sau đợt [đánh giá thuật toán](docs/DANH_GIA_THUAT_TOAN_20261208.md).

[Bản tổng hợp kiểm chứng và hash nguồn](docs/verification/current-state.json) được đưa lên GitHub. Log/bản ghi thô trong `runs/` chỉ nằm cục bộ, không có trong bản clone; số đo ổn định hay mô phỏng đạt không thay thế nghiệm thu xe thật.

Chạy kiểm thử Python trên máy, không nối phần cứng:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

## Mã nguồn và tài liệu

| Đường dẫn | Nội dung |
|---|---|
| [autopark/ui](autopark/ui) | Giao diện, kết nối chung, FSD và xem cảm biến |
| [autopark/application](autopark/application) | Session, công cụ quan sát/kiểm chứng và tiền kiểm |
| [autopark/planning](autopark/planning) / [control](autopark/control) / [safety](autopark/safety) | Tìm đường, bám quỹ đạo và chốt dừng |
| [autopark/lidar](autopark/lidar) / [perception](autopark/perception) | Bản đồ, định vị và các lớp quan sát |
| [firmware/esp32_vehicle](firmware/esp32_vehicle) | Firmware chính MT6701/ToF/BNO085 |
| [configs](configs) / [scenarios](scenarios) / [tests](tests) | Cấu hình, tình huống và kiểm thử |

Đọc theo công việc: [FSD beta](docs/FSD_BETA.md) · [Vận hành](docs/VAN_HANH.md) · [Lắp điện](docs/LAP_RAP_DIEN_2D.md) · [Hiệu chuẩn](docs/PHAN_CUNG_VA_HIEU_CHUAN.md) · [Nghiệm thu](docs/NGHIEM_THU_XE_THAT.md).

Các báo cáo có ngày trong `docs/` giữ bằng chứng và phạm vi của từng lượt thử; README này mô tả trạng thái đã đối chiếu hiện tại. Hình mới được tạo bằng [render_current.py](docs/images/render_current.py); [metadata ảnh](docs/images/current/capture.json) ghi rõ nguồn mô phỏng/phát lại.
