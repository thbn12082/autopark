# Hiệu chuẩn chung cho FSD 2D và FSD 3D

**Một lần đo cho nhiều kiểu đỗ.** Cùng một lượt đo cho biết xe cần bao nhiêu ga để duy trì tốc độ và thân xe thực sự đổi hướng bao nhiêu khi bẻ lái. Hai tab FSD tự dùng lại bảng của xe. Vẫn có thể lập đường khi chưa có bảng.

## Đo trên sàn

1. Chuẩn bị pin đã sạc, ESC tắt, xe đứng yên trên sàn phẳng. Dọn cả vùng mũi và đuôi xe quét qua, kể cả vật thấp dưới tầm C1. Mở **Quan sát xe → FSD 2D** hoặc **FSD 3D**.
2. Nhấn **Ctrl+R** để quét lại. Khi bản đồ sẵn sàng, chọn **Ctrl+F7** để tiến trước hoặc **Ctrl+Shift+F7** để lùi trước. Cả hai lựa chọn cũng có trong menu chuột phải của dòng trạng thái. Thao tác này chỉ lập đường.
3. Kiểm tra chiều đầu trên bản đồ. Xe đi thẳng, cua hai phía theo hình chữ S, dừng rồi đổi chiều về theo đường vừa đi. Hai đoạn dài khoảng 1,44 m và 1,34 m. Nếu không đủ chỗ, bộ lập đường thử cặp 1,10 m và 1,00 m. Trục sau kết thúc cách mốc ban đầu 10 cm theo chiều đi đầu tiên.
4. Khi kiểm tra thực địa xong, đứng ngoài vùng chạy, sẵn sàng ngắt nguồn, bật ESC rồi chọn **Đi bám đường** để chạy ngay. Dùng **DỪNG** nếu cần. Không có lệnh tự chạy lại khi bị dừng.
5. Khi xe dừng, tắt ESC. Chờ **Đã lưu bảng ga chung**. Cả hai tab hiển thị số điểm và hệ số lái. Nếu thiếu hệ số lái, app cho biết lý do, chẳng hạn **C1 và BNO085 lệch nhau khi lùi phải**. Khi đó xe dùng bảng ga mới với cách tính góc mặc định. Nếu thiếu mẫu ga ở một chặng, app chỉ rõ chặng đó và giữ nguyên tệp cũ.

## Khi đỗ

Sau khi hiệu chuẩn, giữ kết nối Pi và sắp xếp hai hộp khi ESC tắt. Bấm **Đích mới** ở một trong hai tab FSD. Xe dùng các vòng C1 thu sau lần bấm để dựng lại bản đồ. Nếu vừa dời hộp thêm lần nữa, bấm **Ctrl+R**.

**Quét lại C1 → kéo và xoay xe đích → Lập đường → kiểm tra vùng chạy → Đi bám đường.** FSD 2D và 3D dùng chung một phiên. Thay đổi đích sẽ hủy đường cũ. Tab Đỗ xe vẫn dành cho mô phỏng.

Gợi ý khi rê chuột lên **Đi bám đường** ghi **Ga tự động (bảng đã đo)** khi tìm thấy bảng phù hợp. Nếu hiện **Ga tự động (mặc định)**, kiểm tra lại địa chỉ Pi, phiên bản firmware và thông báo lưu của lượt đo. Không cần chọn tệp khi mở lại ứng dụng.

Mỗi lần bấm **Lập đường**, FSD giữ nguyên dữ liệu hiệu chuẩn đã chọn cho đến khi kết thúc lượt chạy. Nếu có bảng mới trong lúc xem đường, bấm **Lập đường** lại để sử dụng ngay. Đổi xe hoặc cấu hình cũng cần lập đường mới.

### Khi xe hụt lực trong cua

FSD 2D và 3D xét từng chặng của đường bạn vừa lập. Vị trí của cung lùi trong chuỗi tiến, lùi và tiến chỉnh không quyết định mức ga. Khi xe đang lăn, bộ điều khiển so sánh tốc độ đã lọc với quãng đường tâm trục sau dịch chuyển giữa hai vòng C1 liên tiếp. Nếu cả hai đều thấp hơn tốc độ đặt và xe đang mất đà khi đánh lái, bộ điều khiển tăng lực trong giới hạn của chặng. Khi tốc độ phục hồi, trả lái hoặc tới vùng hãm, phần bù giảm. Đọc lại cùng vòng C1 không tích lũy thêm ga.

