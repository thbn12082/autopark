# Rà soát và dọn mã · 10/12/2026

**Đã duyệt đủ 471/471 tệp mã trong danh mục ban đầu**, dùng ba agent và root kiểm tích hợp. Phạm vi gồm mã ứng dụng, firmware, CLI, kiểm thử và bộ dựng hình; không gồm thư viện môi trường, model/dataset và script phát sinh trong `runs/`. Mỗi tệp có vai trò, đường gọi, quyết định giữ/sửa/xóa và bằng chứng trong `runs/code_cleanup_20261210/coverage.json`.

## Mã cũ đã bỏ

- `datasets/supervise_downloads.py`
- `datasets/watch_full_downloads.py`
- `docs/images/readme/capture_ui.py`
- `docs/images/render_current.py`
- `autopark/ui/chase_3d_panel.py`

Panel bám xe không còn caller; hai bộ chụp/vẽ README đã được thay bằng `capture_showcase.py` và `build_pictorial.py`; hai supervisor chỉ phục vụ lượt tải đã hoàn tất. Chỉ bỏ test riêng của panel đã bỏ; giữ kiểm hình học, vùng chưa biết, vòng đời và an toàn. Dọn thêm import, trạng thái không được đọc và nhánh khởi tạo trùng.

Các helper trong `wiring-v1`, hình học 3D, công cụ hiệu chuẩn, replay, bo giả, planner dự phòng và kiểm từ chối firmware cũ vẫn có người dùng nên được giữ. Sơ đồ lịch sử được gắn nhãn, liên kết tới mapping ToF hiện tại; bàn giao đã viết lại theo trạng thái 10/12.

## Sửa lỗi đã kiểm chứng

- Pipe SSH trả 0 byte không còn lặp vô hạn; MT6701 bench chạy được bằng script lẫn `python -m`.
- Kết nối lại bỏ odometry/ảnh nhớ phiên cũ; preview đã dừng không nhận kết quả nền đến muộn. ToF hết hạn/tuổi lỗi bị ẩn; scan LiDAR rỗng không làm hỏng vẽ.
- Replay SIM kiểm số bước trước tạo phiên, đóng phiên khi lỗi và giữ thông báo từ chối log lịch sử. Benchmark không chấm hết thời gian hoặc lỗi bám thành thành công; bộ chấm đỗ lấy đích độc lập từ ô/kiểu đỗ.
- Hai CLI đo mới dùng EcoQoS chung. Kiểm thử rê chuột đợi bố cục ổn định, vẫn kiểm đúng tọa độ và thông báo.
- Lệnh lái NaN/∞ bị từ chối trước kẹp giới hạn, gửi STOP/DISARM và khóa quyền lái; lệnh hợp lệ về sau không tự bật lại. Ghép cache vào chính thư mục nguồn bị chặn trước mọi thao tác ghi.
- Ngưỡng phân loại ảnh không hợp lệ bị từ chối; archive tải tiếp chỉ được đổi sang tên hoàn tất sau kiểm checksum/CRC. Số thứ tự ToF trên hình lấy từ `configs/tof_channels.json`.

Các sửa bổ sung cuối của UI và giới hạn kiểm AI được ghi chi tiết trong báo cáo agent UI; xem `runs/code_cleanup_20261210/ui_perception/report.md`.

## Kiểm thử

| Lượt kiểm | Đạt | Lỗi | Bỏ qua |
|---|---:|---:|---:|
| full_offline_tests.xml | 3075 | 3 | 30 |
| planner_budget_tests.xml | 1 | 0 | 6 |
| full_failures_rechecked.xml | 132 | 0 | 2 |
| core_final_changes_tests.xml | 78 | 0 | 0 |
| final_changes_tests.xml | 444 | 0 | 3 |

Tổng hợp kết quả mới nhất theo từng tên test: **3113 đạt, 30 bỏ qua, không còn test lỗi chưa xử lý**. Không cộng trùng các lượt. Đây là lượt rộng cộng các lượt kiểm lại và kiểm phần sửa sau đó, **không phải tuyên bố một lượt full suite cuối cùng đạt hết**. Log lỗi ban đầu được giữ nguyên.

Bài bỏ qua do thiếu Torch, dataset/bản ghi lịch sử, QEMU, môi trường OpenGL thật hoặc C++ compiler trên PATH. C++ đã được kiểm riêng bằng MSVC: **977 kiểm tra lõi + 4.592 kiểm tra profile**, không lỗi. Bốn profile firmware 1.3/1.4/1.5/1.6 build thành công. Python không có lỗi cú pháp hoặc import nội bộ trỏ tới module đã xóa.

## Bảo toàn và giới hạn

38 tệp README/config khớp byte với bản trước đợt dọn; các thay đổi chưa commit có sẵn, hình/slide, dữ liệu, calibration, model, log và firmware cũ được giữ. Bản trước dọn ở `source_baseline.zip`. Chưa commit/push.

Gói firmware khớp nguồn sau dọn ở `runs/threshold_prepare_cleanup_20261210/`; dry-run không mở phần cứng. **Chưa nạp**, firmware xác nhận gần nhất trên xe vẫn 1.5. Không dùng SSH/serial/camera thật, ARM, ga/lái, reset hoặc sửa readiness trong đợt này.

**Còn cần xử lý riêng:** creep floor gần điểm dừng có thể vượt công thức giới hạn phanh theo độ trễ. Áp trần trực tiếp đã làm phép thử mô phỏng không kết thúc; chưa thay controller hoặc nới ngưỡng. Bằng chứng trong báo cáo core. Sáu cảm biến vẫn `ready=false`; kết quả dọn mã không phải nghiệm thu tự đỗ thật.

Năm nghi vấn chưa tái hiện được ghi riêng, không tính là lỗi đã xác nhận: đồng hồ ảnh nhớ khi tăng tốc BEV replay; kiểm PNG khi chọn DPI khác 300; tên tệp mặc định của derive fisheye; in metric không xác định trong trainer; đường xuất nhãn trùng dự án nguồn. Chi tiết ở `ui_perception/report.json`; không thử chúng trên dữ liệu người dùng.
