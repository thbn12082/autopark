# Đỗ xe với vòng điều khiển trên Raspberry Pi

## Bản v6.1 ngày 19/12/2026

Hai lượt 13:10:21 và 13:11:14 dừng trong lúc chờ Pi khớp vòng C1.
Lượt 13:11:50 đã nhả ga trước khi C1 ghi vận tốc ngược chiều.
[Đối chiếu trên Pi](measurements/c1_imu_v6_1_20261219.json) dùng ba bản ghi
xe thật, trong đó cả 604 khung bo có dữ liệu IMU.

* Khi đang khớp vòng mới, chỉ gói ga 0 trên Pi có thêm tối đa một chu kỳ
  quét để đợi kết quả. Hạn cũ của bo vẫn chặn trên. Mẫu vị trí quá 250 ms
  không thể cấp ga. Thời hạn bù và kiểm vật cản không thay đổi.
* Khi xe đã nhả ga gần cuối chặng và bo xác nhận trung tính, chỉ quan sát
  thêm tối đa 650 ms nếu có dịch chuyển nhỏ ngược chiều. Giữ ga 0, kiểm
  từng vòng với con quay. Nếu dừng hụt, hệ thống xét lập đường mới theo
  điều kiện sẵn có. Đường mới vẫn cần người lái bấm chạy.
* Gộp tính tọa độ và nội suy lưới trong mã native. Phép so trước và sau
  trên 180 vòng ghi khi xe đứng yên cho cùng vị trí và hướng. Trong 144
  vòng sau khởi tạo, p95 thời gian xử lý giảm từ 41,61 xuống 33,50 ms.
  Đây là phép đo ngoại tuyến, chưa xác nhận độ trễ khi motor hoạt động.

## Bản v6 ngày 19/12/2026

Đã chuyển dịch vụ trên Pi sang `ed79fe77c553-gvs99zml` và kiểm tại chỗ.
[Biên bản](measurements/c1_imu_v6_20261219.json) ghi 232 khung ESP32 ở
trạng thái DISARMED, ga 0, không lỗi và 58 vòng C1. Lượt này chưa chạy motor.

* Lệnh lấy đà mặc định là 56% tiến và 64% lùi theo dải lái tay.
  Lệnh bù chịu hạn tuyệt đối của mẫu gốc. Sau khi chờ C1, chỉ dùng vòng đo
  sau thời điểm ngắt ga. Khi đã xác nhận xe lăn, độ trễ servo chỉ chặn
  bù tải, tránh khởi động lại quá trình lên ga trên cùng mẫu.
* Trục sau được chiếu lên đoạn gần nhất trong chặng để tính sai số lái.
  Bù độ cong theo chiều và phía đánh lái cả trên cung đơn và cung cuối.
  Tốc độ đặt giảm sớm khi tới nút. Đổi chiều vẫn đòi hỏi xe đứng yên
  trong 3 cm và 5°, phản hồi trung tính và một mẫu mới.
* Đưa việc cập nhật mốc phụ ra sau khi công bố tư thế C1 đã kiểm chéo.
  Cùng 57 vòng quét ghi sẵn cho kết quả khớp nhau trước và sau thay đổi.
  Cần đo lại độ trễ khi xe chạy.
* Pi và Windows cho cùng kết quả ở 11.749 quyết định ga từ 58 nhật ký xe.
  Ba lần tính lại dừng do thiếu tiến độ. Cả ba nhật ký gốc cũng đã dừng.
  Đây là đối chiếu lệnh trên đầu vào cũ.
* Trên bản đồ C1 lúc 09:03:30, hai đích đối xứng cách trục sau 48 cm về trước
  và 74 cm sang mỗi bên đều có đường tiến rồi lùi 90°. Khi chạy thật,
  lập lại từng đường trên bản đồ mới và kiểm tra mã phiên `c1_imu_v6`.
  Dùng `tools/audit_v6_tracks.py` để đối chiếu chặng, điểm đổi chiều và đích.

## Bản v5 ngày 19/12/2026

Bản chờ `393a8ff5ddef` đã qua 15 kiểm tra dữ liệu xe thật trên Pi.
[Biên bản đối chiếu](measurements/c1_imu_v5_20261219.json) ghi riêng
lệnh tính lại và lượt có motor. Chưa nghiệm thu trên sàn khi dựng gói.

* Trên ba bản đồ lúc 11:19, bộ lập đường giữ nguyên đích và dành khoảng
  9,2 đến 13,1 cm đầu cho xe lấy đà thẳng. Đây là phần hình học của đường.
  Bộ bám có thể bắt đầu đặt góc lái sớm để bù độ trễ servo.
* Độ dời 5 mm khóa tăng ga lấy đà. Xe phải lăn đúng hướng qua hai vòng
  C1 trước khi bàn giao cho bộ điều tốc. Không cấp thêm hạn ga từ mẫu lặp.
* Khi học ở góc 5–9°, cần đoạn giữ lái ổn định và gyro đúng hướng.
  Bảng đo có 49 ô, thiếu mẫu vẫn phải dùng điều khiển dự phòng.
* Khi C1 thô và vận tốc lọc cho thấy giảm tốc, giảm độ dời ngoại suy.
  Hãm vẫn chừa khoảng bảo thủ như trước. Chờ có dữ liệu mới nếu thiếu mẫu.
* Kết quả tính 7.209 nhịp từ 36 lượt trên Pi và Windows trùng nhau.
  Trong lượt 11:19:50, tổng thời gian lệnh từ 60% tăng từ 359 lên 488 ms,
  đợt dài nhất tăng từ 53 lên 59 ms. Chưa thể suy ra bánh đã quay.

## Điều tốc C1 và BNO085 ngày 19/12/2026

**Đã kích hoạt trên Pi** `f7541053efff` với bộ điều tốc `c1_imu_v3`.
Ba lượt kiểm tại chỗ ghi 667 khung bo, 199 vòng C1, cùng mã khởi động,
ga 0, DISARMED và một phản hồi STOP. Đã lập đường lùi 90° gồm năm chặng
trên bản quét 10:14.

Lúc 10:22 xe lùi được khoảng 25,9 cm và xoay 8,87° trong chặng đầu dài
30,8 cm. Xe nhả ga khi còn khoảng 7,4 cm theo dự báo rồi không lăn tiếp.
C1 có 42 vòng hợp lệ, không có nhịp chờ. ESP32 xác nhận DISARMED và ga 0.
Lượt này **chưa đạt**. App báo mất liên lạc khi đang dựng bản đồ sau dừng.
[Biên bản đối chiếu](measurements/c1_imu_v3_20261219.json) tách 9 lượt xe thật
trên bản trước và kết quả tính lại lệnh trên 32 bản ghi. 10 kiểm tra dữ liệu
đạt trên cả Windows và Pi. Hai máy tính cùng mức ga cho 6.555 nhịp.

- Khi đang lăn, hai khoảng quét liên tiếp cùng chiều có thể xác nhận xe bò
  chậm nếu tổng độ dời đạt 3 mm. Ga bám lùi bù thêm theo mức hụt tốc.
- Vùng dành cho khởi hành vẫn là 20,02 cm. Khi bám cua, biên nhả bù tính
  riêng theo tốc độ, độ trễ, hạn lệnh và quãng trôi, tối thiểu 9,58 cm.
  C1 vẫn kiểm hành lang ở ngưỡng quá tốc khi có khả năng bù.
