# Đã nạp bản đối chứng chiều ESC +1 · 12/12/2026

**Nạp và kiểm chỉ đọc đạt; chưa xác nhận chiều quay vật lý.** Người dùng đã tắt ESC, giữ Pi/ESP32 bật. Toàn lượt chỉ gửi HELLO/PING, không ARM hoặc COMMAND.

| Mục | Kết quả |
|---|---|
| Firmware hiện chạy | 1.6 threshold, ứng viên ESC direction +1 |
| SHA-256 / kích thước | `c7e3bd7b7ed727a92e1c7d38944d3bbfd087e4a5278d93be950d002404baa8aa` / 318.528 byte |
| Thay đổi trong ảnh nạp | Chỉ `AP_ESC_DIRECTION` −1 → +1 |
| MT6701 | Giữ direction +1, 220.980 µm/vòng, thu nhận 1 kHz |
| Sao lưu | Đọc và verify vùng 0…0x110000; ảnh ứng dụng cũ khớp SHA `f2e387fff43550cf96318229745c1cf4c670f9ffb6da06b1a97ad7b9e4786633` |
| Xác minh sau nạp | Verify ảnh mới tại 0x10000; bootloader/phân vùng không đổi |
| Kiểm chỉ đọc 20 s | **1.000/1.000 mẫu hợp lệ, đều 0 mm/s**, khoảng mẫu đều 20 ms |
| Trạng thái | Toàn bộ DISARMED, fault 0, tham chiếu/effort 0 |
| Truyền thông | Không CRC/parser, mất số thứ tự, từ chối hoặc fault message |
| Cảm biến còn lại | Cả bốn ToF healthy và IMU valid trong 1.000 mẫu; healthy không đồng nghĩa mọi range ToF đều hợp lệ |
| Kết thúc | Serial đã nhả; Pi `throttled=0x0`, khoảng 41,4°C |

Ứng viên được giữ trên xe sau kiểm; không rollback. Trình nạp có đường khôi phục ảnh cũ nếu nạp/kiểm thất bại, nhưng đường đó không cần dùng trong lượt này.

## Đồng bộ công cụ thử

`ThrottleSweepPlan` và CLI quét đã có tham số chiều ESC ±1. Bản đối chứng phải khai báo **`--esc-direction 1`** để số PWM ghi trong log/CSV đúng với ảnh đang nạp. HELLO 1.6 chưa có trường chiều xung, nên công cụ không tự suy được chiều từ HELLO. Chiều vận tốc logic, dấu MT6701 và giới hạn vẫn giữ nguyên. Kiểm **178 test đạt**, kiến trúc 0 vi phạm.

Kế hoạch tiếp theo đã lưu nhưng **chưa chạy/không lên lịch**: một sweep 1500→1545 µs, bước 5 µs/0,4 s, tổng 3,9 s, ghi thêm 3 s sau STOP/DISARM. Trần đầu vào giảm so với lượt1550 µs trước đã có hai mẫu vượt ngưỡng sauSTOP; chốt đo/dự báo 0,15 m/s, sai chiều, mất dữ liệu, TTL và effort cap giữ nguyên. Chỉ thực hiện sau xác nhận mới ESC bật, xe kê chắc/bánh rời sàn, người vận hành ở cạnh.

**Nguồn firmware mặc định trong repo vẫn giữ chiều −1** để chưa đưa ứng viên chưa thử chuyển động thành cấu hình chuẩn. Muốn tái nạp ứng viên phải dùng đúng ảnh/hash hoặc bản sao build trong manifest; không build mặc định rồi coi là cùng firmware. Các cấu hình/hiệu chuẩn/readiness và nguồn firmware bảo vệ không đổi hash.

Hồ sơ: `runs/esc_direction_positive_20261212/`, gồm `deployment01/` (backup, ảnh, verify, log TX/RX, telemetry), `completion.json`, `tests.xml` và `next_test_plan.json`. Chưa commit/push.
