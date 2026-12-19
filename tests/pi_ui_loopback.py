"""Thử Qt 2D/3D qua QProcess và PiConsole thật, với toàn bộ phần cứng giả.

Chạy bằng python -m tests.pi_ui_loopback --out build/qt-pi --case reverse
Chỉ ghi vào thư mục mới. Không mở SSH, USB, camera hay cửa sổ lái xe thật.
"""
from argparse import ArgumentParser
import json
import math
from pathlib import Path
import sys
import time

from autopark.domain.types import Pose
from tests.pi_runtime_bench import CFG, Plant, Laser, WallSerial, inside_bay


def save(file, data):
    file.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf8")


def peer(folder, name, seed, lag, stall):
    from autopark.application.pi_parking import PiParking
    from autopark.bootstrap.pi_parking import require_native, serve
    from autopark.transport.loopback import FirmwareSerialLoopback
    from autopark.transport.pi_console import PiConsole
    from autopark.transport.pi_devices import LocalScans
    from autopark.transport.vehicle_io import Heartbeat

    n = require_native()
    plant = Plant(name, seed)
    if not isinstance(plant.io.transport, FirmwareSerialLoopback):
        raise RuntimeError("Bộ thử chỉ chấp nhận bo giả")
    serial = WallSerial(plant.port)
    plant.io.transport = serial
    plant.io.clock = lambda: time.perf_counter() - serial.origin
    # Chỉ dùng IP để chọn khóa thông số xe, không tạo kết nối.
    car = PiParking(plant.io, CFG, "192.168.1.77", root=folder/"trials")
    # Giữ lại một số khung ở đầu ra như trên mạng chậm. Không sửa
    # nội dung, thứ tự hay thời điểm Pi cấp proof cho từng khung.
    from collections import deque
    trace, backlog = [], deque()

    def mark(what, msg, **fields):
        trace.append(dict(t=round(time.perf_counter()-serial.origin,4), event=what,
                          request=msg.get("request_id"), proof=msg.get("proof"), **fields))

    class TraceConsole(PiConsole):
        def accept(self, msg):
            if msg.get("op") != "pulse":
                with self.lock:
                    valid = any(p==msg.get("proof") and self.clock()-at < .20
                                for p,at,_ in self.pending)
                mark(msg["op"], msg, fresh=valid, generation=self.generation,
                     stop_id=msg.get("stop_id"), review=msg.get("review"))
            if msg.get("op") == "pulse":
                with self.lock:
                    age = next((self.clock()-at for p,at,_ in self.pending if p==msg["proof"]),None)
                if age is None or age>.10 or self.clock()>=self.deadline:
                    mark("late", msg, age=age, generation=self.generation)
            super().accept(msg)

        def action(self):
            msg = super().action()
            if msg:
                mark("take_"+msg["op"], msg, generation=self.generation)
            return msg

    class Output:
        delay = 0
        stalled = False

        def write(self, data):
            msg = json.loads(data)
            if stall and not self.stalled and car.loop is not None and plant.start.distance_to(plant.truth)>.12:
                plant.freeze = self.stalled = True
                mark("stall", msg)
            if plant.freeze and car.replanned and car.loop is not None:
                plant.freeze = False
                mark("release", msg)
            if msg["ready"]:
                self.delay = lag
            if not msg["running"]:
                mark("frame", msg, note=msg["note"], generation=wire.generation, stop_id=msg.get("stop_id"))
            backlog.append(data)
            if len(backlog)>self.delay:
                sys.stdout.buffer.write(backlog.popleft())

        def flush(self):
            sys.stdout.buffer.flush()

    wire, beat = TraceConsole(), Heartbeat(plant.io)
    wire.listen(sys.stdin.buffer.raw)
    beat.start()
    try:
        with LocalScans(Laser(plant), car.ingest) as scans:
            try:
                serve(car, scans, wire, Output())
            finally:
                wire.stop()
                car.close()
    finally:
        beat.stop()
        plant.close()
        save(folder/"trace.json",trace)
    target = Pose(*plant.start.to_world(plant.target.x,plant.target.y),
                  plant.start.yaw+plant.target.yaw)
    save(folder/"firmware.json",dict(native=n, state=plant.fw.state.name,
         ticks=len(plant.efforts), legs=plant.motion_legs, effort=plant.fw.effort_permille,
         peak_effort=max((abs(x) for x in plant.efforts),default=0),
         collision=plant.collision, inside=inside_bay(plant.truth,plant.bay,CFG),
         position_cm=100*plant.truth.distance_to(target),
         heading_deg=abs(math.degrees(plant.truth.heading_error_to(target)))))


