# FSD 3D

**13/12/2026 · [Bám đường bằng C1](FSD_C1_50CM.md):** Ctrl+F5 lập đường thẳng 50 cm ở cả hai góc nhìn. Đã kiểm bằng mô phỏng, chưa thử sàn. Các ghi chú dưới đây mô tả từng giai đoạn trước.

**FSD 2D mới — 12/12/2026:** áp dụng cùng cách tối giản của 3D: Lập đường / Đi bám đường, Dừng khi cần; kéo/xoay xe xanh để chọn đích. Xe và vật cản rõ hơn, vùng chưa quan sát gạch chéo cả phía sau phản hồi và ngoài bản đồ. Giữ tỷ lệ mét, Session C1 chung, live-only và mọi chốt START; tab Đỗ xe mô phỏng không đổi. 236 test đạt; ảnh tổng hợp và đo hiệu năng ngoại tuyến trong [báo cáo FSD 2D](FSD2D_TOI_GIAN_20261212.md). Các mô tả bố cục cũ bên dưới là lịch sử.

**Giao diện mới 12/12/2026:** hai nút chính **Lập đường** và **Đi bám đường**; Dừng chỉ hiện khi có tác vụ cần dừng. Vật cản C1 có mặt màu kín; nền gạch chéo biểu thị vùng chưa quan sát, kể cả phía sau vật. Vùng sáng trước tia đo không phải chứng nhận sàn trống. Giữ kéo/xoay xe đích, tự gom C1 để dựng bản đồ, nhãn chế độ và mọi chốt START. Các mô tả bảng nút cũ bên dưới là lịch sử. [Thiết kế và kiểm chứng](FSD3D_TOI_GIAN_20261212.md).

**Yêu cầu mới nhất — chỉ live:** FSD 2D và FSD 3D trong Quan sát xe chỉ dùng luồng `pi_lidar` hợp lệ của kết nối chung. Đã bỏ Nạp C1/Nạp bản ghi và từ chối API nhập tệp vào phiên này. Tìm ô vẫn dựng bản đồ từ các vòng live mới, giữ kiểm tra đứng yên. Công cụ offline độc lập phục vụ kiểm thử vẫn giữ riêng; các mô tả nhập bản ghi trong lịch sử dưới đây không áp dụng cho hai tab trong Quan sát xe.

**Cập nhật tách phiên 08/12/2026:** Quan sát xe có thêm **FSD 2D**. Đây là sa bàn C1 trước kia dùng chung với trang Đỗ xe; FSD 2D và FSD 3D nay cùng một Session riêng của Quan sát xe. Trang **Đỗ xe chỉ mô phỏng**, không nhận bản đồ C1, không mượn kết nối xe thật. Các mô tả “cùng phiên với trang Đỗ xe” ở lịch sử bên dưới được thay bằng “cùng phiên FSD 2D”. FSD 2D hiện scan mới trong lúc chờ; tự thử dựng map một lần khi đủ vòng pi_lidar đạt kiểm tra đứng yên hiện có. Map chốt được giữ làm tham chiếu khi dữ liệu trực tiếp hết hạn, không giả vờ còn live. START/readiness và kết nối chung giữ nguyên.

**Hình vẽ 2D:** theo chỉnh ý của người dùng, giữ bố cục tab Đỗ xe; bỏ phương án thêm bảng điều khiển. Vẽ lại xe với thân/kính bo mềm, đèn mảnh, xe đỗ có màu ổn định; tường bỏ sọc dày, hộp có nét nắp, UNKNOWN vẫn khác vật cản đã đo và chặn đường. Thu mức zoom mặc định của trang mô phỏng về toàn sa bàn, chừa khoảng thở; không đổi kích thước vật lý, pose, shape hoặc hình học va chạm. Ba agent đã được giao lại đúng phạm vi hình xe/vật cản; báo cáo `runs/parking_ui_redesign_20261208/*_visuals_report.md`.

