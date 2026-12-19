# Kiểm tra điều khiển tiến lùi qua nhiều cung ngày 19/12/2026

**Trạng thái**  Đã kiểm tra bằng phần mềm. Chưa thử trên sàn với phiên bản này. Bản dựng dùng cấu hình của dự án tại lúc đóng gói, gồm trần ga khởi hành 90% và trần bù khi đang bám 80%. Hai con số này là giới hạn lệnh trong dải ga của bo. Tốc độ thực do C1 ước lượng.

## Điều gì đã thay đổi?

1. Khi xe chạy nhanh hơn tốc độ đặt trên cung, bộ ga hạ từng nấc theo phản hồi bo và thời gian đáp ứng. Đọc lại cùng một vòng C1 không làm giảm nhiều nấc liên tiếp. Nhánh hãm vẫn có ưu tiên cao hơn nhánh giữ lực kéo. Đường thẳng dùng điều tốc tỷ lệ để tránh bò quá lâu.
2. Khi xe hụt đà, một mẫu C1 được đọc lại không được tính như hai lần xác nhận. Hai lần đo độc lập phải khớp vị trí, tiến độ, góc lái và chiều di chuyển. Bộ điều khiển chỉ ghi nhận đã dùng lần bù khi gói bù được gửi thành công. Nếu xe vẫn đứng yên, chương trình dừng.
3. Tại điểm nối cung, bộ bám xét cả vị trí gốc và dự báo khi xe đã hãm và dừng trong dung sai. Khi cần chỉnh hướng trên chặng sau, bộ bám vẫn kiểm độ cong cho phép và quãng đường khả dụng. Quy tắc đi trùng đoạn thẳng chỉ áp dụng cho đoạn thẳng. Khi vào cung tiến giữa hai chặng lùi, bộ bám tính thêm thời gian servo đi tới góc yêu cầu.
4. Trước khi phát ga ngược chiều phải có xác nhận ga 0, đủ thời gian trung tính, xe đứng yên, phản hồi lái khớp và vòng C1 mới. Khi quá trình lấy đà bị gián đoạn bởi WAIT, mất xác nhận ga 0 sẽ hủy cặp mẫu đang chờ. Mất C1, lệnh dừng và vật cản vẫn chặn chuyển động.

## Bằng chứng

- Dùng `python -B -m tools.audit_c1_legs` từ gốc dự án để đọc lại các tệp `build/field*/actual/*.json`. Trong 48 tệp có 37 lượt nhiều chặng. Cả 37 đều chưa đổi dấu ga trên bo. Trong nhóm 22 lượt thiếu tiến độ, 14 lượt còn lệnh lùi, 7 lượt đã nhả ga, 1 lượt đang chờ C1.
- Với bản ghi 13:49:08, phát lại các mẫu bằng `tools.compare_real_throttle.compare` cho một lần bù trên vòng C1 có mốc 166,813 giây. Hai gói 2340 và 2341 cùng thuộc lần bù đó. Chương trình sau đó dừng vì các mẫu ghi sẵn vẫn báo đứng yên. Phát lại chỉ cho biết thuật toán trả lệnh nào với số đo cũ.
- Bộ `tests/test_c1_combined_arcs.py` có 4 ca tiến–lùi hoặc lùi–tiến–lùi theo hai bên và 8 ca luân phiên ba chặng có trễ quét 60 ms. Tám ca này dùng C1 giả 10 Hz, hệ số lái trái/phải theo chiều chạy và bảng tải lăn của xe. Kích thước chặng là 40, 35 và 37 cm. Bộ chấm kiểm tra vị trí và hướng thật của mô hình, chuỗi dấu ga, quãng trung tính và trạng thái DISARMED.
- Tám ca trễ dùng mô hình động cơ giả có ma sát lúc khởi hành. Kết quả trong lần thử ở Windows có sai số vị trí 2,82–3,30 cm và sai số hướng tuyệt đối lớn nhất 4,54°. Đây chưa phải phép đo lực kéo, tốc độ bánh hay quãng trôi thực tế.
- Bộ `tests/test_c1_direction_interlock.py` kiểm tra hai chiều, góc lái chưa khớp, tuổi dữ liệu, ngắt xác nhận, đứng yên sau bù và cách xử lý mẫu lặp.

## Kết quả của gói AutoPark-C1-legs

- Windows có 354 bài đạt ở nhóm kiểm tra chính. Năm bài tìm kiếm trên lưới C1 thiếu mô-đun thích hợp trên Windows đã đạt khi chạy trên ARM64 qua QEMU.
- ARM64 chạy qua QEMU nạp đủ 27 mô-đun biên dịch. Có 56 bài đạt trong nhóm điều khiển, gồm một ca tiến rồi lùi và một ca lùi, tiến rồi lùi với dữ liệu quét trễ. Cộng năm bài tìm kiếm ở trên là 61 bài. Một số bài trùng với nhóm Windows.
- Đã kiểm tra nội dung gói bằng `tools.pi_arm64.verified_payload`. Cả hai gói có cùng 374 tệp nguồn theo mã băm. Mã SHA-256 của gói ARM64 là `637d0c78e3ba154170a133d090dbd4ffb7a351b047447e6aba4191d0b268d60d`.
- Nhật ký trong `build/legs6` gồm `done.log`, `qemu-final.log`, `qemu-walls.log` và `legacy-final.log`. Gói mã nguồn cho Pi chứa các mô-đun và bộ thử mà chương trình đóng gói chọn. Để chạy toàn bộ lệnh Windows bên dưới, dùng thư mục dự án gốc.

## Phạm vi kiểm thử

```powershell
.venv/Scripts/python.exe -B -m pytest -o addopts="" -q -p no:cacheprovider tests/test_c1_combined_arcs.py tests/test_c1_direction_interlock.py tests/test_fsd_forward_cusp.py tests/test_fixed_map_legs.py tests/test_c1_map_session.py tests/test_fsd_c1_drive.py tests/test_throttle_steps.py tests/test_c1_pose_handoff.py tests/test_c1_cusp_lag.py tests/test_cruise_real_loss.py tests/test_optimized_c1_pi.py tests/test_c1_launch_lag.py tests/test_pi_controller.py tests/test_pi_turn_drive.py tests/test_pi_kernels.py tests/test_cpp_parking.py tests/test_pi_wall_kernel.py
```

Ba tệp `test_corner_throttle_loss.py`, `test_fsd_curve_response.py` và `test_fsd_steering_load.py` còn 116 ca lỗi và 55 ca đạt. Danh sách ca lỗi của ba tệp trùng với lần kiểm tra trước sửa. Có 100 ca gọi thuộc tính hoặc hàm cũ như `reverse_curve_fraction` và `_curve_drop`. Các lỗi khác gồm dữ liệu đầu vào thiếu, mức ga kỳ vọng cũ và hai tình huống giả lập lực cản cao. Một ca dừng vì vật cản và một ca dừng vì thiếu tiến độ. Không gỡ điều kiện dừng để ép hoàn tất.

## Điều cần xác nhận trên xe

Bản ghi nghiệm thu cần thể hiện từng chặng thực sự có chuyển động đúng chiều theo C1, bo trả về ga 0 giữa hai chiều, sau đó có số chặng mới và ga đổi dấu. Cần kiểm tra sai số ở đích, trạng thái DISARMED và phản hồi ga 0 cuối lượt. Nếu có lệnh lùi mà C1 vẫn đứng yên, cần đối chiếu chuyển động bánh xe độc lập với phản hồi của bo. Phản hồi ga trên bo không đo trực tiếp lực kéo.
