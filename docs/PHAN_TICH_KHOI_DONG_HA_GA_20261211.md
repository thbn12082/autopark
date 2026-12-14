# Khởi động và thời điểm hạ ga · 11/12/2026

**Đã phân tích ngoại tuyến 18 bản ghi và mã điều khiển/ước lượng tốc độ. ESC tắt theo xác nhận người dùng; không kết nối Pi/serial, không ARM, không chạy motor hoặc nạp firmware trong phiên này.**

Kết luận: cách thử đang **coi một dấu hiệu chuyển động đầu tiên là đủ để hạ ga**, trong khi khởi động chưa được xác nhận liên tục. Tuy nhiên, dữ liệu cũng có các lượt giữ nguyên ga khởi động mà số đo không tăng, nên **chưa chứng minh hạ ga sớm là nguyên nhân duy nhất**. Chưa có cơ sở tiếp tục tăng từng nấc ga hoặc chỉ kéo dài pha đề.

![Bốn lượt đo, cùng mốc đồng hồ bo](images/diagnostics/startup_timing_20261211.png)

*Mốc 0 trên hình là mẫu đầu bo báo effort 90‰, không phải lúc laptop gửi lệnh hoặc thời điểm cơ khí bắt đầu quay. Chấm là mẫu đã ghi; đường nối/đường bậc chỉ hỗ trợ đọc dữ liệu. Đường xanh đứt là mẫu đầu bo báo mức ga thấp, chuyển mức thực nằm giữa hai mẫu cách nhau 20 ms.*

## Những gì đã xác nhận

| Lượt | Mẫu tốc độ kích hạ ga | Gửi hạ ga sau lệnh đầu, theo laptop | Từ mẫu đầu effort 90‰ tới mẫu đầu mức thấp, theo bo | Đỉnh số đo |
|---|---:|---:|---:|---:|
| 21:35 · 1455 → 1470 µs | 16 mm/s | 187,7 ms | 180 ms | 52 mm/s |
| 21:46 · 1455 → 1470 µs | 41 mm/s | 145,7 ms | 140 ms | 56 mm/s |
| 21:53 · 1455 → 1465 µs | 18 mm/s | 146,9 ms | 120 ms | 18 mm/s |

1. **Cả ba lượt đều hạ ga ngay từ mẫu chuyển động đầu tiên**, trên 5 mm/s. `StartupTaper.update()` không đợi tiêu chí 6 mẫu/100 ms mà báo cáo dùng để xác nhận chuyển động. Tiêu chí hạ ga này được chọn để giảm nguy cơ vọt tốc; nó chưa chứng minh pha khởi động đã thành công.
2. **Các lượt khác nhau ngay trước lệnh hạ ga:** tại điểm quyết định, tốc độ là 16, 41 và 18 mm/s. Vì vậy không thể so hai đỉnh 56 và 18 mm/s để kết luận mức 1465 yếu hơn 1470. Cửa sổ ga khởi động đã quan sát cũng khác nhau.
3. **Bo có nhận và giữ mức thấp.** Sau yêu cầu hạ, mẫu đầu xác nhận mức thấp tới laptop sau khoảng 41,6 / 41,3 / 21,5 ms. Đây gồm chu kỳ báo và truyền thông, không phải độ trễ ESC thuần. Ở hai lượt dài, tốc độ về gần 0 trong khi bo vẫn RUNNING, tham chiếu/effort lần lượt 30 mm/s/60‰ và 35 mm/s/70‰. Không có bằng chứng lệnh ga bị đổi về 0 trước đoạn đứng yên đó.
4. **Khởi động vốn chưa lặp lại ổn định.** Bốn bản ghi cũ cùng yêu cầu 1455 µs, không hạ ga: một lượt đỉnh 52 mm/s, ba lượt toàn bộ tốc độ bằng 0; ba lượt 0 vẫn có các mẫu effort 90‰ bao phủ 200 ms. Đây là dữ liệu chẩn đoán lịch sử ở nhịp báo 50 ms, không phải mẫu ngẫu nhiên để tính xác suất hỏng hoặc đem gộp với các lượt 20 ms để khớp bản đồ ga.

## Vì sao một mẫu chưa xác nhận được khởi động

Firmware đọc MT6701 theo chu kỳ điều khiển danh định 10 ms và tính tốc độ trên cửa sổ 5 khoảng mẫu, tức **50 ms khi chu kỳ đều**. Log thử báo mỗi 20 ms; các báo tốc độ liên tiếp có cửa sổ chồng nhau.

