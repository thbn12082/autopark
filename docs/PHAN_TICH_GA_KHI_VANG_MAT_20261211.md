# Phân tích ga khi người vận hành vắng mặt · 11/12/2026

**Đã hoàn tất phần phân tích và chuẩn bị phần mềm. Không chạy motor, không nạp firmware, không đổi hệ số hiệu chuẩn hoặc readiness trong phiên này.** Xác nhận nguồn gần nhất: ESC tắt, Pi bật. Firmware trên xe vẫn là 1.6, hash `02c7cd3fbb794b0c0ec115b1ce804277f97e37254975bbda53706e843b46676b`.

Giữ nguyên kết quả [hiệu chuẩn có người vận hành](HIEU_CHUAN_CHUYEN_DONG_20261211.md): MT6701 +1, 220980 µm/vòng; kiểm độc lập sai số tối đa 5,85 mm trên 1 m; ESC −1; góc lái tối đa 25,8° đã chốt. Ngưỡng ga có tải và phanh trên sàn vẫn chưa nghiệm thu.

## Đã sửa và kiểm

| Phần | Thay đổi | Bằng chứng / giới hạn |
|---|---|---|
| Dừng khi tăng tốc nhanh | Thêm `safety/speed_guard.py`, dự báo tuyến tính tới nhịp báo tiếp theo; áp vào công cụ thử bàn | Chốt phụ ngoài giới hạn tốc độ đo. Dùng đồng hồ lấy mẫu ESP32, không lấy giờ nhận gói để tính gia tốc |
| Nhịp đọc khi thử bàn | Mặc định công cụ yêu cầu 20 ms (50 Hz), có lựa chọn 50 ms | HELLO chỉ đổi nhịp của phiên; không đổi firmware hoặc kết nối của app thường |
| Thời gian xác nhận | Trước ARM cần ít nhất 200 ms đứng yên; chuyển động và sau STOP cần ít nhất 100 ms trên đồng hồ bo | Khi 50 Hz: tối thiểu 11 mẫu trước ARM, 6 mẫu chuyển động/dừng. Không dùng ba mẫu nhanh để thay cửa sổ thời gian cũ |
| Báo cáo không quay | Tách mẫu khi cấp ga và mẫu sau STOP; phân biệt toàn 0 với chuyển động quá ngắn | Vẫn giữ điều kiện đạt; không đổi các báo cáo lịch sử thành đạt |
| CRC khởi tạo | Công cụ hiệu chuẩn giữ tổng CRC, CRC trước khi HELLO xong và phần tăng trong thu riêng | Không bỏ lỗi phiên, giá trị sai hoặc số thứ tự thiếu; metadata không nhất quán bị từ chối |
| Nhật ký | Ghi từng dòng ngay; lưu thời gian lệnh, bộ đếm parser/phiên cuối | Tổng parser có thể gồm khung dở lúc mở cổng; không suy đó là lỗi trong lúc ga |

Chủ sở hữu trạng thái: `application/motion_bench.py` quản lý phiên thử và đóng I/O; `safety/speed_guard.py` chỉ tính toán trên dữ liệu; `application/calibration.py` vẫn được bộ lọc dây giới hạn HELLO/PING. Không thêm quy tắc điều khiển vào widget.

## Phát lại log và mô phỏng

Trên log `forward_1440_01`, chốt dự báo phát hiện nguy cơ ở số đo **0,113 m/s**, sớm hơn thời điểm STOP đã ghi khoảng **63 ms**. Gia tốc tính trên hai mốc đồng hồ bo cách 50 ms; có các gói đến cùng lô và trùng giờ nhận. Dùng giờ nhận để lấy hiệu thời gian sẽ sai.

Đây chỉ là **phát lại quyết định có tính nhân quả**, không phải phép thử mới. Vết tốc độ sau điểm STOP giả định vẫn là vết gốc; không khẳng định đỉnh thật sẽ giảm từ 0,33 m/s xuống mức nào. Chốt cũng yêu cầu dừng ở ba lượt khác chưa vượt 0,15 m/s trong vết gốc. Nó bảo thủ hơn và cần kiểm có người giám sát.

