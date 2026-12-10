# Tối ưu ngoại tuyến khi chưa có xe · 10/12/2026

Đã kết thúc lượt tối ưu và kiểm hồi quy ngoại tuyến đã lên kế hoạch: **3.399 test đạt, 8 bỏ qua do thiếu dữ liệu lịch sử, không còn test lỗi**. Kết quả được đối chiếu theo định danh test, gồm lượt Python đầy đủ và các nhóm chạy riêng. Các hệ số hiệu chuẩn, firmware, controller và readiness giữ nguyên. Không mở kết nối xe hoặc phát lệnh điều khiển.

Đây là kết quả kiểm phần mềm với dữ liệu hiện có; vẫn còn giới hạn FSD 3D, vấn đề điều khiển gần điểm dừng và nghiệm thu trên xe thật bên dưới. Không khẳng định đã hết khả năng tối ưu.

## Nhánh đã kiểm: BEV ghép bốn camera

`SurroundViewRenderer` chỉ remap và trộn các điểm ảnh có trọng số đóng góp, theo đúng thứ tự camera/phép tính float32 cũ. Bảng gọn được chia hàng 256 pixel; không giảm độ phân giải nguồn 1280×720 hoặc ảnh BEV 480×480. Dữ liệu chiếu toàn khung vẫn giữ cho hình học và đối chiếu.

Mẫu sọc AI bất biến được nhớ theo kích thước/tham số. Chỉ giữ tối đa bốn mặt nạ, mỗi mặt nạ tối đa 1 MiB; ảnh lớn hơn tính trực tiếp. Vùng tô thực tế vẫn lấy từ từng khung và không chuyển thành bằng chứng vùng trống.

Đã sửa thông tin cũ khi thiếu ảnh: mỗi khung cập nhật lại số camera hợp lệ, tỷ lệ ảnh nhớ và số pixel cảnh báo LiDAR. Không giữ lời báo “Ảnh nhớ” hoặc cảnh báo của khung trước khi camera mất. Panel đếm ảnh thực sự được renderer chấp nhận, thay vì đếm cả ảnh sai kích thước/kiểu dữ liệu trong đầu vào.

### Phép đo trước/sau

Cùng laptop, chạy xen kẽ bản gốc/bản mới, 50 khung mỗi tình huống và bỏ năm lượt đầu khi lấy thời gian. Dùng ảnh mẫu tổng hợp 1280×720 cùng hiệu chuẩn đang có; đồng hồ/tư thế/epoch và lịch mất camera giống nhau. AI bị tắt, dùng đường lấp màu loang; không đo suy luận GPU hoặc độ chính xác hình học của xe thật.

| Tình huống | Trung vị trước | Trung vị sau | Sai khác pixel lớn nhất |
|---|---:|---:|---:|
| Đủ camera, không dùng ảnh nhớ theo tư thế | 67,61 ms | 43,60 ms | 0 |
| Chuyển động + ảnh nhớ + đổi epoch | 76,85 ms | 53,24 ms | 0 |
| Xem thử với gá giả định | 30,22 ms | 22,97 ms | 0 |
| Mất/khôi phục ảnh, ảnh sai cỡ/kiểu | 31,33 ms | 15,75 ms | 0 |

Hai tình huống đủ camera giảm khoảng **31–36% thời gian xử lý renderer**. Không gọi nghịch đảo các số này là FPS toàn ứng dụng; chưa đo cùng Pi, bốn camera thật, truyền mạng hoặc LaMa GPU. 200 khung đối chiếu trùng từng pixel.

Kiểm riêng nhánh BEV: **180 đạt, 0 lỗi, 0 bỏ qua**, gồm 17 ca mới cho remap gọn, trộn ảnh đối chứng toàn khung, dữ liệu thiếu/khôi phục, đầu vào không bị sửa, đếm camera và cache sọc. Kiểm kiến trúc 0 vi phạm. Nguồn/config không đổi trong lúc chạy. Lượt toàn dự án sau đó được tổng hợp bên dưới; không cộng thêm 180 ca vào tổng lần nữa.

### Bằng chứng

`runs/offline_optimization_20261210/` giữ nguồn trước, hash, profile, ảnh trước/sau, `bev_benchmark.json`, `bev_final_tests.xml`, `bev_final_source.json` và `bev_completion.json`. Lượt chỉ chiếu gọn trước khi cache sọc nằm riêng ở `bev_compact_only.json`; không trộn với số đo bản cuối.

## Các nhánh đã kiểm tiếp

- [Tìm đường và cache vật cản](TOI_UU_TIM_DUONG_20261210.md): hai cảnh thêm 1.200 vật cản giảm 28–48% thời gian lập/kiểm đường; cảnh nhỏ tăng nhẹ. Giữ SAT, kiểm vùng quét, rollout, thời hạn và dung sai.
- [FSD 2D](TOI_UU_FSD_2D_20261210.md): giữ phần lẻ thời gian và vẽ nhóm đa giác; phép đo Windows kéo/zoom tăng 40,37 → 48,93 tư thế/s. Tab Đỗ xe riêng đã bỏ zoom, các góc FSD vẫn giữ zoom.
- [Xử lý hiệu chuẩn camera](TOI_UU_HIEU_CHUAN_CAMERA_20261210.md): tinh chỉnh ngoại tham nhanh 3–7,5 lần; lớp hướng dẫn chụp nhanh 2,4–3 lần và trùng pixel. Không đổi hệ số hiệu chuẩn.
- Bộ bám: đã chạy 126 ca gồm đường thẳng, cua, lùi, đổi chiều, trễ và lượng tử lệnh. Hai ứng viên đều chưa đạt đủ điều kiện nên **không thay controller**; số liệu ở báo cáo tìm đường.

