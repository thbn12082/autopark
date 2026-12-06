# Vận hành

## Phân biệt bản hiện có và phương án Raspberry Pi

Các thao tác giao diện bên dưới mô tả bản hiện có: người dùng chọn đích gần và xác nhận chạy. Phương án chốt ngày 13/11/2026 đặt AI/chọn chỗ/tính đường trên laptop, bộ thu cảm biến/định vị/bám đường trên Pi và điều khiển ga/lái trên ESP32. Kết nối laptop–Pi dùng Wi-Fi nội bộ. Phần phân tán và tự chọn chỗ đỗ chưa được triển khai trong đợt cập nhật tài liệu này.

Khi triển khai phương án mới, một lượt sẽ gồm: lấy dữ liệu mới → laptop đề xuất chỗ và tính đường → kiểm khả năng bám → người dùng xác nhận → Pi kiểm lại điều kiện → xe thực hiện và báo trạng thái → xác nhận đứng yên. Nếu có vật cản nguy hiểm hoặc dữ liệu quá cũ, Pi yêu cầu dừng tại xe. Sau khi xác nhận xe đứng yên, laptop có thể tính lại đường; xe chỉ chạy lượt mới khi người dùng xác nhận. ESP32 xử lý hết hạn lệnh nếu Pi mất hoạt động.

Xem [luồng tính đường đầy đủ](LUONG_TINH_DUONG.md) và [luồng gặp vật cản](LUONG_VAT_CAN.md). Đây là mô tả hành vi cần xây dựng, không phải các nút/chế độ mới đã có trong ứng dụng.

## Bản hiện có

Mỗi lượt thực hiện một chuyển động gần. Trước khi bắt đầu, xe cần đứng yên, biết đúng vị trí và có khu vực thao tác xác định.

## Trình tự thao tác

1. Chọn tình huống, kiểm vị trí xe và vật cản.
2. Đặt vị trí và hướng đích gần.
3. Tính thao tác; sửa đầu bài nếu bị từ chối.
4. Xem trước nếu muốn kiểm đường và vùng quét.
5. Xác nhận thực hiện; yêu cầu dừng khi cần.
6. Đợi xe đứng yên rồi chọn đích tiếp.

![Luồng của một lượt thao tác gần](images/luong-do-xe.svg)

*Xem trước là mô phỏng, chưa làm xe thật chuyển động. Yêu cầu dừng bắt đầu quá trình phanh và chờ phản hồi xác nhận đứng yên.*

![Mô phỏng xe đã lùi vào khe](images/giao-dien-lui-vao-khe.png)

*Lần mô phỏng trong ảnh đã dừng tại đích; đường lập dài 40 cm, sai số vị trí cuối khoảng 0,9 cm.*

## Các chế độ

| Chế độ | Ý nghĩa |
|---|---|
| Mô phỏng | Xe và phản hồi được tạo trên máy tính |
| Điều khiển qua bo | Phần mềm gửi yêu cầu chuyển động và nhận số đo từ liên kết điều khiển |
| Quan sát | Người lái điều khiển; phần mềm chỉ tính toán và ghi nhận |

Nhánh sử dụng xe thật còn thiếu điều kiện phản hồi và đo đạc. Thay xe, đích hoặc vật cản làm phương án cũ không còn đủ điều kiện để tiếp tục dùng.

## Đọc kết quả đánh giá

Bộ thử chạy nhiều tình huống hoặc một tình huống riêng. Báo cáo giữ đầu bài, cấu hình và mọi kết quả, kể cả lượt không đạt.

| Kết quả | Cách hiểu |
|---|---|
| Hoàn thành | Xe đến đích trong sai số cho phép và đứng yên |
| Từ chối đúng | Đầu bài vi phạm điều kiện, xe chưa được phép chuyển động |
| Dừng đúng | Xe dừng theo đúng yêu cầu hoặc nguyên nhân lỗi và trong giới hạn đã đặt |
| Không đạt | Kết quả thực tế không đáp ứng kỳ vọng của tình huống |
| Chưa có số đo | Thiếu thông tin hoặc đại lượng không áp dụng; không được hiểu là bằng không |

Không gộp dừng và từ chối thành đến đích thành công. Thời gian chuyển động trong mô phỏng khác thời gian máy tính dùng để tính toán.

## Lưu và phát lại

