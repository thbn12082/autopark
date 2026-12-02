"""Build three deterministic 2D wiring sheets; no hardware is opened.

Run from any directory: python build_wiring.py
This checks the planned netlist, not physical wiring or electrical compatibility.
"""
from __future__ import annotations

from dataclasses import dataclass
from html import escape
import json
from pathlib import Path

from components import draw_component, component_ports, PORT_SPECS, DESIGN_DATE, WIRING_REVISION, CATALOG_KINDS

OUT = Path(__file__).resolve().parent
INK = "#153047"
MUTED = "#536b7b"
BG = "#f4f7fa"
RED = "#cf343f"
GND = "#334155"
USB = "#237cc2"
LOGIC = "#7651c9"
SIGNAL = "#138d86"
AMBER = "#bf7414"
BLUE2 = "#35a9c4"

# One source for the bench-tested sensor pin map, netlist, and continuous drawing.
# PS0/WAKE is GPIO-controlled after SPI selection; keep it high during reset.
# 29/11/2026: no MT6701 on the steering (steering angle inferred from the servo pulse); four VL53L1X share I²C 0.
# 02/12/2026: XSHUT front moved to GPIO21 (LOW/Hi-Z), rear to GPIO2.
TOF_IDS = ("TOF1", "TOF2", "TOF3", "TOF4")
TOF_ROLES = {"TOF1": "TRƯỚC", "TOF2": "SAU", "TOF3": "TRÁI", "TOF4": "PHẢI"}   # = tof_mm[0..3], configs/tof_mounts_v0.json
TOF_XSHUT_GPIO = {"TOF1": 21, "TOF2": 2, "TOF3": 18}                          # TOF4: XSHUT to 3V3, assigned 0x33 first
FEEDBACK_SIGNALS = (
    ("TOF1_XSHUT", "tof_xshut1", "TOF1.xshut", 21, "#c2410c"),
    ("TOF2_XSHUT", "tof_xshut2", "TOF2.xshut", 2, "#b45309"),
    ("TOF3_XSHUT", "tof_xshut3", "TOF3.xshut", 18, "#9a6a00"),
    ("ENC_SDA", "enc_sda", "ENC.sda", 8, "#008e45"),
    ("ENC_SCL", "enc_scl", "ENC.scl", 9, "#6479c7"),
    ("IMU_CS", "imu_cs", "IMU.cs", 10, "#9a52b1"),
    ("IMU_MOSI", "imu_mosi", "IMU.ado", 11, "#bd4c8f"),
    ("IMU_SCK", "imu_sck", "IMU.scl", 12, "#bc7b0a"),
    ("IMU_MISO", "imu_miso", "IMU.sda", 13, "#236b62"),
    ("IMU_INT", "imu_int", "IMU.int", 14, "#a14d2d"),
    ("IMU_RST", "imu_rst", "IMU.rst", 15, "#6d59c6"),
    ("IMU_WAKE", "imu_wake", "IMU.ps0", 16, "#1e91ad"),
)
# Shared I²C 0 bus of the four ToF modules: (net, ESP port, module pin, GPIO, colour)
BUS_SIGNALS = (("I2C0_SDA", "i2c0_sda", "sda", 6, SIGNAL), ("I2C0_SCL", "i2c0_scl", "scl", 7, USB))
FEEDBACK_POWER = ("ENC.vdd", "IMU.vcc", "IMU.ps1", *(f"{t}.vin" for t in TOF_IDS), "TOF4.xshut")
FEEDBACK_GROUND = ("ENC.gnd", "IMU.gnd", *(f"{t}.gnd" for t in TOF_IDS))
NOT_CONNECTED = ("ENC.out", *(f"{t}.gpio1" for t in TOF_IDS))


def number(v):
    return f"{v:.2f}".rstrip("0").rstrip(".")


def text(x, y, lines, size=24, color=INK, weight=400, anchor="start", leading=1.35):
    if isinstance(lines, str):
        lines = lines.split("\n")
    # QtSvg does not consistently honor nested tspan x/dy. Independent text
    # elements retain the same line positions in browsers and the PNG renderer.
    return "".join(
        f'<text x="{number(x)}" y="{number(y + i * size * leading)}" '
        f'font-family="Segoe UI, Arial, sans-serif" font-size="{size}" fill="{color}" '
        f'font-weight="{weight}" text-anchor="{anchor}">{escape(str(line))}</text>'
        for i, line in enumerate(lines))


def box(x, y, w, h, fill="white", stroke="#cad7e2", radius=16, width=2):
    return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="{width}"/>')


@dataclass
class Node:
    kind: str
    x: float
    y: float
    w: float
    h: float
    label: str | None = None
    subtitle: str | None = None
    rotation: int = 0

    def ports(self):
        return component_ports(self.kind, self.x, self.y, self.w, self.h, rotation=self.rotation)


class Sheet:
    def __init__(self, width, height, title, subtitle, index):
        self.width, self.height = width, height
        self.nodes = {}
        self.background = [box(0, 0, width, height, BG, BG, 0), text(70, 73, title, 44, weight=700),
                           text(70, 114, subtitle, 23, MUTED),
                           box(70, 142, width - 140, 65, "#fff4df", "#e8bf75", 12),
                           text(92, 181, "THIẾT KẾ MỤC TIÊU • ESC/servo đã thử bàn • 6 cảm biến đã thử giao tiếp • Chưa gá/hiệu chuẩn và chạy thật", 25, "#82500d", 600)]
        self.drawings, self.wires, self.overlays = [], [], []
        self.electrical_routes = []
        self.overlays.append(text(width - 70, height - 28, f"AutoPark · {DESIGN_DATE} · Tờ {index}/3", 21, MUTED, anchor="end"))

    def node(self, name, kind, x, y, w, h, label=None, subtitle=None, port_labels=None, rotation=0):
        n = Node(kind, x, y, w, h, label, subtitle, rotation)
        self.nodes[name] = n
        self.drawings.append(draw_component(kind, x, y, w, h, label=label, subtitle=subtitle, port_labels=port_labels, rotation=rotation))
        return n

    def point(self, endpoint):
        name, port = endpoint.split(".")
        return self.nodes[name].ports()[port]

    def line(self, points, color=SIGNAL, dashed=False, width=5, net=None, endpoints=None):
        pts = " ".join(f"{number(x)},{number(y)}" for x, y in points)
        self.wires.append(f'<polyline points="{pts}" fill="none" stroke="white" stroke-width="{width + 7}" stroke-linecap="round" stroke-linejoin="round"/>')
        dash = ' stroke-dasharray="13 9"' if dashed else ""
        attrs = f' data-net="{escape(net)}"' if net else ""
        if endpoints:
            attrs += f' data-endpoints="{escape(" ".join(endpoints))}"'
        self.wires.append(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"{dash}{attrs}/>')
        if net:
            self.electrical_routes.append((net, tuple(endpoints or ()), tuple(points)))

    def wire(self, a, b, vias=(), color=SIGNAL, dashed=False, width=5, net=None):
        self.line([self.point(a), *vias, self.point(b)], color, dashed, width, net, (a, b) if net else None)

    def junction(self, x, y, color=GND):
        self.overlays.append(f'<circle cx="{number(x)}" cy="{number(y)}" r="7" fill="{color}" stroke="white" stroke-width="2"/>')

    def label(self, x, y, lines, size=23, color=INK, weight=600, anchor="start"):
        self.overlays.append(text(x, y, lines, size, color, weight, anchor))

    def note(self, x, y, w, lines, color=AMBER, fill="#fff8ea", size=23):
        if isinstance(lines, str):
            lines = lines.split("\n")
        height = 35 + len(lines) * size * 1.35
        self.overlays += [box(x, y, w, height, fill, color, 12), text(x + 20, y + 34, lines, size, color)]

    def cap(self, endpoint, dx=0, dy=55, label=None, color=RED):
        x, y = self.point(endpoint)
        end = (x + dx, y + dy)
        self.line([(x, y), end], color, False, 6)
        self.overlays.append(box(end[0] - 12, end[1] - 9, 24, 18, GND, GND, 4))
        if label:
            self.label(end[0] + 27, end[1] + 8, label, 22, color)

    def save(self, filename):
        body = "\n".join([*self.background, *self.drawings, *self.wires, *self.overlays])
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.width}" height="{self.height}" '
               f'viewBox="0 0 {self.width} {self.height}">\n{body}\n</svg>\n')
        path = OUT / filename
        path.write_text(svg, encoding="utf-8")
        return path