- Một chặng chỉ được bù lại một lần trong một vòng C1 khi xe còn nhận ga,
  đã khựng sau khi lăn và có xác nhận trực tiếp về khoảng trống. Lệnh này
  không gia hạn thời gian kiểm tiến độ. Dừng hoặc mất liên lạc hủy quyền chạy.
- Nếu tốc độ vừa trái dấu ở vùng 10–20 mm/s, bộ bám có thể chờ ở ga 0
  tới 220 ms, ngắn hơn nếu hạn cũ tới trước. Cần vòng C1 mới xác nhận dịch
  chuyển đúng chiều, góc khớp gyro và bo đã về trung tính trước khi tiếp tục.
- Sau khi dừng lệch gần điểm đổi chiều cuối, ưu tiên tính lại phần còn lại từ
  vị trí thực. Vẫn giữ chuẩn 3 cm và 5° khi đổi chiều. Mỗi đường mới cần
  xác nhận riêng bằng nút Đi bám đường.

Trên hai bản đồ sau khi dừng lệch, Pi và Windows đều lập được đường tới
đích đã ghi sau khi xe đứng yên. Một phép đối chiếu dùng tư thế ngay khi
dừng, chênh khoảng 2 mm và 0,2° so với lúc chốt bản đồ, không tìm thấy
đường đủ khoảng hãm. Kết quả lập đường còn nhạy với vị trí sát vật cản.

## Đối chiếu bản 09:27 ngày 19/12/2026

**Đã kích hoạt `700afcf262f9` trên Pi**, thay cho `dd568953f211`. Pi nạp đủ 27 mô-đun,
qua 7 kiểm tra với bản ghi thật. Ba lần kết nối khi xe đứng yên nhận 665 khung bo,
198 vòng C1 và cùng mã khởi động ESP32. Bo báo DISARMED, ga 0 và không báo lỗi.

Khi giữ giao diện 470 ms, Pi hủy vé và tự lập đường mới trong 7,22 giây. Khi ngắt
riêng kênh SSH, dữ liệu đầu tiên trở lại sau 0,86 giây. Sau 6,45 giây, màn hình
cho chọn đích mới. Không gửi START tự động. Kết quả này chưa kiểm mất sóng trong
lúc xe đang chạy.

Hai đích cũ bị từ chối trên bản quét mới. Đích được duyệt lúc 09:31 ở sau trục sau
15 cm, lệch trái 45 cm, góc −90°. Ba chặng dự kiến là lùi 44 cm, tiến 68,6 cm và
lùi 83,2 cm. Chỉ mới xác nhận lập đường. [Biên bản bản đang chạy](measurements/c1_imu_wait_20261219.json).

## Bản đối chiếu lúc 09:02 ngày 19/12/2026

**Đã kiểm tại chỗ trên Raspberry Pi 4 với firmware ESP32 1.13.** Gói
`dd568953f211` đã nạp 27 mô-đun. Trong [biên bản đo trên xe](measurements/c1_imu_20261219.json),
ba lần ngắt riêng kênh SSH của AutoPark đều trả về dữ liệu sau khoảng
0,88 giây. Mất khoảng 6,45 giây để có bản đồ đứng yên đủ mới. PID Pi
và mã khởi động ESP32 đều giữ nguyên. Hai lần có đường sẵn trước khi
ngắt, đường cũ bị thu hồi. Không có lần nào tự gửi START.

C1 đã duyệt đường có đích trục sau cách vị trí ban đầu 55 cm về trước,
72 cm sang trái và xoay −90°. Đường gồm 99,5 cm tiến rồi 119 cm lùi.
Đây là kết quả lập đường lúc xe đứng yên. Chưa nghiệm thu chuyển động
90° với bộ điều tốc mới.

### Kiểm tra trước khi chuyển bản lúc 09:27

Gói `700afcf262f9` đã kiểm 27 mô-đun và 7 phép kiểm dựa trên bản ghi
trong thư mục chờ trên Pi. Khi lập biên bản, dịch vụ đang giữ USB vẫn
dùng `dd568953f211`. Không trộn kết quả kiểm kết nối với nghiệm thu ga.

Ở hai bản ghi lùi 20 giờ 24 phút, bản bổ sung không tiêu mất lần lấy đà
vì một mẫu đến muộn. Nó giữ hạn kiểm tiến độ, chỉ nâng mức trên vòng mới
và đòi hai vòng mới độc lập khi cần xác nhận lại. Trên dữ liệu của lượt
20:24:42, lệnh 9065 không được bù và vòng mới ở lệnh 9066 đủ điều kiện.
Đây là kết quả tính lại, không có chuyển động bánh mới.

Khi chủ động giữ giao diện 470 ms trên laptop với Pi thật, vé chờ mất
hiệu lực. Ứng dụng gửi yêu cầu lập đường mới một lần sau khi bo xác nhận
DISARMED, ga 0, cùng đích chưa START và C1 đủ mới. Mất 7,22 giây để
nhận đường 90° mới. Nếu mất hẳn kênh SSH, đổi đích, đã START hoặc
bấm DỪNG, không tự dùng lại đường cũ. Xem [biên bản kết nối và bản
chờ](measurements/c1_imu_wait_20261219.json).

### Kiểm bản chờ mà không ngắt USB

Khi đã tải gói lên Pi, có thể kiểm lại tại chỗ bằng lệnh sau.

~~~text
python tools/install_pi.py --host 192.168.1.77 --staged 700afcf262f9-oehdrsd2 --field-only --stage-only
~~~

Tên thư mục phải khớp bản cài và gói trên laptop. Trình cài kiểm lại danh mục
ARM64, từng tệp và các phép kiểm từ bản ghi. Cờ `--stage-only` giữ nguyên
dịch vụ. Bỏ cờ này chỉ khi đã tắt ESC, dừng dịch vụ và trả cổng. Không tự
khởi động motor khi chọn bản.

Đã kiểm 2.047 tệp trên Pi. Bản ARM64 và Windows tính cùng kết quả trên
4.113 nhịp, cùng 42 lần chờ đã ghi. Dữ liệu đứng yên khi người điều khiển
báo ESC bật có 257 mẫu bo, 85 vòng C1 và mức điều khiển 0. Phiên này xác
nhận đường nhận dữ liệu, chưa xác nhận lực kéo khi vào cua.

### Đường đi của dữ liệu

- Dịch vụ người dùng `autopark-fsd.service` sở hữu hai cổng USB trên Pi.
  Mở FSD trực tiếp lần đầu sẽ yêu cầu khởi động dịch vụ một lần. Cần
  systemd của người dùng hoạt động và thư mục riêng trong `/run/user`.
  Khi đóng màn hình, dịch vụ còn giữ cổng để kết nối sau không reset bo.
  Khi muốn dùng lại USB cho lái tay hay cài bản khác, dừng xe, tắt ESC,
  đóng màn hình và dừng dịch vụ bằng `systemctl --user stop autopark-fsd`
  trên Pi. Không cấu hình tự bật lại sau khi có lỗi thiết bị.
- Laptop truyền đích và xác nhận đường qua SSH. Luồng nhận phản hồi riêng,
  Qt vẽ khung mới nhất. Nếu mất liên lạc, phiên cũ không được tái sử dụng.
  Sau một lần khởi động lại Pi hoặc khi địa chỉ Pi đổi, mở lại FSD với
  địa chỉ hiện hành. Việc tự nối lại chỉ áp dụng khi dịch vụ còn chạy
  tại cùng địa chỉ. Đây không phải phép thử cắt nguồn.