Bản ghi giữ vị trí, hướng, tốc độ, góc lái và sự kiện. Khi lưu thất bại, bản cũ được giữ; nơi lưu chỉ đổi sau khi ghi thành công.

Phát lại đối chiếu đường và sự kiện đã ghi, kể cả một lượt thất bại. Tìm đường lại từ đầu bài cũ là phép thử mới, có thể cho kết quả khác.

Bản ghi camera và LiDAR được phát lại riêng; cần giữ đúng cấu hình và mốc thời gian. Dữ liệu xuất hiện trở lại sau lỗi không tự cho phép xe chạy tiếp.

## Bản đồ LiDAR xem thử và theo dõi tương đối (không bật lái)

1. Nếu đã bấm Kết nối tại tab **Kết nối xe**, mở **Bản đồ LiDAR** sẽ tự lấy luồng C1 hiện có và hiện scan trực tiếp khi chưa có bản đồ; không cần bấm kết nối lại. Khi chỉ làm map độc lập, có thể nhập IP và kết nối riêng ở trang này. Scan trực tiếp chưa phải bản đồ.
2. Giữ xe đứng yên, bấm ghi vị trí 15 giây. Trang đếm ngược, tự lưu và thêm tệp vào danh sách khi đủ dữ liệu; bản ghi hủy hoặc ngắt trước khi đủ điều kiện không tự thêm. Tệp chưa đạt vẫn lưu trong `runs/lidar_pi/partial/`; không nằm trong danh sách tự động. Di chuyển bằng tay tới vị trí tiếp theo, giữ vùng quét chồng lấp, ghi 3–4 vị trí.
3. Dựng bản đồ xem thử với mặc định 4 cm; 30% vòng cuối mỗi chỗ đặt được giữ lại để kiểm độ lặp lại, không tham gia dựng. Kết quả không thay thế đối chiếu thước/góc gá.
4. Khi kiểm đạt, đặt C1 tại chỗ đầu tiên và bắt đầu theo dõi trực tiếp. Trang chỉ nghe cùng luồng đang có, ẩn vị trí khi mất khớp/quá hạn, xác nhận sau 3 vòng. Không đổi luồng để tiếp tục tracking tự động, chỉ di chuyển xe bằng tay.
5. Phần nâng cao: chọn tệp `.npz` đã có, mở lại bản đồ đã lưu, đổi độ phân giải 2/4/5 cm hoặc replay. Nếu file phát lại là file dựng map (kể cả bản sao cùng hash), chỉ dùng vòng giữ lại. Báo cáo `trajectory.csv`, `trajectory.png`, `replay_report.json` giữ cả lần không khớp, không nối vệt qua mất dữ liệu.

Lưu bản đồ, thống kê ô và báo cáo kiểm tra trong `runs/lidar_maps/preview_*`. Mở bằng dòng lệnh: `python -m autopark.application.lidar_mapping --recording <A.npz> --recording <B.npz>`. Phát lại: `python -m autopark.application.lidar_mapping --map <preview_dir> --replay <C.npz>`. Không tạo mốc sa bàn giả; `session_ready=false` nên không nạp được làm nguồn tư thế của lượt đỗ thật. Kiểm hồi quy ngoại tuyến 05/12 dùng 150 vòng từ bản ghi C1 thật ngày 02/12 để thử luồng ghi mới (không mở phần cứng): ghi đủ, dựng thành công, 8/8 vòng giữ lại khớp; kết quả ở `runs/lidar_wizard_final_replay_20261205_112155/`.

## Lái xe thật từ trang Đỗ xe qua Wi-Fi

Thêm ngày 30/11/2026, theo quyết định cho laptop lái qua Wi-Fi. **Chưa thử trên xe.**

```
laptop: bộ bám 50 Hz ── Wi-Fi ── Pi: cầu SSH ── USB ── ESP32 ── ESC, servo
Pi: C1 ── luồng Quan sát Pi ── Wi-Fi ── laptop: ngăn LiDAR (nguồn "pi") ── định vị trên bản đồ
```

Cách chạy:

