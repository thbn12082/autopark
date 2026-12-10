"""Ghép phụ thuộc và quản lý tài nguyên; nhập gói này không khởi tạo Qt hay thiết bị."""

from .pages import Page, PageBuilders, ShellOptions, build_pages
from .services import AppServices, ConnectionState, Resource

__all__ = ["AppServices", "ConnectionState", "Resource", "Page", "PageBuilders", "ShellOptions", "build_pages"]
