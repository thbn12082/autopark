# Kiểm và tối ưu khi người dùng vắng mặt · 10/12/2026

**Đã kết thúc các lượt kiểm và tối ưu từ xa, còn các giới hạn được ghi rõ bên dưới.** Phạm vi là các việc làm được với Pi đang bật, ESC đã được người dùng xác nhận tắt và người dùng không ở cạnh xe. Không ARM, không phát lệnh chuyển động, không nạp firmware hoặc tự nâng cờ nghiệm thu. Không suy ra xe đứng yên tuyệt đối chỉ từ việc người dùng vắng mặt. Lượt này tiếp nối các thay đổi ngoại tuyến trước đó.

## Độ ổn định thiết bị

| Lượt | Thời gian | ESP32 | ToF / MT6701 | Kết luận |
|---|---:|---|---|---|
| `baseline_soak300` | 300 s | 5.998 mẫu; thiếu 2 số thứ tự; 0 lỗi giải mã/reset | 4/4 ToF hợp lệ ở mọi mẫu nhận; MT6701 0 mm/s | Chưa đạt tiêu chí không mất thông điệp |
| `traced_soak300` | 300 s | 5.997 mẫu; hai khoảng hở cộng 5 số thứ tự; 0 lỗi giải mã/reset | 4/4 ToF có số; MT6701 đứng ở 0 trong dữ liệu | Khoảng hở có trong khung nhận, không chỉ do UI |
| `pi_traced_soak120` | 120 s | Không có khoảng hở; quan sát đạt | Các cảm biến có dữ liệu hợp lệ | Chưa tái hiện được lỗi để định vị nguyên nhân |
| `pi_traced_soak300` | 300 s | 6.000 mẫu; 0 thiếu số, 0 lỗi giải mã/reset | ToF trước 5.995/6.000 khoảng cách hợp lệ, health tốt 5.998/6.000; MT6701 −3…7 mm/s | Đạt tiêu chí quan sát của runner; không phải mọi mẫu đều hợp lệ |

Ở lượt đầu, camera 23,78–23,82 ảnh/s, C1 10,01 vòng/s; khoảng nhận lớn nhất ESP32 188 ms, C1 188 ms, camera 157 ms. Không thêm cờ thiếu áp, quá dòng, ngắt USB hoặc reboot trong từng cửa sổ đo. Hai lượt dài sau có các kiểm thử/đo renderer chạy trên laptop; không coi chúng là đo khi laptop hoàn toàn rảnh.

Số thứ tự giao thức dùng chung cho telemetry và ACK: thiếu 5 số không đồng nghĩa thiếu đúng 5 mẫu cảm biến. Dữ liệu thô được giữ để phân biệt. Trong `traced_soak300`, hai khoảng hở xuất hiện ở giây I/O 23,203 và 53,863, giữa các mẫu bo cách nhau 150 ms. Không có lỗi giải mã, mã trạng thái không hợp lệ hay reset tương ứng. Chưa đủ bằng chứng quy lỗi cho nguồn, dây, USB hoặc firmware.

Hai lượt ghi byte ngay sau cổng USB trên Pi và ở laptop: lượt 120 s có 3.160/3.159 thông điệp, lượt 300 s có 7.594/7.593. Đã đối chiếu toàn bộ **thứ tự và nội dung**: dãy laptop khớp chính xác tiền tố của dãy Pi; mỗi lượt chỉ thêm một thông điệp ở đuôi Pi sau cửa sổ laptop nhận. Cả hai lượt không có khoảng hở nên chưa chứng minh nguyên nhân các lượt trước. Các tệp `/tmp/autopark-readonly-trace-20261210-*.bin` trên Pi là bản ghi chẩn đoán của chính lượt này, không phải dữ liệu lịch sử.

