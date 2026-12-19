# 34 tình huống Đỗ xe trên C1

Đây là danh mục kiểm thử. Phần chọn tình huống nằm trong tab **Đỗ xe** mô phỏng.

Trên xe, mở [thu_xe.cmd](../thu_xe.cmd), xem C1 trực tiếp trong **FSD 2D** hoặc **FSD 3D**. Chọn ô đã phát hiện, bấm lại để đổi kiểu đỗ hoặc kéo xe xanh và xoay nút tròn để đặt đích. Bấm **Lập đường**, xem đường rồi chọn **Đi bám đường** khi đã sẵn sàng chạy ngay. Nhấn **Ctrl+R** để bỏ đường cũ và thu bản đồ mới từ xe đứng yên.

Sáu bài từ chối kiểm hình học mà không phát lệnh chạy. Bài tiến vào ô được kiểm thêm ngoài 34 bài gốc.

**17/12/2026 · [Bảng ga chung](HIEU_CHUAN_GA_CHUNG.md)**. Qua FSD với C1 tổng hợp và bo giả, 29 lượt chuyển động trên sàn hai hộp đều dùng chung một bảng. Sáu bài còn lại từ chối trước khi bật lái. [Số liệu mới](measurements/ga_chung_20261217.json) ghi cả số lần tra bảng và số lần thực sự thay đổi ga. Các phép đo ngày 14/12 dưới đây được giữ để đối chiếu.

**Đối chiếu cùng bảng trên sa bàn gốc**. Quét từ một vị trí cho 21/29 lượt chuyển động đạt, gồm 20/28 bài trong danh mục và bài tiến vào ô bổ sung. Sáu bài từ chối đều đúng. Bài cua hẹp đạt 2,00 cm và 0,96°, đỗ song song xuất phát lệch đạt 1,81 cm và 3,80°. Tại cửa hẹp, thêm một góc quét bằng **Ctrl+Shift+R** đã giúp bài lùi qua giữa cửa đạt 1,88 cm và 0,87° trên bo giả. Mỗi kết quả phụ thuộc phần không gian C1 quan sát được.

| Bố trí kiểm tra ngày 17/12 | Tới đích | Chưa xác nhận được ô hoặc đích | Dừng do vật cản | Từ chối đúng trước khi bật lái |
|---|---:|---:|---:|---:|
| Sàn hai hộp, C1 mô phỏng, tải thường | 29 | 0 | 0 | 6 |
| Sa bàn gốc, C1 mô phỏng từ một vị trí | 21 | 3 | 5 | 6 |