1. **Luồng lịch sử dùng riêng VehicleLink (trước đồng bộ 06/12):** lưu IP của Pi rồi ngắt kết nối. Trong app shell hiện tại, Đỗ xe dùng trạng thái/telemetry chung để kiểm bo; real START bị khóa cho tới khi nghiệm thu cơ chế chuyển quyền điều khiển độc quyền, không mở cổng ESP32 thứ hai. Mô phỏng vẫn hoạt động.
2. Giữ trang **Quan sát Pi** đang nhận dữ liệu. LiDAR trên xe chỉ mở được qua luồng của trang này.
3. Ở trang **Đỗ xe**, làm theo thứ tự:
   - Ở ngăn LiDAR, gõ `pi` vào ô cổng rồi bấm **Kết nối**.
   - Nạp bản đồ LiDAR của sa bàn.
   - Chọn nguồn tư thế **LiDAR thật**.
   - Ở ô **Bo điều khiển**, chọn **Xe thật qua Pi (IP) — Wi-Fi**.
4. Bấm **Bắt đầu**. App mở SSH, nên phải gõ mật khẩu Pi ở cửa sổ dòng lệnh đã mở app.

Ngưỡng cho Wi-Fi (`LinkParams.for_pi`, ĐỀ XUẤT – CHỜ ĐO):

- telemetry cũ quá 0,30 s thì dừng;
- mỗi lệnh có hạn 0,25 s;
- tuổi tư thế tối đa bằng mức của cấu hình cộng 0,10 s.

Vòng quét C1 mang đồng hồ Pi, được đổi sang đồng hồ laptop (`lidar/pi_source.py`). Nhờ vậy tuổi tư thế tính cả trễ Wi-Fi.

Bo thật vẫn bị từ chối (START_POSE_UNVERIFIED) tới khi đủ các điều kiện sau. Đây là chốt an toàn, không nới:

- đo hướng gá C1;
- làm p04, DV-2, DV-1 và ghi bằng chứng vào `configs/dinh_vi_lidar_v0.json`;
- telemetry có tốc độ từ nguồn đo đã chọn, gá và hiệu chuẩn đạt;
- telemetry có góc lái: firmware báo góc suy từ xung servo, `AP_STEER_FROM_SERVO=1`.

Trong mô phỏng (`tests/test_drive_over_wifi.py`):

- Phiên đỗ "cửa hẹp" xong trọn vẹn qua liên kết có trễ 15 ms, rung trễ 0–40 ms và nghẽn 120 ms. Với ngưỡng USB, cùng liên kết đó làm xe dừng vì telemetry cũ.
- Mất Wi-Fi giữa chừng thì bo tự dừng trong vòng 0,75 s, và phiên không bao giờ tự chạy lại.

### Kết nối chung và giám sát cảm biến ESP32 (06/12/2026)

Bấm **Kết nối** ở tab Kết nối xe một lần (chỉ HELLO/PING, không ARM). Cảm biến ESP32 tự nhận telemetry chung, không mở cổng riêng hay bắt đầu đo lần hai; Quan sát Pi dùng đúng IP, BEV/FSD và Bản đồ LiDAR dùng luồng chung. **Lái tay** chỉ bật quyền điều khiển khi bấm Bật lái riêng. Ngắt kết nối chung sẽ ngắt luồng được tạo bởi yêu cầu đó và ẩn số đo cũ. Nếu chưa có kết nối chung, phép đo riêng hoặc bản đồ chỉ đọc vẫn có thể mở bằng thao tác riêng; khi chuyển sang kết nối chung, app tự chờ phiên riêng thuộc mình nhả cổng. Không tắt phiên ngoài app. Thống kê 120 giây và tuổi dữ liệu vẫn là thời điểm nhận trên laptop, không phải độ trễ đầu cuối đã hiệu chuẩn.

Giao diện mới phân biệt **cấu hình dự án** (TCRT5000 A/B GPIO41/42 đang chờ lắp) với **firmware/nguồn tốc độ đang đọc qua HELLO**. MT6701 cũ hiện riêng, không lấy số của nó cho encoder quang. Bốn VL53L1X và BNO085 đã được người lắp báo gá; số đo lịch sử 05/12 không được hiện như số live. Cột gá, bằng chứng đo và hiệu chuẩn độc lập: `configs/sensor_readiness.json` vẫn giữ mọi `ready=false`; riêng cảm biến giữa đuôi 263–269 mm ở mục tiêu người lắp báo 200 mm chưa kiểm được mốc chuẩn. `preflight` và START thật vẫn từ chối khi còn mục chưa đạt. Mô phỏng không dùng hồ sơ phần cứng. Kết nối hay đọc dữ liệu không tự cho phép lái.

