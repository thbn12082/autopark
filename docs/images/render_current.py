"""Generate current README diagrams and actual Qt screenshots, offline only.

python docs/images/render_current.py [--recording path/to/C1.npz]
No serial/SSH/ARM connection is made. The optional recording is local, not
bundled with Git. Without it, diagrams and the simulation screenshot rebuild.
"""
from pathlib import Path
from html import escape
import argparse
import hashlib
import json
import math
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
OUT = Path(__file__).resolve().parent / "current"
BG, CARD, INK, MUTED = "#0c1420", "#152334", "#edf4fc", "#a6bad0"
BLUE, TEAL, AMBER = "#8aafff", "#79ddc3", "#f4be74"


class Drawing:
    def __init__(self, width, height, title, subtitle):
        self.width, self.height = width, height
        self.parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
                      f'<rect width="100%" height="100%" rx="20" fill="{BG}"/>',
                      '<g font-family="Segoe UI,Arial,sans-serif">']
        self.text(36, 48, title, 29, INK, True)
        self.text(36, 79, subtitle, 17, MUTED)

    def text(self, x, y, value, size=18, color=INK, bold=False, anchor="start"):
        self.parts.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" font-weight="{600 if bold else 400}" text-anchor="{anchor}">{escape(str(value))}</text>')

    def rect(self, x, y, w, h, fill=CARD, stroke="#30455e", radius=14):
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{fill}" stroke="{stroke}"/>')

    def line(self, x1, y1, x2, y2, color=TEAL, width=3, dashed=False):
        self.parts.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="{width}"'+(' stroke-dasharray="7 5"' if dashed else '')+'/>')

    def arrow(self, x1, y1, x2, y2, color=TEAL):
        self.line(x1, y1, x2, y2, color)
        a = math.atan2(y2-y1, x2-x1)
        for delta in (-.45, .45):
            self.line(x2, y2, x2-10*math.cos(a+delta), y2-10*math.sin(a+delta), color)

    def card(self, x, y, w, h, title, rows, color=BLUE):
        self.rect(x, y, w, h)
        self.text(x+20, y+34, title, 22, color, True)
        for i, row in enumerate(rows):
            self.text(x+20, y+70+i*28, row, 17)

    def save(self, name):
        path = OUT / name
        path.write_text("\n".join(self.parts+["</g></svg>"]), encoding="utf-8")
        return path


def architecture():
    d = Drawing(1240, 560, "AutoPark · Kiến trúc đang chạy", "Laptop lập/bám đường · Pi thu dữ liệu và chuyển tiếp · ESP32 đọc cảm biến, xuất PWM")
    d.card(36, 125, 330, 235, "LAPTOP · Python / Qt", ["5 trang dùng chung kết nối", "Bản đồ · tìm ô · lập đường", "Session + bộ bám quỹ đạo", "Mô phỏng / xem trước / ghi log"])
    d.card(455, 125, 290, 235, "RASPBERRY PI 4", ["Thu 4 camera và LiDAR C1", "Gửi dữ liệu lên laptop", "Cầu nối USB tới ESP32", "Chưa chuyển bộ bám xuống Pi"])
    d.card(835, 125, 370, 235, "ESP32-S3 · N16R8", ["4 ToF + MT6701 + BNO085", "Telemetry, lệnh có thời hạn", "ESC GPIO4 · servo GPIO5", "PWM mạch hở · firmware 1.4"], TEAL)
    d.arrow(375, 220, 445, 220); d.arrow(445, 248, 375, 248)
    d.text(410, 190, "Wi-Fi", 16, TEAL, anchor="middle")
    d.text(410, 280, "SSH", 16, MUTED, anchor="middle")
    d.arrow(755, 220, 825, 220); d.arrow(825, 248, 755, 248)
    d.text(790, 190, "USB", 16, TEAL, anchor="middle")
    d.text(790, 280, "serial", 16, MUTED, anchor="middle")
    d.card(36, 398, 709, 116, "NGUỒN DỮ LIỆU", ["Camera qua hub nguồn riêng; C1 nối USB Pi.", "MT6701 là nguồn tốc độ duy nhất; không dùng TCRT5000."], TEAL)
    d.card(835, 398, 370, 116, "CHƯA NGHIỆM THU TỰ ĐỖ", ["6 cảm biến vẫn ready=false", "Định vị và hiệu chuẩn còn thiếu"], AMBER)
    return d.save("architecture.svg")


