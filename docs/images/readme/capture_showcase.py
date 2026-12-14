"""Documentation-only gallery and completed virtual maneuver on archived C1 data.

No production import feature is enabled; no SSH, serial or physical ARM is used.
Raw camera/ESP32 examples are separate historical captures, not synchronized C1 data.
"""
from pathlib import Path
from dataclasses import asdict, replace
import argparse,hashlib,json,math,os,sys,tempfile,time
os.environ['QT_QPA_PLATFORM']='offscreen'
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
import cv2
import numpy as np
from PySide6.QtCore import QSettings,Qt,QTimer
from PySide6.QtGui import QColor,QFont,QFontDatabase,QImage,QPainter,QPixmap,QTransform
from PySide6.QtWidgets import QApplication
from autopark.application.session import SessionState
from autopark.application.vehicle_link import DriveMode
from autopark.application.lidar_real_parking import build_real_map,scenario_from_map
from autopark.application.sensor_monitor import _snapshot_from_rows
from autopark.lidar.recording import read_recording
from autopark.ui.shell import ShellWindow,ShellOptions
from autopark.ui.slot_picker import search,scene_signature
from autopark.ui.rig_app import to_qimage
from autopark.perception.surround_view import SurroundViewRenderer

OUT=Path(__file__).resolve().parent/'showcase'
RUN=ROOT/'runs/readme_case_20261208'


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def capture(app,widget,title,source,name=None,width=None):
    app.processEvents()
    pix=widget.grab()
    if width is not None:
        pix=pix.scaledToWidth(width,Qt.TransformationMode.SmoothTransformation)
    canvas=QImage(pix.width(),pix.height()+88,QImage.Format.Format_RGB32)
    canvas.fill(QColor('#0b1421'))
    painter=QPainter(canvas)
    painter.setFont(QFont('Segoe UI',15,QFont.Weight.DemiBold));painter.setPen(QColor('#e7f0ff'))
    painter.drawText(20,31,title)
    painter.setFont(QFont('Segoe UI',10));painter.setPen(QColor('#efbf78'))
    painter.drawText(20,60,source)
    painter.drawPixmap(0,88,pix);painter.end()
    if name:assert canvas.save(str(OUT/name))
    return canvas


def wait_for(app,predicate,tick,timeout=30):
    start=time.perf_counter()
    while predicate():
        tick();app.processEvents();time.sleep(.005)
        if time.perf_counter()-start>timeout:raise RuntimeError('Timed out while rendering showcase')


def as_bgr(image):
    rgb=image.convertToFormat(QImage.Format.Format_RGB888)
    data=np.frombuffer(rgb.constBits(),np.uint8).reshape(rgb.height(),rgb.bytesPerLine())[:,:rgb.width()*3]
    return cv2.cvtColor(data.reshape(rgb.height(),rgb.width(),3),cv2.COLOR_RGB2BGR)


class ArchivedMonitor:
    def __init__(self,snapshot):
        self.mode='main';self.running=True;self.stopping=False;self.current=snapshot
    def snapshot(self):return self.current
    def stop(self):self.running=False;self.stopping=True
    def join(self,*args):pass


