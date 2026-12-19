# Kiến trúc AutoPark

**Cập nhật 18/12/2026** — [Vòng điều khiển cục bộ trên Pi](FSD_TREN_PI.md)
là chế độ chạy riêng của FSD. Bản mặc định vẫn điều khiển từ laptop trong khi chờ
nghiệm thu trên xe. Hai chế độ không chia sẻ quyền mở USB.

**Một ứng dụng, các module có trách nhiệm và hợp đồng rõ ràng.** `bootstrap` ghép các thành phần; giao diện chuyển yêu cầu tới dịch vụ; `Session` giữ trạng thái và kiểm an toàn; các thuật toán xử lý dữ liệu miền. Đây là kiến trúc mã đang có sau đợt tái cấu trúc 10/12/2026.

[![Kiến trúc hệ thống](images/architecture/system.png)](images/architecture/system.svg)

[Bản nói và demo 3 phút](TRINH_BAY_KIEN_TRUC.md) · [Quy tắc đặt mã mới](QUY_TAC_KIEN_TRUC.md) · [Kết quả kiểm chứng](KIEM_CHUNG_KIEN_TRUC_20261210.md) · [Sơ đồ lắp dây](images/readme/wiring-sensors.svg)

### Đường nào được phép chạy?

Khi đổi đích, `PiView` gửi DỪNG với mã thu hồi mới. `PiConsole` cắt
quyền của đường cũ và xóa các mã phản hồi đã phát. Vòng điều phối
trên Pi chỉ xác nhận mã thu hồi sau khi xử lý xong công việc cũ, không
còn vé và bo ở trạng thái trung tính. Lúc ấy `PiView` mới cho lập đường
tiếp theo. `PiParking` giữ phiên và cấp vé một lần. `PiView` chỉ xác nhận đường sau
khi cập nhật lớp phủ cho đúng yêu cầu. `bootstrap/pi_parking.py` so lại
mã của bản vẽ trước START. Với phiên laptop, hai góc nhìn dùng
`ParkingService.route_token()` để kiểm thao tác bấm còn cùng bản đồ,
đích và phiên bản đường. [Luồng đổi đích và kết quả](FSD_TREN_PI.md).

Khi đích sát cản, `C1Preview` tính quãng trả thẳng từ thông số bù tải
và hãm. Bộ nối trong `cand_maneuver_arcs.py` giữ đích gốc, thêm
`TerminalBrake` vào quỹ đạo nếu cần và kiểm vùng thân xe. Bộ bám
chỉ dùng dữ liệu đó để nhả ga sớm trên đoạn thẳng cuối. Quyền phát
lệnh, kiểm C1 trực tiếp và xác nhận dừng vẫn do phiên điều khiển giữ.

`FastCollisionChecker` giữ hình học của một bản đồ và một lề tìm đường.
Trong bản dựng Pi, `geometry/_kernels.pyx` tạo chỉ mục C++ chỉ đọc.
Mỗi truy vấn nhận tư thế xe trong hệ bản đồ, xét bốn trục tách của
hai hình chữ nhật và trả kết quả trống hoặc vướng. Vật quá lớn được
kiểm riêng. Tọa độ nằm ngoài miền đánh chỉ số chuyển sang kiểm toàn
bộ vật cản. Phép xác nhận cuối dùng lại hình học vùng quét giữa các
tư thế. Chỉ mục không đọc cảm biến hay gửi lệnh.

## 1. Mỗi thành phần làm gì?

| Thành phần | Trách nhiệm | Mã cần mở khi trình bày |
|---|---|---|
| Khởi tạo | Chọn adapter, cấp phụ thuộc, xác định chủ sở hữu tài nguyên | [bootstrap/desktop.py](../autopark/bootstrap/desktop.py), [services.py](../autopark/bootstrap/services.py) |
| Danh mục trang | Bốn trang xe dùng cùng kết nối; Đỗ xe SIM chỉ nhận kịch bản | [bootstrap/pages.py](../autopark/bootstrap/pages.py) |
| Giao diện | Nhận thao tác, hiển thị trạng thái, hình học và cache | [ui/shell.py](../autopark/ui/shell.py), [ui/fsd_drive.py](../autopark/ui/fsd_drive.py) |
| FSD chạy trên Pi | Laptop gửi đích và mã đường. Pi giữ bản đồ, phiên, quyền chạy và điều khiển cục bộ | [PiView](../autopark/ui/pi_fsd.py), [PiConsole](../autopark/transport/pi_console.py), [PiParking](../autopark/application/pi_parking.py) |
| Thiết bị trên Pi | USB độc quyền, luồng C1, phản hồi ESP32 và ghép các tác vụ nền | [pi_devices.py](../autopark/transport/pi_devices.py), [bootstrap/pi_parking.py](../autopark/bootstrap/pi_parking.py) |
| Ca sử dụng đỗ xe | Chọn đích/ô, kiểm quyền thao tác, từ chối ngữ cảnh cũ | [ParkingService](../autopark/application/parking_service.py) |
| Tìm ô ở nền | Chụp ngữ cảnh yêu cầu, tìm ô hoặc dựng bản đồ; UI từ chối kết quả quá hạn | [slot_search.py](../autopark/application/slot_search.py) |
| Hợp đồng cổng | DTO và các thao tác mà dịch vụ cần; không truyền QWidget vào nghiệp vụ | [parking_ports.py](../autopark/application/parking_ports.py) |
| Adapter Qt | Đổi DTO sang thao tác bộ chọn ô/cửa sổ; giữ luồng tương thích | [QtParkingWorkspace](../autopark/ui/parking_workspace.py) |
| Phiên và an toàn | Máy trạng thái, worker, hủy tác vụ, START, phản hồi, dừng | [Session](../autopark/application/session.py), [VehicleLink](../autopark/application/vehicle_link.py) |
| Thuật toán | Lập/kiểm đường, bám đường, vùng quét, độ mới của dữ liệu | [planning/](../autopark/planning), [control/](../autopark/control), [safety/](../autopark/safety) |
| Dữ liệu và hình học | Pose/Scenario/Reading, đơn vị và truy vấn không phụ thuộc UI | [domain/](../autopark/domain), [geometry/](../autopark/geometry) |
| Kết nối/lưu trữ | Đọc/giải mã/truyền thiết bị, camera và ghi/phát lại dữ liệu | [transport/](../autopark/transport), [rig/](../autopark/rig), [video/](../autopark/video), [storage/](../autopark/storage) |

`lidar/`, `perception/`, `fusion/` xử lý quét, ảnh và bằng chứng môi trường. `simulation/` là mô hình xe để chạy thử; `evaluation/` chấm kết quả độc lập. Các CLI hiệu chuẩn/đánh giá vẫn còn để phục vụ đồ án, không phải luồng tự động chạy trên xe.

### Luồng kiểm thử trước khi chạy xe

Bản ghi C1 → `parking_rehearsal` dựng bản đồ và thêm hai biên ô → Session lập đường → mô hình động học sinh chuỗi tư thế → `parking_metrics` chấm và xuất CSV/JSON. Bộ chấm đọc tốc độ có dấu để đếm tiến, lùi và lần đổi chiều. Phiên mô phỏng đã lưu dùng cùng hàm chấm. Nhánh điều khiển C1 qua bo giả kiểm riêng phản ứng lúc khởi hành và dừng giữa hai chiều. [Báo cáo tiến, lùi và tự đỗ](BAO_CAO_THU_NGHIEM_NGOAI_TUYEN.md)

## 2. Điểm khởi tạo và quyền sở hữu

