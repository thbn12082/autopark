# Checklist tích hợp bộ ghi chẩn đoán — 12/12/2026

**Kết quả tích hợp của agent chính:** xem [báo cáo bộ ghi](BO_GHI_CHAN_DOAN_20261212.md). Đã chạy 260 test Python, 5 bài C++, đối chiếu dump C++→Python, kiểm 0 vi phạm kiến trúc và build ba profile. Đã sửa nhầm enum state=0 trong bản thảo agent: DISARMED=1, BOOT=0. Checklist gốc dưới đây được giữ làm lịch sử đề xuất; không phải tuyên bố mọi phép đo trên bo đã hoàn tất. Mục thời gian thực/ISR trên bo và xác minh đầu nối vẫn chưa làm.

Tài liệu này là danh sách kiểm tra ngoại tuyến, không phải xác nhận đã duyệt mã tích hợp. Nguồn được cung cấp chỉ gồm hợp đồng và hai tệp SpeedEstimator C++; chưa thấy main.cpp, Recorder, decoder, evaluator hoặc runner của agent chính. Chưa chạy kiểm thử hay biên dịch. Không có thao tác phần cứng, mạng, SSH, serial hoặc flash được thực hiện hay cho phép bởi tài liệu này. ESC vẫn bật.

## Phạm vi và đường lệnh

- [ ] Profile chẩn đoán được bật tường minh; cờ mặc định, acquisition, calibration và SpeedEstimator hiện hữu không bị đổi. Biên dịch cả profile bình thường và chẩn đoán bằng toolchain đã có sẵn, không tải phụ thuộc và không upload.
- [ ] Core luôn DISARMED trong profile này; xác minh giá trị enum thật tương ứng với trường state. Mẫu kiểm thử dùng state=0; cần đối chiếu enum khi tích hợp.
- [ ] Chỉ nhận đúng HELLO, CAPTURE <100..4000>, STATUS, DUMP, ABORT, CLEAR. Kiểm thử bộ phân tích bằng bộ đệm giả với ARM, PING, lệnh ga/lái, gói vehicle v1, token thừa, số âm, tràn số và dòng quá dài.
- [ ] Lệnh bị từ chối chỉ tăng rejected_commands; không thể đi tới dispatcher lái xe, arm, điều khiển tốc độ hoặc thay PWM khỏi 1500 µs. Không tự bổ sung hỗ trợ ARM.
- [ ] Trước, trong và sau capture, kể cả abort/overflow, yêu cầu PWM vẫn trung tính và effort bằng 0. pwm_setup_ok phản ánh kết quả thiết lập thật, không được đặt thành công mặc định.

## ISR, khóa và thời gian

- [ ] Caller dùng chung portMUX cho start/add/expire/abort/clear và cập nhật metadata liên quan; Recorder không giấu khóa ISR bên trong. Dùng biến thể khóa đúng với ngữ cảnh task/ISR.
- [ ] ISR CHANGE đo mức pad GPIO4 thật. Không dùng ledcRead, PWM requested hoặc lịch dự kiến để tạo EDGE. Kiểm tra các hàm được gọi trong ISR có phù hợp ngữ cảnh thực tế.
- [ ] Vùng khóa ngắn: kiểm tra pha, ghi một bản ghi và cập nhật chỉ số. Không dump, CRC/COBS, Serial, cấp phát hay sao chép cả bộ đệm trong ISR hoặc vùng khóa.
- [ ] started_us lấy từ esp_timer tuyệt đối 64 bit. t_us tương đối không âm; sample_us và received_us giữ được lookback âm. Không ép lookback thành uint32 rồi coi là thời gian tương lai.
- [ ] Đồng bộ timestamp và thứ tự ghi khi task/ISR tranh chấp: từng loại không giảm thời gian; không áp đặt thứ tự timestamp toàn cục giữa các loại.
- [ ] t_us >= duration làm expire, không tăng dropped. END không vượt duration; bản ghi đã lưu đều có t_us < duration. Kiểm thử các điểm ngay trước, đúng và sau hạn.
- [ ] Chuyển sang Frozen hoàn tất trước khi exporter đọc; không còn đường ghi vào mảng hoặc metadata đang xuất. Mọi thay đổi rejected_commands sau freeze phải được xử lý nhất quán với yêu cầu dump bất biến.