**Giao diện FSD 3D — 08/12/2026:** tab trước đây tên FSD beta đã đổi thành FSD 3D. Cảnh 3D là vùng chính; cửa sổ rộng từ 1.100 px có bảng chọn ô/kiểu đỗ ở bên phải, cửa sổ hẹp chuyển cùng bộ điều khiển xuống dưới. DỪNG luôn ở thanh trên, ngoài vùng cuộn; chức năng và các chốt của Session không đổi. Chi tiết nguồn, độ mới và điều kiện bản đồ nằm trong nút **Chi tiết**. Tấm LiDAR giữ nguyên hình học nhưng bỏ viền dọc từng mảnh, chỉ vẽ cạnh trên theo thứ tự độ sâu. Mô hình xe, phép chiếu mét và vùng chưa biết không đổi. Tên lớp `FsdBetaPanel` được giữ làm alias tương thích cho `Fsd3DPanel`.

Kiểm tra sau thiết kế lại: **133 bài đạt**, gồm bố cục, điều khiển đỗ xe, tỷ lệ, hạn dữ liệu và tích hợp trang quan sát. Đã kiểm ảnh tại 700/900/1100/1280 px. Trên bản ghi C1, luồng tìm đường → PREVIEW → DỪNG về READY đạt; ca đích thử lập đường trong khoảng 1,27 s. Phát lại riêng log ESP32 kiểm bốn thẻ và trạng thái hết hạn; không ghép log đó với C1 như một cảnh đồng thời. Bằng chứng cục bộ: `runs/fsd_3d_redesign_20261208/final_tests.xml` và `screens/`. Đây là kiểm tra ngoại tuyến, không phải nghiệm thu trên xe.

**Hiện trạng 05/12/2026:** trang **Quan sát xe** có ba thẻ Camera và C1, Nhìn từ trên (BEV), FSD 3D. Hai thẻ cũ "3D quanh xe" và "3D bám xe" đã được bỏ khỏi giao diện theo yêu cầu người dùng; mã nguồn dựng 3D và kiểm thử độc lập vẫn được giữ. Từ 07/12/2026 FSD 3D có thanh lái: chọn ô, tính đường, thực hiện và dừng trên phiên của trang Đỗ xe (mục dưới).

| Tab | Cần gì | Cách dựng |
|---|---|---|
| **FSD 3D** | Có C1 thì xem được sơ đồ CPU; có địa điểm đã quét và OpenGL phù hợp thì thêm cảnh 3DGS | Sơ đồ điểm/tấm đứng ước lượng khi chưa có map hoặc mất khớp; chỉ hiển thị 3DGS khi tư thế khớp và dữ liệu còn mới |

## Lái từ FSD 3D (07/12/2026)

### Cập nhật đỗ xe và hiệu năng 08/12/2026

**Thiết kế xe lần 2 (08/12):** hai agent phụ trách hình học và hiển thị/rà soát; mã được ghép và kiểm tại workspace chính do runtime của agent không chạy lệnh được. Mô hình mới trong `ui/fsd_vehicle_mesh.py` là crossover 658 mặt: thân bo góc, canopy kính tối liền khối, hốc bánh, lốp kín, mâm 5 chấu, đèn trước và đèn hậu quấn góc. Đã bỏ các mặt thân bị che dưới cabin để tránh mặt trắng xuyên kính khi sắp độ sâu. Hình học dựng/cache theo footprint và wheelbase, không phóng riêng xe; dáng xe và cỡ chi tiết chỉ minh họa. Góc Bám sau chuyển sang nhìn chéo 145°, nâng 34°, cách 2,6 m (zoom cả cảnh). Bóng tiếp xúc nhẹ và màu theo vật liệu; phép chiếu nhiều đỉnh tránh tạo luồng BLAS không cần thiết. Ngoại tuyến cùng C1, 1100×620, cả xe trắng và xe ảo tím: median dựng khung mới khoảng 16–27 ms tùy góc, so với 9–16 ms của xe cũ ít chi tiết; đây không phải FPS đo trên xe. Ảnh trước/sau, hai báo cáo agent, kiểm 6 cấu hình kích thước/màu và số đo ở `runs/fsd_vehicle_redesign_20261208/`. Bộ nhớ đệm khung hình tránh vẽ lại khi đầu vào/góc nhìn/kích thước không đổi; ở phép kiểm toàn tab 1280×800, lượt dựng mới đầu tiên khoảng 52 ms, các lần vẽ lại khung đã có trung vị khoảng 6 ms. Có kiểm hồi quy xóa ảnh khi scan hết hạn. Các lệnh lái, dữ liệu cảm biến và chốt START không đổi.

