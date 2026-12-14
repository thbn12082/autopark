# Chốt MT6701 và chuẩn bị chạy thử · tối 12/12/2026

**Cập nhật 21:33:** lượt lặp 1545 µs không làm bánh quay, người dùng xác nhận; GPIO4 đúng xung, MT báo gần 0, STOP/DISARM đạt. ESC đã tắt. Chưa đạt độ lặp lại khởi động; ứng viên chạy thử 1.8 chỉ build/kiểm ngoại tuyến, chưa nạp và chưa mở ARM. [Kết quả mới](LAP_LAI_1545_UNG_VIEN_CHAY_THU_20261212.md). Kết quả một lượt đạt bên dưới vẫn được giữ, không dùng để kết luận đã hoàn tất.

**Kết quả cuối lượt tối:** đã có một nhịp1545 µs đạt cả bộ kiểm và quan sát, ToF trước phục hồi. ESC tắt, USB nhả, không có nhịp chờ. Firmware vẫn là profile thử trên kê; bước chuyển bản thử sàn và nghiệm thu có tải chưa thực hiện, không mở readiness. [Biên bản](KHOI_PHUC_TOF_SUA_BO_GHI_20261212.md).

**Yêu cầu kiểm lại sau đó:** người dùng xác nhận nam châm loại đi kèm và bỏ kiểm lại loại; đã thực hiện một nhịp mới theo yêu cầu. Bánh quay tiến được quan sát, dữ liệu đầy đủ nhưng tự ngắt do số đo vượt150 mm/s, đỉnh441 mm/s; còn đoạn âm sau STOP. Đã tắt ESC và đóng worker, không có lượt chờ; chưa xuống sàn. [Hồ sơ mới nhất](MT6701_KIEM_LAI_20261212.md). Phần tiến độ ngay dưới là trước lần kiểm lại này.

**Tiến độ thực hiện:** đã đo tay và chạy lượt lặp1/2, rồi dừng theo tiêu chí khi số đo không khớp quan sát; không chạy lượt2 hoặc xuống sàn. Đã sửa preflight/VehicleLink nhận diện1.7, 34 test đạt; chưa nạp bản mới. ESC tắt, các worker đóng. [Báo cáo và điểm cần kiểm cơ khí/từ trường](MT6701_TOI_20261212.md).

Kế hoạch tổng hợp từ ba agent `measurement`, `drive_gate`, `tonight_plan`, đối chiếu lại với mã nguồn. Các agent phân tích hồ sơ được cấp, không chạy xe. Báo cáo gốc ở `runs/mt6701_tonight_20261212/`; cả ba kết thúc mã 0.

**Mục tiêu:** chốt khả năng dùng MT6701 cho lượt chạy thẳng ngắn có giám sát, sau đó thử sàn nếu các điều kiện đạt. Không coi đây là nghiệm thu tự đỗ FSD. Dự trù khoảng 1–2 giờ thực hiện nếu không phát hiện lỗi gá/nguồn hoặc phải sửa phần cứng; không cam kết kết quả đạt theo giờ.

## Đã có, không làm lại từ đầu

- Hệ số **220980 µm/vòng** có hai lượt kiểm độc lập mốc 1 m: sai số −0,585% và +0,305%. Không khớp lại hệ số chỉ vì rung sau STOP; nếu cơ cấu/gá thay đổi ảnh hưởng quan hệ góc–bánh thì phải đánh giá lại bằng chứng đó.
- Gá hiện tại: **MT −1, ESC +1**. Xoay tay đã xác định chiều tiến; lượt motor mới người dùng thấy quay tiến và số đo lên +58 mm/s. Chiều lùi hiện tại còn cần đối chiếu ngắn, không cần đo sáu chặng 1 m.
- GPIO4, truyền thông và tính toán đều đã kiểm bằng capture. Đứng yên cuối lượt ổn định 310 mẫu/3,09 s.
- Còn chưa rõ: dao động RAW khoảng 1,80° sau STOP, vận tốc −8…+19 mm/s rồi ổn định trong khoảng 0,52 s. Chưa phân biệt cơ khí/gá/nam châm hay nhiễu; không kết luận cảm biến hỏng và không xóa mẫu âm.

## Trình tự hữu hạn

