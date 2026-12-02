# Kiến trúc: laptop, Raspberry Pi và ESP32

**Cấu hình cập nhật 02/12/2026:** Pi 4 Model B RAM 8 GB + microSD 64 GB. Một MT6701 (module 5 chân VDD, GND, Analog/PWM, SCL, SDA), một BNO085 và bốn VL53L1X đã đấu vào ESP32; năm cảm biến phản hồi qua firmware kiểm tra tạm thời. ToF trước hỏng chờ thay, MT6701 chưa có nam châm, các cảm biến chưa gá hoàn chỉnh. Góc lái suy từ xung servo. Xem [kết quả kiểm tra](../README.md#kết-quả-kiểm-tra-cảm-biến-thực-tế--02122026).

## Phương án đã chốt ngày 13/11/2026

Laptop chạy AI từ ảnh camera, hợp nhất thông tin môi trường, chọn chỗ đỗ và lập quỹ đạo. Raspberry Pi đặt trên xe thu cảm biến, cập nhật tư thế, bám quỹ đạo và yêu cầu dừng tại xe. ESP32 đọc tốc độ/góc lái thực, điều khiển ESC/servo và xử lý lệnh hết hạn. AI không phát trực tiếp tín hiệu ga hoặc lái.

Laptop và Pi nối bằng Wi-Fi nội bộ; không cần Internet hoặc 4G khi hai thiết bị ở gần nhau. Camera và LiDAR nối vào Pi, ESP32 nối Pi bằng USB ngắn. Laptop gửi quỹ đạo đã được kiểm tra; Pi tạo tốc độ và góc lái mục tiêu từ phản hồi mới nhất trên xe.

**Đây là kiến trúc đích, chưa phải bản phân tán đã triển khai hoặc nghiệm thu.** Phần mềm đã tự tìm ô đỗ trên bản đồ LiDAR và cho bấm chọn ô (mô phỏng). Chuyển bộ bám/định vị xuống Pi và truyền cảm biến qua mạng là các phần cần phát triển.

```
Camera, LiDAR
└── Pi: biết xe đang ở đâu
    └── Laptop: tìm ô trống → bạn chọn ô → tính đường → bạn xác nhận
        └── Pi: lái theo đường
            └── ESP32: ga, lái
                └── Xe vào ô, dừng
```

[Một lượt tính đường hoàn chỉnh](LUONG_TINH_DUONG.md) · [Xử lý khi gặp vật cản](LUONG_VAT_CAN.md) · [Kết nối phần cứng](LAP_RAP_DIEN_2D.md)

## Trao đổi dữ liệu giữa hai máy

Pi gửi tư thế và độ tin cậy, tốc độ/góc lái đo thực, quét LiDAR, ảnh nén, tình trạng cảm biến và sự kiện dừng. Mỗi mẫu cần dấu thời gian lấy mẫu, số thứ tự và nguồn; phải quy đổi đồng hồ và hệ tọa độ trước khi hợp nhất. Thời điểm laptop nhận gói không thay thế thời điểm đo.

Laptop gửi đích và quỹ đạo có mã phiên/phiên bản, hệ tọa độ, giới hạn tốc độ và thời hạn sử dụng. Pi kiểm tư thế xuất phát, tuổi dữ liệu và điều kiện đứng yên trước khi nhận lệnh chạy. Quỹ đạo cũ, sai phiên hoặc không còn phù hợp môi trường phải bị từ chối. Luồng video được giới hạn hàng đợi và tách khỏi lệnh/trạng thái để tránh dồn dữ liệu cũ.

Pi phải phát hiện nguy cơ va chạm trong vùng quét và quãng dừng bằng dữ liệu tại xe, không chờ vòng truyền ảnh tới AI. Điều này không bảo đảm nhìn thấy mọi vật: LiDAR có vùng mù và vật thấp; bằng chứng chỉ thấy qua camera còn phụ thuộc thời gian xử lý/truyền. Khi dữ liệu bắt buộc quá cũ, mất kết nối quá hạn hoặc mất tin cậy định vị, xe chuyển sang dừng. ESP32 vẫn phải tự xử lý nếu Pi ngừng gửi lệnh hợp lệ; tín hiệu báo còn kết nối không được gia hạn lệnh chuyển động cũ.

Sau khi xác nhận đứng yên, laptop có thể tính đường mới từ tư thế đo lại. Người dùng xác nhận lượt mới; mạng hoặc cảm biến phục hồi không tự làm xe chạy tiếp. Các ngưỡng trễ, hạn lệnh và quãng phanh phải được chốt bằng phép đo của cấu hình thật.

## Nền phần mềm hiện có

Mỗi lượt đưa xe từ chỗ khó tới một tư thế đích gần rồi dừng. Người lái quyết định đích tiếp theo. Chặng đầu đã hoàn tất trong mô phỏng; xe thật chưa thực hiện thao tác.

![Các khối của thao tác gần](images/toan-canh.svg)

*Sơ đồ phần mềm hiện có trên máy tính, trước khi phân chia sang Pi. Đây không phải sơ đồ bố trí thiết bị của phương án mới; nhánh xe thật còn thiếu điều kiện.*

## Tìm đường và thực hiện

Bộ lập đường tìm các đoạn tiến, lùi trong vùng thao tác. Đường phải phù hợp tư thế đầu và cuối, giới hạn chiều dài, số lần đổi chiều và khoảng trống cho toàn thân xe.

Đường tìm được còn phải chạy thử với bộ bám trong mô phỏng. Không đạt dung sai thì bị loại. Khi người dùng yêu cầu thực hiện, hệ thống kiểm lại đường, tư thế, phản hồi và điều kiện đứng yên.

![Vùng quét toàn thân từ quỹ đạo lập của cảnh cua hẹp](images/vung-quet-cua-hep.svg)

*Vùng quét từ đường lập của cảnh cua hẹp; chưa cộng sai số cảm biến và phanh của xe thật.*

Bộ bám hiệu chỉnh tốc độ, góc lái theo phản hồi và dừng trước khi đổi chiều. Vật mới, dữ liệu lỗi hoặc sắp vượt phạm vi có thể yêu cầu dừng. Dữ liệu phục hồi không tự làm xe chạy tiếp.

## Cảm nhận và định vị

LiDAR đo vật cản trong mặt quét và đối chiếu bản đồ để ước lượng tư thế. Vật thấp, vùng khuất và cảnh đối xứng có thể gây sai lệch. So sánh các lượt quét giúp kiểm chéo chuyển động nhưng vẫn dùng chung cảm biến.

Camera và AI bổ sung bằng chứng vật cản xuống mặt sàn. Vùng chưa rõ không được coi là trống; camera không xóa vật đã biết từ LiDAR hoặc người dùng. Các nguồn cần cùng hệ tọa độ và thời gian phù hợp.

Vùng che quanh thân xe trong bản đồ ảnh hiện có thể loại nhầm vật cản cách xe tới khoảng 10 cm. Cần kiểm lại phần này trước khi đưa xe vào khoảng hở nhỏ.

## Đánh giá độc lập

Kết quả được chấm lại bằng cách tính hình học riêng, xét tư thế cuối, khoảng hở, quãng đường và hành vi dừng. Có thử phản hồi trễ, nhiễu và mất mẫu. Kết quả này chưa thay thế phép đo trên xe thật.
