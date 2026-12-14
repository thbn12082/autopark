"""Ảnh giao diện mới với dữ liệu minh họa, không mở thiết bị hoặc chứng minh xe chạy."""
from pathlib import Path
import os,json,hashlib,sys
sys.path.insert(0,str(Path.cwd()))
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFont,QFontDatabase
from autopark.ui.car_connection import CarConnection
from autopark.ui.manual_drive import ManualDriveWindow
from autopark.ui.sensor_monitor import SensorMonitorPage
from autopark.transport.vehicle_io import SPEED_SOURCE_NONE
from tests.test_sensor_monitor_page_current import FakeMonitor,_snapshot
root=Path.cwd();out=root/'docs/images/readme/showcase'
app=QApplication.instance() or QApplication([])
for name in ('segoeui.ttf','seguisb.ttf','segoeuib.ttf','seguisym.ttf'):
    QFontDatabase.addApplicationFont('C:/Windows/Fonts/'+name)
app.setFont(QFont('Segoe UI',10))
c=CarConnection(auto_tick=False)
manual=ManualDriveWindow(c);manual.timer.stop()
manual.resize(1180,780);manual.show();app.processEvents()
assert manual.speed_label.text()=='80%'
assert manual.grab().save(str(out/'tab-manual.png'))
manual.close();c.shutdown()
c=CarConnection(auto_tick=False)
snap=_snapshot(SPEED_SOURCE_NONE,firmware_version='1.11')
page=SensorMonitorPage(c,host='minh-họa',monitor_factory=lambda host,mode:FakeMonitor(host,mode,snap))
page.timer.stop();page.resize(1180,780);page.show();page.toggle();page.refresh();app.processEvents()
assert len([k for k in page.cards if page.cards[k].isVisible()])==5
assert page.grab().save(str(out/'tab-sensors.png'))
page.close();c.shutdown()
data=dict(kind='offline_ui_illustration',hardware_test=False,firmware_deployed=False,version='1.11',
 images={name:hashlib.sha256((out/name).read_bytes()).hexdigest() for name in ('tab-manual.png','tab-sensors.png')})
(out/'manual_no_encoder_evidence.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
print('Đã chụp tab Lái tay ga % và năm cảm biến; chỉ minh họa ngoại tuyến.')
