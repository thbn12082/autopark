"""Capture actual UI in simulation / waiting-for-live states; no device access."""
from pathlib import Path
import os,sys,tempfile
os.environ['QT_QPA_PLATFORM']='offscreen'
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase,QFont
from autopark.ui.shell import ShellWindow,ShellOptions

def main():
    app=QApplication.instance() or QApplication([])
    for f in ('segoeui.ttf','seguisb.ttf','consola.ttf'):QFontDatabase.addApplicationFont('C:/Windows/Fonts/'+f)
    app.setFont(QFont('Segoe UI',10))
    with tempfile.TemporaryDirectory(prefix='autopark-readme-') as settings:
        QSettings.setDefaultFormat(QSettings.Format.IniFormat)
        QSettings.setPath(QSettings.Format.IniFormat,QSettings.Scope.UserScope,settings)
        shell=ShellWindow(ShellOptions(auto_connect=True));shell.resize(1440,900);shell.show()
        w=shell.page_widget('do_xe');w._timer.stop();w._pose_timer.stop()
        assert w.plan(sync=True).ok
        w.statusBar().clearMessage();app.processEvents()
        out=Path(__file__).resolve().parent
        assert shell.grab().save(str(out/'parking.png'))
        observer=shell.show_page('quan_sat_pi');observer.timer.stop()
        assert not observer.connection.requested
        observer.tabs.setCurrentWidget(observer.fsd_2d);observer.fsd_2d._timer.stop()
        assert observer.link is None and observer.fsd_2d.session is not w.session
        assert observer.fsd_beta.drive_bar.btn_map.isHidden()
        app.processEvents();assert shell.grab().save(str(out/'observation.png'))
        shell.close();app.processEvents()
    print('Captured simulation and live-waiting UI; no hardware or replay used.')

if __name__=='__main__':main()
