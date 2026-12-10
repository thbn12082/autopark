# Rà soát khi ESC tắt · 10/12/2026

**Đã sửa phần mềm, chạy mô phỏng và đo chỉ đọc qua Pi. Chưa cho xe chạy trên sàn.** Không ARM, gửi ga/lái hoặc nạp lại firmware trong đợt này; bo giữ bản thử ga thấp 1.5.

Báo cáo này ghi lượt ESC tắt. Lượt tiếp theo đã thử ga trên gá khi người dùng báo bật ESC: [kết quả mới](THU_BAN_VA_WIFI_20261210.md); chưa xác nhận được chuyển động đủ để hiệu chuẩn vận tốc.

**Đính chính vị trí ToF sau lượt này:** xem [bảng gán mới](GAN_VI_TRI_TOF_20261210.md). Tên ToF trong các số đo lịch sử dưới đây là nhãn cũ theo kênh trên dây; kênh 0x31 ghi “giữa đuôi” lúc đó thực tế là góc đuôi phải. Không dùng nhãn cũ để kết luận hỏng cảm biến ở vị trí giữa đuôi.

**Cập nhật camera sau lượt này:** đã sửa cách xử lý gói rỗng; [cả bốn camera + C1 + ESP32 chạy đủ 120 s](ON_DINH_CAMERA_20261210.md). Giữ các kết quả thất bại bên dưới làm lịch sử; không còn coi chúng là trạng thái phiên bản mới.

## Những gì đã sửa

| Phần | Trước → sau |
|---|---|
| Quãng đường MT6701 trên laptop | Đổi dấu giữa hai mẫu làm triệt tiêu một phần tổng quãng đường → cộng riêng hai phần tiến/lùi. Mẫu cũ bị đảo thứ tự và NaN/Infinity không được cộng lại hoặc làm hỏng tổng. Quãng đường có dấu vẫn giữ đúng chiều. |
| Công cụ thử motor | Một lần nhận nhiều mẫu chỉ kiểm mẫu cuối → kiểm từng mẫu; vượt tốc độ, mất số đo, sai chiều, lỗi bo hoặc vượt trần ga đều dừng lượt thử. Lỗi trong đoạn giảm tốc vẫn được giữ trong kết quả dù sau đó bánh đứng yên. |
| Kiểm trước START | Nhận diện rõ firmware 1.5 là bản thử bàn; app thông thường không được ARM/START. Không coi bản ga thấp là đã sẵn sàng chạy thật. |
| Tìm đường | Đích gần thẳng qua khe hẹp được thử Hybrid A* mịn trước. Vẫn kiểm vùng quét thân xe và mô phỏng bám đường; không giảm lề hoặc nới dung sai đích. |
| Đo cả cụm | Có chế độ chẩn đoán một camera + C1 + ESP32, ghi rõ phạm vi; không đánh đồng kết quả này với bốn camera. Thông báo lỗi MPJPEG có thêm loại và chiều dài gói ảnh. |

Firmware MT6701 được đối chiếu với bản build đã nạp: cùng mã nguồn. Bộ kiểm C++ bao gồm góc đi qua 0°, đảo chiều, lỗi I²C, nhảy góc, khoảng trống mẫu và đồng hồ quay vòng. Không đổi hệ số bánh hoặc tự đóng vòng tốc độ.

Giao thức hiện truyền tốc độ, chưa truyền tổng số đếm góc. Quãng đường trên laptop là tích phân tốc độ theo đồng hồ bo; không suy bù đoạn mất dữ liệu và không thay phép đối chiếu bằng thước.

## Đo thật khi đứng yên

| Lượt | Kết quả |
|---|---|
| Riêng ESP32, 30 s | 600/600 mẫu tốc độ hợp lệ, đều 0 m/s; nhịp bo 50 ms; không lỗi bo, mất khung hoặc lỗi truyền. |
| Một camera + C1 + ESP32, 120 s | Đạt tiêu chí quan sát: camera trước 23,78 hình/s; C1 10,01 vòng/s; ESP32 20,01 mẫu/s, 2401 mẫu, không mất/lỗi/reset. |
| MT6701 trong lượt 120 s | 2401/2401 mẫu hợp lệ, đều 0 mm/s. Chỉ chứng minh đọc ổn định khi đứng yên. |
| BNO085 | 2401/2401 mẫu hợp lệ; gyro Z −0,229 đến +0,115 °/s. Chưa đối chiếu góc chuẩn. |
| VL53L1X trước | 639–653 mm, 2401/2401 mẫu hợp lệ. |
| VL53L1X giữa đuôi | Health khỏe 2401/2401, nhưng **0/2401 khoảng cách hợp lệ**. Chưa kết luận hỏng; không coi vùng sau là trống. |
| VL53L1X góc sau trái / phải | Trái 84–91 mm; phải 72–79 mm. Mỗi kênh 2401/2401 mẫu hợp lệ. |
| Nguồn và nhả thiết bị | Pi không báo thiếu áp/throttle, không thêm sự kiện quá dòng hoặc mất USB; không còn cổng bị công cụ giữ ở cuối đợt. |

**Đính chính mới nhất từ người vận hành: camera đã được cấp nguồn riêng.** Thông tin trước đó “chưa cấp nguồn riêng” đã được thay thế. Kiểm lại đồng thời bốn camera vẫn chưa đạt: lượt cả cụm dừng lúc khởi động do camera 3 gửi gói ảnh dài 0; chưa bắt đầu được phép đo 120 s.