Điểm vào chính: `run_app.py → bootstrap.desktop.run_cli → run_application → build_window`. Parser ở `bootstrap/cli.py`; chính sách EcoQoS chạy trước khi dựng Qt. `ui.shell.main` chỉ còn cầu CLI tương thích, chuyển về cùng luồng khởi tạo.

- `AppServices` giữ **một kết nối ESP32 và một kho settings trong mỗi phạm vi ứng dụng**, dựng khi cần. Bốn trang xe nhận cùng connection; Đỗ xe SIM chỉ nhận scenario; các trang cấu hình dùng cùng settings.
- Kết nối được tiêm từ bên ngoài là **mượn**; chủ bên ngoài chịu trách nhiệm đóng. Kết nối do bootstrap tạo là **sở hữu**; AppServices yêu cầu đóng đúng một lần.
- Trang Kết nối nhúng chỉ mượn link. Retry trang hoặc một trang khác từ chối đóng không được làm mất kết nối của cả ứng dụng.
- Khi thoát, đóng trang/worker trước rồi mới giải phóng tài nguyên sở hữu. Việc chờ I/O thực hiện ở nền và có trạng thái kết quả; không tạo kết nối mới khi kết nối cũ chưa được xác nhận đóng.
- Vòng chờ reader nhả cổng có deadline 5 giây. Quá hạn trả Future lỗi và giữ phạm vi đóng, không coi cổng đã rảnh; không bảo đảm thời hạn cứng nếu backend native vi phạm timeout của chính nó.
- `shared_connection()`, `PAGES` và cách gọi `ShellWindow()` cũ là cầu tương thích tới bootstrap. Mã trang mới nhận phụ thuộc qua tham số.

Nút ngắt kết nối dùng `CarConnection.request_disconnect()`: khóa gửi lệnh, giữ cổng và đóng ở nền. Nhịp Qt không poll/gửi trong lúc đóng; lỗi đóng không được coi là cổng đã rảnh. `disconnect()` đồng bộ vẫn dành cho CLI/chủ vòng đời. Khi phiên tự đỗ đang mượn I/O, giữ đường đóng đồng bộ để tránh hai chủ I/O. Chi tiết và số đo ở [rà soát sau kiến trúc](RA_SOAT_SAU_KIEN_TRUC_20261210.md).

## 3. Hai phiên, một nguồn kết nối

**FSD 13/12:** [bài thẳng 50 cm](FSD_C1_50CM.md). `RemoteSensorLink` chuyển vòng C1 trực tiếp cho hàng đợi định vị; `FsdLive` sở hữu đăng ký theo Pi, phiên và hệ tọa độ. `FsdPoseSource` đóng băng lưới, đối chiếu chuyển động và xuất vận tốc dọc cùng dấu giờ tư thế. `FsdVehicleLink` dùng lại Session và kiểm START, theo dõi hành lang C1, mượn cổng chung độc quyền. `LidarThrottle` tách yêu cầu m/s khỏi phần dải ga; chỉ `send_manual_fraction` mã hóa mức ga cho bo 1.13. Kết nối, dựng bản đồ hay lập đường không phát ga.

Trong lượt FSD, `FsdVehicleLink` nạp gyro Z BNO085 từ cùng lô telemetry ESP32 vào `GyroMotion`. Bộ bám dùng vận tốc có dấu từ C1 và góc quay đã tích phân đến nhịp điều khiển. Khi đủ mẫu gyro, bộ định vị dùng góc quay để chỉnh nhẹ tâm tìm của vòng C1 kế tiếp. Tư thế khớp bản đồ, kiểm chéo C1 và các giới hạn độ mới vẫn quyết định quyền tiếp tục chạy.

Trong FSD, `PortfolioParams.prefer_aligned` cho thử đường thẳng hoặc hai cung nối các tư thế cùng hướng trước khi tìm trên lưới. Các bước kiểm va chạm và bám thử vẫn áp dụng. `FsdVehicleLink` đối chiếu chiều từng chặng với quỹ đạo đã duyệt. `LidarThrottle` dùng tốc độ C1 và quãng đường còn lại để bù khởi hành riêng cho tiến và lùi. Chỉ được khởi hành lại ở chặng đổi chiều sau khi xe đã chuyển động, bo đã về trung tính và có mẫu C1 đứng yên mới. `TrajectoryTracker` giữ yêu cầu ga 0 tại cuối từng chặng khi dùng FSD. Khi xe đã dừng, bộ bám kiểm sai số vị trí và hướng trước khi chuyển chặng. Nếu tư thế C1 thay đổi vài mm trong lúc giảm tốc, xe vẫn giữ yêu cầu dừng. `Session` xác nhận đứng yên, dung sai vị trí, góc và điều kiện nằm trong ô nếu có.

Khi đích FSD nằm phía sau và thân xe cần xoay 60–115°, `PortfolioParams.prefer_reverse_corner` cho phép thử một đường lùi liên tục trước các phương án còn lại. `plan_reverse_corner` giải bán kính và đoạn thẳng theo đúng tư thế đích. Nếu cần cua gắt, bộ lập đường mở dần bán kính trước vùng giảm ga. Chiều dài vùng này lấy từ `launch_stop_reserve_m`. Ứng viên vẫn phải qua kiểm tra thân xe, mô phỏng bám đường và giới hạn ô đỗ. Nếu không đủ chỗ và đích cho phép đổi chiều, `plan_reverse_adjustment` thử lùi theo cung rộng, tiến chỉnh hướng rồi lùi thẳng. Hai góc cung và chiều dài chặng tiến xác định hai đoạn thẳng còn lại theo đúng tọa độ đích. Mỗi chặng có quãng dự phòng khởi hành. Đường phải qua kiểm vùng thân xe, giới hạn thao tác và bám thử. Bài chỉ lùi bỏ qua phương án có chặng tiến.

Trên đường lùi một chặng do `plan_reverse_corner` tạo, nếu góc lái danh nghĩa tối đa không vượt 23°, quỹ đạo mang `reverse_corner_reserve_m` sang cả mô phỏng kiểm đường và bộ bám. `TrajectoryTracker` giới hạn bước tăng lái khi xe lăn theo tốc độ servo cấu hình. Lúc mới vào cua, bộ bám chờ tín hiệu tốc độ phản ánh đoạn cong trước khi cho phép chỉnh lái mạnh hơn. Khi bò chậm, giới hạn lái giảm dần từ 21° về 18,5° trong 7,5 cm trước vùng giảm ga. Góc bo trả về là góc đặt. Xe vẫn được chấm theo vị trí, hướng và ô đỗ đã chọn ban đầu. Bản ghi một chặng thiếu trường này vẫn dùng luật lái ban đầu.

Đường lùi có đổi chiều dùng khoảng dự phòng của quỹ đạo, hoặc của `FsdVehicleLink` khi bám qua C1. `Session` chuyển giá trị này vào `TrackerParams.reverse_load_reserve_m` và lưu cùng phiên. Trên cung, riêng số hạng hiệu chỉnh ngang dùng tốc độ lớn hơn giữa độ lớn vận tốc đo và tốc độ tham chiếu để tránh tăng lái khi xe chậm lại. Số đo thật vẫn dùng cho ga, kiểm lệch đường, kiểm tiến độ và dừng. Mỗi lần đổi chặng đều xóa lệnh lái trước.

