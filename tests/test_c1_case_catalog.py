"""Kiểm các bài C1 qua hai giao diện dùng chung và bộ lập đường thật, không mở thiết bị."""
import numpy as np
import pytest

from autopark.application.c1_cases import SLOT_MODES
from autopark.application.lidar_real_parking import RealLidarMap, scenario_from_map
from autopark.application.scenario_catalog import entries
from autopark.application.session import SessionState
from autopark.domain.types import ParkingSlot, Pose
from autopark.perception.costmap import FREE, OCCUPIED, GridSpec
from autopark.planning.route_intent import route_matches
from autopark.planning.slot_finder import KIND_MODES, PARALLEL, PERPENDICULAR, SlotCandidate
from autopark.ui.slot_picker import scene_signature
from tests.test_fsd_goal_sync import observer


def install_scene(observer):
    app, window = observer
    panel = window.fsd_2d
    grid = GridSpec(-2, 2, -2, 2, .02)
    states = np.full(grid.shape, FREE, dtype=np.int8)
    states[75:82, 140:145] = OCCUPIED
    real = RealLidarMap(states, grid, Pose(-.25, .1, .73), ["synthetic"])
    scene = scenario_from_map(real, panel.session.cfg)
    assert panel.use_real_lidar_map(real, scene)
    panel.slot_picker.real_map = real, scene
    panel._refresh_all()
    panel.fsd.drive_bar.refresh(force=True)
    return panel, real, scene


def test_menu_binds_all_cases_to_same_live_scene(observer):
    panel, real, scene = install_scene(observer)
    original = (id(scene.obstacles), scene.start, scene.bounds, panel.session.cfg)
    near = ParkingSlot(.5, .3, 1., .5, .31)
    slots = [SlotCandidate(k, near, KIND_MODES[k], .1, 0., False) for k in (PARALLEL, PERPENDICULAR)]
    panel.slot_picker.show(slots, scene_signature(panel.session))
    visible = entries()
    assert len(visible) == 34 and panel.combo_case.count() == 0
    assert panel.combo_case.isHidden()
    for entry in visible:
        assert panel.select_c1_case(entry.key)
        snap = panel.fsd.drive_bar.bridge.snapshot()
        assert panel.fsd.drive_bar.bridge.service.case_key == entry.key
        assert panel.slot_picker.active_real_map() is real
        assert (id(scene.obstacles), scene.start, scene.bounds, panel.session.cfg) == original
        assert panel.session.run_link is None and panel.session.trajectory is None and not snap.can_run
        if "refuse_" in entry.key or entry.key == "park_invalid_start":
            assert not snap.can_plan and "Từ chối" in snap.label
        elif entry.key in SLOT_MODES:
            assert snap.can_plan and snap.mode == SLOT_MODES[entry.key].value
            assert snap.goal_source == "slot"
        else:
            ref = entry.build().scenario
            assert snap.can_plan and snap.goal_source == "manual"
            assert scene.start.to_body(scene.goal.pose.x, scene.goal.pose.y) == pytest.approx(
                ref.start.to_body(ref.goal.pose.x, ref.goal.pose.y))
            assert scene.goal.tolerance_xy == ref.goal.tolerance_xy


def test_no_matching_slot_invalidates_ready_run_and_manual_edit_restores_tolerance(observer):
    panel, real, scene = install_scene(observer)
    old_tol = scene.goal.tolerance_xy
    assert panel.select_c1_case("maneuver_door_forward_center")
    assert panel.plan(sync=True).ok
    assert panel.session.state == SessionState.READY
    assert panel.select_c1_case("demo_vuong_goc")
    assert panel.session.trajectory is None and not panel.follow_action.isEnabled()
    assert "chưa tìm thấy khe" in panel.fsd_status.text()
    assert not panel.fsd.drive_bar.bridge.snapshot().can_plan
    assert panel.select_c1_case("maneuver_slot_reverse_center")
    assert panel.fsd.drive_bar.bridge.set_goal(.35, 0, 0)
    assert panel.session.route_intent is None and scene.goal.tolerance_xy == old_tol
    assert panel.fsd.drive_bar.bridge.service.case_key is None


@pytest.mark.parametrize("key", ["maneuver_columns_left_s", "maneuver_columns_right_s",
                                  "maneuver_correction_left_two_cusps", "maneuver_correction_right_two_cusps",
                                  "maneuver_turn_left_reverse", "maneuver_turn_right_forward"])
def test_shape_is_planned_and_previewed_against_c1(observer, key):
    panel, _, _ = install_scene(observer)
    assert panel.select_c1_case(key)
    result = panel.plan(sync=True)
    assert result.ok, result.message
    assert route_matches(panel.session.route_intent, result.trajectory)
    preview = panel.session.begin_preview()
    assert preview.report.completed and not preview.report.collided
    assert preview.report.position_error <= .03


@pytest.mark.parametrize("layout,mode", [("forward", "head_in"), ("reverse", "reverse_in"), ("parallel", "parallel")])
def test_two_realistic_boxes_are_seen_and_driven_in_loopback(layout, mode):
    from autopark.application.slot_search import search
    from autopark.domain.types import ParkingMode
    from autopark.evaluation.parking_rehearsal import inside_bay
    from tests.test_classroom_demo import CFG, Rig, floor_layout, load_demo_bays
    scene, _ = floor_layout(layout, load_demo_bays()[layout])
    rig = Rig(scene=scene, breakaway=126)
    try:
        scan_map = rig.source.estimator.lmap
        real = RealLidarMap(scan_map.states, scan_map.grid, rig.start, ["synthetic"])
        candidates = search(rig.session.scenario, CFG, real_map=real)
        key = "demo_song_song" if layout == "parallel" else "demo_vuong_goc"
        entry = next(e for e in entries() if e.key == key)
        from autopark.application.c1_cases import resolve_case
        choice = resolve_case(entry, real, rig.session.scenario, CFG, candidates)
        candidate = candidates[choice.slot_index]
        assert candidate.open_pair and not candidate.boundary_unknown
        rig.session.set_goal_pose(candidate.goal_pose(CFG, ParkingMode(mode), rig.start.yaw))
        rig.session.set_case_requirements("forward" if layout == "forward" else choice.intent,
                                          choice.template, candidate.slot)
        rig.link._segment_launch = False
        rig.link.parking_demo = True
        assert rig.session.plan_sync().ok
        rig.run()
        assert rig.session.state == SessionState.COMPLETED and inside_bay(rig.truth, candidate.slot, CFG)
        assert rig.link._end_disarmed and rig.fw.effort_permille == 0
    finally:
        rig.close()