Đối chứng bằng đúng bộ ước lượng tham chiếu: một bước góc 67 count, tương đương khoảng **0,904 mm** ở hệ số hiện tại, rồi góc đứng yên, tạo ra ba báo tốc độ **18 mm/s tại 100, 120 và 140 ms**. Đây là **ví dụ tổng hợp để kiểm thuật toán**, không phải tái dựng hoặc kết luận bánh thật đã nhích đúng 0,904 mm. Nó cho thấy cả một vài mẫu liên tiếp vẫn có thể chỉ phản ánh một cú nhích trước đó.

Ngược lại, lượt giữ 1455 µs lúc 21:11 có các mẫu 6 → 54 → 105 mm/s rồi chốt dự báo dừng, đỉnh đoạn sau tới 125 mm/s. Vì vậy **không sửa bằng cách giữ ga khởi động thêm một khoảng cố định** hoặc vô hiệu hóa chốt dự báo để chờ đủ mẫu. Log tốc độ đã lọc không cho biết chính xác thời điểm quay cơ khí, góc thô hay điện áp động lực.

## Lỗi đo thời gian đã sửa

Trên chính môi trường Python 3.12.10/Windows này:

- Công cụ thử dùng `time.monotonic()` / `GetTickCount64`, độ phân giải công bố **15,625 ms** để tính tuổi pha/hạn lệnh.
- `SerialVehicleIO` và log dùng `perf_counter()` / `QueryPerformanceCounter`, độ phân giải công bố **0,0001 ms**.

Đã đổi mặc định công cụ sang **cùng đồng hồ `io.now()` của phiên**. Log mới ghi riêng lúc bắt đầu/kết thúc gửi COMMAND và STOP/DISARM, thời điểm bắt đầu nhịp, mẫu/số đo kích hạ ga và đồng hồ bo của mẫu đó. Các test vẫn có thể truyền đồng hồ giả tường minh.

Sửa này làm thời gian có cùng mốc và giảm sai số lượng tử khi tính hạn lệnh. **Không có bằng chứng lỗi đồng hồ giải thích việc tốc độ giữ 0 hàng trăm ms, hoặc sửa đồng hồ sẽ tự làm motor quay đều.** Độ trễ truyền, lịch chạy hệ điều hành và bộ lọc vẫn tồn tại; đây chưa phải đo PWM bằng thiết bị ngoài.

**409 test liên quan đạt**, không lỗi/bỏ qua; kiểm kiến trúc 0 vi phạm. Giữ nguyên `startup_taper.py`, chốt dự báo, các mức ga/giới hạn, tiêu chí nghiệm thu, firmware, hệ số hiệu chuẩn và readiness. Không đổi dữ liệu gốc hoặc ghi đè kết quả thất bại.

## Hướng xử lý sau phân tích

Tách rõ **phát hiện một dấu hiệu chuyển động**, **xác nhận khởi động liên tục**, rồi mới **đánh giá mức giữ ga**. Việc xác nhận phải tính tới cửa sổ lọc chồng nhau và vẫn nhường ưu tiên cho chốt dừng; một thay đổi chỉ đợi thêm vài mẫu hoặc vài chục ms chưa được coi là giải pháp đã kiểm chứng.

Hiện chưa có góc/count thô, điện áp động lực và PWM đo ngoài trong các log này, nên chưa phân biệt được đầy đủ ngưỡng ESC, đáp ứng motor/tải, rung cơ khí hoặc sai số đo. Chưa sửa chính sách chuyển pha để chạy thử tiếp, chưa chọn thêm mức ga, chưa lên lịch nhịp motor. **ESC giữ tắt; người dùng chưa cần thao tác thêm cho kết quả phân tích này.**

Hồ sơ: `runs/startup_timing_analysis_20261211/`; `analysis_01/analysis.json` và `comparison.csv` chứa 18 bản ghi cùng hash nguồn, `filter_counterexample.json` ghi rõ dữ liệu tổng hợp, `final_tests.xml` và `completion.json` ghi kiểm chứng. Biểu đồ dùng Matplotlib cài riêng dưới thư mục bằng chứng, không đổi phụ thuộc dự án. Mã phân tích có thể chạy lại bằng `tools/analyse_startup_timing.py`. Chưa commit/push.
