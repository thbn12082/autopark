"""Gá LiDAR C1 và bốn camera trên xe MN300."""
import json, math, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RIG = json.loads((ROOT / "configs/rig/camera_rig_extrinsics_v1.json").read_text(encoding="utf8"))
LIDAR = json.loads((ROOT / "configs/dinh_vi_lidar_v0.json").read_text(encoding="utf8"))["mount"]

S, CX, CY = 2.6, 640, 470          # px/mm, gốc O (tâm trục sau) trên ảnh
W, H = 1720, 1010
BLUE, ORANGE, DARK, GREY = '#1565c0', '#e8710a', '#263238', '#78909c'


def P(x, y):
    return CX + x * S, CY - y * S


out = []
a = out.append
a(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
  f'font-family="Segoe UI, Arial" font-size="22">')
a('<defs><pattern id="hatch" width="10" height="10" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
  f'<rect width="10" height="10" fill="#eceff1"/><line x1="0" y1="0" x2="0" y2="10" stroke="{GREY}" stroke-width="3"/>'
  '</pattern>'
  f'<marker id="arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
  f'<path d="M0,0 L10,5 L0,10 z" fill="{BLUE}"/></marker></defs>')
a(f'<rect width="{W}" height="{H}" fill="white"/>')

# ---- vùng mù chữ X của camera ở 4 góc (minh họa) ----
corners = [(247, 80, 45), (247, -80, -45), (-47, 80, 135), (-47, -80, -135)]
for x, y, ang in corners:
    x0, y0 = P(x, y)
    pts = [(x0, y0)]
    for d in (-9, 9):
        t = math.radians(ang + d)
        pts.append((x0 + 150 * math.cos(t), y0 - 150 * math.sin(t)))
    a('<polygon points="' + ' '.join(f'{u:.1f},{v:.1f}' for u, v in pts) +
      f'" fill="url(#hatch)" stroke="{GREY}" stroke-width="1.5" opacity="0.9"/>')

# ---- thân xe, bánh, mốc ----
bx0, by0 = P(-47, 80)
bx1, by1 = P(247, -80)
for wx in (0, 210):
    for side in (1, -1):
        cxw, cyw = P(wx, side * 80)
        a(f'<rect x="{cxw - 80}" y="{cyw - 22}" width="160" height="44" rx="6" fill="#757575"/>')
a(f'<rect x="{bx0}" y="{by0}" width="{bx1 - bx0}" height="{by1 - by0}" rx="22" fill="#eceff1" '
  f'stroke="{DARK}" stroke-width="3"/>')
ox, oy = P(0, 0)
a(f'<line x1="{bx0 - 30}" y1="{oy}" x2="{bx1 + 30}" y2="{oy}" stroke="{GREY}" stroke-dasharray="8 6"/>')
a(f'<line x1="{ox}" y1="{by0 - 40}" x2="{ox}" y2="{by1 + 40}" stroke="{GREY}" stroke-dasharray="8 6"/>')
a(f'<circle cx="{ox}" cy="{oy}" r="6" fill="{BLUE}"/>')
a(f'<text x="{ox + 12}" y="{oy + 30}" fill="{DARK}" font-size="20">O · tâm trục sau</text>')

# ---- LiDAR C1 ----
lx, ly = P(1000*LIDAR["x_m"], 1000*LIDAR["y_m"])
a(f'<circle cx="{lx}" cy="{ly}" r="26" fill="white" stroke="{DARK}" stroke-width="3"/>')
a(f'<circle cx="{lx}" cy="{ly}" r="7" fill="{DARK}"/>')
a(f'<text x="{lx - 40}" y="{ly - 4}" text-anchor="end" fill="{DARK}" font-weight="600">LiDAR C1</text>')
a(f'<text x="{lx - 40}" y="{ly + 22}" text-anchor="end" fill="{DARK}" font-size="18">quét ngang ở 16 cm</text>')

# ---- camera ----
cams = [(int(k), c["direction"], c["position_m"][0]*1000, c["position_m"][1]*1000,
         c["angles_deg_derived"]["yaw_deg"]) for k,c in RIG["cameras"].items()]
for n, name, x, y, yaw in cams:
    x0, y0 = P(x, y)
    t = math.radians(yaw)
    a(f'<line x1="{x0}" y1="{y0}" x2="{x0 + 70 * math.cos(t):.1f}" y2="{y0 - 70 * math.sin(t):.1f}" '
      f'stroke="{BLUE}" stroke-width="5" marker-end="url(#arr)"/>')
    a(f'<rect x="{x0 - 18}" y="{y0 - 14}" width="36" height="28" rx="6" fill="white" stroke="{BLUE}" stroke-width="3"/>')
    a(f'<circle cx="{x0}" cy="{y0}" r="6" fill="{BLUE}"/>')

# ---- nhãn camera ----
a(f'<text x="{P(105, 80)[0] + 25}" y="{P(105, 80)[1] - 55}" fill="{BLUE}" font-weight="600">Camera 3 – trái</text>')
a(f'<text x="{P(105, -80)[0] + 25}" y="{P(105, -80)[1] + 72}" fill="{BLUE}" font-weight="600">Camera 4 – phải</text>')
a(f'<text x="{P(265, 0)[0] - 30}" y="{P(265, 0)[1] - 80}" fill="{BLUE}" font-weight="600">Camera 1 – trước</text>')
a(f'<text x="{P(-64, 0)[0] + 30}" y="{P(-64, 0)[1] - 80}" text-anchor="end" fill="{BLUE}" font-weight="600">Camera 2 – sau</text>')

a(f'<text x="45" y="730" fill="{DARK}">BNO085 đo chuyển động quay của thân xe.</text>')
a(f'<text x="{W - 40}" y="50" text-anchor="end" fill="{DARK}">Đầu xe →</text>')
a(f'<text x="40" y="50" fill="{DARK}" font-size="20">Trái xe (+y) ↑</text>')

# ---- chú giải ----
ly0 = H - 70
a(f'<rect x="560" y="{ly0 - 22}" width="34" height="26" fill="url(#hatch)" stroke="{GREY}"/>')
a(f'<text x="604" y="{ly0}" fill="{DARK}" font-size="19">Vùng mù chữ X của camera (LaMa chỉ vẽ bù để xem)</text>')
a(f'<line x1="1090" y1="{ly0 - 9}" x2="1130" y2="{ly0 - 9}" stroke="{BLUE}" stroke-width="5" marker-end="url(#arr)"/>')
a(f'<text x="1142" y="{ly0}" fill="{DARK}" font-size="19">Hướng camera mắt cá</text>')
a(f'<text x="40" y="{H - 28}" fill="{GREY}" font-size="17">Thân xe 294 × 160 mm. Vật nằm dưới mặt quét 16 cm có thể bị bỏ sót cả khi tiến và lùi.</text>')
a('</svg>')
open(sys.argv[1], 'w', encoding='utf-8').write('\n'.join(out))