Ga bám thông thường tối đa 52%. Trên cung đã kiểm tra, mức bù khi xe còn lăn chậm tối đa 60% khi tiến và 66% khi lùi. Khi tiến, độ dời dọc giữa hai vòng C1 phải đạt ít nhất 2 mm. Cả tốc độ đo từ độ dời và tốc độ đã lọc phải dưới mức yêu cầu. Nếu tốc độ tính từ độ dời vượt tốc độ lọc trong hai khoảng đo liên tiếp, xe nhả bớt phần bù cua. Lệnh bù có hiệu lực tối đa 100 ms. Khi xe đã kẹt, phần mềm không lấy đà lại giữa chặng. C1 báo vật cản vẫn dừng xe.

Trong nhật ký, `control_trace[].turn_extra` ghi phần ga tăng thêm do mất đà và `turn_relief` ghi phần nhả khi xe lấy lại tốc độ, theo phần của dải ga tay. [Kiểm thử](../tests/test_corner_throttle_loss.py) dùng dữ liệu ngày 17/12 lúc 20:51:50. Tại giây 1,72, cùng tín hiệu đầu vào cho mức yêu cầu lùi 66% thay vì 58,2% trước khi sửa. Đây là kết quả phát lại tín hiệu. Việc xe đi hết cung cần kiểm chứng trên sàn.

### Khi ô đỗ bị khuất

Nếu bản đồ thiếu phần sau góc tường, giữ ESC tắt, giữ nguyên vật cản và kết nối Pi. Đẩy xe chậm bằng tay tới nơi có thể thấy vùng khuất, dừng hẳn rồi nhấn **Ctrl+Shift+R** hoặc nhấp phải dòng trạng thái để ghép góc C1 mới. Điểm đứng mới trở thành điểm xuất phát. Kiểm tra bản đồ rồi đặt lại đích. **Ctrl+R** dùng khi muốn bỏ các góc cũ và dựng lại từ đầu.

Ghép thêm góc quét không thay đổi bảng ga. Nếu các góc không khớp, phần mềm có thể phải dựng lại từ một lô C1 mới.

## Bảng lưu những gì?

- [Bộ khớp dữ liệu](../autopark/control/drive_profile.py) ghép chuyển động tâm trục sau theo C1 với ga phản hồi từ ESP32, góc đặt servo và tốc độ quay BNO085. Góc đặt servo không phải phép đo góc bánh độc lập.
- Bảng chia riêng chiều tiến/lùi, đoạn thẳng và hai phía cua nhẹ/cua gắt. Mỗi hàng lưu tốc độ đo, góc đặt, mức ga và số mẫu. Khi thiếu điểm phù hợp, xe dùng bộ bám gốc. Bảng chỉ dùng trong pha đang lăn có đủ dữ liệu.
- Trên cả lượt tiến và lùi, phần mềm đo khoảng thời gian từ lúc lệnh lái đổi phía đến lúc thân xe đổi hướng quay. Nếu hai kết quả nhất quán, phần mềm dùng độ trễ này để ghép góc đặt với chuyển động. Độ trễ chỉ dùng khi tính hệ số lái, sau khi xe đã dừng.
- Hệ số lái so sánh góc quay thân xe do C1 và BNO085 đo với góc quay dự kiến từ quãng đường, góc đặt servo và chiều dài cơ sở. Cần cả bốn nhóm tiến trái, tiến phải, lùi trái và lùi phải cùng cho kết quả nhất quán. Nếu thiếu bằng chứng, xe giữ bảng ga và không áp dụng hệ số lái mới.
- Nếu bẻ lái cùng một góc nhưng xe quay ít hơn dự kiến, FSD tính bán kính quay lớn hơn. Đích đỗ song song tự do có thể cần lùi qua tâm ô rồi tiến chỉnh. Trước khi bấm chạy, kiểm tra cả khoảng trống phía sau và phía trước xe trên quỹ đạo.
- Khởi hành vẫn tăng theo từng vòng C1 mới. Khi lăn, xe hiệu chỉnh ga theo bảng và sai lệch tốc độ. Bù tải ở cung lùi đòi hỏi chuyển động đúng chiều. Khi đổi chiều phải có phản hồi ga 0, xe đứng yên và vòng C1 mới. Gần đích, xe giảm tốc theo quãng đường còn lại.
- Chỉ thay bảng sau khi chạy đúng bài trên bo thật, đến đích, có lệnh STOP, ACK tắt lái và phản hồi mới xác nhận trung tính. Bảng lưu tại `runs/thu_xe/hieu_chuan/bang_ga.json`, kèm tên nhật ký gốc. Đầu kết nối Pi, cấu hình xe và phiên bản firmware phải khớp. Cùng địa chỉ Pi chưa chứng minh đó là cùng bộ truyền động. Nên đo lại nếu thay xe, thay truyền động hoặc đổi mặt sàn đáng kể.

