# FSD 2D · giao diện tối giản · 12/12/2026

Quan sát xe → FSD 2D dùng cùng phiên C1 với FSD 3D. Chỉ có hai nút chính **Lập đường / Đi bám đường**; **Dừng** xuất hiện khi phiên có tác vụ có thể dừng. Sau khi hoàn tất hoặc dừng, Lập đường đưa về chọn đích tiếp qua luồng hiện có; Session vẫn được quyền từ chối khi chưa có trạng thái đứng yên hợp lệ.

Xe tham chiếu màu trắng, xe đích xanh kéo/xoay trực tiếp. Xe giữ đúng kích thước theo cấu hình, không phóng riêng biểu tượng. Camera thu bớt phần đệm ngoài bản đồ và dùng tỷ lệ đều hai trục; không sửa bounds hay hình học va chạm. Khung hẹp dưới 460 px xếp hai nút dọc.

**Hiểu hình ảnh:** vật cản đo được tô kín màu cam nhạt; vùng chưa quan sát có gạch chéo, kể cả ngoài miền bản đồ. Khi chưa dựng bản đồ, chỉ làm sáng khoảng trước các phản hồi LiDAR hợp lệ; khe tia lỗi và phía sau vật vẫn chưa biết. Vùng sáng này không xác nhận sàn trống. Khi có bản đồ chốt, hiển thị các đa giác đo/UNKNOWN của bản đồ, không ghép scan live vào bản đồ bằng một tư thế chưa được xác nhận. Header phân biệt nguồn mới với bản đồ tham chiếu.

Ba agent `controls`, `coverage`, `visual` đã rà soát mã nguồn được cung cấp; phiên chính tích hợp và chạy kiểm thử. Báo cáo, prompt và mã thoát nằm trong `runs/fsd2d_redesign_20261212/`. Các agent không chạy phần cứng.

## Trách nhiệm

- `ui/fsd_2d_panel.py`: bố cục, nhãn, nút và chuyển thao tác sang bridge/dịch vụ sẵn có. Giữ Session C1 dùng chung và kiểm START/readiness.
- `ui/fsd_2d_scene.py`: tô lớp bản đồ và vẽ scan lúc chờ; dùng hình học quan sát chung. Giữ nguyên polygon và dữ liệu đầu vào của planner. Lưu đệm đường bao/mép vật khi scan đổi.
- Không thay tầng application, transport, cấu hình xe hoặc tab Đỗ xe mô phỏng trong thay đổi 2D này. Không mở kết nối Pi/ESP32, nạp firmware hoặc phát lệnh motor.

## Bằng chứng ngoại tuyến

**236 test đạt, 0 lỗi/skip; kiểm kiến trúc 0 vi phạm, `git diff --check` đạt.** Trong đó 24 test mới kiểm bố cục 360–1240 px, điều kiện nút/Dừng, chuyển sang đích tiếp, đồng bộ cấu hình, tỷ lệ, cache và ảnh raster của vùng chưa biết. Hồi quy bao gồm phiên mô phỏng riêng, đồng bộ đích 2D–3D, nguồn live, quyền thao tác, tỷ lệ và bản đồ.

Ca C1 tổng hợp dựng được bản đồ và một ô đỗ; chọn ô, lập đường **2,19 m / 2 lần đổi chiều**, khoảng **1,24 s** ở lần tạo ảnh cuối. Đây là ví dụ giao diện, không phải đo trên xe.

| Vẽ ngoại tuyến tại 1240 × 820 | Trung vị | P95 |
|---|---:|---:|
| Bản đồ lưu đệm | 3,26 ms | 3,96 ms |
| Xe ảo di chuyển trên bản đồ | 4,52 ms | 4,98 ms |
| Scan mới + dựng hình + vẽ | 15,62 ms | 19,56 ms |
| Scan đã lưu đệm | 10,09 ms | 10,74 ms |

Mỗi nhóm có 40 mẫu sau 5 lượt làm nóng, dùng Qt offscreen và grab ảnh; đây không phải FPS của toàn bộ ứng dụng khi camera/thiết bị cùng chạy.

Hồ sơ cục bộ `runs/fsd2d_redesign_20261212/`: `verified.xml`, `render_benchmark.json`, `render_preview.py`, `waiting_1240.png`, `mapped_1240.png`, `mapped_500.png`, `mapped_360.png`, `planned_1240.png`. Ảnh ghi rõ dữ liệu tổng hợp. Chưa kiểm giao diện mới cùng luồng xe thật ở lượt này; không commit/push.
