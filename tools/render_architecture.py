"""Dựng hình kiến trúc từ các module đã triển khai; không mở thiết bị."""
from html import escape
from pathlib import Path
import os
import math

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs/images/architecture'
INK, MUTED = '#163047', '#526879'


def render():
    """SVG là bản nguồn phóng to được; PNG dành cho README và bài trình bày."""
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetricsF, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    for filename in ('segoeui.ttf', 'seguisb.ttf'):
        QFontDatabase.addApplicationFont(str(Path(os.environ.get('WINDIR', 'C:/Windows'))/'Fonts'/filename))
    app.setFont(QFont('Segoe UI', 10))
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="1300" viewBox="0 0 1600 1300">',
        '<rect width="1600" height="1300" fill="#f3f7fa"/>',
    ]

    def text(x, y, value, size=23, color=INK, weight=400, max_width=None):
        font = QFont('Segoe UI')
        font.setPixelSize(size)
        font.setWeight(QFont.Weight.Bold if weight >= 700 else QFont.Weight.Normal)
        available = 1552-x if max_width is None else max_width
        measured = QFontMetricsF(font).horizontalAdvance(value)
        size = min(size, size*available/max(1, measured))
        parts.append(f'<text x="{x}" y="{y}" font-family="Segoe UI" '
                     f'font-size="{size}" font-weight="{weight}" fill="{color}">{escape(value)}</text>')

    def card(x, y, w, h, title, lines, color='#2278a6', fill='white'):
        parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="{fill}" stroke="{color}" stroke-width="2"/>')
        parts.append(f'<rect x="{x+1}" y="{y+20}" width="5" height="{h-40}" rx="2" fill="{color}"/>')
        text(x+22, y+36, title, 26, color, 700, w-44)
        for index, line in enumerate(lines):
            text(x+22, y+70+30*index, line, 22, max_width=w-44)

    def arrow(points, dashed=False):
        dash = ' stroke-dasharray="8 5"' if dashed else ''
        parts.append(f'<polyline points="{points}" fill="none" stroke="#55758b" stroke-width="3"{dash}/>')
        pairs = [tuple(map(float, p.split(','))) for p in points.split()]
        (ax, ay), (bx, by) = pairs[-2:]
        length = math.hypot(bx-ax, by-ay)
        dx, dy = (bx-ax)/length, (by-ay)/length
        tip = f'{bx},{by} {bx-12*dx+6*dy},{by-12*dy-6*dx} {bx-12*dx-6*dy},{by-12*dy+6*dx}'
        parts.append(f'<polygon points="{tip}" fill="#55758b"/>')

    text(48, 54, 'AUTOPARK · KIẾN TRÚC HỆ THỐNG', 37, INK, 700)
    text(48, 91, 'Mỗi khối có một trách nhiệm · Tên module trỏ tới mã đang có · 10/12/2026', 22, MUTED)
    card(48, 122, 1504, 115, 'KHỞI TẠO MỘT LẦN — bootstrap/', [
        'run_app.py → desktop.py → AppServices → build_pages → ShellWindow',
        'Cấp đúng phụ thuộc cho từng trang; xác định tài nguyên sở hữu hay chỉ mượn.',
    ], '#326ab1', '#eaf2ff')
    arrow('800,237 800,265')
    card(48, 275, 945, 140, '1  GIAO DIỆN — ui/', [
        'Shell điều hướng · FSD 2D/3D hiển thị cùng phiên quan sát',
        'ParkingBridge giữ nhãn, hình học và cache; chuyển thao tác tới dịch vụ.',
        'QtParkingWorkspace là cầu tương thích với cửa sổ hiện có.',
    ])
    arrow('520,415 520,447')
    card(48, 458, 945, 140, '2  ĐIỀU PHỐI — application/', [
        'ParkingService: đích, quyền thao tác, ngữ cảnh bản đồ/nguồn',
        'Session: lập đường → xem trước → chạy/dừng; từ chối tác vụ cũ',
        'VehicleLink: phản hồi, kiểm START, lệnh có thời hạn và dừng.',
    ], '#087e78', '#effbf8')
    arrow('520,598 520,630')
    card(48, 641, 945, 140, '3  THUẬT TOÁN — planning/ · control/ · safety/', [
        'LiDAR/nhận thức → bản đồ → ô/đích → tìm đường → kiểm rollout',
        'Bộ bám đường + kiểm vùng quét/tuổi dữ liệu; không nhập Qt.',
        'geometry/ cung cấp truy vấn chung, không gọi dịch vụ ứng dụng.',
    ], '#7b58a4')
    card(48, 804, 1504, 102, 'HỢP ĐỒNG DỮ LIỆU — domain/', [
        'Pose · Scenario · VehicleConfig · SourceStamp · Reading — dùng chung, không biết UI hoặc thiết bị.',
    ], '#657789', '#eef2f6')
    card(1040, 275, 512, 140, 'MỘT KẾT NỐI ĐƯỢC CHIA SẺ', [
        'AppServices quản lý vòng đời.',
        'Bốn trang xe nhận cùng kết nối.',
        'Kết nối không đồng nghĩa bật lái.',
    ], '#326ab1')
    card(1040, 458, 512, 174, 'CỔNG + BỘ CHUYỂN ĐỔI', [
        'ParkingWorkspacePort: hợp đồng',
        'QtParkingWorkspace: thao tác UI',
        'transport/ · rig/ · video/ · storage/',
        'Chuyển dữ liệu, thực hiện I/O.',
    ], '#aa751c', '#fff8e9')
    arrow('993,525 1032,525')
    text(1062, 675, 'HAI PHIÊN TÁCH BIỆT', 25, INK, 700)
    text(1062, 714, 'Đỗ xe: Session mô phỏng riêng.', 22)
    text(1062, 749, 'FSD 2D/3D: chung Session C1 live.', 22)
    text(48, 953, 'PHÂN BỐ ĐANG TRIỂN KHAI TRÊN THIẾT BỊ', 28, INK, 700)
    card(48, 978, 448, 146, 'LAPTOP', [
        'Giao diện, bản đồ, tìm/bám đường',
        'Mô phỏng, giám sát, ghi log',
        'Chưa nghiệm thu tự đỗ thật',
    ], '#2278a6')
    card(576, 978, 448, 146, 'RASPBERRY PI', [
        'Thu bốn camera + LiDAR C1',
        'Chuyển ảnh, scan và telemetry',
        'Cầu nối tới ESP32 trên USB',
    ], '#087e78')
    card(1104, 978, 448, 146, 'ESP32-S3', [
        'Đọc 4 ToF + MT6701 + BNO085',
        'Nhận lệnh có hạn, phát PWM',
        'Watchdog độc lập với giao diện',
    ], '#aa751c')
    arrow('497,1046 562,1046')
    text(503, 1030, 'Wi-Fi', 17, MUTED)
    arrow('1025,1046 1090,1046')
    text(1030, 1030, 'USB', 17, MUTED)
    text(48, 1165, 'Luồng dữ liệu: thiết bị → laptop. Luồng lệnh: laptop → Pi → ESP32. Không chuyển bộ bám xuống Pi trong lượt này.', 22, MUTED)
    card(48, 1190, 1504, 72, 'RANH GIỚI ĐƯỢC KIỂM TỰ ĐỘNG: tools/check_architecture.py + tests/test_architecture_*.py', [], '#087e78', '#effbf8')
    text(48, 1288, 'Các adapter/CLI cũ còn được giữ để tương thích; đây là phân lớp phần mềm, không phải sơ đồ đấu dây.', 18, MUTED)
    parts.append('</svg>')
    OUT.mkdir(parents=True, exist_ok=True)
    svg = OUT/'system.svg'
    svg.write_text('\n'.join(parts), encoding='utf-8')
    renderer = QSvgRenderer(str(svg))
    assert renderer.isValid()
    canvas = QImage(1600, 1300, QImage.Format.Format_ARGB32)
    canvas.fill(QColor('#f3f7fa'))
    painter = QPainter(canvas)
    renderer.render(painter)
    painter.end()
    assert canvas.save(str(OUT/'system.png'))
    print(svg)


if __name__ == '__main__':
    render()
