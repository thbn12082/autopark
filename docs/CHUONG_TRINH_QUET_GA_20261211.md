# Quét ga tự động trong một lần chạy · 11/12/2026

**Cập nhật:** [lượt đo thật 22:42](KET_QUA_QUET_GA_20261211_224215.md) đã quét tới1455 µs rồi dừng vì số đo ngược dấu;1450 chưa thử. Có số đo bất thường cả sau STOP, chưa chốt bản đồ ga. Phần dưới là hồ sơ thiết kế/kiểm ngoại tuyến trước khi chạy.

**Đã làm chương trình và kiểm ngoại tuyến; chưa chạy bài quét trên xe.** Người dùng giao chọn phương án phù hợp thay cho thử từng nấc thủ công. Chọn quét **tổng dải 50 µs**, mỗi nấc **5 µs**, để không nhảy thẳng qua vùng ga thấp đang cần đo.

## Bài thử

**1500 → 1495 → 1490 → 1485 → 1480 → 1475 → 1470 → 1465 → 1460 → 1455 → 1450 µs**

| Phần | Hành vi |
|---|---|
| Kết nối / ARM | Một kết nối, tối đa một lần ARM cho cả bài |
| Chuẩn bị | Kiểm DISARMED/đứng yên trước ARM; sau ARM giữ trung tính 0,3 s |
| Quét | 10 mức tiến, mỗi mức 0,4 s; tổng kế hoạch **4,3 s** |
| Không quay ở mức thấp | Ghi “no_motion” rồi đi tiếp theo dải đã chọn; không hỏi người dùng từng nấc |
| Quá tốc / dự báo vượt tốc | Dừng cả bài, không sang mức kế tiếp |
| Lỗi/mất dữ liệu mới, mất nhịp telemetry, sai chiều, hết hạn lệnh hoặc hủy | STOP/DISARM, xác nhận đứng yên, đóng phiên; không tự ARM hoặc chạy lại |
| Kết quả | Log gốc, `result.json`, bảng từng mức `levels.csv`; mức chưa chạy ghi “unreached”, không ghi giả tốc độ 0 |

Đây là **bài đo theo lịch tăng ga được chọn trước**, khác bài khởi động rồi hạ ga. Không dùng hạn đề 220 ms hoặc yêu cầu xác nhận quay để chặn việc đo mức ga chưa làm bánh quay. Luật xác nhận/hạ ga cũ vẫn giữ nguyên trong chế độ riêng; bài quét có hạn tổng 4,3 s và các chốt riêng bên dưới. Người dùng chỉ cần chuẩn bị ESC/bánh kê và ở cạnh một lần cho toàn bài.

## Giới hạn giữ trong chương trình

- Chỉ dùng firmware thử **1.6**, nhịp telemetry thực **20 ms**, tiến theo chiều ESC −1 đã xác nhận. 1450 µs tương ứng effort yêu cầu 100‰, không vượt trần firmware 120‰.
- Giữ ngưỡng tốc độ đo **0,15 m/s**, chốt dự báo tăng tốc, hạn lệnh tối đa **150 ms**, kiểm tuổi dữ liệu và STOP/DISARM. Lệnh cuối được rút theo thời gian còn lại; mốc thời gian laptop không phải phép đo PWM hoặc bảo đảm chính xác thời gian cơ khí.
- Bộ đếm giao tiếp được chụp khi `connect()` trả về. CRC/lỗi link/mất số/telemetry rơi/bad value phát sinh sau đó làm dừng bài; bộ đếm có sẵn lúc mở phiên vẫn ghi riêng, không xóa khỏi hồ sơ.
- Dải tối đa 50 µs, bước tối thiểu 5 µs và phải chia hết dải. Có thể chọn bước 50 µs, nhưng trong dải hiện tại chỉ có 1500 → 1450. **Không tự quét tiếp 1400 µs**: ngoài dải chương trình và ngoài trần bản 1.6; không giả vờ đã đo 1400 khi bo kẹp mức ga.

`sweep_completed`/`ok` nghĩa là **thu đủ bài đo và đóng phiên**, không phải xe đã đạt điều khiển vận tốc. Một bài quét không có chuyển động vẫn có thể hoàn tất việc đo; từng hàng sẽ ghi rõ chưa quay. Tốc độ lấy từ MT6701; lệnh logic không phải tốc độ thật đã điều khiển đúng.

## Báo cáo từng mức

Ghép mẫu bằng **tham chiếu và effort bo đã báo**, chỉ lấy dữ liệu trước STOP. Bỏ 100 ms đầu của mỗi mức; cần ít nhất 11 mẫu/200 ms để đánh giá cửa sổ ngắn. Xuất tốc độ min/trung bình/max, biên độ, số mẫu và trạng thái: chưa tới mức, chưa đủ dữ liệu, chưa quay, chuyển động chưa đều hoặc cửa sổ ngắn ổn định. Không ghép mẫu dừng cuối để làm mức cuối đạt và không chọn một đoạn đẹp bỏ phần xấu.

## Kiểm chứng và vị trí chương trình

- Điểm chạy: `autopark.application.throttle_sweep`; mặc định chỉ in kế hoạch, **không mở thiết bị**. Chạy thật cần chọn rõ chế độ thực thi và xác nhận bánh kê/người ở cạnh một lần.
- `control/throttle_sweep.py` là kế hoạch thuần; `application/motion_bench.py` sở hữu phiên và dùng lại chốt bảo vệ/cleanup; `evaluation/throttle_sweep.py` thống kê số đo. Không thêm luật điều khiển vào widget.
- **484 test liên quan đạt**, không lỗi/bỏ qua; kiến trúc 0 vi phạm. Kiểm đủ bài, toàn số đo 0, dừng giữa bài, dữ liệu xấu trong lô, mất gói/CRC, trễ ghi log, giới hạn kế hoạch và xuất CSV qua I/O giả.
- **72 ca mô hình giả định** qua giao thức/firmware mô phỏng: 48 bài hoàn tất thu, 24 bài dừng do chốt hoặc không đạt; mọi ca giữ giới hạn lệnh và kết thúc DISARMED/effort 0. Đỉnh tốc độ thật trong mô hình tới **0,215 m/s**, nên không suy rằng chốt số đo bảo đảm tốc độ vật lý luôn dưới 0,15 m/s. Không dùng mô hình để chốt bản đồ ga xe thật.

Giữ nguyên firmware, hệ số, readiness, chốt dự báo và luật hạ ga cũ. Không mở Pi/serial hoặc phát lệnh motor trong phiên viết chương trình này. **Trạng thái ESC gần nhất vẫn là bật ở lượt 22:19; chưa có xác nhận tắt mới.** Chưa lên lịch chạy bài quét; cần xác nhận người vận hành và xe vẫn kê trước khi chạy toàn bài mới.

Hồ sơ: `runs/throttle_sweep_prepare_20261211/`, gồm baseline, `prepared_plan.json`, `simulation_01/`, `simulated_example.json`, `final_tests.xml` và `completion.json`. Tệp ví dụ ghi rõ là mô phỏng. Mã chưa commit/push.