## Giới hạn kiểm chứng

Ngày 17/12/2026, trên sàn hai hộp mô phỏng với tải thường, một bảng dùng chung đã phục vụ 28 bài chuyển động trong danh mục và bài bổ sung tiến vào ô. Cả 29 lượt đều đến đích, sai số lớn nhất 2,61 cm và 3,26°. Sáu bài hình học không hợp lệ đều bị từ chối trước khi bật lái. [Kết quả từng bài](measurements/ga_chung_20261217.json).

Trong đợt kiểm trước khi sửa cách khớp tường, trên sa bàn gốc chật hơn với C1 mô phỏng từ một vị trí, 21/29 lượt chuyển động đạt. Hai lượt chưa tìm được ô song song, một đích lùi trái còn bị khuất và năm lượt dừng vì vật cản. Khi ghép thêm một góc nhìn, bài lùi thẳng qua cửa rộng 20 cm đạt sai số 1,88 cm và 0,87° trong mô phỏng.

### Đặt đích trực tiếp trên FSD

[Bảy phép thử riêng](../tests/test_fsd_full_catalog_drive.py) gửi tọa độ và góc như khi thả xe đích trên FSD 3D, lập đường rồi chọn đi từ FSD 2D. Bộ lập đường không nhận tên tình huống hoặc tọa độ hộp. Bộ chấm kiểm tra va chạm sau mỗi 20 ms và kiểm tra bốn góc xe trong ô khi dừng.

| Bài thử | Tải thường | Tải nặng |
|---|---:|---:|
| Lùi 90° vào giữa hai hộp bên trái | 1,82 cm · 0,23° | 1,93 cm · 1,35° |
| Lùi 90° vào giữa hai hộp bên phải | 1,84 cm · 0,23° | 1,81 cm · 1,26° |
| Lùi vuông góc trên sa bàn gốc | 1,72 cm · 0,19° | 1,72 cm · 3,21° |
| Tiến vuông góc trên sa bàn gốc | 1,72 cm · 0,29° | 1,66 cm · 0,72° |
| Tiến thẳng vào ô | 1,80 cm · 0,00° | 1,12 cm · 0,00° |
| Lùi thẳng vào ô | 2,59 cm · 0,00° | 2,60 cm · 0,00° |
| Đỗ song song | 1,94 cm · 1,82° | 1,74 cm · 1,34° |