Mã nguồn firmware 1.1 bổ sung health ToF độc lập với khoảng cách (khung wire v1 giữ nguyên): kiểm giao tiếp và kết quả mới, không coi ngoài tầm là mất kết nối, cũng không coi ngoài tầm là trống. `preflight` và START xe thật từ chối firmware 1.0 chưa hỗ trợ health; mất health sau START hợp lệ sẽ yêu cầu dừng và giữ chốt, hồi phục không tự ARM lại. Firmware bo thật được ghi nhận gần nhất là bản thử GPIO21/2 + retry 1.0 chỉ đo; 1.1 đã tích hợp mapping/retry và 1.2 optical đúng GPIO41/42 đã build nhưng chưa nạp/đo thực tế. Chỉ hiển thị phiên bản thực tế khi có HELLO_ACK; không suy từ cấu hình dự án.

### Kiểm tra đồng thời camera, C1 và ESP32 không bật lái

Chạy `python -m autopark.application.system_soak --pi <IP Pi> --giay 120 --ghi-lidar --out runs/soak_<ngay>`. Probe chỉ đọc nguồn/ID USB/thiết bị đang bận; nếu có phiên đang mở camera/C1/ESP32 thì từ chối, không tắt phiên đó. Tool tự mở hai luồng chỉ đọc, đo packet đã giải mã của bốn camera + C1 và bản ghi telemetry cùng khoảng thời gian, không ghi ảnh. Tùy chọn `--ghi-lidar` lưu `.npz` C1 (chưa xác minh xe đứng yên bằng tham chiếu độc lập). `system_soak.json` có số mẫu/Hz, sequence gap (có thể do Pi thay mẫu, không phải mất gói TCP), gián đoạn, nguồn trước/sau và tỷ lệ cảm biến có số hoặc health; tiêu chí quan sát không phải tiêu chí cho phép lái.

Ngày 02/12 đã đo đủ 119,89 s chồng lấp trên Pi thật, 4 × ~23,8 fps, C1 10,02 Hz, ESP32 20 Hz không mất/khung lỗi, Pi 14/14 `0x0`. Tool tái lập lượt 20 s cũng đạt quan sát. Bo vẫn ở bản chỉ đo 1.0; không thay dây, không ARM hay lưu ảnh.

### Trước khi chạy: một lệnh kiểm tất cả

```powershell
.\.venv\Scripts\python.exe -X utf8 -m autopark.application.preflight --pi <IP Pi> --ban-do runs\lidar_maps\<ngay>_<ten>
```

Xe phải đứng yên. Công cụ không ARM, chỉ HELLO và PING (`autopark/application/preflight.py`), rồi in bảng **ĐẠT / CHƯA / CẢNH BÁO** cho các nhóm:

- **Bo:** liên lạc, trạng thái, khoảng hở telemetry qua Wi-Fi, giới hạn bo so với `vehicle_measured.json`.
- **Cảm biến:** MT6701 (kèm chế độ chỉ đo hay vòng kín), góc lái, BNO085, từng VL53L1X.
- **Định vị:** các chốt của `dinh_vi_lidar_v0.json`, bản đồ sa bàn.

Mã thoát 0 khi không còn mục CHƯA. Thử công cụ mà không cần xe: thêm `--mo-phong` thay cho `--pi`.

### Lớp an toàn thêm trong lúc chạy

Các lớp này thêm ngày 30/11/2026, chưa thử trên xe.