**Bổ sung hiển thị:** sơ đồ FSD dùng mô hình ô tô 3D có thân vát, kính, nóc, bánh và đèn, thay khối hộp/mũi tên. Xe thật tham chiếu màu trắng, xe ảo xem trước màu tím; cùng kích thước mặt bằng và chiều dài cơ sở của cấu hình đang chọn. Trang Đỗ xe mặc định phóng đều để sa bàn phủ kín khung (có thể cắt bớt mép bản đồ): lăn chuột zoom, giữ chuột phải/giữa để kéo; nút căn cảnh đổi giữa phủ khung và toàn bản đồ. Không kéo giãn trục x/y hay đổi dữ liệu bản đồ. Ảnh kiểm ở `runs/fsd_visual_20261208/`.

FSD dùng **cùng Session, bộ lập đường, preview và chốt START** với trang Đỗ xe. Bảng thao tác nằm bên phải cảnh ở cửa sổ rộng và xuống dưới khi hẹp; DỪNG luôn ở thanh trên. Khi có bản đồ đỗ đang dùng, FSD ưu tiên sơ đồ CPU có ô/đường để thao tác không bị cảnh 3DGS che mất.

1. Giữ xe đứng yên, bấm **Tìm ô đỗ** lấy C1 hiện tại; hoặc **Nạp bản ghi…** (**Bản ghi…** khi hẹp) để nạp bản ghi.
2. Chọn trong danh sách **Ô muốn đỗ**, hoặc bấm ô đánh số trên hình. Danh sách **Kiểu đỗ** hiện lùi vào/tiến vào với ô vuông góc, hoặc song song với ô song song. Chọn lại cùng ô trong FSD giữ nguyên kiểu đã chọn. Tab Đỗ xe vẫn cho bấm lại ô để chuyển kiểu; FSD cập nhật theo.
3. Không cần ô tự tìm: bật **Đặt đích trên cảnh** (**Đặt đích** khi hẹp), bấm vị trí tâm trục sau; kéo từ vị trí đó theo hướng muốn đầu xe quay tới. Bấm đơn giữ hướng đích đang chọn. Ngoài chế độ đặt đích, kéo vẫn xoay cảnh; lăn chuột phóng to/thu nhỏ.
4. **Tính đường** dùng cùng vật cản và giới hạn của phiên. Nếu từ chối/timeout, lý do xuất hiện trong FSD. Vùng UNKNOWN vẫn chặn, đích gần không đồng nghĩa có đường hợp lệ.
5. **Xem trước** hiển thị xe ảo tím đi theo đường xanh (tiến)/cam (lùi). Dữ liệu C1 giữ theo xe thật đang đứng; không dịch điểm đo theo xe ảo. **DỪNG** hủy tính đường/xem trước hoặc gọi cùng lối dừng của trang Đỗ xe.
6. Nút chạy ghi **Chạy xe ảo** trong mô phỏng, **Yêu cầu START** trong nhánh qua bo. Bản đồ tương đối từ một lượt ghi chỉ phục vụ lập đường/xem trước; mọi điều kiện chạy thật vẫn được kiểm bởi Session.