def wiring():
    d = Drawing(1240, 870, "AutoPark · Kết nối ESP32-S3 hiện tại", "Nguồn đối chiếu: platformio.ini + src/main.cpp · Các cảm biến dùng 3V3 và GND chung")
    d.card(36, 118, 425, 256, "4 × VL53L1X · I²C0", ["SDA → GPIO6     SCL → GPIO7", "#1 Trước         0x30    XSHUT → 21", "#2 Giữa đuôi    0x31    XSHUT → 2", "#3 Góc sau trái 0x32    XSHUT → 18", "#4 Góc sau phải 0x33   XSHUT → 3V3", "Chân GPIO1/ngắt trên ToF: không nối"], TEAL)
    d.card(36, 398, 425, 143, "MT6701 · I²C1", ["VDD → 3V3     GND → GND", "SDA → GPIO8   SCL → GPIO9 · 0x06", "Analog/PWM: không nối"], BLUE)
    d.card(36, 565, 425, 223, "BNO085 · SPI", ["SCL/SCK → 12     SDA/MISO → 13", "ADO/MOSI → 11   CS → 10", "INT → 14             RST → 15", "PS0/WAKE → 16   PS1 → 3V3", "VCC → 3V3           GND → GND"], BLUE)
    d.card(535, 118, 242, 670, "ESP32-S3", ["Flash 16 MB", "PSRAM 8 MB", "", "I²C0: GPIO6 / 7", "XSHUT: 21 / 2 / 18", "", "I²C1: GPIO8 / 9", "", "SPI: GPIO10–16", "", "ESC: GPIO4", "Servo: GPIO5", "", "USB ↔ Pi", "", "Không có E-stop", "cứng trong bản PWM"], TEAL)
    d.arrow(468, 225, 527, 225);d.arrow(468, 467, 527, 467, BLUE);d.arrow(468, 669, 527, 669, BLUE)
    d.card(856, 118, 348, 143, "ESC QUICRUN 1060", ["Signal ← GPIO4", "GND tín hiệu nối chung", "PWM mạch hở: chưa giữ tốc độ"], AMBER)
    d.card(856, 285, 348, 143, "SERVO LÁI", ["Signal ← GPIO5", "1050–1950 µs trong cấu hình", "Góc lái suy từ xung, chưa đo bánh"], AMBER)
    d.arrow(785, 183, 848, 183, AMBER);d.arrow(785, 350, 848, 350, AMBER)
    d.card(856, 456, 348, 332, "PHẠM VI SƠ ĐỒ", ["Mô tả dây/nguồn hiện tại;", "không thay sơ đồ nguồn động lực.", "", "Không cấp BEC 6 V vào 3V3.", "XSHUT #4 nối 3V3 theo hiện trạng;", "cần đối chiếu carrier thực tế.", "", "Nguồn Pi và hub camera riêng.", "Chưa nghiệm thu tải motor/servo."], AMBER)
    d.text(36, 835, "GPIO trên ESP32 khác tên chân trên module. GPIO21 của ToF trước được kéo LOW rồi nhả Hi-Z khi khởi tạo.", 17, MUTED)
    return d.save("wiring.svg")