def system_sheet():
    s = Sheet(2300, 2850, "01 · NGUỒN TRÊN XE: ĐỘNG LỰC, PI VÀ HUB", "Pin 2S chia nhánh: ESC + nguồn Pi + nguồn hub. BEC 6 V cấp servo (đã chạy trên bàn thử 24/11).", 1)
    s.background.append(box(70, 240, 2160, 1280, "#ffffff", "#d6e0e9", 20))
    s.node("BAT", "battery2s", 100, 300, 330, 220)
    s.node("ESC", "esc1060", 880, 300, 420, 280)
    s.node("MOTOR", "motor280", 1740, 325, 360, 216)
    s.node("ESP", "esp32", 240, 760, 350, 487.5)
    s.node("SERVO", "servo", 1730, 1050, 360, 260)
    bp, bn = s.point("BAT.plus"), s.point("BAT.minus")
    ep, en = s.point("ESC.battery_plus"), s.point("ESC.battery_minus")
    s.wire("BAT.plus", "ESC.battery_plus", [(500, bp[1]), (500, ep[1])], RED, width=7)
    s.wire("BAT.minus", "ESC.battery_minus", [(540, bn[1]), (540, en[1])], GND, width=7)
    s.label(520, 310, "P1 · Giắc T/Deans đúng cặp", 25)
    s.label(520, 345, "Đối chiếu cực + / −", 22, MUTED)
    # Named continuation pair, not another battery or a physical connector pinout.
    s.line([(650, ep[1]), (650, 485), (800, 485)], RED, True, 7)
    s.line([(700, en[1]), (700, 545), (800, 545)], GND, True, 7)
    s.junction(650, ep[1], RED)
    s.junction(700, en[1], GND)
    s.label(720, 475, "P3+ ↓", 21, RED)
    s.label(720, 535, "P3− ↓", 21, GND)
    s.label(370, 635, "P3 → nguồn Pi / hub (phần dưới)", 21, MUTED)
    ma, mb = s.point("MOTOR.a"), s.point("MOTOR.b")
    ea, eb = s.point("ESC.motor_a"), s.point("ESC.motor_b")
    s.wire("ESC.motor_a", "MOTOR.a", [(1485, ea[1]), (1485, ma[1])], USB, width=7)
    s.wire("ESC.motor_b", "MOTOR.b", [(1540, eb[1]), (1540, mb[1])], AMBER, width=7)
    s.label(1390, 315, "M1 · Dây chuyển motor", 25)
    s.note(1660, 610, 510, ["Bullet ESC → giắc 2 chân motor gốc.", "A/B là hai đầu ra đảo cực.", "Không nối A/B xuống GND.", "Đối chiếu giắc và dây motor thực tế."], MUTED, "#f3f7fb", 21)
    esc_sig = s.point("ESC.signal")
    esp_esc = s.point("ESP.esc_pwm")
    s.wire("ESP.esc_pwm", "ESC.signal", [(180, esp_esc[1]), (180, 680), (esc_sig[0], 680)], SIGNAL)
    s.label(700, 610, "S1 · GPIO4 → ESC S · đã chạy trên bàn thử 25/11", 23, SIGNAL)
    servo_sig, esp_servo = s.point("SERVO.signal"), s.point("ESP.servo_pwm")
    s.wire("ESP.servo_pwm", "SERVO.signal", [(120, esp_servo[1]), (120, 730), (1640, 730), (1640, servo_sig[1])], SIGNAL)
    s.label(700, 715, "S2 · GPIO5 → servo S · đã chạy trên bàn thử 25/11", 23, SIGNAL)
    s.note(680, 795, 770, ["ĐÃ THỬ 24/11: servo chạy ổn bằng BEC 6 V của ESC.",
                         "Firmware giới hạn servo 1200–1800 µs,",
                         "ga 1375–1625 µs khi thử bàn.",
                         "BEC + không nối vào 3V3, 5V hoặc GPIO của ESP32."], RED, "#fff3f2", 23)
    servo_v = s.point("SERVO.vplus")
    bec = s.point("ESC.bec_plus")
    s.wire("ESC.bec_plus", "SERVO.vplus", [(bec[0], 650), (1530, 650), (1530, servo_v[1])], RED, False, 7)
    s.label(700, 1020, ["P2 · BEC + của ESC → nguồn + của servo",
                        "BEC 6 V; đã chạy ổn trên bàn thử 24/11."], 22, RED)
    sg = s.point("SERVO.gnd")
    star = (1600, sg[1])
    eg = s.point("ESC.gnd")
    s.wire("ESC.gnd", "SERVO.gnd", [(eg[0], 690), (1600, 690), star], GND, False, 7)
    s.junction(*star)
    pg = s.point("ESP.gnd")
    s.line([pg, (175, pg[1]), (175, 1495), (1600, 1495), star], GND)
    s.label(1650, 1420, ["GND servo về ESC/BEC bằng dây nguồn.", "Nhánh tới ESP chỉ làm mốc tín hiệu."], 22, MUTED)
    s.note(680, 1100, 770, ["TÁCH CHỨC NĂNG GIẮC ĐIỀU KHIỂN ESC:",
                          "S của ESC nhận ga từ GPIO4.",
                          "BEC + và GND cấp nguồn cho servo.",
                          "S của servo nhận lái riêng từ GPIO5.",
                          "Không dùng dây Y ba lõi nối chung hai chân S."], MUTED, "#f3f7fb", 22)
    u = s.point("ESP.usb_native")
    s.line([u, (u[0], 1375)], USB, width=9)
    s.overlays.append(box(u[0] - 22, 1375, 44, 26, "#dceeff", USB, 6))
    s.label(520, 1380, ["U1 · USB native tới Pi trên xe ở Tờ 2", "Nguồn + dữ liệu; không cấp thêm 5V/BEC vào ESP"], 22, USB)
    s.label(100, 570, "Giắc cân bằng pin để rời khi chạy (sạc ở Tờ 3).", 22, MUTED)
    s.label(85, 1567, "Nét đứt: kết nối còn điều kiện xác minh. Giao cắt không chấm = không nối; chấm tròn = cùng nút.", 23, MUTED)
    s.label(85, 1600, "Theo lựa chọn hiện tại: chưa có nút dừng khẩn, phần tử ngắt động lực độc lập và cầu chì bổ sung.", 22, AMBER)
    s.background.append(box(70, 1670, 2160, 1110, "white", "#d6e0e9", 20))
    s.label(95, 1720, "P3 · HAI BỘ NGUỒN ỔN ÁP RIÊNG — PHƯƠNG ÁN CHỜ CHỌN / ĐO KIỂM", 28)
    s.label(95, 1760, "P3+/P3− tiếp tục đúng hai nhánh có tên ở trên; không lấy từ BEC hoặc giắc cân bằng.", 23, MUTED)
    s.node("PSPI", "pi_supply", 470, 1830, 400, 271.43)
    s.node("PSHUB", "hub_supply", 470, 2250, 400, 271.43)
    s.node("PI", "raspberry_pi", 1270, 1800, 480, 333.33)
    s.node("HUB", "usb_hub", 1270, 2250, 420, 229.09, label="HUB CÓ NGUỒN · CHỜ CHỌN")
    for port, x, start_y, col, name in [("vin_plus", 200, 1840, RED, "P3+"),
                                      ("vin_minus", 260, 1900, GND, "P3−")]:
        p, h = s.point(f"PSPI.{port}"), s.point(f"PSHUB.{port}")
        s.line([(110,start_y),(x,start_y),(x,h[1]),h],col,True,7)
        s.line([(x,p[1]),p],col,True,7)
        s.junction(x,p[1],col)
        s.label(100,start_y-20,name,24,col)
    for out_port, target, gutter, col in [("vout_plus", "power_5v", 1060, RED),
                                         ("vout_minus", "power_gnd", 1120, GND)]:
        a,b=s.point(f"PSPI.{out_port}"),s.point(f"PI.{target}")
        s.wire(f"PSPI.{out_port}",f"PI.{target}",[(gutter,a[1]),(gutter,b[1])],col,True,7)
    s.label(915, 1825, "P4 · 5 V ổn áp*", 24, RED)
    s.label(915, 2150, "Cả + và GND qua cổng nguồn đúng model Pi; hình tách hai lõi để đọc đường điện.", 21, MUTED)
    for out_port, target, gutter, bottom, col in [("vout_plus","dc_plus",1040,2570,RED),
                                                ("vout_minus","dc_minus",1100,2615,GND)]:
        a,b=s.point(f"PSHUB.{out_port}"),s.point(f"HUB.{target}")
        s.wire(f"PSHUB.{out_port}",f"HUB.{target}",[(gutter,a[1]),(gutter,bottom),(b[0],bottom)],col,True,7)
    s.label(915, 2225, "P5 · DC đúng định mức hub*", 24, RED)
    s.note(1780, 1830, 410, ["PI 4: RAM 8 GB / SD 64 GB", "Đầu vào chịu toàn dải pin 2S.", "Nguồn USB-C 5,1 V / 3 A;", "đủ tải Pi + C1 + ESP qua USB.", "Kiểm sụt áp, nhiễu, nhiệt", "nguồn và cáp vẫn chờ chọn.", "Không dùng BEC 6 V."], AMBER, "#fff8ea", 21)
    s.note(1760, 2250, 440, ["HUB / NGUỒN: CHỜ CHỌN", "Chỉ cấp qua DC-in hãng hỗ trợ.", "Điện áp / cực / dòng đúng hub.", "Đủ tải đồng thời 4 camera.", "Kiểm không cấp ngược VBUS", "từ hub về cổng USB của Pi.", "Hub cũ: chưa xác nhận DC-in."], AMBER, "#fff8ea", 21)
    s.label(95, 2685, ["USB Pi ↔ ESP/C1/hub: xem Tờ 2; GND theo cáp USB. Nguồn Pi và hub không ghép song song đầu ra dương.",
                       "Chọn DC–DC không cách ly, kiểm IN−/OUT− cùng tham chiếu; dòng motor/servo hồi theo dây nguồn riêng.",
                       "Ngắt pin tại đầu T chung sẽ tách cả ESC, nguồn Pi và nguồn hub trước khi sạc. Công tắc ESC không ngắt hai nhánh mới."], 22, MUTED)
    return s.save("01-system.svg")


