# Khoanh vùng motor chưa quay · 12/12/2026

**Chưa xác định thủ phạm duy nhất. Đã kiểm phần trung tính khi ESC tắt và chuẩn bị một phiên giữ nguyên USB qua lúc bật ESC; không thử ga hoặc đổi chiều/hệ số.** Firmware trên xe vẫn là bản chẩn đoán `844a…`, chỉ phát trung tính và không nhận giao thức lái.

## Đối chiếu GitHub theo yêu cầu người dùng

Đọc trực tiếp nhánh mặc định trên GitHub: commit [6d3ec26](https://github.com/thbn12082/autopark/commit/6d3ec26b846bc4c967d1e87eeaae0e7d2b8b4f04), trùng HEAD máy hiện tại. Không pull/merge đè các sửa đang làm.

- [Hồ sơ điện](https://github.com/thbn12082/autopark/blob/6d3ec26b846bc4c967d1e87eeaae0e7d2b8b4f04/docs/LAP_RAP_DIEN_2D.md): QuicRun 1060 Brushed, motor 280–60T, ESC Signal GPIO4, servo GPIO5 và GND tín hiệu chung.
- Cũng hồ sơ này ghi LiPo 2S 7,4 V/1500 mAh là **pin dự định dùng**. [Nguồn của hình README](https://github.com/thbn12082/autopark/blob/6d3ec26b846bc4c967d1e87eeaae0e7d2b8b4f04/docs/images/readme/SOURCES.md) nhắc không vẽ pack LiPo dự kiến như phần cứng đã xác nhận.
- Đã tìm trong hồ sơ/config ở đúng HEAD và đọc sơ đồ nguồn; **chưa có vị trí jumper Mode/Batt thực tế được xác nhận**. Không suy mặc định của nhà sản xuất hoặc hình minh họa thành trạng thái chiếc ESC trên xe. ESP32 hiện không đo điện áp nguồn động lực.

## Điều đã loại trừ được, điều chưa loại trừ

1. GPIO4 tạo trung tính đúng thời gian và MT đọc ổn trong cửa sổ ESC tắt đã đo; không chứng nhận biên độ/dây tại giắc ESC hoặc điện áp pin.
2. Bộ ghi trước đặt DTR/RTS=False/False khi mở cổng có log USB reset. Pyserial POSIX cập nhật DTR trước RTS; không được xem “không gọi reset” là chắc chắn bo không reset.
3. **Không quy nguyên nhân motor cũ cho lỗi này:** lượt motor mới nhất trước bộ ghi dùng cầu nối mặc định và boot ID 1009793769 trùng lần nạp, uptime 367063…374203 ms liên tục 20 ms. Nó không cho thấy reset ngay trước ga. 200 ms kiểm đứng yên của công cụ cũng không phải phép xác nhận ESC hoàn tất khởi động.
4. Probe mở cổng True/True nhận được HEADER cùng boot ID 4223228511 nhưng dump dừng sau 34816 byte/940 RAW; không đủ để promote cách mở này thành đã sửa xong. Giữ nguyên `serial_continuity/remote_failed01/`, chưa thay adapter thường hoặc nới timeout để gọi là đạt.

Đã chọn cách tránh thay đổi phiên USB trong phép kiểm nguồn: mở một lần khi **ESC tắt**, chờ ổn định, giữ cổng đó qua lúc bật ESC. Không chỉnh firmware hoặc mức ga để khắc phục lỗi đường ghi.

## Phiên chờ kiểm nguồn ở trung tính

Hai capture 1 s liên tiếp đã đạt trên cùng cổng: mỗi lượt 1000 RAW/100 CONTROL/100 EDGE, không mất mẫu/lỗi mới, replay khớp, **cùng boot ID 3751248472**, capture ID 1 và 2. Dữ liệu đã lưu/giải mã trước CLEAR để chuẩn bị lượt tiếp theo; không ghi đè.

Worker trên Pi: `/home/xe/diag_neutral_power_watch_20261212/neutral_power_watch.py`, PID lúc chuẩn bị **2407**. Trạng thái tại `/home/xe/diag_neutral_power_watch_20261212/state.json`; phải đọc lại trước hành động, không dựa vào PID/nhãn cũ. Nó giữ độc quyền `/dev/ttyACM0`, chỉ cho HELLO/CAPTURE/STATUS/DUMP/CLEAR, **không có ARM hoặc COMMAND**.

Worker chờ tối đa 15 phút (hạn đã ghi trong state). Chỉ sau xác nhận mới từ người dùng về **ESC bật, bánh kê cao và người ở cạnh**, mới tạo `power_on.json` trong thư mục worker với `action=POWER_ON_CONFIRMED`, `esc_on=true`, `raised=true`, `operator=true`. Không được tự viết xác nhận thay người dùng. Nếu worker hết hạn hoặc lỗi thì không gửi cờ dựa vào trạng thái cũ và không mở lại cổng khi chưa kiểm nguồn.

Sau xác nhận, worker giữ trung tính thêm 3,5 s rồi thu 4 s trên **cùng cổng**. `collect_neutral_power_check` là cửa vào riêng có đủ ba xác nhận và boot ID đối chiếu; cửa thu ESC-tắt cũ vẫn bắt buộc ESC tắt. Nếu bo đổi boot ID thì báo reset, giữ dữ liệu, không coi đạt. Thêm **165 test liên quan đạt**, kiến trúc 0 vi phạm.

## Phép phân biệt tiếp theo, không dùng ga

Đối chiếu tiếng bíp/LED với [manual Hobbywing](https://www.hobbywing.com/en/uploads/file/20240315/e8525a6a27f4e1dcbe3af554c06deac0.pdf) đã lưu trong hồ sơ:

- Có bíp dài kết thúc tự kiểm và LED đỏ tắt ở trung tính: ESC báo sẵn sàng. Khi đó mới có cơ sở chuyển sang kiểm đường công suất/khả năng quay bằng bài đo riêng; chưa tự cho chạy.
- Không hoàn tất tự kiểm: khoanh vào tín hiệu tại giắc/GND/neutral hoặc nguồn/ESC; không tiếp tục tăng ga.
- LED báo bảo vệ khi đang trung tính: kiểm nguồn thực và cấu hình pin/mode; cờ nguồn Pi không thay phép đo pin ESC.
- Boot ID thay đổi hoặc góc thô nhiễu tăng khi chỉ bật ESC: có bằng chứng mới về ảnh hưởng nguồn/điện/từ/gá, cần phân biệt tiếp trước chạy motor.

Không thể suy tiếng bíp hoặc LED từ telemetry hiện có vì chưa có cảm biến đọc hai chỉ báo đó. Thông số model trên GitHub không thay quan sát trạng thái khởi động thực tế này.

Hồ sơ tổng hợp: `runs/diagnostic_recorder_20261212/motor_diagnosis_next_stage.json`; hai capture nền và state đã chụp tại `neutral_power_watch/ready_snapshot/`. ESC vẫn **TẮT** theo xác nhận cuối khi chuẩn bị. Không flash, không ga, không đổi readiness, chưa commit/push.
