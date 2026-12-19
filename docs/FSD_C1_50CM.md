# Thử tiến thẳng 50 cm bằng LiDAR C1

**Trạng thái ngày 13/12/2026** · [Lượt đầu trên sàn](measurements/floor50_01_20261213.json) chưa đạt. Đã lập đường thẳng 50 cm, bo nhận đủ 50 lệnh bám. C1 không ghi nhận xe tiến. Hệ thống tự dừng sau khoảng 1 giây, xác nhận DISARMED và ga bằng 0.

Mức ga là 48% dải điều khiển, tương ứng xung danh định 1560 µs. Chưa đo xung tại giắc ESC hay xác nhận chuyển động của motor. Chưa có số liệu quãng trôi.

## Khởi hành sau lượt đầu

Điểm đầu quỹ đạo yêu cầu 0,03 m/s. Khi xe đứng yên, công thức cũ cho 45% cộng 3 điểm phần trăm, nên cả 50 lệnh đều ở mức 48%. ESP32 ghi nhận đủ 50 số thứ tự. Lỗi cuối lượt phát sinh khi phần mềm phát hiện xe không tiến.

Bản dùng cho lượt hai nằm trên laptop. Với đường chỉ tiến thẳng, góc lái trong 3° và còn đủ quãng giảm tốc, bộ điều khiển cộng tối đa 1 điểm phần trăm mỗi lần nhận vị trí C1 mới còn đứng yên. Tổng mức cộng tối đa 4 điểm và vẫn giới hạn 52% dải ga (1565 µs danh định). Nhịp bám 50 Hz không được dùng lại một lần đo để tăng ga nhiều lần.

Hỗ trợ kết thúc khi thấy xe chuyển động, quãng còn lại thay đổi từ 5 mm, đến gần đích hoặc dừng. Không tự kích lại, tăng ga để thoát kẹt hay áp dụng cho đoạn lùi. Sau 1 giây không tiến triển, báo `C1_NO_PROGRESS` rồi dừng. Lỗi truyền lệnh có mã riêng `SEND_FAILED`.

[Kiểm ngoại tuyến và kiểm trung tính](measurements/startup_c1_20261213.json). Ngưỡng khởi hành thật và quãng trôi trên sàn còn cần kiểm ở lượt tiếp theo.

## [Lượt hai trên sàn](measurements/floor50_02_20261213.json)

Bo ghi nhận ga tăng từ 48% lên 52% dải điều khiển. Mức đỉnh 130‰ tương ứng xung danh định 1565 µs. Không phát sinh lượt từ chối mới. C1 và ảnh camera cho thấy xe chưa tiến. Bộ bám báo `C1_NO_PROGRESS` sau 1 giây, kết thúc DISARMED, ga bằng 0. Chưa xác nhận tín hiệu tại giắc ESC hoặc chuyển động của motor.

## Khởi hành tiến thẳng với trần riêng

**Bản sau lượt hai, đã thử trên sàn ở lượt ba.** [Kiểm thử phần mềm và kiểm xe khi ESC tắt](measurements/launch60_c1_20261213.json).

- Khi C1 tiếp tục xác nhận xe đứng yên, ga dự kiến tăng 48 → 50 → 52 → 54 → 56 → 58 → 60% dải ga của bo. Mỗi vòng định vị mới được tăng tối đa 2 điểm phần trăm. Mức cao nhất tương ứng 1575 µs danh định.
- Chỉ hỗ trợ một lần ở đầu quỹ đạo tiến thẳng, khi góc đặt và góc phản hồi trong 3° và còn đủ đường dừng. Lệnh trên 52% có hạn tối đa 100 ms. Khi xe bắt đầu lăn, bộ bám trở về trần 52%. Lùi, cua và lái tay giữ nguyên.
- Sau 1 giây không tiến triển, xe nhận STOP và DISARM. Chưa xác định lực khởi hành thật hoặc quãng trôi ở mức mới.

