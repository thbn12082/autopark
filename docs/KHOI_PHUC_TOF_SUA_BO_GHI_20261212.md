# Kiểm ToF trước, MT6701 và sửa bộ ghi · 12/12/2026

**Kết quả cuối: lượt1545 µs trên kê đã đạt cả bộ kiểm và quan sát người dùng.** Đỉnh quy đổi82 mm/s; không vượt tốc, không cờ đảo chiều sau dừng theo ngưỡng đang dùng. Vẫn giữ CONTROL nhỏ nhất−4 mm/s sau trung tính; không tuyên bố tín hiệu tuyệt đối không có mẫu âm. Sau khoảng0,400 s từ PWM trung tính,324 mẫu cuối bằng0 trong3,230 s. Không lỗi đọc/glitch/timing mới, PWM và replay đạt. Người dùng xác nhận “Có, bánh quay tiến rồi dừng; đã tắt ESC”.

Kiểm cuối20 s: MT1000/1000 mẫu0, DISARMED; ToF trước khỏe1000/1000,968 mẫu có khoảng cách716–759 mm; ba ToF khác cũng khỏe. Cổng đã nhả, không có worker/lượt motor chờ. Mức1545 là **kết quả một lượt trên kê**, chưa chứng minh tốc độ có tải/độ lặp lại hoặc cho phép tự đỗ. Readiness giữ false.

Hồ sơ cuối `runs/explicit_1560_20261212/context1545a/audit_summary.json`, `observed/operator_observation.json`, `finalTofMt01/summary.json`. Capture motor SHA`42843abd82af38c8ab5040dd40cff2e6763a69288fa52a34d56b9d2d951be32c`. Đủ4000 RAW/400 EDGE;401 CONTROL gồm1 snapshot ban đầu và400 chu kỳ, tuổi mẫu giữ nguyên. Mục “đang chờ” ở cuối tệp là mốc trước lượt này.

## ToF trước

Khi ESC tắt, `tofcheck01` có 1000/1000 mẫu ToF trước không khỏe; ba kênh còn lại khỏe. MT6701 trong cùng20 s có1000/1000 tốc độ0. Khởi tạo lại ESP32 bằng truy vấn chip/reset, không ghi flash, giúp ToF trước phục hồi:

| Cửa sổ | ToF trước khỏe | Khoảng cách đọc được |
|---|---:|---:|
| `tofcheck02`,30 s sau khởi tạo lại |1500/1500|695–736 mm;1480 mẫu có range|
| Lượt motor1550 `fixed1550a` |334/334|Có dữ liệu trong phiên; chưa dùng làm mốc thước|
| `tofcheck03`,30 s sau tắt ESC |1500/1500|704–747 mm;1475 mẫu có range|
| `linkrecovery01`,20 s |1000/1000|702–745 mm;983 mẫu có range|

Không có lỗi giao tiếp mới trong các lượt đọc riêng. Đây là khôi phục/kiểm quan sát, không phải hiệu chuẩn khoảng cách hoặc xác định nguyên nhân mất health ban đầu. Kênh trái có lúc ngoài tầm nhưng health vẫn tốt; không gán vùng đó là trống.

## Dao động MT ở mức1550

Sau sửa mốc bộ ghi, đã thử một nhịp1550 µs, tối đa0,3 s, trên kê và có người quan sát. Người dùng thấy bánh quay tiến rồi dừng, không thấy hồi ngược và đã tắt ESC. Bộ kiểm dừng sớm theo dự báo tốc độ; đỉnh quy đổi157 mm/s, còn vượt cận150 mm/s nên giữ `ok=false`.

CONTROL100 Hz sau PWM trung tính có đáy−6 mm/s; telemetry50 Hz đáy−5 mm/s nên không kích cờ opposite trong bản tổng hợp50 Hz. **Không được nói không còn mẫu âm:** bản ghi dày hơn vẫn giữ mẫu−6. Sau trung tính khoảng0,381 s,338 mẫu CONTROL cuối bằng0 trong3,369 s. Đủ4000RAW/400CONTROL/400EDGE, chất lượng dữ liệu đạt. Biên âm nhỏ hơn lượt1560 trước, chưa đủ kết luận đã xử lý dứt điểm hoặc lặp lại ổn định.

Hồ sơ: `runs/explicit_1560_20261212/fixed1550a/`. Capture SHA`7a45f139017bda5a2dddf830e747a0e89d2b49060f926c48ec34d00228ac7d89`.

## Ba phần sửa trong bộ ghi

