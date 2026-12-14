"""Danh mục trang và các hợp đồng dựng trang, không phụ thuộc thư viện giao diện."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Generic, TypeVar

from .services import AppServices, ConnectionT, SettingsT

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SCENARIO = PROJECT_ROOT / "scenarios" / "thao_tac_cua_hep.json"
WidgetT = TypeVar("WidgetT")


@dataclass(frozen=True)
class ShellOptions:
    scenario: Path | None = DEFAULT_SCENARIO
    host: str = ""
    auto_connect: bool = True  # Đồng bộ yêu cầu từ Kết nối xe; địa chỉ đã lưu không tự mở thiết bị.
    vehicle_trial: bool = False


@dataclass(frozen=True)
class Page(Generic[WidgetT]):
    key: str
    group: str
    title: str
    hint: str
    factory: Callable[[ShellOptions], WidgetT]
    eager: bool = False


@dataclass(frozen=True)
class PageBuilders(Generic[ConnectionT, SettingsT, WidgetT]):
    """Khai báo đủ đầu vào của từng trang; Đỗ xe SIM không có tham số kết nối."""

    parking: Callable[[Path], WidgetT]
    connection: Callable[[ConnectionT, str, SettingsT], WidgetT]
    manual: Callable[[ConnectionT], WidgetT]
    sensors: Callable[[ConnectionT, str, SettingsT], WidgetT]
    observation: Callable[[str, ConnectionT, Callable[[], str], bool], WidgetT]


def page_catalog(factories: dict[str, Callable[[ShellOptions], WidgetT]]) -> tuple[Page[WidgetT], ...]:
    return (
        Page("do_xe", "ĐỖ XE", "Đỗ xe", "Sa bàn và xe mô phỏng · độc lập với C1 của xe", factories["do_xe"]),
        Page("ket_noi_xe", "XE THẬT", "Kết nối xe", "Kết nối tới ESP32 qua Pi, dùng chung cho các tab lái",
             factories["ket_noi_xe"]),
        Page("lai_tay", "XE THẬT", "Lái tay", "Vô lăng, Space tiến, W lùi, Esc dừng", factories["lai_tay"]),
        Page("cam_bien_esp32", "XE THẬT", "Cảm biến ESP32", "Giám sát số đo và trạng thái lắp đặt, không bật lái",
             factories["cam_bien_esp32"]),
        Page("quan_sat_pi", "XE THẬT", "Quan sát xe", "4 camera + LiDAR qua Wi-Fi, ghi LiDAR",
             factories["quan_sat_pi"], eager=True),
    )


def build_pages(services: AppServices[ConnectionT, SettingsT],
                builders: PageBuilders[ConnectionT, SettingsT, WidgetT]) -> tuple[Page[WidgetT], ...]:
    """Ghép phụ thuộc một lần; mỗi factory chỉ dựng trang khi shell yêu cầu."""
    return page_catalog({
        "do_xe": lambda opts: builders.parking(opts.scenario or DEFAULT_SCENARIO),
        "ket_noi_xe": lambda opts: builders.connection(services.connection, opts.host, services.settings),
        "lai_tay": lambda opts: builders.manual(services.connection),
        "cam_bien_esp32": lambda opts: builders.sensors(services.connection, opts.host, services.settings),
        "quan_sat_pi": lambda opts: builders.observation(opts.host, services.connection,
                                                        services.saved_host, opts.auto_connect),
    })
