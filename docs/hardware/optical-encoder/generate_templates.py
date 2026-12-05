"""Generate the 20-pair reflective encoder print sheet (A4, actual-size mm).

Run: uv run --no-project --with reportlab python generate_templates.py
The SVG uses true mm units; the PDF embeds a TrueType font for Vietnamese.
No physical wheel dimensions other than candidate annuli are assumed.
"""

from __future__ import annotations

import html
import math
import os
from pathlib import Path

from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas


OUT = Path(__file__).resolve().parent
PAGE_W, PAGE_H = 210.0, 297.0
PAIRS = 20
HALF_ANGLE = 360 / (PAIRS * 2)
TRACK_HALF_W = 4.0
RINGS = ((58, 76, 15), (152, 76, 20), (58, 155, 25), (152, 155, 30))


def rad(deg: float) -> float:
    return math.radians(deg)


def polar(cx: float, cy: float, r: float, angle: float) -> tuple[float, float]:
    return cx + r * math.cos(rad(angle)), cy + r * math.sin(rad(angle))


def arc_controls(cx: float, cy: float, r: float, a: float, b: float):
    """Cubic approximation of a short circular arc; angles are SVG y-down."""
    p = polar(cx, cy, r, a)
    q = polar(cx, cy, r, b)
    k = 4 / 3 * math.tan(rad(b - a) / 4) * r
    return (
        (p[0] - k * math.sin(rad(a)), p[1] + k * math.cos(rad(a))),
        (q[0] + k * math.sin(rad(b)), q[1] - k * math.cos(rad(b))),
        q,
    )


def svg_sector(cx, cy, ri, ro, a, b):
    p0 = polar(cx, cy, ro, a)
    p1 = polar(cx, cy, ro, b)
    p2 = polar(cx, cy, ri, b)
    p3 = polar(cx, cy, ri, a)
    xy = lambda p: f"{p[0]:.6f} {p[1]:.6f}"
    return (
        f'<path fill="#000" d="M {xy(p0)} A {ro:g} {ro:g} 0 0 1 {xy(p1)} '
        f'L {xy(p2)} A {ri:g} {ri:g} 0 0 0 {xy(p3)} Z"/>'
    )


class SvgSheet:
    def __init__(self):
        self.elements = [
            '<svg xmlns="http://www.w3.org/2000/svg" width="210mm" height="297mm" '
            'viewBox="0 0 210 297" role="img">',
            '<title>Vòng encoder quang MN300, 20 cặp, A4 1:1</title>',
            '<rect width="210" height="297" fill="white"/>',
            '<g fill="black" font-family="Arial, Liberation Sans, sans-serif">',
        ]

    def text(self, x, y, string, size=3.2, bold=False, align="left"):
        self.elements.append(
            f'<text x="{x}" y="{y}" font-size="{size}" '
            f'font-weight="{"bold" if bold else "normal"}" '
            f'text-anchor="{"middle" if align == "center" else "start"}">'
            f'{html.escape(string)}</text>'
        )

    def line(self, x1, y1, x2, y2, width=0.22, color="#444444", dash=False):
        self.elements.append(
            f'<path d="M {x1} {y1} L {x2} {y2}" fill="none" stroke="{color}" '
            f'stroke-width="{width}"' + (' stroke-dasharray="1.1 0.8"' if dash else '') + '/>'
        )

    def circle(self, x, y, r, color="#888888", width=0.15, dash=False):
        self.elements.append(
            f'<circle cx="{x}" cy="{y}" r="{r}" fill="none" stroke="{color}" '
            f'stroke-width="{width}"' + (' stroke-dasharray="1.1 0.8"' if dash else '') + '/>'
        )

    def sector(self, x, y, ri, ro, a, b):
        self.elements.append(svg_sector(x, y, ri, ro, a, b))

    def save(self, path):
        path.write_text("\n".join(self.elements + ["</g>", "</svg>"]) + "\n", encoding="utf-8")


