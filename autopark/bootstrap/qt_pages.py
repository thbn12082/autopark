"""Adapter vòng đời cho trang nhúng: trang chỉ mượn tài nguyên của ứng dụng."""
from autopark.ui.car_connection import CarConnectionPage


class BorrowedCarConnectionPage(CarConnectionPage):
    """Giữ thao tác kết nối của trang cũ; quyền đóng link thuộc AppServices.

    CarConnectionPage độc lập vẫn tự đóng link như trước. Trang nhúng không được đóng tài nguyên chung khi
    thử lại, hoặc khi một trang khác từ chối đóng cửa sổ chính.
    """

    def closeEvent(self, event) -> None:
        self.timer.stop()
        event.accept()