## [Lượt ba trên sàn](measurements/floor50_03_20261213.json)

Xe chưa tiến. Bộ điều khiển yêu cầu 60% ở giây 0,72. ESP32 báo 13 mẫu ở đỉnh 150‰ trong khoảng 0,24 giây, tương ứng 1575 µs danh định. C1 không ghi nhận dịch chuyển vượt mức dao động khi đứng yên. Hệ thống dừng ở giây 1,00 vì không tiến triển, đã xác nhận DISARMED và ga 0. Chưa đo tín hiệu tại giắc ESC.

[Kiểm tra nguồn lệnh và phản hồi sau ba lượt](measurements/esc_motor_check_20261213.json). Phát lại trên bo giả cho cùng mức đỉnh với phản hồi ESP32. Mức 60% chỉ chiếm 75 µs trên trung tính trong dải 125 µs. Điện áp pin động lực, tín hiệu tại giắc và chuyển động của motor chưa được đo. Chưa đủ cơ sở kết luận hỏng ESC hoặc motor.

## [Đối chứng không tải 60%](measurements/bench60_01_20261213.json)

Bốn bánh rời sàn. Người vận hành thấy bánh đứng yên và không nghe motor. Lệnh tiến kéo dài 0,281 giây. ESP32 báo 9 mẫu ở đỉnh 60% trải trên 160 ms. Do dốc lên xuống của firmware, hai mẫu đầu và cuối có ga cách nhau 360 ms. Đã xác nhận STOP, DISARMED và ga về 0. Lực cản của sàn không giải thích được cả hai trường hợp. Chưa xác minh tín hiệu và nguồn tại ESC.

## [Đối chiếu hai bản PWM và nguồn pin](measurements/esc_pwm_17_113_20261213.json)

Hai lõi chạy ngoại tuyến với cùng chu kỳ 10 ms. Cả hai dùng GPIO4, LEDC 50 Hz, 14 bit, trung tính 1500 µs và cùng chiều tiến. Giá trị trong gói lệnh có cách quy đổi khác nhau.

| Bản | Giá trị trong gói | Độ rộng xung đích | Thời gian tính đến đỉnh |
|---|---:|---:|---:|
| 1.7 ghi chẩn đoán | 60 | 1560 µs | 40 ms |
| 1.13 trước sửa | 60 | 1530 µs | 40 ms |
| 1.13 trước sửa | 120 (48%) | 1560 µs | 80 ms |
| 1.13 trước sửa | 150 (60%) | 1575 µs | 100 ms |

Độ rộng xung trên bảng là kết quả tính trong lõi, trước khi lượng tử hóa LEDC. Bản 1.7 từng đo 1557–1559 µs tại GPIO4 khi đặt 1560 µs. Bản 1.13 chỉ ghi mức điều khiển. Chưa có phép đo điện tại giắc ESC.

Điện áp LiPo chưa biết. Trong 600 mẫu đứng yên và 164 mẫu của ba lượt trên sàn không có số đo nguồn động lực. Cờ nguồn Raspberry Pi chỉ phản ánh nguồn Pi. Giữ nguyên mức ga và đối chiếu nguồn trước khi thử tiếp.

## [Bản 1.13 đã nạp lại với dốc tăng của 1.7](measurements/pwm_ramp_113_20261213.json)

| Ga đặt trực tiếp | Xung danh định | Lên ga trước → sau | Hạ về trung tính |
|---|---:|---:|---:|
| 48% | 1560 µs | 80 → 40 ms | 80 ms |
| 60% | 1575 µs | 100 → 50 ms | 100 ms |

Bảng mô tả một lệnh đặt thẳng mức ga từ trung tính, tính theo chu kỳ 10 ms của lõi C++. Bài FSD vẫn tăng từng nấc theo dữ liệu C1. Thời gian để ứng dụng yêu cầu 60% phụ thuộc vào các vòng quét. Mức 1575 µs nằm ngoài trần của 1.7.

