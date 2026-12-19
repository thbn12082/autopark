"""Đo kín vòng theo thời gian thực với cổng giả. Không mở USB hoặc SSH.

Chạy tách biệt khỏi pytest vì mỗi bài cần chờ đúng thời gian di chuyển.
Chiều lái lấy từ số liệu cũ. Lực cản, độ trễ và quán tính chỉ là mô hình thử.
"""
import argparse
from collections import deque
import json
import math
import random
from pathlib import Path
from threading import Event
from time import perf_counter, sleep

from autopark.application.pi_parking import PiParking
from autopark.bootstrap.pi_parking import serve
from autopark.domain.sensors import LidarScan, SourceStamp
from autopark.domain.types import Bounds, Obstacle, ParkingGoal, ParkingSlot, Pose, Scenario
from autopark.evaluation.collision_oracle import pose_ok
from autopark.evaluation.parking_rehearsal import inside_bay
from autopark.simulation.vehicle import integrate_bicycle
from autopark.storage.vehicle_trial import load_demo_bays
from autopark.transport.firmware_model import FirmwareInputs
from autopark.transport.loopback import FirmwareSerialLoopback
from autopark.transport.pi_console import PiConsole, plan_digest
from autopark.transport.pi_devices import LocalScans
from autopark.transport.protocol import State
from autopark.transport.vehicle_io import Heartbeat
from tests.test_fsd_c1_drive import CFG, Rig


def layout(key, origin, seed=None):
    if key=="free":
        if seed is None:
            raise ValueError("Cần hạt giống cho đích tự do")
        # Sinh từ một cung có thể đi được, không cho bộ lập đường biết
        # cách tạo. Bốn tổ hợp tiến, lùi, trái và phải xen kẽ theo hạt.
        rng=random.Random(seed)
        direction=1 if seed%2==0 else -1
        side=1 if seed%4<2 else -1
        radius=rng.uniform(1.20,1.52)
        angle=math.radians(rng.uniform(18.,52.))
        entry,exit_len=rng.uniform(.08,.19),rng.uniform(.15,.28)
        goal=Pose(direction*(entry+radius*math.sin(angle)+exit_len*math.cos(angle)),
                  side*(radius*(1-math.cos(angle))+exit_len*math.sin(angle)),
                  direction*side*angle)
        x,y=goal.to_world(CFG.length/2-CFG.rear_overhang,0.)
        length,width=rng.uniform(.44,.57),rng.uniform(.43,.55)
    elif key in ("left", "right"):
        side = 1 if key == "left" else -1
        goal = Pose(.45, .65*side, -side*math.pi/2)
        length, width = .46,.44
        x,y=goal.to_world(CFG.length/2-CFG.rear_overhang,0.)
    else:
        b=load_demo_bays()["parallel" if key=="mirror" else key]
        length,width=b.length_m,b.width_m
        x,y=b.center_x_m,b.center_y_m
        if key=="mirror":
            y=-y
        goal=Pose(x-CFG.length/2+CFG.rear_overhang,y,0.)
    if seed is not None and key!="free":
        # Rút tọa độ trước khi tạo tia C1. Không gửi tên tình huống cho Pi.
        rng=random.Random(seed)
        yaw=goal.yaw+math.radians(rng.uniform(-6.,6.))
        goal=Pose(goal.x+rng.uniform(-.08,.08),goal.y+rng.uniform(-.045,.045),yaw)
        x,y=goal.to_world(CFG.length/2-CFG.rear_overhang,0.)
        length+=rng.uniform(-.025,.06)
        width+=rng.uniform(-.025,.055)
    bay=ParkingSlot(*origin.to_world(x,y),origin.yaw+goal.yaw,length,width)
    dx,dy=((length+.20)/2,0.) if key in ("parallel","mirror") else (0.,(width+.15)/2)
    boxes=[Obstacle(str(i),*Pose(bay.cx,bay.cy,bay.yaw).to_world(i*dx,i*dy),.20,.15,bay.yaw)
           for i in (-1,1)]
    world=Scenario("Thử Pi ngoại tuyến",Bounds(-1.8,-1.5,2.2,1.5),origin,ParkingGoal(origin),boxes)
    return world,bay,goal


