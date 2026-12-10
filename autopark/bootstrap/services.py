"""Vòng đời tài nguyên dùng chung, độc lập với Qt và các bộ điều khiển thiết bị."""
from __future__ import annotations

from concurrent.futures import Future
from dataclasses import dataclass
from typing import Callable, Generic, Protocol, TypeVar


class ConnectionStatusPort(Protocol):
    """Phần trạng thái chỉ đọc mà thanh điều hướng cần biết."""

    @property
    def connected(self) -> bool: ...

    @property
    def is_sim(self) -> bool: ...

    @property
    def target(self) -> str: ...

    def status(self) -> tuple[str, str]: ...


class SettingsPort(Protocol):
    """Kho cấu hình dùng chung giữa các trang, có thể thay bằng bộ nhớ trong kiểm thử."""

    def value(self, key: str, default: str = "") -> object: ...

    def setValue(self, key: str, value: str) -> None: ...


ConnectionT = TypeVar("ConnectionT", bound=ConnectionStatusPort)
SettingsT = TypeVar("SettingsT", bound=SettingsPort)
ResourceT = TypeVar("ResourceT")


@dataclass(frozen=True)
class ConnectionState:
    text: str
    tone: str
    connected: bool
    is_sim: bool
    target: str


@dataclass(frozen=True)
class Resource(Generic[ResourceT]):
    """Có release thì sở hữu; không có thì chỉ mượn và tuyệt đối không tự đóng.

    release phải yêu cầu đóng rồi trả Future ngay; adapter chịu trách nhiệm dừng I/O ở ngoài luồng giao diện.
    """

    value: ResourceT
    release: Callable[[], Future[None]] | None = None


class AppServices(Generic[ConnectionT, SettingsT]):
    """Một phạm vi ứng dụng có một kết nối và một kho cấu hình, đều dựng khi cần.

    Các phương thức được gọi tuần tự từ luồng ứng dụng. Chỉ Future của thao tác đóng được hoàn tất ở luồng khác.
    """

    def __init__(self, connection_factory: Callable[[], Resource[ConnectionT]],
                 settings_factory: Callable[[], SettingsT]):
        self._connection_factory = connection_factory
        self._settings_factory = settings_factory
        self._connection: Resource[ConnectionT] | None = None
        self._settings: SettingsT | None = None
        self._shutdown: Future[None] | None = None

    @property
    def closed(self) -> bool:
        return self._shutdown is not None

    @property
    def shutdown_future(self) -> Future[None] | None:
        return self._shutdown

    def _require_open(self) -> None:
        if self.closed:
            raise RuntimeError("Phạm vi ứng dụng đã đóng; không thể dựng thêm tài nguyên.")

    @property
    def connection(self) -> ConnectionT:
        self._require_open()
        if self._connection is None:
            self._connection = self._connection_factory()
        return self._connection.value

    @property
    def settings(self) -> SettingsT:
        self._require_open()
        if self._settings is None:
            self._settings = self._settings_factory()
        return self._settings

    def saved_host(self) -> str:
        value = self.settings.value("ket_noi_xe/host", "")
        return value if isinstance(value, str) else ""

    def connection_state(self) -> ConnectionState | None:
        """Đọc trạng thái sẵn có; vẽ thanh điều hướng không được dựng kết nối."""
        if self._connection is None or self.closed:
            return None
        connection = self._connection.value
        text, tone = connection.status()
        return ConnectionState(text, tone, connection.connected, connection.is_sim, connection.target)

    def shutdown(self) -> Future[None]:
        """Yêu cầu đóng đúng một lần, không đợi I/O và không tạo tài nguyên chỉ để đóng."""
        if self._shutdown is not None:
            return self._shutdown
        result: Future[None] = Future()
        self._shutdown = result
        if self._connection is None or self._connection.release is None:
            result.set_result(None)
            return result

        def completed(release: Future[None]) -> None:
            try:
                release.result()
            except BaseException as exc:
                result.set_exception(exc)
            else:
                result.set_result(None)

        try:
            self._connection.release().add_done_callback(completed)
        except BaseException as exc:
            result.set_exception(exc)
        return result