def layout_diagram():
    cfg = json.loads((ROOT / "configs/vehicle_measured.json").read_text(encoding="utf-8"))
    mounts = json.loads((ROOT / "configs/tof_mounts_v1.json").read_text(encoding="utf-8"))
    d = Drawing(1240, 790, "AutoPark · Bố trí cảm biến theo cấu hình v1", "ToF: đã gá; tọa độ và hướng dưới đây vẫn là GIẢ ĐỊNH, chưa nghiệm thu")
    scale, ox, oy = 1300, 360, 515
    project = lambda x, y: (ox-y*scale, oy-x*scale)
    front, rear, width = cfg["wheelbase_m"]+cfg["front_overhang_m"], cfg["rear_overhang_m"], cfg["width_m"]
    d.rect(ox-width*scale/2, oy-front*scale, width*scale, (front+rear)*scale, "#d7e2ef", "#edf4fc", 30)
    d.rect(ox-width*scale*.37, oy-.17*scale, width*scale*.74, .105*scale, "#26384e", "#53667d", 16)
    d.arrow(ox, oy-.08*scale, ox, oy-.20*scale, TEAL)
    d.text(ox+45, 146, "ĐẦU XE · +x", 19, INK, True)
    for axle in (0, cfg["wheelbase_m"]):
        x, y = project(axle, 0)
        d.line(ox-140, y, ox+140, y, MUTED, 1, True)
    d.text(70, oy+6, "Gốc: trục sau", 17, MUTED)
    names = ["#1 · Trước", "#2 · Giữa đuôi", "#3 · Góc sau trái", "#4 · Góc sau phải"]
    for i, s in enumerate(mounts["sensors"]):
        x, y = project(s["x_m"], s["y_m"])
        yaw = math.radians(s["yaw_deg"])
        ex, ey = project(s["x_m"]+.074*math.cos(yaw), s["y_m"]+.074*math.sin(yaw))
        d.arrow(x, y, ex, ey, AMBER)
        d.rect(x-8, y-8, 16, 16, AMBER, AMBER, 4)
        tx, ty, anchor = [(x+25,y+2,"start"),(x+10,ey+26,"start"),(ex-5,ey+29,"end"),(ex+5,ey+29,"start")][i]
        d.text(tx, ty, names[i], 17, AMBER, True, anchor)
    lx, ly = project(.18,.03)
    d.parts.append(f'<circle cx="{lx}" cy="{ly}" r="17" fill="{TEAL}" stroke="#fff"/>')
    d.text(lx, ly+5, "C1", 13, BG, True, "middle")
    d.card(700, 120, 500, 190, "KÍCH THƯỚC XE ĐÃ ĐO", ["Dài 294 mm · rộng 160 mm", "Chiều dài cơ sở 210 mm", "Nhô trước 37 mm · nhô sau 47 mm", "Gốc trục sau; +y sang trái xe"], BLUE)
    d.card(700, 334, 500, 162, "LIDAR C1", ["x = 180 mm · y = +30 mm · z = 160 mm", "Vị trí đã đo; yaw 0° đang giả định.", "Bản đồ tương đối chưa đủ chốt START."], TEAL)
    d.card(700, 520, 500, 210, "CÁC CẢM BIẾN KHÁC", ["MT6701 + nam châm: đã gá tại bánh;", "chưa nghiệm thu dấu và tỉ lệ quãng đường.", "BNO085: đã gá, chưa kiểm trục/dấu.", "4 camera: nguồn quan sát; không vẽ vị trí", "chưa được xác minh vào hình này."], BLUE)
    d.text(36, 762, "Hướng ToF hai góc: ±145° theo tệp cấu hình. Hình không xác nhận vùng trống hay cho phép xe chạy.", 16, MUTED)
    return d.save("sensor-layout.svg")