`plan_reverse_adjustment` ưu tiên thử góc lùi 10,75° rồi 11° và tiến chỉnh 10° nếu đủ chỗ. Ứng viên tiếp theo giữ các góc 13–19° khi thiếu chỗ. Với cung rộng, tìm đoạn lấy đà sát mức tối thiểu 7 cm trước khi thử các phương án xa hơn. Trên đường ba chặng này, bộ bám giới hạn phần bẻ thêm cùng phía. Giới hạn góc sau hiệu chỉnh là 17,5–20° khi lùi và 17,5° khi tiến chỉnh, trừ khi góc danh nghĩa lớn hơn. Bộ bám không cắt góc danh nghĩa khi tính giới hạn này. Khi tăng lái, bộ bám còn xét tốc độ đổi góc của servo. Mức ga bám thường tối đa 52%. Trên các cung đầu 10,75–11° và 13–14° của đường lùi → tiến → lùi, chỉ xét bù khi cả góc yêu cầu lẫn góc đặt bo trả về vượt 15°, cùng bên với cung và lệch nhau dưới 3°. Phần thẳng không nhận bù này. `reverse_curve_support` dùng chung cho gợi ý trên nút chạy và điều khiển. `_curve_window` được kiểm trước khi dự phòng khoảng dừng và trước khi tính ga. [Kiểm thử điều khiển khi xe quay thiếu](../tests/test_fsd_steering_load.py).

`SteeringResponse` chỉ áp dụng cho quỹ đạo lùi → tiến chỉnh → lùi thẳng có dự phòng. Mỗi chặng bắt đầu với đáp ứng bằng 1. Sau mỗi 7 cm đủ dữ liệu, bộ bám so độ quay thân xe với góc quay dự đoán theo góc đặt servo trễ 100 ms. Giá trị ước lượng chỉ hiệu chỉnh góc danh nghĩa và được xóa khi đổi chặng. Cung lùi rộng giữ góc yêu cầu tối đa 17,5–18,5° tùy vận tốc, phần chỉnh thêm khi tiến trả dần về trần 15° trước điểm đổi chiều. Không thay đổi dung sai đỗ hay điều kiện dừng.

Với đích cách tâm trục sau tối đa 50 cm và cần quay 60–90°, bộ lập đường thử nối đoạn lùi thẳng bằng quãng dự phòng ngay trước lần đổi chiều đầu. Hai đoạn thẳng còn lại được tính lại để giữ đúng ô và hướng đích. Nếu vướng vật cản, bộ lập đường vẫn thử các ứng viên trước đây.

Với đích kéo tay hoặc ô của C1, `plan_rolling_connection` ưu tiên lấy đà thẳng nửa bề rộng xe trước cung tiến và khi lùi vào ô đã chọn. Bộ lập đường trừ đoạn này trước khi giải hai cung. `plan_shift` chia dịch ngang cho 3–6 chặng trong giới hạn đổi chiều, ưu tiên có đoạn lấy đà và trả thẳng trước khi hãm. Mỗi ứng viên phải khớp tư thế đích và qua kiểm vùng quét toàn thân xe.

Khi hướng đỗ gần ngược với hướng xe, `plan_rolling_reversal` tìm đường Reeds–Shepp có tiếp tuyến thẳng trước và sau từng lần đổi chiều. Đoạn đi thêm và đoạn quay về cùng điểm đều được kiểm tra trên bản đồ C1. Nếu vật cản ở một bên miệng ô, `plan_offset_entry` thử hai bán kính khác nhau để dịch điểm trả lái. Bộ kiểm tra tính khoảng hở của toàn thân xe trên cả hai cung.

**Bán kính từ dữ liệu xe.** Khi chưa có hệ số lái hiệu chuẩn, FSD đọc [giới hạn lập đường](../configs/fsd_turning_radius.json) theo khóa xe. Hai đoạn tiến trái với lệnh trên 25,5° cho bán kính tương đương xấp xỉ 0,91 m khi chia độ dời dọc C1 cho góc thân xe quay tính bằng radian. BNO085 cho kết quả gần với C1. Tạm dùng 0,92 m khi lập đường cho cả hai chiều trên xe này. Chưa đủ mẫu để xác nhận riêng từng chiều. Cấu hình này không thay đổi xung điều khiển servo hoặc trần ga.

Sau khi dừng, `FsdVehicleLink` ghi các điểm của đường đã giao cho xe vào `reference_path`. Luồng ghi tệp ghép số thứ tự lệnh với thời điểm vòng C1 để tính `c1_path_error`. Mỗi vòng hợp lệ được tính một lần, theo chặng tương ứng. Sai số ngang và góc bám đường được ghi riêng với sai số tư thế khi dừng. Đây là ước lượng từ cảm biến trên xe, chưa có hệ đo vị trí độc lập.

Với các ô chọn trên FSD, `portfolio` áp dụng cùng điều kiện về chiều dài chặng như khi kéo xe đích và kiểm chiều vào ô trước khi nhận đường. Chọn lại thân xe đích đang nằm trong ô có hai hướng để đổi kiểu đỗ. Kéo hoặc xoay vẫn là thao tác đặt đích thủ công.

**Bộ điều tốc dùng chung.** `FsdVehicleLink` kiểm hướng và khoảng dừng trên dữ liệu C1 thật. `LidarThrottle.update` kiểm hãm trước mọi nhánh trả ga. Khi xe lăn, mức bù phụ thuộc góc đã khớp giữa lệnh và bo, độ dời trên hai vị trí C1 và tốc độ lọc. Chỉ tăng khi cả hai xác nhận xe thiếu tốc, còn trong hạn và đủ đường hãm. Góc bo là góc đặt, chưa có cảm biến đo góc bánh.

**Từ C1 đến BNO085.** `PiParking` lấy mẫu trung tính, bàn giao `LongitudinalMotion` cho vòng điều khiển lúc START. Bộ dự báo dùng trục −Y dự kiến từ phép đẩy tay, tự kiểm dấu trên mỗi chặng, chỉ tích phân ngắn rồi neo lại theo C1. Tốc độ dự báo chỉ hiệu chỉnh trong ±0,015 m/s. Thiếu mẫu, rung mạnh, đổi chiều hoặc chưa kiểm được dấu thì dùng C1. Gyro Z hỗ trợ bù hướng. Dữ liệu gốc vẫn quyết định đứng yên và hành lang tránh vật cản.

**Hạn lệnh.** `packet` xử lý cả khởi hành và bù cua. `wire_ttl` trừ thời gian tính lệnh trước khi gửi, `commit_packet` chỉ cập nhật sau khi gửi thành công. Cùng vòng C1 chỉ được giữ hoặc nhả phần bù trong hạn cũ. Xem [kết quả đo](measurements/c1_imu_20261219.json).

Khi đổi chiều, `LidarThrottle` giữ ga 0 đến khi có mẫu C1 đứng yên mới hơn cả yêu cầu đổi chiều và phản hồi ga 0 của bo. Trên chặng lùi ngắn hơn quãng dự phòng khởi hành, nằm giữa hai chặng tiến, `TrajectoryTracker` cho phép bù thêm tối đa 2,5° so với góc danh nghĩa theo tốc độ lùi. Vẫn kiểm góc và vị trí ở cả hai điểm đổi chiều.


Khi đích nằm ngang hông xe, nhích lên trước trục sau tối đa nửa bề rộng xe, bộ lập đường thử cung lùi 10,75°, trả thẳng, tiến chỉnh rồi lùi thẳng. Sau lượt 11:07, đoạn trả thẳng cuối chặng lùi đầu lấy theo quãng dự phòng của bộ ga (hiện là 20,02 cm). Tốc độ đặt trên cung tăng dần từ 10 lên tối đa 12 cm/s rồi hạ trước đoạn thẳng. Đây là tốc độ đặt của quỹ đạo, không phải số đo tốc độ thật.

