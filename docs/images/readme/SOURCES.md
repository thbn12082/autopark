# Nguồn của sơ đồ lắp mạch

Bản vẽ ngày 08/12/2026 đối chiếu **mã và hồ sơ hiện có**, không phải một lượt đo điện/thông mạch mới. Hai tờ là cùng một hệ thống, không phải hai ESP32 khác nhau.

Nhãn vị trí ToF cập nhật 10/12/2026 theo [dò từng cảm biến](../../GAN_VI_TRI_TOF_20261210.md) và [bảng kênh](../../../configs/tof_channels.json). Đường dây giữ nguyên; thứ tự 21/2/18/3V3 trong firmware là thứ tự kênh lịch sử, không phải trước/sau/trái/phải hiện tại.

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

## Bộ ảnh và ca minh họa C1-NEAR-01

[Báo cáo ca và nguồn ảnh](showcase/evidence.json) ghi checksum dữ liệu và kết quả của chính phiên được chụp. [Bộ dựng tài liệu](capture_showcase.py) dùng mã UI/Session hiện tại, không mở SSH/serial hoặc điều khiển phần cứng; không sửa production để nhập replay.

- **Ca FSD 2D/3D:** dữ liệu C1 thực đã ghi trong `c1_dung_yen_20261208_205355_293758.npz`; bản đồ tương đối. Đích đặt tay trong hệ xe là (−0,45; +0,28 m; −50°), không phải bằng chứng tự nhận diện ô. FSD nhận cùng Session/bản đồ/goal. Xe ảo được chạy đến `COMPLETED`; kết quả và dung sai lấy từ RunReport, không dùng ngưỡng kiểm thử thay số đo.
- **Ảnh động:** lấy 32 mốc từ lượt preview SIM; WebP gộp các khung giống nhau và giữ thời lượng. Nhịp phát đã rút gọn. Xe trắng ở mốc quét, xe tím là xe ảo. Đây là sơ đồ phối cảnh từ C1, chiều cao tấm chỉ minh họa, không phải 3DGS hoặc số đo chiều cao.
- **Đỗ xe:** kịch bản mô phỏng `thao_tac_cua_hep.json`, độc lập với phiên C1.
- **Kết nối / Lái tay:** dùng kết nối mô phỏng có sẵn của ứng dụng, không Pi hoặc bo thật, không bật lái.
- **Cảm biến:** 100 mẫu đầu trong log ESP32 đứng yên `sensor_only_samples.jsonl` ngày 08/12; thống kê ở đồng hồ bản ghi. Nguồn MT6701, firmware 1.4; sáu cờ nghiệm thu vẫn chưa đạt. Không ghép các mẫu này vào ca C1.
- **Camera / BEV:** bốn ảnh thử bàn `runs/bev/20261129-720/cam_p1.jpg` đến `cam_p4.jpg`, được người dùng lưu trong dự án. Chúng không đồng bộ với C1 08/12. BEV dùng cấu hình ghép hiện có và tắt AI tạo vùng mù trong công cụ chụp; vùng màu loang có sọc là phần minh họa, không phải ảnh đo. Ảnh không xác nhận hiệu chuẩn cơ khí hiện tại.

Ứng dụng chạy thật vẫn chỉ nhận C1 live từ kết nối chung, không có nút nạp bản ghi. Gallery có nhãn NGOẠI TUYẾN/MÔ PHỎNG ngay trong ảnh. Dữ liệu gốc nằm trong `runs/` cục bộ; các ảnh và báo cáo cần để đọc README đã nằm trong Git.
