# Thử ga thấp · 10/12/2026

**Đã nạp firmware 1.5 khi ESC tắt; sau đó đã thử motor khi người dùng xác nhận ESC bật và xe kê/cố định.** Các nhịp 0,6 s trong dải yêu cầu 1460–1540 µs chưa ghi nhận chuyển động đủ để nghiệm thu vận tốc. Tất cả lượt đều STOP/DISARM; [kết quả mới và giới hạn](THU_BAN_VA_WIFI_20261210.md).

Lượt thử ESC trước đó dùng firmware 1.4, bánh kê cao. MT6701 có 55/55 mẫu vận tốc hợp lệ trong ba nhịp; cả ba dừng sớm vì số đo vượt ngưỡng thử 0,15 m/s. Độ lớn vận tốc vẫn theo hệ số bánh chưa hiệu chuẩn.

Lượt rà soát tiếp theo: [sửa công cụ kiểm từng mẫu khi dữ liệu về theo lô, đo đứng yên 120 s và kiểm mô phỏng](RA_SOAT_ESC_TAT_20261210.md). Không nạp lại firmware hoặc thử motor trong lượt rà soát này.

## Kết quả nạp và kiểm chỉ đọc

- Đã sao lưu, xác minh flash cũ và nạp riêng app tại `0x10000`; hash khớp bản build, bootloader/phân vùng không đổi. ESP32 trả HELLO **1.5**.
- **100/100 mẫu MT6701 hợp lệ trong 5 s**, đều 0 m/s lúc đứng yên; khoảng mẫu 50 ms. Tất cả khung DISARMED, ga và tham chiếu tốc độ bằng 0; không lỗi bo, mất khung hoặc lỗi liên lạc.
- Pi không báo thiếu áp/throttle; không phát sinh sự kiện thiếu áp, quá dòng hoặc mất USB trong bước nạp và kiểm.
- Bốn ToF báo health khỏe; trước 641–650 mm, góc sau trái 85–90 mm, góc sau phải 73–78 mm. **Giữa đuôi chưa có khoảng cách hợp lệ** trong lượt này; health khỏe không đồng nghĩa đo khoảng cách hợp lệ.
- Bằng chứng: `runs/lowdrive_prepare_20261210/deployment_e870eb49/` gồm bản sao flash, log xác minh, telemetry và `verification.json`. Chỉ gửi HELLO/PING sau nạp; không ARM hoặc gửi ga.

Lần gọi đầu dừng trước khi đọc/ghi flash vì chưa chỉ đúng thư mục esptool trên Pi; đã sửa đường dẫn `PYTHONPATH=/home/xe/thu_pwm` rồi thực hiện thành công. Log lần dừng được giữ riêng.

## Thay đổi

| | Firmware 1.4 trước đó | Bản thử 1.5 đã nạp |
|---|---|---|
| Môi trường build | esp32s3_16mb_pwm | esp32s3_16mb_pwm_lowdrive |
| Bù vùng chết | 100 phần nghìn, cộng khoảng 50 µs khi lệnh khác 0 | 0 |
| Hệ số ga theo lệnh | 2000 phần nghìn/(m/s), chưa đo | Giữ 2000 |
| Trần effort | 250 phần nghìn | 80 phần nghìn |
| Khoảng xung ESC đặt | 1375–1625 µs | 1460–1540 µs |
| Vòng tốc độ | Mạch hở | Mạch hở |
| Cho phép ARM qua app thông thường | Theo các chốt hiện có | Bị chặn; chỉ công cụ thử bàn chọn đúng profile |

Các giá trị xung là yêu cầu phần mềm; độ lượng tử LEDC và đáp ứng ESC phải đo trên thiết bị. Không suy xung thành vận tốc thật. Ngưỡng STALL được đặt trong trần effort mới; STALL vẫn không hoạt động khi vòng tốc độ đang mạch hở.

Mặc định build vẫn là bản chỉ đo 1.3. Dây, hệ số MT6701, góc lái, watchdog và thời hạn lệnh không đổi. Bản 1.4 vẫn giữ nguyên cách tính ga. Không thay cờ nghiệm thu hoặc tự bật vòng kín.

## Kế hoạch thử ban đầu

1. **Đã hoàn tất khi ESC tắt:** sao lưu, xác minh và nạp app; kiểm bootloader/phân vùng và HELLO 1.5, thu chỉ đọc 5 s.
2. Khi được báo bật ESC, giữ bánh chủ động kê khỏi sàn. Thử trung tính trước; tiếp theo một mức nhỏ, bắt đầu từ yêu cầu 1505 µs.
3. Mỗi lần thực thi chỉ có một nhịp tối đa 0,6 s. Ngưỡng số đo vẫn 0,15 m/s, tuổi mẫu tối đa 0,25 s, hạn lệnh 0,15 s; STOP, DISARM và chờ ba mẫu dừng mới.
4. Không tự tăng ga, quét hàng loạt mức hoặc xóa lỗi. Đọc kết quả từng nhịp; chưa quay được là kết quả cần ghi lại. Tốc độ cực đại trong báo cáo bao gồm cả đoạn sau lệnh dừng.

Lệnh dưới đây **chỉ in kế hoạch**, không mở kết nối:

```text
python -m autopark.application.motion_bench --profile low-drive --mode neutral
python -m autopark.application.motion_bench --profile low-drive --mode forward --speed-mm-s 5 --duration 0.6
```

Mức 5 mm/s là giá trị truyền trong giao thức, tương ứng yêu cầu 1505 µs trên profile 1.5; không phải cam kết bánh chạy 5 mm/s. Công cụ kiểm đúng phiên bản trước ARM; gọi nhầm lên firmware 1.4 bị từ chối. Các mức 1/5/10/20/30/40 tương ứng yêu cầu tiến 1501/1505/1510/1520/1530/1540 µs, trần giữ tại 1540.

## Kiểm chứng ngoại tuyến

- **291 kiểm thử Python đạt**, không bỏ qua.
- Hai chương trình C++ trên máy đạt: bộ vector **977 kiểm tra**, profile ga thấp **1702 kiểm tra**. Bao gồm trần ga, trung tính, STOP, DISARM, hết hạn lệnh, mất liên lạc và E-stop; đây không phải thử xe thật.
- Biên dịch thành công ba môi trường 1.5 ga thấp, 1.4 PWM và 1.3 chỉ đo.
- Gói và log: `runs/lowdrive_prepare_20261210/`. Ảnh app 1.5: `firmware_1_5_lowdrive.bin`, 317232 byte, SHA-256 `474280ef8b73ed81afa4bf8cd7afa98588a20158eeebb9c1b975f033629e1ceb`.
- Công cụ nạp trong gói mặc định chỉ in kế hoạch. Cần hành động thực thi riêng sau xác nhận ESC tắt; không ARM hoặc gửi lệnh chuyển động khi nạp.

Chưa xác nhận ngưỡng motor bắt đầu quay, độ ổn định dài hạn, tỉ lệ quãng đường hay khả năng tự đỗ vật lý. Lượt mới đã thực hiện nằm trong báo cáo liên kết ở đầu trang; không nạp lại firmware trong lúc ESC bật.