- C1 là mốc vị trí, vận tốc có dấu và khoảng trống. Gyro Z bù hướng.
  Trục −Y được chọn từ dữ liệu đẩy tay trong `rail2`. Pi đo độ lệch lúc
  đứng yên rồi kiểm chiều biến thiên vận tốc giữa các cặp tư thế C1.
  Nếu đủ bằng chứng, gia tốc chỉ chỉnh dự báo tối đa 0,015 m/s trong
  120 ms. Xe đứng yên, dữ liệu rung mạnh, thiếu mẫu hoặc đổi chiều sẽ
  không dùng dự báo này để tự khởi động.
- Ga bám tối đa 52%, lấy đà tiến/lùi tối đa 60/70%, bù cua tối đa
  60/66%. Luật theo góc lái, tốc độ dọc và khoảng hãm áp dụng cho mọi ô.
  Cả ga lấy đà và bù cua dùng hạn tối đa 100 ms. Các lần đọc lại trên
  cùng vòng chỉ được giảm bù trong hạn cũ. Mẫu gốc để định vị tối đa 250 ms.
- Bản 09:27 ghi `throttle_policy=c1_imu_v2`, trục, độ lệch, số lần bù,
  khung gia tốc X/Y, gyro, lệnh đã gửi, thời gian chờ và `pi_link`.
  Sau dừng, tệp được đồng bộ xuống đĩa rồi đổi tên nguyên tử.

### Kiểm chứng và giới hạn

Trong 4.113 nhịp của 23 lượt trước, số lần giảm từ 5 điểm phần trăm
trong cùng một mẫu khi đang thiếu tốc và còn hơn 20,02 cm giảm từ 40
xuống 0 khi tính lại. Những lượt này thiếu gia tốc nên chỉ kiểm được
luật ga khi dự báo gia tốc không khả dụng. Trung bình ga ở 893 nhịp cua
thiếu tốc giảm từ 53,51% xuống 52,80%. Không thể suy ra xe đã có đủ lực
chỉ từ độ êm của lệnh. Phần gia tốc được kiểm riêng bằng dữ liệu đẩy tay
hai chiều có C1 và BNO085.

[34 lần thả trôi đủ dữ liệu](measurements/coast_20261219.json) chỉ có
phản hồi trước trung tính tới 31,6% dải ga. Không dùng các mốc này để
ngoại suy quãng hãm ở ga cao hoặc nâng trần lên 80%. Muốn kiểm tiếp
một lượt thật, đọc tệp bằng `python -m tools.compare_real_throttle
<thu_muc_log> --actual`. Chỉ chấm lượt có mã bản chạy đúng, vị trí và
hướng trong 5 cm và 5°, kèm xác nhận đã đứng yên và DISARM.

### Bản đối chiếu ngày 18/12/2026

Bản `db7a5c8b083a` dùng `speed_feedback_v1` là mốc so sánh ngoại tuyến.
Xem [biên bản tính lại](measurements/pi_feedback_20261218.json).

## Phiên bản trước khi thay bộ ga

**Bản `1e8bbdd73ff0` trên Pi 4 ngày 18/12/2026** dùng hệ số đáp ứng
theo chiều đánh lái cả trên cung tiến trước khi đổi chiều. Giữ nguyên
giới hạn ga và dung sai vị trí. [Biên bản lùi 90°](measurements/pi_reverse_90_20261218.json)
ghi riêng dữ liệu C1 và kết quả mô phỏng. Mã mới đã qua 163 kiểm thử
trên Pi. Chưa nghiệm thu bằng motor thật khi lập biên bản.

### Đối chứng bản `6fccbac28404` trước khi sửa góc tiến

Đã kiểm 2.040
tệp và 163 bài kiểm trên Pi. Chưa có lượt chạy motor thật trên bản này.

[Biên bản sau sửa](measurements/pi_c1_recovery_20261218.json) tách
kết quả xe thật, thử với bo giả và phát lại bản đồ. [Biên bản đợt đầu](measurements/pi_c1_window_20261218.json)
ghi kết quả trước khi sửa chờ C1 ở cuối chặng.

| Phép thử | Kết quả |
|---|---|
| Xe thật trước khi sửa, bản `3beb84b231e8` | 2/17 hoàn thành. 9 lần vị trí quá hạn, 3 lần gián đoạn lệnh và 3 lần thiếu chuyển động |
| C1 thật trên bản mới khi xe đứng yên | 140/140 vị trí hợp lệ, 10,02 Hz. Trong 14 giây sau khởi tạo không mất vòng, trước đó bỏ 14 vòng |
| Chạy trên Pi với mô hình xe, bo và tín hiệu giả lập | 7/7, một START mỗi bài, sai số 1,74–2,16 cm và 0,05–3,85°. Không có gói ga 0 do chờ C1 |
| Qt 2D/3D với bo giả | 3/3, gồm hai phía vuông góc và một bài song song |
| Mô phỏng trên bản đồ C1 ghi lúc 20 giờ 58 | 7/7 khi khớp mất 60 ms, 7/7 ở 100 ms và 7/7 khi chèn một vòng trễ 220 ms mỗi 24 vòng |
| Windows | 1.480 đạt, 2 thiếu bản ghi lịch sử. 103 kiểm thử giao diện đạt |

Bảy bài trên Pi gồm tiến, lùi, đường cong tự do, vuông góc hai phía và
song song hai phía. Kết quả từng lượt phụ thuộc thời gian xử lý. Dữ liệu
trên bản đồ ghi sẵn dùng mô hình xe và tia tổng hợp trong lúc chuyển động.
Bài 220 ms có nhịp ga 0 và không cấp ga từ mẫu quá 250 ms.

**Phát lại 17 đích cũ trên bản mới.** Mỗi đích được lập lại trên bản đồ gốc, sau đó chạy mô
hình khép kín. Nếu lặp lịch xử lý cũ của từng lượt, 9/17 hoàn thành. Nếu
dùng một lịch xử lý đo từ bài vuông góc trái với bo giả trên Pi sau sửa,
14/17 hoàn thành. Hai lượt sai tư thế đổi chiều, một lượt bị chặn ở hành
lang lùi. Các thử nghiệm này không đo lực kéo trên sàn.

**Bản đồ nhận lúc 21 giờ 56.** Trên Windows, lập được 8/11 đường.
Trong mô phỏng từ bản đồ này với trễ 100 ms, 7/8 đường hoàn thành,
một đường lệch tư thế đổi chiều. Cả bốn đích tiến hoặc lùi lệch 5° và
10° đều đạt. Đích gần −82° ở phiên trước có xung đột trong vùng dự phòng
ngay chặng tiến đầu. Không tự dời đích để tính là đạt.

### Khi C1 trễ ở điểm đổi chiều

Khi đã gửi ga 0 và bo xác nhận đúng số lệnh, xe vẫn có thể trôi. Bộ điều
khiển giữ thông tin chặng cũ để kiểm tra vùng trôi, không phát thêm lệnh
khi chờ và không gia hạn gói. Vòng mới phải tới trước hạn lệnh và trong
80 ms sau hạn mẫu. Việc đổi chiều vẫn cần xác nhận đứng yên trên mẫu mới.
Nếu bị ngắt lúc lấy đà, chỉ được tiếp tục bù sau hai vòng mới độc lập xác
nhận xe đứng yên, trong thời gian lấy đà ban đầu.

