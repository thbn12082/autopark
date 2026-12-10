# Rà soát sau tái cấu trúc · 10/12/2026

Phạm vi: thao tác trên năm trang, vòng đời kết nối, các lớp cũ `MainWindow`/`SlotPicker`/`CarConnection`, và các mục kiểm thử bị bỏ qua. Lượt này chạy offline; người dùng xác nhận **ESC vẫn bật hoặc chưa kiểm tra được**, nên chưa thử ngắt/kết nối lại Pi thật.

## Lỗi đã tái hiện và sửa

| Tình huống | Trước sửa | Sau sửa |
|---|---|---|
| Đổi sa bàn khi đang dựng bản đồ/tìm ô; sa bàn mới cùng kích thước, cùng xe | Kết quả cũ vẫn có thể được nhận, thay sa bàn mới hoặc hiện ô thuộc cảnh cũ | Chụp định danh sa bàn/xe/bản đồ và phiên chỉnh; bỏ kết quả khác ngữ cảnh |
| Đóng bộ chọn ô khi worker còn chạy | Vẫn giữ future và có thể nhận kết quả muộn khi bị gọi lại | Đánh dấu đã đóng, quên yêu cầu trước khi hủy; không nhận kết quả hoặc bắt đầu việc mới |
| Bấm ngắt kết nối khi I/O cần thời gian đóng | UI chờ `close()`; fake I/O chặn tới 500 ms tái hiện được lỗi | `request_disconnect()` khóa quyền lái và giữ cổng, giao việc dừng/DISARM/đóng cho worker |
| Mất liên lạc với bo, native I/O đóng chậm | Nhịp Qt chờ thủ tục đóng | Chuyển sang cùng luồng đóng nền; chỉ cấp lại cổng sau khi hoàn tất |
| Đổi nguồn/epoch C1 trong lúc đang dựng bản đồ | Kết quả của nguồn cũ vẫn có thể được nhận | Kiểm thêm định danh phiên/nguồn/hệ tọa độ; vòng quét mới cùng nguồn vẫn hợp lệ |
| Nguồn C1 mới tới sau lần tự dựng bản đồ cũ | Cờ “đã thử” cũ có thể làm nguồn mới không thử lại | Đặt lại cờ theo định danh nguồn; vẫn đợi đủ vòng và chỉ gửi một yêu cầu cho nguồn mới |
| Native `close()` báo `OSError` | Đường đóng cũ nuốt lỗi, có thể coi cổng đã nhả | Đường đóng nền yêu cầu báo lỗi đóng; giữ cổng và hiển thị lý do; Future đang đóng không được hủy |

Nghiệp vụ tìm ô/dựng bản đồ chuyển sang [application/slot_search.py](../autopark/application/slot_search.py). `SlotPicker` giữ widget và nhận kết quả trên UI. Alias cũ `ui.slot_picker.search/build_real` còn dùng được. Comment/docstring mới viết bằng tiếng Việt.

Lỗi trong đường `request_disconnect()` giữ cổng ở trạng thái chưa nhả. Không mở reader mới, không ARM và không cho phiên đỗ mượn I/O trong lúc đóng. Các chốt START, thông số xe, GPIO, firmware và readiness không đổi.

## Rà lớp cũ

| Lớp | Phần đã kiểm | Quyết định |
|---|---|---|
| `MainWindow` | Chỉnh/đổi sa bàn, plan/cancel/preview/run/stop, dựng link, mượn/trả quyền lái, đóng cửa sổ | Giữ Session/VehicleLink làm nơi quyết định an toàn; chưa chia nhỏ bố cục chỉ để giảm số dòng |
| `SlotPicker` | Future bản đồ/tìm ô, thay ngữ cảnh, chọn ô/va chạm, đóng | Tách tính toán khỏi UI và chặn kết quả cũ như trên |
| `CarConnection` | Kết nối/hủy, chuyển quyền reader, mất mạng, đóng, quyền lái/ARM | Giữ một chủ I/O; bổ sung trạng thái đóng để UI vẫn đáp ứng |

`MainWindow` còn luồng cấu hình bo/định vị và chẩn đoán standalone. Đây là phần nên tách tiếp bằng cổng riêng khi thay tính năng tương ứng. Chốt trong UI chủ yếu phục vụ trạng thái nút và thông báo; chốt quyết định START trong Session/VehicleLink vẫn cần giữ, không xóa vì nhìn giống điều kiện lặp.

**Giới hạn đóng:** khi phiên tự đỗ đang mượn I/O, vẫn dùng đường đóng đồng bộ đã có, tránh để worker đóng cùng lúc bộ bám tiếp tục poll/gửi. Cần thiết kế bàn giao quyền từ controller trước khi đưa nhánh đó ra nền. CLI gọi `disconnect()` vẫn có ngữ nghĩa đồng bộ; shell đóng ứng dụng qua bootstrap ở nền. Không bảo đảm giới hạn thời gian cứng nếu native backend không trả về.

