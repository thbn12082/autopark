# Demo đỗ xe giữa hai hộp

![Ba cách đặt cùng hai hộp và đường đi của xe mô phỏng](measurements/demo_hai_hop_20261214/bo_tri.png)

[Mở danh mục 34 tình huống C1 và xem vị trí hai hộp cho từng bài](TINH_HUONG_C1.md).

**Chuẩn bị** · Dùng hai hộp có mặt bên cắt ngang mặt quét C1 ở độ cao khoảng 16 cm. Hình dùng hộp đáy 20 × 15 cm, cạnh 20 cm song song thân xe. Đặt hộp và xe trước khi chốt bản đồ. Lấy tâm trục sau lúc xuất phát làm mốc.

| Chọn trong app | Tâm khoảng đỗ so với trục sau | Khe lọt lòng giữa hai mặt hộp |
|---|---|---|
| Tiến vào ô | 56 cm phía trước, thẳng trục xe | 44 cm ngang |
| Lùi vào ô | 50 cm phía sau, thẳng trục xe | 44 cm ngang |
| Đỗ song song | 70 cm phía sau, 32 cm sang trái xe | 98 cm dọc |

**Thao tác** · Mở [thu_xe.cmd](../thu_xe.cmd). Xếp hai hộp trước khi chốt bản đồ. Trong FSD 2D hoặc 3D, chọn ô C1 đã nhận ra hoặc kéo xe xanh vào khe và dùng nút tròn chỉnh hướng. Bấm **Lập đường**. Kiểm tra hướng và lượt đổi chiều. Chọn **Đi bám đường** để chạy ngay khi đã sẵn sàng. Sau mỗi lần xếp lại, giữ xe yên và dùng **Ctrl+R** để quét lại.

**Đã kiểm ngoại tuyến.** Với ba lần tạo nhiễu và mất tia khác nhau cho mỗi bố trí, cả 9 lượt kết thúc trong ô, ga về 0 và bo giả xác nhận DISARM. Sai số vị trí 1,57–1,78 cm, sai số hướng tối đa 2,98°. Kiểm hình học độc lập mỗi 20 ms không thấy mẫu nào chạm hộp. Trên cùng cảnh và cùng nhiễu, tắt hỗ trợ khởi hành thì bài tiến vẫn đạt, bài lùi và song song dừng tại chỗ. Các con số dùng ngưỡng thắng ma sát giả lập 126‰ và phòng giả lập có tường trong tầm C1. Lực kéo với pin mới và quãng trôi trên sàn thật chưa được đo. [Kết quả từng lượt](measurements/demo_hai_hop_20261214/ket_qua.json)

**Lùi vào ô gần vuông góc.** Dùng cùng hai nút **Lập đường** và **Đi bám đường**. Khi có đủ chỗ, FSD chọn cung mở dần và tự phối hợp ga với góc lái. Không cần nhập góc cua, độ dài đoạn thẳng hay mức ga. [Kết quả kiểm tra ngoại tuyến](measurements/cua_lui_fsd_20261216.json).

### Lùi vuông góc hai phía

Bố trí đã kiểm trên **mô phỏng**. Lấy tâm trục sau lúc xuất phát làm mốc. Đặt hai hộp đáy 20 × 15 cm, cạnh dài vuông góc thân xe ban đầu. Tâm hộp thứ nhất cách mốc 15,5 cm về trước, tâm hộp thứ hai cách mốc 74,5 cm về trước. Cả hai cùng cách đường giữa xe 55 cm về phía muốn đỗ. Khoảng lọt lòng là 44 cm. Hai hộp phải cao qua mặt quét C1.

| Vị trí ô | Tâm trục sau của xe đích | Hướng đầu xe đích |
|---|---|---|
| Bên trái | 45 cm về trước, 65 cm sang trái | Sang phải 90° |
| Bên phải | 45 cm về trước, 65 cm sang phải | Sang trái 90° |

Kéo **giữa thân xe đích** vào giữa hai hộp rồi xoay đầu xe hướng ra ngoài. Xe sẽ cần khoảng trống phía đối diện để tiến chỉnh trước khi lùi. [Sai số đo trên bo giả](HIEU_CHUAN_GA_CHUNG.md#đặt-đích-trực-tiếp-trên-fsd).

### Xem đường trước khi chạy

Khi chưa đủ chỗ để vào ô bằng một cung, FSD có thể lùi lấy chỗ rồi tiến vào hoặc tiến chỉnh rồi lùi. Đỗ song song cũng có thể kết thúc bằng một đoạn tiến ngắn. Xem đường trên bản đồ và rê chuột lên nút chạy để xem chiều khởi hành. Không cần chọn mức ga hoặc nhập bán kính quay.

**Khởi hành và đổi chiều.** Khi bạn bấm **Đi bám đường**, bộ điều khiển chọn ga theo chiều của từng chặng. Khi đủ khoảng dừng, khởi hành tối đa 60% khi tiến và 70% khi lùi. Khi xe lăn, ga bám thông thường tối đa 52%. Trên cung, ga có thể được bù tới 60% khi tiến và 66% khi lùi nếu C1 xác nhận xe còn lăn chậm và đủ quãng dừng. Đổi chiều phải chờ ESP32 báo trung tính và C1 xác nhận đứng yên. [Cách thử trên xe](THU_XE_SAU_KHI_THAY_PIN.md).
