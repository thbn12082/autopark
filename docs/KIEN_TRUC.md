# Kiến trúc AutoPark

**Một ứng dụng, các module có trách nhiệm và hợp đồng rõ ràng.** `bootstrap` ghép các thành phần; giao diện chuyển yêu cầu tới dịch vụ; `Session` giữ trạng thái và kiểm an toàn; các thuật toán xử lý dữ liệu miền. Đây là kiến trúc mã đang có sau đợt tái cấu trúc 10/12/2026.

[![Kiến trúc hệ thống](images/architecture/system.png)](images/architecture/system.svg)

[Bản nói và demo 3 phút](TRINH_BAY_KIEN_TRUC.md) · [Quy tắc đặt mã mới](QUY_TAC_KIEN_TRUC.md) · [Kết quả kiểm chứng](KIEM_CHUNG_KIEN_TRUC_20261210.md) · [Sơ đồ lắp dây](images/readme/wiring-sensors.svg)

## 1. Mỗi thành phần làm gì?

| Thành phần | Trách nhiệm | Mã cần mở khi trình bày |
|---|---|---|
| Khởi tạo | Chọn adapter, cấp phụ thuộc, xác định chủ sở hữu tài nguyên | [bootstrap/desktop.py](../autopark/bootstrap/desktop.py), [services.py](../autopark/bootstrap/services.py) |
| Danh mục trang | Bốn trang xe dùng cùng kết nối; Đỗ xe SIM chỉ nhận kịch bản | [bootstrap/pages.py](../autopark/bootstrap/pages.py) |
| Giao diện | Nhận thao tác, hiển thị trạng thái, hình học và cache | [ui/shell.py](../autopark/ui/shell.py), [ui/fsd_drive.py](../autopark/ui/fsd_drive.py) |
| Ca sử dụng đỗ xe | Chọn đích/ô, kiểm quyền thao tác, từ chối ngữ cảnh cũ | [ParkingService](../autopark/application/parking_service.py) |
| Tìm ô ở nền | Chụp ngữ cảnh yêu cầu, tìm ô hoặc dựng bản đồ; UI từ chối kết quả quá hạn | [slot_search.py](../autopark/application/slot_search.py) |
| Hợp đồng cổng | DTO và các thao tác mà dịch vụ cần; không truyền QWidget vào nghiệp vụ | [parking_ports.py](../autopark/application/parking_ports.py) |
| Adapter Qt | Đổi DTO sang thao tác bộ chọn ô/cửa sổ; giữ luồng tương thích | [QtParkingWorkspace](../autopark/ui/parking_workspace.py) |
| Phiên và an toàn | Máy trạng thái, worker, hủy tác vụ, START, phản hồi, dừng | [Session](../autopark/application/session.py), [VehicleLink](../autopark/application/vehicle_link.py) |
| Thuật toán | Lập/kiểm đường, bám đường, vùng quét, độ mới của dữ liệu | [planning/](../autopark/planning), [control/](../autopark/control), [safety/](../autopark/safety) |
| Dữ liệu và hình học | Pose/Scenario/Reading, đơn vị và truy vấn không phụ thuộc UI | [domain/](../autopark/domain), [geometry/](../autopark/geometry) |
| Kết nối/lưu trữ | Đọc/giải mã/truyền thiết bị, camera và ghi/phát lại dữ liệu | [transport/](../autopark/transport), [rig/](../autopark/rig), [video/](../autopark/video), [storage/](../autopark/storage) |

`lidar/`, `perception/`, `fusion/` xử lý quét, ảnh và bằng chứng môi trường. `simulation/` là mô hình xe để chạy thử; `evaluation/` chấm kết quả độc lập. Các CLI hiệu chuẩn/đánh giá vẫn còn để phục vụ đồ án, không phải luồng tự động chạy trên xe.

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

Quy ước: tọa độ mét, góc radian trong thuật toán, gốc tại tâm trục sau; giao diện đổi đơn vị khi hiển thị. Mẫu có nguồn/dấu giờ/độ hợp lệ. Dữ liệu không hợp lệ hoặc chưa quan sát không được tự biến thành vùng trống. Marker ToF trên FSD chỉ là minh họa cung đo; không phải vật thể định vị chính xác.

## 6. Phân bố trên ba thiết bị hiện tại

| Laptop | Raspberry Pi | ESP32-S3 |
|---|---|---|
| Giao diện, nhận thức/bản đồ, lập và bám đường, mô phỏng, giám sát | Thu camera/C1, chuyển dữ liệu, cầu nối USB tới ESP32 | Đọc ToF/MT6701/BNO085, xử lý giao thức, phát PWM và watchdog |

Đợt này chỉ thay kiến trúc Python trên laptop. Việc đưa bộ bám/định vị xuống Pi là hướng phát triển riêng, **chưa triển khai trong lần tái cấu trúc này**. Không đổi GPIO, firmware đang nạp, mức ga, hệ số hiệu chuẩn hoặc readiness. Các điều kiện nghiệm thu xe thật vẫn xem trong [bàn giao](../BAN_GIAO_CODEX.md).

## 7. Ranh giới được giữ bằng gì?

[check_architecture.py](../tools/check_architecture.py) đọc AST, bắt import thường, import trong hàm, import tương đối, TYPE_CHECKING và import động dạng chuỗi. Domain không biết tầng khác; geometry chỉ biết domain; planning/control không biết UI, application hoặc driver; application không nhập UI/bootstrap/Qt. Bộ chuyển đổi truyền thông cũng không nhập nghiệp vụ.

Ngoại lệ CLI Qt cũ chỉ gồm `lidar.viewer`, `lidar.live_view` và `rig.bench` với danh sách import cụ thể. Tool kiểm cả các ca cố tình vi phạm trong [test_architecture_boundaries.py](../tests/test_architecture_boundaries.py). Tên import động không xác định bị yêu cầu review, không mặc nhiên cho qua.

Kiểm thử [parking](../tests/test_architecture_parking.py) thực hiện ca sử dụng với cổng giả, chặn nhập Qt/UI; kiểm thử [bootstrap](../tests/test_architecture_bootstrap.py) kiểm một tài nguyên dùng chung, owned/borrowed, retry, từ chối đóng và lệnh đóng ở nền. Kiểm thử cũ về FSD, kích thước mét, cache, nguồn live, START và dừng tiếp tục được giữ.

## 8. Giới hạn được nói rõ

Đã tách thật phần khởi tạo và nghiệp vụ FSD, đồng thời gỡ hai phụ thuộc ngược ở dữ liệu/hình học. `MainWindow`, `SlotPicker`, `CarConnection` và các CLI vẫn chứa adapter/luồng tương thích; chưa viết lại mọi cửa sổ cũ. `ParkingWorkspacePort.edit` chạy đồng bộ trên luồng sở hữu Session; token chống thao tác đến muộn, không thay khóa đa luồng.

Kiểm kiến trúc ngăn import sai tầng, không tự chứng minh mọi logic đều đặt đúng chỗ. Khi thêm tính năng, làm theo [quy tắc đặt mã](QUY_TAC_KIEN_TRUC.md). Các vấn đề nghiệm thu và giới hạn controller đã ghi ở [báo cáo rà mã](RA_SOAT_MA_NGUON_20261210.md) không được coi là đã giải quyết nhờ đổi kiến trúc.