class Plant(Rig):
    def __init__(self, name, seed=None):
        self.lag=deque([0.]*10)
        self.collision=False
        self.scene=None
        self.freeze=False
        self.motion_legs=[]
        super().__init__(.50,scan_seed=2 if seed is None else seed)
        self.scene,self.bay,self.target=layout(name,self.start,seed)
        self.scanner.scenario=self.scene

    def _tick(self, ms):
        effort=self.fw.effort_permille
        command=self.fw.steer_ref_mrad/1000
        self.efforts.append(effort)
        d=(effort>0)-(effort<0)
        if d != self.rolling_direction:
            if abs(effort)>=(160 if d < 0 else 135):
                self.rolling_direction=d
            elif abs(self.velocity)<.01:
                self.rolling_direction=0
        v=0.
        if d and self.rolling_direction==d:
            # Mức lùi giữ đà ở góc 14° của log là khoảng 146 phần nghìn,
            # tốc độ khoảng 88 mm/s. Giả định lực cản tăng theo góc.
            drag=(.06 if d<0 else .03)*min(1.,abs(command)/math.radians(14))
            v=d*max(0.,abs(effort)*.001-drag)
        self.velocity+=.1*(v-self.velocity)
        if self.freeze:
            self.velocity=0.
        if abs(self.velocity)>.04:
            leg=1 if self.velocity>0 else -1
            if not self.motion_legs or self.motion_legs[-1]!=leg:
                self.motion_legs.append(leg)
        gyro=0
        if self.truth is not None:
            self.lag.append(command)
            delayed=self.lag.popleft()
            gain=((.63,.95) if d<0 else (.49,.65))[delayed<0]
            phi=math.atan(gain*math.tan(delayed))
            prev=self.truth
            self.truth=integrate_bicycle(prev,self.velocity,phi,.01,CFG.wheelbase)
            if self.scene is not None and self.velocity:
                self.collision |= not pose_ok(CFG,self.truth,self.scene.obstacles,self.scene.bounds)
            gyro=round(prev.heading_error_to(self.truth)*100000)
        return FirmwareInputs(steer_valid=True,steer_mrad=self.fw.steer_ref_mrad,
                              speed_valid=False,imu_valid=True,gyro_z_mrad_s=gyro)


class WallSerial:
    """Đồng hồ thật, đầu kia là mô hình giao thức và firmware 1.13."""
    def __init__(self, port):
        assert isinstance(port,FirmwareSerialLoopback)
        self.port=port
        self.origin=perf_counter()-port.clock()

    def sync(self):
        self.port.run_until(int((perf_counter()-self.origin)*1000))

    @property
    def in_waiting(self):
        self.sync()
        return self.port.in_waiting

    def read(self,n):
        if not self.in_waiting:
            sleep(.005)
        return self.port.read(n) if self.in_waiting else b""

    def write(self, data):
        self.sync()
        return self.port.write(data)

    def close(self):
        self.port.close()


class Laser:
    def __init__(self, rig):
        self.rig=rig
        self.t0=self.next=perf_counter()
        self.cancel=Event()
        self.transport=self

    def cancel_read(self):
        self.cancel.set()

    def read(self):
        self.next+=.1
        self.cancel.wait(max(0.,self.next-perf_counter()))
        now=perf_counter()
        angles,ranges=self.rig.scanner.scan(self.rig.truth)
        return LidarScan(SourceStamp("pi_lidar",now-self.t0,True,"lidar"),tuple(angles),tuple(ranges))


RECOVERY_TESTS = ("resume", "restall", "onbend", "aftershift")


