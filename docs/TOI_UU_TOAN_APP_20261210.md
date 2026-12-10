# Kiểm và tối ưu ứng dụng · 10/12/2026

Đã dùng hai agent kiểm FSD và luồng quan sát, rồi tích hợp và kiểm lại năm trang chính. Giữ các thay đổi có sẵn; không commit/push hoặc nạp firmware. Các phép đo tối ưu dùng Qt offscreen, dữ liệu ghi/tổng hợp; có thêm phiên cửa sổ thật đọc Pi với chốt chặn ARM và lệnh chuyển động.

| Phép đo | Trước | Sau |
|---|---:|---:|
| Vẽ sa bàn 10 xe đỗ + một xe đang quay | 23,86 ms/khung | 2,94 ms/khung |
| Cập nhật bốn camera 1280×720, trung vị callback | 17,33 ms | 10,71 ms |
| Cập nhật camera khi cửa sổ ẩn | 14,47 ms | 0,23 ms |
| Cập nhật trang cảm biến đang hiện | 1,67 ms | 0,51 ms |
| Đóng trang có reader giả cần 300 ms để dừng | 302,34 ms trên UI | 2,38 ms trên UI |
| Vẽ FSD 3D khi xe ảo di chuyển | 26,29 ms | 24,36 ms |
| Kéo góc nhìn FSD 3D | 41,01 ms | 35,27 ms |
| Xoay xe đích FSD 3D | 24,85 ms | 19,04 ms |

Các dòng là phép đo riêng, không cộng hoặc quy thành mức tăng FPS toàn app. FSD được đo xen kẽ trước/sau trên cùng bản đồ 1201 ô vật cản. Thời gian CPU nhỏ chịu ảnh hưởng tiến trình khác trên laptop.

## Đã sửa

- **Sa bàn:** dùng cache của Qt cho xe/vật cản; đổi góc, kích thước, lái, đèn hoặc chọn đối tượng vẫn làm mới đúng. Không dựng lại tư thế không đổi. Kiểm ảnh nhiều góc: chênh rất nhỏ ở mép khử răng cưa, không đổi hình học.
- **Camera và tab ẩn:** dùng BGR trực tiếp của Qt với bản sao ảnh có quyền sở hữu; bỏ chuyển màu dư thừa. Tab ẩn vẫn giữ đọc dữ liệu, bàn giao reader và ghi cảm biến; bỏ đổi ảnh/định dạng/vẽ không cần thiết.
- **Cảm biến/Kết nối:** không đặt lại stylesheet khi màu không đổi. Đóng reader không chờ trên luồng UI; quyền đọc chỉ nhả sau khi reader dừng thật.
- **FSD 3D:** giữ lại đường/lưới đã chiếu; cache tối đa 16 mục, 4 MiB tọa độ nguồn. Khi tương tác, tránh dựng các lô vẽ chỉ dùng một lần. Giữ đủ mặt, thứ tự che khuất và tỷ lệ mét.
- **Đổi nguồn LiDAR:** xóa lịch sử/định vị nguồn cũ và từ chối kết quả nền cũ khi source hoặc hệ tọa độ đổi.
- **Tự dựng bản đồ C1:** lượt live thật có 30 vòng nhưng chỉ còn 19 sau đoạn khởi động, khiến thao tác tự động thất bại một lần rồi mắc ở trạng thái chờ. Nay dùng cùng điều kiện số vòng sau khởi động với bộ dựng bản đồ; hiển thị tiến độ gom vòng, chỉ ghi nhận yêu cầu tự động đã được nhận và giới hạn thử lại khi yêu cầu bị từ chối. Không hạ số vòng, bỏ kiểm đứng yên hoặc nới chốt START.
- **BEV:** vòng quét mới hoặc hết hạn được cập nhật cả khi số thứ tự camera chưa đổi. Sau xóa ảnh, bật/tắt sọc không được dựng lại ảnh cũ. Đóng renderer trên worker sau render đang chạy; không chờ trên UI. Thay chế độ sọc giữ đúng tư thế và epoch.