Khi ô nằm chếch phía trước, `plan_forward_setup` thử tiến ra xa ô rồi lùi cong vào ô, mỗi chặng kết thúc bằng đoạn thẳng. `TrajectoryTracker` giới hạn góc sửa hướng trên đoạn lùi thẳng cuối ở 10° để tránh bẻ lái quá mạnh khi xe chậm. Cả hai phương án chỉ dành cho bài lùi vào ô có cho phép đổi chiều. Mỗi đường phải vượt qua kiểm tra thân xe, vật cản và bám thử.


Với đích cách trục sau trên 0,5 m tới 1 m và lệch hướng 85–95°, bộ lập đường thử trả thẳng trước lần đổi chiều đầu. Đoạn trả thẳng bao gồm quãng dự phòng dừng và 6 cm rút bù tải. Nếu không đủ chỗ, bộ lập đường vẫn kiểm các phương án khác. [Kiểm thử theo lượt 10:39 và bài 90° hai phía](../tests/test_reverse_load_1039.py) giả lập lực cản từ 6°, tác động lái trễ 100 ms và đáp ứng độ cong 68%. Đây là giả định kiểm thử trên sàn rộng.

**[Hiệu chuẩn ga chung](HIEU_CHUAN_GA_CHUNG.md).** `ParkingService.plan_calibration` dùng cùng phiên và bản đồ C1 với FSD. Bộ lập đường kiểm tra cả hai chặng chữ S. Chỉ thao tác xác nhận bám đường mới cấp quyền chạy. Sau khi lưu nhật ký, `storage.drive_profile` ghép phản hồi ESP32 với C1 bằng đồng hồ I/O rồi ghi nguyên tử nếu đủ dữ liệu. Mỗi lượt FSD nạp một bảng bất biến. `LidarThrottle` tra bảng theo chiều, tốc độ và góc đặt, không dùng tên bài. `MeasuredTurn` đối chiếu độ quay từ C1 và BNO085 trước khi bù góc. [Kiểm thử](../tests/test_shared_drive_profile.py).

**Xác nhận dừng.** Khi chưa có ACK sau nửa hạn DISARM, `VehicleIO` chỉ gửi thêm một yêu cầu DISARM với số thứ tự mới trong cùng hạn. Báo cáo `disarm_evidence` tách ACK đúng phiên và đúng loại khỏi telemetry nhận sau yêu cầu. ACK quá hạn không mở quyền chạy. Cầu SSH tiếp tục đọc lệnh trong khi chờ trả dữ liệu về laptop. [Kiểm thử ACK và nghẽn đường trả](../tests/test_fsd_disarm_ack.py).

**Chiều hiệu chuẩn.** `ParkingService.plan_calibration` đặt đích cách trục sau 10 cm theo chiều được chọn. Bộ nối cung kiểm hình học thân xe theo chiều đi thực tế. Khi lùi trước, bài ngắn dành 8 cm cho mỗi cung nhẹ và 16 cm cho mỗi cung gắt. Bộ lưu kiểm thứ tự lệnh khớp hai chặng đã lập và đủ dữ liệu hai chiều. Khi khớp bảng ga lùi, cung rộng tới 11° được tách khỏi các cung trên 11° đến 16° để tránh so sánh hai mức tải khác nhau.

Nhật ký giữ số gói STOP cuối ở `end_stop_seq` kể cả khi bộ bám kết thúc bằng DONE. Trên Pi, `FsdControlLoop` chỉ ghi `neutral_confirmed=true` nếu sau ACK còn nhận được mẫu mới cùng phiên báo DISARMED, ga 0 và không lỗi trong hạn DISARM ban đầu. Trạng thái này mô tả đầu ra ESP32. Vị trí và chuyển động của xe vẫn phải đối chiếu bằng C1.

Khi khớp bảng ga sau lượt đo, `_frame_times` dùng `device_time_ms` để phân biệt các khung ESP32 đến cùng lúc qua Wi-Fi. Độ lệch với đồng hồ I/O được ước lượng từ khung có trễ nhỏ nhất. Thời gian gốc của nhật ký và các giới hạn khi chạy được giữ nguyên. Nếu bộ đếm quay ngược, lặp, thiếu hoặc hai đồng hồ không khớp, phần mềm giữ lại bảng cũ.

**Vòng đời bảng đo.** `Fsd2DPanel` quản lý bảng bất biến dùng chung cho FSD 2D và 3D theo phiên bản đường, khóa xe và bản đo đã đọc. Khi lập đường, bộ lập nhận hệ số lái. Khi bấm **Đi bám đường**, liên kết nhận chính bảng đã dùng để lập đường. Tệp cập nhật sau đó chỉ có hiệu lực khi lập đường mới. Nếu khóa xe thay đổi trước START thì phải lập lại. `save_measured_profile` trả về bảng sau khi thay tệp thành công để giao diện báo số điểm và hệ số lái. [Kiểm thay bảng và đổi xe](../tests/test_calibration_reuse.py).

[Phép kiểm qua hai phiên ứng dụng](../tests/test_vehicle_trial.py) dùng [luồng APB1 trong bộ nhớ](../tests/pi_firmware_stream.py) để chuyển byte giữa `SshSerialPort` và mô hình firmware. Hai lượt dùng hai cửa sổ và hai phiên giao thức riêng. Tệp trao đổi nằm trong thư mục tạm của phép thử. Cầu nối không mở USB hay SSH, nên kết quả chỉ xác minh phần mềm.

**Cùng phiên sau hiệu chuẩn.** FSD 2D và 3D cùng chuyển thao tác **Đích mới** đến `Fsd2DPanel`. Khi luồng bám đã trả cổng, thao tác này và **Ctrl+R** bỏ đích, đường và các vòng C1 thu trong lúc người dùng chuyển hộp. `FsdLive` đăng ký định vị lại trên cùng luồng Pi bằng bản đồ mới. Lần lập đường kế tiếp đọc bảng hiệu chuẩn đã lưu. [Kiểm thử không kết nối lại](../tests/test_vehicle_trial.py) dựng cả hai bản đồ từ tia C1 tổng hợp, kiểm thời điểm vòng đầu, số phiên bo, hai lần xác nhận riêng, thân xe giữa hai hộp và phản hồi trung tính.

**Nhịp chạy thật trên Pi.** Sau khi người dùng xác nhận START và phiên đã vào RUNNING, `FsdControlLoop` là nơi duy nhất gọi `Session.advance` trên cổng SSH mượn từ Kết nối xe. Đồng hồ VehicleIO quyết định bước điều khiển. Qt lấy tư thế mới nhất để vẽ, chuyển yêu cầu dừng và nhận kết quả sau khi luồng kết thúc. Khi mất phản hồi giao diện quá hạn của phiên, bộ điều khiển yêu cầu dừng. Không kéo dài hạn gói bù hay gửi lại lệnh cũ. Khi đóng app hoặc ngắt kết nối, chủ cổng dừng và kết thúc trước khi trả cổng. Nhật ký `control_loop` ghi khoảng trễ lớn nhất của UI, vòng điều khiển, mỗi bước và giữa hai lần gửi. [Kiểm thử tách nhịp và lùi vuông góc](../tests/test_fsd_control_loop.py).

**Bài lùi 90° sau khi tiến chỉnh.** Khi kéo xe đích trong FSD 2D hoặc 3D, nếu đích chếch phía trước và quay đuôi về phía ô, bộ lập đường thử tiến chỉnh rồi lùi. Trong khoảng 5° quanh góc vuông, bộ lập đường xét cả ô lệch ngang tới 80 cm và giữ nguyên hướng đích. Bài chỉ lùi vẫn cấm chặng tiến. [Kiểm thử thao tác kéo đích](../tests/test_vehicle_trial.py) dùng C1 và bo giả.

