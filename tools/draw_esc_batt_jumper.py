"""Vẽ minh họa kỹ thuật thay mũ BATT bằng dây cái–cái; không chọn loại pin thay người dùng."""
from pathlib import Path
import math
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs/images/diagnostics/esc1060-batt-dupont-v2.png'
W, H, S = 1800, 1320, 2
im = Image.new('RGB', (W*S, H*S), '#f4f7fb')
d = ImageDraw.Draw(im)
FONT = Path('C:/Windows/Fonts/segoeui.ttf')
BOLD = Path('C:/Windows/Fonts/segoeuib.ttf')

def box(xy, fill, outline=None, width=1, radius=0):
    d.rounded_rectangle(tuple(round(v*S) for v in xy), radius=radius*S,
                        fill=fill, outline=outline, width=width*S)

def line(points, color, width=2):
    d.line([(round(x*S), round(y*S)) for x,y in points], fill=color, width=width*S, joint='curve')

def txt(x, y, text, size=28, color='#193047', bold=False, anchor='la'):
    font=ImageFont.truetype(str(BOLD if bold else FONT),size*S)
    d.text((round(x*S),round(y*S)),text,font=font,fill=color,anchor=anchor)

def arrow(x1,y1,x2,y2,color='#61758a'):
    line([(x1,y1),(x2,y2)],color,3)
    angle=math.atan2(y2-y1,x2-x1)
    for offset in (-.5,.5):
        line([(x2,y2),(x2-13*math.cos(angle+offset),y2-13*math.sin(angle+offset))],color,3)

def loop_wire(x1,x2,top,color):
    # Một dây liên tục nối hai đầu cái, không có nhánh tới nguồn/GPIO.
    points=[]
    for i in range(101):
        t=i/100
        x=(1-t)**3*x1+3*(1-t)**2*t*x1+3*(1-t)*t*t*x2+t**3*x2
        y=(1-t)**3*top+3*(1-t)**2*t*(top-150)+3*(1-t)*t*t*(top-150)+t**3*top
        points.append((x,y))
    line(points,'#ffffff',17)
    line(points,color,11)

def socket(x,top,bottom):
    # Vỏ đầu cái che chân được nối; lỗ tiếp xúc hướng xuống chân kim loại.
    box((x-28,top,x+28,bottom),'#263444','#101c28',2,5)
    box((x-19,top+12,x+19,top+32),'#536579',radius=3)
    line([(x-18,top+42),(x-18,bottom-10)],'#64768a',3)
    box((x-12,bottom-13,x+12,bottom),'#0d1925',radius=2)

def header(x,y,selected=(),wire_color='#df8118'):
    xs=[x,x+155,x+310]
    box((x-57,y-14,x+367,y+77),'#dce5ee','#afbdcb',2,10)
    box((x-57,y+62,x+367,y+77),'#c5d0dc',radius=6)
    for i,px in enumerate(xs,1):
        box((px-13,y+7,px+13,y+45),'#d4a33d','#8f6b24',2,2)
        box((px-13,y+4,px+13,y+12),'#f8d985','#9f7e31',1,2)
        txt(px,y+88,str(i),25,anchor='ma',bold=True)
    if selected:
        a,b=[xs[i-1] for i in selected]
        top=y-68; bottom=y+49
        loop_wire(a,b,top,wire_color)
        socket(a,top,bottom);socket(b,top,bottom)
    return xs

txt(64,34,'THAY MŨ JUMPER BATT BẰNG 1 DÂY',49,bold=True)
txt(64,105,'Dây Dupont cái–cái: hai đầu đều là lỗ cắm, nối hai chân trên cùng hàng BATT.',29)
box((64,162,1736,236),'#fff0cd','#e9c16b',2,12)
txt(91,178,'ESC TẮT  •  Đối chiếu đúng nhãn: MODE ở trên, BATT ở dưới theo sơ đồ hãng.',29,bold=True)

for left,chem,pair,color,which in (
    (64,'LiPo',(1,2),'#168674','HAI CHÂN BÊN TRÁI'),
    (930,'NiMH',(2,3),'#2d69b5','HAI CHÂN BÊN PHẢI'),
):
    box((left,268,left+806,1010),'#ffffff','#d5e0eb',2,20)
    box((left+25,292,left+781,369),'#eaf5f1' if chem=='LiPo' else '#eaf1fb',radius=12)
    txt(left+46,302,f'CHỈ KHI NHÃN PIN GHI {chem}',34,color,bold=True)
    txt(left+45,404,'MODE',31,bold=True)
    header(left+296,401)
    txt(left+45,461,'Để trống',25,color='#63788b')
    txt(left+45,497,'(F/R)',24,color='#63788b')
    txt(left+45,579,'1 dây',27,color,bold=True)
    txt(left+45,615,'cái–cái',27,color,bold=True)
    first=left+296+(pair[0]-1)*155
    arrow(left+185,635,first-12,610,color)
    txt(left+45,692,'BATT',35,bold=True)
    xs=header(left+296,717,pair,color)
    unused=3 if chem=='LiPo' else 1
    px=xs[unused-1]
    label_x=left+680 if unused==3 else left+190
    txt(label_x,844,'Để trống',24,color='#63788b',anchor='ma')
    arrow(label_x,842,px+(18 if unused==3 else -18),775)
    txt(left+403,905,f'NỐI {pair[0]} ↔ {pair[1]}',38,color,bold=True,anchor='ma')
    txt(left+403,958,which,25,color,bold=True,anchor='ma')

box((64,1044,1736,1113),'#193047',radius=12)
txt(900,1057,'CHỈ CHỌN MỘT PHƯƠNG ÁN ĐÚNG LOẠI PIN',32,'#ffffff',bold=True,anchor='ma')
txt(73,1134,'1–2–3 là số minh họa. Không xác định trái/phải theo hướng cầm ESC bất kỳ.',27,bold=True)
txt(73,1179,'Không nối cả 3 chân; không nối sang MODE, GPIO, 3V3, 5V hoặc dây nguồn pin.',27)
txt(73,1224,'Pin ghi Li-ion / không rõ loại, hoặc nhãn chân không khớp hình: chưa nối, gửi ảnh để đối chiếu.',25,'#9d5c12',bold=True)
txt(73,1274,'QuicRun WP-1060 • Sơ đồ đối chiếu theo manual HW-SMA304DUL01, mục 03 • Hình phóng to, không theo tỷ lệ.',20,'#61758a')

OUT.parent.mkdir(parents=True,exist_ok=True)
if OUT.exists():raise FileExistsError('Không ghi đè hình đã có')
im.resize((W,H),Image.Resampling.LANCZOS).save(OUT)
print(OUT)
