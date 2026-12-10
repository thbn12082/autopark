# Gán vị trí ToF · 10/12/2026

**Dò lại bằng cách người vận hành bịt riêng từng mắt cảm biến.** Trái/phải tính khi nhìn từ đuôi về đầu xe.

| Vị trí thực | Địa chỉ I²C | XSHUT | Kênh trên dây (0–3) | Số thô lúc bịt |
|---|---|---|---:|---:|
| Giữa mũi / trước | **0x33** | **3V3** | 3 | 12–16 mm |
| Giữa đuôi | **0x32** | **GPIO18** | 2 | 8–13 mm |
| Góc đuôi trái | **0x30** | **GPIO21** | 0 | 11–16 mm |
| Góc đuôi phải | **0x31** | **GPIO2** | 1 | 16–21 mm |

Số dưới 40 mm chỉ dùng nhận diện kênh đang bịt, **không phải hiệu chuẩn khoảng cách**. Một lượt bịt góc phải ảnh hưởng đồng thời ba kênh đã bị loại; dùng lượt đo lại khi chỉ một kênh đọc rất gần.

Ứng dụng dùng thứ tự logic **trước → giữa đuôi → góc trái → góc phải**. [Bảng gán chung](../configs/tof_channels.json) đổi từ kênh trên dây theo `[3, 2, 0, 1]`, ngay sau giải mã ở cổng ESP32 thật. Khoảng cách và cờ health cùng đổi vị trí. Vì vậy tab cảm biến, FSD 2D/3D, BEV và chốt ToF nhận cùng một thứ tự. Mô phỏng, bo ảo socket và giải mã protocol thuần giữ nguyên; không hoán đổi lần nữa tại lớp vẽ.

**Không đổi dây hoặc nạp firmware.** Các tên `FRONT/REAR/LEFT` trong macro firmware là tên kênh lịch sử, không còn mô tả vị trí gá hiện tại. Kích thước/hướng gá trong `tof_mounts_v1.json` vẫn là giả định; sáu cờ nghiệm thu vẫn false.

Đã đọc kiểm sau cập nhật và đối chiếu **80/80 khung thật**: dữ liệu raw và dữ liệu logic khớp bảng gán, cờ lỗi không chuyển nhầm kênh; không lỗi truyền/mất khung. Chỉ gửi HELLO/PING, bo DISARMED. Log hiệu chuẩn mới và `link.json` ghi bảng gán; công cụ capture có `--raw-tof` để dò kênh trực tiếp khi cần.

Trong lượt đối chiếu: trước 74–79 mm, giữa đuôi 98–103 mm, góc trái 605–613 mm; góc phải vẫn phản hồi nhưng không có khoảng cách hợp lệ. **484 kiểm thử riêng biệt đạt** sau đối chiếu bộ 481 bài và 22 bài hợp đồng mapping (có bài trùng giữa hai lượt); không bỏ qua bài nào.

Nhãn/số đo trong log cũ là theo gán cũ, không dùng chúng để kết luận cảm biến ở vị trí nào bị hỏng. Ví dụ kênh 0x31 từng được ghi “giữa đuôi” thực tế đang ở góc đuôi phải. Giữ nguyên các log này và thêm bằng chứng dò mới tại `runs/tof_position_20261210/`.

**Mở lại ứng dụng hoặc kết nối lại xe** để phiên đang mở nhận bảng gán mới. Sơ đồ [SVG](images/readme/wiring-sensors.svg) / [PNG](images/readme/wiring-sensors.png) đã cập nhật tên vị trí theo đúng dây hiện có.