## Bộ nhớ, overflow và nhiều lần capture

- [ ] Mảng cố định: RAW 4200, CONTROL 512, EDGE 512, GUARD 64; không cấp phát động trong Recorder. Đặt đối tượng lớn ở vùng lưu trữ phù hợp, không vô tình đặt trên stack task.
- [ ] Tổng payload dây của các mảng đầy là 126504 byte, chưa tính header/footer và metadata. Đây không phải sizeof Recorder.
- [ ] Đo sizeof từng struct, Recorder, stack và bộ đệm Serial trên ABI đích. Nếu RawRecord/ControlRecord/EdgeRecord/GuardRecord lần lượt là 28/40/8/8 byte thì riêng mảng là 142688 byte; phải xác minh thay vì dùng con số này làm kết quả đo.
- [ ] Tại lần tràn đầu tiên: không ghi đè, giữ nguyên count thực lưu, tăng đúng dropped của loại bị tràn, đóng reason=3. Thử riêng cả bốn mảng và các lần add tiếp theo sau freeze.
- [ ] start chỉ thành công ở Idle. CAPTURE khi Capturing hoặc Frozen không xóa dữ liệu cũ. CLEAR khi đang chạy phải bị từ chối; CLEAR sau freeze mới cho phép bắt đầu capture mới.
- [ ] rejected_commands reset khi bắt đầu capture hợp lệ, không reset bởi start bị từ chối. ID mới khác 0; không xen các capture trong một dump.

## Loop guard và việc xuất dữ liệu

- [ ] main thực sự đo khoảng cách giữa các lượt loop và gọi add_guard khi vượt ngưỡng đã công bố. Chỉ khai báo GuardRecord mà không có đường ghi là thiếu chức năng.
- [ ] Kiểm thử loop guard bằng đồng hồ giả: loop chạy đều, stall dài, biên ngưỡng, freeze giữa stall và overflow GUARD. Không lấy khoảng cách CONTROL thay cho loop gap thật.
- [ ] Khi Capturing, không có log, handshake response hoặc STATUS chen vào Serial. Quy định xử lý lệnh trong giai đoạn này phải bảo toàn yêu cầu im lặng.
- [ ] frame_count chỉ có dữ liệu xuất khi Frozen; thứ tự HEADER, RAW, CONTROL, EDGE, GUARD, END; sequence liên tục từ 0. END luôn có mặt, kể cả abort và overflow.
- [ ] Serialize từng trường theo little endian, không memcpy struct có padding. Kiểm tra CRC16 CCITT FALSE, COBS và delimiter bằng vector độc lập. Giới hạn raw 64 và encoded 80 byte được kiểm tra trước ghi.
- [ ] Serial.write có thể trả 0 hoặc ít byte hơn yêu cầu. Cursor chỉ tiến theo số byte thực nhận; giữ frame và offset qua nhiều lượt, không mất delimiter hoặc footer.
- [ ] Dùng sink giả trả chuỗi số byte 0, 1, 2, phần còn lại và lỗi giữa chừng. Timeout không được biến dump thiếu thành capture hoàn chỉnh. Thử dump lại từ Frozen và đối chiếu byte bất biến.

## Dữ liệu lỗi và replay