def capture_imu():
    """Chụp ngoại tuyến hai trang hiện hành. Không dùng phiên kết nối Pi."""
    import csv
    from types import SimpleNamespace
    from autopark.application.sensor_monitor import from_telemetry
    from autopark.transport.protocol import State, Fault
    src=ROOT/'runs/c1_only_20261213/live01_imu.csv'
    rows=[]
    with src.open(encoding='utf8') as stream:
        for row in csv.DictReader(stream):
            if row['gyro_z']=='None':
                continue
            t=SimpleNamespace(
                              state=State.DISARMED,fault=Fault.NONE,speed_mps=None,sequence=int(row['seq']),
                              imu=SimpleNamespace(gyro_z_rad_s=float(row['gyro_z'])))
            rows.append(from_telemetry(t,float(row['second']),speed_source='none'))
    snap=_snapshot_from_rows(rows,rows[-1].at,state='Bản ghi tĩnh',error='',connected_port='Bản ghi ESP32',
                             total=len(rows),missed=0,malformed=0,resets=0,speed_source='none',firmware_version='1.13')
    app=QApplication.instance() or QApplication([])
    for f in ('segoeui.ttf','seguisb.ttf','seguisym.ttf','consola.ttf'):
        QFontDatabase.addApplicationFont('C:/Windows/Fonts/'+f)
    app.setFont(QFont('Segoe UI',10))
    with tempfile.TemporaryDirectory(prefix='imu-snapshot-') as settings:
        QSettings.setDefaultFormat(QSettings.Format.IniFormat)
        QSettings.setPath(QSettings.Format.IniFormat,QSettings.Scope.UserScope,settings)
        shell=ShellWindow(ShellOptions(auto_connect=False))
        shell.resize(1580,950)
        shell.show()
        try:
            for timer in shell.findChildren(QTimer):timer.stop()
            shell.show_page('lai_tay')
            manual=shell.page_widget('lai_tay')
            manual._refresh_ui(force=True)
            capture(app,shell,'LÁI TAY · mức ga và góc lái','NGOẠI TUYẾN · chưa kết nối xe','tab-manual.png')
            shell.show_page('cam_bien_esp32')
            sensors=shell.page_widget('cam_bien_esp32')
            sensors.monitor=ArchivedMonitor(snap)
            sensors.refresh()
            assert list(k for k in sensors.cards if sensors.cards[k].isVisible())==['bno085']
            assert sensors.rows['bno085'][0].text() != '—'
            capture(app,shell,'CẢM BIẾN · BNO085 trên ESP32','BẢN GHI 13/12/2026 · xe đứng yên, ESC tắt','tab-sensors.png')
        finally:
            shell.close()
            app.processEvents()
    meta=dict(date='2026-12-13',hardware_access=False,source=src.name,source_sha256=digest(src),
              files={f:digest(OUT/f) for f in ('tab-sensors.png','tab-manual.png')})
    (OUT/'imu_evidence.json').write_text(json.dumps(meta,indent=2),encoding='utf8')
    # Ảnh cập nhật riêng không thay kết quả mô phỏng của ca cũ.
    path=OUT/'evidence.json'
    if path.is_file():
        report=json.loads(path.read_text(encoding='utf8'))
        report['sources']['ESP32']={'file':src.name,'sha256':meta['source_sha256']}
        for name, sha in meta['files'].items():
            report['files'][name]={'bytes': (OUT/name).stat().st_size, 'sha256': sha}
        report['imu_update']='Ảnh cảm biến và lái tay ngày 13/12/2026. Xem imu_evidence.json.'
        path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--imu-only', action='store_true', help='Chỉ cập nhật Lái tay và BNO085 từ CSV trên xe')
    parser.add_argument('--recording',type=Path,default=ROOT/'runs/lidar_pi/fsd/c1_dung_yen_20261208_205355_293758.npz')
    parser.add_argument('--camera-dir',type=Path,default=ROOT/'runs/bev/20261129-720')
    args=parser.parse_args()
    if args.imu_only:
        return capture_imu()
    for p in (args.recording,*[args.camera_dir/f'cam_p{i}.jpg' for i in range(1,5)]):
        if not p.exists():raise FileNotFoundError(f'Original local capture required: {p}')
    OUT.mkdir(exist_ok=True);RUN.mkdir(exist_ok=True)
    app=QApplication.instance() or QApplication([])
    for f in ('segoeui.ttf','seguisb.ttf','seguisym.ttf','consola.ttf'):QFontDatabase.addApplicationFont('C:/Windows/Fonts/'+f)
    app.setFont(QFont('Segoe UI',10))
    manifest={'date':'2026-12-08','case_id':'C1-NEAR-01','hardware_access':False,
              'production_live_only_unchanged':True,'sources':{},'gallery':{}}
    for kind,path in (('C1',args.recording),):
        manifest['sources'][kind]={'file':path.name,'sha256':digest(path)}
    manifest['sources']['cameras']=[{'file':f'cam_p{i}.jpg','sha256':digest(args.camera_dir/f'cam_p{i}.jpg')} for i in range(1,5)]
    with tempfile.TemporaryDirectory(prefix='autopark-showcase-') as settings:
        QSettings.setDefaultFormat(QSettings.Format.IniFormat)
        QSettings.setPath(QSettings.Format.IniFormat,QSettings.Scope.UserScope,settings)
        shell=ShellWindow(ShellOptions(auto_connect=False));shell.resize(1580,950);shell.show()
        shell.timer.stop() if hasattr(shell,'timer') else None
        # Construct every page while disconnected. Every device-bound timer is then stopped.
        pages={key:shell.page_widget(key) for key in shell.pages}
        for page in pages.values():
            for timer in page.findChildren(QTimer):timer.stop()
        sim=pages['do_xe'];observer=pages['quan_sat_pi'];w=observer.fsd_2d;fsd=observer.fsd_beta;bar=fsd.drive_bar
        conn=pages['ket_noi_xe'].connection;conn.timer.stop()
        assert not conn.requested and observer.link is None
        sim_original=sim.session.scenario.to_dict()

        # Independent simulation example for the Parking page.
        shell.show_page('do_xe');assert sim.plan(sync=True).ok
        sim.statusBar().clearMessage()
        capture(app,shell,'ĐỖ XE · thử đường trên sa bàn','MÔ PHỎNG · kịch bản cua 90° trong lối hẹp · không điều khiển xe thật','tab-parking.png')
        manifest['gallery']['Đỗ xe']='tab-parking.png'

        # Actual current pages connected to the built-in simulator (never a physical Pi).
        connection_page=pages['ket_noi_xe'];connection_page.mode_box.setCurrentIndex(connection_page.mode_box.findData('sim'))
        connection_page.toggle()
        wait_for(app,lambda:not conn.connected,conn.tick)
        assert conn.is_sim and not conn.driving_allowed
        for _ in range(20):time.sleep(.02);conn.tick()
        shell.show_page('ket_noi_xe');connection_page.refresh();shell._refresh_connection_status()
        capture(app,shell,'KẾT NỐI XE · một kết nối dùng chung','VÍ DỤ KẾT NỐI MÔ PHỎNG · khi dùng xe chọn Xe thật và nhập IP Pi','tab-connection.png')
        manifest['gallery']['Kết nối xe']='tab-connection.png'
        conn.disconnect()
        shell._refresh_connection_status()
        manifest['gallery'].update({'Lái tay':'tab-manual.png','Cảm biến':'tab-sensors.png'})

        # Prepare one map/Session for both FSD views, with explicit replay provenance.
        real=build_real_map([args.recording]);scenario=scenario_from_map(real,w.session.cfg)
        assert w.use_real_lidar_map(real,scenario)
        w.slot_picker.real_map=(real,w.session.scenario)
        candidates=search(scenario,w.session.cfg,real_map=real)
        w.slot_picker.show(candidates,scene_signature(w.session))
        fsd.clock=lambda:10.
        scan=read_recording(args.recording).scan(30,source_id='C1 phát lại · tài liệu')
        fsd.submit(scan,received_at=10.)
        # No replay is passed to RemoteSensorWindow.receive_scan or relabeled pi_lidar.
        assert scan.stamp.source_id!='pi_lidar'
        assert w.live_only and bar.btn_map.isHidden()
        assert bar.bridge.set_goal(-.45,.28,math.radians(-50))
        w._refresh_all();bar.refresh(force=True)
        fsd.schematic.view=replace(fsd.schematic.view,distance_m=2.1,target=(-.15,.08,0.))
        shell.show_page('quan_sat_pi')
        observer.tabs.setCurrentWidget(w);app.processEvents()
        w.view._manual_camera=True
        scale=min(w.view.viewport().width()/1.9,w.view.viewport().height()/1.45)
        w.view.setTransform(QTransform().scale(scale,-scale))
        goal=w.session.scenario.goal.pose;start=w.session.scenario.start
        w.view.centerOn((start.x+goal.x)/2,(start.y+goal.y)/2)
        capture(app,shell,'CA C1-NEAR-01 · 1. Chọn vị trí đích','NGOẠI TUYẾN · C1 đã ghi 08/12 · đích đặt tay sau–trái, hướng −50°','case-before-2d.png')
        t=time.perf_counter();bar.btn_plan.click()
        wait_for(app,lambda:w.session.state==SessionState.PLANNING,w._on_tick)
        plan_s=time.perf_counter()-t
        assert w.session.state==SessionState.READY,w.session.plan_result
        manifest['case']={'goal_vehicle_frame':[-.45,.28,-50.],'goal_kind':'manual',
                          'trajectory_m':w.session.trajectory.length,'cusps':w.session.trajectory.n_cusps,
                          'planning_seconds':plan_s,'plan_status':w.session.plan_result.status,
                          'body_m':[w.session.cfg.length,w.session.cfg.width],'wheelbase_m':w.session.cfg.wheelbase}
        observer.tabs.setCurrentWidget(fsd);bar.refresh(force=True);fsd.submit(scan,received_at=10.)
        capture(app,shell,'CA C1-NEAR-01 · 2. Đường tiến / lùi trong FSD 3D','NGOẠI TUYẾN · bản đồ C1 và xe ảo · xanh: tiến / cam: lùi','case-plan-3d.png')
        bar.btn_preview.click();wait_for(app,lambda:w.session.state==SessionState.PREPARING_PREVIEW,w._on_tick)
        assert w.session.state==SessionState.PREVIEW
        preview=w.session.preview
        assert preview.report.completed and not preview.report.collided,preview.report.describe()
        # The animation is an actual preview trace, with one shared time index for both views.
        frames=[]
        indices=np.linspace(0,len(preview.states)-1,32,dtype=int)
        for k,index in enumerate(indices):
            w._preview_index=int(index);w._advance_preview(0);bar.refresh(force=True)
            image=capture(app,fsd,'CA C1-NEAR-01 · XE ẢO DI CHUYỂN',
                          'OFFLINE · C1 đã ghi · xe trắng: lúc quét / xe tím: xe ảo',width=840)
            frames.append(as_bgr(image))
            if k==len(indices)//2:
                capture(app,shell,'FSD 3D · xe ảo đang theo đường tới đích','CA C1-NEAR-01 · NGOẠI TUYẾN · hình cao vật cản chỉ minh họa','case-preview-3d.png')
                observer.tabs.setCurrentWidget(w)
                capture(app,shell,'FSD 2D · cùng bản đồ, đích và thời điểm','CA C1-NEAR-01 · NGOẠI TUYẾN · cùng phiên với ảnh FSD 3D','case-preview-2d.png')
                observer.tabs.setCurrentWidget(fsd)
        animation=cv2.Animation();animation.frames=frames
        durations=[160]*len(frames);durations[0]=700;durations[-1]=1200
        animation.durations=durations;animation.loop_count=0
        animation_temp=Path(settings)/'case-motion.webp'  # OpenCV Windows file paths must be ASCII.
        assert cv2.imwriteanimation(str(animation_temp),animation,[cv2.IMWRITE_WEBP_QUALITY,95])
        (OUT/'case-motion.webp').write_bytes(animation_temp.read_bytes())
        decoded_ok,encoded=cv2.imdecodeanimation(np.frombuffer(animation_temp.read_bytes(),np.uint8))
        assert decoded_ok and len(encoded.frames)>1
        assert not np.array_equal(encoded.frames[0],encoded.frames[-1])
        bar.btn_stop.click();assert w.session.state==SessionState.READY
        # A real completed simulation, not just a finished preview.
        assert w.session.drive_mode==DriveMode.SIM and w.session.vehicle_link is None
        bar.refresh(force=True);bar.btn_run.click()
        for _ in range(1600):
            w.advance_by(.05)
            if w.session.state not in (SessionState.RUNNING,SessionState.STOPPING):break
        assert w.session.state==SessionState.COMPLETED,w.session.state
        result=w.session.report
        w._poll_state_change()
        w._refresh_mode_widgets();w._refresh_status()
        assert result.completed and not result.collided,result.describe()
        assert result.position_error<=w.session.scenario.goal.tolerance_xy
        assert abs(result.heading_error)<=w.session.scenario.goal.tolerance_yaw
        manifest['case']['result']={'state':w.session.state.value,'completed':result.completed,'collided':result.collided,
                    'simulation_seconds':result.sim_time,'distance_m':result.distance,
                    'position_error_m':result.position_error,'heading_error_deg':math.degrees(result.heading_error),
                    'tolerance_xy_m':w.session.scenario.goal.tolerance_xy,
                    'tolerance_yaw_deg':math.degrees(w.session.scenario.goal.tolerance_yaw),
                    'final_pose':asdict(result.final_state.pose)}
        bar.refresh(force=True)
        observer.tabs.setCurrentWidget(w)
        capture(app,shell,'CA C1-NEAR-01 · 3. Xe ảo đã tới đích',
                'KẾT QUẢ MÔ PHỎNG · '+result.describe(),'case-result-2d.png')
        observer.tabs.setCurrentWidget(fsd);bar.refresh(force=True);fsd.submit(scan,received_at=10.)
        capture(app,shell,'CA C1-NEAR-01 · cùng kết quả ở FSD 3D',
                'KẾT QUẢ MÔ PHỎNG · '+result.describe(),'case-result-3d.png')
        manifest['case']['same_session']=bar.bridge.window is w
        manifest['case']['segment_directions']=[w.session.trajectory.points[a].direction for a,b in w.session.trajectory.segments]
        manifest['case']['simulation_tab_unchanged']=sim.session.scenario.to_dict()==sim_original
        assert manifest['case']['simulation_tab_unchanged']
        manifest['gallery'].update({'Quan sát xe':'tab-camera.png','Camera và C1':'tab-camera.png',
                                   'Nhìn từ trên (BEV)':'tab-bev.png','FSD 2D':'case-preview-2d.png','FSD 3D':'case-preview-3d.png'})

        # Separate camera-only example, not fused with the C1 maneuver above.
        images={i:cv2.imdecode(np.fromfile(str(args.camera_dir/f'cam_p{i}.jpg'),np.uint8),cv2.IMREAD_COLOR) for i in range(1,5)}
        assert all(img is not None and img.shape==(720,1280,3) for img in images.values())
        observer.tabs.setCurrentWidget(observer.camera_page)
        for i,tile in enumerate(observer.camera_tiles,1):
            tile.set_image(to_qimage(images[i]),'Ảnh thử bàn · 29/11',False)
            observer.camera_status[i-1].setText('Ảnh lưu · ngoại tuyến')
        observer.scan_view.set_scan(scan,stale=False)
        observer.scan_status.setText('C1 đã ghi · minh họa riêng')
        observer.link_status.setText('NGOẠI TUYẾN · ảnh camera 29/11 và C1 08/12 không đồng bộ thời gian.')
        capture(app,shell,'QUAN SÁT XE · Camera và C1','ẢNH THỬ BÀN ĐÃ LƯU · minh họa bố cục · không phải cảnh đồng thời','tab-camera.png')
        observer.tabs.setCurrentWidget(observer.bird_eye)
        renderer=SurroundViewRenderer(ai_fill=False)
        bev=renderer.render(images)
        observer.bird_eye.canvas.present(QPixmap.fromImage(to_qimage(bev)),4,renderer.is_preview)
        observer.bird_eye._show_notice(renderer.notice,renderer.is_preview)
        observer.bird_eye.mark_ai_box.setChecked(renderer.mark_ai)
        capture(app,shell,'QUAN SÁT XE · Nhìn từ trên (BEV)','NGOẠI TUYẾN · ảnh thử bàn 29/11 · cấu hình ghép hiện có, không nghiệm thu gá','tab-bev.png')
        manifest['camera_example']={'independent_from_C1_case':True,'renderer_preview':renderer.is_preview,'notice':renderer.notice}
        manifest['animation']={'file':'case-motion.webp','sampled_frames':len(frames),'encoded_frames':len(encoded.frames),
                              'duration_ms':int(sum(encoded.durations)),'kind':'actual_SIM_preview_states','time_compressed':True}
        manifest['source_sha256']={p: digest(ROOT/p) for p in ('autopark/ui/fsd_drive.py','autopark/ui/fsd_2d_panel.py',
            'autopark/ui/fsd_beta_panel.py','autopark/ui/shell.py','autopark/ui/simulation_parking.py',
            'autopark/ui/planning_explainer.py','autopark/domain/plan_trace.py',
            'autopark/domain/computation.py','autopark/planning/portfolio.py','autopark/application/session.py',
            'configs/vehicle_measured.json',
            'configs/dinh_vi_lidar_v0.json','configs/rig/camera_rig_extrinsics_v1.json')}
        shell.close();app.processEvents()
    manifest['files']={p.name:{'bytes':p.stat().st_size,'sha256':digest(p)} for p in OUT.iterdir() if p.suffix in ('.png','.webp')}
    (OUT/'evidence.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    capture_imu()
    print(json.dumps({'case':manifest['case'],'gallery':manifest['gallery'],'animation':manifest['animation']},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
