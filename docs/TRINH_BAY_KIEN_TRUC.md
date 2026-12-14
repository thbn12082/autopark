# Trình bày kiến trúc AutoPark trong 3 phút

Mở [hình tổng quan](images/architecture/system.png), sau đó mở ứng dụng ở trang **Đỗ xe** với kịch bản mô phỏng. Không cần bật ESC hoặc kết nối xe cho phần demo này.

[![Ca demo qua kiến trúc mới: mô phỏng hoàn tất](images/architecture/simulation-demo.png)](images/architecture/simulation-demo.png)

*Ảnh thực của ứng dụng chạy offline qua bootstrap mới: “Cua 90° trong lối hẹp”, trạng thái COMPLETED. Đây là ca SIM; không mở kết nối xe hoặc bật lái phần cứng.*

## 0:00–0:40 · Phân chia trách nhiệm

“Hệ thống gồm laptop, Pi và ESP32. Hiện laptop lập và bám đường; Pi thu/chuyển dữ liệu; ESP32 đọc cảm biến và xử lý lệnh có thời hạn. Trong chương trình, em chia giao diện, nghiệp vụ, thuật toán và bộ chuyển đổi I/O. Các thành phần được ghép tại một nơi trong bootstrap.”

Chỉ vào `AppServices`: các tab cùng nhận một kết nối. Chỉ vào hai Session: Đỗ xe là SIM riêng, FSD 2D/3D dùng chung phiên C1.

## 0:40–1:30 · Đi theo một thao tác

“Người dùng kéo đích. ParkingService kiểm quyền, số liệu và phiên bản bản đồ. Session đổi đích rồi hủy đường cũ. Khi tính đường, planner tìm ứng viên và rollout thử bộ bám; đạt mới chuyển READY. Nút chạy chỉ chuyển yêu cầu, không bỏ qua kiểm START.”

Mở [ParkingService](../autopark/application/parking_service.py) và [ParkingWorkspacePort](../autopark/application/parking_ports.py): không có QWidget. Chỉ vào adapter Qt để giải thích cách cùng nghiệp vụ dùng được với giao diện thật hoặc cổng giả trong test.

## 1:30–2:20 · Demo mô phỏng

Ở trang Đỗ xe, chọn tình huống, tính đường và xem bảng giải thích thuật toán. Chỉ rõ mức nào được thử, vì sao chuyển mức, và đường nào qua kiểm chứng. Chọn xem trước để thấy tiến/lùi và dừng đổi chiều. Đây là chuyển động của mô hình, không phải số đo nghiệm thu xe thật.

## 2:20–3:00 · Chứng minh kiến trúc có tác dụng

“Em kiểm nghiệp vụ bằng Session/cổng giả không Qt; kiểm giao diện và vòng đời bằng tài nguyên giả; kiểm import sai tầng bằng AST. Đổi cách giao tiếp hoặc giao diện sẽ thay adapter tại biên. Thuật toán và hợp đồng dữ liệu không cần biết cửa sổ hoặc cổng COM.”

Firmware 1.13 đã được nạp và đọc lại. Xe dùng C1 để định vị và kiểm vật cản. DV-1 tĩnh đã đạt khi đẩy tay. Quãng dừng 50 cm bằng động cơ và tự đỗ trên sàn vẫn cần thử thực tế.

**Demo dự phòng** · Chiếu [ảnh động trên bản đồ C1](images/readme/showcase/case-motion.webp), dừng ở điểm xe chuyển sang lùi rồi mở bảng kết quả. Với ô song song, xe đi 74 cm, trong đó 63,8 cm là lùi và có hai lần đổi chiều. Với ô rộng 14 cm, thân xe rộng 16 cm nên bộ lập đường từ chối. [Báo cáo tiến, lùi và tự đỗ](BAO_CAO_THU_NGHIEM_NGOAI_TUYEN.md)

## Câu hỏi thường gặp

| Giảng viên hỏi | Trả lời ngắn |
|---|---|
| Vì sao vẫn có MainWindow cũ? | Giữ luồng giao diện/START đã kiểm; nghiệp vụ mới đi qua service và adapter, tránh nhân bản điều kiện an toàn. |
| Đổi thuật toán thì sửa ở đâu? | `planning/` và danh mục portfolio; UI đọc kết quả/trace qua Session. |
| Hai bản đồ có phải hai xe thật? | Không. FSD2D/3D chung một phiên C1; Đỗ xe SIM mới là phiên độc lập. |
| Đã điều khiển tại Pi chưa? | Pi hiện thu/chuyển dữ liệu. Chuyển bộ bám xuống Pi chưa thực hiện trong đợt này. |
| Test qua hết có chứng minh xe tự đỗ an toàn? | Không. Vẫn cần hiệu chuẩn và phép thử vật lý theo hồ sơ nghiệm thu. |
