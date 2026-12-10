# Bản vẽ 2D kết nối AutoPark · bản lưu 02/12/2026

> **Bản lịch sử.** Vị trí ToF và trạng thái gá bên dưới đã thay đổi. Dùng [sơ đồ lắp dây hiện tại](../../images/readme/wiring-sensors.png), [sơ đồ nguồn](../../images/readme/wiring-power.png) và [mapping 10/12](../../../configs/tof_channels.json). Bộ này được giữ để đối chiếu bản vẽ cũ, không phải hướng dẫn dây hiện tại.

> Bản này lưu thiết kế lịch sử. Sơ đồ hiện tại: [cảm biến / Pi / camera](../../images/readme/wiring-sensors.svg), [nguồn / motor / servo](../../images/readme/wiring-power.svg). Trạng thái cũ bên dưới không thay thế hồ sơ 08/12/2026.

Các bản vẽ thể hiện kiến trúc mục tiêu **Laptop ↔ Wi-Fi LAN ↔ Raspberry Pi trên xe ↔ USB ngắn ↔ ESP32**. Laptop chạy AI trên bốn camera, fusion, chọn ô và lập quỹ đạo; Pi thu cảm biến, định vị, bám quỹ đạo và dừng vật cản cục bộ; ESP32 nhận lệnh chấp hành và dừng khi lệnh hết hạn; ESC (GPIO4) và servo (GPIO5) đã chạy trên bàn thử. C1 và hub bốn camera nối USB về Pi. Tờ 02 vẽ từng dây liên tục theo sơ đồ cảm biến hiện tại: bốn VL53L1X chung I²C 0 (SDA GPIO6, SCL GPIO7), MT6701 tốc độ trên I²C 1 (GPIO8/9) và BNO085 qua SPI (GPIO10–16); góc lái suy từ xung servo, không có MT6701 ở cơ cấu lái. Nguồn 3V3 đỏ và GND đen chia nhánh có chấm nối. Giao cắt không chấm không nối điện.

| VL53L1X | XSHUT hiện tại | Địa chỉ sau khởi tạo |
|---|---|---|
| Trước #1 | GPIO21 (J3-18) | 0x30 |
| Sau #2 | GPIO2 (J3-5) | 0x31 |
| Trái #3 | GPIO18 (J1-11) | 0x32 |
| Phải #4 | Nối 3V3 như dây hiện trạng | 0x33 |

GPIO1 trên **module VL53L1X** là chân ngắt, để trống. Firmware chỉ đo đã thử với XSHUT trước GPIO21: kéo LOW 60 ms, thả Hi-Z (đã thấy pull-up module), chờ ≥20 ms và thử lại khi chưa phản hồi. Không cấp 5 V hoặc ép HIGH vào chân XSHUT trước; cần đối chiếu sơ đồ breakout/module trước khi thay dây. Con phải XSHUT giữ nối 3V3 như cấu hình thực tế, khởi tạo và đổi sang 0x33 trước khi thả các con còn lại từ 0x29.

**Đã thử giao tiếp cả sáu cảm biến trên bàn (02/12/2026):** 200/200 khung, 20 Hz, không mất khung/lỗi giao tiếp; ToF trước/sau/phải có số đo hợp lệ, con trái 33–39 mm dưới ngưỡng sử dụng. MT6701 có dữ liệu nhưng chưa gắn nam châm, BNO085 có dữ liệu nhưng chưa gá/hiệu chuẩn. PWM motor/servo tắt ở firmware đang thử.

Pin 2S cấp ESC; BEC 6 V cấp servo (đã chạy trên bàn thử 24/11/2026), không cấp Pi hoặc ESP32. Pi 4 Model B RAM 8 GB, thẻ microSD 64 GB, chạy bằng pin dự phòng riêng qua cổng USB-C. Sạc B3 giữ chế độ pin tách khỏi toàn bộ xe.

Đây là **thiết kế mục tiêu**, với dây cảm biến đã thử giao tiếp trên bàn; chưa nghiệm thu hệ điện, cơ khí hay chạy xe thật. Phần mềm đã tự tìm ô đỗ trên bản đồ LiDAR; Pi bám quỹ đạo chưa triển khai. Dừng khi hành lang có vật cản không an toàn, dữ liệu cũ hoặc mất liên kết; không tự chạy lại. Laptop lập lại từ pose mới đo khi xe đã dừng, rồi cần xác nhận lượt chạy mới. 4G chỉ là tùy chọn về sau.

| Tờ | PNG để xem | SVG để phóng to |
|---|---|---|
| Linh kiện và điểm nối | [00-components.png](00-components.png) | [00-components.svg](00-components.svg) |
| Nguồn và chấp hành | [01-system.png](01-system.png) | [01-system.svg](01-system.svg) |
| Tín hiệu, phản hồi và USB | [02-signal-feedback.png](02-signal-feedback.png) | [02-signal-feedback.svg](02-signal-feedback.svg) |
| Sạc pin tách khỏi xe | [03-charging.png](03-charging.png) | [03-charging.svg](03-charging.svg) |

[Hướng dẫn lắp và các điều kiện cần xác minh](../../LAP_RAP_DIEN_2D.md) · [Ghi chú kiểm tra bản dựng](REVIEW.md) · [Nguồn hình linh kiện](component_notes.md)

## Dựng lại

Từ thư mục dự án Python `autopark/`:

```powershell
.\.venv\Scripts\python.exe docs/hardware/wiring-v1/render_png.py
```

Script dựng lại SVG, xuất PNG ở tỷ lệ 2×, kiểm XML/QtSvg, kích thước và ảnh không rỗng, rồi ghi `export_manifest.json` với hash. `--no-rebuild` bỏ qua dựng lại ba sơ đồ mạch; bảng linh kiện vẫn được dựng lại. Dùng `--scale 1.5` để đổi độ phân giải. Không mở thiết bị hoặc gọi mạng.

`components.py` chứa hình linh kiện và tọa độ pad; `build_wiring.py` ghép các dây và ghi `wiring_spec.json`. Netlist và hình là kiểm tra nhất quán của thiết kế, không phải mô phỏng điện hay bằng chứng phần cứng tương thích. Ảnh gốc người dùng không được nhúng hoặc xuất bản trong bộ tệp này.
