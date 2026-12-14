# Thay mũ jumper BATT bằng dây cái–cái

**Đối chiếu ảnh ESC thực mới nhận:** nhãn BATT thể hiện LiPo bằng cặp hai chân trái và NiMH bằng cặp phải; người dùng xác nhận đã cắm hai chân trái hàng dưới. Vị trí này phù hợp nhãn. Hai đầu dây tím phải thuộc cùng một dây liên tục; tiếp xúc điện chưa được đo qua ảnh. Nhãn MODE thực xếp F/B – F/B/R – F/R, khác thứ tự hai vị trí đầu trong manual tham chiếu, nên không mặc định chính xác biến thể/ý nghĩa LED theo manual đó. MODE trống F/R và vị trí BATT LiPo vẫn khớp nhãn thực. Chưa thực hiện thao tác điều khiển xe khi duyệt ảnh.

**Cập nhật pin trên xe:** người dùng đã xác nhận LiPo và gửi trang sản phẩm **LiPo 2S, 7,4 V, 1500 mAh, 30C**. Với loại pin này, dùng phương án LiPo trong hình. Chưa có xác nhận đã nối dây hoặc ảnh nhận diện cụm chân ESC thực; phải đối chiếu đúng nhãn/hướng trước nối. Các đoạn nói loại pin chưa xác nhận bên dưới là điều kiện ở thời điểm dựng hình, đã được cập nhật bởi xác nhận này.

Sơ đồ tham chiếu cho **QuicRun WP-1060**, theo [manual Hobbywing HW-SMA304DUL01, mục 03](https://www.hobbywing.com/en/uploads/file/20240315/e8525a6a27f4e1dcbe3af554c06deac0.pdf). Đã đối chiếu cả bảng hình và phần chữ của hãng. Chưa có ảnh xác nhận cụm chân/loại pin thực của xe; đây là hai lựa chọn có điều kiện, không phải chỉ định chọn LiPo mặc định.

![Dây cái–cái thay mũ jumper BATT](images/diagnostics/esc1060-batt-dupont-v2.png)

1. Giữ ESC tắt. Xác định hàng BATT và đúng chiều như sơ đồ hãng; số 1–2–3 trong hình chỉ là đánh số minh họa, không phải số in sẵn trên ESC.
2. Dùng **một dây Dupont cái–cái**, hai đầu cắm vừa và chắc. Nếu pin thực ghi **LiPo**, nối hai chân bên trái (1–2 theo hình); nếu ghi **NiMH**, nối hai chân bên phải (2–3 theo hình).
3. Để chân BATT còn lại hở. Giữ MODE trống để chọn F/R theo manual 1060. Không nối cả ba chân hoặc nối sang MODE/nguồn/GPIO.

Nếu nhãn pin ghi Li-ion, chỉ ghi điện áp mà chưa rõ loại, hoặc cụm chân/chiều nhãn không khớp hình: chưa nối và đối chiếu ảnh trước. Không suy 7,4 V tự động là LiPo. Không dùng sơ đồ nguồn dự kiến trên GitHub để xác nhận loại pin đã lắp.

Đây là thay một cầu nối chọn loại pin của ESC, chưa chứng minh nguyên nhân motor không quay. Chưa có thay đổi vật lý, thao tác Pi/serial, nạp firmware hoặc phát ga khi tạo hình. Nguồn vẽ chính xác bằng mã: `tools/draw_esc_batt_jumper.py`; PNG đã được xem và sửa nhãn để tránh đè lên dây/chân.