## Kiểm hồi quy cuối

| Lượt | Đạt | Bỏ qua | Bằng chứng trong `runs/offline_optimization_20261210/` |
|---|---:|---:|---|
| Python đầy đủ, tách `planner_budget` | 3.388 | 18 | `full_tests.xml` |
| Ngân sách planner | 1 | 0 | `budget_tests.xml` |
| Lõi firmware C++ trên host | 2 | 0 | `host_tests.xml` |
| Windows/OpenGL | 1 | 0 | `gpu_tests.xml` |
| Firmware trong QEMU | 7 | 0 | `qemu_tests.xml` |
| **Tổng theo định danh duy nhất** | **3.399** | **8** | `verified_tests.json`, `final_audit.json` |

Mười ca bỏ qua ở lượt Python đã đạt khi chạy riêng host/GPU/QEMU. Ca `planner_budget` được loại khỏi lượt đầu rồi chạy riêng. Không cộng các lượt kiểm nhánh vào tổng này. Cả năm nhóm cuối không có failure/error.

Đối chiếu sau cùng: **447 tệp nguồn/test/tool** trùng hash trước/sau lượt đầy đủ và lúc chốt; **33 tệp cấu hình, 13 tệp hiệu chuẩn và controller** trùng bản trước tối ưu. Nguồn firmware dùng cho host/QEMU và ảnh QEMU cũng khớp hồ sơ. Kiểm kiến trúc **0 vi phạm**. Không sửa hệ số, readiness, firmware hoặc dữ liệu đo để làm test đạt.

## Thử giao diện và tác vụ nền

Bootstrap thật dựng năm trang; dùng kết nối giả cấm mở thiết bị/ARM, QSettings riêng, Qt `offscreen`. Chuyển động hiển thị tổng hợp trên bản ghi C1 thật; đây không phải phép thử đường điều khiển xe thật.

- 100 lần chuyển trang: trung vị **3,75 ms**, p95 **5,58 ms**, lớn nhất **36,77 ms**.
- 12 lần hủy/lập đường lại bằng planner thật: không nhận lại quỹ đạo đã hủy. SIM hoàn tất, không va chạm; SIM có Session riêng, các trang xe dùng chung kết nối.
- 16 đoạn FSD 2D/3D: không lỗi callback. Đóng cửa sổ **26,09 ms**; danh sách worker AutoPark/slot finder còn sống rỗng.
- FSD 2D: **54,45–55,52 lượt Paint/s** trong bài tải này; không có nhịp heartbeat >100 ms.
- FSD 3D: **21,33–27,06 lượt Paint/s**; có **hai nhịp heartbeat >100 ms**, lớn nhất **168,07 ms**. Không có khoảng giữa các sự kiện Paint >100 ms, nhưng điều này không phủ nhận nhịp event loop bị trễ.

Các số Paint của `offscreen` không phải FPS màn hình vật lý, không chứng minh đạt 60 FPS hoặc mượt khi chạy cùng bốn camera thật. Cảnh và môi trường khác bài đo Windows trước/sau; không dùng hai bộ số này để kết luận tăng/giảm hiệu năng. Bằng chứng: `stress_ui.py`, `stress_ui.json`, `stress_ui.log` và ảnh `stress_2d.png`, `stress_3d.png`.

## Phần còn mở

- **FSD 3D:** còn dư địa giảm tải vẽ và nhịp trễ; đợt kiểm này chưa chứng minh đã hết giật.
- **Điều khiển gần điểm dừng:** bản hiện tại đạt dung sai cuối 42/42 ca mô hình nhưng có vi phạm cận dự trữ phanh tới 24,13 mm. Hai cách chặn thử nghiệm chưa giải quyết đủ cả cận và hội tụ. Còn cần thiết kế/kiểm chứng tiếp; đây không phải số đo vượt đích thật.
- **8 ca thiếu dữ liệu:** thiếu bản ghi C1 ngày 22/09 và 24/09, bộ ảnh camera hỏng đầy đủ và manifest/cache gốc của bốn bộ đánh giá. Định danh/lý do từng ca ở `verified_tests.json`; không dựng dữ liệu thay thế để báo đạt.
- **Xe thật:** còn kiểm tích hợp Pi + bốn camera + C1 + ESP32, ngắt/kết nối lại và dữ liệu mới trên các tab; tiếp đó hiệu chuẩn MT6701, góc lái, phanh/độ trễ, IMU/ToF và camera đúng mode. Nội tham live 1280×720 vẫn suy từ 640×480.

Hồ sơ chốt lượt kiểm: `completion.json`, `final_audit.json`, `work_status.json`. Các thay đổi nguồn/test/tài liệu **chưa commit/push**; ảnh, slide, dữ liệu và log cũ được giữ lại. Hoàn tất lượt kiểm hiện tại không đồng nghĩa đã nghiệm thu tự đỗ thật hoặc hoàn thành mọi khả năng tối ưu.