**Cua ngắn gần góc vuông.** Với đích tự do ở phía trước có cả hai khoảng dịch nhỏ hơn bán kính quay tối thiểu, `plan_compact_corner` thử lùi thẳng lấy chỗ, tiến một cung rồi lùi thẳng. Bán kính được tính để cả hai đoạn lùi còn chỗ khởi hành và dự phòng 3 cm cho sai số ở điểm đổi chiều. Mỗi phương án vẫn phải qua kiểm thân xe, kiểm bám thử và giữ chính xác tư thế đích. Không áp dụng cho bài ấn định chiều hoặc không đủ số lần đổi chiều.

**Ô C1 có hướng vào.** `plan_parking_arcs` lọc ứng viên theo chiều chặng cuối trước khi xếp hạng. Các chặng lấy chỗ có thể chạy chiều ngược lại. Từng chặng trong ứng viên này phải dài hơn quãng dự phòng khởi hành cộng 1 cm. Bộ lập đường vẫn kiểm cả thân xe trong ô và bám thử trước khi nhận.

**Vào ô vuông góc.** Khi dò ô C1, `slot_search` đề nghị `slot_finder` chừa thêm một lề ở đáy ô nếu cả hai thành, lòng ô và lối vào đều đạt. Thao tác kéo xe trong FSD giữ nguyên tọa độ và góc người dùng chọn. `portfolio` xét hướng thân xe, độ lệch ngang và bán kính quay để thử `plan_perpendicular`. Khi tiến vào, xe có thể tiến lấy góc, lùi chỉnh hướng rồi tiến thẳng. Khi lùi vào, bộ lập đường ưu tiên trả lái trước vùng hãm và kiểm cả thân xe trên từng đoạn. Đường dành cho bài chỉ lùi vẫn chỉ có số lùi. [Kiểm thử hình học](../tests/test_fsd_reverse_adjustment.py) và [đặt đích trên FSD](../tests/test_fsd_full_catalog_drive.py).

**Đáp ứng lái.** `control.drive_profile` so sánh góc quay từ C1 và BNO085 với độ quay theo mô hình xe đạp trên từng cửa sổ đo. Góc từ BNO085 được ước lượng bằng trung vị vận tốc góc nhân với thời lượng cửa sổ. Mỗi kết quả là một tỉ số không có đơn vị. Bốn nhóm chiều chạy và phía đánh lái phải đồng thuận. `storage.drive_profile` lưu trường tùy chọn `steering_gain` cùng bảng ga. Bảng cũ thiếu trường này vẫn đọc được. `portfolio` dùng bản sao cấu hình để giảm độ cong cực đại khi hệ số nhỏ hơn 1. Giới hạn cơ khí và khóa nhận dạng xe giữ nguyên. `Session` chuyển hệ số cùng lượt cho bộ bám. Trên các chặng có bộ ước lượng riêng, bộ bám tránh bù hai lần.

`fit_calibration` ước lượng độ trễ từ lúc góc đặt qua 0 đến khi BNO085 đổi dấu vận tốc quay. Hai nhánh chữ S phải ngược phía, mỗi nhánh có đúng một lần chuyển hợp lệ, độ trễ trong khoảng 0–160 ms và chênh nhau tối đa 25 ms. Khi khớp độ cong, thuật toán ghép C1 và BNO085 với góc đặt ở cửa sổ sớm hơn theo độ trễ đo được. Khi thiếu bằng chứng về độ trễ, thuật toán giữ cách ghép cùng thời điểm. Cả hai cách đều phải đạt cùng điều kiện đồng thuận của bốn nhóm. `CalibrationFit` trả về bảng bất biến cùng `steering_delay_ms` và `steering_issue` cho bộ lưu. Hai trường sau chỉ để kiểm tra kết quả, không thay đổi nhịp phát lệnh hoặc thời hạn của mẫu.

Đối với đích song song, `portfolio` và bộ nối cung dùng chung giới hạn độ cong theo đáp ứng đã đo, chừa biên sửa lái. Nếu hai cung lùi cần vượt giới hạn này, bộ lập đường ưu tiên phương án lùi rồi tiến chỉnh đủ dài khi được phép đổi chiều. Tọa độ và hướng đích vẫn giữ nguyên.

Khi người dùng kéo đích gần trục sau và xoay nhiều, `portfolio` có thể dùng hai phương án tiến–lùi–tiến của bài chỉnh hướng. Điều kiện xét dựa trên vị trí tương đối, chênh lệch góc và số lần đổi chiều cho phép. Bộ nối cung kiểm tra riêng chiều dài khởi hành và hãm của từng chặng. Các bài bắt buộc một chiều vẫn giữ yêu cầu gốc.

**Trả lái.** `_shallow_entry` nối hai cung trái dấu để sửa lệch nhỏ trong suốt chặng. `plan_parallel_correction` tính ngược từ đích khi cung lùi trực tiếp vượt độ cong đã đo. Đoạn lùi kết thúc bằng đường thẳng, sau đó xe tiến chỉnh nếu yêu cầu cho phép đổi chiều. Khi C1 lần đầu báo đã tới đích và đứng yên, `FsdVehicleLink` còn đối chiếu phản hồi ga 0 đúng số thứ tự. Hết thời hạn mà chưa xác nhận thì dừng và báo lỗi. Kiểm DISARM và phản hồi sau ACK trên Pi vẫn chạy riêng.

**Dự báo khoảng dừng trong FSD.** Hai góc nhìn chuyển giới hạn tuổi tư thế của nguồn C1 vào cùng bộ lập đường. [C1Preview](../autopark/planning/c1_preview.py) nhận bản đồ, quỹ đạo và thông số xe, dùng chung công thức quãng hãm với [c1_guard](../autopark/safety/c1_guard.py). Mỗi chặng được xét riêng với góc lái danh nghĩa, góc trước đó và góc bù dự kiến. Nếu một phương án dễ phải dừng, bộ lập đường tìm phương án khác. Dự báo chỉ lấy mẫu. Khi xe chạy, từng lệnh vẫn phải qua kiểm tra với vòng C1 trực tiếp.

**Lấy chỗ trước khi vào ô.** Nếu một cung không vừa ở vị trí hiện tại, [bộ lập đường](../autopark/planning/cand_maneuver_arcs.py) tính vị trí đổi chiều từ giao điểm hai tiếp tuyến và bán kính quay. Xe có thể tiến thẳng lấy chỗ rồi lùi theo một cung, hoặc làm ngược lại nếu cần tiến vào ô. FSD giữ nguyên đích, chừa đoạn thẳng để lấy đà và hãm, kiểm cả thân xe trong lúc lấy chỗ. Bài chỉ tiến hoặc chỉ lùi không dùng cách này.

**Đổi góc nhìn sau khi xe khựng.** Khi lập lại đường từ xe đã dừng, FSD dùng lô quét mới làm gốc. Nếu cả hai lô thuộc cùng phiên đo và có dữ liệu dịch chuyển, FSD có thể ghép thêm góc nhìn trước lượt chạy. Nguồn đổi hoặc xe bị dịch khi chờ sẽ hủy yêu cầu khôi phục đích. Lập lại đường không khởi động động cơ.

**Phản hồi đầu lượt.** Nếu vòng C1 kế tiếp đang được xử lý và bo vẫn trả khung trung tính trước lệnh đầu, liên kết có thể chờ trong hạn gói đã phát, tối đa hai chu kỳ phản hồi và không quá 50 ms. Liên kết không gửi ga trong lúc đợi. Nó kiểm tra số lệnh, trạng thái RUNNING, con quay và vật cản trước khi tiếp tục. [Kiểm thử phản hồi](../tests/test_fsd_first_running.py).