| Bước | Công việc | Ai làm | Điều kiện chuyển bước |
|---|---|---|---|
| 1 · 10–15 phút | ESC tắt: kiểm nam châm/gá không trượt, đánh dấu bánh; ghi đứng yên và quay chậm hai chiều, quan sát dấu so với gá | Tôi ghi/đối chiếu; người dùng kiểm gá và xoay bánh theo nhắc | Dữ liệu hợp lệ, đứng yên đạt kiểm trung tính hiện có; tiến dương/lùi âm; không có chuyển động góc không giải thích được so với quan sát |
| 2 · 15–25 phút | Tối đa **hai lượt lặp mới** trên kê ở cùng 1560 µs, mỗi nhịp lệnh tối đa 0,3 s, ghi đến ít nhất 3 s đứng yên cuối; so với lượt đã có | Tôi điều khiển/ghi; người dùng bật nguồn theo nhắc và quan sát đúng bánh | Các lượt cùng chiều, dữ liệu sạch, STOP/DISARM đạt. Cảnh báo sau STOP phải được đối chiếu; không nới ngưỡng hoặc coi cứ đứng yên cuối là cả lượt đạt |
| 3 · 20–30 phút dự kiến | Chuẩn bị đường chạy thẳng giám sát, giới hạn hữu hạn; giữ dấu/hệ số đúng, sửa báo cáo preflight nhận diện 1.7; kiểm phần mềm, rồi nạp khi ESC tắt nếu cần | Tôi làm phần mềm/build/kiểm; người dùng chỉ đổi trạng thái nguồn khi được báo | Không nạp nguyên profile PWM cũ; xác minh đúng hash/cấu hình, kiểm trung tính, chiều và STOP/hết hạn lệnh trên kê với bản ứng viên; không tự khởi động lại |
| 4 · 15–25 phút nếu bước 3 đạt | Thử đoạn thẳng ngắn trong vùng trống có người giám sát; đo quãng thực và thời gian độc lập, ghi quá trình dừng | Tôi ghi/điều phối; người dùng chuẩn bị mốc, quan sát và ở vị trí ngắt nguồn được | Đường thử đã được kiểm cho dùng trên sàn; số đo khớp chiều/đáp ứng thực, dừng trong vùng thử. Tiêu chí sai số và vùng dừng phải chốt trước lượt, không chọn theo kết quả |
| 5 · 5 phút | Lưu cấu hình và kết quả theo đúng phạm vi đạt; xác nhận kết thúc | Tôi cập nhật hồ sơ; người dùng tắt ESC | Không còn lệnh/worker chờ, không gộp thử thẳng vào nghiệm thu tự đỗ |

Bước 3 là ước lượng khi thay đổi nhỏ và các kiểm thử đạt; hiện chưa có đường thử sàn đã được xác nhận cho cấu hình mới. Nếu cần sửa sâu hơn thì báo rõ trước, không tự bỏ chốt. Việc xác minh lại bản firmware ứng viên là phép kiểm riêng sau thay đổi, không phải thêm lượt dò ga cho MT.

## Quy tắc dừng, tránh thử mò tiếp

- Lỗi dữ liệu, chiều sai, gá trượt, chuyển động bất thường hoặc không STOP được: dừng ngay; không tự thử lại ở mức ga khác.
- Hết hai lượt lặp vẫn còn mâu thuẫn/dao động chưa giải thích được: kết thúc nhánh motor, dành tối đa khoảng 15 phút khoanh vùng gá/cơ/nguồn. Không tạo thêm chuỗi thử ga thứ ba, thứ tư chỉ để tìm lượt đẹp.
- Quan sát mắt không đủ phân biệt dao động nhỏ thì không kết luận bánh đứng yên tuyệt đối. Có thể dùng dấu và video cận cảnh/slow-motion hỗ trợ; không bắt buộc mua thêm thiết bị chỉ để hoàn tất kế hoạch.
- Mốc 0,52 s là số đo của một lượt, không phải ngưỡng đạt mới. Báo cáo gốc `ok=false` giữ nguyên. Chỉ cập nhật readiness theo bằng chứng đúng phạm vi.

## Vướng mắc phần mềm đã xác định

`esp32s3_16mb_motion_trace` 1.7 có MT−1/ESC+1, chỉ ARM khi bộ ghi hoạt động và qua công cụ thử trên kê. Profile PWM nền vẫn MT+1/ESC−1, vòng tốc độ mạch hở và trần effort lớn hơn. Vì vậy không thể coi thao tác đổi về firmware cũ hoặc bỏ cờ bench là đã đủ chạy sàn.

`preflight.board_checks()` và đoạn kiểm START ở `VehicleLink` liệt kê 1.5/1.6 nhưng thiếu nhãn trace 1.7. Transport vẫn chặn ARM thông thường của 1.7; đây là chỗ phải sửa báo cáo/kiểm sớm, không phải quyền được vượt qua chốt cuối.

## Mốc tự đỗ FSD riêng

Sau chạy thẳng giám sát, tự đỗ thật còn cần phanh/điều khiển có tải, kiểm lái và lùi, ToF/vùng mù, gá LiDAR và định vị/bản đồ neo sa bàn, readiness và START. Không ép hoàn tất camera hoặc bản đồ chỉ để chốt MT trên kê; cũng không dùng kết quả MT làm giấy phép tự đỗ.

**Trạng thái khi lập kế hoạch:** ESC tắt theo người dùng, Pi bật, xe trên gá; không có worker phần cứng chạy hoặc nhịp ga chờ. Lượt này chỉ phân tích/lập kế hoạch, chưa áp dụng thay đổi firmware hoặc phát lệnh.