**Tỷ lệ:** gốc ở tâm trục sau, x tới đầu xe/y sang trái, mọi tọa độ dùng mét. Thân và đích lấy cấu hình xe đang chọn: xe đo hiện tại dài **0,294 m**, rộng **0,160 m**, cơ sở **0,210 m**. C1 dùng khoảng cách mét và gá `(0,18; 0,03)` m; lưới hiển thị **0,40 m**, lưới bản đồ **0,02 m**. Góc **Từ trên** chiếu tất cả lớp về mặt đất, nên chiều cao giả định không làm xe/vật cản to khác tỷ lệ. Góc phối cảnh thay đổi pixel/mét theo độ sâu. Tường 0,20 m và nóc mô hình xe khoảng 0,114 m chỉ là minh họa, không phải số đo chiều cao; yaw gá C1 chưa đo, nên chưa xác nhận căn hướng ngoài thực tế.

**Vì sao lag và đích dễ cũng timeout:** bản ghi C1 thật lúc 20:53 ngày 08/12 có **1.201 mảnh vật cản**. Cache từng đa giác chỉ chứa 1.024 phần tử, quét toàn bộ cảnh làm liên tục dựng lại đa giác; bộ kiểm đường và dựng heuristic tiêu tốn ngân sách. Cửa sổ còn vẽ mỗi mảnh thành đối tượng có đường viền/gạch chéo và tay kéo. Đã thay bằng cache toàn cảnh bất biến + chỉ mục không gian để kiểm hình học chính xác, raster theo vùng vật cản và tái dùng lưới; gom lớp bản đồ khi vẽ. Sửa thêm nhánh Reeds–Shepp dùng `break` theo độ dài dù danh sách xếp theo chi phí có phạt đổi chiều, khiến bỏ qua ứng viên ngắn hơn nằm phía sau.

Đo cùng máy, cùng bản ghi `runs/lidar_pi/fsd/c1_dung_yen_20261208_205355_293758.npz`, budget mỗi kế hoạch 8 s, xe đo hiện tại:

| Ca kiểm | Trước sửa | Sau sửa |
|---|---:|---:|
| Tiến thẳng 0,30 m | Timeout 8,07 s | OK 0,90 s |
| Lùi thẳng 0,25 m | Timeout 8,11 s | OK 0,80 s |
| Đích lệch −0,45/+0,28 m, hướng −50° | Timeout 8,04 s | OK 1,39 s; đường 0,573 m, 1 đổi chiều |
| Cập nhật cửa sổ bản đồ, trung vị | 295,55 ms | 7,72 ms |
| Vẽ cửa sổ bản đồ, trung vị | 54,89 ms | 5,36 ms |

Đích nghiêng chỉ xấp xỉ ảnh người dùng, không phải tọa độ nhấp chính xác. Luồng FSD có theme 1280×800 tìm được 1 ô song song trên bản ghi, lập đích thử khoảng 1,84 s khi chạy giao diện, vào PREVIEW và DỪNG về READY; vẽ FSD trung vị khoảng 14,9 ms. Không gọi số này là FPS trên xe. Ảnh kiểm bố cục ở 900/1100/1280 px và báo cáo ở `runs/fsd_upgrade_20261208/integration/`; phép trước/sau ở `baseline/metrics.json`, `after/metrics.json`. Không dùng phần cứng trong lượt này.

Phần hướng dẫn 07/12 dưới đây là lịch sử; thao tác chọn kiểu và nhãn nút đã thay bằng luồng trên.

Thanh FSD 3D: **Bản đồ LiDAR… · Tìm ô đỗ · Tính đường · Xem trước · Chạy xe ảo / Yêu cầu START · DỪNG**. Các nút gọi đúng phiên của trang **Đỗ xe** (`ui/fsd_drive.py`), nên hai nơi luôn cùng trạng thái và mọi chốt an toàn giữ nguyên.