Pi đo đủ cửa sổ 20 vòng sau khởi tạo trước khi báo sẵn sàng. Không lưu
lệnh START để phát lại. Một lần thu gom bộ nhớ thế hệ 2 kéo dài 72,6 ms
ngay trước khi bộ điều khiển báo trễ trong bài song song giả lập. Bản mới
tạm hoãn đợt thu gom lớn trong lúc chạy và trả lại thiết lập khi kết thúc.
Hai thế hệ nhỏ vẫn được thu gom bình thường.

### Vì sao xe có thể ngắt ga giữa cung

C1 quay khoảng 10 vòng mỗi giây, bộ điều khiển tính lệnh khoảng 50 lần
mỗi giây. Cùng một vòng quét có thể phục vụ nhiều nhịp. Hai lượt lùi
trên xe thật giảm từ 60% xuống 48% khi mẫu cũ qua mốc 150 ms.
Trước đây điều này có thể hủy luôn hỗ trợ khởi hành.

Bản mới giữ thời điểm đo gốc. Mẫu còn trong 250 ms có thể dùng để bám.
Bù tải có hạn riêng 120–150 ms. Khi không đủ điều kiện bù, bộ điều khiển
có thể trở về ga nền hoặc bỏ quyết định để tính lại từ vòng kế. Không tăng
ga hai lần theo một vòng quét. Mất dữ liệu quá hạn vẫn phải dừng.

Khi START, phần kiểm hình học gom các đoạn chắc chắn trống bằng hộp
bao. Đoạn gần vật cản vẫn kiểm đa giác thân xe quét. Các phiên có danh
sách độc lập nhưng dùng chung từng vật cản bất biến. Trong phép đo
đối chứng lùi trên Pi với khoảng 1.170 vật cản giả lập, thời gian kiểm
đường giảm từ 287,4 xuống 3,4 ms, sao chép kịch bản từ 48,8 xuống 0,3 ms.
Đây là hai số đo đơn lẻ trên Pi.

### Dữ liệu phiên trước

[Biên bản kiểm tĩnh trên Pi](measurements/pi_static_20261218.json)
ghi 952 khung ESP32 có BNO085 và 169 vòng C1 trên bản `3beb84b231e8`.
Các lượt xe thật sau đó dùng cùng bản. Vị trí khi chạy do C1 ước lượng,
chưa đối chiếu thước.

| Nơi chạy | Đầu vào | Trách nhiệm và đầu ra |
|---|---|---|
| Laptop | Chuột, phím Esc, dữ liệu hiển thị | Vẽ 2D và 3D bằng Qt/OpenGL, gửi đích theo trục sau và duyệt đúng đường vừa xem |
| Pi | C1 qua USB, BNO085 từ ESP32, đích do người dùng chọn | Dựng bản đồ, định vị, kiểm đường, tính lệnh ga và lái, ghi lượt chạy |
| ESP32 1.13 | Lệnh còn hạn | Phát PWM và trả trạng thái, góc đặt servo, IMU, xác nhận dừng |

## Bản 3beb84b231e8 và thời gian lập đường

[Gói ARM64 và kết quả từng lượt](measurements/pi_index_20261218.json)
ứng với bản dựng có mã SHA-256 bắt đầu bằng `3beb84b231e8`. Các
bảng thử bên dưới mục này lưu số liệu của các bản trước.

Trên bản đồ 140422, đích mới chỉ hở 3,49 cm. Trước đây bộ nối dựng
và kiểm 29 đường cùng yêu cầu lề 4 cm dù tất cả đều kết thúc tại
điểm không đủ lề. Nay bộ nối kiểm hai đầu trước khi duyệt các cung.
Bộ lập đường vẫn kiểm đủ quỹ đạo, vùng quét thân xe, hành lang C1,
bám thử và tư thế cuối đối với phương án tiếp theo.

**Trung vị trên Windows với cùng bản đồ và cùng đích**

| Phép đo | Bản trước | Bản hiện tại |
|---|---:|---:|
| Kiểm 15.000 tư thế trên bản đồ có 811 vật cản | 91,15 ms | 3,61 ms |
| Tìm cung lấy chỗ và trả thẳng | 130,40 ms | 3,95 ms |
| Lập và kiểm đường sau khi đã dựng bản đồ | 418,43 ms | 195,87 ms |

Hai bản cùng chọn đường 2,032 m. Khi máy bận, thử 16 lần với ngân
sách 0,4 đến 8 giây đều lập được đường và qua kiểm tra vùng quét.
[Đối chiếu chỉ mục](../tests/pi_index_replay.py) cho cùng kết quả
ở 150.000 tư thế trên mười bản đồ. Trong đó, 1.500 tư thế được đối
chiếu thêm với đa giác Shapely. Thời gian này chưa đo trên Pi thật.

| Phép kiểm | Kết quả |
|---|---|
| Mười đích gốc | 10/10 trên Windows và ARM64 giả lập, khác đường ở lượt 134630 |
| Đổi đích trên mười bản đồ C1 | 8/10 cả khi máy bận và khi chạy riêng. Đích 133617 và 134116 vẫn bị từ chối |
| Tình huống trùng vật cản | 10/10 bị từ chối trong từng lần kiểm |
| Qt 2D/3D và bo giả | 6/6 kiểu đỗ hoàn thành trong một lần START mỗi kiểu |
| Bốn đích tự do | 4/4 đạt, 12/12 lệnh ghép dữ liệu đường cũ bị từ chối |
| Bài gần góc hộp với hai mức trễ và mười hạt nhiễu | 20/20 đạt, lệch lớn nhất 3,501 cm và 0,054° |
| Kiểm hồi quy | Windows 1.201 đạt, 2 thiếu bản ghi. Giao diện riêng 103 đạt. ARM64 giả lập 121 đạt |

Các lượt đỗ đều dùng chuyển động mô phỏng. Các phép phát lại bản đồ
chỉ chấm khả năng lập đường. Không dùng các số này thay cho sai số xe thật.

## Bản trước khi tối ưu kiểm vật cản

[Kết quả từng lượt và mã băm bản dựng](measurements/pi_approach_20261218.json)
ghi riêng gói ARM64 bắt đầu bằng `c686e6dbcb0f`. Bản này chạy 27 mô-đun
biên dịch. Các số liệu ở các mục đối chứng phía dưới thuộc những bản trước.

| Phép kiểm | Kết quả |
|---|---|
| Mười đích gốc trên bản ghi C1 | Lập được 10/10 đường trên Windows và ARM64 giả lập. Lượt 134630 chọn đường khác nhau |
| Đổi sang đích mới trên cùng mười bản đồ | 8/10 khi chạy riêng, 7/10 khi chạy cùng nhiều tác vụ. Lượt 140422 chỉ đạt khi chạy riêng |
| Đổi sang đích nằm trên vật cản | Từ chối 10/10 ở cả hai lần kiểm |
| Qt 2D và 3D với bo giả | 6/6 lượt đỗ đạt, mỗi lượt một START. Độ lệch lớn nhất 2,21 cm và 3,53° |
| Đặt bốn đích tự do ngoài bộ cũ | 4/4 đạt, từ chối cả 12 lệnh mang thông tin đường cũ |
| Kiểm tự động | Windows 1.190 đạt, 2 bỏ qua do thiếu dữ liệu. Thêm 103 kiểm giao diện. ARM64 giả lập 110 đạt |

### Trả lái trước đoạn hãm