def capture(app, recording):
    from PySide6.QtCore import QSettings
    from autopark.ui.shell import ShellOptions, ShellWindow
    from autopark.application.session import SessionState
    from autopark.ui import theme
    settings = tempfile.TemporaryDirectory(prefix="autopark-doc-settings-")
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, settings.name)
    shell = ShellWindow(ShellOptions(scenario=ROOT/"scenarios/thao_tac_cua_hep.json", auto_connect=False), start_page="do_xe")
    shell.resize(1440, 940); shell.show(); app.processEvents()
    w = shell.page_widget("do_xe")
    w._timer.stop(); w._pose_timer.stop()
    assert w.session.vehicle_link is None
    result = w.plan(sync=True)
    assert result.ok, result.message
    w.statusBar().showMessage("ẢNH TÀI LIỆU · MÔ PHỎNG · Không kết nối phần cứng")
    app.processEvents(); shell.grab().save(str(OUT/"parking.png"))
    meta = {"date": "2026-12-08", "hardware_access": False, "parking": {"mode":"simulation", "scenario":"scenarios/thao_tac_cua_hep.json"}}
    if recording is not None:
        from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel
        from autopark.application.lidar_real_parking import build_real_map, scenario_from_map
        from autopark.lidar.recording import read_recording
        from autopark.ui.fsd_beta_panel import FsdBetaPanel
        from autopark.ui.slot_picker import search, scene_signature
        observer = shell.page_widget("quan_sat_pi")
        w = observer.fsd_2d  # C1 is owned by Observation, never by the simulation page.
        w._timer.stop(); w._pose_timer.stop()
        real = build_real_map([recording]); sc = scenario_from_map(real, w.session.cfg)
        assert w.use_real_lidar_map(real, sc)
        w.slot_picker.real_map = (real,w.session.scenario)
        w.slot_picker.show(search(sc,w.session.cfg,real_map=real),scene_signature(w.session))
        wrapper = QWidget(); wrapper.setStyleSheet(theme.STYLE)
        layout = QVBoxLayout(wrapper)
        label = QLabel("FSD 3D · PHÁT LẠI BẢN GHI C1 08/12/2026 · KHÔNG KẾT NỐI XE")
        label.setStyleSheet("color:#f4be74;padding:8px;font-weight:600")
        layout.addWidget(label)
        panel = FsdBetaPanel(library=([],[]), use_gl=False, clock=lambda:10.)
        panel._timer.stop(); panel.drive_bar.timer.stop(); panel.set_parking_provider(lambda:w)
        layout.addWidget(panel)
        rec = read_recording(recording); panel.submit(rec.scan(min(30,len(rec.t)-1),source_id="C1 phát lại 08/12"))
        if w.slot_picker.candidates: panel.drive_bar._slot_clicked(0)
        wrapper.resize(1280,850);wrapper.show();app.processEvents()
        wrapper.grab().save(str(OUT/"fsd-beta.png"))
        meta["fsd"] = {"mode":"offline_recorded_C1", "recording":recording.name, "sha256":hashlib.sha256(recording.read_bytes()).hexdigest()}
        panel.shutdown();wrapper.close()
    shell.close(); app.processEvents(); settings.cleanup()
    (OUT/"capture.json").write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding="utf-8")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--recording",type=Path)
    args = p.parse_args()
    OUT.mkdir(parents=True,exist_ok=True)
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QFontDatabase,QFont,QImage,QPainter,QColor
    from PySide6.QtSvg import QSvgRenderer
    app = QApplication.instance() or QApplication([])
    for name in ("segoeui.ttf","seguisb.ttf","consola.ttf"):
        file=Path(os.environ.get("WINDIR","C:/Windows"))/"Fonts"/name
        if file.exists(): QFontDatabase.addApplicationFont(str(file))
    app.setFont(QFont("Segoe UI",10))
    for path in (architecture(), wiring(), layout_diagram()):
        renderer=QSvgRenderer(str(path)); assert renderer.isValid(),path
        image=QImage(renderer.defaultSize(),QImage.Format.Format_ARGB32);image.fill(QColor(BG))
        painter=QPainter(image);renderer.render(painter);painter.end()
        assert image.save(str(path.with_suffix(".png")))
    capture(app,args.recording)
    print("Generated current diagrams and offline screenshots in",OUT)


if __name__ == "__main__":
    main()