def signal_sheet():
    s = Sheet(2800, 5000, "02 · LAPTOP ↔ WI-FI ↔ PI TRÊN XE ↔ USB ↔ ESP32", "Pi thu cảm biến, định vị và bám quỹ đạo tại xe. Laptop gửi quỹ đạo, không gửi từng nhịp lái qua Wi-Fi.", 2)
    s.background += [box(70, 240, 2660, 730, "white", "#d6e0e9", 20),
                     box(70, 1030, 2660, 3570, "white", "#d6e0e9", 20)]
    s.node("PC", "laptop", 120, 285, 360, 260)
    s.node("PI", "raspberry_pi", 850, 285, 400, 277.78)
    s.node("HUB", "usb_hub", 1500, 280, 330, 180, label="HUB CÓ NGUỒN · CHỜ CHỌN")
    for i, (x, y) in enumerate([(2000, 280), (2450, 280), (2000, 650), (2450, 650)], 1):
        s.node(f"CAM{i}", "camera", x, y, 230, 172.5, label=f"CAMERA USB {i}")
    s.node("C1", "lidar", 800, 670, 300, 264)
    s.node("ADAPTER", "lidar_adapter", 1250, 700, 300, 180)
    s.node("ESP", "esp32", 2080, 2350, 640, 891.43, port_labels={"gnd": ""})
    pc, pi = s.point("PC.wifi"), s.point("PI.wifi")
    s.wire("PC.wifi", "PI.wifi", [(700,pc[1]),(700,pi[1])], USB, True, 6)
    s.label(515, 285, ["N1 · Wi-Fi LAN", "Hai chiều · không phải dây"], 22, USB)
    s.label(505, 445, ["→ quỹ đạo / xác nhận chạy", "← ảnh, scan, pose, trạng thái"], 21, USB)
    pu, hu = s.point("PI.usb2"), s.point("HUB.upstream")
    s.wire("PI.usb2", "HUB.upstream", [(1370,pu[1]),(1370,hu[1])], USB, width=8)
    s.label(1430, 255, "U2 · USB upstream tới Pi", 22, USB)
    camera_vias = {
        1: lambda a,b: [(1940,a[1]),(1940,b[1])],
        2: lambda a,b: [(1870,a[1]),(1870,245),(2400,245),(2400,b[1])],
        3: lambda a,b: [(1900,a[1]),(1900,b[1])],
        4: lambda a,b: [(1860,a[1]),(1860,920),(2400,920),(2400,b[1])],
    }
    for i in range(1,5):
        a,b=s.point(f"HUB.usb{i}"),s.point(f"CAM{i}.usb")
        s.wire(f"HUB.usb{i}",f"CAM{i}.usb",camera_vias[i](a,b),USB,width=7)
    s.note(1930, 510, 760, ["U3–U6 · Bốn camera USB → hub → Pi.", "Đã hiệu chuẩn; luồng 1280×720 qua Wi-Fi."], AMBER, "#fff8ea", 22)
    s.label(1460, 495, ["Nguồn hub riêng: P5 ở Tờ 1.", "DC-in chưa xác minh; không cấp ngược Pi."], 20, AMBER)
    s.label(780, 600, "Nguồn Pi riêng: P4 ở Tờ 1; BEC 6 V không nối Pi.", 21, AMBER)
    pu, au=s.point("PI.usb3"),s.point("ADAPTER.usb")
    s.wire("PI.usb3","ADAPTER.usb",[(1410,pu[1]),(1410,590),(1610,590),(1610,au[1])],USB,width=8)
    cp,al=s.point("C1.connector"),s.point("ADAPTER.lidar")
    s.wire("C1.connector","ADAPTER.lidar",[(1180,cp[1]),(1180,al[1])],USB,width=8)
    s.label(1140, 900, ["U7 · C1 + adapter USB → Pi.", "U8 · Cáp C1 gốc; không chuyển sang GPIO ESP."], 21, USB)
    pu,eu=s.point("PI.usb1"),s.point("ESP.usb_native")
    s.wire("PI.usb1","ESP.usb_native",[(1300,pu[1]),(1300,625),(45,625),(45,1015),(2755,1015),
                                         (2755,eu[1]+80),(eu[0],eu[1]+80)],USB,width=9)
    s.note(100, 690, 610, ["LAPTOP: AI trên 4 luồng camera,", "fusion + chọn ô đỗ + lập quỹ đạo.", "PI: thu C1/camera, định vị cục bộ,", "bám quỹ đạo và dừng vật cản tại xe.", "AI không trực tiếp xuất ga / góc lái.", "4G: tùy chọn điều khiển từ xa về sau."], MUTED, "#f3f7fb", 22)
    s.label(80, 990, "U1 · USB NGẮN TRÊN XE: Pi ↔ USB native/CDC của ESP32; dữ liệu + nguồn. Không kéo USB từ laptop ra xe.", 23, USB)
    s.label(100, 1080, "ĐẤU DÂY CẢM BIẾN VÀO ESP32-S3 · mức logic 3,3 V", 31, INK, 700)
    s.label(100, 1120, "Theo từng dây màu từ chân ESP32 tới chân module. Giao cắt không chấm = không nối; chấm tròn = điểm chia dây.", 23, MUTED)
    s.label(100, 1160, "Giữ GPIO4 → ESC, GPIO5 → servo. Góc lái suy từ xung servo (không gá MT6701 ở cơ cấu lái).", 22, AMBER)
    # Rotate the modules so their actual connector rows face the ESP32.
    # All anchors rotate along with the PCB; pin labels remain upright.
    tof_y = {"TOF1": 1200, "TOF2": 1620, "TOF3": 2040, "TOF4": 2460}
    for name, y in tof_y.items():
        gpio = TOF_XSHUT_GPIO.get(name)
        target = f"GPIO{gpio}" if gpio else "3V3"
        s.node(name, "vl53l1x", 115, y, 470, 380, rotation=180,
               label=f"VL53L1X #{name[-1]} · {TOF_ROLES[name]} · XSHUT→{target}")
    s.label(350, 2880, "I²C 0 chung · địa chỉ 0x30 · 0x31 · 0x32 · 0x33", 21, SIGNAL, 700, "middle")
    s.node("ENC", "mt6701", 115, 2890, 545, 440, rotation=180)
    s.node("IMU", "bno085", 100, 3390, 530, 795, rotation=-90)
    s.label(380, 3350, "I²C 1 · 0x06 · 4 dây", 23, SIGNAL, 700, "middle")
    s.label(365, 4210, "SPI · gắn cố định lên khung", 23, LOGIC, 700, "middle")

    # Branch rails: 3V3, GND and the shared I²C 0 bus of the four ToF modules. Dots denote a splice.
    def branch_rail(net, esp, targets, gutter, color, caption):
        ex, ey = s.point(esp)
        contacts = [(ep, *s.point(ep)) for ep in targets]
        rows = [ey, *(py for _, _, py in contacts)]
        s.line([(gutter, min(rows)), (gutter, max(rows))], color, width=7, net=net)
        s.line([(ex, ey), (gutter, ey)], color, width=7, net=net, endpoints=(esp,))
        for ep, px, py in contacts:
            s.line([(px, py), (gutter, py)], color, width=7, net=net, endpoints=(ep,))
            s.junction(px, py, color)
        for yy in rows:
            s.junction(gutter, yy, color)
        s.junction(ex, ey, color)
        s.label(ex - 23, ey - 10, caption, 20, color, 700, "end")

    branch_rail("SENSOR_3V3", "ESP.v3v3", FEEDBACK_POWER, 690, RED, "3V3")
    branch_rail("GND", "ESP.gnd", FEEDBACK_GROUND, 785, GND, "GND")
    for (net, esp_port, pin_name, gpio, color), gutter in zip(BUS_SIGNALS, (1880, 1960)):
        caption = f"GPIO{gpio} · {'SDA' if pin_name == 'sda' else 'SCL'} 0"
        branch_rail(net, f"ESP.{esp_port}", [f"{t}.{pin_name}" for t in TOF_IDS], gutter, color, caption)

    # Dedicated lanes for point-to-point wires, ordered to limit perpendicular crossings.
    lane_order = ("IMU_WAKE", "IMU_RST", "IMU_INT", "IMU_CS", "IMU_MOSI",
                  "IMU_MISO", "IMU_SCK", "ENC_SCL", "ENC_SDA", "TOF3_XSHUT")
    lanes = {net: 980 + i * 80 for i, net in enumerate(lane_order)}
    # GPIO21 (J3-18) and GPIO2 (J3-5) are on the right header. Keep two
    # parallel lanes, clear of the USB cable and right-side pad captions.
    right_lanes = {"TOF1_XSHUT": 2710, "TOF2_XSHUT": 2660}
    assert set(lanes) | set(right_lanes) == {net for net, *_ in FEEDBACK_SIGNALS}
    short_names = {"ENC_SDA": "SDA 1", "ENC_SCL": "SCL 1", "IMU_CS": "CS", "IMU_MOSI": "MOSI", "IMU_SCK": "SCK",
                   "IMU_MISO": "MISO", "IMU_INT": "INT", "IMU_RST": "RST", "IMU_WAKE": "WAKE",
                   "TOF1_XSHUT": "XSHUT 1", "TOF2_XSHUT": "XSHUT 2", "TOF3_XSHUT": "XSHUT 3"}
    for net, esp_port, sensor_port, gpio, color in FEEDBACK_SIGNALS:
        ax, ay = s.point(sensor_port)
        bx, by = s.point(f"ESP.{esp_port}")
        if net in right_lanes:
            lane = right_lanes[net]
            s.wire(sensor_port, f"ESP.{esp_port}", [(lane, ay), (lane, by)], color, width=6, net=net)
            s.label(bx + 23, by - 10, f"GPIO{gpio}", 19, color, 700)
            s.label(840, ay - 11, f"GPIO{gpio} · {short_names[net]}", 21, color, 700)
        else:
            lane = lanes[net]
            s.wire(sensor_port, f"ESP.{esp_port}", [(lane, ay), (lane, by)], color, width=6, net=net)
            s.label(bx - 23, by - 10, f"GPIO{gpio} · {short_names[net]}", 19, color, 700, "end")
        s.junction(ax, ay, color)
        s.junction(bx, by, color)
    for endpoint in NOT_CONNECTED:
        px, py = s.point(endpoint)
        s.label(px + 60, py + 7, "NC", 19, MUTED, 700)

    s.note(2060, 3400, 635, ["CHÚ GIẢI DÂY",
                             "Đỏ: nguồn 3V3",
                             "Đen: GND chung",
                             "Dây màu: từng tín hiệu I²C / SPI.",
                             "Chấm tròn tại chỗ chia nhánh:",
                             "nối điện; giao cắt không chấm:",
                             "hai dây đi qua nhau.",
                             "NC: để trống, không nối."], MUTED, "#f3f7fb", 23)
    s.note(100, 4270, 1260, ["4 × VL53L1X chung I²C 0 (GPIO6/7), mặc định 0x29 khi cấp nguồn.",
                             "#4 phải: XSHUT nối 3V3 như hiện trạng, đổi sang 0x33 trước.",
                             "#1 trước: GPIO21 LOW 60 ms, thả Hi-Z, đợi ≥20 ms và thử lại;",
                             "#2 sau: GPIO2; #3 trái: GPIO18. Đổi lần lượt 0x30, 0x31, 0x32.",
                             "GPIO1 (ngắt) trên module để NC. Kiểm tổng pull-up I²C trước khi cấp nguồn."], MUTED, "#f3f7fb", 22)
    s.note(1400, 4270, 1300, ["MT6701 tốc độ: I²C 1 riêng (GPIO8/9), pull-up 4,7 kΩ nếu bo chưa có.",
                              "BNO085 SPI: SCL=SCK; SDA=MISO; ADO=MOSI; PS0=WAKE; PS1 lên 3V3.",
                              "PS0 nối GPIO16, kéo lên 3V3 qua 10 kΩ nếu thiếu; CS/RST kéo cao lúc reset.",
                              "Kiểm điện áp, chữ chân, thông mạch trước khi cấp USB; không đảo thứ tự chân."],
           MUTED, "#f3f7fb", 22)
    s.note(80, 4660, 1290, ["DỪNG VÀ GIỮ DỪNG — YÊU CẦU KIẾN TRÚC", "Pi dừng nếu vật cản khiến hành lang quỹ đạo không an toàn,", "hoặc dữ liệu / pose / quỹ đạo hết hạn, hoặc mất liên kết laptop.", "ESP32 dừng khi lệnh từ Pi hết hạn / mất USB. Không tự chạy lại.", "Laptop lập lại từ pose mới đo khi xe đã dừng; xác nhận lượt chạy mới."], RED, "#fff3f2", 25)
    s.note(1430, 4660, 1270, ["PHÂN BIỆT HIỆN TẠI VỚI MỤC TIÊU", "02/12: 6 cảm biến phản hồi, 200/200 khung ở 20 Hz, không mất khung.", "Bo đang dùng firmware chỉ đo, PWM motor/servo tắt.", "MT6701 chưa gắn nam châm; chưa gá/hiệu chuẩn, chưa chạy tự động.", "Hình không xác nhận an toàn hay độ chính xác cảm biến."], MUTED, "#f3f7fb", 25)
    validate_feedback_routes(s)
    return s.save("02-signal-feedback.svg")


