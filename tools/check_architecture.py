"""Kiểm tra chiều phụ thuộc của AutoPark bằng AST, không nhập mã ứng dụng.

Kiểm cả import trong hàm/TYPE_CHECKING, import tương đối và import động có tên
chuỗi. Công cụ không thay thế review thiết kế, nhưng ngăn các ranh giới đã chốt
bị phá âm thầm. Các điểm vào cũ được liệt kê chính xác, không miễn trừ cả thư mục.
"""
from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass
from importlib.util import resolve_name
from pathlib import Path


@dataclass(frozen=True)
class Violation:
    """Một phụ thuộc trái quy tắc, kèm vị trí để người sửa tìm đúng chỗ."""

    path: str
    line: int
    dependency: str
    reason: str


# Những CLI cũ trực tiếp dựng cửa sổ; không phải phần xử lý cảm biến nền.
UI_ENTRYPOINTS = {
    'autopark.lidar.viewer': ('PySide6', 'autopark.ui.scan_view'),
    'autopark.lidar.live_view': ('PySide6', 'autopark.ui.scan_view', 'autopark.ui.process_status'),
    'autopark.rig.bench': ('PySide6.QtWidgets', 'autopark.ui.sync_flash'),
}


def _within(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + '.')


def dependency_problem(source: str, dependency: str) -> str | None:
    """Quy tắc module: tầng ngoài được gọi vào trong, lõi không gọi giao diện."""
    bits = source.split('.')
    group = bits[1] if len(bits) > 1 else ''
    if group == 'domain' and dependency.startswith('autopark.') and not _within(dependency, 'autopark.domain'):
        return 'Miền dữ liệu không phụ thuộc ứng dụng, thuật toán hay bộ chuyển đổi.'
    if group == 'geometry' and dependency.startswith('autopark.') and not any(
            _within(dependency, p) for p in ('autopark.domain', 'autopark.geometry')):
        return 'Hình học chỉ phụ thuộc miền dữ liệu và chính hình học.'
    if group in {'planning', 'control', 'geometry'} and any(_within(dependency, p) for p in (
            'autopark.application', 'autopark.bootstrap', 'autopark.ui', 'autopark.transport',
            'autopark.rig', 'autopark.video')):
        return 'Thuật toán không được nhập điều phối phiên, giao diện hoặc driver thiết bị.'
    if group in {'application', 'transport', 'perception'} and any(_within(dependency, p) for p in (
            'autopark.ui', 'autopark.bootstrap')):
        return 'Nghiệp vụ/bộ chuyển đổi không được phụ thuộc ngược giao diện hoặc nơi khởi tạo.'
    if group == 'perception' and _within(dependency, 'autopark.application'):
        return 'Nhận thức dùng hợp đồng miền dữ liệu, không lấy kiểu dữ liệu từ dịch vụ ứng dụng.'
    if group == 'transport' and _within(dependency, 'autopark.application'):
        return 'Giao tiếp thiết bị không được biết phiên nghiệp vụ.'
    is_ui_dependency = _within(dependency, 'autopark.ui') or _within(dependency, 'PySide6')
    if group not in {'ui', 'bootstrap'} and is_ui_dependency:
        allowed = UI_ENTRYPOINTS.get(source, ())
        if not any(_within(dependency, p) for p in allowed):
            return 'Qt chỉ thuộc giao diện/khởi tạo; ngoại lệ CLI phải khai báo theo từng module.'
    if source == 'autopark.ui.shell' and any(_within(dependency, p) for p in (
            'autopark.transport', 'autopark.rig', 'autopark.video')):
        return 'Shell chỉ điều hướng; bootstrap chịu trách nhiệm ghép thiết bị và trang.'
    if group == 'domain' and dependency.split('.')[0] in {'serial', 'socket', 'subprocess', 'cv2', 'torch'}:
        return 'Miền dữ liệu không được mở thiết bị hoặc phụ thuộc thư viện xử lý/huấn luyện.'
    return None


def imports_in(source: str, module: str, *, package: bool = False):
    """Lấy dependency kể cả import cục bộ; không thực thi bất kỳ câu lệnh nào."""
    tree = ast.parse(source)
    package_name = module if package else module.rsplit('.', 1)[0]
    dynamic_calls = {'__import__', 'importlib.import_module'}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == 'importlib':
                    dynamic_calls.add((alias.asname or 'importlib') + '.import_module')
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom):
            name = node.module or ''
            if node.level:
                name = resolve_name('.' * node.level + name, package_name)
            if name == 'importlib':
                dynamic_calls.update(a.asname or a.name for a in node.names if a.name == 'import_module')
            if name == 'autopark':
                for alias in node.names:
                    yield node.lineno, name + '.' + alias.name
            elif name:
                yield node.lineno, name
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        function = ast.unparse(node.func)
        if function not in dynamic_calls:
            continue
        if not node.args or not isinstance(node.args[0], ast.Constant) or not isinstance(node.args[0].value, str):
            yield node.lineno, '<import-động-không-rõ>'
            continue
        name = node.args[0].value
        if name.startswith('.'):
            name = resolve_name(name, package_name)
        yield node.lineno, name


def check_tree(root: Path) -> list[Violation]:
    """Quét mã nguồn; lỗi cú pháp/import động không rõ được báo để review thủ công."""
    problems = []
    for path in sorted((root / 'autopark').rglob('*.py')):
        relative = path.relative_to(root).as_posix()
        module = relative[:-3].replace('/', '.')
        package = module.endswith('.__init__')
        if package:
            module = module[:-9]
        try:
            dependencies = list(imports_in(path.read_text(encoding='utf-8-sig'), module, package=package))
        except (SyntaxError, ImportError, ValueError) as exc:
            problems.append(Violation(relative, getattr(exc, 'lineno', 1) or 1, '', str(exc)))
            continue
        for line, dependency in dependencies:
            reason = ('Tên import động phải rõ để kiểm tra ranh giới module.'
                      if dependency == '<import-động-không-rõ>' else dependency_problem(module, dependency))
            if reason:
                problems.append(Violation(relative, line, dependency, reason))
    return problems


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args(argv)
    problems = check_tree(args.root.resolve())
    for item in problems:
        print(f'{item.path}:{item.line}: {item.dependency}: {item.reason}')
    print(f'Kiểm kiến trúc: {len(problems)} vi phạm.')
    return 1 if problems else 0


if __name__ == '__main__':
    raise SystemExit(main())
