# Bộ ghi ESC / MT6701 — chuẩn bị ngoại tuyến, 12/12/2026

**Cập nhật: đã nạp sau xác nhận ESC tắt và đo trung tính thật trên bo.** Xung GPIO4 1495–1499 µs, chu kỳ 19997–20003 µs; 4000 RAW/400 CONTROL/400 EDGE trong 4 s, không mất mẫu hoặc lỗi mới; tốc độ −1…+1 mm/s. Firmware trên xe hiện là bản chẩn đoán 844a…; chưa nghiệm thu khi motor chạy. [Kết quả nạp và đo](KIEM_TRUNG_TINH_BO_GHI_20261212.md). Các mục kiểm ngoại tuyến dưới đây ghi lại giai đoạn chuẩn bị, trước lượt nạp này.

## Bản chẩn đoán làm gì?

Profile `esp32s3_16mb_diagnostic_neutral` dùng lại main, tác vụ MT 1 kHz, estimator 100 Hz, ToF, IMU và output guard. Nó có giao thức thu riêng; không chuyển bất kỳ byte nào tới bộ nhận lệnh lái. Adapter ESC luôn yêu cầu **1500 µs**. Không có đường ARM, chạy motor, đổi dấu hoặc đổi hệ số. Các profile thường và profile mặc định không đổi chức năng.

Mỗi lần ghi 100–4000 ms vào bộ đệm cố định rồi đóng băng. Không xuất USB trong lúc thu; dump chỉ bắt đầu sau khi đóng băng. Lượt mới không được ghi đè lượt cũ. Tràn bộ đệm hoặc mẫu không lưu được do sai miền/đồng hồ đều dừng ghi, giữ số mẫu và báo mất dữ liệu; không âm thầm bỏ mẫu rồi báo đạt.

| Dữ liệu | Nguồn và ý nghĩa |
|---|---|
| RAW | Hai byte I²C, góc trung bình, thời điểm mẫu và bộ đếm lỗi đọc/jump/timing; giữ cả mẫu không hợp lệ. |
| CONTROL | Đúng đầu vào lần cập nhật estimator, tổng count 64 bit có dấu, tốc độ, validity, state, effort và PWM yêu cầu. |
| EDGE | Ngắt CHANGE trên chính GPIO4, ghi mức pad và đồng hồ `esp_timer_get_time`; không dùng `ledcRead` để giả là phép đo. Không cần dây GPIO41/42. |
| GUARD | Thời điểm output guard can thiệp và khoảng loop bị chậm. |
| HEADER / END | Boot ID, capture ID, hiệu chuẩn, thời lượng, số mẫu, số mất mẫu, lý do kết thúc và yêu cầu bị từ chối. |

Giao thức dump v2 dùng COBS và CRC16, số thứ tự liên tục, kiểu/độ dài cố định, một capture ID và footer bắt buộc. Parser không nhận dữ liệu v1 hoặc lời thoại trộn vào dump. Trong v2 này reason=3 nghĩa bộ đệm không nhận được một mẫu: đầy, sai miền hoặc thời gian lùi; bộ phân tích không được yêu cầu mảng phải đầy mới giữ bằng chứng lỗi này.

## Phân công và kiến trúc

Đã hoàn tất ba vai trò agent: lõi bộ đệm/framing C++; decoder/evaluator Python; kiểm thử đối kháng độc lập. Agent thứ hai gặp giới hạn dịch vụ ở lượt đầu và đã hoàn tất sau khi chạy lại. Agent chính ghép adapter Arduino, phiên thu, chạy thử thật trên máy tính và sửa các điểm không khớp hợp đồng. Báo cáo/mã gốc từng agent được giữ tại `runs/diagnostic_recorder_20261212/agents/`.

- `firmware/esp32_vehicle/src/core/diagnostic_recorder.*`: bộ đệm/framing thuần, không Arduino, không cấp phát động; caller giữ khóa.
- `src/core/diagnostic_command.h`: chỉ nhận HELLO, CAPTURE, STATUS, DUMP, ABORT, CLEAR.
- `src/diagnostic_runtime.h`: adapter sở hữu buffer và portMUX, nối ngắt GPIO4, ghi các điểm đo và xử lý USB không chặn.
- `autopark/transport/diagnostic_recorder.py`: kiểm CRC, schema, timestamp, số lượng/sequence; `diagnostic_serial.py` là adapter mở cổng, không import là mở thiết bị.
- `autopark/evaluation/diagnostic_recorder.py`: phân tích thuần, tách hoàn tất/chất lượng/xác minh vật lý. Replay mean→speed dùng SpeedEstimator hiện có; bỏ lịch sử cửa sổ đầu chưa quan sát và so delta count, không ép speed về 0.
- `autopark/application/diagnostic_recorder.py`: sở hữu vòng đời phiên, timeout, tệp dữ liệu và CLI. Phân tích tệp không mở thiết bị; thu thật cần cờ xác nhận ESC tắt. Không tự CLEAR, retry, DTR-reset hoặc gửi lệnh điều khiển xe.