Khi đích kéo tay thiếu chỗ hãm ở cuối cung và có thể đổi chiều, bộ lập
đường thử lấy chỗ, nối hai cung ngược dấu rồi trả thẳng. Độ dài đoạn
thẳng tính từ thời gian giữ bù tải và quãng hãm. Ưu tiên đúng tâm
đích. Nếu cần thử điểm dừng lân cận, giữ hướng, lệch tối đa 1 cm và
không quá một phần năm dung sai vị trí. Ưu tiên giữ khoảng dọc để
chừa thêm chỗ bên sườn. Phương án phải giữ khoảng hở 3 cm trên toàn
quỹ đạo, qua kiểm hành lang C1 và bám thử.

Ở tiếp tuyến cuối, bộ bám có thể nhả ga sớm theo vận tốc đo, trễ điều
khiển và gia tốc trôi. Phải chờ xe đứng yên rồi chấm theo đích gốc.
Không đổi trần ga, dung sai đổi chiều hay giới hạn đạt đích.

[Phép thử](../tests/pi_runout_replay.py) dùng bản đồ của lượt 140724,
đích mới cách điểm đầu khoảng 56 cm. Đường 2,58 m gồm tiến lấy chỗ và
lùi. Khi xe mô hình chuyển động, C1 tổng hợp quét ba vật gần đích.
Bộ chấm kiểm lại vùng xe đã đi qua với toàn bộ bản đồ gốc. Mười hạt
nhiễu, mỗi hạt thử ở trễ 40 ms và 60 ms, cho **20/20 lượt đạt**.
Độ lệch lớn nhất 3,501 cm và 0,054°. Đây là kết quả của mô hình, cần
đo riêng trên xe thật. Hai bản đồ 133617 và 134116 vẫn chưa có đường
đạt đến đích mới. Bộ lập đường chưa chứng minh hai đích này vô nghiệm.

## Kiểm tra ngoại tuyến bản đổi đích và bù lái trước đó

[Báo cáo và mã băm của bản dựng](measurements/pi_steering_20261218.json)
ghi riêng kết quả sau khi sửa. Dùng Qt/OpenGL trên Windows, tiến trình
điều khiển riêng, C1 tổng hợp và bo giả. Mỗi hàng dưới đây là **một lượt**.
Bộ thử vẽ A, kéo và xoay sang B, lập đường, xem cả 2D lẫn 3D rồi bấm
chạy đúng một lần. Bộ chấm so tư thế thật của mô hình với đích B.
Góc đỗ vuông được thay đổi quanh 90° trong phạm vi ±6°.

| Dạng đích B | Lệch trục sau | Lệch hướng |
|---|---:|---:|
| Tiến vào ô | 1,84 cm | 0,35° |
| Lùi vào ô | 1,66 cm | 0,46° |
| Lùi vuông góc trái | 1,57 cm | 0,47° |
| Lùi vuông góc phải | 1,68 cm | 0,03° |
| Song song trái | 2,04 cm | 3,59° |
| Song song phải | 2,06 cm | 2,11° |

Cả sáu lượt đều kết thúc trong ô, không ghi nhận va chạm, tắt lái
và ga 0. Hai phép thử khác kiểm đích B bị chắn và xe khựng khi lùi.
Đích bị chắn không có START. Xe khựng dừng, lập lại và chỉ đi tiếp
sau khi bộ thử duyệt lần hai. Không tính lần phục hồi vào sáu lượt trên.

Bốn đích tự do mới dùng hạt giống 2026123100 đến 2026123103. Cả bốn
đạt, độ lệch lớn nhất 2,23 cm và 3,53°. Cả 12 lệnh cố dùng thông tin
của đường A đều bị từ chối. Đổi đích trên mười bản đồ C1 đã ghi cho
bảy đường mới và ba lần chưa tìm được phương án đủ chỗ hãm. Mười đích
thử trùng vật cản đều bị loại. Phát lại bản đồ chỉ kiểm lập đường.

Bản Windows đạt 1.176 kiểm thử, bỏ qua hai ca thiếu bản ghi. Nhóm
giao diện riêng đạt 103 ca. ARM64 giả lập đạt 96 ca khi cài. Cả hai
nền tảng lập được đường cho mười đích gốc, khác quỹ đạo ở hai lượt
134630 và 135204. Chưa đo trên Pi thật.

## Một lần đỗ xe

1. Pi đọc C1 trong khi xe đứng yên. Một lô mới cần bao phủ ít nhất 5,4 giây.
   Kiểm chuyển động từ C1 bằng lưới 2 cm, lấy vòng đầu làm mốc và dùng
   mô hình đứng yên. Vẫn loại lô nếu độ dời vượt 2 cm hoặc góc vượt 2°.
2. Kéo và xoay xe đích, chọn **Lập đường**. Gốc là tâm trục sau, x hướng trước,
   y hướng trái, góc dương ngược chiều kim đồng hồ. Pi giữ một phiên
   và trả về các chặng tiến, lùi cùng mã đường dùng một lần. Nếu đang
   tính đường A mà nhận đích B, Pi bỏ kết quả A và giữ yêu cầu B.
   Cả việc lập đường và kiểm tra trước khi chạy đều diễn ra ở luồng nền.
   Trong lúc đó Pi vẫn xử lý DỪNG và nhận phản hồi của màn hình. Khi kiểm
   trước khi chạy, chỉ luồng nền nhận dữ liệu từ cổng điều khiển.
3. **Đi bám đường** chỉ áp dụng cho đường đã xem. Pi kiểm dữ liệu C1, IMU, bo
   và phiên kết nối. Vòng bám trên Pi gửi lệnh qua USB theo nhịp của Session.
   SSH chuyển dữ liệu vẽ, lệnh cấp cao và phản hồi cho biết màn hình còn hoạt động.
4. Mất liên lạc, bấm **DỪNG** hoặc Esc làm mất quyền chạy. Lệnh cũ không được
   phát lại. Nếu màn hình mất liên lạc quá 250 ms thì đường chờ duyệt cũng
   mất hiệu lực. Sau STOP, kiểm DISARM ACK và khung trung tính mới hơn ACK.
5. Nếu xe đã lăn nhưng không còn tiến gần đích, hoặc dừng sai vị trí đổi chiều,
   Pi dùng ReplanTicket để giữ nguyên đích. Chỉ lập lại một lần sau khi xe đứng
   yên, bo đã về trung tính và có lô C1 mới cùng phiên. Đường mới chờ người
   dùng bấm đi. Nếu xe còn ở mốc dừng nhưng C1 chưa xác nhận vận tốc 0,
   Pi chờ trong hạn 15 giây tính từ lần cấp quyền lập lại. Sai mốc trên 1 cm
   hoặc 1° sẽ hủy quyền. Không tự khởi hành sau khi mất mạng, báo ngược
   chiều hoặc chưa từng lăn.

## Đổi đích khi trình diễn

**Chọn B → Lập đường → Đi bám đường**. Khi sửa vị trí hoặc góc của xe
đích, màn hình Pi xóa đường A, khóa nút chạy và gửi lệnh thu hồi. Nếu
không lập được đường B thì xe đứng yên. Chỉ chuyển góc nhìn 2D/3D không
đổi đích. Chọn đích mới khi xe đang đứng yên.