class PdfSheet:
    def __init__(self, path):
        font_dirs = [
            Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts",
            Path("/usr/share/fonts/truetype/liberation2"),
            Path("/usr/share/fonts/truetype/dejavu"),
        ]
        variants = [("arial.ttf", "arialbd.ttf"), ("LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf"),
                    ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf")]
        for directory, (regular, bold) in zip(font_dirs, variants):
            if (directory / regular).is_file() and (directory / bold).is_file():
                pdfmetrics.registerFont(TTFont("SheetRegular", str(directory / regular)))
                pdfmetrics.registerFont(TTFont("SheetBold", str(directory / bold)))
                break
        else:
            raise RuntimeError("A Unicode TrueType font with Vietnamese glyphs is required.")
        self.c = canvas.Canvas(str(path), pagesize=(PAGE_W*mm, PAGE_H*mm), invariant=1)
        self.c.setTitle("MN300 - 20-pair optical encoder rings, 1:1")

    @staticmethod
    def pt(x, y):
        return x*mm, (PAGE_H-y)*mm

    def text(self, x, y, string, size=3.2, bold=False, align="left"):
        self.c.setFillColorRGB(0, 0, 0)
        self.c.setFont("SheetBold" if bold else "SheetRegular", size*mm)
        draw = self.c.drawCentredString if align == "center" else self.c.drawString
        draw(*self.pt(x, y), string)

    def line(self, x1, y1, x2, y2, width=0.22, color="#444444", dash=False):
        self.c.saveState()
        self.c.setStrokeColor(color)
        self.c.setLineWidth(width*mm)
        if dash:
            self.c.setDash(1.1*mm, 0.8*mm)
        self.c.line(*self.pt(x1, y1), *self.pt(x2, y2))
        self.c.restoreState()

    def circle(self, x, y, r, color="#888888", width=0.15, dash=False):
        self.c.saveState()
        self.c.setStrokeColor(color)
        self.c.setLineWidth(width*mm)
        if dash:
            self.c.setDash(1.1*mm, 0.8*mm)
        self.c.circle(*self.pt(x, y), r*mm, stroke=1, fill=0)
        self.c.restoreState()

    def sector(self, x, y, ri, ro, a, b):
        path = self.c.beginPath()
        path.moveTo(*self.pt(*polar(x, y, ro, a)))
        u, v, q = arc_controls(x, y, ro, a, b)
        path.curveTo(*self.pt(*u), *self.pt(*v), *self.pt(*q))
        path.lineTo(*self.pt(*polar(x, y, ri, b)))
        u, v, q = arc_controls(x, y, ri, b, a)
        path.curveTo(*self.pt(*u), *self.pt(*v), *self.pt(*q))
        path.close()
        self.c.setFillColorRGB(0, 0, 0)
        self.c.drawPath(path, stroke=0, fill=1)

    def save(self, _path=None):
        self.c.showPage()
        self.c.save()


def layout(sheet):
    sheet.text(10, 13, "VÒNG ENCODER QUANG MN300 - 20 CẶP", 5.3, bold=True)
    sheet.text(10, 21, "A4 • In 100% / Actual size • Không Fit to page • Giấy trắng mờ", 3.3, bold=True)
    sheet.text(10, 27.5, "Chọn vòng vừa mặt vành phẳng đo thực tế; Ø74 mm là đường kính lốp giả định, KHÔNG phải mặt vành.", 2.9)
    sheet.text(10, 33, "Cắt theo 2 đường tròn mảnh; không tô thêm vạch giữa vòng. Tâm dấu + dùng căn đồng tâm bánh.", 2.9)

    for x, y, r in RINGS:
        ri, ro = r-TRACK_HALF_W, r+TRACK_HALF_W
        for pair in range(PAIRS):
            a = -90 + pair*2*HALF_ANGLE
            sheet.sector(x, y, ri, ro, a, a+HALF_ANGLE)
        sheet.circle(x, y, ro)
        sheet.circle(x, y, ri)
        sheet.line(x-3, y, x+3, y, color="#999999", dash=True)
        sheet.line(x, y-3, x, y+3, color="#999999", dash=True)
        label_y = 108 if y < 100 else 195
        sheet.text(x, label_y, f"Ø ngoài {2*ro:g} / Ø trong {2*ri:g} mm", 3.2, bold=True, align="center")
        sheet.text(x, label_y+5.0, f"Bán kính đọc R = {r:g} mm | mỗi vạch ~{math.pi*r/PAIRS:.2f} mm", 2.9, align="center")

    sheet.line(10, 207, 200, 207, color="#999999")
    sheet.text(10, 215, "GÁ HAI MẮT ĐỌC A/B", 3.7, bold=True)
    sheet.text(10, 221, "Hai mắt cùng bán kính R, cùng nhìn mặt sọc. Chu kỳ góc 18°, cách nhau bội số lẻ của 4,5°.", 2.9)
    sheet.text(10, 226.5, "Ví dụ 40,5° hoặc 49,5° tùy kích thước module; quay bánh bằng tay để xác nhận thứ tự AB.", 2.9)
    sheet.text(10, 232, "Không dùng mặt lốp cao su; gắn vòng lên mặt phẳng quay cùng bánh, không để cạ gầm hoặc lốp.", 2.9)
    sheet.text(10, 241, "KIỂM TỶ LỆ IN", 3.6, bold=True)
    sheet.text(10, 246.5, "Hai vạch đầu-cuối dưới đây phải cách đúng 100 mm; nếu sai, in lại ở Actual size.", 2.9)
    # Endpoints are precisely 100 mm apart (tick center to tick center).
    sheet.line(10, 256, 110, 256, width=0.35, color="#000000")
    for i in range(11):
        x = 10+10*i
        d = 3 if i in (0, 10) else 1.5
        sheet.line(x, 256-d, x, 256+d, width=0.25, color="#000000")
    sheet.text(10, 265, "0", 2.8, align="center")
    sheet.text(110, 265, "100 mm", 2.8, align="center")
    sheet.line(183, 250, 183, 270, width=0.25, color="#000000")
    sheet.line(180, 250, 186, 250, width=0.25, color="#000000")
    sheet.line(180, 270, 186, 270, width=0.25, color="#000000")
    sheet.text(187, 261, "20 mm", 2.8)
    sheet.text(10, 278, "20 cặp trắng/đen = 40 vạch = 80 cạnh/vòng (giải mã A/B x4).", 3.0, bold=True)
    sheet.text(10, 284, "Chỉ dùng sau khi thử tín hiệu, đếm đủ cạnh mỗi vòng và hiệu chuẩn lăn xe. Chưa phải kích thước gá đã đo.", 2.8)


def main():
    svg_path = OUT / "vong-encoder-20cap-A4.svg"
    pdf_path = OUT / "vong-encoder-20cap-A4.pdf"
    svg = SvgSheet()
    layout(svg)
    svg.save(svg_path)
    pdf = PdfSheet(pdf_path)
    layout(pdf)
    pdf.save()


if __name__ == "__main__":
    main()