Quét **324 ca mô phỏng**: 54 mô hình giả định × hai chiều × ba phương án. Dải giả định gồm vùng chết 70/95/110 phần nghìn, trễ cơ cấu 20/80/150 ms, mức tốc độ tương đương ở toàn effort 2/6/10 m/s và gia/giảm tốc 1,5/3 m/s². Đây không phải số đã đo trên xe. Mô hình thật được phép vượt giới hạn lệnh để không che quá tốc độ bằng kẹp mô phỏng.

| Phương án | Ca đạt tiêu chí bám đặt 0,05 m/s | Đỉnh tốc độ thật trong mô hình |
|---|---:|---:|
| Mạch hở + chốt giám sát | 12/108 | 0,323 m/s |
| PI hiện có + chốt giám sát | 12/108 | 0,510 m/s |
| PI giảm hệ số + chốt giám sát | 24/108 | 0,480 m/s |

**Không chọn bộ PI nào để nạp xe.** Dải mô hình chưa được hiệu chuẩn, có trường hợp không đạt được tốc độ đặt trong trần effort hiện có, và độ trễ vẫn có thể gây vọt sau STOP. Không bù vùng chết hoặc mở vòng kín từ phép quét này. Mô phỏng chưa có trạng thái phanh/lùi riêng của ESC.

## Một nghi vấn phần cứng cần xác nhận khi quay lại

[Hướng dẫn chính hãng Hobbywing, mục 03 ESC Setup](https://www.hobbywing.com/en/uploads/file/20240315/e8525a6a27f4e1dcbe3af554c06deac0.pdf) mô tả:

- **F/B/R:** nhánh ngược có trình tự phanh, về trung tính rồi mới lùi; công suất tối đa tiến/lùi không đối xứng.
- **F/R:** đổi chiều trực tiếp và có drag brake mạnh tại trung tính.
- QuicRun 1060 chọn chế độ bằng jumper **Mode**; hàng **Batt** chọn loại pin và ngưỡng bảo vệ nguồn.

Chưa biết vị trí jumper trên chiếc ESC đang gắn. Đảo dấu PWM để khớp chiều bánh không loại bỏ trạng thái phanh/lùi nội bộ. Vì vậy cần **đọc đúng vị trí Mode và loại pin đang đặt** trước khi tiếp tục khớp bảng ga; không tự đổi jumper hoặc kiểu pin. Chế độ F/B/R có thể giải thích một số nhịp không đi ngay, nhưng dữ liệu hiện tại chưa chứng minh đó là nguyên nhân.

PDF gốc, hash nguồn và ảnh trang đã kiểm nằm trong `runs/unattended_motion_20261211/sources/`. Không suy nguồn ESC đủ điện từ cờ nguồn Pi: điện áp động lực chưa được đo trong log.

## Kiểm chỉ đọc và kết thúc

- Phiên đọc 10 s: **200 mẫu**, toàn bộ DISARMED, tốc độ/ga 0, không mất/lỗi gói.
- Phiên yêu cầu 20 ms: **999 mẫu trong 20 s**, các khoảng đồng hồ bo đều 20 ms, tương ứng **50 Hz**. Tốc độ/ga 0, không mất/lỗi gói. Chỉ HELLO/PING, không ARM.
- **279 kiểm thử liên quan đạt**; kiểm kiến trúc **0 vi phạm**. Không cộng 324 ca mô hình thành kiểm thử phần cứng đạt.
- Firmware, hệ số MT6701, chiều ESC, góc lái và sáu cờ readiness giữ nguyên. Các log đo có người vận hành vẫn giữ nguyên, kể cả lượt hỏng và xác nhận muộn.

Hồ sơ: `runs/unattended_motion_20261211/guard_replay.json`, `speed_control_stress.json`, `read_only_50hz_01/summary.json`, `final_related_tests.xml` và `final_audit.json`.

Khi có người vận hành: ưu tiên đối chiếu **Mode/Batt của ESC**, sau đó thử lại nhịp nhỏ với bộ ghi 50 Hz và chốt mới. Không cần đo lại mốc MT6701 hoặc góc lái 25,8° nếu gá không thay đổi. Chưa chạy/đo phanh trên sàn ở trạng thái hiện tại.
