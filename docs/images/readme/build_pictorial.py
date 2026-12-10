"""Current pictorial assembly sheets, matching the user's component-and-wire reference."""
from pathlib import Path
import sys, json, hashlib
ROOT=Path(__file__).resolve().parents[3]
OUT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'docs/hardware/wiring-v1'))
import build_wiring as base
from components import draw_component
from build_diagrams import config_pins,render


class Sheet(base.Sheet):
    def __init__(self,w,h,title,subtitle,index):
        super().__init__(w,h,title,subtitle,index,banner=False)
        self.overlays[0]=base.text(w-70,h-28,f'AutoPark · 10/12/2026 · Tờ {index}/2',21,base.MUTED,anchor='end')
    def save(self,name):
        old=base.OUT;base.OUT=OUT
        try:return super().save(name)
        finally:base.OUT=old
    def supply(self,name,x,y,w=190,h=94):
        self.drawings += [base.box(x,y,w,h,'#e7edf3','#758a9a',12),
                         base.box(x+14,y+18,32,h-36,'#213b4e','#213b4e',5),
                         base.text(x+58,y+33,name,20,base.INK,700),
                         base.text(x+58,y+60,'Nguồn riêng',16,base.MUTED)]


def signal_sheet():
    s=Sheet(2800,4550,'01 · LẮP DÂY CẢM BIẾN, PI VÀ CAMERA',
            'Đọc tên chân trên bo thực. Giao cắt không chấm = không nối; chấm tròn = nối điện.',1)
    s.background += [base.box(70,240,2660,730,'white','#d6e0e9',20),base.box(70,1030,2660,3400,'white','#d6e0e9',20)]
    s.node('PC','laptop',120,285,360,260)
    s.drawings[-1]=s.drawings[-1].replace('AI 4 camera · fusion · lập đường','Bản đồ · lập / bám đường')
    s.node('PI','raspberry_pi',850,285,400,277.78)
    s.node('HUB','usb_hub',1500,280,330,180,label='HUB USB · NGUỒN RIÊNG')
    for i,(x,y) in enumerate([(2000,280),(2450,280),(2000,650),(2450,650)],1):
        s.node(f'CAM{i}','camera',x,y,230,172.5,label=f'CAMERA USB {i}')
    s.node('C1','lidar',800,670,300,264)
    s.node('ADAPTER','lidar_adapter',1250,700,300,180)
    s.node('ESP','esp32',2080,2350,640,891.43,port_labels={'gnd':''})
    pc,pi=s.point('PC.wifi'),s.point('PI.wifi')
    s.wire('PC.wifi','PI.wifi',[(700,pc[1]),(700,pi[1])],base.USB,True,6)
    s.label(515,285,'Wi-Fi LAN',24,base.USB)
    s.label(505,445,['→ lệnh điều khiển','← ảnh, C1, số đo'],22,base.USB)
    pu,hu=s.point('PI.usb2'),s.point('HUB.upstream')
    s.wire('PI.usb2','HUB.upstream',[(1370,pu[1]),(1370,hu[1])],base.USB,width=8)
    s.label(1430,255,'USB hub → Pi',23,base.USB)
    vias={1:lambda a,b:[(1940,a[1]),(1940,b[1])],
          2:lambda a,b:[(1870,a[1]),(1870,245),(2400,245),(2400,b[1])],
          3:lambda a,b:[(1900,a[1]),(1900,b[1])],
          4:lambda a,b:[(1860,a[1]),(1860,920),(2400,920),(2400,b[1])]}
    for i in range(1,5):
        a,b=s.point(f'HUB.usb{i}'),s.point(f'CAM{i}.usb')
        s.wire(f'HUB.usb{i}',f'CAM{i}.usb',vias[i](a,b),base.USB,width=7)
    s.supply('PI',500,510)
    pp,pg=s.point('PI.power_5v'),s.point('PI.power_gnd')
    s.line([(690,544),(738,544),(738,pp[1]),pp],base.RED,width=5)
    s.line([(690,575),(770,575),(770,pg[1]),pg],base.GND,width=5)
    s.supply('HUB',1480,475,230,90)
    hp,hg=s.point('HUB.dc_plus'),s.point('HUB.dc_minus')
    s.line([hp,(hp[0],475)],base.RED,width=5);s.line([hg,(hg[0],475)],base.GND,width=5)
    s.note(1930,510,760,['4 camera → hub → Pi.','Nguồn hub không ghép dương với nguồn Pi.'],base.MUTED,'#f3f7fb',22)
    pu,au=s.point('PI.usb3'),s.point('ADAPTER.usb')
    s.wire('PI.usb3','ADAPTER.usb',[(1410,pu[1]),(1410,590),(1610,590),(1610,au[1])],base.USB,width=8)
    cp,al=s.point('C1.connector'),s.point('ADAPTER.lidar')
    s.wire('C1.connector','ADAPTER.lidar',[(1180,cp[1]),(1180,al[1])],base.USB,width=8)
    s.label(1140,900,'C1 dùng cáp + adapter USB nguyên bộ.',22,base.USB)
    pu,eu=s.point('PI.usb1'),s.point('ESP.usb_native')
    s.wire('PI.usb1','ESP.usb_native',[(1300,pu[1]),(1300,625),(45,625),(45,1015),(2755,1015),
                                     (2755,eu[1]+80),(eu[0],eu[1]+80)],base.USB,width=9)
    s.note(100,690,610,['Laptop: lập và bám đường.','Pi: thu và chuyển dữ liệu.','ESP32: đọc cảm biến, phát PWM.','Nguồn Pi qua cổng USB-C.'],base.MUTED,'#f3f7fb',25)
    s.label(80,990,'USB Pi ↔ ESP32: nguồn + dữ liệu. Cổng USB native/CDC; không cấp thêm BEC vào ESP32.',24,base.USB)
    s.label(100,1080,'BỐN ToF + MT6701 + BNO085 → CÙNG MỘT ESP32-S3',32,base.INK,700)
    s.label(100,1130,'Theo dây màu tới tên chân. Hình bo để nhận diện; kiểm chữ trên carrier trước khi đấu.',24,base.MUTED)
    mapping=json.loads((ROOT/'configs/tof_channels.json').read_text(encoding='utf-8'))
    role_names={'tof_front':'GIỮA MŨI','tof_rear':'GIỮA ĐUÔI','tof_left':'GÓC ĐUÔI TRÁI','tof_right':'GÓC ĐUÔI PHẢI'}
    roles={'TOF'+str(wire+1):role_names[key] for key,wire in zip(mapping['logical_order'],mapping['logical_to_wire'])}
    for i,name in enumerate(base.TOF_IDS):
        target=f'GPIO{base.TOF_XSHUT_GPIO[name]}' if name in base.TOF_XSHUT_GPIO else '3V3'
        s.node(name,'vl53l1x',115,1200+i*420,470,380,rotation=180,
               label=f'VL53L1X #{i+1} · {roles[name]} · 0x{0x30+i:02X}',subtitle=f'XSHUT → {target}')
    s.label(350,2880,'I²C0 chung: SDA GPIO6 / SCL GPIO7',23,base.SIGNAL,700,'middle')
    s.node('ENC','mt6701',115,2890,545,440,rotation=180,label='MT6701 · ĐÃ GÁ NAM CHÂM')
    s.node('IMU','bno085',100,3390,530,795,rotation=-90)
    s.label(380,3350,'I²C1 · địa chỉ 0x06',24,base.SIGNAL,700,'middle')
    s.label(365,4210,'BNO085 dùng SPI',24,base.LOGIC,700,'middle')
    def rail(net,esp,targets,gutter,color,caption):
        ex,ey=s.point(esp);contacts=[(ep,*s.point(ep)) for ep in targets]
        rows=[ey,*(py for _,_,py in contacts)]
        s.line([(gutter,min(rows)),(gutter,max(rows))],color,width=7,net=net)
        s.line([(ex,ey),(gutter,ey)],color,width=7,net=net,endpoints=(esp,))
        for ep,px,py in contacts:
            s.line([(px,py),(gutter,py)],color,width=7,net=net,endpoints=(ep,));s.junction(px,py,color)
        for yy in rows:s.junction(gutter,yy,color)
        s.junction(ex,ey,color);s.label(ex-23,ey-10,caption,21,color,700,'end')
    rail('SENSOR_3V3','ESP.v3v3',base.FEEDBACK_POWER,690,base.RED,'3V3')
    rail('GND','ESP.gnd',base.FEEDBACK_GROUND,785,base.GND,'GND')
    for (net,port,pin,gpio,color),gutter in zip(base.BUS_SIGNALS,(1880,1960)):
        rail(net,f'ESP.{port}',[f'{t}.{pin}' for t in base.TOF_IDS],gutter,color,f'GPIO{gpio} · {pin.upper()}')
    order=('IMU_WAKE','IMU_RST','IMU_INT','IMU_CS','IMU_MOSI','IMU_MISO','IMU_SCK','ENC_SCL','ENC_SDA','TOF3_XSHUT')
    lanes={net:980+i*80 for i,net in enumerate(order)};right={'TOF1_XSHUT':2710,'TOF2_XSHUT':2660}
    for net,port,sensor,gpio,color in base.FEEDBACK_SIGNALS:
        ax,ay=s.point(sensor);bx,by=s.point(f'ESP.{port}');lane=right.get(net,lanes.get(net))
        s.wire(sensor,f'ESP.{port}',[(lane,ay),(lane,by)],color,width=6,net=net)
        s.label(bx+23 if net in right else bx-23,by-10,f'GPIO{gpio}',21,color,700,'start' if net in right else 'end')
        s.junction(ax,ay,color);s.junction(bx,by,color)
    for endpoint in base.NOT_CONNECTED:
        px,py=s.point(endpoint);s.label(px+60,py+7,'NC',21,base.MUTED,700)
    s.note(2040,3400,660,['Đỏ: 3V3 · đen: GND','Chấm tròn: nối điện','Giao cắt không chấm: không nối','NC: để trống','GPIO4 / GPIO5: xem tờ 02'],base.MUTED,'#f3f7fb',27)
    mapped_pins=[('21','2','18','3V3')[wire] for wire in mapping['logical_to_wire']]
    s.note(100,4280,1260,[f'XSHUT: trước {mapped_pins[0]} · giữa đuôi {mapped_pins[1]} · góc trái {mapped_pins[2]} · góc phải {mapped_pins[3]}.','GPIO21 kéo LOW rồi nhả Hi-Z. 3V3 theo carrier hiện tại.'],base.MUTED,'#f3f7fb',25)
    s.note(1400,4280,1300,['BNO085: SCL=SCK · SDA=MISO · ADO=MOSI.','Sáu cảm biến đã gá / có dữ liệu; chưa hiệu chuẩn hoàn chỉnh.'],base.MUTED,'#f3f7fb',25)
    base.validate_feedback_routes(s)
    path=s.save('wiring-sensors.svg')
    return path,s.electrical_routes