def validate_feedback_routes(s):
    """Check each drawn continuous route against its physical endpoints."""
    routes = s.electrical_routes
    for net, port, sensor, _, _ in FEEDBACK_SIGNALS:
        matching = [(ends, pts) for name, ends, pts in routes if name == net]
        assert len(matching) == 1, net
        ends, pts = matching[0]
        assert ends == (sensor, f"ESP.{port}"), net
        assert pts[0] == s.point(ends[0]) and pts[-1] == s.point(ends[1]), net
    rails = [("SENSOR_3V3", ("ESP.v3v3", *FEEDBACK_POWER)), ("GND", ("ESP.gnd", *FEEDBACK_GROUND)),
             *((net, (f"ESP.{port}", *(f"{t}.{pin}" for t in TOF_IDS))) for net, port, pin, _, _ in BUS_SIGNALS)]
    for net, terminals in rails:
        matching = [(ends, pts) for name, ends, pts in routes if name == net]
        rail = [pts for ends, pts in matching if not ends]
        assert len(rail) == 1, net
        ((rx, top), (rx2, bottom)) = rail[0]
        assert rx == rx2 and top < bottom, net
        branches = {ends[0]: pts for ends, pts in matching if len(ends) == 1}
        assert set(branches) == set(terminals), net
        for endpoint, pts in branches.items():
            assert pts[0] == s.point(endpoint), endpoint
            assert pts[-1][0] == rx and top <= pts[-1][1] <= bottom, endpoint
    for net, _, pts in routes:
        assert all(a[0] == b[0] or a[1] == b[1] for a, b in zip(pts, pts[1:])), net


