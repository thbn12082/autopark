# Mức ga duy trì kế tiếp: 1465 µs · 11/12/2026

**Cập nhật:** [lượt thử thật 21:53](THU_GA_1465_20261211_215317.md) đã hoàn tất nhưng không đạt: phản hồi ngắn, sau đó 17 mẫu/320 ms đánh giá đều 0 dù giữ ga. Đã STOP/DISARM; chưa có xác nhận tắt ESC sau lượt đó. Phần dưới là hồ sơ chuẩn bị trước phép đo.

**ESC đã tắt theo xác nhận mới của người dùng. Đã chuẩn bị và kiểm phần mềm, chưa chạy thử mức 1465 µs trên xe. Phiên này không kết nối Pi/serial, không ARM hoặc nạp firmware.**

Lượt 21:46 đủ 16 mẫu/300 ms đánh giá, nhưng tốc độ về gần 0 trong khi bo vẫn giữ effort 60‰, tương ứng mức yêu cầu 1470 µs. Kết quả đó không thiếu thời gian quan sát và không được đổi thành đạt.

## Một mức thử tiếp theo

| Phần | Kế hoạch |
|---|---|
| Khởi động | 1455 µs, lệnh logic +45 mm/s / effort 90‰; tối đa 220 ms |
| Duy trì khi bánh bắt đầu quay | **1465 µs**, lệnh logic +35 mm/s / effort 70‰ |
| Tổng nhịp | **0,6 s**, chỉ một nhịp, không tự tăng tiếp hoặc khởi động lại |
| Bảo vệ | Giữ dự báo dừng, ngưỡng số đo 0,15 m/s, trần effort 120‰, tuổi mẫu 250 ms, hạn lệnh 150 ms và STOP/DISARM |
| Đánh giá | Bỏ 100 ms đầu ở mức thấp, cần ≥11 mẫu/200 ms liên tục; biên độ ≤10 mm/s, chênh trung bình hai nửa ≤5 mm/s, còn quay đúng chiều |

Mức thử mới tăng effort duy trì **60 → 70‰**, vẫn thấp hơn effort khởi động 90‰. Đây là bước tăng nhỏ để tìm ngưỡng thực nghiệm, **chưa phải mức ga đã chứng minh phù hợp**. Không suy tốc độ thật là 35 mm/s từ lệnh mạch hở, không suy tốc độ có tải trên sàn từ thử bánh kê cao.

Công cụ chỉ nhận mức duy trì tới 35 mm/s lệnh trong chế độ kiểm 600 ms; 36 mm/s trở lên bị từ chối. Mức 30 cũ vẫn dùng được khi chọn rõ. Chế độ thử ngưỡng cũ giữ trần 300 ms. Không có vòng lặp tự thử nhiều mức trên xe.

## Thay đổi và kiểm chứng

- Điều chỉnh giới hạn mức duy trì trong kế hoạch, bộ đánh giá và lựa chọn CLI để hỗ trợ đúng 35 mm/s lệnh; không tăng ga khởi động hoặc thời lượng.
- Sửa thông báo tổng quát: khi đã đủ cửa sổ nhưng bánh ngừng ở mức giữ ga, báo **không giữ được chuyển động**, không báo nhầm thiếu 100 ms. Các lỗi bảo vệ vẫn được giữ ưu tiên; không sửa `result.json` cũ.
- **403 test liên quan đạt**, không lỗi/bỏ qua; kiến trúc 0 vi phạm. Có kiểm mức mới, từ chối vượt trần, không tự tăng ga khi bánh ngừng, dự báo STOP và dọn phiên qua giao thức/firmware mô phỏng.
- Quét **72 ca mô hình giả định** với mức giữ 35: mọi ca giữ giới hạn lệnh và kết thúc DISARMED/effort 0; chỉ 2/72 ca đạt cửa sổ ổn định, 48 không khởi động kịp, 16 bị chốt dự báo. Mô hình trễ lớn vẫn có đỉnh thật giả định tới 0,521 m/s. Không dùng kết quả này để tuyên bố mức 1465 đã ổn hoặc chọn thông số xe thật.

Hệ số MT6701, góc lái, firmware đã nạp, readiness và log đo trước giữ nguyên. Kết quả thực chỉ có sau **một lượt có người vận hành ở cạnh, xe kê cố định/bánh rời sàn, bật ESC và không chạm xe**. Không dùng lại xác nhận ESC bật của lượt cũ.

Hồ sơ: `runs/hold_1465_prepare_20261211/`, gồm bản trước sửa, `candidate_evidence.json`, `prepared_plan.json`, `simulation_01/`, `final_tests.xml` và `completion.json`. Chưa commit/push.