class Screen:
    """Mô phỏng đường truyền SSH. Không cung cấp lệnh ga hoặc lái."""
    def __init__(self, car, rig, wire, delay, fault):
        self.car,self.rig,self.wire=car,rig,wire
        self.fault=fault
        self.delay=delay
        self.planned=self.started=False
        self.start_at=None
        self.t0=perf_counter()
        self.events=[]
        self.request="offline-1"
        self.legs=[]
        self.jitter=False
        self.drop=False
        self.recovered=False
        self.approvals=[]
        self.review_at=None
        self.waited=0.
        self.first_stop=None
        self.interruptions=[]
        self.displayed_ticket=self.review=None
        self.displayed_goal=None
        self.goal_shift=None
        self.previous=None
        self.rejected_old=0
        self.new_goal_ok=False
        self.blocked_old=False
        self.max_plan_gap=0.
        self.last_frame=0.
        self.planning=False

    def approve_recovery(self, m, elapsed):
        # Chỉ bộ thử đóng vai người dùng bấm lần thứ hai. Buộc phải có
        # một đường vừa hiển thị và một mã mới sau khi bo về trung tính.
        assert self.fault in RECOVERY_TESTS and len(self.approvals)==1
        assert self.first_stop["outcome"]=="STOPPED"
        assert self.first_stop["neutral_confirmed"] and self.first_stop["disarm_ack"]
        assert self.rig.fw.state==State.DISARMED and self.rig.fw.effort_permille==0
        assert m["request_id"]==self.request
        assert m["ticket"] and m["ticket"]==self.displayed_ticket
        assert m["ticket"] not in self.approvals
        if self.review_at is None:
            self.review_at=elapsed
            # Chỉ bộ chấm dùng tư thế thật của mô hình. Bộ bám vẫn dùng C1.
            goal=Pose(*self.displayed_goal)
            origin=self.car.session.scenario.start
            gx,gy=origin.to_body(goal.x,goal.y)
            target=Pose(*self.rig.truth.to_world(gx,gy),
                        self.rig.truth.yaw+origin.heading_error_to(goal))
            ref=Pose(*self.rig.start.to_world(self.rig.target.x,self.rig.target.y),
                     self.rig.start.yaw+self.rig.target.yaw)
            self.goal_shift=[round(1000*target.distance_to(ref),3),
                             round(abs(math.degrees(target.heading_error_to(ref))),3)]
        self.waited=elapsed-self.review_at
        return self.waited>=.6

    def inject_stall(self, elapsed):
        if self.rig.freeze:
            return
        if self.fault=="restall" and len(self.approvals)==2:
            if self.rig.truth.distance_to(self.frozen_at)<.04:
                return
        elif len(self.approvals)!=1:
            return
        elif self.fault in ("onbend","aftershift"):
            # Gây khựng khi mô hình đã thực sự vào cua, tránh đặt theo
            # thời gian tuyệt đối vì đoạn thẳng của mỗi bài dài khác nhau.
            if (abs(self.rig.velocity)<.04 or abs(self.rig.fw.steer_ref_mrad)<175
                    or abs(self.rig.start.heading_error_to(self.rig.truth))<math.radians(6)):
                return
            if self.fault=="aftershift" and (len(self.rig.motion_legs)<2 or self.rig.velocity>=0):
                return
        elif self.fault not in ("resume","restall","stall"):
            return
        self.interruptions.append(dict(seconds=round(elapsed,3),legs=list(self.rig.motion_legs),
                                       speed_mps=round(self.rig.velocity,3),
                                       steer_deg=round(math.degrees(self.rig.fw.steer_ref_mrad/1000),2)))
        self.frozen_at=self.rig.truth
        self.rig.freeze=True

    def write(self,data):
        m=json.loads(data)
        elapsed=perf_counter()-self.t0
        if self.planning:
            self.max_plan_gap=max(self.max_plan_gap,elapsed-self.last_frame)
        self.last_frame,self.planning=elapsed,m["planning"]
        if not self.events or self.events[-1][1]!=m["note"]:
            self.events.append((round(elapsed,3),m["note"]))
            print(self.events[-1],flush=True)
        if m.get("plan"):
            self.legs=[leg[0] for leg in m["plan"]["legs"]]
            self.displayed_ticket=m.get("ticket")
            self.review=plan_digest(m["request_id"],self.displayed_ticket,m["plan"])
            assert self.review==m["route"]
            self.displayed_goal=m["plan"]["goal"]
        approve=False
        if self.car.receipt and not self.car.loop and not m["running"]:
            if self.first_stop is None:
                self.first_stop=self.car.receipt
            if self.fault not in ("stall",*RECOVERY_TESTS) or len(self.approvals)>=2:
                self.wire.closed.set()
                return
            if not self.car.replan and not m.get("planning"):
                self.recovered=self.car.replanned and m["ready"]
                if not self.car.ticket or (self.recovered and self.fault=="stall"):
                    self.wire.closed.set()
                    return
                if self.recovered:
                    approve=self.approve_recovery(m,elapsed)
        if self.review_at is not None and len(self.approvals)==1:
            assert not m["running"] and self.rig.fw.state==State.DISARMED
        # Đã có kết quả từ chối cuối. Không chờ hết hạn của bài chạy
        # khi không có tác vụ nào còn xử lý yêu cầu vừa gửi.
        rejected = (self.planned and m["request_id"] == self.request and not m["planning"]
                    and not m["running"] and not self.car.replan and not self.car.receipt
                    and (self.started or not m["ticket"]))
        if rejected and self.fault=="swap" and self.previous and not self.started:
            # Đích B bị từ chối vẫn phải khóa A. Thử vé cũ khi Pi
            # đã trả lỗi, kiểm cả trạng thái bo ở phản hồi kế tiếp.
            assert not self.car.ticket and self.rig.fw.state==State.DISARMED
            assert not self.rig.fw.effort_permille and not self.approvals
            if not self.rejected_old:
                rid,key,old=self.previous
                self.wire.accept(dict(op="start",proof=m["proof"],request_id=rid,ticket=key,review=old))
                self.rejected_old+=1
                return
            self.blocked_old=True
        if rejected or elapsed > (75 if self.started else 20):
            self.wire.stop()
            self.wire.closed.set()
            return
        packet={"op":"pulse","proof":m["proof"]}
        if (m.get("ticket") and self.displayed_ticket==m["ticket"] and m.get("pose")
                and self.review==m.get("route")):
            packet["review"]=self.review
        if self.fault=="swap" and not self.started and self.planned and m["running"]:
            raise AssertionError("Đã nhận nhầm START cũ trước khi duyệt B")
        if not self.planned and m["can_plan"]:
            p=Pose(.38,0.,0.) if self.fault=="swap" else self.rig.target
            packet.update(op="plan",request_id=self.request,goal=[p.x,p.y,p.yaw])
            self.planned=True
        elif (not self.started or approve) and m["ready"] and m["request_id"]==self.request:
            assert self.legs
            if self.fault=="swap" and self.previous is None:
                # Đường A đã xem. Chọn B khác hẳn, vẫn giữ phiên USB.
                self.previous=(self.request,m["ticket"],self.review)
                self.request="offline-2"
                p=self.rig.target
                packet=dict(op="plan",proof=m["proof"],request_id=self.request,goal=[p.x,p.y,p.yaw])
                sleep(self.delay)
                self.wire.accept(packet)
                return
            if self.fault=="swap":
                old_id,old_ticket,old_review=self.previous
                assert self.rig.fw.state==State.DISARMED and not self.rig.fw.effort_permille
                assert self.review!=old_review and m["ticket"]!=old_ticket
                # Dùng cả ba cách ghép sai mã yêu cầu, vé và dấu vân tay.
                if self.rejected_old<3:
                    rid,key,proof=((old_id,old_ticket,old_review),
                                   (self.request,old_ticket,self.review),
                                   (self.request,m["ticket"],old_review))[self.rejected_old]
                    self.wire.accept(dict(op="start",request_id=rid,ticket=key,review=proof,proof=m["proof"]))
                    self.rejected_old+=1
                    return
                p=Pose(*self.displayed_goal)
                s=self.car.session.scenario.start
                x,y=s.to_body(p.x,p.y)
                self.new_goal_ok=(math.hypot(x-self.rig.target.x,y-self.rig.target.y)<1e-6
                                  and abs(s.heading_error_to(p)-self.rig.target.yaw)<1e-6)
                assert self.new_goal_ok
            packet.update(op="start",ticket=m["ticket"],request_id=self.request)
            assert m["ticket"]==self.displayed_ticket and m["ticket"] not in self.approvals
            self.approvals.append(m["ticket"])
            if approve:
                self.rig.freeze=False
            self.started=True
            self.start_at=perf_counter()
        elif self.started and m["running"] and perf_counter()-self.start_at>1.:
            if self.fault=="disconnect":
                self.drop=True
                return
            self.inject_stall(elapsed)
            if not self.jitter:
                sleep(.09)
                self.jitter=True
        sleep(self.delay)
        self.wire.accept(packet)

    def flush(self):
        pass


