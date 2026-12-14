# Xác nhận chuyển động liên tục trước hạ ga · 11/12/2026

**Cập nhật:** [lượt đo thật 22:19](THU_XAC_NHAN_LIEN_TUC_20261211_221956.md) đã kích hoạt nhánh hết hạn đề: chỉ 3/4 mẫu trước 220 ms, mẫu thứ tư tới muộn; STOP/DISARM và chưa gửi mức ga duy trì. Chưa có xác nhận tắt ESC sau lượt đó. Phần dưới là hồ sơ sửa/kiểm ngoại tuyến trước khi đo.

**Đã sửa phần mềm và kiểm ngoại tuyến. ESC vẫn tắt theo xác nhận người dùng; không mở Pi/serial, không ARM, không chạy motor hoặc nạp firmware. Chưa nghiệm thu logic mới trên xe thật.**

## Luật chuyển pha mới

| Tình huống | Xử lý |
|---|---|
| Phát hiện số đo đầu tiên trên 5 mm/s | Bắt đầu chuỗi xác nhận, chưa hạ ga |
| **4 mẫu mới liên tiếp**, cách nhau đúng **20 ms**, bao phủ **60 ms** | Chỉ hạ khi tất cả cùng chiều và trên 5 mm/s, bo RUNNING với mức tham chiếu khởi động |
| Mẫu lặp cùng số thứ tự/nội dung | Không cộng mẫu hoặc thời gian bằng chứng |
| Về dung sai đứng yên, mất mức tham chiếu khởi động hoặc thiếu nhịp mẫu | Xóa chuỗi xác nhận; chỉ đếm lại dữ liệu mới, không đặt lại hạn đề |
| Dữ liệu không hợp lệ, mẫu xung đột, đồng hồ/số thứ tự đi lùi hoặc chuyển động ngược quá dung sai | Chốt dừng, không khởi động lại |
| Chưa xác nhận đủ trước **220 ms** | STOP/DISARM; không kéo dài đề hoặc tăng ga để chờ |
| Vừa đủ chuỗi nhưng mẫu sau trong cùng lô đã về 0/mất ga trước khi gửi mức thấp | Dừng; không hạ ga dựa vào bằng chứng đã mất hiệu lực |
| Quá tốc hoặc dự báo nguy cơ vượt ngưỡng | Chốt bảo vệ luôn xét **trước** xác nhận chuyển pha, kể cả ngay ở mẫu thứ tư |

Chọn 60 ms vì dài hơn cửa sổ lọc tốc độ danh định 50 ms đã phân tích. Đây là **xác nhận liên tục theo số đo trong cửa sổ ngắn**, không chứng minh đầy đủ chuyển động cơ khí, tốc độ có tải hoặc độ ổn định dài hạn. Các mẫu đã lọc vẫn có tương quan; không coi bốn mẫu là bốn phép đo vật lý độc lập.

Sau khi hạ ga, không quay lại mức khởi động nếu bánh dừng. Mỗi lượt vẫn tối đa một lần ARM và một nhịp; các mức khởi động/duy trì, giới hạn đo 0,15 m/s, trần effort 120‰, thời lượng 0,3 s hoặc chế độ riêng 0,6 s giữ nguyên. Không chọn mức ga mới trong lượt sửa này.

## Hạn lệnh và báo cáo

Mọi lệnh còn ở pha khởi động đều được rút hạn hiệu lực để không cấp thêm thời gian qua mốc 220 ms của kế hoạch. Vòng gửi kiểm **hạn thực đã cấp cho lệnh trước**, không chỉ trần 150 ms: nếu ghi log/xử lý mẫu chậm làm lệnh ngắn đã hết hạn thì STOP/DISARM, không nối lại chuyển động. Mốc kết thúc nhịp dùng hạn tuyệt đối trên cùng đồng hồ phiên, tránh sai số phép trừ tại biên thời gian.

`startup_confirmation` lưu số mẫu, khoảng thời gian và trạng thái xác nhận. Số đo dùng đồng hồ ESP32; hạn gửi dùng đồng hồ phiên laptop đã thống nhất ở lượt trước. Bộ điều khiển thuần trong `control/startup_taper.py` nhận thêm số thứ tự, thời gian bo và cờ bo đang chạy ở mức khởi động; `application/motion_bench.py` tiếp tục sở hữu I/O và cleanup. Không đưa luật điều khiển vào widget.

## Kiểm chứng

- **433 test liên quan đạt**, không lỗi/bỏ qua; kiến trúc **0 vi phạm**.
- Ca đối chứng bước góc 67 count rồi đứng yên vẫn tạo ba báo tốc độ 18 mm/s do bộ lọc 50 ms, nhưng **không được hạ ga**; chuỗi về 0 bị xóa và đến hạn đề thì dừng. Đây là dữ liệu tổng hợp, không thay log đo thật.
- Đã kiểm mẫu trùng, thiếu nhịp, tràn đồng hồ/số thứ tự, sai chiều, mẫu thứ tư quá tốc, dữ liệu cả lô, mất chuyển động trước lệnh thấp và trễ ghi log làm hết hạn lệnh. Các test cũ đổi kỳ vọng đúng luật mới; không hạ tiêu chí ga duy trì để báo đạt.
- **144 ca mô hình giả định** cho hai mức giữ 30/35 mm/s lệnh đều giữ giới hạn lệnh và kết thúc DISARMED/effort 0. Chỉ 4/144 ca đạt cửa sổ duy trì, 112 ca hết hạn khởi động, 24 ca bị chốt dự báo; không coi toàn bộ mô hình là bám tốc độ đạt. Mô hình trễ lớn vẫn có đỉnh thật giả định tới 0,521 m/s, nên không dùng kết quả này bảo đảm tốc độ vật lý luôn dưới 0,15 m/s.
- Đối chiếu log thật dừng ở khác biệt lệnh hoặc hạn lệnh đầu tiên. Với hai log dài cũ, khác biệt hạn lệnh xuất hiện khoảng 83 ms; không dùng phần sau để khẳng định chính sách mới đã cải thiện tốc độ thực.

Giữ nguyên firmware, hệ số MT6701, góc lái, readiness và toàn bộ bản ghi cũ. Chưa tự chạy thử, chưa lập lịch nhịp motor. **ESC giữ tắt; người dùng chưa cần thao tác thêm để hoàn tất phần sửa/kiểm này.**

Hồ sơ: `runs/continuous_startup_prepare_20261211/`, gồm baseline, `prepared_plan.json`, `short_nudge_rejection.json`, `verified_simulation_30/`, `verified_simulation_35/`, `final_verified_tests.xml` và `completion.json`. Giữ các kết quả kiểm ban đầu trước sửa biên deadline để truy vết. Chưa commit/push.