1. **Mốc CONTROL:** trước đây dùng thời điểm đọc MT trước các thao tác I²C/ToF cho cả sự kiện đầu ra. Nay lấy mốc ngay trước yêu cầu cập nhật PWM; `sample_us` và `received_us` giữ nguyên. Kiểm giả có6 ms chênh giữa đọc và phát đã thất bại trên mã cũ, đạt sau sửa. Không tăng dung sai15 ms hoặc±8 µs.
2. **Xuất USB:** nhánh trace/diagnostic nay kiểm trạng thái Serial trước khi đưa khung sang bộ đệm. Giữ nguyên con trỏ khung dở/trang khi chưa kết nối. Mô hình HWCDC ngắt/nối lại và ghi từng phần tái hiện việc mất byte của mã cũ và đạt với bản sửa. Trên xe đã xuất lại đủ các cửa sổ sau sửa; chưa coi mọi nguyên nhân ngắt USB đã được nghiệm thu dài hạn.
3. **Ngữ cảnh đầu cửa sổ:** khi START được chấp nhận, lưu trạng thái đầu ra đang có hiệu lực tại`t=0`, với đúng góc/counts và mốc sample/received của chu kỳ trước. Chỉ nhận snapshot đã có, không quá20 ms, DISARMED, PWM1500/effort0 và dữ liệu hợp lệ. Đây **không phải mẫu MT mới hoặc giả định trạng thái từ tương lai**. Các mẫu điều khiển tiếp theo giữ thời điểm thực. Bản ghi có thể có401 CONTROL gồm1 snapshot và400 chu kỳ; decoder/cửa sổ phát lại hiện có được đối chiếu bằng dump C++.

Không thay cách đọc/gộp góc, công thức vận tốc, chiều MT, hệ số, ga, ngưỡng dự báo/STOP, timeout hoặc readiness. Các sửa này làm phép đo đúng và tin cậy hơn; không được dùng chúng làm bằng chứng loại bỏ dao động vật lý.

## Firmware và kiểm thử

| Bản đã nạp | SHA đầu | Byte | Phạm vi |
|---|---|---:|---|
| Output clock |`d092e8f5`|325408|Mốc yêu cầu đầu ra|
| USB link |`3400f680`|325424|Giữ khung khi USB chưa nối|
| Initial context — hiện hành |`79e365c0`|325504|Thêm trạng thái ban đầu có bằng chứng|

SHA hiện hành đầy đủ: `79e365c0da1b6b0d742e9c210f4170f981eddec9b099cc159f2a1db8f551b4d8`. Vẫn firmware1.7, MT−1/220980 µm/vòng, ESC+1. Mỗi lần đều sao lưu, verify trước nạp, đọc lại và đối chiếu trên Pi/laptop; bootloader/phân vùng và byte ngoài ảnh ứng dụng trong vùng sao lưu giữ nguyên.

**198 test Python,8/8 bộ C++ và kiểm kiến trúc đạt.** Bộ thử snapshot giữ đúng mốc mẫu âm so với đầu capture, từ chối đầu ra cũ/đang có ga; dump C++ có lệnh sai chủ ý nên evaluator giữ `commands_rejected`, nhưng PWM và speed replay đạt. Không sửa dump để làm xanh kết quả.

Nguồn/evidence nằm trong `runs/mt6701_tonight_20261212/`: các thư mục`output_clock_fix`, `usb_link_fix`, `initial_context_fix`, các bản`deployed_*`, XML và`initial_context_fixture_audit.json`.

## Giữ các lượt không đạt

`gentle1550a`: chỉ trung tính, thiếu độ phủ CONTROL ở đuôi; không ARM.

`final1545a`: xuất PAGE dừng giữa trang, giữ capture dở52.095 byte. Thử lấy lại không nhận HELLO; giữ wire/log và không coi là phép đo đạt. Sau đó reset bo khi ESC tắt để phục hồi.

`final1545b`: chỉ trung tính, thiếu ACK khi xuất; không ARM. Pi vẫn nhận USB và không báo thiếu áp; chưa đủ kết luận lỗi cáp hay nguồn.

`usbverified1545a`: xuất đủ hai capture; cửa sổ thứ hai thiếu ngữ cảnh cho xung trước CONTROL đầu. Xung thực1498–1500 µs, không nới ngưỡng để bỏ trạng thái unknown. Sửa snapshot giải quyết thiếu bằng chứng đầu cửa sổ.

## Trạng thái trước lượt motor — lịch sử

`context1545a`: ba cửa sổ trung tính trên ảnh mới đều đạt, tất cả tốc độ0, không lỗi truyền/capture; bốn ToF khỏe. Worker PID4699 giữ cùng USB, boot1682274093/session3385711015, chưa có quyền motor. Đang hỏi người dùng bật ESC/kê chắc/ở cạnh cho **một nhịp1545 µs≤0,3 s**. Phải đọc trạng thái/tuổi mẫu trực tiếp trước cấp; không dùng lại xác nhận cũ. Nếu chưa có trả lời thì chỉ giữ DISARMED/PING. Chưa commit/push.
