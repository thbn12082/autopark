# Buổi đo tại nhà: bản đồ sa bàn, tìm ô, gá cảm biến

Soạn ngày 04/12/2026. Mục tiêu: trong một buổi có đủ dữ liệu thật cho ba việc, không cần xe tự chạy.

1. **Bản đồ và tìm ô trên sa bàn thật:** so ô phần mềm tìm được với bề rộng khe đo bằng thước.
2. **Hướng gá LiDAR trên xe:** hiện vẫn là giả định (`configs/dinh_vi_lidar_v0.json`, `measured: false`).
3. **Gá hai VL53L1X ở góc đuôi** theo [hình bố trí](images/bo-tri-cam-bien-goc-duoi.png) và ghi số đo vào `configs/tof_mounts_v1.json`.

Làm theo đúng thứ tự dưới đây để ít phải tháo lắp nhất. Phần 1 làm trước khi gá lại cảm biến, vì chỉ cần LiDAR.

## Đồ cần chuẩn bị

- Thước cuộn, một thước thẳng dài từ 0,65 m trở lên, thước đo góc (hoặc ê-ke 45°), băng dính giấy, bút.
- Vài hộp hoặc khối gỗ cao trên 16 cm để làm thành khe (LiDAR quét ở 16 cm nên vật thấp hơn sẽ không lên bản đồ).
- Một hộp cao khoảng 16 cm để kê LiDAR nếu tháo LiDAR khỏi xe.
- Laptop đã kéo bản mới nhất của repo.

## Phần 1 – Bản đồ sa bàn và tìm ô (khoảng 45 phút)

**1.1. Chọn hệ tọa độ.** Lấy một góc sa bàn làm gốc. Trục x chạy dọc một cạnh thẳng, trục y vuông góc, hướng sang trái khi nhìn theo trục x. Dán băng dính đánh dấu gốc và hai trục.

**1.2. Bày khe.** Bày 3–5 khe bằng hộp cao. Nên có:

| Loại khe | Bề rộng gợi ý | Mục đích |
|---|---|---|
| Vuông góc vừa xe | 24–28 cm | Phần mềm phải tìm thấy |
| Vuông góc quá hẹp | 15–18 cm | Phần mềm phải loại |
| Song song | 45–55 cm | Thử kiểu đỗ dọc |

Xe đo thật rộng 16 cm, dài 29,4 cm. Ô cần có: rộng **22 cm** (vuông góc), dài **35,4 cm** (song song).

