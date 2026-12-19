"""Kiểm màn hình Pi bằng ống lệnh cục bộ. Không nối SSH, ESP32 hay camera."""
import sys
import time

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from autopark.ui.pi_fsd import overlay, PiView


def test_overlay_rear_axle_and_signed_legs():
    plan = {"goal":[3.,2.,np.pi], "legs":[[-1,[[3.,1.],[3.,2.]]]]}
    data = overlay(plan, (3.,1.,np.pi/2), -.1)
    assert data.lights == -1 and data.path[0][1] == -1
    assert data.goal == pytest.approx((1.,0.,np.pi/2))
    np.testing.assert_allclose(data.path[0][0], [[0.,0.],[1.,0.]], atol=1e-12)


PEER = """
import json,sys,math
from autopark.transport.pi_console import plan_digest
route = None
ticket = request_id = stop_id = None
active = False
plan = None
for i in range(400):
    row = dict(proof=str(i),ticket=ticket,request_id=request_id,stop_id=stop_id,running=active,ready=bool(ticket),can_plan=not active,
               note='test',pose=[0.,0.,0.],scan=[[k*math.pi/64,1.] for k in range(-64,64)])
    if plan:
        route = plan_digest(request_id, ticket, plan)
        row['plan'] = plan
        plan = None
    row["route"] = route if ticket else None
    print(json.dumps(row),flush=True)
    line = sys.stdin.readline()
    if not line:
        break
    msg=json.loads(line)
    op=msg['op']
    if op=='stop':
        stop_id = msg["stop_id"]
        active = False
        ticket = None
    elif op=='plan':
        request_id=msg["request_id"]
        ticket='ok'
        plan=dict(goal=msg['goal'],legs=[[-1,[[0.,0.],msg['goal'][:2]]]])
    elif op=='start':
        assert msg['ticket']==ticket and msg["request_id"]==request_id and msg['review']==route
        ticket=None
        active=True
    else:
        assert op=='pulse'
    import time
    time.sleep(.03)
"""


def test_pi_view_issues_one_plan_start_and_stop():
    app = QApplication.instance() or QApplication([])
    w = PiView([sys.executable, "-B", "-u", "-c", PEER])
    def wait(condition):
        deadline = time.monotonic()+5
        while not condition() and time.monotonic()<deadline:
            app.processEvents()
            time.sleep(.005)
        assert condition(), w.note.text()
    try:
        w.show()
        wait(w.make.isEnabled)
        assert not w.run.isEnabled()
        w.select_goal(-.8,.3,-1.)
        w.make.click()
        wait(w.run.isEnabled)
        assert w.view.plan_overlay.goal == pytest.approx((-.8,.3,-1.))
        w.view.use_preset("bam_sau")
        w.run.click()
        wait(lambda: w.active and w.pending is None and w.ticket is None and w.view.plan_overlay.path)
        assert not w.run.isEnabled()
        w.stop()
        wait(lambda: not w.active and w.make.isEnabled())
        assert not w.run.isEnabled()
    finally:
        w.close()
        app.processEvents()


# Tiến trình giả gửi đường mới đúng một lần, sau đó chỉ nhắc mã đường.
# Không mở kênh SSH, không có cơ cấu chấp hành.
REPLAN_PEER = """
import json, sys, time, math
from autopark.transport.pi_console import plan_digest
route = None
request_id = ticket = plan = None
starts = ticks = 0
running = False
for i in range(450):
    planning = starts == 1 and 6 <= ticks < 10
    if starts == 1 and ticks == 6:
        running = False
    if starts == 1 and ticks == 10:
        ticket = "replacement"
        plan = dict(goal=[-.6,.2,-.5], legs=[[-1, [[0.,0.],[-.6,.2]]]])
    row = dict(proof=str(i), ticket=ticket, request_id=request_id, running=running,
               ready=bool(ticket), planning=planning, can_plan=not running and not planning,
               note=f"{starts}/{ticks}", pose=[0.,0.,0.], scan=[[k*math.pi/64,1.] for k in range(-64,64)])
    if plan is not None:
        route = plan_digest(request_id, ticket, plan)
        row["plan"], plan = plan, None
    row["route"] = route if ticket else None
    print(json.dumps(row),flush=True)
    msg = json.loads(sys.stdin.readline())
    if msg["op"] == "stop":
        break
    assert msg["proof"] == str(i)
    if msg["op"] == "plan":
        assert not starts
        request_id = msg["request_id"]
        ticket = "initial"
        plan = dict(goal=msg["goal"], legs=[[-1, [[0.,0.],msg["goal"][:2]]]])
    elif msg["op"] == "start":
        assert msg["ticket"] == ticket and msg["request_id"] == request_id and msg["review"]==route
        assert starts == 0 or (starts == 1 and ticks >= 15 and ticket == "replacement")
        starts += 1
        running = True
        ticks = 0
        ticket = None
    else:
        assert msg["op"] == "pulse"
    ticks += 1
    time.sleep(.03)
"""


