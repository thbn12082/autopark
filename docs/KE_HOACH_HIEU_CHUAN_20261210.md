# Chuẩn bị kiểm xe và hiệu chuẩn · 10/12/2026

**Đã kiểm liên lạc và dữ liệu khi ESC tắt; chưa hoàn tất hiệu chuẩn chuyển động.** Người vận hành đã xác nhận ESC tắt và Pi kết nối lại. Firmware đọc trực tiếp là **1.5**; bản **1.6 chưa nạp**. Mọi `ready` vẫn false. Xem [kết quả tích hợp](KIEM_TICH_HOP_PI_20261210.md) và [các lượt dài khi người dùng vắng mặt](KIEM_KHI_VANG_MAT_20261210.md). Các bước dưới đây là kế hoạch và biểu mẫu, không thay cho nghiệm thu vật lý.

| Lượt | Điều kiện và thao tác | Bằng chứng cần giữ |
|---|---|---|
| Kết nối chung | ESC tắt, Pi bật; kết nối một lần, lần lượt mở năm trang rồi ngắt/nối lại từ app | Một reader ESP32; bốn camera/C1 nhận dữ liệu mới; không ARM; dữ liệu cũ hết hạn; kết nối lại không tự lái |
| Tải camera | ESC tắt; mở đồng thời bốn camera, C1, ESP32 trong 120 s | Tuổi ảnh/vòng quét, số khung rỗng bị loại, lỗi/mất khung ESP32, cờ nguồn và ngắt USB trên Pi |
| MT6701 đứng yên | Xe đứng yên thật, không chạm bánh/nam châm; ghi trước và sau phép đẩy | Telemetry có thời gian/sequence; đoạn đứng yên; ghi cả lượt có tốc độ bất thường |
| MT6701 quãng đường | ESC tắt; ba lượt tiến và ba lượt lùi trên mốc 1 m; mỗi lượt chỉ một chiều, có đoạn đứng yên ở hai đầu | Khoảng cách đo độc lập, chiều thực tế, tham số MT6701 của đúng firmware trên bo; giữ thêm lượt độc lập sau khi chốt hệ số |
| ToF | ESC tắt; bìa phẳng ở nhiều khoảng cách đã đo từ mắt cảm biến, lần lượt từng kênh | Mốc thước, health/range từng mẫu; tọa độ và góc gá phải đo riêng, không suy từ khoảng cách |
| BNO085 | ESC tắt; quay xe theo góc chuẩn hai chiều, giữ yên ở hai đầu | Góc đo độc lập, trục/dấu gyro, tích phân và độ trôi |
| Góc lái | Người vận hành ở cạnh; đo góc bánh theo các mức yêu cầu đã giới hạn | Xung yêu cầu, góc thực, độ trễ, sai khác khi đi từ trái/phải; không dùng xung servo làm góc bánh đã đo |
| Ga và phanh | Chỉ làm sau khi xác nhận bánh/MT6701 đúng, có người giám sát và vùng thử; bắt đầu từ dải đã kiểm | Tốc độ thực có tải, thời điểm yêu cầu dừng, quãng đường dừng, điều kiện pin/sàn/tải; không tăng ga để bù một cảm biến chưa xác minh |
| Định vị C1 | Đo hướng gá, mốc sàn và tư thế thân xe từ tâm trục sau | Bản đồ cùng hệ tọa độ, tập đo độc lập so thước; bản đồ tương đối chỉ xem trước không thay được định vị đã nghiệm thu |

ToF theo thứ tự logic của laptop: **0 trước = 0x33/3V3; 1 giữa đuôi = 0x32/GPIO18; 2 trái = 0x30/GPIO21; 3 phải = 0x31/GPIO2**. Không áp nhãn này lên log cũ chưa ánh xạ; xem [tof_channels.json](../configs/tof_channels.json).

## Hồ sơ mỗi lượt

Ghi mã lượt, người thao tác, ngày giờ, firmware đang chạy, trạng thái ESC, pin/sàn/tải, dụng cụ tham chiếu, ảnh mốc và mô tả chiều chuyển động. Giữ `capture.json` + `telemetry.jsonl` cùng hash; không xóa lượt hỏng. Phần mềm phân tích chỉ đề xuất hệ số; không tự ghi vào firmware hoặc bật readiness.

[Mẫu MT6701](examples/calibration/wheel.json), [mẫu ToF](examples/calibration/tof.json) và [mẫu IMU](examples/calibration/imu.json) có giá trị đo để trống. Điền từ lượt đo thực; không dùng giá trị danh định thay mốc đo.

Công cụ đã có: [application/calibration.py](../autopark/application/calibration.py) thu chỉ đọc và phân tích MT6701/ToF/IMU, kiểm DISARMED, số mẫu, mất khung và hash. Các mẫu chưa điền phải bị từ chối. Bộ điều khiển/phanh và tư thế dùng thêm [hồ sơ nghiệm thu](NGHIEM_THU_XE_THAT.md); không suy `ready=true` chỉ vì một báo cáo cảm biến hợp lệ.

## Những việc đã chuẩn bị nhưng còn chờ người vận hành

- Các lượt kết nối/ngắt đã kiểm với ESC tắt. Khi quay lại đo thủ công, giữ ESC tắt cho bước quãng đường/ToF/IMU; chỉ đổi trạng thái nguồn theo kế hoạch thử chuyển động có người giám sát.
- Đặt mốc và quan sát chuyển động thực để phân biệt lỗi gá/nam châm với ngưỡng khởi động ESC.
- Đo góc lái, quãng dừng và vị trí gá; đây là số liệu phần mềm không tự suy ra được khi chỉ có laptop.