**Lưới chi tiết C1.** Trên lưới dùng để kiểm đường, `OccupancyCounts` tính thứ tự cắt hai cạnh ô giữa các mẫu của cùng tia. Chỉ ô có phần tia đi xuyên bên trong mới nhận thêm lượt đi qua. Tia chạm đỉnh và ô có phản hồi trúng được loại khỏi phép cộng này. `RealLidarMap` vẫn chặn vùng chưa quan sát ở lưới nền.

**Tường trùng mép ô.** Khi dựng bản đồ từ một chỗ đứng, `_matching_layer` kiểm tra riêng hai trục của các điểm chạm. Nếu cả lô liên tục tập trung sát biên ô, hàm dựng lại một lưới phụ từ tia gốc, dịch gốc lưới nửa ô theo trục đó. Chỉ dùng khi số ô có phản hồi giảm ít nhất 10%. `build_fsd_source` kiểm tra kích thước và độ lệch rồi đóng băng lưới phụ cho bộ định vị. Vật cản của bộ lập đường và tia dùng kiểm tra hành lang vẫn lấy từ dữ liệu ban đầu. [Kiểm thử vị trí tường và chiều chuyển động](../tests/test_fsd_localization.py).

Khi bắt đầu chặng thẳng sau đổi chiều, `TrajectoryTracker` giới hạn tốc độ vi chỉnh quanh tâm theo tốc độ servo đã cấu hình. Chỉ áp dụng khi xe còn đứng yên, đã đặt xong góc ban đầu và cả hai lệnh đều nằm trong dung sai chỉnh lái. Điều kiện xác nhận chiều, góc đặt, ga 0, thời hạn và khoảng hãm giữ nguyên.

**Sửa hướng cuối cung lùi.** Trên chặng cuối dài hơn quãng dự phòng, khi góc đặt đã theo kịp cung và xe đang lăn, bộ bám có thể dùng thêm tối đa một bước servo để sửa lệch hướng. Phần hiệu chỉnh giảm dần khi xe chậm lại hoặc tới gần đích. Giới hạn cơ khí, tốc độ quay servo và dung sai cuối vẫn giữ nguyên.

Đường một lần đổi chiều có đoạn trả thẳng dùng `SteeringResponse` để đo đáp ứng từng chặng, xóa ước lượng ở lần đổi chiều. Khi xe còn lăn và đã quan sát được hụt góc, trần hiệu chỉnh tăng dần tới 20° lúc tiến và 23° lúc lùi, vẫn tuân theo giới hạn cơ khí, tốc độ servo và vùng hãm. Sai số ở điểm dừng đổi chiều vẫn phải nằm trong 3 cm và 5°.

### FSD trên xe và hai mô-đun C

Cả FSD 2D và 3D sử dụng cùng một phiên. [Bộ khớp C1](../autopark/lidar/_c1_native.c) chấm điểm tư thế và nội suy khoảng cách. [Bộ tính ga lái](../autopark/control/_drive_native.c) nhận các giá trị hữu hạn theo đơn vị m, s, rad và phần dải ga. Các hàm trả tốc độ hãm, ga cơ sở, mức bù lùi, lực giữ cuối cung, góc bám và giới hạn bước servo. Hai mô-đun không giữ phiên, không mở cổng và không tự điều khiển xe. [Cấu hình đóng gói](../setup.py) khai báo cả hai phần mở rộng tùy chọn. Máy chưa biên dịch dùng đường tính NumPy và Python. Nhật ký xe lưu `drive_backend`, `forward_gains` và `reverse_gains`.

Khi chưa có bảng hiệu chuẩn riêng, FSD lấy [đáp ứng lái theo chiều và bên](../configs/fsd_turning_radius.json) nếu mã xe, firmware và cấu hình trùng khớp. `SteeringResponse` dùng hệ số ban đầu để ước lượng góc cần đặt, rồi cập nhật theo độ cong quan sát được. Góc ESP32 báo về là góc đặt. Đến gần cuối cung, `TrajectoryTracker` giảm phần chỉnh thêm khi xe chậm và giới hạn bước servo theo thời gian thật.

Trong lượt đỗ thật qua Pi, nếu chưa có bảng hiệu chuẩn riêng, `FsdVehicleLink` chuyển ba mức `reverse_cruise` đã đo vào `LidarThrottle` trước khi khởi hành. [Số đo ga lăn](measurements/ga_lan_20261218.json) lấy trung vị theo từng lượt. Bộ tính C hoặc Python chỉ sử dụng bảng trên cung lùi đủ chỗ hãm khi cả hai số đo còn cho thấy xe lăn đúng chiều. Trong khoảng 7,5–9,5 cm/s, mức tham chiếu giữ nguyên theo góc lái. Ngoài khoảng này, phần chỉnh theo tốc độ giới hạn ở ±2 điểm phần trăm. Khi gần trần tốc độ, trả lái, sắp vào vùng hãm hay mất chứng cứ chuyển động, xe giảm hoặc hủy phần bù. Mức tham chiếu không thay thế kiểm tra dừng. Nhật ký lưu bảng đã chọn và đánh dấu nhánh tính bằng `curve_mode=cruise`. Đây là cấu hình thử trên xe, chưa nghiệm thu.

`LidarThrottle` giữ lịch sử vòng C1 theo từng chặng. Khi lùi, phần bù giảm theo xu hướng tăng tốc trước khi đạt tốc độ đặt. Nếu bước dọc kèm nhiễu ngang, ba khoảng đo liên tiếp có thể xác nhận xe còn lăn để giữ hoặc hạ mức bù cũ trong tối đa hai vòng. Trong vùng dự phòng dừng, mức bám thường vẫn giới hạn ở 52%. `FsdVehicleLink` chờ công bố vị trí tối đa 5 ms khi chạy qua Pi. Xác nhận RUNNING đầu tiên có hạn riêng theo chu kỳ phản hồi của bo và thời gian còn lại của lệnh.

`Session` lấy thời gian thật của cổng I/O khi bám qua Pi. Khi một nhịp bị trễ, `MirroredWorld` cập nhật tư thế mới nhất và kiểm toàn bộ vùng quét giữa hai tư thế. Bộ điều khiển không phát dồn các lệnh đã lỡ. Luồng C1 nhận vòng thô cho kiểm vật cản trước khi khớp vị trí. Các phản hồi đơn lẻ lặp lại được đếm theo từng vòng với bốn gốc lưới lệch nửa ô. Chỉ ô thực sự chứa điểm mới được đánh dấu. Lưới này tách khỏi lưới định vị.

Khi vòng kế đang được xử lý, `FsdVehicleLink` giữ quỹ đạo và dự trù tối đa 20 ms chờ lúc khởi hành, 30 ms khi bù cua, chừa 40 ms trước hạn lệnh. Đây là ngân sách lập lịch. Hạn thực vẫn được kiểm trước khi gửi. Nếu mẫu cũ hết hạn nhưng có vòng kế đang khớp, liên kết có thể gửi một gói ga 0 `C1_WAIT`. Hạn gói này là mốc sớm hơn giữa hạn gói trước và 80 ms sau hạn mẫu. Nhịp tiếp theo đọc lại cảm biến và tính lệnh mới. Khi mất luồng, hết hạn hoặc gặp vật cản, hệ thống dừng và cần START mới.

