# Đánh giá tìm đường AutoPark — 08/12/2026

**Cập nhật sau đợt đánh giá:** lỗi duyệt Reeds–Shepp ở mục 2 và chi phí geometry/cache ở mục 3 đã được sửa, kiểm lại trong [đợt FSD](FSD_BETA.md). Các ca tái hiện và số đo bên dưới giữ trạng thái trước sửa để truy nguyên. Các mục ToF guard, chốt sai số tại cusp và bộ chấm độc lập vẫn còn mở; không xem kết quả mô phỏng là nghiệm thu xe thật.

**Kết luận: lựa chọn họ thuật toán đang phù hợp, nhưng bản triển khai và bằng chứng kiểm chứng còn điểm phải sửa. Giữ Hybrid A*/lattice có tiến–lùi + Reeds–Shepp; ưu tiên sửa lỗi và tối ưu bản đồ trước khi thay bộ lập đường.** Chưa có bằng chứng đủ để xác nhận tự đỗ thật ổn định.

Đánh giá gồm ba agent độc lập về lõi tìm kiếm, bám đường/xe thật và kiểm chứng; agent chính chạy lại kiểm thử và tái hiện các phát hiện. Agent lõi bị ngắt kết nối dịch vụ ở lượt đầu, sau đó tiếp tục đúng phiên và hoàn tất. Chỉ đọc nguồn và chạy tính toán/mô phỏng; không nạp firmware, không kết nối phần cứng, không gửi lệnh chạy. Các lỗi dưới đây chưa được sửa trong đợt đánh giá này.

## Thuật toán thực sự đang chạy

