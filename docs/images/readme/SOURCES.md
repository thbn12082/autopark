# Nguồn của sơ đồ lắp mạch

Bản vẽ cập nhật ngày 13/12/2026 đối chiếu **mã và hồ sơ hiện có**, không phải một lượt đo điện/thông mạch mới. Hai tờ là cùng một hệ thống, không phải hai ESP32 khác nhau.

[Sơ đồ vị trí](rig.svg) dùng thông số C1 và ngoại tham camera đã đo.

- [Tờ cảm biến / Pi / camera](wiring-sensors.svg) · [Tờ nguồn / chấp hành](wiring-power.svg).
- [Firmware đang cấu hình](../../../firmware/esp32_vehicle/platformio.ini): ESC GPIO4, servo GPIO5; GPIO8/9 để trống.
- [Driver và chân SPI](../../../firmware/esp32_vehicle/src/main.cpp): BNO085 SCK12, MISO13, MOSI11, CS10, INT14, RST15, PS0/WAKE16; PS1 lên 3V3.
- [Hồ sơ cảm biến](../../../configs/sensor_readiness.json): BNO085; cờ hiệu chuẩn không phải điều kiện Bật lái tay.
- [Nguồn và thử hệ thống](../../CHUAN_BI_TU_DO_20261208.md): quan sát 120 s đạt sau khởi động tuần tự, ESC tắt; chưa chứng minh tải motor/servo.
- Nhánh ESC/BEC/servo theo [hồ sơ lắp điện và thử bàn](../../LAP_RAP_DIEN_2D.md); nguồn Pi/hub riêng theo cập nhật của người lắp. Không vẽ các DC–DC và pack LiPo dự kiến như thiết bị đã xác nhận. Điện áp BEC 6 V là thông số tham chiếu trong hồ sơ; model/định mức servo chưa xác minh hoàn chỉnh.

Mạch không dùng encoder hoặc cảm biến dò line. Góc lái hiển thị suy từ xung servo; thanh mức ga không phải vận tốc đo.

## Hình linh kiện

Các bo trên sơ đồ là vector nhận diện dựa trên thư viện hình của dự án, dùng cùng phong cách ảnh mẫu người dùng. Đầu nối phải đọc theo tên chân, không đo vị trí trên hình để suy pinout carrier khác.

- [Carrier GY-BNO08X](../gy-bno08x-imu.jpg): ảnh tham chiếu đã có trong dự án; SCL/SDA/ADO là SCK/MISO/MOSI khi chạy SPI.
- [Espressif DevKitC-1](https://docs.espressif.com/projects/esp-idf/en/v4.4.3/esp32s3/hw-reference/esp32s3/user-guide-devkitc-1.html): tham chiếu bo ESP32-S3; sơ đồ vẽ USB native/CDC tới Pi.
- [Ảnh Raspberry Pi 4](assets/raspberry-pi-4.jpg): **Laserlicht**, [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Raspberry_Pi_4_Model_B_-_Top.jpg), [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Bản thumbnail do Wikimedia cung cấp, không sửa nội dung. Ảnh nhận diện model, không chứng minh dung lượng RAM của chiếc bo chụp.

## Kiểm tra bản vẽ

[Netlist](assembly-netlist.json) lưu từng đầu dây cảm biến và hash nguồn. Bộ dựng kiểm 9 GPIO theo firmware, kiểm mọi đầu dây SPI/3V3/GND khớp vị trí chân trên hình. PNG và SVG có cùng nội dung.

## Bộ ảnh và ca minh họa C1-NEAR-01

[Báo cáo ca và nguồn ảnh](showcase/evidence.json) ghi checksum dữ liệu và kết quả của chính phiên được chụp. [Bộ dựng tài liệu](capture_showcase.py) dùng mã UI/Session hiện tại, không mở SSH/serial hoặc điều khiển phần cứng; không sửa production để nhập replay.

- **Ca FSD 2D/3D:** dữ liệu C1 thực đã ghi trong `c1_dung_yen_20261208_205355_293758.npz`; bản đồ tương đối. Đích đặt tay trong hệ xe là (−0,45; +0,28 m; −50°), không phải bằng chứng tự nhận diện ô. FSD nhận cùng Session/bản đồ/goal. Xe ảo được chạy đến `COMPLETED`; kết quả và dung sai lấy từ RunReport, không dùng ngưỡng kiểm thử thay số đo.
- **Ảnh động:** lấy 32 mốc từ lượt preview SIM; WebP gộp các khung giống nhau và giữ thời lượng. Nhịp phát đã rút gọn. Xe trắng ở mốc quét, xe tím là xe ảo. Đây là sơ đồ phối cảnh từ C1, chiều cao tấm chỉ minh họa, không phải 3DGS hoặc số đo chiều cao.
- **Đỗ xe:** kịch bản mô phỏng `thao_tac_cua_hep.json`, độc lập với phiên C1.
- **Kết nối:** dùng kết nối mô phỏng có sẵn của ứng dụng, không Pi hoặc bo thật.
- **Lái tay và Cảm biến** cập nhật 13/12. Lái tay chưa kết nối. BNO085 dùng bản ghi trên xe khi ESC tắt. [Hồ sơ ảnh](showcase/imu_evidence.json) thay cho hai ảnh cũ. Bộ dựng hỗ trợ `--imu-only`.
- **Camera / BEV:** bốn ảnh thử bàn `runs/bev/20261129-720/cam_p1.jpg` đến `cam_p4.jpg`, được người dùng lưu trong dự án. Chúng không đồng bộ với C1 08/12. BEV dùng cấu hình ghép hiện có và tắt AI tạo vùng mù trong công cụ chụp; vùng màu loang có sọc là phần minh họa, không phải ảnh đo. Ảnh không xác nhận hiệu chuẩn cơ khí hiện tại.

Ứng dụng chạy thật vẫn chỉ nhận C1 live từ kết nối chung, không có nút nạp bản ghi. Các ảnh ca C1 có nhãn NGOẠI TUYẾN/MÔ PHỎNG; ảnh Lái tay/Cảm biến mới được chú thích trong README và hồ sơ ảnh. Dữ liệu gốc nằm trong `runs/` cục bộ.
