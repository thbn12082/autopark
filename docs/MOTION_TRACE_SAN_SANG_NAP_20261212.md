# Bộ ghi ESC–MT6701 1.7: đã kiểm ngoại tuyến, chưa nạp

> Cập nhật sau đó ngày 12/12: bản 1.7 đã nạp/verify và kiểm trung tính với ESC tắt đạt; xem [báo cáo hiện tại](NAP_17_TRUNG_TINH_20261212.md). Nội dung dưới đây giữ nguyên như hồ sơ đóng gói trước triển khai.

Ngày 12/12/2026. **Đã tích hợp kết quả ba agent, hoàn tất kiểm thử và đóng gói. Chưa xác định dứt điểm nguyên nhân motor không quay.** Lượt này không truy cập Pi/cổng serial, không ARM, không phát ga hoặc nạp bo.

## Kết quả cụ thể

| Phần | Đã hoàn thành |
|---|---|
| Firmware | Profile riêng `esp32s3_16mb_motion_trace`, phiên bản 1.7. Ghi góc MT6701 thô, đầu vào/tốc độ ước lượng, PWM yêu cầu và cạnh GPIO4 trong 4 giây. |
| Điều khiển | VehicleCore v1 vẫn sở hữu HELLO/ARM/COMMAND/STOP. Giao thức ghi v2 không cấp quyền chuyển động. Chưa ghi đúng phiên thì từ chối ARM; mất bộ ghi khi ARM/chạy thì chốt lỗi và đưa output về trung tính. |
| Ứng dụng | Chuẩn bị trung tính và một nhịp thử qua cùng đối tượng USB, đối chiếu boot ID. CLI mặc định chỉ in kế hoạch ngoại tuyến. App lái thông thường không được ARM bản 1.7. |
| Lưu bằng chứng | Lưu nguyên byte nhận trước khi giải mã, gồm byte lỗi; giữ tệp xuất dở, lỗi và bộ đếm. Lỗi trong lượt thử buộc STOP; sau khi nhận **mẫu trung tính mới**, vẫn cho xuất dữ liệu của lượt hỏng, đánh dấu không đạt. |
| Đánh giá | Đối chiếu GPIO với PWM yêu cầu, phát lại mean→speed, giữ dấu thật của số đo. Không coi PWM khớp hoặc lượt ghi hoàn tất là bằng chứng motor quay. |

Ba phần giao việc đã hoàn tất: giao thức/firmware; transport/đánh giá; rà soát độc lập và kiểm thử đối kháng. Hồ sơ ở `runs/motion_trace_20261212/agents/`. Agent chính tích hợp và chạy các bộ kiểm bên dưới.

Trong lượt hoàn thiện đã sửa tệp vector chưa có cờ trace và lỗi bộ nạp JSON C++ không đánh dấu nhận biết trường `close_speed_loop`. Bổ sung kiểm chuẩn bị: bánh phải tiếp tục đứng yên trong toàn capture trung tính, không chỉ ba giây trước capture. Bộ kiểm mới cũng phát hiện mất telemetry trước ARM, reset sau chuẩn bị, sai capture ID, CRC lỗi, tệp dở và lỗi đường truyền giữa nhịp thử.

## Bằng chứng kiểm thử

| Kiểm tra | Kết quả |
|---|---|
| Python liên quan | **683 đạt, 0 lỗi, 0 bỏ qua** — `tests_release.xml` |
| C++ host | **8/8 bộ đạt** — `native_final.xml` |
| Biên dịch firmware | Cả 4 profile motion trace / diagnostic neutral / threshold / sensor-only đạt |
| Kiến trúc | **0 vi phạm** |
| Xuất từ runtime C++ → giải mã Python | Đầy đủ; PWM và phát lại tốc độ khớp. Ca này cố ý gửi PAGE khi ARM nên giữ **1 lệnh bị từ chối**, chất lượng được báo không đạt đúng dự kiến. |

Đây là kiểm trên máy tính với cổng/đồng hồ/dữ liệu tổng hợp. Chưa kiểm RAM còn trống và thời gian thực của bản 1.7 trên ESP32; chưa có số đo motor mới. Không sửa thuật toán thu/ước lượng MT6701, dấu **+1**, hệ số **220980 µm/vòng**, ngưỡng bảo vệ hoặc readiness. Dấu ESC **+1 trong ứng viên** là cấu hình đối chứng, chưa xác minh chiều cơ bằng bản này.

## Gói đã chốt

[Manifest, checksum và kết quả](../runs/motion_trace_20261212/release_candidate/manifest.json) · [Nguồn chính xác đã đóng gói](../runs/motion_trace_20261212/release_candidate/source_snapshot.zip) · [Ảnh ứng dụng 1.7](../runs/motion_trace_20261212/release_candidate/firmware-motion-trace-1.7.bin)

- Ảnh ứng dụng: **325424 byte**; SHA-256 `74cc74312faf09e34e972e4b071421611671a7faba1707c3a85a18783193c724`.
- RAM tĩnh **168148/327680 byte**; flash theo linker **325053 byte**. Kích thước linker khác kích thước tệp nạp.
- 313 tệp nguồn/cấu hình/kiểm thử trong snapshot; nguồn firmware đã đối chiếu checksum với thư mục build ASCII. Các log và kết quả thất bại trước vẫn giữ riêng.
- Mặc định PlatformIO vẫn là `sensor_only`. Không tự nạp hoặc đẩy GitHub.

## Bước trên xe còn lại

**ESC vẫn BẬT theo xác nhận gần nhất.** Bản đang nạp vẫn là bản chỉ trung tính, 322400 byte, SHA-256 `844a9441500977090eb7408b0cd374f2762a0f445f1b33ee5618bb703e330b9f`. Bản này cố ý không nhận lệnh ga; điều đó không giải thích ngược lại những lượt motor thất bại trước khi nạp nó.

1. Người vận hành tắt ESC, giữ Pi/ESP32 bật và xác nhận mới. Sau đó mới sao lưu/đối chiếu bo và nạp ảnh ứng viên; mở USB có thể reset ESP32.
2. Giữ ESC tắt để kiểm ba giây trung tính và capture bốn giây; lưu/kiểm đạt rồi giữ nguyên kết nối USB.
3. Khi có xác nhận mới ESC bật, bánh kê cố định và người quan sát ở cạnh: chờ thêm 3,5 giây trung tính; chỉ xét **một nhịp tối đa 0,3 giây**, offset dự kiến không quá 45 µs, trần effort 120‰, ngưỡng tốc độ 0,15 m/s, TTL 150 ms, ghi tiếp sau STOP. Không quét, tăng mức hoặc tự thử lại. Chưa có nhịp nào được lên lịch.

Nếu GPIO đã có xung đúng mà bánh vẫn không quay, phép ghi chỉ khoanh vùng tới GPIO. Khi đó cần đối chiếu tín hiệu/GND tại đầu nối ESC, nguồn, cấu hình ESC và chuyển động quan sát được; không kết luận MT6701 hoặc motor hỏng chỉ từ đèn đỏ/số tốc độ. Pin LiPo 2S và vị trí cầu BATT trái đã có xác nhận/ảnh; nhãn MODE của ESC thực khác thứ tự trong tài liệu Hobbywing tham chiếu, nên không lấy riêng bảng LED tài liệu đó làm chuẩn cho thiết bị này.