Luồng [plan_maneuver](../autopark/planning/maneuver_planner.py) gọi [portfolio](../autopark/planning/portfolio.py#L92):

1. Nối Reeds–Shepp trực tiếp, một chiều, khi đích cách ít nhất 0,70 m.
2. Lattice/Hybrid A* có các nhịp tiến–lùi gộp, chạy lượt nhanh rồi lượt kỹ.
3. RRT-Connect hai cây với phép nối Reeds–Shepp.
4. Hybrid A* mịn làm dự phòng cuối.
5. Kiểm vùng quét thân xe và chạy rollout bám đường trước khi nhận quỹ đạo.

Ngân sách danh nghĩa 0,35 / 1 / 1,5 / 4 / 1,5 giây được co theo tổng 8 giây; xác nhận bám đường cũng tiêu thời gian trong tổng này. Ba module RS đều được dùng, phục vụ các nhánh khác nhau. Bộ bám hiện tại là feedforward góc lái cộng phản hồi sai số ngang/hướng, có xử lý tiến/lùi; không phải Pure Pursuit thuần hoặc MPC.

## Kết quả kiểm tra mới

| Kiểm tra | Kết quả | Giới hạn diễn giải |
|---|---|---|
| Hình học, RS, planner, tracker và giới hạn thao tác | 128/128 bài đạt | Không phủ hết lỗi được tái hiện bên dưới |
| Bộ tự tìm ô → lập đường → bám, ngân sách 8 s/lần lập | 12/13 đúng kỳ vọng: 11 hoàn thành, 1 từ chối, 1 timeout | Ma trận xuất phát từ hai hình học chính, không phải 13 sa bàn độc lập |
| Chạy lại ca `parallel_seed1` | Đạt ở cả 8 s và 15 s | Kết quả sát deadline có biến thiên; timeout không chứng minh vô nghiệm |
| Chín ca bổ sung: cua lùi, cửa hẹp, cột, đổi chiều, nhiễu và dừng | 9/9: 6 hoàn thành, 3 dừng đúng kỳ vọng | Dùng cấu hình riêng của suite; không quy thành nghiệm thu MN300 thật |
| Bản ghi C1 thật đã lưu | Bốn lượt thử vào ba ô đầu timeout; lượt profiling mới cũng timeout | Bản đồ còn tương đối, chưa neo mốc; 78% ô UNKNOWN |

Trong bản đồ C1, 243 hình chữ nhật OCCUPIED và 849 hình UNKNOWN tạo tổng **1.092 vật cản**. Điểm đầu và các đích cùng thành phần FREE theo kiểm điểm 2D, và footprint đầu/đích hợp lệ. Điều này chưa chứng minh có đường cho xe có bán kính quay hữu hạn đi qua.

## Phát hiện cần xử lý

### 1. ToF có thể bỏ qua vật gần đã nằm trên bản đồ — ưu tiên cao

[tof_guard.py:259](../autopark/safety/tof_guard.py#L259) bỏ qua số đo khớp vật đã biết trước khi xét vùng thân xe sẽ quét. Tái hiện: vật trước mũi cách 5 cm, xe đặt/đo 0,1 m/s, quãng còn lại 20 cm. Không cung cấp khoảng cách bản đồ thì hàm báo nguy hiểm; cung cấp khoảng cách bản đồ 5 cm thì không báo.

Đây là đối chứng ở hàm bảo vệ, không phải va chạm quan sát trên xe. Phân biệt vật đã biết để giảm dừng nhầm vẫn hữu ích, nhưng không nên miễn kiểm dừng sát vật/vùng phanh. Cần kiểm bảo vệ gần trước, sau đó mới dùng bản đồ để phân loại hoặc hạn chế phản ứng xa.

### 2. Duyệt Reeds–Shepp có thể cắt bỏ ứng viên hợp lệ — lỗi tìm kiếm xác nhận

[ranked_words](../autopark/planning/cand_lattice_macro_rs.py#L381) sắp theo chiều dài cộng phạt đổi chiều. Tuy nhiên, [_try_rs](../autopark/planning/cand_lattice_macro.py#L810) dùng `break` khi chiều dài vượt trần, như thể danh sách tăng dần theo chiều dài.

Đối chứng với độ cong danh định của cấu hình xe hiện tại, `maxc≈1,915775`, trần 2,42 m: ứng viên dài 2,465249 m, chi phí 2,815249 xuất hiện trước ứng viên dài 2,361244 m, chi phí 3,061244. Ứng viên sau hợp lệ về điểm cuối nhưng bị bỏ nếu đi tới nhánh dừng sớm. Đây chưa phải đối chứng thất bại toàn pipeline trên một sa bàn cụ thể.

Đề xuất sửa `break` thành `continue` tại phép lọc chiều dài, giữ nguyên giới hạn số ứng viên đã kiểm; thêm test có ứng viên trước bị chặn và ứng viên sau đi được.

### 3. Kiểm hình học bị tốn công lặp lại trên bản đồ thật — ưu tiên hiệu năng

[footprint.py:37](../autopark/geometry/footprint.py#L37) chỉ cache 1.024 đa giác, trong khi lượt thật có 1.092 vật cản. Hai lượt duyệt cùng danh sách cho **0 cache hit, 2.184 cache miss**: tập dữ liệu lớn hơn cache khiến vòng lặp liên tục dựng lại đa giác.

Profiling một lượt 8 s cho thấy chi phí lớn ở dựng đa giác/kiểm vùng quét và dựng heuristic. Profiling có overhead nên không dùng số giây đó để công bố mức tăng tốc. Hai lượt lattice cũng khởi tạo lại cache riêng.

Ưu tiên: giữ geometry theo phiên bản bản đồ; thêm chỉ mục không gian/R-tree hoặc kiểm trên costmap; tách kiểm va chạm khỏi tính khoảng hở tới mọi vật; tái sử dụng phần tiền xử lý giữa các tầng. Giữ UNKNOWN là vùng chặn. Không chỉ tăng cache rồi coi vấn đề đã hết.

### 4. Chuyển đoạn tiến/lùi thiếu chốt sai số tại điểm đổi chiều

[tracker.py:129](../autopark/control/tracker.py#L129) xét tiến độ dọc và đứng yên, chưa xét lệch ngang/hướng tại cusp. Tái hiện ở tracker: lệch ngang 10 cm, tốc độ 0, tiến độ dọc đã tới cuối thì vẫn chuyển sang đoạn lùi.

Nên yêu cầu sai số cusp nằm trong ngưỡng và đứng yên đủ ổn định; nếu không thì dừng/lập lại đường. Dung sai cuối phiên đã có, nhưng không thay cho kiểm tại cusp trung gian.

### 5. Bộ chấm tự đỗ chưa độc lập hoàn toàn với đầu ra planner

[parking_suite.py:107](../autopark/evaluation/parking_suite.py#L107) lấy đích từ `result.run_scenario`, trong khi [slot_run.py:116](../autopark/simulation/slot_run.py#L116) lấy đích đó từ quỹ đạo trả về. Tiêm một đầu ra lỗi: xe đứng nguyên ở xuất phát, đồng thời đích trả về bị đổi thành xuất phát, bộ chấm vẫn PASS dù cách đích của ô đã chọn khoảng **0,906 m**.

Nhánh kỳ vọng từ chối cũng chấp nhận một đầu ra giả có TIMEOUT. Đây là lỗ hổng bộ chấm được tái hiện, không phải bằng chứng planner hiện tại tự sinh ra những kết quả giả đó.

Cần tính đích độc lập từ ô + kiểu đỗ đã chọn, kiểm footprint cuối trong ô, kiểm nguyên nhân từ chối đúng kỳ vọng và bổ sung kiểm vùng quét giữa mẫu.

### 6. Đường mô phỏng tốt chưa tương ứng cơ cấu thật

Firmware vẫn `AP_CLOSE_SPEED_LOOP=0`. Với feedforward mặc định và trần 250‰, tham chiếu từ 0,075 tới 0,3 m/s cùng bị kẹp vào 250‰: tốc độ tiếp cận 0,08 và hành trình 0,15 chưa tạo được hai mức ga khác nhau ở trạng thái tham chiếu ổn định. Gia tốc/phanh trong cấu hình vẫn là giả định/dốc tham chiếu; góc lái telemetry suy từ lệnh servo.

Hiệu chuẩn vận tốc, góc bánh và độ trễ phải đi trước kết luận về độ chính xác bám. Dấu thời gian telemetry hiện là lúc nhận tại laptop, nên tuổi nhận chưa chứng minh tuổi lấy mẫu. Các chốt readiness/định vị vẫn chưa đạt và đang chặn START thật.

## Nên dùng thuật toán nào?

| Thành phần | Đề xuất | Khi nào đổi |
|---|---|---|
| Lập đường đỗ | Giữ Hybrid A*/lattice có tiến–lùi + Reeds–Shepp | Sửa lỗi duyệt RS, kiểm chứng và tiền xử lý trước |
| Đường nối xa trên bản đồ lớn | Cân nhắc A*/Dijkstra 2D để hướng dẫn tìm kiếm, sau đó kiểm đường khả thi bằng mô hình xe | Khi profiling tiếp tục cho thấy tìm kiếm xa tốn ngân sách; không dùng đường 2D làm lệnh xe trực tiếp |
| Dự phòng | Giữ RRT-Connect hiện có | Chỉ thử Informed RRT* khi cần tối ưu chất lượng đường và có benchmark so sánh cùng ngân sách |
| Primitive dễ bám | Cân nhắc state lattice với primitive theo cơ cấu đã hiệu chuẩn | Sau khi có số đo chuyển động, tránh dùng primitive giả định rồi đánh giá bằng cùng mô hình |
| Bám đường | Giữ bộ feedforward/phản hồi làm chuẩn, bổ sung chốt cusp và hiệu chuẩn | Thử MPC khi trễ/giới hạn lái đo được vẫn gây sai số đáng kể |

Hybrid A* và RRT* đều có trong hệ freespace của Autoware; tài liệu cũng nhấn mạnh đánh đổi giữa thời gian và chất lượng, không có lựa chọn tốt nhất cho mọi hình học. [Autoware freespace planning algorithms](https://autowarefoundation.github.io/autoware_universe/main/planning/autoware_freespace_planning_algorithms/).

MPC cần mô hình xe và bộ giải tối ưu; bộ bám MPC của Autoware có mô hình xe đạp kèm trễ lái và hướng dẫn chỉnh hằng số thời gian/độ trễ. Vì thế đổi MPC trước khi đo cơ cấu chưa có cơ sở để hứa cải thiện. [Autoware MPC lateral controller](https://autowarefoundation.github.io/autoware_universe/main/control/autoware_mpc_lateral_controller/).

Thứ tự triển khai đề xuất: **ToF + cusp → sửa bộ chấm và lỗi RS → tối ưu geometry/heuristic/ngân sách → hiệu chuẩn và replay bản đồ thật → so sánh bộ điều khiển nếu còn sai số.** Khi đo lại, tách seed bản đồ, seed RRT và seed nhiễu; báo phân bố thời gian/tỷ lệ timeout, khoảng hở nhỏ nhất, số lần đổi chiều và sai số đích.

## Bằng chứng

Thư mục cục bộ `runs/planner_review_20261208/`:

- `agent_planning_report_resumed.md`, `agent_tracking_report.md`, `agent_validation_report.md`: ba báo cáo.
- `planning_tests.xml`, `parking_8s/`, `retry_8s/`, `retry_15s/`, `diverse_maneuvers/`.
- `reproductions.json`, `reproduce_findings.py`, `rs_rank_reproduction.json`, `collision_cache.json`.
- `map_diagnostic.json`, `real_map_profile.txt/json/prof`: trạng thái bản đồ và profiling.

Hai điểm cần kiểm thêm từ agent lõi: nhánh tìm ngược có thể trả điểm đầu lệch trong dung sai rồi bị validator từ chối; chưa tái hiện toàn chuỗi. Khi tune, lưu ý `PlannerParams` và `LatticeParams` truyền vào luồng mặc định không áp dụng mọi trường: cấu hình nhiều tầng nằm trong portfolio/`_STAGES`, không chỉ ở đối tượng tham số gọi vào.
