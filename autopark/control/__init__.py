"""Bám đường và xử lý điểm đổi chiều."""


class ControlStop(ValueError):
    """Bộ điều khiển yêu cầu dừng trước khi gửi lệnh xuống bo."""

    def __init__(self, code: str, reason: str):
        super().__init__(reason)
        self.code = code
