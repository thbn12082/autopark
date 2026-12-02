"""Ma trận tự đỗ dùng kích thước đo thật và chấm hình học độc lập, không thiết bị."""
from pathlib import Path
from types import SimpleNamespace

from autopark.domain.types import Pose, ParkingMode
from autopark.evaluation import parking_suite as suite
from autopark.evaluation.collision_oracle import pose_ok
from autopark.storage.scenario_store import load_vehicle_config


def test_matrix_has_independent_seed_rotation_modes_and_invalid_start():
    cfg = load_vehicle_config(suite.ROOT / "configs/vehicle_measured.json")
    cases = suite.cases((0, 1, 2))
    ids = [c.id for c in cases]
    assert len(ids) == len(set(ids)) == 13
    assert {c.kind for c in cases} == {"perpendicular", "parallel"}
    assert {c.mode for c in cases if c.mode is not None} == {ParkingMode.HEAD_IN, ParkingMode.REVERSE_IN}
    for c in cases:
        valid = pose_ok(cfg, c.scenario.start, c.scenario.obstacles, c.scenario.bounds)
        assert valid == (c.expected == "complete"), c.id
    assert suite.source_fingerprint() == suite.source_fingerprint()


def test_evaluator_rejects_claimed_completion_with_oracle_collision(monkeypatch):
    cfg = load_vehicle_config(suite.ROOT / "configs/vehicle_measured.json")
    case = suite.cases((0,))[0]
    obstacle = case.scenario.obstacles[0]
    bad = SimpleNamespace(pose=Pose(obstacle.cx, obstacle.cy, obstacle.yaw), speed=0.0)
    good = SimpleNamespace(pose=case.scenario.start, speed=0.0)
    fake = SimpleNamespace(ok=True, candidates=[SimpleNamespace(kind=case.kind)], chosen=0, mode=ParkingMode.REVERSE_IN,
                           plan=SimpleNamespace(trajectory=SimpleNamespace(points=[good, bad])),
                           run_scenario=case.scenario,
                           rollout=SimpleNamespace(states=[good, bad], report=SimpleNamespace(final_state=bad, collided=False)))
    monkeypatch.setattr(suite.slot_run, "park_in_found_slot", lambda *_a, **_k: fake)
    monkeypatch.setattr(suite.slot_run, "to_dict", lambda _r: {"ok": True})
    _, row = suite.evaluate(case, cfg)
    assert row["verdict"] == "FAIL" and row["oracle_bad"] == 1 and row["planned_bad"] == 1


def test_evaluator_rejects_wrong_destination_even_if_rollout_claims_success(monkeypatch):
    cfg = load_vehicle_config(suite.ROOT / "configs/vehicle_measured.json")
    case = suite.cases((0,))[0]
    wrong = SimpleNamespace(pose=case.scenario.start, speed=0.0)
    fake = SimpleNamespace(ok=True, candidates=[SimpleNamespace(kind=case.kind)], chosen=0, mode=ParkingMode.REVERSE_IN,
                           plan=SimpleNamespace(trajectory=SimpleNamespace(points=[wrong])),
                           run_scenario=case.scenario,
                           rollout=SimpleNamespace(states=[wrong], report=SimpleNamespace(final_state=wrong, collided=False)))
    monkeypatch.setattr(suite.slot_run, "park_in_found_slot", lambda *_a, **_k: fake)
    monkeypatch.setattr(suite.slot_run, "to_dict", lambda _r: {"ok": True})
    _, row = suite.evaluate(case, cfg)
    assert row["verdict"] == "FAIL" and not row["oracle_goal_ok"] and row["oracle_bad"] == 0