def charge_sheet():
    s=Sheet(2200,1350,"03 · SẠC PIN — TÁCH HẲN KHỎI XE","Chế độ sạc riêng: không nối pin vào ESC hoặc tải trên xe trong khi sạc.",3)
    s.background.append(box(70,245,2060,1020,"white","#d6e0e9",20))
    s.node("B3","b3_charger",650,330,400,342.86)
    s.node("BAT","battery2s",1360,330,430,286.67)
    # A wall socket illustration is intentionally not an electrical mains wiring diagram.
    s.drawings += [box(160,390,190,165,"#e8edf3",GND,18),
                   '<circle cx="225" cy="470" r="15" fill="#334155"/>',
                   '<circle cx="285" cy="470" r="15" fill="#334155"/>',
                   text(255,590,"Ổ điện AC 220 V",25,INK,600,"middle")]
    ac=s.point("B3.ac")
    s.line([(350,470),(500,470),(500,ac[1]),ac],GND,width=10)
    s.label(405,400,"C1 · Dây nguồn của sạc",23)
    for port,y,col in [("balance_minus",830,GND),("balance_mid",885,LOGIC),("balance_plus",940,RED)]:
        a,b=s.point("B3."+port),s.point("BAT."+port)
        s.wire("B3."+port,"BAT."+port,[(a[0],y),(b[0],y)],col,width=6)
    s.label(1210,735,["C2 · Cáp cân bằng 2S / 3 dây", "B− • BM • B+", "Đối chiếu cực và khóa giắc"],23,INK,anchor="middle")
    s.cap("BAT.plus",dx=80,dy=0,color=RED)
    s.cap("BAT.minus",dx=80,dy=0,color=GND)
    s.label(1830,560,["Giắc T để rời", "Che kín tiếp điểm", "KHÔNG nối ESC"],23,RED)
    s.note(1260,1010,780,["Chỉ dùng một pack LiPo 2S ở cổng 2S.", "Cổng 3S để trống; không sạc đồng thời 2 pack.", "Pin phải có giắc cân bằng phù hợp.", "Dòng sạc B3 phải nằm trong mức pin cho phép."],AMBER,"#fff8ea",23)
    s.node("OLD","stock_board",130,950,210,210)
    s.label(380,1050,["XL1986RT: cất riêng sau khi thay chức năng.", "Không nối vào mạng mới trên ba tờ này.", "B3 chỉ sạc pin, không cấp nguồn vận hành xe."],23,MUTED)
    s.label(95,1292,"Các ký hiệu B−/BM/B+ mô tả chức năng; không suy ra thứ tự lỗ cắm từ góc nhìn minh họa.",23,MUTED)
    return s.save("03-charging.svg")


