# Kiểm chứng kiến trúc · 10/12/2026

Đã triển khai [kiến trúc phân module](KIEN_TRUC.md) trên mã gốc `6f32b3a4e25765782f8b2dcc20aa1d8753068016`. Hai agent phụ trách nghiệp vụ đỗ xe và khởi tạo/kết nối, sau đó review chéo; root tích hợp và kiểm toàn bộ. Thay đổi này chưa commit/push.

## Kết quả kiểm thử

| Lượt | Đạt | Lỗi | Bỏ qua | Ý nghĩa |
|---|---:|---:|---:|---|
| Toàn bộ offline ban đầu | 3.183 | 1 | 30 | Một kỳ vọng mock đặt đích chưa nhận token mới; một test ngân sách planner được tách chạy riêng |
| Kiểm lại hợp đồng đặt đích | 88 | 0 | 0 | Giữ các kiểm tra đích nháp/chỉ commit một lần; xác nhận đúng token |
| Ngân sách planner | 1 | 0 | 6 | Sáu module bỏ qua do thiếu Torch |
| Tích hợp cuối sau mọi sửa đổi | 478 | 0 | 2 | Mã nguồn không đổi trong lúc chạy |

**Tổng hợp không đếm trùng: 3.192 test đạt, 30 bỏ qua; không còn test lỗi chưa xử lý.** Khóa gộp là `classname + name` trong JUnit XML, lấy kết quả mới nhất theo thứ tự các lượt trên. Đây không phải kết quả của một lượt full mới; XML/log có lỗi ban đầu vẫn được giữ.

Các ca bỏ qua cần Torch, QEMU, dữ liệu/bản ghi lịch sử, OpenGL thực hoặc compiler trong PATH. Bằng chứng trong `runs/architecture_redesign_20261210/`: `full_tests.xml`, `goal_contract_tests.xml`, `budget_tests.xml`, `final_tests.xml`, `final_test_snapshot.json` và `completion.json`.

## Kiến trúc và mô phỏng

- Bộ kiểm AST: hai phụ thuộc ngược trước sửa, không còn vi phạm sau sửa. Phân tích cú pháp 238 tệp Python; kiểm liên kết tài liệu và `git diff --check` đạt.
- Kiểm nghiệp vụ chạy khi chặn Qt/UI; kiểm vòng đời một kết nối, quyền sở hữu/mượn, retry và từ chối đóng. Lỗi deadline phát hiện khi review đã sửa và có test hồi quy.
- Demo dựng đủ năm trang qua bootstrap với I/O giả. Bốn trang xe dùng cùng kết nối; FSD 2D/3D chung Session, Đỗ xe SIM có Session riêng.
- Ca **cua 90° trong lối hẹp**: hoàn tất, không va chạm, đi **1,098 m**, sai số vị trí **0,93 cm**, sai số hướng **−0,151°**. Xem [ảnh ứng dụng](images/architecture/simulation-demo.png) và `demo.json` trong thư mục bằng chứng.

## Phạm vi kết luận

Đã tách phần khởi tạo, quyền sở hữu tài nguyên và nghiệp vụ FSD; một số cửa sổ/CLI cũ tiếp tục hoạt động qua adapter. Đây là kiểm chứng mã và mô phỏng. Không truy cập Pi/SSH/serial/camera, không ARM/chạy motor và không nạp firmware; `configs/` và `firmware/` không đổi. Hiệu chuẩn và nghiệm thu tự đỗ thật vẫn theo [bàn giao](../BAN_GIAO_CODEX.md).