Mỗi cột dùng một bảng đo chung cho cả bảy bài trên xe giả lập. Cột tải nặng giả định độ cong thực bằng 68% lệnh, trễ lái 100 ms và lực cản khi lùi làm giảm tốc độ tối đa 0,12 m/s. Phần mềm ước lượng được hệ số 0,68 từ dữ liệu đo của mô phỏng. Khi đỗ song song, xe tải thường chỉ lùi, còn xe tải nặng lùi rồi tiến chỉnh. Chưa có dữ liệu để quy các thông số này cho xe thật. [Cách đặt hai hộp](DEMO_HAI_HOP.md#lùi-vuông-góc-hai-phía).

### Giới hạn khi bắt buộc đi một chiều

Với tải nặng, bộ lập đường tính bán kính quay tối thiểu khoảng 64 cm từ chiều dài cơ sở 21 cm, góc lái tối đa 25,8° và hệ số đáp ứng 0,68. Sáu bài cua yêu cầu bán kính 45 cm, hai bài chữ S cũng cần cung khoảng 45 cm. Khi giữ yêu cầu một chiều, bộ lập đường không tìm được đường cho tám bài này. Trên sàn hai hộp tải nặng, 21/29 bài chuyển động đạt theo đề gốc, sáu bài từ chối đúng. Kết quả khi người dùng kéo đích tự do được ghi riêng.

### Giữ đích, cho phép đổi chiều

Trong cùng phiên kiểm tải nặng, FSD dùng một bảng đo cho 7 bài đặt đích, 8 bài đối chiếu và 2 bài xoay gần. Cả 17 bài đạt. Tám bài đối chiếu giữ nguyên hai hộp, vị trí xuất phát, tọa độ, góc đích và dung sai. Xe được quyền tiến chỉnh hoặc lùi lấy chỗ khi người dùng thả xe đích tự do. Cả 8 lần đều kiểm tra vị trí thật trong mô phỏng, trạng thái tắt lái và ga 0. [Mã kiểm thử](../tests/test_fsd_full_catalog_drive.py) và [số liệu từng lượt](measurements/ga_chung_20261217.json).

| Nhóm đích | Thứ tự chuyển động | Số lượt đạt | Sai số lớn nhất |
|---|---|---:|---:|
| Tiến qua góc trái, phải và sát cạnh hộp | Tiến → lùi → tiến | 4/4 | 1,70 cm · 0,45° |
| Lùi vuông góc trái và phải | Lùi → tiến → lùi | 2/2 | 1,88 cm · 0,29° |
| Lượn chữ S trái và phải | Lùi lấy chỗ → tiến theo chữ S | 2/2 | 1,76 cm · 1,14° |

### Kéo đích gần và xoay thân xe

Với đích cách trục sau khoảng 11,3 cm và xoay 40,7°, đường ngắn nhất có chặng chỉ dài 9–19 cm. Xe giả lập tải nặng chưa đủ chỗ để khởi hành rồi hãm. FSD thử đường tiến → lùi → tiến có đủ chỗ cho từng chặng. Cả hai bài đều đặt đích bằng tọa độ và góc, không chọn tên bài.

| Kết quả tải nặng | Xoay trái | Xoay phải |
|---|---:|---:|
| Có bảng đo chung | 1,01 cm · 0,80° | 1,55 cm · 1,32° |
| Đối chứng theo bài gốc, chưa có bảng | Dừng ở lần đổi chiều đầu | Dừng ở lần đổi chiều đầu |

Khi chọn ô song song do C1 nhận diện, phần mềm chừa góc lái để sửa sai trước khi quyết định lùi trực tiếp vào ô hay lùi rồi tiến chỉnh. Trên bố trí hai hộp có tải nặng, sai số vị trí lần lượt là 1,77 cm ở hướng ban đầu, 1,36 cm khi xoay sa bàn và 1,84 cm khi xuất phát lệch.

### Đối chiếu bản ghi trên xe

Với 44 bản ghi C1 đứng yên ngày 17/12, mỗi bản giữ riêng ba vòng kiểm tra ở đầu, giữa và cuối phần dữ liệu không dùng để dựng bản đồ. Cả 132 vòng đều khớp bản đồ. Độ chênh lớn nhất trong từng nhóm ba vòng là 1,07 mm theo x, 1,04 mm theo y và 0,084° về hướng. Đây là độ lặp lại khi xe đứng yên. Không bản ghi nào cần lưới phụ.

Trên bản đồ C1 ghi lúc 12:00, đường hiệu chuẩn ngắn vừa vùng đã quét. Mô phỏng bài tiến chỉnh rồi lùi 90° trên đường dài 1,89 m cho sai số 1,96 cm và 1,22°. Chưa đo lại bằng xe thật.

Kiểm thử bằng bo giả và C1 tổng hợp đánh giá phần mềm. Một lượt trên sàn thật mới cho biết xe có đủ lực dưới tải hiện tại. ESP32 không đo điện áp pin kéo motor. Nếu motor im dù bo nhận ga, cần kiểm tra nguồn và ESC trước khi kết luận do thuật toán.

Trong phép kiểm riêng về độ trễ, 10 lượt chữ S giả lập được ghép lại với 12 biến thể nhiễu mỗi lượt. Nhiễu lấy từ dữ liệu C1 và BNO085 khi xe thật đứng yên. Trước khi căn thời gian theo phản ứng của xe, 11/120 biến thể thiếu hệ số lái. Sau khi căn thời gian, cả 120 biến thể cho hệ số từ 0,67 đến 0,69, sát giá trị đặt 0,68. Toàn bộ điểm ga giữ nguyên. Đây là kiểm tra cách khớp dữ liệu sau khi xe dừng.

### Khi C1 trả kết quả chậm

Trong lượt 12:04, một số vòng C1 mất 41–49 ms để xử lý. Với nhịp điều khiển 20 ms, ở lần đọc thứ năm mẫu đã quá 120 ms. Trước khi sửa, phần mềm bỏ cả mốc vị trí dùng để so sánh với vòng sau. Trong bài kiểm ở độ trễ 41, 49 và 59 ms, xe mô phỏng đang lăn đều nhưng không dùng được bảng ga.

Giờ đây, khi đọc lại cùng mẫu quá 120 ms, bộ điều khiển xóa phần bù theo bảng và chỉ giữ mốc đo để so với vòng mới. Chỉ khi hai vòng liên tiếp xác nhận xe đang lăn đúng chiều, phần mềm mới tra lại bảng. Nếu mất vòng hoặc dừng, xe cần một cặp mẫu mới. Lỗi này được tái hiện trên phần mềm có bảng hiệu chuẩn. Xe thật lúc 12:04 chưa có bảng.

[Bài lùi 90° tải nặng](../tests/test_fsd_control_loop.py) dùng chung một bảng mô phỏng cho cả bốn lượt. Sai số tính từ tư thế của mô hình xe khi dừng.

| Độ trễ C1 | Đuôi sang trái | Đuôi sang phải |
|---|---:|---:|
| 40 ms | 1,93 cm · 1,19° | 1,93 cm · 1,14° |
| 60 ms | 2,01 cm · 1,35° | 1,99 cm · 1,16° |

### Hiệu chuẩn rồi lùi vào ô trong cùng phiên

Hai lượt [mô phỏng tải nặng](../tests/test_vehicle_trial.py) giữ nguyên kết nối bo từ đầu đến cuối mỗi lượt. Sau khi xe hoàn thành chữ S và dừng, C1 tiếp tục quét sàn trống 4 giây. Bộ thử đặt hai hộp, chọn **Đích mới**, kiểm tra bản đồ chỉ dùng vòng quét mới rồi kéo xe đích và bấm **Lập đường**. Bo vẫn tắt lái đến khi người dùng bấm **Đi bám đường**. Cả hai lượt đều kết thúc với bốn góc xe trong ô và bo xác nhận ga 0 sau DISARM.

| Hiệu chuẩn → đặt đích và đỗ | Sai số vị trí | Sai số hướng |
|---|---:|---:|
| FSD 3D → FSD 2D, đuôi trái | 2,14 cm | 1,16° |
| FSD 2D → FSD 3D, đuôi phải | 1,70 cm | 1,29° |

### Dùng lại bảng sau khi đóng cửa sổ

[Kiểm thử hai phiên](../tests/test_vehicle_trial.py) chạy hiệu chuẩn, ghi bảng vào thư mục tạm, đóng cửa sổ rồi mở phiên mới để lùi 90°. Cả hai chiều chuyển tab đều tự đọc đúng bảng 13 điểm với hệ số lái 0,68 và dùng bảng để điều chỉnh ga. Sau mỗi lượt, bo giả xác nhận tắt lái rồi gửi phản hồi ga 0.

| Phiên hiệu chuẩn → phiên đỗ | Sai số vị trí | Sai số hướng |
|---|---:|---:|
| FSD 2D → FSD 3D | 1,99 cm | 1,14° |
| FSD 3D → FSD 2D | 1,96 cm | 1,15° |

Các số này lấy từ tư thế xe mô phỏng khi kết thúc. [Dữ liệu đối chiếu](measurements/ga_chung_20261217.json) nằm ở mục `calibration_to_parking`. Cầu nối APB1, xe và C1 đều chạy trong bộ nhớ. Tệp hiệu chuẩn của xe thật được giữ nguyên.