def spec():
    gpio={"ESC_CTRL":4,"SERVO_CTRL":5, **{net: pin for net, _, _, pin, _ in BUS_SIGNALS},
          **{net: pin for net, _, _, pin, _ in FEEDBACK_SIGNALS}}
    return {
        "schema_version":2,
        "revision":WIRING_REVISION,
        "status":"sensor_communication_bench_verified_not_vehicle_certified",
        "date":"-".join(reversed(DESIGN_DATE.split("/"))),
        "catalog_component_kinds":list(CATALOG_KINDS),
        "catalog_component_count":len(CATALOG_KINDS),
        "architecture":{
            "status":"target_not_distributed_implementation",
            "laptop":["AI on four camera streams","fusion","parking slot selection","trajectory planning"],
            "pi":["onboard sensor acquisition","local measured localization","local trajectory tracking","local obstacle stop"],
            "esp32":["ESC/servo PWM outputs (bench-tested 2026-11-25; disabled in current sensor-only firmware)","MT6701 communication tested; magnet/mount/calibration pending; steering angle inferred from servo pulse","four VL53L1X near-field ranges (communication bench-tested)","expired-command watchdog"],
            "link":"Wi-Fi LAN; 4G optional remote access later",
            "laptop_to_pi":"trajectory and explicit run confirmation, not per-tick steering",
            "pi_to_laptop":"four camera streams, scans, new measured pose, telemetry/status",
            "ai_direct_actuator_control":False,
            "stop_conditions":["unsafe obstacle corridor","stale sensor/pose/trajectory","lost laptop link","expired Pi command or lost USB to ESP32"],
            "automatic_restart":False,
            "restart":"stop; measure new pose; laptop replans; explicit new run confirmation",
            "current_code":"simulation; LiDAR slot finding and UI slot picking; Pi trajectory tracking not implemented; current ESP32 uses sensor-only GPIO21/GPIO2 trial with PWM disabled; all six sensors responded in bench telemetry on 2026-12-02",
        },
        "reference_board":"ESP32-S3-DevKitC-1 N16R8",
        "onboard_computer":{"model":"Raspberry Pi 4 Model B","ram_gb":8,"microSD_gb":64,"hardware_tested":True},
        "feedback_sensors":{
            "ENC":{"chip":"MT6701","role":"wheel/drivetrain speed and distance","module_pins":["VDD","GND","Analog/PWM","SCL","SDA"],"wired":True,"bench_communication_verified":True,"mounted_and_calibrated":False,"interface":"I2C controller 1","address_default_7bit":"0x06","note":"separate bus; no A/B/MODE/Z pins; magnet not fitted"},
            "IMU":{"chip":"BNO085","board":"GY-BNO08X","module_pins":["VCC","GND","SCL","SDA","ADO","CS","INT","RST","PS1","PS0"],"wired":True,"bench_communication_verified":True,"mounted_and_calibrated":False,"interface":"SPI mode 3","note":"SCL=SCK, SDA=MISO, ADO=MOSI, PS1=3V3, PS0=WAKE"},
            **{t: {"chip":"VL53L1X","role":TOF_ROLES[t],"module_pins":["VIN","GND","SCL","SDA","GPIO1","XSHUT"],
                   "wired":True,"bench_communication_verified":True,"mounted_and_calibrated":False,
                   "interface":"I2C controller 0","address_default_7bit":"0x29",
                   "address_runtime_7bit":f"0x{0x30+i:02x}","xshut":f"GPIO{TOF_XSHUT_GPIO[t]}" if t in TOF_XSHUT_GPIO else "3V3 (current tested wiring)",
                   "note":"GPIO1 interrupt not connected; front LOW/Hi-Z with verified pull-up" if t == "TOF1" else "GPIO1 interrupt not connected"}
               for i,t in enumerate(TOF_IDS)},
        },
        "bench_evidence":{"date":"2026-12-02","telemetry_frames":200,"rate_hz":20,
                          "missed_frames":0,"communication_errors":0,"all_sensors_responded":True,
                          "scope":"communication only; ToF left 33-39 mm below usable range, MT6701 magnet not fitted; no run authorization"},
        "proposed_gpio":gpio,
        "firmware_pwm_env":"esp32s3_16mb_pwm: ESC GPIO4, servo GPIO5",
        "components":{
            "PC":"laptop","HUB":"usb_hub","CAM1":"camera","CAM2":"camera","CAM3":"camera","CAM4":"camera",
            "ESP":"esp32","C1":"lidar","ADAPTER":"lidar_adapter","BAT":"battery2s","ESC":"esc1060",
            "MOTOR":"motor280","SERVO":"servo","ENC":"mt6701","IMU":"bno085","B3":"b3_charger",
            **{t:"vl53l1x" for t in TOF_IDS},
            "PI":"raspberry_pi","PSPI":"pi_supply","PSHUB":"hub_supply",
        },
        "operating_nets":[
            {"id":"BAT_PLUS","endpoints":["BAT.plus","ESC.battery_plus","PSPI.vin_plus","PSHUB.vin_plus"],"voltage":"2S: nominal 7.4V, max 8.4V","continuation":"P3+; separate power branches; input range/load/wiring not verified"},
            {"id":"BAT_MINUS","endpoints":["BAT.minus","ESC.battery_minus","PSPI.vin_minus","PSHUB.vin_minus"],"voltage":"battery return","continuation":"P3-; power currents return on rated power harness, not ESP32"},
            {"id":"PI_5V","endpoints":["PSPI.vout_plus","PI.power_5v"],"voltage":"5.1V regulated USB-C supply for Pi 4; recommended 3A","condition":"select converter rated for full 2S range and Pi+C1+ESP USB loads; correct power connector/cable and USB-C negotiation if required; not BEC 6V"},
            {"id":"PI_RETURN","endpoints":["PSPI.vout_minus","PI.power_gnd"],"voltage":"return in Pi power cable"},
            {"id":"HUB_DC","endpoints":["PSHUB.vout_plus","HUB.dc_plus"],"voltage":"as specified by selected powered hub, not assumed","condition":"hub must support dedicated DC input; confirm polarity/current for four cameras and no upstream VBUS backfeed to Pi"},
            {"id":"HUB_RETURN","endpoints":["PSHUB.vout_minus","HUB.dc_minus"],"voltage":"return in hub DC power cable"},
            {"id":"GND","endpoints":["ESP.gnd","ESC.gnd","SERVO.gnd",*FEEDBACK_GROUND],"voltage":"common signal reference; servo power return directly to ESC/BEC, not through ESP32"},
            {"id":"SENSOR_3V3","endpoints":["ESP.v3v3",*FEEDBACK_POWER],"voltage":3.3,"condition":"verify module VCC/logic rating and ESP32 regulator load; never connect BEC or 5V"},
            *({"id":net,"endpoints":[f"ESP.{port}",sensor],"gpio":pin,
               "voltage":"LOW/Hi-Z release to verified module pull-up; no push-pull HIGH" if net == "TOF1_XSHUT" else "3.3V logic"}
              for net,port,sensor,pin,_ in FEEDBACK_SIGNALS),
            *({"id":net,"endpoints":[f"ESP.{port}",*(f"{t}.{pin_name}" for t in TOF_IDS)],"gpio":pin,"voltage":"3.3V logic",
               "bus":"I2C controller 0, four VL53L1X (0x29 at power-up; #4 re-addressed to 0x33 first, #1-#3 assigned 0x30-0x32 via XSHUT)"}
              for net,port,pin_name,pin,_ in BUS_SIGNALS),
            {"id":"MOTOR_A","endpoints":["ESC.motor_a","MOTOR.a"],"voltage":"switched motor output; NOT logic GND"},
            {"id":"MOTOR_B","endpoints":["ESC.motor_b","MOTOR.b"],"voltage":"switched motor output; NOT logic GND"},
            {"id":"ESC_CTRL","endpoints":["ESP.esc_pwm","ESC.signal"],"gpio":4,"condition":"bench-tested 2026-11-25, throttle limited to 1375-1625 us"},
            {"id":"SERVO_CTRL","endpoints":["ESP.servo_pwm","SERVO.signal"],"gpio":5,"condition":"bench-tested 2026-11-25, servo limited to 1200-1800 us"},
            {"id":"V_SERVO","endpoints":["ESC.bec_plus","SERVO.vplus"],"voltage":6.0,"reference_current_a":3.0,"condition":"servo ran on the ESC 6V BEC on the bench 2026-11-24; no parallel supply; never to ESP32 rails or GPIO"},
        ],
        "usb_links":[["PI.usb1","ESP.usb_native"],["PI.usb2","HUB.upstream"],["PI.usb3","ADAPTER.usb"],
                     *[[f"HUB.usb{i}",f"CAM{i}.usb"] for i in range(1,5)]],
        "sensor_cable_links":[["ADAPTER.lidar","C1.connector"]],
        "wireless_links":[{"endpoints":["PC.wifi","PI.wifi"],"medium":"Wi-Fi LAN","electrical_wire":False}],
        "unwired_components":[],
        "bench_communication_verified_components":["ENC","IMU",*TOF_IDS],
        "physically_unverified_components":["ENC","IMU",*TOF_IDS], # not yet fully mounted/calibrated for driving
        "not_connected_ports":list(NOT_CONNECTED),
        "conditional_pullups":[
            {"nets":["ENC_SDA","ENC_SCL"],"to":"SENSOR_3V3","ohms_each":4700,"condition":"MT6701 bus 1: provide one effective pull-up per line; inspect onboard resistors first"},
            {"nets":["I2C0_SDA","I2C0_SCL"],"to":"SENSOR_3V3","ohms_each":"module pull-ups in parallel","condition":"VL53L1X breakouts usually carry pull-ups; four in parallel must stay >= about 2 kOhm, remove extras if lower"},
            {"nets":["IMU_WAKE","IMU_CS","IMU_RST"],"to":"SENSOR_3V3","ohms_each":10000,"condition":"if not already pulled high on module; PS0 and PS1 high through first INT assertion after reset, then PS0 GPIO for wake"},
        ],
        "internal_links_to_verify":[
            {"endpoints":["ESC.battery_minus","ESC.gnd"],"condition":"ESC signal ground and battery return share the reference; verify actual ESC before wiring"},
            {"endpoints":["PSPI.vin_minus","PSPI.vout_minus"],"condition":"select non-isolated converter; verify common return"},
            {"endpoints":["PSHUB.vin_minus","PSHUB.vout_minus"],"condition":"select non-isolated converter; verify common return"},
            {"endpoints":["PI.power_gnd","ESP.gnd","HUB.dc_minus"],"condition":"common reference via USB grounds; never use signal cable for motor/servo load return; verify hub does not backfeed Pi VBUS"},
        ],
        "charging_nets":[{"id":p,"endpoints":["B3."+p,"BAT."+p]} for p in ("balance_minus","balance_mid","balance_plus")],
        "charging_requirements":["battery disconnected from ESC and all vehicle loads","only one battery","B3 2S port only; 3S empty","main T contacts insulated"],
        "omitted_by_user":["emergency_stop","independent_motor_power_cutoff","additional_fuse"],
        "deferred":["MT6701 on steering (angle inferred from servo pulse)"],
        "unverified":["Pi 4 USB-C supply, cable, voltage drop and USB total load (1.2A limit)","hub model, DC input rating and upstream VBUS backfeed prevention","2S branch harness, converter input range/load transients, voltage drop and heat","four-camera USB/Wi-Fi bandwidth and timestamps","servo load current on the floor (bench only so far)","sensor module supply/pull-up electrical margins, mounting, distance/speed/orientation calibration and full system timing; communication only tested","adapter mating/polarity and motor stall current","firmware actuation and physical signal timing under full load"],
    }


