"""Firmware pin checks and SVG raster export for pictorial assembly drawings."""
from pathlib import Path
import os,re
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
ROOT=Path(__file__).resolve().parents[3]
BG="#f4f7fa"

def config_pins():
    cpp=(ROOT/'firmware/esp32_vehicle/src/main.cpp').read_text(encoding='utf-8')
    ini=(ROOT/'firmware/esp32_vehicle/platformio.ini').read_text(encoding='utf-8')
    block=ini.split('[env:esp32s3_16mb_pwm]',1)[1].split('[env:',1)[0]
    values=dict(re.findall(r'^#define\s+(AP_\w+)\s+(-?\d+|0x[0-9A-Fa-f]+)\b',cpp,re.M))
    values.update(re.findall(r'-D(AP_\w+)=(-?\d+|0x[0-9A-Fa-f]+)\b',block))
    expect={'AP_PIN_ESC':4,'AP_PIN_SERVO':5,'AP_TOF_SDA':6,'AP_TOF_SCL':7,
            'AP_TOF_XSHUT_FRONT':21,'AP_TOF_XSHUT_REAR':2,'AP_TOF_XSHUT_LEFT':18,
            'AP_MT6701_SDA':8,'AP_MT6701_SCL':9,'AP_IMU_SCK':12,'AP_IMU_MISO':13,
            'AP_IMU_MOSI':11,'AP_IMU_CS':10,'AP_IMU_INT':14,'AP_IMU_RST':15,'AP_IMU_WAKE':16}
    for key,value in expect.items():assert int(values[key],0)==value,(key,values[key],value)
    assert int(values['AP_CLOSE_SPEED_LOOP'])==0
    assert int(values['AP_PIN_ESTOP'])==-1
    assert '0x30' in cpp and '0x33' in cpp
    return expect


def render(path):
    from PySide6.QtGui import QImage,QPainter,QColor
    from PySide6.QtSvg import QSvgRenderer
    renderer=QSvgRenderer(str(path));assert renderer.isValid(),path
    image=QImage(renderer.defaultSize()*2,QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor(BG));p=QPainter(image);renderer.render(p);p.end()
    assert image.save(str(path.with_suffix('.png')))