Lượt 300 s cuối có một biến động ngắn quanh giây I/O 229: bốn khung tắt bit range trước, hai trong số đó tắt cả health; thêm một số 30 mm không được tầng đọc coi hợp lệ. Tổng cộng **5 mẫu khoảng cách trước không hợp lệ**, **2 mẫu health không tốt**. Cùng lúc gyro/gia tốc và MT6701 thay đổi nhẹ; không đủ bằng chứng xác định do chạm/rung/gá/dây hay nguyên nhân khác. Ba ToF sau hợp lệ 6.000/6.000; MT6701 −3…7 mm/s và gyro Z −1,776…2,464 °/s. Không gọi đây là đứng yên tuyệt đối hoặc cảm biến đã ổn định lâu dài. Runner cho phép một tỷ lệ nhỏ mẫu không báo, nên `observation_ok=true` không có nghĩa mọi mẫu hợp lệ.

## FSD 3D

`ui/lidar_schematic.py` chọn hai cách giữ lệnh vẽ theo tình huống:

- Quan sát trực tiếp: nhớ hình xe đứng yên; tường C1 mới được xen vào đúng thứ tự độ sâu, không dựng lại xe mỗi vòng.
- Xem trước có xe ảo chuyển động: giữ nhóm tường tĩnh như trước để tránh tăng chi phí khi bản đồ đứng yên.
- Các mặt xe động liền nhau dùng chung trạng thái bút; đặt lại sau nhóm tĩnh hoặc tường. Không giảm số mặt, đổi kích thước, bỏ tường hay đổi kiểm va chạm.

Đối chiếu xen kẽ trên cùng bản ghi, 40 khung/góc nhìn, bỏ năm lượt đầu:

| Góc nhìn | Cảnh LiDAR đổi: trước → sau | Xe ảo chuyển động: trước → sau |
|---|---:|---:|
| Bám sau | 29,39 → 21,98 ms | 16,90 → 16,55 ms |
| Bám cao | 25,43 → 15,68 ms | 15,44 → 15,54 ms |
| Nhìn lùi | 28,36 → 19,95 ms | 16,34 → 16,66 ms |
| Từ trên | 22,27 → 13,01 ms | 16,96 → 16,78 ms |

Cảnh LiDAR thay đổi giảm khoảng 25–42%; chuyển động xe ảo gần như không đổi, có góc tăng nhẹ dưới 2% trong lượt đo. Bản thử áp cache xe cho cả xem trước từng chậm hơn; đã sửa cách chọn cache, giữ số đo bản thử riêng.

Ảnh chuyển động bản cuối trùng từng pixel với bản cũ. Ảnh live khớp từng pixel với renderer đối chứng vẽ riêng từng mặt; so với cache cũ có sai khác nhỏ ở vài điểm biên do đường vẽ QPicture (max 54 mức kênh, trung bình lớn nhất 0,00252 trên thang 0–255). Không gọi ảnh live trước/sau là trùng pixel. Các kiểm che khuất, DPI, cắt vùng vẽ, đổi tường và mục tiêu đều giữ điều kiện kiểm hình ảnh.

147 ca kiểm liên quan đạt sau sửa cách chọn cache. Ca mới ban đầu lỗi do fixture truyền `numpy.bool` sang Qt; đã đổi sang `bool`, giữ XML lỗi. Các assertion về cache cũ được cập nhật theo phạm vi cache mới, đồng thời thêm đối chiếu ảnh độc lập khi tường biến mất/thay đổi; không bỏ kiểm ảnh hoặc nới dung sai.

Hai lượt giao diện trên Pi thật, mỗi góc nhìn 20 s, đều nhận dữ liệu mới và đóng sạch. Trung vị riêng phần vẽ mặt trong FSD 3D ghi nhận 23,39 → 16,92 ms. Không coi đây là thử A/B cùng đầu vào: C1 là live và nhịp timer Windows giữa hai lượt khác nhau. Vẫn có một nhịp heartbeat trên 100 ms ở FSD 2D và FSD 3D trong mỗi lượt. Không tuyên bố đạt 60 FPS hoặc hết khựng. Bộ hồi quy FSD/kết nối mở rộng: 286 ca, 0 lỗi, 0 error, 0 bỏ qua; nguồn không đổi trong lượt kiểm.

## Điều khiển gần điểm dừng

Đã thử thêm ứng viên trong runner riêng: chặn ga bò theo cận phanh, lượng tử lệnh xuống bước 1 mm/s và giữ dừng khi lệnh nhỏ hơn bước biểu diễn, kiểm dung sai tư thế hiện có.

