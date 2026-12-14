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

`LidarThrottle` giữ trạng thái khởi hành của từng lượt. `FsdVehicleLink` chuyển dấu thời gian của chính mẫu C1 dùng cho bộ bám và chỉ cấp hỗ trợ trên quỹ đạo tiến thẳng. `VehicleLink` phân biệt yêu cầu dừng từ bộ điều khiển (`ControlStop`) với lỗi gửi lệnh. `Session` vẫn sở hữu quá trình dừng và kết thúc lượt.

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

| Laptop | Raspberry Pi | ESP32-S3 |
|---|---|---|
| Giao diện, nhận thức/bản đồ, lập và bám đường, mô phỏng, giám sát | Thu camera/C1, chuyển dữ liệu, cầu nối USB tới ESP32 | Đọc BNO085, xử lý giao thức, phát PWM và watchdog |

Bản chạy trực tiếp 1.13 đã nạp và đối chiếu trên ESP32 với ESC tắt. Việc đưa bộ bám/định vị xuống Pi là hướng phát triển riêng. Trạng thái triển khai và đầu việc tiếp theo nằm trong [bàn giao](../BAN_GIAO_CODEX.md).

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