## Kiểm chứng

**450/450 kiểm thử tích hợp đạt**, không bỏ qua. Bao gồm năm trang, chia sẻ kết nối, ẩn/hiện, đóng/mở, quay/kéo đích, metric, dữ liệu stale, callback nền đến muộn, biên 30/31 vòng C1, STOP giả lập và chốt cấm lái với firmware thử. Runner chặn mở serial và socket thật.

Replay qua bộ đọc thật trong RAM: **320 ảnh + 40 vòng LiDAR**, không lỗi; hàng đợi cuối bằng 0. Sau sửa, chuyển năm trang trong phép đo shell mất khoảng **6–71 ms**, không trang lỗi; các cửa sổ đo sau khởi tạo không có khoảng heartbeat trên 100 ms. Không coi đây là bảo đảm cho mọi cấu hình hoặc lúc khởi tạo thư viện lần đầu.

Hai vấn đề vòng đời BEV mà agent ghi ngoài phạm vi được agent điều phối sửa tiếp và kiểm bằng `test_surround_panel_lifecycle.py`; báo cáo agent gốc được giữ nguyên làm bằng chứng trước sửa.

## Kiểm trên Pi thật

Đã mở phiên app mới, bấm kết nối một lần và xem camera/C1, BEV, FSD 2D/3D, cảm biến qua kết nối chung. Phiên live 10 phút không có ngoại lệ ứng dụng; các snapshot liên lạc đã thu đều DISARMED, effort 0, tuổi ảnh tối đa 125 ms ở các lần lấy mẫu 5 s. Đây không phải kiểm hết mọi khung. Không ARM, gửi lệnh chuyển động hoặc nạp firmware.

Phép đọc live phát hiện lỗi 30 vòng/19 vòng sau khởi động nêu trên. Sau sửa và mở lại app, chỉ chọn FSD 2D: bản đồ **tự lên**, tìm được **1 ô**, không bấm cập nhật bản đồ. Bản ghi tự động được bộ dựng chấp nhận với đủ **20 vòng sau khởi động**; `live_map_verified/capture_check.json` và `status.json` giữ bằng chứng. Mã UI đang nạp được đối chiếu hash với bản trên đĩa.

Lượt live vẫn ghi nhận khựng lúc khởi tạo trang lần đầu và một số khoảng heartbeat FSD 3D trên 100 ms khi dựng bản đồ/tương tác; không tuyên bố hết mọi giật khung. Log FFmpeg còn cảnh báo MJPEG APP khi mở camera, nhưng phiên quan sát tiếp tục nhận đủ bốn ảnh. Không kết luận phần nguồn/USB đã hoàn toàn hết lỗi.

Kết thúc: đã đóng các phiên kiểm tra, nhả toàn bộ cổng; Pi không thêm thiếu áp/quá dòng/ngắt USB, cờ nguồn 0. Giữ cửa sổ cũ của người dùng, cần mở lại để nhận bản sửa. `completion.json` tổng hợp kết quả cuối; chưa commit/push.

**Giới hạn:** FSD 3D vẫn khoảng **34–36 cập nhật tư thế/s** ở cảnh ghi đã kiểm; chưa đạt 60 FPS. Không dùng phương án cache ảnh làm tăng khựng khi có vòng quét mới. Chưa nghiệm thu tự đỗ thật, GPU/3DGS hoặc mọi thiết bị khác. Mở lại ứng dụng để nạp mã mới.

Bằng chứng: `runs/app_optimization_20261210/` gồm báo cáo/diff riêng của hai agent, `items_before/`, `items_after/`, `shell_before/`, `shell_after/`, `integration_tests.xml`, và các phiên `live_review/`, `live_final/`. Lượt `live_review` đầu đo tuổi camera bằng hai đồng hồ khác nhau trên Windows; không dùng trường tuổi ảnh của lượt đó. Lượt cuối dùng `time.monotonic` đúng với nguồn ảnh và lưu hash mã UI được nạp.