Hai bố trí song song bị khuất một phần ô. Đích cua lùi trái còn giao vùng chưa quan sát. Năm lượt dừng gồm lùi thẳng qua cửa, hai bài tiến qua cửa khi xuất phát lệch và hai bài chỉnh hướng trong khoảng hẹp có hai lần đổi chiều. Các lượt đặt xe đích trực tiếp và thử tải nặng được [báo riêng](HIEU_CHUAN_GA_CHUNG.md#giới-hạn-kiểm-chứng).

**Sàn hai hộp, tải nặng**. Giữ các ràng buộc của từng bài, 21/29 lượt chuyển động đạt. Sáu bài cua và hai bài chữ S không có đường một chiều phù hợp với bán kính quay ước tính. Sáu bài kiểm tra từ chối đều đúng. Khi người dùng kéo xe đích tự do, FSD có thể lùi lấy chỗ hoặc tiến chỉnh. [Cả 8 đích đó đều đạt khi cho phép đổi chiều](HIEU_CHUAN_GA_CHUNG.md#giữ-đích-cho-phép-đổi-chiều).

Mỗi hàng gồm 28 bài di chuyển, 1 bài tiến vào ô bổ sung và 6 bài từ chối. Khi dàn cảnh demo, tham khảo [kích thước sàn hai hộp](DEMO_HAI_HOP.md). Hai cách bố trí khác nhau về khoảng trống và tầm nhìn của C1. Thí dụ, với cửa 20 cm và xe rộng 16 cm, lệch ngang 1,5 cm chỉ còn 5 mm ở bên sát cửa, thấp hơn dự phòng 10 mm của hệ thống.

**Cách xếp sàn** · Hai hộp mẫu có đáy 20 × 15 cm và cao qua mặt quét C1 16 cm. Cột cuối bên dưới cho tọa độ tâm hai hộp tính bằng cm từ tâm trục sau lúc xuất phát, theo thứ tự (trước, trái). Giá trị âm nghĩa là phía sau hoặc bên phải. Cạnh 20 cm song song hướng xe ở bố trí cơ sở. Các bài lệch hướng giữ hộp cố định và xoay riêng xe. Với bài xoay sa bàn, xoay cả cụm xe và hộp 90° so với tường phòng. Đặt hộp trước khi chốt bản đồ. [Hình ba bố trí đỗ cơ bản](DEMO_HAI_HOP.md).

| Bản đồ dùng để lập và bám thử ngoại tuyến | Đến đích / 28 | Bài từ chối đạt / 6 |
|---|---:|---:|
| [Sàn hai hộp dựng bằng tia quét tổng hợp, một chỗ đặt](measurements/c1_tinh_huong_20261214/classroom.json) | 28 | 6 |
| [Sa bàn gốc từng bài, quét tổng hợp từ nhiều vị trí](measurements/c1_tinh_huong_20261214/synthetic.json) | 28 | 6 |
| [Quét C1 thật đã ghi ở phòng](measurements/c1_tinh_huong_20261214/room.json) | 15 | 6 |
| [Quét C1 thật đã ghi ở sàn](measurements/c1_tinh_huong_20261214/floor.json) | 15 | 6 |

**Chạy qua bo giả 1.13 trên sàn hai hộp.** Bộ kiểm chọn cùng mục trên giao diện, bấm Lập đường và Đi bám đường, cấp vòng C1 mới trong suốt lượt chạy và chấm theo vị trí mô hình. Cả 29 lượt chạy đạt, gồm 28 bài trong danh mục và lượt bổ sung tiến vào khe. Sáu tình huống từ chối dừng trước ARM. Sai số lớn nhất là 2,25 cm và 3,04°. [Sai số và chiều chạy từng bài](measurements/c1_tinh_huong_20261214/fsd_esp32_loopback.json).

**Sa bàn gốc.** Khi có bản đồ quét từ nhiều vị trí, xe mô phỏng bám xong 28/28 bài, sai số lớn nhất 1,36 cm và 3,66°. Với giao diện, bo giả và một góc quét ở vị trí xuất phát, 13/28 bài đi tới đích và 6/6 bài chẩn đoán từ chối trước ARM. Bài song song xuất phát lệch đỗ xong bằng hai chặng tiến–lùi. Bài chữ S sang phải qua bốn loạt tia mô phỏng sau khi lọc dao động nhỏ ở lệnh chỉnh lái trên đường một chiều. Ba bài tiến hoặc lùi qua cửa đã khởi hành rồi dừng do định vị C1 mất độ tin cậy. [Kết quả từng lượt chạy trên sa bàn gốc](measurements/c1_tinh_huong_20261214/original_drive.json).

**Chỉnh hướng hai lần đổi chiều.** Bộ lập đường chọn thêm bán kính và vị trí đổi chiều để mỗi chặng đủ chỗ bù khởi hành và dừng. Hai hướng trái/phải qua bài kiểm hình học và bám thử ở sa bàn gốc. Qua giao diện và bo giả với một góc quét, cả hai vẫn dừng trước khi xe chuyển động. Điểm cản đầu tiên nằm trong hành lang nhìn trước ở chặng tiến, cách tâm trục sau 47,2 cm về trước và 9,0 cm về phải. Bài tiến qua cửa lệch phải chạm vùng dừng ở điểm cách trục sau 32,9 cm về trước và 8,9 cm về phải. Log FSD ghi riêng thiếu tia đo, điểm cản trong vùng dừng và điểm cản trong hành lang nhìn trước.

**Mất định vị ở cửa hẹp.** Với một góc quét trên bo giả, khi tiến qua cửa, một vị trí lệch ngang 16 cm có điểm khớp khoảng 95% so với vị trí tốt nhất. Khi lùi, hai vòng cuối có tỷ lệ tia khớp dưới ngưỡng 60%. Thử dùng thêm tia gần và thu cửa sổ tìm đã thay đổi điểm dừng, nhưng cả ba bài qua cửa vẫn chưa đạt. Log lượt chạy thật lưu từng vòng định vị để đối chiếu với bản đồ C1 đã chốt.

**Đối chứng có và tắt bù BNO085.** Trên năm bài cửa hẹp qua bo giả 1.13, tích phân gyro đã được dùng trong ba lượt xe có chuyển động. Tiến giữa cửa và tiến lệch hướng vẫn gặp hai nghiệm định vị gần điểm nhau. Lùi giữa cửa vẫn thiếu tia khớp. Hai bài lệch ngang dừng từ đầu vì C1 phát hiện vật cản trong vùng dừng. Bo xác nhận DISARM ở cả mười lượt. Ba kiểu đỗ trên sàn hai hộp vẫn qua kiểm với bù gyro. [Số đo từng cặp](measurements/c1_tinh_huong_20261214/original_drive.json).

Kết quả “Đạt” yêu cầu xe mô phỏng dừng trong dung sai 3 cm và 5°. Với bài tìm ô, cả thân xe phải nằm trong ô C1. Bài chữ S kiểm hướng uốn, bài chỉnh hướng kiểm thứ tự tiến–lùi–tiến. Bài nối tiếp trên menu gốc chỉ thực hiện bước tiến đầu tiên. Sàn hai hộp dùng khoảng hở rộng hơn sa bàn gốc. Hai bản ghi thật có bố trí cố định, nên không chứa mọi dạng khe hay hành lang. Xe thật với pin mới chưa chạy bộ bài này.

| Tình huống | Hai hộp qua bo giả | Sa bàn gốc (xem trước) | C1 phòng (xem trước) | C1 sàn (xem trước) | Tâm hộp A / B (cm) |
|---|---|---|---|---|---|
| Cua 90° trong lối hẹp | Đạt | Đạt | Đích bị chặn | Đích bị chặn | (12.6, 63.4) / (66.6, -26) |
| Tìm khe vuông góc, lùi vào ô | Đạt | Đạt | Thiếu khe | Thiếu khe | (-50, -29.5) / (-50, 29.5) |
| Tìm khe song song, đỗ dọc lề | Đạt | Đạt | Đạt | Thiếu khe | (-129, 32) / (-11, 32) |
| Lùi vào khe | Đạt | Đạt | Đạt | Đạt | (-40, -29) / (-40, 29) |
| Khe vuông góc, sa bàn xoay 90° | Đạt | Đạt | Thiếu khe | Thiếu khe | (-50, -29.5) / (-50, 29.5) |
| Khe vuông góc, xuất phát lệch 8 cm và 3° | Đạt | Đạt | Thiếu khe | Thiếu khe | (-59.3, -22.4) / (-56.2, 36.5) |
| Khe song song, sa bàn xoay 90° | Đạt | Đạt | Đạt | Thiếu khe | (-129, 32) / (-11, 32) |
| Khe song song, xuất phát lệch 8 cm và 3° | Đạt | Đạt | Đạt | Thiếu khe | (-134.9, 43.1) / (-17.1, 36.9) |
| Phải từ chối: xuất phát đè vật cản | Từ chối đúng | Từ chối đúng | Từ chối đúng | Từ chối đúng | (-50, -29.5) / (-50, 29.5) |
| Cua trái 90° lối hẹp, tiến | Đạt | Đạt | Đích bị chặn | Đích bị chặn | (15.8, 54.3) / (74.3, -10.7) |
| Cua phải 90° lối hẹp, tiến | Đạt | Đạt | Đích bị chặn | Đích bị chặn | (15.8, -54.3) / (74.3, 10.7) |
| Lùi ngược qua khúc cua trái | Đạt | Đạt | Đạt | Đích bị chặn | (-15.8, 54.3) / (-74.3, -10.7) |
| Lùi ngược qua khúc cua phải | Đạt | Đạt | Đạt | Đích bị chặn | (-15.8, -54.3) / (-74.3, 10.7) |
| Cua trái, khoảng hở mũi xe rộng thêm 25 mm | Đạt | Đạt | Đích bị chặn | Đích bị chặn | (15.8, 54.3) / (76.8, -10.7) |
| Cua phải, tường trong dài thêm 10 mm | Đạt | Đạt | Đích bị chặn | Đích bị chặn | (16.8, -54.3) / (74.3, 10.7) |
| Tiến qua cửa rộng 200 mm | Đạt | Đạt | Đích bị chặn | Đạt | (34, -32) / (34, 32) |
| Lùi qua cửa rộng 200 mm | Đạt | Đạt | Đạt | Đạt | (-22, -32) / (-22, 32) |
| Qua cửa, xe lệch trái 15 mm | Đạt | Đạt | Đích bị chặn | Đạt | (34, -33.5) / (34, 30.5) |
| Qua cửa, xe lệch phải 15 mm | Đạt | Đạt | Đích bị chặn | Đạt | (34, -30.5) / (34, 33.5) |
| Qua cửa, lệch phải 15 mm và xoay 3° | Đạt | Đạt | Đích bị chặn | Đạt | (32.4, -32.2) / (35.7, 31.7) |
| Lượn chữ S giữa các cột (trái rồi phải) | Đạt | Đạt | Đạt | Đạt | (16, 41) / (44, -26) |
| Lượn chữ S giữa các cột (phải rồi trái) | Đạt | Đạt | Đích bị chặn | Đạt | (16, -41) / (44, 26) |
| Lùi vào khe hẹp | Đạt | Đạt | Đạt | Đạt | (-40, -29) / (-40, 29) |
| Tiến ra khỏi khe hẹp | Đạt | Đạt | Đạt | Đạt | (6, -29) / (6, 29) |
| Lùi vào khe, lệch trái 20 mm | Đạt | Đạt | Đạt | Đạt | (-40, -31) / (-40, 27) |
| Lùi vào khe, lệch hướng 4° | Đạt | Đạt | Đạt | Đạt | (-41.9, -26.1) / (-37.9, 31.7) |
| Chỉnh hướng sang trái, hai lần đổi chiều | Đạt | Đạt | Đạt | Đạt | (-51, 14) / (86, -14) |
| Chỉnh hướng sang phải, hai lần đổi chiều | Đạt | Đạt | Đạt | Đạt | (-51, 14) / (86, -14) |
| Tiến một đoạn (bước đầu của thao tác nối tiếp) | Đạt | Đạt | Đạt | Đạt | (48, 32) / (48, -32) |
| Phải từ chối: đích đè vật cản | Từ chối đúng | Từ chối đúng | Từ chối đúng | Từ chối đúng | (48, 32) / (48, -32) |
| Phải từ chối: xuất phát đè vật cản | Từ chối đúng | Từ chối đúng | Từ chối đúng | Từ chối đúng | (48, 32) / (48, -32) |
| Phải từ chối: mũi xe ở đích ra ngoài vùng | Từ chối đúng | Từ chối đúng | Từ chối đúng | Từ chối đúng | (48, 32) / (48, -32) |
| Phải từ chối: đuôi xe lúc xuất phát ra ngoài vùng | Từ chối đúng | Từ chối đúng | Từ chối đúng | Từ chối đúng | (48, 32) / (48, -32) |
| Phải từ chối: góc đuôi ở đích chạm vật nhỏ | Từ chối đúng | Từ chối đúng | Từ chối đúng | Từ chối đúng | (48, 32) / (48, -32) |