def power_sheet():
    # Reuse the reviewed component geometry and point-to-point power routes.
    original=base.Sheet;oldout=base.OUT
    class PowerSheet(Sheet):
        def __init__(self,*args,**kwargs):
            super().__init__(2300,1540,'02 · NGUỒN, MOTOR VÀ SERVO',
                             'GPIO4 điều khiển ESC · GPIO5 điều khiển servo · GND chung, nguồn tải hồi về ESC.',2)
        def node(self,name,kind,x,y,w,h,**kwargs):
            result=super().node(name,kind,x,y,w,h,**kwargs)
            if name=='BAT':
                self.drawings[-1]=('<g transform="translate('+str(x)+' '+str(y)+') scale('+str(w/300)+' '+str(h/200)+')">'+
                    base.box(22,39,198,112,'#25384a','#142432',9)+base.box(37,54,166,77,'#d9e6ef','#9cb0bf',4)+
                    base.text(120,86,'PIN XE',23,base.INK,700,'middle')+base.text(120,115,'Đọc nhãn pack thực tế',12,base.MUTED,400,'middle')+
                    '<path d="M220,65 L260,70 L300,70" fill="none" stroke="'+base.RED+'" stroke-width="6"/>'+
                    '<path d="M220,117 L260,106 L300,106" fill="none" stroke="'+base.GND+'" stroke-width="6"/>'+'</g>')
            return result
        def save(self,name):
            self.note(650,1120,860,['BEC chỉ cấp servo, không cấp Pi / ESP32.','Nguồn Pi và hub là hai nguồn riêng (tờ 01).','Nhánh động lực đã thử bàn; chưa nghiệm thu tải đồng thời.'],base.AMBER,'#fff8ea',24)
            return super().save('wiring-power.svg')
    base.Sheet=PowerSheet;base.OUT=OUT
    try:return base.system_sheet()
    finally:base.Sheet=original;base.OUT=oldout


def main():
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QFontDatabase
    app=QApplication.instance() or QApplication([])
    for f in ('segoeui.ttf','seguisb.ttf'):QFontDatabase.addApplicationFont('C:/Windows/Fonts/'+f)
    pins=config_pins();signals,routes=signal_sheet();power=power_sheet()
    for p in (signals,power):render(p)
    (OUT/'assembly-netlist.json').write_text(json.dumps({'date':'2026-12-10','pins_checked':pins,
        'tof_logical_to_wire':json.loads((ROOT/'configs/tof_channels.json').read_text(encoding='utf-8'))['logical_to_wire'],
        'routes':[{'net':n,'endpoints':ends,'points':pts} for n,ends,pts in routes],
        'physical_header_caveat':'Read labels on the actual carrier; drawings show reference boards.',
        'source_sha256':{p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in (
          'firmware/esp32_vehicle/platformio.ini','firmware/esp32_vehicle/src/main.cpp','configs/sensor_readiness.json','configs/tof_channels.json',
          'docs/hardware/wiring-v1/components.py')}} ,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Rendered two pictorial assembly sheets; all sensor endpoints and 16 GPIO values verified.')


if __name__=='__main__':main()