## Thử giao diện

Runner `stress_ui.py` dựng app qua bootstrap mới, chặn kết nối thiết bị, dùng bản ghi C1 để thử hiển thị và dùng planner thật cho SIM:

- **100 lần chuyển trang:** trung vị 4,10 ms, p95 6,68 ms, lớn nhất 39,68 ms; không có lần trên 100 ms.
- **12 lần lập rồi hủy**, sau đó lập/xem trước/chạy SIM: hoàn tất, không va chạm, không có ngoại lệ Qt.
- **8 lượt mỗi góc nhìn**, tổng khoảng 28 giây FSD 2D và 28 giây FSD 3D; C1 phát lại 10 Hz, chuyển động hiển thị tổng hợp.
- FSD 2D khoảng **54,6 Paint/s**; FSD 3D khoảng **23,8 Paint/s**. Khoảng heartbeat lớn nhất tương ứng 29,8/84,5 ms; không có khoảng trên 100 ms trong cửa sổ đo. Đây là số sự kiện vẽ, không phải cam kết FPS live hoặc số tư thế xe khác nhau.
- Đóng cửa sổ khoảng 19,6 ms; không còn thread tên `autopark*`/`slot_finder*` của runner; cache đường cuối có 5 mục, trong giới hạn 16.

Lượt đo chạy cùng bộ kiểm hồi quy trên laptop, ở Qt offscreen 1440×900, bản đồ C1 đã ghi và đường hiển thị tổng hợp. Đo trước các sửa bổ sung về đổi nguồn C1/báo lỗi đóng cổng; những sửa này được kiểm tiếp bằng bộ hồi quy cuối, không đổi bộ vẽ. FSD 3D **chưa đạt 60 FPS**. Không suy kết quả này thành cam kết hết giật trên mạng/camera thật. `stress_2d.png`, `stress_3d.png`, `stress_ui.json` lưu nguyên ảnh và số đo trong thư mục bằng chứng.

## Khôi phục phần kiểm thử bị bỏ qua

- Torch 2.11.0 CPU, torchvision 0.26.0 và ONNX trong môi trường riêng dưới `runs/`; không cài đè môi trường app. Nhóm bổ sung: **234 đạt, 3 bỏ qua do dữ liệu thật**.
- Lõi C++: **2 test đạt**, gồm vector đúng và vector cố tình sai một bit. Dùng MSVC có sẵn và bản sao nguồn đường dẫn ASCII, đối chiếu SHA-256 trước build; không sửa firmware.
- QEMU: **7 test bo ảo đạt**. Dùng gói Espressif đúng phiên bản đã ghi trong dự án, kiểm checksum của bản phát hành; biên dịch bản sao firmware trong thư mục riêng. Không nạp vào ESP32 và không sửa `configs/thiet_bi.json`.
- OpenGL: **1 test GPU thật đạt** với Qt Windows; phần hình học và fallback CPU tiếp tục được kiểm riêng.

Một mục “bỏ qua lúc thu thập” do thiếu Torch đại diện cho cả module, không phải một test. Không cộng các số giữa các lượt vì có ca chạy trùng. Các dữ liệu lịch sử, WoodScape/DROW/RoadAnomaly21 và cache thật không có trên máy vẫn được phân loại là thiếu dữ liệu; không tạo dữ liệu giả để nhận là đã kiểm ca thật.

Bằng chứng và kết quả toàn bộ cuối: `runs/architecture_review_20261210/`. `source_before_review.zip/json` giữ trạng thái trước sửa, các XML/log `*_before` giữ ca lỗi ban đầu, `completion.json` tổng hợp theo định danh và hàm băm. Xem thêm [bàn giao](../BAN_GIAO_CODEX.md).

Lượt toàn bộ đầu bị dừng vì bộ chạy kiểm thử tự nhập lại `pytest` khi Windows spawn worker của test scan odometry. Đã sửa bằng chốt `__main__`, kiểm nhập theo `__mp_main__` không chạy lại suite, rồi chạy lại toàn bộ. Lượt lỗi của bộ chạy được giữ ở `full_attempt1*`, không dùng để báo đạt và không tính là lỗi ứng dụng.

## Kết quả kiểm cuối

Lượt toàn bộ trong môi trường CPU riêng: **3,273 đạt, 22 bỏ qua**. Lượt tích hợp nhóm liên quan trong môi trường app gốc: **552 đạt, 0 bỏ qua**. Tổng hợp theo `classname + name`, cộng bằng chứng công cụ riêng và test ngân sách planner: **3,284 đạt, 12 bỏ qua; không còn lỗi chưa xử lý**. Không cộng số test giữa các lượt. Một lượt thiếu công cụ không phủ định bằng chứng đã chạy đạt cùng ca trên môi trường riêng. Cả hai lượt đều dùng bản sửa nguồn C1 cuối; mã không đổi trong từng lượt và hash được lưu.
