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

## Bộ thử bổ sung 02/12/2026: tự tìm ô với kích thước MN300

Chạy `python -m autopark.evaluation.parking_suite --seeds 0,1,2 --out runs/parking_suite_<ngay>`. Bộ thử gồm tìm ô vuông góc/song song với 3 seed bản đồ, sa bàn xoay 90°, dịch tư thế xuất phát, ép tiến/lùi vào ô và một xuất phát cố ý nằm trong vật cản. Mỗi lần đóng băng kịch bản, lưu ảnh/JSON, chấm lại tư thế và vùng thân bằng oracle độc lập, không dùng oracle để chọn đường.

Ngày 02/12 lượt `runs/parking_suite_goal_audit_20261202/summary.json`: **13/13 đúng kỳ vọng, 12 lượt đỗ xong và 1 từ chối đầu bài không hợp lệ**. 8.256 mẫu thân xe khi chạy và 1.081 mẫu đường lập được kiểm độc lập, không có mẫu va chạm; sai số đích tối đa 2,01 cm và 4,29°, tối đa 4 lần đổi chiều trong lượt này. Hash nguồn dùng lúc đầu/cuối không đổi. Đây vẫn là kiểm chứng ở mẫu mô phỏng, không phải chứng minh va chạm liên tục hoặc nghiệm thu xe thật.

Sau khi tích hợp các nhánh, tái chạy `python -m autopark.evaluation.maneuver_bench run --seeds 0,1,2 --out runs/maneuver_suite_goal_20261202`. Kết quả **132/132 đạt** (90 hoàn thành, 18 từ chối, 24 dừng), hash nguồn Python không đổi trong toàn chiến dịch. Các lượt có kiểm tiếp thao tác sau dừng giữ kết quả riêng trong từng case. Xem [chốt nghiệm thu xe thật](NGHIEM_THU_XE_THAT.md) để phân biệt với công việc phần cứng còn thiếu.

**Tái kiểm sau khi chuẩn hóa GPIO21/2 và thêm đo đồng thời:** `runs/parking_suite_final_gpio21_gpio2_20261202/summary.json` **13/13** (12 đỗ, 1 từ chối, 8.256 mẫu chạy và 1.081 mẫu đường kiểm oracle không va chạm, sai số đích tối đa 2,01 cm/4,29°). `runs/maneuver_suite_final_gpio21_gpio2_20261202/summary.json` **132/132** (90 hoàn thành, 18 từ chối, 24 dừng), hash nguồn không đổi trong cả hai lượt. Bộ kiểm thử Python toàn kho trước cập nhật này (`runs/goal_full_pytest_20261202.xml`, 2.286 trường hợp) có 2.254 đạt, 30 bỏ qua theo môi trường, 2 lỗi (bỏ sót phân loại EcoQoS CLI và test danh sách cổng phụ thuộc cài đặt IP của người dùng). Đã sửa và chạy lại đúng hai bài này; các nhóm hồi quy `runs/regression_audit_*_20261202.xml` sau sửa có 867 bài duy nhất đạt, 9 bỏ qua theo môi trường, không lỗi, một bài planner budget không chạy trong nhóm này. Các nhóm giao nhau nên không cộng với lượt toàn kho cũ; chưa tuyên bố chạy lại toàn bộ 2.286 bài trên bản mới.

**Lượt tích hợp cuối trên mã hiện tại:** `runs/final_integrated_no_manual_20261202.xml` — 653 trường hợp, **650 đạt, 3 bỏ qua, 0 lỗi**, 114,75 s; bao gồm firmware/giao thức, chốt an toàn, lập đường, LiDAR, FSD, giao diện và công cụ soak. Không cộng với các nhóm trùng nhau ở trên.

### Đo đồng thời trên Pi thật và bản đồ từ C1 mới