| Thao tác | Phản hồi |
|---|---|
| Chọn lại đích trong cùng phiên | Xóa đường cũ ngay. Chờ Pi xác nhận đúng mã thu hồi rồi cấp mã yêu cầu mới |
| Xem đường mới | Màn hình đối chiếu mã SHA-256 của đích, các điểm, chiều đi và vé. Pi gửi lại dữ liệu cho tới khi nhận xác nhận |
| Nhấn chạy | Màn hình kiểm khung mới. Pi đối chiếu lại mã yêu cầu, vé, mã đường và đường hiện hành trước khi giao START |
| Đường bị thay thế hoặc mất liên lạc | Hủy quyền cũ. Không tự chạy khi Wi-Fi trở lại |
| Khựng rồi lập lại đường đến cùng đích | Đường mới có vé riêng và cần bấm chạy lần nữa |

Mã băm gắn thao tác với dữ liệu gửi để vẽ. SSH xác thực thiết bị.
Trên giao diện mặc định điều khiển từ laptop, cả 2D và 3D kiểm phiên,
bản đồ, cấu hình, tư thế xuất phát, đích, phiên bản và đối tượng quỹ đạo
tại lần bấm. Một lần bấm cũ không được chuyển sang đường vừa thay.

### Khi khung cũ đến muộn

Bộ thử [Qt và bo giả](../tests/pi_ui_loopback.py) giữ ba khung phản hồi
trong hàng đợi sau khi A sẵn sàng. Trước khi sửa, lệnh lập B mang mã
phản hồi đã bị Pi thu hồi. Sau một giây, màn hình báo đã dừng dù người
dùng cần biết đích B bị chắn.

Mỗi lần hủy có một mã riêng. Pi chỉ trả mã này khi tác vụ trước đã
kết thúc, vé cũ bị thu hồi và ESP32 xác nhận tắt lái, ga 0. Màn hình
vẫn cho kéo xe đích trong lúc đợi. Gói cũ không được mở nút lập đường.
Sau khi nhấn chạy, khung báo sẵn sàng từ trước lần bấm cũng không thể
mở lại nút chạy. Không phát lại START. Khi kết thúc, màn hình tính vị trí
xe đích theo tư thế cuối đã chốt trong biên bản của đúng yêu cầu.

Luồng lập đường nhường CPU tại điểm kiểm tra ngân sách nếu đã tính
liên tục 8 ms. Thời gian nhường vẫn tính vào ngân sách. Nhờ đó luồng
nhận phản hồi và DỪNG có cơ hội xử lý ngay cả khi tìm nhiều cung.
Hạn 200 ms của mã phản hồi và 250 ms của quyền điều khiển giữ nguyên.

### Đích chưa từng thử

Tên bài và hạt giống chỉ nằm trong bộ thử ngoại tuyến. Pi nhận tọa độ
tương đối và góc, dựng bản đồ từ C1 rồi chọn đường theo hình học, khả
năng lái và khoảng hãm. Nếu hai cung cùng bán kính vướng cản, bộ nối
thử thay đổi tỉ số bán kính, giữ nguyên hướng chạy và tư thế đích. Mỗi
phương án phải qua kiểm tra thân xe, hành lang C1 và bám thử.

Bộ nối hai đoạn thẳng bằng một cung xét cả góc trên 90° tới 115°
khi có chỗ lấy đà và hãm. Bộ kiểm hình học xoay bản đồ, đổi phía và
đổi chiều tại 89,999°, 90°, 90,001°, 103° và 115°. Mỗi phép thử kiểm
điểm cuối, hướng, độ cong, chiều yêu cầu và trường hợp hộp chắn đích.

[Bộ kiểm đổi đích](../tests/pi_retarget_matrix.py) dựng các ô, hộp và
cung mới từ hạt giống. Đầu tiên lập đường A dài 38 cm. Sau khi chọn B,
bộ thử cố dùng mã A, ghép vé A với yêu cầu B và ghép mã băm A với vé B.
Chỉ một lần START hợp lệ được phép tới bo giả. Bộ chấm đọc lại đích từ
nhật ký, kiểm các chặng, sai số cuối của mô hình và phản hồi ga 0.
Khi B bị từ chối, bộ thử gửi lại vé A và kiểm bo vẫn DISARMED.

[Bản ghi C1](../tests/pi_retarget_replay.py) dùng một phép kiểm khác.
Trên mỗi bản đồ, chương trình hủy đường cũ, thử đặt đích lên vật cản
rồi thử một đích mới. Tư thế đích trống chưa đủ chứng minh cả thân xe
có thể đi tới đó. [Xem dữ liệu đối chiếu](measurements/pi_retarget_20261218.json).

### Kết quả đổi từ đường A sang đường B của bản trước

| Kiểm tra | Kết quả |
|---|---:|
| Đỗ vào B sau khi đã lập A, trên mô hình phần mềm | 37/38 |
| Đích trên các cung tự do, gồm cả tiến và lùi | 20/20 |
| Trong đó, đích để riêng tới lần kiểm cuối | 8/8 |
| Lệnh mang dữ liệu cũ bị từ chối | 112/112 |
| Đích đặt trên vật cản của bản ghi C1 bị từ chối | 10/10 |
| Đích mới trên bản ghi C1 lập được đường khi máy rảnh | 7/10 |

Trong 37 lượt hoàn thành, độ lệch lớn nhất của trục sau là 3,38 cm
và góc thân là 4,00°. Một ô song song chồng vùng chưa quét. Bộ thử
gửi lại lệnh A sau khi B bị từ chối. Bo giả vẫn ở trạng thái tắt lái,
ga 0, không có START được chấp nhận. Đây là lần thử không đỗ được.
Các lượt đều dùng cùng bộ điều khiển, cùng kích thước xe và cùng dữ
liệu hiệu chuẩn. Chưa đo độ lặp trên sàn thật.

Kiểm độc lập trên mười bản đồ cũ cho kết quả 6/10 khi máy đang biên
dịch và 7/10 khi máy rảnh. Ở ba đích còn lại, hệ thống chưa tìm được
quỹ đạo đủ khoảng hãm. Việc không tìm được đường trong ngân sách
không chứng minh ô đó vô nghiệm. Không dùng các lượt lập đường này
để tính tỉ lệ đỗ.

### Bàn giao phần mềm

Dùng cùng bản trên laptop và Pi vì lệnh chạy cần mã xác nhận đường.
Giữ ESC tắt khi kiểm kết nối ban đầu. Chọn A rồi lập đường, thay bằng B
và kiểm đường A biến mất trước khi tính B. Nếu B nằm trong vùng chưa
quét, nút chạy phải khóa. Khi B có đường, đổi qua lại 2D và 3D để
đối chiếu đích và chiều đi trước khi thử trên sàn.

## Thành phần biên dịch

Hai phần mở rộng C thực hiện phép tính ga, lái, chấm điểm và nội suy C1.
Cython sinh C++17 cho thuật toán điều khiển, định vị, lập đường và kiểm quỹ đạo.
Các vòng lặp có khai báo kiểu nằm trong bốn tệp `_kernels.pyx`. Chúng xử lý
ước lượng vận tốc và EKF, đạo hàm của phép khớp, tia đi qua lưới, tìm kiếm
chi phí cho Hybrid A* và kiểm vùng thân xe quét qua.

Bản dựng vẫn cần CPython và NumPy. Cython cho phép cả hai phiên dùng chung
mã nguồn cho quyết định chọn chặng, xử lý lỗi, phép tính chuyển ga và bám đường.
Các đối tượng Python trong phần biên dịch vẫn có chi phí. Giao diện và ghi nhật ký
giữ nguyên bằng Python. Trên Pi, thiếu mô-đun biên dịch sẽ dừng trước khi mở USB.

## Dựng và bàn giao

### Gói ngoại tuyến

