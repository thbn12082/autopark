# Ga thấp: khởi động rồi hạ ga · 11/12/2026

**Cập nhật sau chuẩn bị:** [Lượt thử xe kê cố định 21:35](THU_GA_CO_DINH_20261211_213539.md) đã phát một nhịp tiến và hạ ga; đỉnh 0,052 m/s, STOP/DISARM xác nhận. Đoạn duy trì mới 60 ms, chưa nghiệm thu ổn định. Phần dưới là hồ sơ chuẩn bị ngoại tuyến trước lượt thử đó.

**Đã chuẩn bị và kiểm ngoại tuyến. Người dùng xác nhận ESC tắt sau lượt 21:11; phiên này không mở kết nối xe, không ARM hoặc nạp firmware. Chưa xác nhận ga thấp ổn định trên xe thật.**

## Thay đổi

| Trạng thái | Cách xử lý |
|---|---|
| Khởi động | Giữ mức khởi động đã chọn, chờ tối đa 220 ms trong kế hoạch thử |
| Mẫu đầu cùng chiều trên 5 mm/s | Hạ một lần xuống mức duy trì nhỏ hơn; không tự tăng lại nếu bánh dừng |
| Chưa quay khi hết hạn / dữ liệu lỗi / nguy cơ quá tốc | STOP/DISARM; không thử lại hoặc xóa lỗi tự động |
| Kết thúc nhịp | Tối đa 300 ms; rút hạn lệnh cuối theo thời gian còn lại |

Mức thử chuẩn bị: **1455 → 1470 µs** theo chiều ESC −1, tương ứng lệnh logic +45 → +30 mm/s và effort 90 → 60‰. Đây là mức lệnh mạch hở, **không phải tốc độ thực 45 → 30 mm/s đã được nghiệm thu**. Không chọn mức duy trì tối ưu từ mô phỏng.

Chế độ mới chỉ bật khi chỉ định `--hold-speed-mm-s` trong công cụ thử profile 1.6, telemetry thực 20 ms. Không đổi mặc định của tab lái hoặc thêm PI vào firmware. Giữ giới hạn số đo 0,15 m/s, effort 120‰, tuổi mẫu 250 ms và hạn lệnh tối đa 150 ms trong kế hoạch này. Chốt dự báo được xét trước quyết định hạ ga.

Không dùng chuyển động trước lệnh đầu để tính khởi động thành công. Phần duy trì phải có ít nhất **6 mẫu, liên tục 100 ms**, bo báo đúng mức tham chiếu thấp; chuyển động sau STOP hoặc chỉ ở mức khởi động không thay cho bằng chứng này. Ngay cả đạt cửa sổ này cũng chỉ là đạt lượt chẩn đoán ngắn, chưa nghiệm thu vận tốc ổn định có tải.

## Bằng chứng

- **334 kiểm thử đạt**, không lỗi/bỏ qua; kiểm kiến trúc 0 vi phạm. Có ca trễ vòng gửi, dữ liệu nhận theo lô, mất tốc độ, sai chiều, quá tốc, quay ngắt quãng và không tự khởi động lại.
- Phát lại log thật 21:11 đến điểm đổi lệnh đầu tiên: quyết định hạ ga tại **0,18756 s**, ở số đo **0,006 m/s**, trước STOP cũ khoảng **41,95 ms**. Dừng đối chứng tại điểm này; không suy đỉnh tốc độ thật sau lệnh chưa phát.
- **576 ca mô hình giả định** qua application/giao thức/firmware tham chiếu: mọi ca giữ giới hạn lệnh, không tái khởi động và kết thúc DISARMED/effort 0. Điều này không có nghĩa 576 ca bám tốc độ đạt.
- Với mức duy trì 30 mm/s lệnh: chỉ **4/144** ca có đủ cửa sổ đáp ứng; 96 ca hết hạn khởi động. Các ca trễ lớn vẫn có đỉnh tốc độ thật trong mô hình tới **0,521 m/s**. Không coi chốt trên laptop bảo đảm tốc độ thật luôn dưới 0,15 m/s, không đưa ứng viên vào vận hành thường.

Mô hình quét vùng chết 40/70/95/110‰, trễ cơ cấu 20/80/150 ms, tốc độ giả định ở toàn effort 2/6/10 m/s, gia/giảm tốc 1,5/3 m/s², hai chiều và bốn phương án. Chưa mô hình hóa đầy đủ trạng thái phanh/lùi ESC hoặc khác biệt ma sát lúc đứng yên và khi đang lăn. Không dùng các giá trị này thay thông số đo trên xe.

## Vị trí mã và hồ sơ

- `control/startup_taper.py`: trạng thái và quyết định thuần, không I/O.
- `application/motion_bench.py`: sở hữu phiên, kiểm an toàn, gửi lệnh và đóng phiên.
- `tools/evaluate_startup_taper.py`: phát lại đến điểm đổi lệnh và mô phỏng, không truy cập xe thật.
- Hồ sơ: `runs/low_throttle_taper_20261211/`, bản trước sửa trong `baseline/`, kết quả cuối trong `evaluation_final/` và `final_verified_tests.xml`. Lượt mô phỏng đầu bị từ chối vì giới hạn góc lái của bo giả chưa khớp 25,8°; đã sửa cấu hình bo giả, giữ nguyên kết quả lỗi và không dùng lượt đó để kết luận.

Giữ nguyên MT6701 +1 / 220980 µm/vòng, góc lái 25,8°, firmware đã nạp và sáu cờ readiness. Bước tiếp theo là **một lượt có người giám sát**, bánh kê cao, cùng giới hạn hiện hành; chưa lên lịch hay phát lệnh motor trong phiên này.
