# FSD beta và lịch sử hiển thị 3D

**Hiện trạng 05/12/2026:** trang **Quan sát xe** có ba thẻ Camera và C1, Nhìn từ trên (BEV), FSD beta. Hai thẻ cũ "3D quanh xe" và "3D bám xe" đã được bỏ khỏi giao diện theo yêu cầu người dùng; mã nguồn dựng 3D và kiểm thử độc lập vẫn được giữ. Từ 07/12/2026 FSD beta có thanh lái: chọn ô, tính đường, thực hiện và dừng trên phiên của trang Đỗ xe (mục dưới).

| Tab | Cần gì | Cách dựng |
|---|---|---|
| **FSD beta** | Có C1 thì xem được sơ đồ CPU; có địa điểm đã quét và OpenGL phù hợp thì thêm cảnh 3DGS | Sơ đồ điểm/tấm đứng ước lượng khi chưa có map hoặc mất khớp; chỉ hiển thị 3DGS khi tư thế khớp và dữ liệu còn mới |

## Lái từ FSD beta (07/12/2026)

Thanh ở góc phải trên của FSD beta: **Bản đồ LiDAR… · Tìm ô đỗ · Tính đường · Thực hiện · DỪNG**. Các nút gọi đúng phiên của trang **Đỗ xe** (`ui/fsd_drive.py`), nên hai nơi luôn cùng trạng thái và mọi chốt an toàn giữ nguyên.

**Tab này chỉ dùng dữ liệu thật của xe.** Sa bàn mẫu của trang Đỗ xe (vật cản vẽ tay) không bao giờ vẽ lên đây; môi trường là điểm LiDAR C1 xe gửi lên. Tính đường và Thực hiện chỉ mở khi phiên đang dùng bản đồ dựng từ LiDAR của xe.

1. Xe **đứng yên**, C1 đang quét, đặt đối diện dãy khe. Bấm **Tìm ô đỗ**: lấy các vòng C1 vừa nhận (6 s gần nhất, cần ≥ 30 vòng), ghi thành bản ghi trong `runs/lidar_pi/fsd/`, dựng bản đồ lưới 2 cm rồi tìm ô. Odometry C1 lệch quá 2 cm / 2° trong cửa sổ đó thì từ chối ("Xe đang chạy").
2. **Bấm vào một ô** trên sơ đồ để chọn (bấm lại cùng ô để đổi kiểu đỗ). Kéo chuột vẫn là xoay góc nhìn.
3. **Tính đường**: đường xanh là đoạn tiến, cam là đoạn lùi.
4. **Thực hiện**; **DỪNG** dừng ngay.

**Bản đồ LiDAR…** nạp bản ghi C1 `.npz` đã ghi trước (mỗi tệp một chỗ đặt) thay cho bước 1.

Xe thật: chọn ở trang Đỗ xe *Nhánh chạy = qua bo (VehicleIO)*, *bo = Xe thật qua Pi (kết nối chung)*, *nguồn tư thế = LiDAR thật* với bản đồ đã nạp. Khi Thực hiện, phiên đỗ **mượn độc quyền** kết nối của tab Kết nối xe (không mở cổng ESP32 thứ hai, Lái tay tạm khóa), xong lần chạy thì gửi enable=0 + DISARM và trả quyền. Mọi chốt START vẫn chạy: readiness cảm biến, gá/định vị C1, bản đồ `session_ready`, ToF health, giới hạn bo. Tới khi các mục đó đạt, xe thật sẽ bị từ chối với lý do rõ.

### Đỗ trên bản đồ LiDAR thật (không dùng vật cản vẽ tay)

**Tìm ô đỗ** (vòng C1 trực tiếp) và **Bản đồ LiDAR…** (bản ghi C1 `.npz`, cũng có ở thẻ Kịch bản của trang Đỗ xe) dùng chung một lối. Ứng dụng dựng bản đồ lưới 2 cm (`application/lidar_real_parking.py`, cùng lối `split_placement` → `build_static_map` của tab bản đồ), đổi sa bàn của phiên thành bản đồ đó rồi tự tìm ô:

- vật cản = ô có vật **và** ô LiDAR chưa thấy (UNKNOWN vẫn chặn), trừ chỗ xe đang đứng;
- điểm xuất phát = chỗ xe đứng lúc ghi (tâm C1 qua gá đo `LIDAR_MOUNT_XY`);
- lòng ô phải được LiDAR thấy **trống**. Vì vậy đặt xe **đối diện dãy khe** lúc ghi. Đứng chếch (như điểm xuất phát mẫu 1,4; 0,55 của sa bàn tìm khe) thì xe đỗ che mất lòng khe và không tìm được ô; khi đó ghi thêm một bản ghi ở chỗ khác rồi nạp cả hai.

Kiểm chứng 07/12/2026 (`tests/test_lidar_real_parking.py`): máy này chưa có bản ghi C1 thật, nên bản ghi được sinh bằng LiDAR ảo trên sa bàn xe đỗ đúng cỡ MN300 (0,294 × 0,16 m, khe 28 cm). Một chỗ đặt đối diện khe: bản đồ → ô → đường → xe ảo vào ô, sai số dưới 3 cm. Khi có tệp `.npz` thật, nạp bằng cùng nút này.

Gốc bản đồ là tâm C1 ở chỗ đặt đầu tiên (chưa neo mốc sa bàn), hướng gá C1 chưa đo (0°): dùng để tìm ô, lập đường và chạy xe ảo trên hình học đo thật. Xe thật vẫn cần bản đồ `session_ready` và mọi chốt START.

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

## Tab FSD beta

### Lớp ToF VL53L1X (05/12/2026)