def trial(name, folder, delay=.02, fault=None, seed=None):
    rig=Plant(name,seed)
    serial=WallSerial(rig.port)
    rig.io.transport=serial
    rig.io.clock=lambda:perf_counter()-serial.origin
    # Chuỗi địa chỉ chỉ dùng để chọn đúng bảng đo. Không tạo kết nối mạng.
    car=PiParking(rig.io,CFG,"192.168.1.77",root=folder/"trials")
    assert car.profile is None and car.idle()
    wire=PiConsole()
    ui=Screen(car,rig,wire,delay,fault)
    beat=Heartbeat(rig.io)
    beat.start()
    try:
        with LocalScans(Laser(rig),car.ingest) as scans:
            try:
                serve(car,scans,wire,ui)
            finally:
                wire.stop()
                car.close()
    finally:
        beat.stop()
        rig.close()
    report=car.receipt or {}
    target=Pose(*rig.start.to_world(rig.target.x,rig.target.y),rig.start.yaw+rig.target.yaw)
    error=rig.truth.distance_to(target)
    angle=abs(math.degrees(rig.truth.heading_error_to(target)))
    stopped=bool(report.get("neutral_confirmed") and report["disarm_ack"] and
                 not rig.fw.effort_permille and rig.fw.state==State.DISARMED)
    passed=bool(stopped and not rig.collision and report.get("outcome")=="COMPLETED"
                and error <= .05 and angle<=5 and inside_bay(rig.truth,rig.bay,CFG))
    if fault in RECOVERY_TESTS:
        second=bool(ui.recovered and len(ui.approvals)==2 and ui.waited>=.6 and report.get("replanned")
                    and ui.first_stop is not report and not car.replan
                    and ui.goal_shift[0] <= 10. and ui.goal_shift[1] <= 1.)
        if fault=="restall":
            passed=bool(second and stopped and not rig.collision and report.get("outcome")=="STOPPED"
                        and len(ui.interruptions)==2 and not car.ticket)
        else:
            passed=bool(passed and second and len(ui.interruptions)==1)
    elif fault=="swap":
        passed=bool(passed and ui.new_goal_ok and ui.rejected_old==3 and len(ui.approvals)==1)
    elif fault:
        passed=bool(stopped and not rig.collision and report.get("outcome")=="STOPPED"
                    and (ui.recovered if fault=="stall" else ui.drop))
    item=dict(case=name,simulation=True,delay_ms=delay*1000,fault=fault,passed=passed,
              variant_seed=seed,rejected_old=ui.rejected_old,new_goal_ok=ui.new_goal_ok,
              blocked_old=ui.blocked_old,board_state=rig.fw.state.name,effort=rig.fw.effort_permille,
              target=[rig.target.x,rig.target.y,math.degrees(rig.target.yaw)],
              bay=[rig.bay.length,rig.bay.width],max_plan_gap_ms=round(1000*ui.max_plan_gap,3),
              approvals=len(ui.approvals),review_seconds=round(ui.waited,3),interruptions=ui.interruptions,
              new_goal_error_mm_deg=ui.goal_shift,first_outcome=(ui.first_stop or {}).get("outcome"),
              first_neutral=(ui.first_stop or {}).get("neutral_confirmed"),
              events=ui.events,legs=ui.legs,position_cm=round(error*100,3),yaw_deg=round(angle,3),
              stopped=stopped,collision=rig.collision,replanned=ui.recovered,
              commands=report.get("commands_sent"),result=report.get("outcome"),
              loop=report.get("control_loop"),imu=report.get("imu_pose_updates"),
              ekf=report.get("ekf_pose_updates"))
    folder.mkdir(exist_ok=True,parents=True)
    (folder/"summary.json").write_text(json.dumps(item,ensure_ascii=False,indent=2),encoding="utf8")
    print(item,flush=True)
    return passed


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("name",choices=("forward","reverse","left","right","parallel","mirror","free"))
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--fault",choices=("disconnect","stall","swap",*RECOVERY_TESTS))
    parser.add_argument("--seed",type=int)
    args=parser.parse_args()
    raise SystemExit(0 if trial(args.name,args.output,fault=args.fault,seed=args.seed) else 1)
