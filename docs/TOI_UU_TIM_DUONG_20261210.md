# Tìm đường: lọc vật cản và cache cảnh · 10/12/2026

Đã tối ưu hai phần được profile xác nhận tốn thời gian ở cảnh đông vật cản. Không đổi thang thuật toán, ngân sách tìm kiếm, lề an toàn, dung sai nhận đường hoặc controller.

## Thay đổi

- `geometry/fast_collision.py`: từ 32 vật cản trở lên, dùng ô không gian để lấy ứng viên quanh thân xe. Phép SAT bốn trục và lọc đường tròn cũ vẫn quyết định chạm/không chạm. Vật cản quá lớn giữ trong nhóm luôn kiểm, không tạo hàng triệu ô. Sai số số học ở biên được nới bảo thủ; tọa độ quá lớn quay về quét đầy đủ. Bước dựng chỉ mục vẫn nhận hủy/thời hạn.
- `geometry/footprint.py`: cache LRU tám cảnh so giá trị tuple bất biến, tránh băm lại hàng nghìn vật cản ở từng bước vật lý. Thay/xóa/đảo thứ tự hoặc đổi ID vẫn làm đổi cảnh. Có khóa cho tra cứu/cập nhật, dựng STRtree ngoài khóa; clear vô hiệu lượt dựng cũ đang chạy. Cache không giữ kết quả dựng bị hủy.

Đường trả về vẫn phải qua kiểm vùng quét Shapely và rollout kín vòng. Chỉ mục lọc thô không được dùng thay các bước đó.

## Đo toàn bộ lập và kiểm đường

Chạy trước/sau trong tiến trình riêng, cùng laptop và ngân sách, ba lượt/cảnh. Mỗi lượt xóa cache cảnh trước khi đo. Nhóm đông bổ sung 1.200 vật cản ở xa đường cần đi để đánh giá chi phí xử lý nhiều vật cản; không phải phép đo trên xe thật hoặc tất cả bản đồ C1.

| Cảnh | Vật cản thêm | Trung vị trước | Trung vị sau |
|---|---:|---:|---:|
| Thao tác cửa hẹp | 0 | 0,887 s | 0,900 s |
| Thao tác cửa hẹp | 1.200 | 2,490 s | 1,290 s |
| Lùi vào khe | 0 | 0,202 s | 0,210 s |
| Lùi vào khe | 1.200 | 0,803 s | 0,575 s |

Nhóm đông giảm khoảng **28–48%**; cảnh ít vật cản không có cải thiện đáng kể, tăng nhẹ trong lượt đo này. Toàn bộ 24 lượt trước/sau đều OK, cùng tập chiều dài và số lần đổi chiều cho từng cảnh. Điều này không khẳng định mọi đường đều trùng từng điểm khi thời hạn ảnh hưởng nhánh tìm kiếm.

58 test hình học/cache đạt, gồm 22 ca mới. Đối chiếu chỉ mục với quét SAT đầy đủ trên hàng nghìn tư thế, vật cản xoay/tường dài, tọa độ rất lớn, tiếp xúc sát biên, kiểm đoạn giữa hai tư thế; kiểm cache thay giá trị, giới hạn tám cảnh, dựng đồng thời, clear trong lúc dựng và hủy. Một lượt kiểm mới ban đầu đặt kích hoạt hủy sai thứ tự context; đã sửa ca kiểm, giữ log lỗi đó. Không nới test gốc. Kiểm kiến trúc: 0 vi phạm.

## Rà bộ bám gần điểm dừng

Ma trận `control/sweep.json`: 42 điều kiện cho mỗi bản, tổng 126 ca; thẳng tiến/lùi, cua tiến/lùi, đổi chiều và chữ S; thay đổi trễ lệnh, tuổi phản hồi và lượng tử 1 mm/s. Điều kiện đạt gồm tracker DONE và sai số cuối ≤30 mm/5°, không chỉ riêng DONE. Đây là mô hình không vật cản, chưa nghiệm thu ESC thật.

| Bản trong runner | Đạt dung sai | Hết thời gian | Vượt cận dự trữ phanh lớn nhất |
|---|---:|---:|---:|
| Controller hiện tại | 42/42 | 0 | 24,13 mm |
| Chặn theo cận tới dải dừng | 24/42 | 18 | 0,43 mm sau lượng tử |
| Chặn theo cận tới đích | 42/42 | 0 | 10,40 mm so với cận tới dải dừng ban đầu |

Hai ứng viên **không được đưa vào app**: bản đầu mất hội tụ, bản sau vẫn không giữ cận ban đầu. Controller và các dung sai vẫn giữ nguyên; vấn đề ga bò gần điểm dừng còn cần thiết kế/kiểm chứng thêm, không coi đã giải quyết nhờ tối ưu tìm đường.

## Trạng thái kiểm toàn hệ thống

Đã kết thúc lượt đầy đủ trong môi trường CPU riêng với guard chặn thiết bị thật: 3.388 đạt, 18 bỏ qua. Nhóm `planner_budget` chạy riêng đạt 1; host C++ đạt 2, Windows/OpenGL đạt 1, QEMU đạt 7. Tổng hợp theo định danh: **3.399 đạt, 8 bỏ qua do thiếu dữ liệu lịch sử, không còn test lỗi**. Không cộng trùng 58 ca hình học/cache vào tổng.

Kiểm tải giao diện: 100 lần đổi trang, 12 lần hủy/lập đường lại, SIM hoàn tất không va chạm; không nhận lại quỹ đạo đã hủy, không lỗi callback hoặc worker AutoPark/slot finder còn sống sau đóng. 447 tệp nguồn/test/tool giữ nguyên qua lượt đầy đủ và kiểm chốt. Kiến trúc 0 vi phạm. FSD 3D vẫn có hai nhịp event loop >100 ms trong bài tải `offscreen`; xem [tổng hợp và giới hạn](TOI_UU_NGOAI_TUYEN_20261210.md).

Bằng chứng: `runs/offline_optimization_20261210/planning/` gồm nguồn trước, profile, ba bộ benchmark (bản thử và bản cuối được giữ riêng), `benchmark_comparison.json`, XML; nhánh điều khiển ở `control/`. Kết quả cuối ở `full_tests.xml`, `verified_tests.json`, `full_source_snapshot.json`, `stress_ui.json`, `final_audit.json` và `completion.json` tại thư mục cha. Đã hoàn tất lượt kiểm đã lên kế hoạch; phần điều khiển gần điểm dừng và nghiệm thu xe thật còn mở. Chưa commit/push.