Cấu hình trực tiếp báo dốc tăng 3000‰/s trong trường gia tốc cũ của giao thức. Phần mềm đối chiếu trường này với hồ sơ ga, giữ nguyên cấu hình động học xe. Bo đã qua kiểm trung tính với ESC tắt. Các lượt trên sàn trước đó dùng bản 1.13 cũ.

## [Đối chứng trên gá sau khi đổi dốc ga](measurements/bench60_02_20261213.json)

Cả bốn bánh rời sàn. Lệnh tiến 60% kéo dài 0,282 giây. Laptop nhận mẫu đầu ở đỉnh sau khoảng 51 ms, trước sửa khoảng 114 ms. Khoảng giữa mẫu đầu và cuối ở đỉnh tăng từ 160 lên 220 ms. Người vận hành báo bánh đứng yên, motor im lặng. ESP32 xác nhận STOP, DISARMED và ga về 0. Thay dốc riêng lẻ chưa khắc phục hiện tượng. Chưa đo xung ở giắc ESC hoặc điện áp pin kéo motor.

## Hai lượt dừng ngày 17/12/2026

C1 quét khoảng 10 Hz. Cả 37 vòng trong hai lượt chạy đều khớp bản đồ (`OK`). Khi app cần vị trí để điều khiển, mẫu đã công bố vượt 250 ms và vòng kế tiếp chưa tính xong. Hai lượt đều dừng với `STALE_POSE` và nhận xác nhận DISARM.

| Lượt | Vòng kế | Trước hàng đợi | Chờ xử lý | Xử lý | Xong sau lệnh dừng |
|---|---:|---:|---:|---:|---:|
| 05:03 · `1469ee0d` | 1763 | 152,4 ms | 0,1 ms | 41,9 ms | 41,1 ms |
| 05:06 · `486c6e0a` | 786 | 5,4 ms | 19,8 ms | 127,8 ms | 2,4 ms |

Lượt đầu trễ trước khi vào hàng đợi. Nhật ký cũ gộp thời gian trên Pi, đường truyền và lúc laptop nhận gói. Lượt hai mất 98,5 ms riêng cho khớp bản đồ. Từ tư thế cuối của từng lượt, C1 ước tính xe đã tiến khoảng 9,18 + 12,84 = 22,02 cm. Đây là hai phép định vị cục bộ, chưa có số đo bằng thước.

### Bản sửa và đối chứng ngoại tuyến

- Khi chỉ chạy C1, Pi gửi tiêu đề và dữ liệu cùng nhau. Luồng riêng kiểm nguồn sớm 200 ms. Tới hạn 2 giây, nếu chưa có kết quả, luồng gửi chờ và chỉ giữ vòng mới nhất.
- Với cửa sổ tìm nhỏ, bộ định vị tìm hai đỉnh trong cùng một lượt khi giới hạn số ứng viên cho phép. Vẫn kiểm tra độ mơ hồ và khớp chéo.
- Khi có vòng mới đang xử lý hoặc vừa công bố, app có thể yêu cầu ga 0 một lần trong lúc chờ. Hạn chờ tối đa 80 ms kể từ khi mẫu hết hạn và không vượt hạn lệnh trước. Mẫu quá hạn không được cấp ga. Mất luồng hoặc hết hạn chờ thì dừng hẳn.

Phát lại hai bản ghi đứng yên lúc 05:00 và 05:05 ba lần, tổng cộng 90 vòng khác nhau. So sánh 252 lần khớp trong cửa sổ bám, kết quả hai bản giống nhau khi bỏ thời gian và số ứng viên đã chấm. Trung vị giảm từ 6,45 xuống 4,75 ms, phân vị 95 giảm từ 8,28 xuống 6,51 ms. Các số này chỉ đo bước khớp bản đồ trên laptop.

