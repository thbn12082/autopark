# Nguồn của sơ đồ lắp mạch

Bản vẽ ngày 08/12/2026 đối chiếu **mã và hồ sơ hiện có**, không phải một lượt đo điện/thông mạch mới. Hai tờ là cùng một hệ thống, không phải hai ESP32 khác nhau.

- [Tờ cảm biến / Pi / camera](wiring-sensors.svg) · [Tờ nguồn / chấp hành](wiring-power.svg).
- [Firmware đang cấu hình](../../../firmware/esp32_vehicle/platformio.ini): ESC GPIO4, servo GPIO5; ToF SDA6/SCL7, XSHUT21/2/18/3V3; MT6701 SDA8/SCL9.
- [Driver và chân SPI](../../../firmware/esp32_vehicle/src/main.cpp): BNO085 SCK12, MISO13, MOSI11, CS10, INT14, RST15, PS0/WAKE16; PS1 lên 3V3.
- [Hồ sơ cảm biến](../../../configs/sensor_readiness.json): sáu cảm biến đã gá và có dữ liệu; các cờ nghiệm thu vẫn chưa đạt.
- [Bố trí ToF hiện tại](../../../configs/tof_mounts_v1.json): mũi, giữa đuôi, hai góc đuôi. Tọa độ/hướng chưa đo lại.
- [Nguồn và thử hệ thống](../../CHUAN_BI_TU_DO_20261208.md): quan sát 120 s đạt sau khởi động tuần tự, ESC tắt; chưa chứng minh tải motor/servo.
- Nhánh ESC/BEC/servo theo [hồ sơ lắp điện và thử bàn](../../LAP_RAP_DIEN_2D.md); nguồn Pi/hub riêng theo cập nhật của người lắp. Không vẽ các DC–DC và pack LiPo dự kiến như thiết bị đã xác nhận. Điện áp BEC 6 V là thông số tham chiếu trong hồ sơ; model/định mức servo chưa xác minh hoàn chỉnh.

Mạch dùng MT6701, không dùng TCRT5000. Góc lái suy từ xung servo. Cấu hình PWM không có E-stop phần cứng; vẫn cần hoàn tất điều kiện nghiệm thu trước chạy thật.

## Hình linh kiện

Các bo trên sơ đồ là vector nhận diện dựa trên thư viện hình của dự án, dùng cùng phong cách ảnh mẫu người dùng. Đầu nối phải đọc theo tên chân, không đo vị trí trên hình để suy pinout carrier khác.

- [MT6701 mặt sau](../mt6701-mat-sau.jpg), [mặt trước](../mt6701-mat-truoc.jpg): ảnh module người dùng cung cấp.
- [Carrier GY-BNO08X](../gy-bno08x-imu.jpg): ảnh tham chiếu đã có trong dự án; SCL/SDA/ADO là SCK/MISO/MOSI khi chạy SPI.
- [Espressif DevKitC-1](https://docs.espressif.com/projects/esp-idf/en/v4.4.3/esp32s3/hw-reference/esp32s3/user-guide-devkitc-1.html): tham chiếu bo ESP32-S3; sơ đồ vẽ USB native/CDC tới Pi.
- [Ảnh Raspberry Pi 4](assets/raspberry-pi-4.jpg): **Laserlicht**, [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Raspberry_Pi_4_Model_B_-_Top.jpg), [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Bản thumbnail do Wikimedia cung cấp, không sửa nội dung. Ảnh nhận diện model, không chứng minh dung lượng RAM của chiếc bo chụp.

## Kiểm tra bản vẽ

[Netlist](assembly-netlist.json) lưu từng đầu dây cảm biến và hash nguồn. Bộ dựng kiểm 16 GPIO theo firmware, kiểm mọi đầu dây I²C/SPI/XSHUT/3V3/GND khớp vị trí chân trên hình. PNG và SVG có cùng nội dung.

Hai ảnh ứng dụng được chụp ngoại tuyến từ mã hiện tại. Đỗ xe là mô phỏng; Quan sát xe chờ live, không nhập bản ghi hoặc giả dữ liệu xe.