def test_open_pair_rejects_hidden_gap_and_ambiguous_extra_box():
    from autopark.planning.slot_finder import two_box_slot
    from autopark.perception.costmap import UNKNOWN
    from tests.test_fsd_c1_drive import CFG
    grid = GridSpec(-1, 1, -1, 1, .02)
    states = np.full(grid.shape, FREE, dtype=np.int8)
    start = Pose(0, 0, 0)
    states[29:38, 69:79] = OCCUPIED
    assert two_box_slot(states, grid, CFG, start) is None
    states[62:71, 69:79] = OCCUPIED
    assert two_box_slot(states, grid, CFG, start) is not None
    hidden = states.copy()
    hidden[46:54, 64:85] = UNKNOWN
    assert two_box_slot(hidden, grid, CFG, start) is None
    states[16:25, 16:27] = OCCUPIED
    assert two_box_slot(states, grid, CFG, start) is None


def test_case_can_be_selected_before_first_scan_without_planning_or_arming(observer):
    from autopark.domain.sensors import LidarScan, SourceStamp
    _, parent = observer
    panel = parent.fsd_2d
    key = "maneuver_columns_left_s"
    assert panel.select_c1_case(key)
    assert panel._pending_case[0] == key
    assert panel.session.trajectory is None and not panel.follow_action.isEnabled()
    install_scene(observer)
    panel.receive_scan(LidarScan(SourceStamp("pi_lidar", 100., frame_id="lidar"), (0.,), (1.,)),
                       fresh=True, allow_auto_map=True)
    assert parent.fsd_beta.drive_bar.bridge.service.case_key == key
    assert panel.session.state == SessionState.EDITING and panel.session.trajectory is None
    assert panel.session.run_link is None and not panel.follow_action.isEnabled()


def test_case_waiting_for_map_is_dropped_when_bound_pi_changes(observer):
    from autopark.domain.sensors import LidarScan, SourceStamp
    _, parent = observer
    panel = parent.fsd_2d
    panel.accept_pi_stream("cu", (1, 0))
    assert panel.select_c1_case("maneuver_turn_right_reverse")
    panel.accept_pi_stream("moi", (2, 0))
    panel.receive_scan(LidarScan(SourceStamp("pi_lidar", 100., frame_id="lidar"), (0.,), (1.,)), fresh=True)
    assert panel._pending_case is None and panel.session.trajectory is None


def test_fresh_floor_map_discards_the_bench_target(observer):
    from autopark.domain.sensors import LidarScan, SourceStamp
    panel, old, _ = install_scene(observer)
    panel.accept_pi_stream("pi", (1, 0))
    assert panel.select_c1_case("maneuver_turn_right_reverse")
    panel.fsd.submit(LidarScan(SourceStamp("pi_lidar", 100., frame_id="lidar"), (0.,), (1.,)), None, 0)
    assert panel.reset_trial_map()
    assert panel.slot_picker.active_real_map() is None
    assert panel._pending_case is None and panel._survey is None
    assert not panel.fsd.live_scans()[0]
    assert panel.session.trajectory is None and not panel.follow_action.isEnabled()


def test_demo_bay_cannot_follow_a_reconnected_pi(observer):
    from autopark.storage.vehicle_trial import load_demo_bays
    _, parent = observer
    panel = parent.fsd_2d
    panel.accept_pi_stream("same-host", (1, 0))
    assert panel.place_demo_goal(load_demo_bays()["reverse"])
    panel.accept_pi_stream("same-host", (1, 1))
    assert panel._pending_case is None
    assert "đổi luồng Pi" in panel.fsd_status.text()
    assert panel.session.trajectory is None


def test_perpendicular_entry_mode_survives_picking_from_either_fsd_view(observer):
    from autopark.domain.types import ParkingMode

    panel, _, scene = install_scene(observer)
    bar = panel.fsd.drive_bar
    slot = ParkingSlot(.5, .3, 1., .55, .32)
    candidate = SlotCandidate(PERPENDICULAR, slot, (ParkingMode.REVERSE_IN, ParkingMode.HEAD_IN),
                              .1, 0., False)
    panel.slot_picker.show([candidate], scene_signature(panel.session))
    assert panel.select_c1_case("c1_head_in")
    assert panel.session.route_intent == "forward_entry"
    assert scene.goal.pose == slot.goal_pose(panel.session.cfg, ParkingMode.HEAD_IN, scene.start.yaw)
    assert bar.bridge.service.case_key == "c1_head_in"
    bar._slot_clicked(0)
    assert panel.session.route_intent == "reverse_entry" and panel.session.goal_slot == slot
    assert not bar.bridge.snapshot().can_run
    assert panel.slot_picker.pick(0)
    assert panel.session.route_intent == "forward_entry" and panel.session.goal_slot == slot
    assert bar.bridge.snapshot().mode == ParkingMode.HEAD_IN.value