def test_review_new_path_in_other_view_before_second_start():
    app = QApplication.instance() or QApplication([])
    w = PiView([sys.executable, "-B", "-u", "-c", REPLAN_PEER])
    def wait(condition):
        deadline = time.monotonic()+7.
        while not condition() and time.monotonic()<deadline:
            app.processEvents()
            time.sleep(.005)
        assert condition(), w.note.text()
    try:
        w.show()
        wait(w.make.isEnabled)
        w.select_goal(-.8,.3,-.5)
        w.make.click()
        wait(lambda: w.run.isEnabled() and w.ticket=="initial")
        request = w.request_id
        w.run.click()
        wait(lambda: w.awaiting_plan and not w.active)
        assert w.ticket is None and not w.run.isEnabled()
        w.view.use_preset("bam_sau")
        wait(lambda: w.run.isEnabled() and w.ticket=="replacement")
        wait(lambda: w.note.text().startswith("1/") and int(w.note.text().split("/")[1])>=16)
        assert w.request_id == request and not w.active
        assert w.view.plan_overlay.goal == pytest.approx((-.6,.2,-.5))
        w.run.click()
        wait(lambda: w.active and w.note.text().startswith("2/"))
        assert w.ticket is None and not w.run.isEnabled()
    finally:
        w.close()
        app.processEvents()


@pytest.mark.parametrize("late",["different_request","missing_drawing","altered","not_ready","same_ticket"])
def test_pi_view_never_pairs_an_old_route_with_a_new_ticket(monkeypatch,late):
    import json
    from collections import deque
    from PySide6.QtCore import QProcess
    from autopark.ui import pi_fsd
    from autopark.transport.pi_console import plan_digest

    class Pipe(QProcess):
        def start(self,*args):
            self.frames=deque()
            self.sent=[]
        def canReadLine(self):
            return bool(self.frames)
        def readLine(self):
            return self.frames.popleft()
        def write(self,data):
            self.sent.append(json.loads(data))
        def state(self):
            return QProcess.ProcessState.Running
        def waitForFinished(self,*args):
            return True
    monkeypatch.setattr(pi_fsd,"QProcess",Pipe)
    app=QApplication.instance() or QApplication([])
    w=PiView(["khong-mo-ssh"])
    w.timer.stop()
    def frame(ticket,goal,rid,*,draw=True,ready=True,wrong=False,stop_id=None):
        plan=dict(goal=goal,legs=[[-1,[[0.,0.],goal[:2]]]])
        key=plan_digest(rid,ticket,plan) if ticket else None
        packet=dict(request_id=rid,stop_id=stop_id,ready=ready,ticket=ticket,route=key,pose=[0.,0.,0.],
                    running=False,planning=False,can_plan=True,note="thu",proof="live",
                    scan=[[k*.04,1.] for k in range(-64,64)])
        if draw:
            packet["plan"]=dict(plan,goal=[.7,.3,.1]) if wrong else plan
        w.proc.frames.append(json.dumps(packet).encode())
        w.receive()
    try:
        w.show()
        app.processEvents()
        a,b=[-.5,.1,.05],[-.8,.3,.2]
        frame(None,a,None,draw=False,ready=False)
        w.select_goal(*a)
        w.make.click()
        req=w.request_id
        frame(None,a,None,draw=False,ready=False)
        frame("one",a,req)
        assert w.run.isEnabled() and w.ticket=="one"
        if late=="different_request":
            w.select_goal(*b)
            assert not w.run.isEnabled() and w.proc.sent[-1]["op"]=="stop"
            cancelled = w.proc.sent[-1]["stop_id"]
            # Không chấp nhận khung cũ, mã cũ hay mã đúng nhưng còn vé A.
            frame("one",a,req)
            frame(None,a,req,draw=False,ready=False,stop_id="stop-cu")
            frame("one",a,req,stop_id=cancelled)
            assert not w.run.isEnabled() and not w.make.isEnabled()
            assert not w.view.plan_overlay.path and w.view.plan_overlay.goal==pytest.approx(b)
            w.make.click()
            assert w.request_id is None
            frame(None,a,req,draw=False,ready=False,stop_id=cancelled)
            assert w.make.isEnabled() and not w.run.isEnabled()
            w.make.click()
            new=w.request_id
            assert new and new!=req
            frame(None,a,req,draw=False,ready=False)
            frame("one",a,req)
            assert not w.run.isEnabled() and w.view.plan_overlay.goal==pytest.approx(b)
            frame("two",b,new)
            assert w.run.isEnabled() and w.ticket=="two"
        elif late in ("missing_drawing","altered"):
            frame("two",b,req,draw=late=="altered",wrong=True)
            assert not w.run.isEnabled() and w.ticket is None and not w.view.plan_overlay.path
            assert not w.proc.sent[-1].get("review")
            frame("two",b,req)
            assert w.run.isEnabled() and w.ticket=="two"
        else:
            w.run.click()
            frame("one",a,req,draw=False,ready=late!="not_ready")
            frame("one",a,req)
            assert not w.run.isEnabled()
            if late=="same_ticket":
                assert w.active and not w.make.isEnabled() and not w.view.goal_editable
        starts=[m for m in w.proc.sent if m["op"]=="start"]
        assert len(starts)==int(late=="same_ticket")
    finally:
        w.close()
        app.processEvents()