**Tab này chỉ dùng dữ liệu thật của xe.** Sa bàn mẫu của trang Đỗ xe (vật cản vẽ tay) không bao giờ vẽ lên đây; môi trường là điểm LiDAR C1 xe gửi lên. Tính đường và Thực hiện chỉ mở khi phiên đang dùng bản đồ dựng từ LiDAR của xe.

1. Xe **đứng yên**, C1 đang quét, đặt đối diện dãy khe. Bấm **Tìm ô đỗ**: lấy các vòng C1 vừa nhận (6 s gần nhất, cần ≥ 30 vòng), ghi thành bản ghi trong `runs/lidar_pi/fsd/`, dựng bản đồ lưới 2 cm rồi tìm ô. Odometry C1 lệch quá 2 cm / 2° trong cửa sổ đó thì từ chối ("Xe đang chạy").
2. **Bấm vào một ô** trên sơ đồ hoặc chọn danh sách; đổi **Kiểu đỗ** bằng danh sách riêng. Kéo chuột xoay góc nhìn khi không bật Đặt đích gần.
3. **Tính đường**: đường xanh là đoạn tiến, cam là đoạn lùi.
4. **Xem trước** rồi **Chạy xe ảo / Yêu cầu START**; **DỪNG** gọi lối dừng chung của phiên.

**Bản đồ LiDAR…** nạp bản ghi C1 `.npz` đã ghi trước (mỗi tệp một chỗ đặt) thay cho bước 1.

Xe thật: chọn ở trang Đỗ xe *Nhánh chạy = qua bo (VehicleIO)*, *bo = Xe thật qua Pi (kết nối chung)*, *nguồn tư thế = LiDAR thật* với bản đồ đã nạp. Khi Thực hiện, phiên đỗ **mượn độc quyền** kết nối của tab Kết nối xe (không mở cổng ESP32 thứ hai, Lái tay tạm khóa), xong lần chạy thì gửi enable=0 + DISARM và trả quyền. Mọi chốt START vẫn chạy: readiness cảm biến, gá/định vị C1, bản đồ `session_ready`, giới hạn bo. Tới khi các mục đó đạt, xe thật sẽ bị từ chối với lý do rõ.

### Đỗ trên bản đồ LiDAR thật (không dùng vật cản vẽ tay)

**Tìm ô đỗ** (vòng C1 trực tiếp) và **Bản đồ LiDAR…** (bản ghi C1 `.npz`, cũng có ở thẻ Kịch bản của trang Đỗ xe) dùng chung một lối. Ứng dụng dựng bản đồ lưới 2 cm (`application/lidar_real_parking.py`, cùng lối `split_placement` → `build_static_map` của tab bản đồ), đổi sa bàn của phiên thành bản đồ đó rồi tự tìm ô:

- vật cản = ô có vật **và** ô LiDAR chưa thấy (UNKNOWN vẫn chặn), trừ chỗ xe đang đứng;
- điểm xuất phát = chỗ xe đứng lúc ghi (tâm C1 qua gá đo `LIDAR_MOUNT_XY`);
- lòng ô phải được LiDAR thấy **trống**. Vì vậy đặt xe **đối diện dãy khe** lúc ghi. Đứng chếch (như điểm xuất phát mẫu 1,4; 0,55 của sa bàn tìm khe) thì xe đỗ che mất lòng khe và không tìm được ô; khi đó ghi thêm một bản ghi ở chỗ khác rồi nạp cả hai.

Kiểm chứng 07/12/2026 (`tests/test_lidar_real_parking.py`): máy này chưa có bản ghi C1 thật, nên bản ghi được sinh bằng LiDAR ảo trên sa bàn xe đỗ đúng cỡ MN300 (0,294 × 0,16 m, khe 28 cm). Một chỗ đặt đối diện khe: bản đồ → ô → đường → xe ảo vào ô, sai số dưới 3 cm. Khi có tệp `.npz` thật, nạp bằng cùng nút này.