Dùng gói build/AutoPark-Pi-arm64.zip cho Raspberry Pi 4 chạy Linux ARM64,
CPython 3.13, glibc từ 2.31 và venv. Gói có 27 mô-đun cùng các thư viện
chạy và kiểm thử. Chỉ cần Wi-Fi nội bộ giữa laptop và Pi. Trình cài kiểm
mã băm và từ chối gói đã cũ so với mã nguồn hiện tại.

~~~text
python tools/install_pi.py --host 192.168.1.77 --offline --field-only
~~~

Cờ `--field-only` chỉ dùng các bản ghi xe thật. Thêm `--stage-only`
để kiểm trong một thư mục riêng mà không đổi bản đang giữ cổng USB.

Có thể dựng lại gói từ Linux bằng tools/pi_arm64.py, với Cython 3.2.9,
ziglang 0.13.0 và bộ header CPython 3.13 ARM64. Thư mục vendor chứa
các thư viện ARM64 đã giải nén, giữ giấy phép đi kèm. Danh sách phiên bản
nằm trong arm64.json của gói. Sao chép bộ header và thư viện đúng kiến trúc
trước khi dựng.

~~~text
python tools/pi_arm64.py --headers /path/to/include/python3.13 --vendor /path/to/vendor
~~~

### Dựng trực tiếp trên Pi

Với phiên bản Python khác từ 3.11, dùng bản nguồn. Cách này cần trình
biên dịch C/C++17, Python headers, venv và Internet để lấy thư viện.

```text
python tools/pi_build.py --bundle build/AutoPark-Pi.zip
python tools/install_pi.py --host 192.168.1.77
```

Trình cài dùng khóa SSH đã tin cậy, tài khoản xe. Mỗi lần dựng tạo thư mục mới
ở ~/autopark-pi/releases. Chỉ cập nhật liên kết current sau khi kiểm mô-đun
và kiểm ngoại tuyến thành công. Không mở USB khi cài. Bản cũ và các nhật ký
trong app/runs/thu_xe của từng phiên bản được giữ lại.

Chỉ mở khi đã cài thành công và đã ngắt phiên AutoPark cũ đang chiếm cổng.
Giữ ESC tắt trong lần kiểm kết nối đầu tiên. Dùng địa chỉ hiện tại của Pi.
Khóa hiệu chuẩn còn phụ thuộc địa chỉ, cấu hình xe và firmware.

```text
python run_app.py --pi-fsd --host 192.168.1.77
```

Chế độ này dùng cửa sổ FSD riêng. Có thể đổi góc nhìn mà không lập đường lại.
Không mở cùng lúc với Lái tay hoặc trình xem camera có C1. Để quay lại chế độ
laptop, kết thúc phiên trên Pi, chờ trả cổng rồi chạy AutoPark theo cách cũ.

## Đối chứng

- [Bảng số liệu](measurements/pi_core_20261218.json) gồm 95 lượt cũ, 8.044
  mẫu định vị, 99 tệp quét và 10 đường được lập lại từ đích đã ghi.
  Trên Windows, trung vị cập nhật lưới một vòng giảm từ 3,67 xuống 0,69 ms.
  Mẫu tốc độ và hợp nhất IMU giảm từ 103,1 xuống 69,1 µs.
  So sánh từng phép tính khi bật và tắt các hàm có khai báo kiểu trong cùng
  bản dựng. Số liệu không đại diện cho độ trễ cả vòng điều khiển trên Pi.
- Trên ARM64 giả lập, lượt lùi ngắn ban đầu chọn đường 97,82 cm gồm lùi
  và tiến chỉnh do hết thời gian xét cung lùi. Sau khi sửa, đường lùi
  50,84 cm được kiểm xong trong thời hạn chung. Trước khi kiểm từng bước,
  bộ kiểm xét hộp bao các tư thế có tính cả độ võng và khoảng hở yêu cầu.
  Chỉ bỏ phép tính hình học chi tiết khi cả nhóm chắc chắn trống. Phần gần
  vật cản giữ phép kiểm vùng quét thân xe giữa từng cặp tư thế liên tiếp.
- Bộ kiểm dùng bo giả thử chuyển sang DỪNG khi phiên Wi-Fi mất hiệu lực.
  Các bài kiểm màn hình chạy cục bộ, gồm đổi góc nhìn, thay đường và phản hồi tới muộn.
- Khi có xe, cần đo thời gian giữa lệnh thực gửi, tuổi C1, trạng thái bo,
  sai số cuối và số lần dừng trên cùng một bản. Ưu tiên lùi trái và phải 90°,
  tiến vào ô, đỗ song song và đổi chiều. Mục tiêu cuối là 5 cm và 5°,
  trước đổi chiều là 3 cm và 5°. Không gộp các lượt rời thành một lần đạt.

## Đối chứng luồng Pi trước khi bổ sung kiểm tra đổi đích

[Bộ thử](../tests/pi_runtime_bench.py) chạy bản biên dịch trên Windows, qua
PiConsole, PiParking, giao thức bo 1.13 và bộ mô phỏng cơ học. C1 tổng hợp
quét 10 vòng mỗi giây. Phản hồi của giao diện trễ 20 ms và có một lần chậm
thêm 90 ms. Dùng hệ số lái trái và phải của xe, không nạp bảng ga mô phỏng.
Độ trễ servo và lực cản là giả định. Đây là phép kiểm phần mềm trước khi
mở USB trên Pi thật.

Mỗi tình huống chạy ba lượt độc lập với cùng bố trí và hạt giống nhiễu.
Hai cột sai số lấy giá trị lớn nhất riêng cho từng đại lượng, so với tư thế
của mô hình khi dừng. [Kết quả từng lượt](measurements/pi_arm64_20261218.json)
ghi cả trạng thái dừng, số lần cập nhật IMU và khoảng cách thời gian giữa lệnh.

| Thao tác | Đạt | Vị trí | Hướng |
|---|---:|---:|---:|
| Tiến vào ô | 3/3 | 1,70 cm | 0,00° |
| Lùi vào ô | 3/3 | 1,77 cm | 0,00° |
| Lùi trái 90° | 3/3 | 1,81 cm | 0,55° |
| Lùi phải 90° | 3/3 | 1,90 cm | 0,22° |
| Song song bên trái | 3/3 | 2,14 cm | 3,87° |
| Song song bên phải | 3/3 | 2,08 cm | 2,25° |

### Bù góc lái khi vào cung lùi

Khi thử bằng bo giả, ở lần đổi chiều thứ hai của bài lùi trái, sai số
hướng thay đổi từ 2,002° xuống 1,995°. Lệnh lái giảm từ 13,17° về
9,56° dù xe đứng yên. Chênh lệch lớn hơn mức cho phép 3° giữa góc
đặt và phản hồi của bo khiến hỗ trợ khởi hành ngắt ở 62%.

Bộ bám dùng cùng trọng số hiệu chỉnh từ lúc đặt lái đến khi lăn.
Gần đường, phần bẻ thêm tăng dần theo tốc độ và sai lệch. Sai số
để kiểm dừng, giới hạn ga và phản hồi từ bo giữ nguyên. Tám phép thử
qua lại ngưỡng 2° và 1 cm kiểm cả hai bên, với hai loại cung lùi.
Trên bản trung gian, giảm phần chỉnh góc cả lúc đã lăn làm chín ca
kiểm tải nặng bị dừng. Bản cuối chỉ thay đổi lúc đặt lái và khởi hành,
giữ cách sửa sai khi đã lăn ngoài cung đều. Cần đối chứng trên xe để
xác định mức ảnh hưởng của lỗi này trên sàn.

