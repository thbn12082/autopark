# Lõi AutoPark C++17

`autopark_core` và `autopark_replay` chỉ cần trình biên dịch C++17 và thư viện chuẩn. Chương trình phát lại đọc dữ liệu từ đầu vào chuẩn và in kết quả ra màn hình. Nó không mở cổng nối tiếp, không điều khiển xe và không thay thế dịch vụ đang chạy trên Pi.

## Dựng và kiểm thử

Chạy từ thư mục gốc kho mã. Trên Windows dùng Developer PowerShell của Visual Studio và Ninja. Trên Linux có thể bỏ `-G Ninja` nếu đã có Make.

```sh
cmake -S native -B build/native -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build/native --parallel 4
ctest --test-dir build/native --output-on-failure
```

Có thể chạy `build/native/test_parking` để kiểm tra từ luồng gói C1 đến kết quả ga và lái. Ca thử dùng dữ liệu tổng hợp tiến, lùi, dừng, có vật cản, sai phiên và hết hạn. Các giá trị tư thế đầu vào do mô phỏng cung cấp. Đây chưa phải phép thử xe chạy theo lệnh đầu ra.

## Phạm vi

| Phần | Mã C++ | Đường chạy |
|---|---|---|
| C1 | `scan_stream.hpp`, `lidar.cpp`, `c1grid.hpp` | Bộ ghi giữ từng tia và thời điểm. Bộ định vị độc lập dùng điểm trong hệ xe, dựng bản đồ 2 cm và khớp quét theo mặt tường. |
| Định vị và IMU | `fusion.cpp` | Ước lượng vận tốc dọc, tích phân gyro, gia tốc, cập nhật EKF. Dùng tư thế đo để xác nhận đứng yên. |
| Lập đường | `planner.cpp` | Hybrid A* có tiến, lùi, đổi chiều, kiểm tra thân xe trên cung. Vùng chưa quan sát chặn đường. |
| Điều khiển | `drive.cpp` | Bám theo từng chặng, giới hạn độ thay đổi lái, dự phòng hãm và chờ dừng trước đổi chiều. |
| Giám sát | `guard.cpp`, `parking.cpp` | Kiểm hành lang quét, tuổi dữ liệu, số thứ tự, phiên bo, xác nhận bắt đầu và hạn lệnh. |

`Parking` dùng hình học MN300 trong `types.hpp`, gá C1 trong `lidar.hpp`, bán kính lập đường tối thiểu 1,17 m và tốc độ mục tiêu tối đa 0,12 m/s. Đó là thông số cố định của bản phát lại. Bộ lái mới chưa tái hiện đầy đủ bảng bù tải, hiệu chuẩn riêng từng phiên, lập lại đường, giao thức USB, cấp quyền SSH và phản hồi STOP/DISARM của dịch vụ xe.

## Dữ liệu phát lại

Mỗi sự kiện có một tên và các trường cách nhau bằng khoảng trắng. Tất cả thời gian cùng một đồng hồ đơn điệu tính bằng giây, trừ `device_ms` tính bằng mili giây. Tọa độ theo mét, góc theo radian. Gốc xe là tâm trục sau, X hướng về trước và Y hướng sang trái. Điểm C1 đã được chuyển sang hệ xe.

```text
BOOT boot_id
REF x y yaw n x1 y1 ... xn yn
IMU seq boot_id device_ms time gyro_z ax ay steer neutral fault
SCAN seq time n x1 y1 ... xn yn
PLAN goal_x goal_y goal_yaw
PULSE now sent
START now
STEP now
STOP
```

- `neutral` và `fault` nhận 0 hoặc 1. Mỗi vòng dùng 1 đến 4096 điểm. `REF` cố định hệ bản đồ, `PLAN` nhận đích trong hệ bản đồ đó.
- Cần nhiều khung IMU và SCAN trước khi lập đường để xác nhận đứng yên. Sau đó `PULSE` biểu diễn phản hồi đã xác thực trong nhật ký. `START` chỉ xuất hiện một lần. Mỗi `STEP` cần dữ liệu mới, đúng phiên và còn hạn.
- Đầu ra gồm `POSE`, `PATH`, `SAMPLE time throttle steer ttl` rồi `DONE 0` hoặc `STOP 0`. Nhật ký thiếu phần kết hoặc sai định dạng trả mã lỗi. Không nối đầu ra với cơ cấu chấp hành.

## Tích hợp với ứng dụng hiện có

Bốn mô-đun `_kernels` dùng C++ và pybind11. Ứng dụng gọi chúng để giải mã luồng C1, xử lý lưới, ước lượng chuyển động, tính EKF, kiểm tra va chạm và lập đường. Ứng viên Hybrid A* được kiểm tra lại khoảng hở và mô phỏng qua quy trình FSD. Khi thiếu trình biên dịch, bản desktop có thể dùng lại các hàm Python. Bản dựng Pi yêu cầu đủ mô-đun và `tools/check_pi.py` kiểm tra các hàm mới.

Dịch vụ Pi vẫn dùng Python và 21 mô-đun nguồn Python được biên dịch bằng Cython. Hai mô-đun C hiện có tiếp tục xử lý khớp quét và tính lệnh cơ sở. Firmware ESP32 đã là C++. Không dùng kết quả phát lại để kết luận xe thật đã được nghiệm thu.

Để đo lại trên máy có phần mở rộng, chạy `python -m tests.bench_cpp_motion`. Phép đo lấy trung vị 9 lượt trên cùng đầu vào và kiểm tra kết quả trước khi báo tốc độ. Bài vận tốc dùng `tests/data/rail2_imu_c1.npz`, bỏ một mốc giờ trùng. Bài luồng C1 dùng 25 vòng tổng hợp, mỗi vòng 508 tia. So sánh với đường Python thuần của ứng dụng, không đo độ trễ USB, Wi-Fi hay cơ cấu lái.
