"""Danh mục tương thích cho mã cũ nhập PAGES và gọi factory(options) trực tiếp."""
from .pages import ShellOptions, page_catalog


def _legacy_page(key: str, options: ShellOptions):
    from .desktop import default_services, desktop_page_builders
    from .pages import build_pages

    pages = build_pages(default_services(), desktop_page_builders())
    return next(page for page in pages if page.key == key).factory(options)


PAGES = page_catalog({key: lambda options, key=key: _legacy_page(key, options)
                      for key in ("do_xe", "ket_noi_xe", "lai_tay", "cam_bien_esp32", "quan_sat_pi")})
