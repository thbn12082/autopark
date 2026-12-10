# Tối ưu tiếp FSD và tìm dữ liệu lịch sử · 10/12/2026

**Đã hoàn tất phần ngoại tuyến:** giảm công việc vẽ lặp lại của FSD 3D; 344 test liên quan đạt. **8 test lịch sử vẫn thiếu dữ liệu gốc.** Kiểm tích hợp xe chưa bắt đầu vì lượt kết nối Pi gần nhất không thành công. Người dùng đã xác nhận ESC tắt; nghi pin dự phòng hết, chưa xác nhận nguyên nhân.

## Thay đổi

- Tái dùng lệnh vẽ các đường liền khi góc nhìn và kiểu bút không đổi. Nét đứt, nét không khử răng cưa, lúc kéo/xoay và hình học quá lớn vẫn vẽ trực tiếp để giữ đúng pixel/pha nét.
- Cache bóng theo đúng tư thế xe, tối đa bốn tư thế; đổi góc nhìn hoặc kích thước thân xe thì tính lại.
- Tái dùng điểm LiDAR đã chiếu, làm mới khi nhận dữ liệu, kể cả gửi lại cùng đối tượng có mảng điểm đã đổi.

Chỉ sửa lớp hiển thị `ui/lidar_schematic.py`. Giữ hình học theo mét, chi tiết xe, thứ tự che khuất, thao tác kéo đích, FSD live-only và phiên mô phỏng riêng. Không thay cấu hình, firmware, hiệu chuẩn, bộ điều khiển hoặc readiness.

## Phép đo bản cuối

So với bản đã push `c1bffc4`, trên cùng laptop; Qt offscreen, C1 đã ghi phát lại 10 Hz, chuyển động hiển thị tổng hợp. Đo event loop ở 1280×800 trong khoảng 4,5 s mỗi góc nhìn, chạy trước/sau riêng:

| Chỉ số | Trước | Sau |
|---|---:|---:|
| 3D: lượt Paint/s | 44,00 | 45,61 |
| 3D: tư thế khác nhau được vẽ/s | 40,66 | 41,61 |
| 3D: khoảng heartbeat p95 | 39,26 ms | 36,47 ms |
| 3D: khoảng heartbeat lớn nhất | 43,09 ms | 43,19 ms |
| 2D: tư thế khác nhau được vẽ/s | 48,47 | 48,67 |

Phép đo xen kẽ renderer cũ/mới ở 1000×600, 40 tư thế/góc nhìn và bỏ năm mẫu đầu: trung vị thời gian vẽ bám sau **16,99 → 16,05 ms**, nhìn lùi **15,52 → 14,41 ms**, nhìn từ trên **13,17 → 12,12 ms**. Giảm khoảng **5,6–8,0%** trong các cảnh này. Sai khác pixel lớn nhất 4, sai khác trung bình lớn nhất 0,00000542; giữ nguyên ngưỡng kiểm ảnh cũ.

Đây là phép đo ngắn ngoại tuyến, không phải FPS khi Pi/bốn camera chạy thật hoặc cam kết hết giật. Chưa đạt 60 tư thế/giây; heartbeat lớn nhất chưa cải thiện. Thử tách thêm lớp ảnh tĩnh/động không có lợi ổn định nên không đưa vào app.

## Kiểm chứng và dữ liệu còn thiếu

Lượt cuối **344 đạt, 0 lỗi, 0 bỏ qua**, gồm 20 ca hồi quy mới cho cache, kiểu bút, clipping, DPI, tư thế, đổi nguồn và đổi kích thước. Mã không đổi trong khi chạy. Bộ kiểm kiến trúc báo **0 vi phạm**. Đây là nhóm liên quan, không phải chạy lại toàn bộ dự án.

Tám ca lịch sử chạy riêng trong môi trường có Torch vẫn bỏ qua đúng vì thiếu dữ liệu:

| Nhóm | Số ca | Dữ liệu gốc cần tìm |
|---|---:|---|
| Ghép/định vị/độ lặp C1 | 6 | `runs/lidar_bench/20260922/{p07_nen_phong,live_headless}.npz`; `runs/lidar_bench/20260924_kiem/k01_kiem_suc_khoe.npz` |
| Ảnh camera bị cắt 352 dòng | 1 | Toàn bộ `runs/rig_snapshots/20260923_145753_910/`, gồm metadata, ảnh và dữ liệu nháp nhãn được import |
| Chồng lặp cache huấn luyện | 1 | `manifest.json` gốc của `datasets/prepared/{woodscape_binary_v1,ws_avm_v1,acdc_binary_v1,ws_avm_acdc_v1}/` |

Đã đối chiếu kết quả tìm trên laptop, lịch sử Git đầy đủ và một commit không còn được tham chiếu, tìm tên liên quan trên Drive, danh mục ZIP `AUTOPARK_TRAIN_RTX4000_ADA_20260920.zip`. GitHub hiện không có release hoặc artifact Actions. Chưa thấy bản phù hợp; chưa kiểm được bộ nhớ Pi. Bản `frozen_splits` được tìm trước đó khác loại `prepared` nên giữ riêng. Nhánh kiểm bổ sung o03 trong test định vị cũng thiếu `runs/rig_recordings/o03_20260924/lidar/part_0000.npz`, không tính thành một ca bỏ qua riêng.

Không thay bản ghi khác hoặc sửa kỳ vọng để báo các ca này đạt. Dữ liệu đo mới có thể bổ sung bộ kiểm riêng khi Pi trở lại.

## Tiếp theo

Cấp lại nguồn Pi/hub và giữ ESC tắt; kiểm Pi, bốn camera, C1, ESP32 chạy chung, ngắt/kết nối lại và xác nhận dữ liệu mới trên các tab. Hoàn tất bước này trước [hiệu chuẩn vật lý](KE_HOACH_HIEU_CHUAN_20261210.md).

Bằng chứng cục bộ: `runs/fsd_followup_20261210/`, gồm `final_tests.xml`, `missing_tests.xml`, hash nguồn, `data_search_report.json`, ảnh, kết quả trước/sau và `completion.json`. Các lượt thử lỗi được giữ cùng bản sửa cuối. Profile `realtime_after/3d_profile.txt` thuộc lúc trước các cache mới; không dùng nó như số đo bản cuối. Trạng thái kiểm xe nằm ở `runs/live_integration_20261210/`. Mã, kiểm thử và tài liệu được chốt cùng nhau theo yêu cầu người dùng; kết quả xuất bản/đối chiếu commit được ghi riêng tại `runs/fsd_followup_20261210/publish.json`.