Thu trực tiếp trên Pi trong 5 s, không qua giao diện/Wi-Fi để xử lý ảnh: camera 1, 2, 4 đều có 119/119 gói ảnh không rỗng; camera 3 (`/dev/video4`) có 5 gói không rỗng và 114 gói rỗng trong 119 gói. Pi không báo thiếu áp/throttle, không thêm ngắt USB hoặc quá dòng. Chưa kết luận hỏng camera hoặc xác định nguyên nhân nguồn/USB. Bằng chứng mới: `runs/camera_recheck_20261210/`.

Đối chiếu ngay sau đó, mở riêng camera 3 ở cùng độ phân giải: 119/119 gói không rỗng trong 5 s. Hiện tượng ở lượt kiểm này chỉ xuất hiện khi chạy đồng thời; chưa có cơ sở kết luận camera 3 hỏng. Các thiết bị đã được nhả sau phép đo.

Lưu kết quả đo trước đó: hai lần đầu dừng ở camera số 4 với lỗi gói ảnh; lượt chẩn đoán tiếp theo gặp camera số 4 ngừng cập nhật. Từng camera mở riêng đều có ảnh. Khi thu trực tiếp đồng thời trên Pi, có camera phát `Content-length: 0`, một camera khác xen kẽ khung rỗng. Không dùng các kết quả này để kết luận hư camera. Cờ nguồn Pi không đo điện áp từng camera.

Đã thử yêu cầu 15 fps nhưng driver vẫn trả 30 fps, rồi đặt lại 30 fps. Không hạ độ phân giải, đổi hiệu chuẩn camera hoặc bỏ qua khung lỗi để báo đạt.

## Mô phỏng và thời gian tìm đường

**44/44 ca đạt**: 30 hoàn tất, 6 từ chối đúng yêu cầu, 8 dừng đúng điều kiện. Thêm hai ca khe hẹp thay đổi hình học theo seed 7 đều đạt.

| Ca khe hẹp | Trước sửa | Sau sửa | Sai số sau sửa |
|---|---:|---:|---:|
| Qua cửa, lệch trái 15 mm | 5,141 s | 0,345 s | 1,67 mm / 0,34° |
| Qua cửa, lệch phải 15 mm | 5,132 s | 0,338 s | 6,29 mm / 4,11° |

Dung sai của hai đích vẫn **30 mm / 5°**. Ca phải đạt dung sai này nhưng chưa đạt mục tiêu phụ 4°; với khe hẹp đã kiểm chứng, phần mềm trả đường đạt yêu cầu ngay thay vì dùng hết thời gian để cố cải thiện mục tiêu phụ. Đây là thay đổi thứ tự và điều kiện kết thúc tìm kiếm, không phải thay đổi dung sai nghiệm thu.

Toàn bộ lượt cuối: thời gian tìm đường trung vị 0,252 s, lớn nhất 1,233 s. Đây là thời gian trên laptop trong đợt đo, không phải bảo đảm cho mọi bản đồ. Replay ca khe hẹp và ca mất/hồi phục dữ liệu khớp toàn bộ mẫu, sai khác số học 0; khôi phục dữ liệu không tự chạy lại.

Trên bản quét C1 mới, ba đích thử (tiến 15 cm, lùi 15 cm, chéo sau trái) đều bị từ chối `GOAL_INVALID` vì thân xe tại đích giao vật cản bản đồ. Không gọi đó là lỗi tìm đường và không xóa vật cản để ép có đường. Bản đồ chỉ có tọa độ tương đối, gá C1 chưa nghiệm thu.

## Chưa thể nghiệm thu khi thiếu thao tác vật lý

- Tỉ lệ quãng đường MT6701, vận tốc có tải và quãng dừng trên sàn; thử motor với firmware 1.5 vẫn chưa làm.
- Khoảng cách chuẩn và tọa độ/hướng gá ToF; cần vật chuẩn cho kênh giữa đuôi.
- Khoanh vùng đường camera/USB khi mở đồng thời; không tiếp tục giả định người vận hành chưa cấp nguồn riêng.
- Góc bánh thật, dấu/trục IMU và mốc định vị LiDAR.

Sáu cờ `ready` cảm biến vẫn false. Preflight ghi 12 mục chưa đạt và 2 cảnh báo, gồm bản thử bàn, hiệu chuẩn và định vị/bản đồ. Tab cảm biến đã cập nhật quan sát ngày 10/12; bằng chứng bốn camera ngày 08/12 được giữ và ghi rõ là lịch sử.

## Bằng chứng

`runs/esc_off_audit_20261210/`: dữ liệu đứng yên, log các lượt bốn camera bị lỗi, gói ảnh chẩn đoán, lượt một camera 120 s, bản quét C1, hai bộ mô phỏng trước/sau, replay, XML kiểm thử và `completion_audit.json`. Giữ cả log kiểm thử lỗi ban đầu; không thay chúng bằng kết quả chạy lại.

Hai chương trình C++ chạy lại đạt: 977 kiểm tra vector và 1702 kiểm tra profile ga thấp. Đây là kiểm chứng phần mềm, không phải số mẫu chạy xe thật.

Kết quả cuối của **720 kiểm thử Python: đều đạt, không bỏ qua**. Lượt toàn bộ đầu đạt 718/720; hai bài giao diện còn đòi nội dung lịch sử 05/12 được cập nhật theo quan sát 10/12, sau đó cả nhóm 39 bài cảm biến/giao diện đạt. `tests_final_summary.json` đối chiếu kết quả mới nhất từng bài, không cộng trùng các lần chạy.
