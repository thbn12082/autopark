# Kiểm thử và lộ trình

Bộ chấm đánh giá chuyển động, sự kiện và hình học toàn thân xe; không chỉ dựa vào thông báo hoàn thành của bộ điều khiển.

## Kết quả chặng 1

Đến ngày 28/10/2026, bộ đánh giá gồm 26 tình huống cơ sở và 18 tình huống có nhiễu, lỗi hoặc thao tác tiếp theo. Ba bộ giá trị ngẫu nhiên cố định tạo thành 132 lượt thử.

| Kỳ vọng của lượt thử | Số lượt đúng kỳ vọng |
|---|---:|
| Đến đích và đứng yên | 90 trên 90 |
| Từ chối đầu bài không hợp lệ | 18 trên 18 |
| Dừng đúng yêu cầu hoặc lỗi đã đặt | 24 trên 24 |
| Tổng | 132 trên 132 |

Ngoài ra, 15 thao tác tiếp theo hoàn thành từ tư thế vừa dừng. Chín lượt thông thường và hai lượt cố ý hết thời gian đều phát lại khớp; hai lượt hết thời gian vẫn được ghi là thất bại và nằm ngoài tổng 132. Nhóm kiểm thử hồi quy liên quan đạt 278 trên 278.

## Phạm vi và cách chấm

Bộ thử bao gồm cua trái/phải, tiến/lùi, cửa hẹp, lách cột, chỉnh vào khe, đầu bài cần từ chối, mất/phục hồi phản hồi và chọn đích tiếp. Kích thước xe, mức nhiễu và ngưỡng chấm được đặt trước khi chạy.

Trạng thái mô phỏng được ghi cách nhau 5 mili giây. Hết thời gian tìm kiếm không chứng minh tình huống không có đường đi. Không kích hoạt được lỗi dự kiến, thiếu dữ liệu hoặc xe tự chạy lại đều không được tính đạt.

![Luồng dừng và xác nhận phản hồi](images/dung-va-phan-hoi.svg)

*Phải phân biệt yêu cầu dừng, quá trình phanh và xác nhận xe đã đứng yên.*

Kết quả chỉ áp dụng cho bộ tình huống và mô hình đã thử, chưa xác nhận cảm biến, cơ cấu hay phanh trên xe thật. Ngưỡng thực nghiệm phải dựa trên số đo và được giữ nguyên khi chấm.

## Sáu chặng của dự án

Phương án ngày 13/11/2026 bổ sung Raspberry Pi và Wi-Fi nội bộ: AI/chọn chỗ/lập đường ở laptop; thu cảm biến/định vị/bám đường ở Pi; ga/lái và phản hồi ở ESP32. Đợt này cập nhật thiết kế/tài liệu, không chuyển các kết quả thử cũ thành bằng chứng cho kiến trúc mới.

| Chặng | Trạng thái và việc cần hoàn tất |
|---|---|
| 1. Đánh giá trong mô phỏng | **Đã hoàn tất bản đầu:** bộ tình huống, chấm độc lập, báo cáo và phát lại |
| 2. Điều khiển và kết nối xe | Hoàn thiện đầu ra/phản hồi bo; Pi thu cảm biến, chuyển dữ liệu và lệnh qua Wi-Fi, bắt đầu từ một camera |
| 3. Đo xe, nguồn và phanh | Đo thông số xe, nguồn Pi/hub và quãng dừng; thử hết hạn lệnh, mất Wi-Fi, Pi treo và mất USB |
| 4. Định vị và quan sát sát xe | Hiệu chuẩn, đo sai số và vùng mù bằng tham chiếu độc lập |
| 5. Tích hợp chạy thật | Chuyển định vị/bám đường xuống Pi, kiểm dừng tại xe; laptop gửi quỹ đạo rồi bổ sung tự chọn chỗ đỗ |
| 6. Nghiệm thu và bàn giao | Chốt tiêu chí thực, lặp bộ thử, giữ video và cả lượt không đạt |

Chặng 2 đến 6 chưa hoàn tất theo hồ sơ hiện có. Trong khi chuẩn bị thiết bị, tiếp tục duy trì bộ thử mô phỏng và bổ sung tình huống tái hiện mỗi khi phát hiện lỗi mới.

## Kiểm chứng kết nối không dây và luồng mới