[Thông số đo trên xe](../configs/fsd_turning_radius.json) gắn với cấu hình xe, địa chỉ và phiên bản bo. FSD ưu tiên bán kính rộng hơn nếu tư thế đích yêu cầu lùi trái. Khi thiếu bảng hiệu chuẩn riêng, `SteeringResponse` lấy hệ số từng phía làm giá trị ban đầu, sau đó cập nhật từ quãng đã lăn. Với cung lùi đủ dài, bộ lập đường định hình tốc độ trước khi kiểm hành lang. Bộ ga đặt mức nền theo góc bẻ, bù theo tốc độ lọc và độ dời giữa các tư thế C1. Tốc độ đặt thay đổi không làm mất lịch sử tư thế. Bước lùi ngắn 1–2 mm chỉ có thể giữ hoặc hạ mức đã gửi nếu hai khoảng liên tiếp cùng chiều và tổng độ dời đủ 4 mm.

Dải bắt đầu hãm và dung sai nghiệm thu có vai trò riêng. Ở chặng cuối, xe đã lăn và C1 xác nhận đứng yên trong dung sai có thể yêu cầu ga 0 ngay. Phiên vẫn kiểm vị trí, hướng, thân xe trong ô nếu có, phản hồi trung tính và xác nhận tắt lái. Không tự ghi lại kết quả các lượt đã dừng trước khi sửa.

**Đường dữ liệu C1 và điều khiển.** Pi đóng gói C1 Standard dưới dạng `C1Q1` gồm góc 1/64 độ và cự ly 1/4 mm. Tia mất giữ trạng thái chưa biết. Bộ nhận đọc được cả JSON cũ. Ảnh JPEG lớn được chia thành các phần 32 KiB để có thể gửi vòng C1 đang đợi giữa hai phần. Đây vẫn là một kết nối SSH và một cổng C1. Bộ định vị dùng lại nội suy và điểm đã sắp xếp. Không bỏ bước kiểm chéo hay dùng vòng quét thiếu để xác nhận đường trống.

`LidarMotion` ưu tiên hai khoảng cuối nếu cả hai cùng xác nhận thay đổi tốc độ. `C1GyroEkf` dùng tốc độ dọc từ C1, góc quay BNO085 để dự báo và tư thế C1 để hiệu chỉnh. Chỉ dùng kết quả cùng dấu giờ cho dự báo khi xe đang lăn. Nếu mất gyro, đổi chiều, ngừng lăn hoặc kết quả lệch C1 quá 2 mm hay 0,5°, bộ lọc bỏ hiệu chỉnh. Các chốt tốc độ, tuổi dữ liệu và dừng không lấy tốc độ suy ra từ ga.

`LidarThrottle` bù tải thích nghi và tích phân có giới hạn khi C1 xác nhận tiến triển. Mỗi mẫu mới chỉ cập nhật một lần. Phần tích phân và tỉ lệ bổ sung tối đa 3 điểm phần trăm và vẫn nằm trong trần bám 52%. Bộ nhớ được xóa khi dừng, đổi chiều, mất mẫu hoặc vào vùng hãm. Có thể kiểm tra `rolling_correction` và số lượt dự báo dùng EKF qua `ekf_pose_updates` trong log.

`ReplanTicket` giữ đích, hướng và hình học ô sau một lần dừng vì không tiến triển. Phải có DISARM, bo ở trung tính, cùng nguồn C1, tư thế đứng yên và lô quét mới. Hệ thống tính lại đường một lần, giữ nguyên dung sai và chờ người dùng xác nhận. Khi đổi luồng, mất C1, dừng tay hoặc gặp vật cản, không tự thực hiện bước này.

| Không gian làm việc | Session | Dữ liệu | Có tự bật lái không? |
|---|---|---|---|
| Đỗ xe | Riêng cho sa bàn/xe mô phỏng | Kịch bản SIM | Không |
| FSD 2D + FSD 3D | Dùng chung một Session C1 của Quan sát xe | C1 live từ Pi | Không |
| Kết nối/Lái tay/Cảm biến/Quan sát | Mượn cùng kết nối ESP32 qua AppServices | Telemetry chung, một reader | Kết nối không tự ARM |

Hai góc nhìn FSD cùng đích và quỹ đạo; đổi góc nhìn không tạo một xe hay kế hoạch thứ hai. Khi xem trước/chạy xe ảo trên bản đồ C1, `sensor_pose` vẫn là xe tham chiếu, còn `simulated_vehicle` là xe ảo đang chuyển động. Bản đồ không trôi theo xe ảo.

FSD trong Quan sát xe giữ `live_only`: không nạp C1 từ tệp. Đường ghi/nạp bản ghi chỉ còn ở công cụ độc lập và adapter tương thích. Bản đồ tương đối, đích nháp hoặc nút có thể bấm không phải bằng chứng xe thật đủ điều kiện chạy.

## 4. Một thao tác đi qua những đâu?

Ví dụ: kéo xe đích, tính đường rồi xem trước.

```mermaid
sequenceDiagram
    actor N as Người dùng
    participant U as FSD / ParkingBridge
    participant P as ParkingService
    participant A as QtParkingWorkspace
    participant S as Session
    participant T as Planner và Rollout
    N->>U: Thả xe đích
    U->>P: set_goal(x, y, yaw, expected=token)
    P->>P: Kiểm quyền, nguồn, số hữu hạn, biên
    P->>A: edit(hành động)
    A->>P: Thực hiện trong giao dịch chỉnh
    P->>S: set_goal_pose; hủy kế hoạch cũ
    N->>U: Tính đường
    U->>P: request(PLAN)
    P->>A: execute(PLAN)
    A->>S: Qua window.plan → plan_async
    S->>T: Lập đường và chạy thử bộ bám
    T-->>S: Kết quả và bằng chứng kiểm
    S-->>U: READY nếu đạt; EDITING nếu không đạt
    N->>U: Xem trước
    U->>P: request(PREVIEW)
    P->>A: execute(PREVIEW)
    A->>S: Qua window.preview
    S-->>U: Tư thế xe ảo cho cả 2D và 3D
```

`ParkingEditToken` chứa phiên bản nguồn và định danh bản đồ/sa bàn/cấu hình/tư thế/đích. Nếu ngữ cảnh đổi trong lúc kéo hoặc trước khi giao dịch chỉnh chạy, dịch vụ từ chối thao tác cũ. Giá trị `request(...) == True` chỉ có nghĩa **đã chuyển yêu cầu**; `Session` và `VehicleLink` vẫn có thể từ chối START.

Các quyền `can_plan`, `can_preview`, `can_run`, `can_stop` do dịch vụ tính lại từ trạng thái hiện tại. Không sao chép các luật này thành một bộ khác ở widget.

## 5. Luồng thuật toán và luồng cảm biến

Luồng thuật toán: **dữ liệu → bản đồ → chọn ô/đích → tìm đường theo từng mức → kiểm toàn thân và rollout → READY → kiểm START → bám đường → dừng trước đổi chiều → kết thúc**. `planning/portfolio.py` điều phối các mức tìm kiếm; `control/tracker.py` bám quỹ đạo; `Session` quản lý chuyển trạng thái. Panel giảng dạy đọc trace thực của planner, không tự suy ra thuật toán đã dùng.

Luồng cảm biến: Pi gửi camera/C1 qua `rig/remote_view_link.py`; `PiLidarSource` và `PiCameraFeed` tiêu thụ cùng luồng. ESP32 gửi telemetry qua `transport/vehicle_io.py`; giám sát chuyển thành `Reading`. Lớp vẽ chỉ dùng dữ liệu/độ mới và các kiểu miền, không sở hữu cổng thiết bị.