Gốc bản đồ là tâm C1 ở chỗ đặt đầu tiên (chưa neo mốc sa bàn), hướng gá C1 ước lượng −1,14° theo tường: dùng để tìm ô, lập đường và chạy xe ảo trên hình học đo thật. Xe thật vẫn cần bản đồ `session_ready` và mọi chốt START.

Chưa có: lớp ô/đường trên cảnh 3DGS (chỉ sơ đồ CPU).

## Lịch sử: chế độ 3D bám xe (đã bỏ khỏi giao diện)

Phần này lưu mô tả bản cũ để đối chiếu mã nguồn; không còn thẻ riêng để thao tác trong Quan sát xe.

```
ảnh 4 camera ─┐
              ├── mặt bát (như thẻ 3D quanh xe)
điểm LiDAR ───┼── tấm đứng cao 20 cm ở chỗ có vật, ảnh camera dán lên
              └── bảng che: sàn nằm sau vật không lấy ảnh của camera bị vật che
odometry ──────── xe lùi thì camera ảo tự quay ra trước, nhìn về phía đuôi xe
```

Các góc nhìn:

- **Bám sau:** sau xe 0,95 m, ngẩng 20°.
- **Bám cao:** sau xe 1,45 m, ngẩng 40°.
- **Nhìn lùi:** camera ảo đứng trước xe, nhìn về phía đuôi.
- **Từ trên:** nhìn thẳng từ trên xuống.

Kéo chuột để xoay. Khi đã kéo tay, tab không tự đổi góc nhìn lúc lùi nữa. Bấm lại một góc nhìn đặt sẵn để bật lại chế độ tự đổi.

Giới hạn:

- Mọi vật đều được dựng cao 20 cm.
- Mặt trên và mặt sau của vật không camera nào thấy, nên được tô màu trơn.
- Vật thấp hơn mặt quét của C1 (16 cm) không có tấm đứng.
- Chưa hiệu chuẩn ngoại tham bằng 4 tờ ChArUco thì ảnh dán lên tấm sẽ lệch.
- Tấm dán ảnh và bảng che cần OpenGL 3.3. Bản CPU vẫn hiện khung tấm đứng ước lượng và điểm LiDAR trực tiếp, không giả vờ có mặt ảnh 3D. Camera hết hạn hoặc thiếu lượt thì bỏ dữ liệu cũ/không đủ, không ghép với ảnh mẫu như cảnh thật.

## Tab FSD 3D

### Vật cản trong FSD 2D và 3D

Cả hai góc nhìn dùng C1. Lớp kiểm quét theo bề rộng thân xe, hướng chạy và góc lái. Vật thấp dưới 16 cm có thể không cắt mặt quét. Xem [bài chạy mô hình](FSD_C1_50CM.md).

### Bước 1. Bản đồ LiDAR

Dựng bản đồ theo cách hiện có:

1. Bấm **Ghi LiDAR** ở vài chỗ đặt xe.
2. Chạy `python -m autopark.lidar.map_builder ...` (xem đầu tệp `autopark/lidar/map_builder.py`).

Kết quả là một thư mục có `costmap.json`.

### Bước 2. Quay sa bàn

| Mục | Đề xuất |
|---|---|
| Vùng quay | Sa bàn cộng thêm 0,5–1 m mỗi phía; một mô hình nên trong khoảng 3 × 3 đến 4 × 4 m |
| Độ cao quay | Ba vòng: 10–15 cm (đi dọc làn xe), 40–60 cm (chúc 30°), 1–1,2 m (chúc 45–60°) |
| Số khung | 300–600 (video 4K, trích 2–3 khung mỗi giây) |
| Điện thoại | Khóa phơi sáng, cân bằng trắng và lấy nét; tắt HDR; chỉ dùng ống kính 1× |
| Sa bàn | Bỏ xe ra; sàn trơn thì rải thêm mốc có hoa văn; tránh kính và gương |
| Ánh sáng | Ổn định; tránh nắng qua cửa sổ và bóng người di chuyển |
| Mốc khớp | Ít nhất 4 tờ ChArUco hoặc mốc dễ nhận ra, đã biết tọa độ trong hệ bản đồ |