## Kiểm thử đã chạy

| Kiểm tra | Kết quả |
|---|---|
| Python — decoder, đối kháng, phiên cổng giả và hồi quy firmware/MT/bench/STOP | **260 test đạt**, không skip. |
| C++ — vectors, low-drive, MT acquisition, recorder, runtime giả | **5/5 bài đạt**. |
| Dump C++ qua serial giả ghi ngắt quãng → decoder/evaluator Python | Đọc đủ 400 RAW, 40 CONTROL, 40 EDGE; CRC/sequence/count đúng, replay đạt; xác minh cơ khí vẫn false. Đây là dữ liệu tổng hợp. |
| Kiến trúc Python | **0 vi phạm**. |
| Biên dịch ESP32-S3 Arduino 2.0.17 | Profile chẩn đoán, threshold và sensor-only đều được build; log/ảnh cuối trong hồ sơ bên dưới. Không upload. |

Test đã phủ: tràn riêng từng mảng, thời hạn chính xác, ABORT, không ghi đè, lỗi CRC/COBS, thiếu footer, sai ID/sequence, dữ liệu v1, số âm/64 bit, counter tăng hoặc giảm, input lỗi, cửa sổ tốc độ mới, PWM khác yêu cầu, mất cả chu kỳ/cạnh, từ chối lệnh lái và serial ghi 0/ghi một phần. Kiểm thêm nối epoch millis và phép nhân 64 bit để không làm sai mốc sau 71 phút hoặc khi bộ đếm 32 bit tràn.

Các điểm đã sửa khi tích hợp: DISARMED thực tế là 1 (0 là BOOT); giữ dữ liệu góc không hợp lệ để điều tra; không coi cửa sổ khởi động chưa đủ lịch sử là sai thuật toán; không cho dung sai xung 100 µs che mất sai lệch 45 µs. Tiêu chí phần mềm hiện dùng 1500±8 µs, chu kỳ 20000±100 µs. ISR có thể bị trễ, nên trượt tiêu chí này chưa tự chứng minh xung điện vật lý sai — phải đối chiếu thiết bị đo nếu cần kết luận tại giắc ESC.

## Giới hạn và bước nạp

- Đây là bản dành cho **kiểm tĩnh trung tính**. Nó chưa hỗ trợ ghi motor chạy và không xác nhận ESC đã sẵn sàng, nguồn ESC, biên độ tín hiệu hoặc dây từ GPIO4 tới giắc ESC.
- `raw_to_mean_replay` hiện được báo **unknown**, không giả vờ đã tái dựng đầy đủ trạng thái bộ lọc trước capture. Góc thô và góc đã xử lý đều được giữ; mean→speed đã có replay. Bộ acquisition nguyên bản vẫn được kiểm bằng bài C++ hiện có và không bị sửa thuật toán.
- `motion_verified` và `pwm_connector_verified` luôn false. Build hoặc dữ liệu tổng hợp đạt không thay nghiệm thu phần cứng. Không thay readiness.
- Bộ đệm tĩnh dùng khoảng 143 KB; toàn firmware chẩn đoán khoảng **168 KB / 320 KB RAM** theo linker. Stack, nhịp 1 kHz và độ trễ ngắt dưới tải thật còn phải đo; không khẳng định đã đạt thời gian thực chỉ từ linker.
- Mỗi lượt nạp cần trạng thái ESC tắt vì ESP32 sẽ khởi động lại. Lượt hiện tại đã được người dùng xác nhận tắt, sao lưu/verify/nạp/đo xong. Dòng ROM/USB reset trước capture đã được giữ trong `.startup.bin`; không coi việc mở cổng là chắc chắn không reset.

Hồ sơ: `runs/diagnostic_recorder_20261212/` có `tests.xml`, `host_vs18/Testing/Temporary/LastTest.log`, `host_dump.bin`, `host_dump_analysis.json`, `firmware_build_final.log`, `manifest.json` và `candidate.bin`. `candidate.bin` là app image, không phải ảnh ghép bootloader. Nạp phải dùng manifest/hash đã kiểm; không suy từ môi trường build mặc định. Chưa commit/push.
