"""Thử nghiệm Decisions API (autopark/decision): kiểm đường ống bằng bộ não cục bộ, không gọi mạng."""
from pathlib import Path

from autopark.decision.bench import ROOT, run_brain, scenarios
from autopark.decision.brain import DONE, MOVES, GreedyBrain, observe
from autopark.storage.scenario_store import load_vehicle_config


def _cfg():
    return load_vehicle_config(ROOT / "configs" / "vehicle_measured.json")


def test_moves_are_forward_and_reverse_with_five_steer_levels():
    assert len(MOVES) == 20
    assert {d for d, _, _ in MOVES.values()} == {1, -1}
    assert {length for _, _, length in MOVES.values()} == {0.08, 0.03}
    assert DONE not in MOVES


def test_observation_has_goal_lidar_and_bumpers():
    cfg = _cfg()
    name, sc = [s for s in scenarios(cfg) if s[0] == "lui_vao_khe"][0]
    obs = observe(sc, cfg, sc.start, sc.goal.pose, [], 0, 10, 0)
    assert set(obs.data) >= {"goal_in_car_frame", "lidar_min_distance_cm_by_direction", "bumper_distance_cm"}
    assert len(obs.data["lidar_min_distance_cm_by_direction"]) == 12
    assert set(obs.tof) == {"front", "rear", "left", "right"}


def test_greedy_brain_parks_in_the_simple_slot():
    cfg = _cfg()
    name, sc = [s for s in scenarios(cfg) if s[0] == "lui_vao_khe"][0]
    r = run_brain(GreedyBrain(cfg), name, sc, cfg, max_steps=40)
    assert r.success and not r.collided
