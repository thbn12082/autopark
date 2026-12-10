# Tối ưu xử lý hiệu chuẩn camera · 10/12/2026

Đã tối ưu **bước tinh chỉnh ngoại tham** và **lớp hướng dẫn khi chụp nội tham**. Nội tham/ngoại tham đang dùng trên xe giữ nguyên. Phép kiểm dùng ảnh gốc đã lưu; chưa đo lại gá camera hoặc sai số trên sàn của xe hiện tại.

## Mã đã cải thiện

- `perception/extrinsics_calib.py`: dùng Jacobian giải tích của phép chiếu fisheye thay cho sáu lần nhiễu tham số mỗi vòng. K/D cố định; hàm vẫn cực tiểu sai số điểm ảnh, giữ kiểm điểm sau camera và các tiêu chí từ chối. Dừng ngay khi bước cập nhật nhỏ hơn ngưỡng tư thế 1e-12 đã có.
- `ui/calib_app.py`: giữ lớp chấm góc đã chụp và số lượng góc theo ô lưới; tính lại khi thêm/xóa ảnh, đổi phiên hoặc kích thước ảnh. Ảnh camera và góc bảng hiện tại vẫn cập nhật mỗi khung.

Thứ tự cột đạo hàm được đối chiếu với [mã nguồn OpenCV fisheye](https://github.com/opencv/opencv/blob/4.x/modules/calib3d/src/fisheye.cpp) và kiểm sai phân trung tâm trên OpenCV 5.0.0 đang cài. Không thêm thư viện hoặc thay mô hình camera.

## Đo trước/sau trên quan sát từ ảnh thật

Các lượt chạy xen kẽ cũ/mới trên cùng máy, bỏ năm lượt đầu. Bảng dưới là trung vị thời gian **hàm tinh chỉnh pose** trên toàn bộ góc dò được của mỗi camera, không phải thời gian cả quy trình dò bảng/hiệu chuẩn:

| Camera | Số điểm | Trước | Sau | Tăng tốc |
|---|---:|---:|---:|---:|
| 1 | 31 | 0,801 ms | 0,178 ms | 4,5 lần |
| 2 | 42 | 0,641 ms | 0,170 ms | 3,8 lần |
| 3 | 24 | 1,185 ms | 0,159 ms | 7,5 lần |
| 4 | 24 | 0,464 ms | 0,153 ms | 3,0 lần |

Sai khác sai số từng điểm lớn nhất dưới **0,000000084 px**; RMS cuối tương đương. Đây là tăng tốc xử lý, không chứng minh độ chính xác vật lý tăng tương ứng.

Lớp hướng dẫn nội tham với 22–33 ảnh chụp: **5,97–7,51 ms → 2,49–2,53 ms**, nhanh khoảng **2,4–3,0 lần**. Ảnh trước/sau trùng từng pixel trong các cảnh đã đo. Không gọi số này là FPS toàn giao diện hoặc tốc độ bộ dò bảng.

## Kiểm chất lượng dữ liệu hiện có

Đã dò lại 106 ảnh nội tham, khớp lại các ảnh được dùng trong kết quả cũ và tái kiểm 12 ảnh ngoại tham theo đúng kích thước xe/tờ in lưu trong provenance. Cả bốn ngoại tham vẫn đạt bộ tiêu chí hiện có; không ghi chúng thành một lượt đo mới trên xe.

| Camera | RMS nội tham tái lập, 640×480 | RMS trên ảnh giữ riêng | RMS ngoại tham tái lập |
|---|---:|---:|---:|
| 1 | 0,136 px | 0,134 px | 0,378 px |
| 2 | 0,191 px | 0,309 px | 0,661 px |
| 3 | 0,143 px | 0,154 px | 0,349 px |
| 4 | 0,130 px | 0,125 px | 0,650 px |

Tập kiểm giữ mỗi ảnh thứ năm trong danh sách ảnh đã được chọn ở lần hiệu chuẩn cũ: 5–6 ảnh/camera không dùng để khớp K/D của phép kiểm này. Tư thế bảng của từng ảnh kiểm vẫn được giải trên ảnh đó; cách chia và việc chọn ảnh trước đây chưa tạo thành bộ nghiệm thu hoàn toàn độc lập. Camera 2 có một sai số điểm lên đến **3,40 px** trên tập kiểm, cần chú ý khi chụp mới.

Nội tham khớp lại gần như trùng bản cũ: sai khác phép chiếu lớn nhất trên lưới kiểm dưới 0,000002 px. Tính lại cùng dữ liệu hiện có không mang lại cải thiện độ chính xác đáng kể.

## Phần còn cần đo thật

Camera live dùng **1280×720**, hiện suy từ nội tham **640×480** với tỉ lệ 1,5 và vùng cắt giữa. Hai dải biên mở rộng chưa được chụp bảng trực tiếp. Góc tia đã có bảng chỉ khoảng **34,5–41,5°**; các góc ảnh live có thể lớn hơn, một số còn nằm ngoài miền mô hình hợp lệ. Giá trị RMS/acceptance kế thừa trong tệp suy mode thuộc dữ liệu gốc, không chứng minh độ chính xác toàn ảnh 1280×720.

Muốn tăng độ chính xác thực tế tiếp: chụp bảng ở đúng **1280×720**, phủ mép/góc và nhiều độ nghiêng; giữ ảnh kiểm riêng từ lúc thu; đo lại ngoại tham nếu gá đã thay đổi; đối chiếu mốc sàn đo độc lập và vùng chồng giữa camera. Không chỉnh tay hệ số hoặc mở rộng miền hợp lệ để làm ảnh ghép trông khớp hơn.

Lượt kiểm cuối: **177 đạt, 0 lỗi, 0 bỏ qua**, gồm năm ca mới; kiểm kiến trúc 0 vi phạm. Các tệp mã sửa khớp hash đã ghi trong lượt kiểm. Đây là nhóm liên quan nội tham, ngoại tham, BEV và giao diện, không phải một lần chạy toàn dự án.

Bằng chứng cục bộ: `runs/camera_calib_opt_20261210/`, gồm ảnh trước/sau, bản nguồn cũ, hash cấu hình, `real_data_audit.json`, các quan sát đã trích, `benchmark.json`, XML kiểm thử và `completion.json`. Bộ kiểm mới so ảnh chính xác, kiểm hội tụ theo sai phân độc lập và làm mới cache. Thay đổi bỏ zoom của tab Đỗ xe được giữ nguyên từ lượt trước. Chưa commit/push đợt camera này.
