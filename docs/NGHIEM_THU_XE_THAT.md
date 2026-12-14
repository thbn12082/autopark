# Định vị và kiểm tích hợp trên xe MN300 · 13/12/2026

**Đã đạt DV-1 tĩnh trên mô hình. Bài tiến 50 cm bằng động cơ và tự đỗ trên sàn chưa được nghiệm thu.**

## DV-1 — đối chiếu C1 với thước

| Lượt đẩy tay | Mốc dừng | Vòng OK chấm điểm | Vị trí, trung vị / lớn nhất | Hướng, trung vị / lớn nhất |
|---|---:|---:|---:|---:|
| Lùi | 6 | 158 | 5,83 / 13,96 mm | 0,64 / 1,24° |
| Tiến | 6 | 147 | 5,67 / 12,81 mm | 0,47 / 1,78° |
| Giới hạn mỗi lượt | 6 | | 20 / 30 mm | 1 / 2° |

Dựng bản đồ riêng ở đầu mỗi lượt và loại các vòng này khỏi mẫu chấm. Đối chiếu 305 vòng OK với 12 vị trí dừng, không có vòng nào sai trên 60 mm hoặc 4°. Trung vị của mỗi lượt lấy trên sáu trung vị từng mốc.

Đọc vạch in thực tế trong ảnh camera sau, không lấy vị trí yêu cầu làm vị trí thật. Phép tính cũ dùng chiều cao gá giả định 120 mm. Bản này dùng [ngoại tham đã đo](../configs/rig/camera_rig_extrinsics_v1.json) với chiều cao 72,65 mm và nội tham 1280 × 720. Giữ các cửa sổ đo và vạch đã ghi, không điều chỉnh ngưỡng của bộ định vị.

Độ cong của thước và sai số gá vẫn ảnh hưởng đến tham chiếu. Dịch vạch đọc ±2 pixel và thay từng ngoại tham từ ba ảnh hiệu chuẩn vẫn đạt ngưỡng. Các vòng cùng mốc chỉ cho biết độ lặp, chưa xác định được sai số tuyệt đối của thước và camera.

[Bảng mốc](measurements/dv1_marks_20261213.json) · [Bộ chấm](../autopark/evaluation/c1_ruler.py) · [Số liệu và độ nhạy](measurements/dv1_c1_20261213.json)

## Kiểm thiết bị, ESC tắt

| Hạng mục | Bằng chứng |
|---|---|
| C1 | [Gá](measurements/c1_mount_20261213.json) tại (180, 30, 160) mm, hướng −1,14°. [Dấu trái/phải](measurements/c1_sign_20261213.json) và [5 lần khởi động lại](measurements/c1_restart_20261213.json) đạt. |
| BNO085 | [Xoay tay](measurements/imu_z_20261213.json) cho góc tích phân +94,68° rồi −88,94°. Chỉ đối chiếu hướng quay. |
| ESP32-S3 | Đọc lại đúng firmware 1.13. Kiểm trung tính đủ 240/240 mẫu IMU, DISARMED, mức ga 0. |
| C1, Pi và bốn camera | [Kết quả kiểm trực tiếp](measurements/c1_only_20261213.json) tách biệt với thử mô phỏng. |

Bốn camera nhận khoảng 12 hình/s mỗi chiếc. C1 nhận 10,01 vòng/s. Bộ định vị xử lý 108/110 vòng, p95 77 ms vượt mốc cảnh báo 50 ms, dưới ngưỡng từ chối 100 ms. ESP32 có 200/200 khung IMU. 110 lần kiểm vùng quét không thấy chướng ngại trên đoạn tiến 50 cm. Điểm gần nhất trước cản trong bề rộng xe có trung vị 83,7 cm. C1 có thể bỏ sót vật thấp.

Lập đường và kiểm tĩnh không phát ga. Mỗi phiên [thử 50 cm](FSD_C1_50CM.md) phải kiểm lại nguồn C1, trạng thái bo và vùng trống tại lúc bắt đầu.