### Khi xe bị khựng

Bộ thử tạo tình huống khựng ở đường thẳng, giữa cung hoặc sau khi đổi
chiều. C1 phải xác nhận đã lăn rồi đứng yên. Khi có ít nhất ba vòng
mới bao phủ 0,2 giây và cùng vị trí trong 5 mm, 1°, bộ điều khiển có thể
dừng sớm. Nếu chỉ còn số đo vận tốc mà thiếu tư thế gốc, hạn không tiến
gần đích vẫn là một giây. Quá tốc và ngược chiều được kiểm trước.

Sau khi dừng, bộ thử đợi đường mới, kiểm ga 0, chờ ít nhất 0,6 giây và
đóng vai người dùng duyệt mã đường mới. **Mỗi ca phục hồi có hai lần
START riêng**. Không tính vào 18 lượt đỗ liên tục ở bảng trên.

| Phép thử | Đợt chạy cùng tác vụ dựng và kiểm | Đợt lặp sau biên dịch |
|---|---:|---:|
| Khựng một lần, lập lại đường và vào ô | 5/8 | 8/8 |
| Khựng lần hai, dừng và không lập vòng lặp | 2/2 | 2/2 |
| Mất phản hồi màn hình, dừng và tắt lái | 1/1 | 1/1 |

Ở đợt đầu, hai bài vuông góc gặp mẫu C1 quá tuổi bù khi lùi và một
bài song song bị hủy đường lúc chờ. Cả ba đều về ga 0. Đợt lặp giữ
nguyên hạt giống mô phỏng. Sai số lớn nhất trong tám ca phục hồi thành
công của đợt lặp là 2,41 cm và 3,64°. Kết quả phụ thuộc lịch chạy các
luồng trên máy. Cần đo lại trên Pi vật lý.

Nếu tuổi mẫu C1 trên Pi vượt 120 ms giữa lúc tính bù, chỉ khi đã
xác nhận vòng C1 mới, cùng chiều, còn hạn lệnh và hành lang thông
thoáng thì bộ điều khiển mới được bỏ lệnh và quan sát lại ngay. Không
gia hạn gói cũ. Khi gói giữ bù sắp hết hạn và đã có tư thế mới, vòng
điều khiển được lấy mẫu sớm. Nếu thiếu xác nhận thì xe dừng.

### Kiểm tra độ dao động khi đứng yên

Trong cảnh tổng hợp có nhiều tia tường ngang, cách bỏ phiếu chung
bỏ sót trục dọc. Bản sửa dùng thêm trọng số theo hướng tia cho từng
trục khi tất cả các vòng đều có bằng chứng cùng dấu. Vẫn yêu cầu số ô
chạm giảm ít nhất 10% và chỉ dịch lưới định vị, giữ nguyên lưới vật cản.
Trên bốn vị trí đứng yên, 46 vòng mỗi vị trí, khoảng dao động dọc lớn
nhất giảm từ 16,15 mm xuống 1,81 mm. Trên 99 bản ghi cũ, lựa chọn lưới
không đổi. Cải thiện đo trên cảnh tổng hợp cần được kiểm lại trên xe.

### Vì sao xe vào được ô song song

Nếu đoạn lùi ngắn thiếu chỗ hãm, bộ lập đường tính ngược từ đích qua
cung tiến chỉnh. Từ đó xe có đoạn trả lái dài hơn trước điểm đổi chiều.
Mỗi phương án đều phải qua kiểm thân xe, vùng dự phòng C1 và bám thử.
Ở chặng tiến cuối, trần bù góc phụ thuộc đà thực và quãng còn lại tới
điểm dừng. Ga và khoảng hãm giữ giới hạn cũ. Khi lập lại đường một chiều,
hai cung nhẹ có thể nối chính xác phần lệch nhỏ sau khi đổi gốc C1.
Nếu xe đã xoay thân, bộ lập đường thử thêm các đoạn lấy đà ngắn.
Nếu một góc đích ở sát vùng chưa quét, điểm cuối dự kiến được lệch
không quá 1 cm và không quá một phần năm dung sai vị trí. Vẫn yêu
cầu khoảng hở 3 cm trên phương án này. Hướng đích giữ nguyên. Sai số
cuối vẫn tính từ tư thế gốc mà người dùng đã chọn.

## Đối chứng trước đó trên phiên FSD có bảng ga mô phỏng

Dùng cùng khung đo từ mô hình xe, đặt đích bằng thao tác của FSD.
Mỗi ô trong bảng ghi độ lệch tâm trục sau và độ lệch hướng cuối của một lượt.
C1, lực cản, độ trễ lái và bo nhận lệnh đều được mô phỏng. [Số liệu và mã băm của gói kiểm](measurements/pi_arm64_20261218.json).

| Bài | Tải thường | Tải nặng |
|---|---:|---:|
| Tiến vào ô | 1,16 cm · 0° | 1,13 cm · 0° |
| Lùi vào ô | 2,55 cm · 0° | 2,58 cm · 0° |
| Đỗ song song | 1,96 cm · 1,76° | 1,85 cm · 3,25° |
| Lùi trái 90° | 1,89 cm · 0,20° | 1,84 cm · 2,26° |
| Lùi phải 90° | 1,82 cm · 0,22° | 1,92 cm · 2,14° |

Trước sửa, ở tải nặng xe dừng khi bắt đầu lùi trái do bộ lọc còn báo
đứng yên và bộ điều khiển chưa giữ mốc vị trí để tính độ dời. Ở bài song
song, một ứng viên không đủ khoảng hãm khiến bộ lập đường bỏ các phương án
còn lại của cùng kiểu đỗ. Khi đã chọn được đường khác, góc đặt chuyển từ
21,6° xuống 15,1° chỉ một nhịp sau khi phát ga và làm mất hỗ trợ khởi hành.
Bản hiện tại giữ mốc C1 gốc, đồng bộ góc đặt khi khởi hành và kiểm thêm
phương án có đoạn trả thẳng dài hơn. Vẫn yêu cầu người dùng xác nhận đường
mới khi xe đã dừng để lập lại.

## Đối chứng bản dựng trước khi sửa đồng bộ đổi đích

Cả Windows và ARM64 giả lập đều lập được đường cho 10 đích từ bộ ghi.
Tám trường hợp có cùng chiều dài trong sai số 0,001 mm. Với các lượt
134630 và 135204, hai nền tảng chọn đường khác nhau. Các nấc tìm
kiếm có giới hạn thời gian có thể chọn các nghiệm khác nhau. Cả hai đều
phải kiểm quỹ đạo. Cần chạy trên Pi để đo độ trễ, tải và sai số thực.

Khi phát lại ở máy khác, giữ từng cặp .npz và .json cùng thư mục.
Tệp JSON lưu các mốc ghép nhiều góc C1. Lệnh đối chiếu trên laptop
dùng bản dựng riêng đã qua kiểm tra.

~~~text
python tools/replay_pi_trials.py --core build/pi-core --trials runs/thu_xe --maps runs/lidar_pi/fsd --day 20261218 --out build/doi-chieu.json
~~~

Bộ kiểm mở rộng trên Windows đạt 1.136 ca. Hai ca không có các bản ghi
C1 p07, live_headless và k01 nên bị bỏ qua. Mười lượt có hai hộp ở bảng trên
được chạy riêng. Bộ kiểm cài đặt trên ARM64 giả lập đạt 66 ca.