Sau khi bấm **Kết nối xe**, mở BEV hoặc FSD beta là lớp **VL53L1X (ToF)** tự đọc và hiện từ telemetry chung, không cần bật ô thủ công. Chỉ trong phiên xem độc lập mới cần lựa chọn bật/tắt riêng. Cả hai hiển thị bốn số đo trước, giữa đuôi và hai góc đuôi theo `configs/tof_mounts_v1.json`. Mỗi phép đo hợp lệ vẽ cung xanh tại khoảng cách đo, trên FoV và góc gá **ước lượng**; FSD vẽ ở mặt phẳng thấp minh họa cao 4–5 cm, không dựng khối 3D từ một số đo. Nét đứt báo firmware chưa xác định health riêng; lỗi, ngoài tầm và quá hạn không vẽ cung. Dữ liệu không mới sau 0,5 s bị xóa. Đây là lớp quan sát, không ghi ô trống, không hợp nhất vào map/AI, không đổi bộ lập đường/chốt dừng.

Từ 06/12, nếu đã yêu cầu **Kết nối xe**, BEV/FSD chỉ dùng telemetry chung của đúng Pi; nếu ESP32 chưa kết nối được thì chờ/ẩn ToF, không tự mở phiên khác. Nếu chưa yêu cầu kết nối chung và đang xem LiDAR độc lập, có thể dùng dữ liệu trang Cảm biến hoặc mở phiên riêng chỉ HELLO/PING khi cổng rảnh sau kiểm tra. Khi rời BEV/FSD, tắt ô chọn hoặc ẩn Quan sát xe thì phiên ToF riêng được giải phóng; không ngắt phiên lái/giám sát khác. Nếu bấm Bắt đầu đo ở trang Cảm biến khi ToF riêng chưa đóng xong, AutoPark xếp một yêu cầu đo và tự mở sau khi trả cổng; không cần bấm lần hai. Không bắt buộc camera hoặc C1 phải có số mới mới hiện được ToF trong luồng quan sát còn kết nối.

Kiểm ngoại tuyến 05/12: 386 bài đạt, 2 bỏ qua, 0 lỗi; ảnh xem trước từ log ToF 05/12 và bản ghi C1 cũ có nhãn phát lại. Đo 20 vòng C1 cùng canvas 1000×640, thêm 4 cung ToF làm median paint 12,47→12,76 ms; không phải đo FPS trực tiếp. Chưa mở phiên phần cứng mới trong lượt cập nhật này.


**Tối ưu 05/12/2026:** khi không có thư viện địa điểm/3DGS, FSD beta vẽ sơ đồ từ C1 bằng CPU/Qt. Bản cũ chiếu từng mặt tấm đứng riêng; bản mới gom toàn bộ đỉnh, chiếu một lượt, xếp độ sâu ổn định, không giảm điểm hay tấm và giữ nguyên UNKNOWN. Không còn chuyển BGR→QImage→QPixmap cho 4 ô camera đang ẩn và không vẽ lại scan view ẩn khi xem FSD hoặc BEV; dữ liệu gốc, luồng camera và các bộ nhận vẫn hoạt động. Bộ làm mới FSD bỏ các lần cập nhật nội dung không đổi, vẫn xóa hình cũ khi quá hạn.

Đo ngoại tuyến trên 20 vòng C1 thật đã ghi ngày 02/12, canvas 1000×640: thời gian vẽ trung vị **46,25 → 14,25 ms** (p95 52,11 → 17,02 ms), số điểm/tấm từng vòng giữ nguyên. Một phép đối chiếu riêng 40 ảnh render (10 vòng C1 × 4 góc nhìn) với mã cũ cho kết quả giống từng pixel. Riêng 4 lần chuyển đổi ảnh 720p đang ẩn trước đây mất trung vị 10,09 ms/nhịp. Báo cáo `runs/fsd_performance_audit_20261205/` (local). Đây là benchmark renderer trên bản ghi, không phải FPS đã đo trên xe; dữ liệu C1 vẫn cập nhật khoảng 10 Hz.

```
vòng quét C1 ──► nhận địa điểm: thử định vị (tìm toàn cục) trên bản đồ của từng địa điểm
                 └── khớp được: bám tư thế từng vòng, odometry đoán tiếp giữa các lần khớp
khớp được ─────► nạp scene.ply (một lần mỗi địa điểm) → vẽ bằng OpenGL khi pose/scan còn mới
không map/GL ─► sơ đồ 3D CPU từ vòng C1, giữ điểm đo thật và đánh dấu hướng chưa biết
mỗi khung ─────► điểm LiDAR nằm trong ô FREE đã biết và xa vật cũ > 10 cm = ứng viên vật mới
```

Thư viện địa điểm nằm ở `runs/dia_diem/<tên>/`, mỗi địa điểm gồm `place.json`, `costmap.json` và `scene.ply`. Không khớp 5 vòng liền thì tab mất khớp và tìm lại từ đầu.

**Cập nhật 02/12/2026:** FSD vẫn chạy khi chưa có 3DGS: vàng là điểm tại mặt quét C1, cam là tấm đứng có chiều cao ước lượng, xám là dải chưa biết. Không coi ngoài bản đồ/ô UNKNOWN là trống hoặc vật mới. Khi scan hay pose quá hạn thì ẩn lớp đã cũ, không trộn camera mẫu với LiDAR thật; kết quả định vị nền từ phiên trước bị bỏ. Đây là hiển thị quan sát, không cung cấp dữ liệu cho quyết định chạy/dừng xe. Kiểm giao diện bằng bản ghi C1 cũ `runs/bev/replay_test/chay_thu.npz` (410/524 điểm sử dụng được, 8/72 dải chưa biết). Chưa nghiệm thu GPU và camera thật trong lần cập nhật này.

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