[Kiểm thử trên bo giả](../tests/test_c1_pose_handoff.py) dùng tia tổng hợp và tái hiện độ trễ của hai lượt trên. Cả hai kiểu trễ đều được thử với bài tiến và lùi 50 cm đến khi kết thúc, xác nhận ga 0 và DISARM. Chưa có lượt xe thật chạy bản sửa.

Lần ghi tiếp theo, tra `pi_wait_ms` (chờ trên Pi), `transport_extra_ms` (trễ tăng thêm so với lần nhận nhanh nhất, gồm cả chờ đọc trên laptop), `receive_to_queue_ms` (nhận xong tới khi xếp hàng). Tổng ba phần này tương ứng `pre_queue_ms`. Đối chiếu gói `C1_WAIT` với `motor_feedback` theo số thứ tự để phân biệt yêu cầu ga 0 và phản hồi thực của bo.

## Cách thực hiện

1. Đặt xe trên sàn trống, đầu xe hướng về phía còn ít nhất 1 m trống. Kiểm tra cả dây và vật thấp. Mặt quét C1 cao 16 cm có thể bỏ sót chúng.
2. Kết nối xe một lần, mở **Quan sát xe → FSD 2D hoặc FSD 3D**. Để xe đứng yên cho C1 dựng bản đồ. Hai góc nhìn dùng chung đích và đường đi. Trang **Đỗ xe** chỉ mô phỏng.
3. **Ctrl+F5** đặt đích cách tâm trục sau 50 cm theo hướng thân xe và lập đường. Phím này không phát ga. Đường của bài thử phải thẳng, chỉ tiến và không đổi chiều.
4. Khi người giám sát ở cạnh xe và sẵn sàng dừng, bật ESC. **Đi bám đường** yêu cầu xác nhận và kiểm tra lại trước khi gửi lệnh. Không bật lái tay cùng lúc.
5. Dùng **Dừng** nếu xe lệch đường hoặc gặp vật. Nếu phải dịch xe hay mất kết nối, chốt lại bản đồ và lập lại đường trước lượt khác.

## Hệ thống đo gì?

- C1 truyền vòng quét từ Pi tới laptop. Phần mềm so khớp từng vòng với bản đồ cố định, quy về tâm trục sau và ước lượng tốc độ dọc từ các tư thế liên tiếp. BNO085 dùng để đối chiếu hướng. Bốn camera phục vụ quan sát và BEV.
- Bộ bám đường đặt mục tiêu tối đa 0,12 m/s trong bài thử. Đây là tham số điều khiển. Bo 1.13 nhận mức ga và góc lái, không đo tốc độ bánh xe.
- C1 kiểm vùng thân xe sắp đi qua theo cả chiều lệnh và chiều còn lăn. Khi mất định vị, thiếu dải quét cần thiết, có vật cản, lệnh quá hạn hoặc xe không tiến triển, hệ thống yêu cầu dừng. Kết thúc lượt có STOP và DISARM. Khi mất liên lạc, watchdog trên bo vẫn hoạt động.
- Đích lập thành công chỉ xác nhận hình học đường đi. Cần ghi lại quãng đường thực, sai số cuối và trạng thái dừng để đánh giá một lượt có động cơ.

[Định vị và kiểm tích hợp](NGHIEM_THU_XE_THAT.md) · [Kiểm thử mô phỏng](../tests/test_fsd_c1_drive.py) · [Vùng quét thân xe](../autopark/safety/c1_guard.py)

## Kiểm lùi trên bo giả

[Báo cáo tiến, lùi và tự đỗ](BAO_CAO_THU_NGHIEM_NGOAI_TUYEN.md) ghi kết quả trước và sau ở cùng ngưỡng lực cản, kể cả ca dừng khi vượt giới hạn.

[Chạy cả hai chiều sau khi thay pin](THU_XE_SAU_KHI_THAY_PIN.md) bằng các nút lập đường riêng. Ctrl+F5 lập đường tiến, Ctrl+Shift+F5 lập đường lùi.