def validate_spec(data):
    """Catch internal drawing/netlist contradictions; this is not hardware validation."""
    assert data["proposed_gpio"] == {"ESC_CTRL": 4, "SERVO_CTRL": 5, **{net: pin for net, _, _, pin, _ in BUS_SIGNALS},
                                     **{net: pin for net, _, _, pin, _ in FEEDBACK_SIGNALS}}
    assert len(set(data["proposed_gpio"].values())) == len(data["proposed_gpio"])
    assert not set(data["proposed_gpio"].values()) & {0, 3, 19, 20, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 45, 46}
    for net in [*data["operating_nets"],*data["charging_nets"],*data["wireless_links"],
                *data["internal_links_to_verify"],
                *({"endpoints":x} for x in data["usb_links"]+data["sensor_cable_links"])]:
        for endpoint in net["endpoints"]:
            name,port=endpoint.split(".")
            assert port in PORT_SPECS[data["components"][name]],endpoint
    endpoints=[p for n in data["operating_nets"] for p in n["endpoints"]]
    assert "VS" not in data["components"]
    assert data["catalog_component_count"] == len(set(data["catalog_component_kinds"])) == len(CATALOG_KINDS)
    assert all(not p.startswith("PC.") for link in data["usb_links"] for p in link)
    assert ["PI.usb1","ESP.usb_native"] in data["usb_links"]
    assert ["PI.usb2","HUB.upstream"] in data["usb_links"]
    assert ["PI.usb3","ADAPTER.usb"] in data["usb_links"]
    assert len(data["usb_links"]) == 7
    assert data["sensor_cable_links"] == [["ADAPTER.lidar","C1.connector"]]
    assert data["wireless_links"][0]["endpoints"] == ["PC.wifi","PI.wifi"]
    assert not data["architecture"]["automatic_restart"]
    assert "STEER" not in data["components"]
    assert all(data["components"][t] == "vl53l1x" for t in TOF_IDS)
    assert data["components"]["ENC"] == "mt6701"
    assert data["components"]["IMU"] == "bno085"
    assert data["onboard_computer"]["ram_gb"] == 8
    assert data["onboard_computer"]["microSD_gb"] == 64
    assert not data["unwired_components"]
    assert all(sensor["wired"] and sensor["bench_communication_verified"] and not sensor["mounted_and_calibrated"]
               for sensor in data["feedback_sensors"].values())
    nets = {net["id"]: net for net in data["operating_nets"]}
    assert set(nets["SENSOR_3V3"]["endpoints"]) == {"ESP.v3v3", *FEEDBACK_POWER}
    assert set(FEEDBACK_GROUND) <= set(nets["GND"]["endpoints"])
    for net, port, sensor, pin, _ in FEEDBACK_SIGNALS:
        assert nets[net]["endpoints"] == [f"ESP.{port}", sensor]
        assert nets[net]["gpio"] == pin
        assert PORT_SPECS["esp32"][port]["label"] == f"GPIO{pin}"
    for name in ("ENC", "IMU", *TOF_IDS):
        assert {f"{name}.{p}" for p in PORT_SPECS[data["components"][name]]} == {
            p for p in endpoints + data["not_connected_ports"] if p.startswith(name + ".")
        }
    assert not set(data["not_connected_ports"]) & set(endpoints)
    assert set(PORT_SPECS["mt6701"]) == {"vdd", "gnd", "out", "scl", "sda"}
    assert set(PORT_SPECS["vl53l1x"]) == {"vin", "gnd", "scl", "sda", "gpio1", "xshut"}
    for net, port, pin_name, pin, _ in BUS_SIGNALS:
        assert nets[net]["endpoints"] == [f"ESP.{port}", *(f"{t}.{pin_name}" for t in TOF_IDS)]
        assert PORT_SPECS["esp32"][port]["label"] == f"GPIO{pin}"
    assert len(endpoints) == len(set(endpoints)), "A port must not bridge different operating nets"
    assert "BAT.balance_mid" not in endpoints
    servo_power = next(n for n in data["operating_nets"] if n["id"]=="V_SERVO")
    assert servo_power["voltage"] == 6.0
    assert set(servo_power["endpoints"]) == {"ESC.bec_plus", "SERVO.vplus"}
    assert set(next(n for n in data["operating_nets"] if n["id"]=="ESC_CTRL")["endpoints"]) == {"ESP.esc_pwm", "ESC.signal"}
    assert set(next(n for n in data["operating_nets"] if n["id"]=="SERVO_CTRL")["endpoints"]) == {"ESP.servo_pwm", "SERVO.signal"}
    assert set(next(n for n in data["operating_nets"] if n["id"]=="MOTOR_A")["endpoints"])=={"ESC.motor_a","MOTOR.a"}
    assert all(not p.startswith("ESP.") for n in data["charging_nets"] for p in n["endpoints"])


def main():
    data=spec()
    validate_spec(data)
    (OUT/"wiring_spec.json").write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    paths=[system_sheet(),signal_sheet(),charge_sheet()]
    print(json.dumps({"generated":[p.name for p in paths],"netlist_internal_checks":"passed","hardware_verified":False},ensure_ascii=False))


if __name__=="__main__":
    main()