**Bản chạy mô hình 1.13 (13/12/2026):** ESP32 nhận mức ga và góc lái, phát PWM mạch hở; không có driver encoder, không tạo số đo vận tốc từ lệnh. Application sở hữu phiên kết nối và quyền điều khiển; transport giữ giao thức, hạn lệnh và trạng thái bo; UI chỉ đổi thanh mức ga % thành lệnh trong dải bo công bố. Giữ phím thì chạy liên tục, nhả phím về trung tính; Dừng hoặc mất kết nối tắt quyền chạy. BNO085 kiểm chéo hướng quay.

Quy ước: tọa độ mét, góc radian trong thuật toán, gốc tại tâm trục sau; giao diện đổi đơn vị khi hiển thị. Mẫu có nguồn/dấu giờ/độ hợp lệ. Dữ liệu không hợp lệ hoặc chưa quan sát không được tự biến thành vùng trống.

## 6. Phân bố trên ba thiết bị hiện tại

| Thiết bị | Vai trò trong FSD trực tiếp |
|---|---|
| Laptop | `PiView` hiển thị 2D/3D, chọn đích, duyệt đường, START và DỪNG. `PiStream` xử lý SSH riêng, ràng buộc nhịp giao diện. |
| Raspberry Pi | Dịch vụ `autopark-fsd.service` giữ C1 và ESP32, dựng bản đồ, định vị, lập và bám đường, ghi log. |
| ESP32-S3 | Đọc BNO085, phát PWM ga và lái, tự thu hồi lệnh quá hạn. |

Khi mất kết nối, dịch vụ hủy quyền và trả xe về trung tính. Giao diện nối lại kênh quan sát, xóa đường cũ và đợi C1 mới. Chỉ người lái mới khởi động được lượt khác. Xem [vòng đời dịch vụ](FSD_TREN_PI.md).

## 7. Ranh giới được giữ bằng gì?

[check_architecture.py](../tools/check_architecture.py) đọc AST, bắt import thường, import trong hàm, import tương đối, TYPE_CHECKING và import động dạng chuỗi. Domain không biết tầng khác; geometry chỉ biết domain; planning/control không biết UI, application hoặc driver; application không nhập UI/bootstrap/Qt. Bộ chuyển đổi truyền thông cũng không nhập nghiệp vụ.

Ngoại lệ CLI Qt cũ chỉ gồm `lidar.viewer`, `lidar.live_view` và `rig.bench` với danh sách import cụ thể. Tool kiểm cả các ca cố tình vi phạm trong [test_architecture_boundaries.py](../tests/test_architecture_boundaries.py). Tên import động không xác định bị yêu cầu review, không mặc nhiên cho qua.

Kiểm thử [parking](../tests/test_architecture_parking.py) thực hiện ca sử dụng với cổng giả, chặn nhập Qt/UI; kiểm thử [bootstrap](../tests/test_architecture_bootstrap.py) kiểm một tài nguyên dùng chung, owned/borrowed, retry, từ chối đóng và lệnh đóng ở nền. Kiểm thử cũ về FSD, kích thước mét, cache, nguồn live, START và dừng tiếp tục được giữ.

## 8. Giới hạn được nói rõ

Đã tách thật phần khởi tạo và nghiệp vụ FSD, đồng thời gỡ hai phụ thuộc ngược ở dữ liệu/hình học. `MainWindow`, `SlotPicker`, `CarConnection` và các CLI vẫn chứa adapter/luồng tương thích; chưa viết lại mọi cửa sổ cũ. `ParkingWorkspacePort.edit` chạy đồng bộ trên luồng sở hữu Session; token chống thao tác đến muộn, không thay khóa đa luồng.

Kiểm kiến trúc ngăn import sai tầng, không tự chứng minh mọi logic đều đặt đúng chỗ. Khi thêm tính năng, làm theo [quy tắc đặt mã](QUY_TAC_KIEN_TRUC.md). Các vấn đề nghiệm thu và giới hạn controller đã ghi ở [báo cáo rà mã](RA_SOAT_MA_NGUON_20261210.md) không được coi là đã giải quyết nhờ đổi kiến trúc.

## 9. Bộ ghi chẩn đoán trung tính

`application.diagnostic_recorder` sở hữu phiên cổng, timeout và tệp thô; `transport.diagnostic_serial` mở cổng khi được gọi tường minh; `transport.diagnostic_recorder` giải mã dump v2; `evaluation.diagnostic_recorder` phân tích thuần và phát lại mean→speed. Không phụ thuộc UI, không gửi giao thức lái v1. Capture phải có xác nhận ESC tắt; analyzer ngoại tuyến không mở thiết bị.

Trên ESP32, `core/diagnostic_recorder` giữ bộ đệm cố định và mã hóa, `core/diagnostic_command` chỉ nhận thao tác ghi; `diagnostic_runtime` sở hữu khóa/ngắt/USB và được ghép trong main bằng profile riêng. Runtime ghi góc/đầu vào estimator/cạnh GPIO4, đóng băng rồi mới xuất; bình thường không có bộ ghi. Core thuần không giấu I/O hoặc khóa. Chi tiết hợp đồng và giới hạn: [bộ ghi 12/12](BO_GHI_CHAN_DOAN_20261212.md).

### Profile motion trace 1.7 (đã nạp, kiểm trung tính; chưa nghiệm thu motor)

Profile thử hiện dùng MCPWM CAP0 chốt cạnh ngõ vào của cùng GPIO4; LEDC vẫn sở hữu ngõ ra. `core/capture_clock.h` chỉ chuyển đồng hồ thuần, adapter `diagnostic_store` sở hữu ngoại vi/khóa/ghi; không thêm điều khiển trong bộ đo. HEADER bit2 phân biệt timestamp phần cứng với ISR cũ. Giữ mọi ngưỡng đánh giá và kiểm lỗi; [bằng chứng trên xe](SUA_GHI_XUNG_GPIO4_20261212.md).

`application.motion_trace` sở hữu chuẩn bị trung tính, xác nhận vận hành, tệp bằng chứng và lượt thử một lần; tái sử dụng vòng điều khiển/STOP của `application.motion_bench`. `transport.motion_trace` chỉ ghép kênh byte v1/v2 và chuyển byte nguyên gốc tới bộ ghi do application sở hữu. `evaluation.motion_trace` phân tích thuần, không mở thiết bị, không thay đổi mẫu hoặc readiness. Lỗi đường truyền dừng điều khiển; chỉ sau mẫu output trung tính mới được đọc bản ghi, báo cáo vẫn giữ lỗi.

Giải mã/đánh giá capture có thể lâu trên Pi: `TraceSession.inspect_capture` chạy phần tính thuần trong một tác vụ nền, trong khi luồng sở hữu phiên tiếp tục đọc USB/gửi PING. Tác vụ nền không nhận đối tượng IO. Trước khi trả phiên đã chuẩn bị, application kiểm lại mẫu trung tính mới, kết nối và chốt mất liên lạc; không tăng TTL. [Bằng chứng nạp và đo](NAP_17_TRUNG_TINH_20261212.md).

Trong firmware, `core/motion_trace_protocol` xử lý framing/ACK thuần; `diagnostic_store` dùng chung kho ghi và ISR; `motion_trace_runtime` ghép USB, khóa, phiên và xuất trang tối đa 32 frame. VehicleCore vẫn quyết định ARM/chạy/dừng. Cờ `require_trace_recording` chỉ bật trong profile riêng: mất bộ ghi đúng phiên chốt `TraceRecorderLost`; adapter còn kiểm lại trước khi xuất xung. Không thêm luồng lái trong widget, không tự mở kết nối thứ hai, không đổi profile mặc định. [Gói, kiểm thử và giới hạn](MOTION_TRACE_SAN_SANG_NAP_20261212.md).
