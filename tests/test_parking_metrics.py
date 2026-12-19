"""Kiểm bộ chấm bằng hình học và đồng hồ độc lập."""
import csv
import json
import math

import pytest

from autopark.domain.types import ParkingGoal, Pose, VehicleState
from autopark.evaluation.parking_metrics import export_results, measure
from autopark.evaluation.parking_rehearsal import BAYS, DATA, inside_bay, marked_bay
from autopark.domain.types import Scenario, Bounds
from autopark.storage.scenario_store import load_vehicle_config


@pytest.mark.parametrize("sign", [1, -1])
def test_straight_uses_board_neutral_and_two_c1_frames(sign):
    from autopark.evaluation.parking_metrics import measure_straight
    start = Pose(1., 2., math.pi/2)
    def scan(t, x):
        return dict(phase="run", decision="OK", t_io_scan=t, vehicle_x=1., vehicle_y=2.+sign*x)
    samples = [scan(0, .002), scan(.1, .003), scan(.2, .010), scan(.3, .018),
               scan(.4, .027), scan(.5, .030), scan(.6, .030), scan(.7, .030), scan(.8, .030)]
    feedback = [dict(t_io=.05, effort=.12*sign), dict(t_io=.25, effort=.1*sign),
                dict(t_io=.35, effort=0.)]
    result = measure_straight(start, samples, feedback)
    assert result["launch_delay_s"] == pytest.approx(.15)
    assert result["effort_at_motion"] == pytest.approx(.12*sign)
    assert result["coast_m"] == pytest.approx(.0075)
    assert result["displacement_m"] == pytest.approx(.03*sign)
    assert measure_straight(start, samples[:4], feedback)["coast_m"] is None
    assert measure_straight(start, samples, feedback[:2])["coast_m"] is None


def test_observed_reverse_and_wrap():
    points = [(0, .1), (.01, 0), (.01, -.001), (.01, -.1), (0, -.1), (-.01, 0), (-.01, .2)]
    samples = [VehicleState(Pose(x, 0, math.radians(-179)), v, 0., i*.1) for i, (x,v) in enumerate(points)]
    goal = ParkingGoal(Pose(.02, .04, math.radians(179)))
    metrics = measure(samples, goal)
    assert metrics.seconds == pytest.approx(.6)
    assert metrics.distance_m == pytest.approx(.03)
    assert metrics.reverse_m == pytest.approx(.02)
    assert metrics.changes == 2
    assert metrics.position_error_m == pytest.approx(.05)
    assert metrics.heading_error_deg == pytest.approx(2.)
    with pytest.raises(ValueError):
        measure([samples[1],samples[0]], goal)
    assert measure([], goal).changes is None


def test_bay_geometry_and_fixtures():
    from hashlib import sha256
    cfg = load_vehicle_config(DATA.parents[1]/"configs/vehicle_measured.json")
    sc = Scenario("thử", Bounds(-2,-2,2,2), Pose(0,0,0), ParkingGoal(Pose(0,0,0)))
    for bay in BAYS:
        scenario, slot = marked_bay(sc, cfg, bay)
        assert inside_bay(scenario.goal.pose, slot, cfg) == (bay.width >= cfg.width)
        assert len(scenario.obstacles) == 2 and not sc.obstacles
    for spec in json.loads((DATA/"cases.json").read_text(encoding="utf-8")):
        assert sha256((DATA/spec["file"]).read_bytes()).hexdigest() == spec["sha256"]


def test_empty_export(tmp_path):
    assert export_results(iter([]), tmp_path)["fraction_parked"] is None
    with (tmp_path/"results.csv").open(encoding="utf-8-sig") as f:
        assert list(csv.DictReader(f)) == []

def test_report_for_saved_session(tmp_path, scenario, cfg, monkeypatch):
    import autopark.storage.run_store as store
    from tests.test_phase0 import straight_session, finish
    monkeypatch.setattr(store, "environment", lambda: {"offline": True})
    session = straight_session(scenario, cfg)
    try:
        session.start_run()
        finish(session)
        folder = store.export_run(session, tmp_path / "session")
        metrics = json.loads((folder/"parking_metrics.json").read_text(encoding="utf-8"))
        assert metrics["source"] == "sim_vehicle"
        assert metrics["state"] == session.state.value
        assert metrics["position_error_m"] == pytest.approx(session.report.position_error)
        assert metrics["seconds"] == pytest.approx(session.report.sim_time)
    finally:
        session.close()


def test_estimate_from_c1_uses_observed_speed():
    from autopark.evaluation.parking_metrics import measure_tracking
    row = dict(kind="TRACK", obs_x=0., obs_y=0., obs_speed_mps=0., obs_steer_deg=0.,
               obs_yaw_deg=0., t_session=0., pose_source="C1", target_speed_mps=.12)
    goal = ParkingGoal(Pose(-.1, 0., 0.))
    result = measure_tracking([row, dict(row, t_session=1., obs_x=-.1, obs_speed_mps=-.1),
                               {"kind":"STOP"}], goal)
    assert result.reverse_m == pytest.approx(.1) and result.position_error_m == 0
