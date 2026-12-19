"""Đỗ giữa hai hộp trên sàn trống, chấm độc lập bằng tư thế thật của xe mô phỏng."""
import math

import pytest

from autopark.domain.types import Bounds, Obstacle, ParkingGoal, Pose, Scenario
from autopark.evaluation.collision_oracle import pose_ok
from autopark.evaluation.parking_rehearsal import inside_bay
from autopark.lidar.pose_config import load_lidar_pose_config
from autopark.storage.vehicle_trial import load_demo_bays
from autopark.transport.protocol import Command, FrameParser
from tests.test_fsd_c1_drive import CFG, Rig, check_assisted_command


def floor_layout(mode, bay):
    start = load_lidar_pose_config().mount.vehicle_pose(Pose(0, 0, 0))
    slot = bay.slot(start)
    center = Pose(slot.cx, slot.cy, slot.yaw)
    goal = ParkingGoal(bay.goal(start, CFG))
    boxes = []
    for side in (-1, 1):
        if mode == "parallel":
            dx, dy = side * (slot.length + .20) / 2, 0
        else:
            dx, dy = 0, side * (slot.width + .15) / 2
        boxes.append(Obstacle(f"hop_{side}", *center.to_world(dx, dy), .20, .15, center.yaw))
    scene = Scenario(mode, Bounds(-1.8, -1.5, 2.2, 1.5), start, goal, boxes)
    return scene, slot


def exercise(mode, *, demo=True, seed=0, breakaway=126):
    scene, slot = floor_layout(mode, load_demo_bays()[mode])
    rig = Rig(breakaway=breakaway, scene=scene, scan_seed=seed)
    try:
        if not rig.plan_result.ok:
            return dict(status=rig.plan_result.status, reason=rig.plan_result.message)
        rig.link._segment_launch = False
        rig.link.parking_demo = demo
        rig.session.start_run()
        contacts = 0
        speeds = []
        xy = []
        for tick in range(1300):
            rig.port.advance(20)
            contacts += not pose_ok(CFG, rig.truth, scene.obstacles, scene.bounds)
            xy.append(scene.start.to_body(rig.truth.x, rig.truth.y))
            speeds.append(rig.velocity)
            if tick % 5 == 0:
                rig.scan()
            rig.session.advance(.02)
            if not rig.session.simulating:
                break
        rig.port.advance(200)
        packets = FrameParser().feed(b"".join(rig.port.written))
        commands = {m.sequence: m for m in packets if isinstance(m, Command) and m.enable}
        rows = [r for r in rig.link.command_rows if r["kind"] == "TRACK" and r["sent"]]
        boosts = [commands[r["seq"]] for r in rows if "khởi hành" in r["note"]]
        for row in rows:
            msg = commands[row["seq"]]
            if abs(msg.speed_mm_s) > 130:
                check_assisted_command(row, msg)
        return dict(status=rig.session.state.value, reason=rig.session.stop_reason,
                    plan_m=rig.session.trajectory.length, cusps=rig.session.trajectory.n_cusps,
                    assist=rig.link.demo_assist_active, inside=inside_bay(rig.truth, slot, CFG),
                    contacts=contacts, samples=len(speeds), xy_cm=100*rig.truth.distance_to(scene.goal.pose),
                    yaw_deg=abs(math.degrees(rig.truth.heading_error_to(scene.goal.pose))),
                    peak=max(abs(m.speed_mm_s) for m in commands.values()) if commands else 0,
                    boost_count=len(boosts), boost_max_ttl=max((m.validity_ms for m in boosts), default=0),
                    forward=any(v>.005 for v in speeds), reverse=any(v<-.005 for v in speeds),
                    final_board=rig.fw.state.name, final_effort=rig.fw.effort_permille,
                    disarm_ack=rig.link._end_disarmed, trace=xy)
    finally:
        rig.close()


@pytest.mark.parametrize("mode", ["forward", "reverse", "parallel"])
def test_two_boxes_in_live_scan(mode):
    report = exercise(mode)
    assert report["status"] == "COMPLETED", report.get("reason")
    assert report["assist"] and report["inside"] and report["contacts"] == 0
    assert report["xy_cm"] < 5 and report["yaw_deg"] < 5
    assert report["peak"] <= (150 if mode == "forward" else 175) and report["boost_count"] > 0
    assert report["boost_max_ttl"] <= 100
    assert report["forward"] == (mode == "forward")
    assert report["reverse"] == (mode != "forward")
    assert report["disarm_ack"] and report["final_board"] == "DISARMED" and report["final_effort"] == 0


def test_unreachable_breakaway_stops_in_bay_profile():
    report = exercise("reverse", breakaway=176)
    assert report["status"] == "STOPPED" and "không tiến gần" in report["reason"]
    assert report["peak"] == 175 and report["disarm_ack"]
    assert not report["forward"] and not report["reverse"]