- **Chốt VL53L1X** (`safety/tof_guard.py`):
  - Xe đang tiến mà cảm biến trước thấy vật gần hơn quãng còn lại của đoạn (hoặc quãng phanh, lấy số lớn hơn) cộng 3 cm thì dừng với mã TOF_OBSTACLE. Khi lùi thì xét cảm biến sau.
  - Xe dừng đúng kế hoạch trước tường cuối ô thì không bị dừng nhầm.
  - Số đo không hợp lệ (ngoài tầm) không làm dừng.
  - **Hai góc đuôi (03/12/2026):** cảm biến #3, #4 dời từ hai hông ra hai góc đuôi, chéo 35° ra ngoài ([`configs/tof_mounts_v1.json`](../configs/tof_mounts_v1.json), vị trí còn là giả định, đo lại sau khi gá). Khi lùi, điểm đo được rải trên cả chùm 27°; nếu điểm nào nằm trong vùng thân xe sắp quét qua (theo góc lái lệnh và góc lái đo, quãng phanh cộng 10 cm, thân xe nới 1 cm hai bên) thì dừng với TOF_OBSTACLE. Lùi thẳng cạnh thành ô không bị dừng; lùi đánh lái về phía vật thì dừng. Khi tiến, hai góc đuôi không được xét.
  - Giới hạn của kiểu gá này: hai góc đầu xe không có laser; dải ngay sau góc đuôi (giữa chùm của cảm biến giữa đuôi và mép thân xe, gần hơn khoảng 30 cm) không cảm biến laser nào thấy khi lùi thẳng, chỉ LiDAR (vật từ 16 cm).
  - Hình bố trí: [docs/images/bo-tri-cam-bien-goc-duoi.png](images/bo-tri-cam-bien-goc-duoi.png) (vẽ bằng `docs/hardware/ve_bo_tri_cam_bien.py`).
  - Tệp gá nạp lúc START (`LinkParams.tof_layout_path`, mặc định `tof_mounts_v1.json`); lỗi tệp thì từ chối START.
  - **Sửa 04/12/2026 theo mô phỏng so sánh kiểu gá** (`python -m autopark.evaluation.tof_layout_bench`):
    - Cảm biến giữa mũi, giữa đuôi cũng xét theo vùng thân xe quét (tới hết quãng còn lại của đoạn), không còn coi như xe đi thẳng. Quy tắc cũ làm xe dừng nhầm vì thành sa bàn ở 3/4 kịch bản mô phỏng: lúc cua, bức tường xe sắp rẽ tránh vẫn lọt chùm cảm biến giữa mũi.
    - **Lọc theo bản đồ:** mỗi nhịp tính khoảng cách mỗi cảm biến sẽ đo nếu chỉ có thành và vật của sa bàn đang mở (`tof_guard.expected_ranges`). Số đo không ngắn hơn mong đợi quá 3 cm là thành đã biết (bộ lập đường đã tránh) nên bỏ qua; chỉ vật mới làm dừng. Sa bàn trong phần mềm phải khớp sa bàn thật, sai lệch định vị phải dưới khoảng 3 cm.
    - Kết quả so sánh (04/12/2026, 4 kịch bản × 150 vật thấp 3–8 cm, 0,1 m/s, xe bám đúng quỹ đạo, cảm biến không nhiễu):

      | Cấu hình | Dừng nhầm vì thành (lượt không vật) | Chặn kịp vật trên đường | Dừng nhầm vì vật cách đường ≥ 3 cm |
      |---|---|---|---|
      | Gá cũ (trước, sau, 2 hông), quy tắc cũ | 3/4 | 204/244 xe tới được (126/370 bị thành chặn trước) | 40/122 (33%) |
      | Gá 2 góc đuôi, vùng quét + lọc bản đồ (đang dùng) | 0/4 | 209/370 (56%) | 15/171 (9%) |
      | Như trên, chùm thu còn 15° | 0/4 | 182/370 (49%) | 7/171 (4%) |
      | 6 cảm biến (thêm 2 góc đầu), vùng quét + lọc bản đồ | 0/4 | 301/370 (81%) | 18/171 (11%) |

      Chỗ yếu của kiểu gá đang dùng: vật chạm góc đầu xe (72/185 chặn kịp; 6 cảm biến: 160/185) và vật chạm hông khi xe cua (1/35, không cảm biến nào nhìn ngang). Hai góc đuôi: 32/41. Quy tắc cũ chặn được nhiều vật hơn trong số vật xe tới được, nhưng vì dừng nhầm vì thành ở 3/4 kịch bản nên gần như không đỗ xong được.
  - Tắt bằng `LinkParams(tof_guard=False)`.
- **Con quay BNO085 trong dự đoán tư thế:** dời tư thế LiDAR tới hiện tại theo tốc độ quay đo được, thay cho góc đặt của servo (`LinkParams.predict_with_gyro`).
- **Đối chiếu hướng xe giữa IMU và LiDAR** (`safety/imu_check.py`): lệch quá max(6°, 25 %) trong 0,5–3 s thì ghi IMU_POSE_DISAGREE vào `events.csv`. Hiện **chỉ cảnh báo**: chỉnh ngưỡng trên xe rồi mới cho dừng.
- **`telemetry.csv` ghi thêm ToF và IMU,** để phát lại tái hiện được các quyết định trên. Log cũ thiếu các cột này vẫn đọc được.