| Mô hình | Controller hiện tại | Ứng viên |
|---|---|---|
| 42 điều kiện thẳng/cua/lùi/đổi chiều, trễ và lượng tử | 42/42 đạt; vượt cận lệnh tối đa 24,13 mm | 42/42 đạt; không vượt cận lệnh; sai số cuối tối đa 11,34 mm |
| 36 điều kiện thêm vùng chết tốc độ **giả định** 10–30 mm/s | 36/36 kết thúc | Chỉ 6/36 kết thúc, 30 timeout |

**Không nhận ứng viên vào app.** Ngoài thất bại với vùng chết, nó có thể dừng trước dải `stop_distance=10 mm` dù còn trong dung sai tư thế 30 mm; không âm thầm đổi ý nghĩa dải dừng để làm kiểm đạt. Vùng chết giả định không phải số đo ESC. Controller, các ngưỡng dừng/đổi chiều và firmware giữ nguyên. Cần đo ngưỡng ga, quãng phanh và độ trễ thật trước khi chọn luật tiếp cận cuối phù hợp; lượt đứng yên không cung cấp được các đại lượng đó.

## Dữ liệu và hiệu chuẩn

- Đã tìm metadata tên tệp/thư mục cần thiết trên `/home/xe`, `/media`, `/mnt`: 275 mục, không bị cắt ngắn, không tìm thấy các bản ghi/manifest gốc cho tám test lịch sử. Các thư mục môi trường/cache được bỏ qua và ghi trong báo cáo; không khẳng định đã tìm mọi thiết bị lưu trữ ngoài hệ thống.
- Đã ghi một bản C1 mới, lưu riêng; không thay bản ghi tháng 9. Phân tích 2.972 vòng sau bỏ khởi động: chênh khoảng cách giữa tia lệch góc <0,1° có trung vị 1,00 mm, p90 3,75 mm; độ lệch chuẩn theo ô 0,5° sau khử dốc có trung vị 0,79 mm. Đây là độ lặp trong cảnh quan sát, không phải sai số tuyệt đối so với mốc chuẩn.
- MT6701 giữ 0 trong hai lượt 300 s đầu và lượt 120 s; lượt cuối có biến động −3…7 mm/s như mô tả trên. Chưa xác nhận dấu/tỉ lệ quãng đường hoặc đáp ứng khi bánh quay. Không suy hiệu chuẩn từ việc đọc được I²C.
- Các bước chuẩn bị và mốc đo đã có trong [kế hoạch hiệu chuẩn](KE_HOACH_HIEU_CHUAN_20261210.md). Chụp bảng camera đúng mode, kiểm mốc sàn, đẩy xe đúng quãng đường, đo góc lái/phanh và tự đỗ thật cần người ở cạnh xe; không thực hiện trong lượt này.

## Bằng chứng và việc chốt

Thư mục `runs/unattended_full_20261210/` giữ trạng thái công việc, nguồn trước, báo cáo/byte thô, benchmark, ảnh, ma trận controller và XML. Các phiên đo đã đóng và nhả cổng; không có lượt kiểm còn chạy. `final_audit.json` đối chiếu nguồn và bằng chứng; `completion.json`/`publish.json` ghi kết quả chốt và xuất bản.

Tổng hợp theo định danh từ lượt Python đầy đủ trước đó, nhóm planner-budget/host/GPU/QEMU và lượt FSD cuối: **3.421 đạt, 8 bỏ qua vì thiếu dữ liệu gốc**. Đây là tổng hợp các lượt với nguồn được đối chiếu, không phải một lượt full mới. 448 tệp nguồn/test/tool được kiểm hash; 47 tệp cấu hình/hiệu chuẩn/controller khớp bản trước, nguồn firmware dùng để kiểm host/QEMU không đổi. Kiến trúc 0 vi phạm. Các ca từng lỗi và số đo chưa đạt được giữ lại.

Các công việc cần thao tác vật lý vẫn chưa đạt: mốc quãng đường, góc lái, ngưỡng ga/phanh, bảng camera đúng mode và tự đỗ thật. Còn theo dõi khoảng hở thông điệp, biến động ToF trước và nhịp UI trên 100 ms; không xem hoàn tất công việc từ xa là nghiệm thu toàn hệ thống.