### Bước 3. Huấn luyện trên server

Làm trên server (ví dụ RTX 4000 Ada), không làm trên laptop:

1. **COLMAP.** Nếu quay video, dùng sequential matching (nhanh hơn exhaustive nhiều). Có thể thay bước dựng lại bằng GLOMAP.
2. **gsplat** với chiến lược **MCMC**:
   - giới hạn số Gaussian khoảng **1 triệu** (tham số `cap_max` của chiến lược MCMC);
   - **SH bậc 1** là đủ, vì tab chỉ đọc màu bậc 0;
   - bật lưu `.ply`.

   Tên tham số dòng lệnh thay đổi theo phiên bản gsplat: kiểm tra bằng `python examples/simple_trainer.py mcmc --help`.
3. Xem thử ở bước 7.000 (khoảng 5–10 phút) để phát hiện chỗ quay thiếu. Lượt đủ 30.000 bước ước lượng mất 20–40 phút.

Tệp `.ply` cần đúng dạng INRIA (`x y z`, `f_dc_*`, `opacity`, `scale_*`, `rot_*`), nhị phân little-endian. Đây là dạng mà gsplat, nerfstudio và 3DGS gốc đều xuất ra.

### Bước 4. Khớp cảnh 3D với bản đồ và thêm địa điểm

Cảnh từ COLMAP có hệ trục và tỉ lệ tùy ý. Phải khớp cảnh với bản đồ LiDAR bằng **ít nhất 3 cặp điểm không thẳng hàng** (nên dùng 4–6 cặp). Mỗi cặp gồm tọa độ của cùng một điểm trong cảnh 3D (đọc trong viewer của gsplat hoặc nerfstudio) và trong hệ bản đồ (m):

```csv
x3d,y3d,z3d,x,y,z
0.12,-0.40,1.93,0.00,0.00,0.00
...
```

```powershell
.\.venv\Scripts\python.exe -X utf8 -m autopark.perception.places them --ten sa_ban --ban-do runs\lidar_maps\<ngay>_<ten> --canh scene.ply --cap-diem cap_diem.csv
```

Lệnh in ra sai số khớp (RMS). Sai số trên vài cm thì xe sẽ trông "trôi" khỏi cảnh. Nếu cảnh đã ở sẵn hệ bản đồ thì dùng `--khop-don-vi` thay cho `--cap-diem`. Tùy chọn `--toi-da` đặt số Gaussian tối đa khi hiển thị (mặc định 1.000.000, hợp với GPU 4 GB). Xem các địa điểm đã thêm:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m autopark.perception.places list
```

### Giới hạn của bản beta

- Chỉ dùng màu bậc SH 0 (màu không đổi theo hướng nhìn).
- Thứ tự Gaussian được sắp lại ở luồng nền khoảng 10 lần mỗi giây. Khi xoay nhanh, có thể vài hạt chồng sai thứ tự trong chốc lát.
- Xe, LiDAR và vật mới luôn vẽ đè lên cảnh, không bị cảnh che.
- Vật đã dời khỏi sa bàn vẫn còn trong cảnh dựng sẵn cho tới khi quét lại.
- Nhận địa điểm dùng tìm toàn cục trên từng bản đồ, nên có thể mất vài giây trên bản đồ lớn.
- Chưa thử với cảnh quét thật. Mới thử bằng cảnh tổng hợp và bản đồ LiDAR tổng hợp.