- [ ] RAW giữ cả hi/lo, mean_raw và counter dù đọc lỗi; validity quyết định có được dùng làm phép đo. Không bỏ bản ghi lỗi hoặc mask dữ liệu lỗi thành góc hợp lệ.
- [ ] Counter là tích lũy từ boot: phân biệt giá trị lịch sử ổn định với tăng mới trong capture; phát hiện giảm bất thường hoặc reset.
- [ ] CONTROL là snapshot đúng lần update SpeedEstimator 100 Hz, không ghép mean, counts và flags từ các thời điểm khác nhau. Replay dùng sample time và input_ok gốc, không thay bằng received_us hoặc t_us.
- [ ] Replay dùng cấu hình 220980, +1, cửa sổ 5, max_failures=0 và các giới hạn đã cung cấp. Khớp phép chia nguyên C++, nối vòng 14 bit và cơ sở thời gian khi chuyển µs sang ms.
- [ ] Cửa sổ lạnh cần 6 mẫu tốt cho 5 khoảng. Capture có thể bắt đầu giữa lịch sử: bỏ so sánh tốc độ ở cửa sổ đầu và so delta counts, không so tổng tuyệt đối.
- [ ] Sau input lỗi, has_last bị xóa; mẫu tốt đầu tiên nối lại mà không cộng bước nhảy, rồi mới tích lũy cửa sổ mới. Kiểm tra riêng lỗi, glitch >4096 và khoảng hở >50 ms theo nguồn đã cung cấp.
- [ ] RAW→mean chỉ có kết luận replay nếu tái hiện chính xác acquisition thật. Nếu thiếu thuật toán hoặc trạng thái đầu, báo unknown; không gọi unknown là pass.

## PWM và ý nghĩa kết luận

- [ ] Tính high width từ cặp cạnh lên/xuống và rise period từ các cạnh lên độc lập. Mức lặp, cạnh thiếu, cả chu kỳ bị thiếu và không có cạnh đều phải được báo.
- [ ] So với danh định 1500 µs và 20000 µs; công bố rõ dung sai và yêu cầu đủ quan sát là tiêu chí phần mềm. Không trình bày dung sai ISR như độ chính xác phần cứng đã đo.
- [ ] PWM requested bằng 1500 không thay thế phép đo pad. Pad GPIO4 cũng không xác minh giắc ESC, điện áp hay tín hiệu tại đầu ngoài.
- [ ] capture_complete chỉ phản ánh reason=1 và footer/count hợp lệ. data_quality_ok còn xét validity, counter, khoảng hở, dropped, guard, setup PWM và độ đầy đủ quan sát.
- [ ] motion_verified và pwm_connector_verified luôn false. Không suy ra hỏng cảm biến từ tốc độ 0; không tuyên bố đã sửa motor, cảm biến hoặc xác minh cơ khí.

## Runner và kiểm chứng ngoại tuyến

- [ ] CLI mặc định chỉ phân tích tệp. Runner nhận port được tiêm vào và có handshake neutral-only tường minh, giới hạn thời gian cho từng bước lẫn toàn phiên.
- [ ] Không tự mở cổng thật, dò cổng, kéo DTR/RTS, reset khi kết nối lại, gửi ARM/PING hoặc thử protocol thường khi handshake sai. Kiểm thử bằng port giả có ghi nhật ký toàn bộ lời gọi.
- [ ] Kiểm thử đọc phân mảnh, timeout, mất footer, byte rác, khung sai CRC và nhiều capture nối nhau. Parser dump không được âm thầm loại prose hoặc handshake khỏi dữ liệu.
- [ ] Chạy pytest với tests/test_diagnostic_recorder_adversarial.py trong môi trường ngoại tuyến có sẵn phụ thuộc. Không skip khi thiếu decoder/evaluator; đó là phần tích hợp còn thiếu.
- [ ] Bổ sung host C++ tests cho API Recorder, khóa do caller quản lý, clear/start, capacity và export bất biến; bổ sung runner/parser tests cho lệnh lái bị từ chối và ghi Serial từng phần.
- [ ] Tệp adversarial chỉ dùng các khóa kết quả công khai đã cam kết. Các ca lỗi input/cửa sổ mới chỉ chứng minh quality thất bại, chưa chứng minh mọi chi tiết replay reset; cần unit test có oracle riêng khi API chi tiết đã được xác định.
- [ ] Ghi lại lệnh kiểm thử, phiên bản toolchain và kết quả thực sau khi chạy. Hiện tại không có kết quả chạy hay biên dịch để xác nhận.
