# Đối chiếu ô đỗ với bản đồ LiDAR

Đây là bài đánh giá tìm ô trên sa bàn, độc lập với [thử tiến thẳng 50 cm](FSD_C1_50CM.md).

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
- Hoặc LiDAR còn trên xe qua Pi: trang **Bản đồ LiDAR**, kết nối và bấm ghi vị trí 15 giây khi xe đứng yên. Trang dùng phiên Quan sát xe hiện có, tự lưu và thêm bản ghi khi đủ dữ liệu. Lặp từng chỗ bằng tay. Ghi lại tên tệp nếu tiếp tục dựng bản đồ **có mốc neo thật** ở bước 1.5–1.6; bản xem thử trong giao diện chưa thay thế thao tác neo.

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

Hướng gá hiện tại được ghi trong [hồ sơ đo C1](measurements/c1_mount_20261213.json).