- Đo độ trễ và tuổi dữ liệu đầu cuối khi chạy đủ camera/LiDAR; ghi cả p95/p99, mẫu trễ nhất và khoảng gián đoạn, không chỉ ping trung bình. Đối chiếu đồng hồ giữa laptop và Pi.
- Kiểm từ chối lệnh/quỹ đạo cũ, trùng hoặc sai phiên; không phát lại lệnh chuyển động tồn trong hàng đợi sau khi nối mạng lại.
- Thử vật cản xuất hiện trong vùng quét, mất định vị, mất từng nguồn dữ liệu bắt buộc, laptop ngừng phản hồi, Pi treo và đứt USB. Đo thời gian yêu cầu dừng, phản hồi đứng yên và quãng dừng riêng biệt.
- Kiểm Pi dừng từ dữ liệu tại xe mà không chờ AI; ghi rõ các vật chỉ thấy qua camera và giới hạn do vùng mù LiDAR. Vùng chưa rõ không được tự coi là trống.
- Sau dừng, lấy tư thế mới và tính lại đường trên laptop; phải có xác nhận lượt mới. Không có đường phù hợp thì giữ xe đứng yên.
- Với tự chọn chỗ đỗ, kiểm kích thước chỗ, lối tiếp cận, toàn thân/vùng quét và khả năng bám; ảnh AI nhận là trống chưa đủ để chấp nhận một chỗ đỗ.

Các phép thử trên là đầu việc cần làm. Chưa có số đo mạng/Pi hoặc kết quả xe thật được bổ sung trong lần sửa tài liệu này.

## Vòng tốc độ với MT6701 trong mô phỏng

Thêm ngày 30/11/2026. Xe mô phỏng có mô hình MT6701: góc trục 14 bit lượng tử hóa, nhiễu góc, đọc lỗi. Tốc độ do đúng thuật toán của firmware tính (`transport/speed_estimator.py`, khớp từng mẫu với bản C++ qua `test/vectors.json`). Lệnh bậc, dốc tốc độ 1500 mm/s² như env nạp xe. Chạy lại:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m autopark.simulation.speed_loop
```

| Phương án (bậc 0,10 m/s) | Vượt quá | Sai số xác lập | Dao động (σ) | Số đo − thật |
|---|---:|---:|---:|---:|
| Mạch hở, chưa có cảm biến | 41 % | +41 mm/s | 0 | — |
| MT6701, chỉ đo (env nạp xe hiện tại) | 41 % | +41 mm/s | 0 | −1 mm/s |
| Vòng kín, MT6701 | 70 % | +1 mm/s | 0,4 mm/s | 0 |
| Vòng kín, MT6701, feedforward đã chỉnh theo ESC | 41 % | 0 | 0,4 mm/s | 0 |
| Vòng kín, MT6701, feedforward đã chỉnh, kp × 4, ki × 2 | 80 % | 0 | **36,5 mm/s** | +1 mm/s |
| Vòng kín, MT6701, feedforward đã chỉnh, dốc 400 mm/s² | 16 % | 0 | 0,5 mm/s | 0 |

Kết luận, trong phạm vi mô hình giả định (ESC vùng chết 150 ‰, 0,8 m/s ở ga tối đa, trễ 30 ms):

- **Số đo MT6701 đủ tốt cho vòng tốc độ:** lệch tốc độ thật khoảng 1 mm/s, dao động dưới 1 mm/s, kể cả khi 5 % lần đọc lỗi.
- **Vòng kín bỏ được sai số xác lập** mà mạch hở có (+41 mm/s ở 0,10 m/s, +100 mm/s ở 0,20 m/s).
- **Vượt quá lúc tăng tốc** đến từ feedforward lệch ESC và dốc tốc độ gắt, không phải từ cảm biến.
- **Không tăng hệ số PI:** trễ của vòng (ESC cộng cửa sổ đo 50 ms) làm vòng dao động khi kp × 4.

Việc cần làm trên xe trước khi đặt `AP_CLOSE_SPEED_LOOP=1`:

1. Ở chế độ chỉ đo, đo bản đồ ga của ESC bằng `tools/thu_quang_dung.py ban_do_ga`, rồi đặt `AP_DEADZONE_COMP_PERMILLE` và `AP_FF_PERMILLE_PER_MPS`.
2. Khi đóng vòng cho lượt đỗ, hạ dốc tốc độ về khoảng 400 mm/s² (`AP_MAX_ACCEL_MM_S2`). Mức 1500 mm/s² hiện tại đặt cho lái tay mạch hở.
3. Giữ kp, ki mặc định.

Đây là kết quả mô phỏng với cơ cấu chấp hành giả định, không thay được lần thử trên xe.