**1.3. Đo khe bằng thước** và ghi vào `khe.csv`. Tạo tệp mẫu:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m autopark.evaluation.slot_check --mau khe.csv
```

Mỗi dòng: tên khe, kiểu (`vuong_goc` hoặc `song_song`), tọa độ tâm khe x, y (m, theo hệ ở 1.1), bề rộng đo bằng thước (m). Vuông góc: khoảng giữa hai thành bên. Song song: khoảng giữa hai vật chặn đầu và cuối. Chụp ảnh sa bàn từ trên xuống.

**1.4. Ghi LiDAR ở 3–4 chỗ đặt**, mỗi chỗ đứng yên 15 giây, các chỗ có vùng nhìn chồng lên nhau.

- LiDAR cắm thẳng laptop (tháo khỏi xe, kê hộp cao 16 cm):

  ```powershell
  .\.venv\Scripts\python.exe -X utf8 -m autopark.lidar.bench record --out runs\lidar_bench\sa_ban_nha --name cho_1 --seconds 15 --port COM3
  ```

  Đổi `--name` thành `cho_2`, `cho_3`… cho các chỗ sau.
- Hoặc LiDAR còn trên xe qua Pi: trang **Bản đồ LiDAR**, kết nối và bấm ghi vị trí 15 giây khi xe đứng yên. Trang dùng phiên Quan sát Pi hiện có, tự lưu và thêm bản ghi khi đủ dữ liệu. Lặp từng chỗ bằng tay. Ghi lại tên tệp nếu tiếp tục dựng bản đồ **có mốc neo thật** ở bước 1.5–1.6; bản xem thử trong giao diện chưa thay thế thao tác neo.

**1.5. Đo mốc neo của chỗ đặt 1:** tọa độ tâm quay LiDAR (x, y, m) và hướng phía trước của LiDAR (độ, ngược chiều kim đồng hồ từ trục x). Đo hướng bằng thước thẳng đặt dọc theo mặt trước của LiDAR hoặc của xe. Ghi lại cả ảnh chụp.

**1.6. Dựng bản đồ** (lưới 2 cm; vùng lưới phủ hết sa bàn):

```powershell
.\.venv\Scripts\python.exe -X utf8 -m autopark.lidar.map_builder --placement runs\lidar_bench\sa_ban_nha\cho_1.npz --anchor X Y HUONG_DO --placement runs\lidar_bench\sa_ban_nha\cho_2.npz --placement runs\lidar_bench\sa_ban_nha\cho_3.npz --grid -0.2 2.2 -0.2 1.7 0.02 --out runs\lidar_maps\sa_ban_nha
```

Nếu bị từ chối vì ghép không khớp, thêm `--hint K X Y HUONG_DO` (tư thế ước lượng của chỗ đặt K) hoặc ghi thêm một chỗ đặt ở giữa.

**1.7. So với thước:**

```powershell
.\.venv\Scripts\python.exe -X utf8 -m autopark.evaluation.slot_check --map runs\lidar_maps\sa_ban_nha --khe khe.csv --out runs\slot_check\sa_ban_nha
```

Kết quả `ket_qua.md`: mỗi khe được chấm "đúng, tìm thấy", "bỏ sót", "đúng, loại" hoặc "nhận nhầm", kèm sai lệch bề rộng (cm). Ô phần mềm đề xuất thêm được liệt kê riêng: kiểm lại tại chỗ xem có đúng là một khe không. Trong bản tập dượt trên LiDAR mô phỏng, phần mềm đo hẹp hơn thực tế khoảng 2 cm (do lưới 2 cm), tức là nghiêng về phía an toàn.

## Phần 2 – Hướng gá LiDAR trên xe (khoảng 15 phút)

Chỉ cần nếu LiDAR gắn trên xe. Đặt xe sát và song song với một thành thẳng dài (dùng thước thẳng ép vào hông xe để chắc song song), xe đứng yên, ghi LiDAR 15 giây với tên `huong_ga`. Ghi lại: cạnh nào của xe áp vào thành (trái hay phải) và khoảng cách từ hông xe tới thành. Từ bản ghi này tính được góc lệch giữa phía trước của LiDAR và trục xe (công cụ tính sẽ viết sau khi có bản ghi), rồi cập nhật `configs/dinh_vi_lidar_v0.json`.

## Phần 3 – Gá VL53L1X ở hai góc đuôi (khoảng 30 phút)

Theo [hình bố trí](images/bo-tri-cam-bien-goc-duoi.png): cảm biến #3 (đang ở hông trái, XSHUT GPIO18) ra góc đuôi trái, #4 (hông phải, XSHUT nối 3V3) ra góc đuôi phải. Không đổi dây XSHUT hay thứ tự.

1. Gá cao 4–5 cm so với sàn, quay chéo ra sau và ra ngoài khoảng 35° so với hướng lùi, ngửa lên khoảng 13° để mép dưới chùm tia không chạm sàn. Cửa sổ kính không bị thân xe hay dây che.
2. Đo cho cả 4 cảm biến (tính từ tâm trục sau; x hướng tiến, y sang trái): x, y (m), hướng (độ). Cập nhật `configs/tof_mounts_v1.json`.
3. Kiểm từng cảm biến ở trang **Cảm biến ESP32**: đặt một hộp ở khoảng cách đã đo (10, 20, 40 cm) ngay trước cảm biến, số đọc phải lệch không quá khoảng 2 cm. Đặt hộp sát sàn trống phía trước: nếu cảm biến báo khoảng cách tới sàn thì ngửa thêm.
4. Ghi vào `configs/sensor_readiness.json` khi đã gá và kiểm xong.

## Mang về sau buổi đo

- Các tệp `.npz` trong `runs\lidar_bench\sa_ban_nha\` (kể cả `huong_ga`).
- `khe.csv`, ảnh chụp sa bàn từ trên xuống, ảnh vị trí gá từng cảm biến.
- Số đo mốc neo (1.5) và số đo gá cảm biến (phần 3).

Kết quả phần 1 là số liệu thật đầu tiên về tìm ô, đưa được vào báo cáo cạnh kết quả mô phỏng. Kiểu gá ở phần 3 đã được so trong mô phỏng: xem `autopark/evaluation/tof_layout_bench.py` và [VAN_HANH.md](VAN_HANH.md).