def drive_ui(folder, name, seed, blocked=False, lag=0, stall=False):
    from PySide6.QtCore import QEvent, QPointF, QProcess, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication, QPushButton
    from autopark.ui.pi_fsd import PiView
    from tests.pi_runtime_bench import layout
    import numpy as np

    app = QApplication.instance() or QApplication([])
    if app.platformName() in ("offscreen","minimal"):
        raise RuntimeError("Cần ngữ cảnh OpenGL của màn hình để kiểm bản vẽ")
    folder.mkdir(parents=True,exist_ok=False)
    command=[sys.executable, "-P", "-B", "-X", "utf8", "-u", "-m", "tests.pi_ui_loopback",
             "--peer", "--case", name, "--out", str(folder), "--lag", str(lag)]
    if stall:
        command.append("--stall")
    if seed is not None:
        command.extend(["--seed",str(seed)])
    w=PiView(command)
    w.setWindowTitle("AutoPark · KIỂM THỬ NGOẠI TUYẾN · BO GIẢ")
    w.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    canvas=w.view
    buttons={b.text():b for b in w.findChildren(QPushButton)}
    started=time.perf_counter()
    frames=[]
    images={}
    events=[]
    canvas.frameSwapped.connect(lambda:frames.append(time.perf_counter()-started))
    def record(text):
        if not events or text!=events[-1][1]:
            events.append([round(time.perf_counter()-started,3),text])
            print(events[-1],flush=True)
    def wait(test,seconds=15.):
        limit=time.perf_counter()+seconds
        while time.perf_counter()<limit:
            app.processEvents()
            record(w.note.text())
            if canvas.gl_error:
                raise RuntimeError(str(canvas.gl_error))
            if w.proc.state()==QProcess.ProcessState.NotRunning:
                raise RuntimeError("Pi giả đã đóng: "+w.note.text())
            if test():
                return
            time.sleep(.003)
        raise TimeoutError(w.note.text())
    def screen(x,y,z=0.):
        uv,valid=canvas._project(canvas._current_view(),np.array([[x,y,z]],float))
        a,b=map(float,uv[0])
        assert valid[0] and 0<a<canvas.width() and 0<b<canvas.height(),(x,y,a,b)
        return QPointF(a,b)
    def gesture(a,b):
        left=Qt.MouseButton.LeftButton
        for kind,pos,held in [(QEvent.Type.MouseButtonPress,a,left),(QEvent.Type.MouseMove,b,left),
                               (QEvent.Type.MouseButtonRelease,b,Qt.MouseButton.NoButton)]:
            app.sendEvent(canvas,QMouseEvent(kind,pos,pos,left,held,Qt.KeyboardModifier.NoModifier))
    def drag(x,y):
        ox,oy,angle=w.goal
        a=screen(ox+.05*math.cos(angle),oy+.05*math.sin(angle),.065)
        assert canvas._goal_hit_at(a)=="translate"
        gx,gy=canvas.ground_point_at(a.x(),a.y())
        gesture(a,screen(gx+x-ox,gy+y-oy))
        assert math.hypot(w.goal[0]-x,w.goal[1]-y)<1e-6
    def rotate(yaw):
        x,y,old=w.goal
        a=canvas.goal_handle_at()
        assert a and canvas._goal_hit_at(a)=="rotate"
        u,v=canvas.ground_point_at(a.x(),a.y())
        c,s=math.cos(yaw-old),math.sin(yaw-old)
        gesture(a,screen(x+c*(u-x)-s*(v-y),y+s*(u-x)+c*(v-y)))
        assert abs(math.remainder(w.goal[2]-yaw,math.tau))<1e-6
    def snapshot(title):
        before=len(frames)
        canvas.update()
        wait(lambda:len(frames)>before)
        image=canvas.grabFramebuffer()
        assert canvas.isValid() and not image.isNull()
        # Nén PNG sau khi đóng phiên, tránh chặn phản hồi Qt khi đang chạy.
        images[title]=image
    scene,_,b=layout(name,Pose(0.,0.,0.),seed)
    if blocked:
        # Đích trùng hộp ở rìa ô. Phải loại đường A ngay từ lúc kéo.
        obstacle=scene.obstacles[0]
        b=Pose(obstacle.cx,obstacle.cy,obstacle.yaw)
    try:
        w.show()
        wait(lambda: w.make.isEnabled() and canvas.goal_editable)
        drag(.38,0.)
        w.make.click()
        wait(w.run.isEnabled)
        first=w.review
        first_ticket=w.ticket
        assert first and first_ticket and canvas.plan_overlay.path
        snapshot("A")
        drag(b.x,b.y)
        assert not w.run.isEnabled() and not w.ticket and not canvas.plan_overlay.path
        wait(lambda: w.make.isEnabled() and canvas.goal_editable)
        rotate(b.yaw)
        w.make.click()
        if blocked:
            wait(lambda: w.make.isEnabled() and not w.awaiting_plan and not w.pending)
            assert not w.run.isEnabled() and w.ticket is None and w.plan is None
            assert w.review is None and not canvas.plan_overlay.path
            w.run.click()
            buttons["FSD 3D"].click()
            end=time.perf_counter()+.5
            wait(lambda:time.perf_counter()>=end)
            assert not w.active and not w.run.isEnabled() and not w.sent_start
            assert not canvas.plan_overlay.path
            snapshot("blocked")
            renderer=str(canvas.renderer)
            reason=w.note.text()
        else:
            wait(w.run.isEnabled)
            assert w.review!=first and w.ticket!=first_ticket
            second=w.review
            np.testing.assert_allclose(canvas.plan_overlay.goal,[b.x,b.y,b.yaw],atol=1e-6)
            snapshot("B-2D")
            buttons["FSD 3D"].click()
            snapshot("B-3D")
            assert w.review==second and w.run.isEnabled()
            np.testing.assert_allclose(canvas.plan_overlay.goal,[b.x,b.y,b.yaw],atol=1e-6)
            w.run.click()
            wait(lambda: w.active and w.sent_start==second and w.note.text()=="Đang bám đường")
            start=time.perf_counter()-started
            wait(lambda: not w.active and not w.pending,65.)
            if stall:
                assert not w.run.isEnabled()
                wait(w.run.isEnabled,25.)
                replacement=w.review
                assert replacement and replacement not in (first,second)
                assert w.plan and canvas.plan_overlay.path
                end=time.perf_counter()+.7
                wait(lambda:time.perf_counter()>=end)
                assert not w.active and w.review==replacement and w.run.isEnabled()
                snapshot("C-3D")
                w.run.click()
                wait(lambda: w.active and w.sent_start==replacement and w.note.text()=="Đang bám đường")
                wait(lambda: not w.active and not w.pending,65.)
            finish=time.perf_counter()-started
            assert not w.run.isEnabled()
            assert w.note.text()=="Đỗ xong",w.note.text()
            final_goal = canvas.plan_overlay.goal
            assert not canvas.plan_overlay.path and w.ticket is None
            moving=[t for t in frames if start<=t<=finish]
            assert len(moving)>2
            renderer=str(canvas.renderer)
    finally:
        w.close()
        app.processEvents()
        save(folder/"events.json",events)
        for title,image in images.items():
            assert image.save(str(folder/(title+".png")))
    assert w.proc.exitCode()==0
    files=sorted((folder/"trials").glob("*.json"))
    trace=json.loads((folder/"trace.json").read_text(encoding="utf8"))
    requests = [m for m in trace if m["event"]=="plan"]
    assert len(requests)==2 and all(m["fresh"] for m in requests)
    confirmed = next(m for m in trace if m["event"]=="stop")
    assert any(m["event"]=="frame" and m["stop_id"]==confirmed["stop_id"] and
               confirmed["t"]<m["t"]<requests[1]["t"] for m in trace)
    starts=[m for m in trace if m["event"]=="start"]
    assert not any(m["request"]==requests[0]["request"] for m in starts)
    assert [m["review"] for m in starts]==([] if blocked else [second,replacement] if stall else [second])
    hw=json.loads((folder/"firmware.json").read_text(encoding="utf8"))
    if blocked:
        assert not files and hw["state"]=="DISARMED" and hw["peak_effort"]==0 and not hw["legs"]
        assert "đích" in reason.lower() or "va chạm" in reason.lower()
        save(folder/"summary.json",dict(simulation=True,case=name,seed=seed,renderer=renderer,
            goal=[b.x,b.y,b.yaw],first_digest=first,starts=0,reason=reason,lag_frames=lag,firmware=hw))
        print(reason,flush=True)
        return
    assert len(files)==len(starts)
    initial=json.loads(files[0].read_text(encoding="utf8"))
    log=json.loads(files[-1].read_text(encoding="utf8"))
    if stall:
        assert initial["outcome"]=="STOPPED" and initial["neutral_confirmed"] and initial["disarm_ack"]
        assert log["replanned"] and len(starts)==2
    end_pose=Pose.from_dict(log["final_estimate"]["pose"])
    dest=Pose.from_dict(log["goal"])
    np.testing.assert_allclose(final_goal,[*end_pose.to_body(dest.x,dest.y),end_pose.heading_error_to(dest)],atol=1e-7)
    start_pose,goal=Pose.from_dict(initial["start_pose"]),Pose.from_dict(initial["goal"])
    dx,dy=start_pose.to_body(goal.x,goal.y)
    assert math.hypot(dx-b.x,dy-b.y)<1e-6 and abs(start_pose.heading_error_to(goal)-b.yaw)<1e-6
    assert log["outcome"]=="COMPLETED" and log["neutral_confirmed"] and log["disarm_ack"]
    assert hw["inside"] and not hw["collision"] and hw["effort"]==0 and hw["state"]=="DISARMED"
    assert hw["position_cm"]<=5 and hw["heading_deg"]<=5 and hw["native"]==27
    report=dict(simulation=True,case=name,seed=seed,renderer=renderer,frames=len(moving),
                final_goal=final_goal,lag_frames=lag,recovery=stall,first_outcome=initial["outcome"],
                run_window_s=finish-start,
                max_frame_gap_ms=round(1000*float(np.diff(moving).max()),2),
                first_digest=first,second_digest=second,starts=len(files),goal=[dx,dy,start_pose.heading_error_to(goal)],
                controller=log["control_host"],commands=log["commands_sent"],firmware=hw)
    save(folder/"summary.json",report)
    print(report,flush=True)


if __name__=="__main__":
    parser=ArgumentParser()
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--case",choices=("forward","reverse","left","right","parallel","mirror","free"),default="reverse")
    parser.add_argument("--seed",type=int)
    parser.add_argument("--peer",action="store_true")
    parser.add_argument("--blocked",action="store_true")
    parser.add_argument("--stall",action="store_true")
    parser.add_argument("--lag",type=int,choices=range(5),default=0)
    args=parser.parse_args()
    if args.peer:
        peer(args.out.resolve(),args.case,args.seed,args.lag,args.stall)
    else:
        drive_ui(args.out.resolve(),args.case,args.seed,args.blocked,args.lag,args.stall)