- `runs/combined_readonly_soak_20261202_205658/report.json`: **119,89 s chồng lấp** (120,015 s stream), ESP32 2.398 bản ghi/20 Hz, không mất/lỗi/reset; 4 camera 1280×720 có 2.857/2.852/2.854/2.858 ảnh (~23,8 fps mỗi luồng), C1 1.203 vòng ~10,02 Hz, không có sequence gap hoặc mẫu bị thay; 14/14 mẫu Pi `0x0`, max 50,1°C. Cả sáu cảm biến có số thô trong toàn overlap; ToF sau/trái đang dưới tầm, MT chưa có nam châm. Không ARM/flash, không ghi ảnh. Công cụ `system_soak` cũng chạy thật 20 s đủ 399 telemetry, ~23,8 fps camera và 10,05 Hz C1 (`runs/system_soak_tool_verified_20261202/system_soak.json`), kết quả quan sát đạt.
- Từ C1 thật mới 1.203 vòng đã lưu `.npz`, build preview lưới 4 cm và 2 cm: mỗi loại 833 vòng dựng + 358 vòng giữ lại, 8/8 vòng kiểm khớp, replay 356/358 công bố pose (hai vòng xác nhận ban đầu), 100% sau xác nhận. Độ tản giữ lại 4 cm: 1,28 mm/0,094°; 2 cm: 0,55 mm/0,046°. p95 tính 54,1 / 94,7 ms; 2 cm có vòng tính >100 ms, nên dùng 4 cm khi xem trực tiếp. Lưu kết quả trong `preview_4cm`, `preview_2cm`, `replay_4cm_holdout`, `replay_2cm_holdout` cạnh bản ghi soak. Không có chuẩn tư thế độc lập hoặc mốc neo; `session_ready=false`.

Tìm ô hỗ trợ nhiều hướng mép vật độc lập thay cho một hướng trung bình, kiểm chính xác giao hình chữ nhật thân xe với ô OCCUPIED/UNKNOWN. Bộ lập đường thêm bậc nối trực tiếp Reeds–Shepp cho đích xa nếu không đổi chiều, ngắn và vùng quét hợp lệ; vẫn bắt buộc kiểm kín vòng. Trong phép so sánh cùng ca xe đo thật, đường lùi lệch ngang giảm từ 1,9186 m/1 lần đổi chiều xuống 1,7767 m/0 lần đổi chiều. Thời gian tìm ô vuông góc seed 0 trong lượt đo giảm 4,31→0,35 s; không coi đó là bảo đảm thời gian trên máy khác.

### Kiểm chốt an toàn bổ sung

Ma trận xe mô phỏng MN300 (không nạp firmware/không lái thật) với ToF trước/sau thiếu, mất Wi-Fi, mất định vị, mất phản hồi tốc độ, vật thấp xuất hiện và mất số đo. Các lượt lỗi dừng và không tự ARM khi hồi phục. Kết quả đo mô phỏng: nhận biết mất Wi-Fi sau 0,300 s (dịch 0,069 m), mất tư thế sau 0,005 s (0,023 m), mất tốc độ sau 0,065 s (0,039 m), mất health ToF hướng chuyển động sau 0,065 s; vật thấp xuất hiện rồi mất số đo thì dừng cách vật 0,194 m trong cả hai chiều. Không dùng các số này làm quãng dừng xe thật.

Firmware 1.1 giữ khung wire v1, tách health ToF ở bốn bit cao của `tof_valid_mask` và range-valid ở bốn bit thấp. Mất kết quả mới/I²C không còn lẫn với chỉ ngoài tầm; cả hai không được biến thành bằng chứng vùng trống. START thật yêu cầu health và hồ sơ gá đã nghiệm thu; firmware 1.0 chưa hỗ trợ health vẫn đọc được nhưng không tự ARM. Bộ C++ host 977 kiểm tra đạt, Arduino sensor-only GPIO2 build đạt; **chưa nạp và chưa đo timing I²C thực tế của 1.1**.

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
