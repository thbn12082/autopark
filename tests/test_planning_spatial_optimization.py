"""Đối chiếu chỉ mục lọc thô với quét SAT đầy đủ và kiểm cache cảnh dưới thay đổi/đồng thời."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import math
import random
import threading
import pytest

from autopark.domain.computation import ComputationCancelled,ComputationControl,computation_scope
from autopark.domain.types import Bounds,Obstacle,Pose
from autopark.geometry.fast_collision import FastCollisionChecker
from autopark.geometry import fast_collision
from autopark.geometry import footprint as fp


@pytest.mark.parametrize('margin',[0.,.015,.05])
@pytest.mark.parametrize('layout',['scattered','walls'])
def test_index_matches_full_sat_for_dense_rotated_scenes(cfg,margin,layout,monkeypatch):
    rng=random.Random(927)
    obstacles=[Obstacle(str(i),rng.uniform(-8,8),rng.uniform(-8,8),rng.uniform(.01,.4),
                        rng.uniform(.01,.3),rng.uniform(-math.pi,math.pi)) for i in range(1100)]
    if layout=='walls':
        obstacles.extend([Obstacle('long',0,4,80,.01,.4,'wall'),Obstacle('large',-8,-8,40,3,.15)])
    bounds=Bounds(-10,-10,10,10)
    compiled=FastCollisionChecker(cfg,obstacles,bounds,margin) if fast_collision._kernels else None
    # Inspect Python's grid separately. The C++ index owns its own storage.
    with monkeypatch.context() as patch:
        patch.setattr(fast_collision, "_kernels", None)
        quick=FastCollisionChecker(cfg,obstacles,bounds,margin)
        full=FastCollisionChecker(cfg,obstacles,bounds,margin)
    assert quick._grid is not None
    full._grid=None
    if layout=='walls':assert quick._large
    assert sum(map(len,quick._grid.values()))<=64*len(obstacles)
    for _ in range(1300):
        pose=(rng.uniform(-10.1,10.1),rng.uniform(-10.1,10.1),rng.uniform(-math.pi,math.pi))
        expected=full.pose_ok(*pose)
        assert quick.pose_ok(*pose)==expected,pose
        if compiled is not None:
            assert compiled._native is not None
            assert compiled.pose_ok(*pose)==expected,pose


@pytest.mark.parametrize('yaw',[0.,math.pi/4,math.pi/2,math.pi,-.7])
def test_grid_boundaries_do_not_drop_touching_obstacles(cfg,yaw,monkeypatch):
    far=[Obstacle(str(i),10+i*.1,10,.02,.02) for i in range(40)]
    bounds=Bounds(-30,-30,30,30)
    probe=FastCollisionChecker(cfg,far,bounds)
    cell=probe._cell_size
    c,s=math.cos(yaw),math.sin(yaw)
    extent=abs(c)*probe.hl+abs(s)*probe.hw
    for sign in (-1,1):
        edge=sign*cell
        x=edge-extent-c*probe.offset
        for offset in (-1e-8,-1e-12,0.,1e-12,1e-8):
            obstacles=far+[Obstacle('touch',edge+.025+offset,0,.05,.8)]
            quick=FastCollisionChecker(cfg,obstacles,bounds)
            with monkeypatch.context() as patch:
                patch.setattr(fast_collision, "_kernels", None)
                full=FastCollisionChecker(cfg,obstacles,bounds)
                full._grid=None
            assert quick.pose_ok(x,-s*probe.offset,yaw)==full.pose_ok(x,-s*probe.offset,yaw)


def test_index_does_not_retain_mutable_input_or_lose_midpoint_checks(cfg):
    obstacles=[Obstacle(str(i),5+i*.1,5,.02,.02) for i in range(40)]
    obstacles.append(Obstacle('wall',.8,0,.02,1.,.3))
    quick=FastCollisionChecker(cfg,obstacles,Bounds(-10,-10,10,10))
    obstacles.clear()
    assert not quick.segment_ok(Pose(.3,0,0),Pose(1.3,0,0),substeps=10)
    fresh=FastCollisionChecker(cfg,obstacles,Bounds(-10,-10,10,10))
    assert fresh.segment_ok(Pose(.3,0,0),Pose(1.3,0,0),substeps=10)


def test_grid_construction_observes_cancellation(cfg):
    obstacles=[Obstacle(str(i),5+i*.1,5,.02,.02) for i in range(150)]
    control=ComputationControl()
    with computation_scope(control):
        control.cancel()
        with pytest.raises(ComputationCancelled):
            FastCollisionChecker(cfg,obstacles,Bounds(-10,-10,10,10))


@pytest.mark.parametrize('origin',[1e8,-1e8,1e15,-1e15,1e308,-1e308])
def test_extreme_coordinates_use_safe_broad_phase_or_full_scan(cfg,origin):
    obstacles=[Obstacle(str(i),origin,origin,.2,.2) for i in range(40)]
    quick=FastCollisionChecker(cfg,obstacles,Bounds(-1e308,-1e308,1e308,1e308))
    full=FastCollisionChecker(cfg,obstacles,Bounds(-1e308,-1e308,1e308,1e308));full._grid=None
    for x,y,yaw in ((0,0,0),(origin,origin,0),(origin,origin,.8)):
        assert quick.pose_ok(x,y,yaw)==full.pose_ok(x,y,yaw)


def test_scene_cache_stays_bounded_and_checks_values_without_hashing(monkeypatch):
    fp._scene_geometry.cache_clear()
    obstacles=[Obstacle(str(i),i*.1,0,.02,.02) for i in range(1200)]
    first=fp.scene_geometry(obstacles)
    def no_hash(self):
        raise AssertionError('Không băm lại từng vật cản ở lượt cache hit')
    with monkeypatch.context() as patch:
        patch.setattr(Obstacle,'__hash__',no_hash)
        assert fp.scene_geometry(list(obstacles)) is first
    old=obstacles[-1]
    obstacles[-1]=replace(old,cx=old.cx+1)
    changed=fp.scene_geometry(obstacles)
    assert changed is not first
    assert first.obstacles[-1]==old
    for i in range(12):
        fp.scene_geometry([Obstacle('new',i,0,.02,.02)])
    assert fp._scene_geometry.cache_info().currsize==8


def test_scene_clear_while_worker_builds_does_not_reinsert_old_generation(monkeypatch):
    fp._scene_geometry.cache_clear()
    entered,release=threading.Event(),threading.Event()
    build=fp._build_scene_geometry
    def delayed(obstacles):
        entered.set()
        assert release.wait(5)
        return build(obstacles)
    obstacles=(Obstacle('test',0,0,.2,.2),)
    monkeypatch.setattr(fp,'_build_scene_geometry',delayed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(fp.scene_geometry,obstacles)
        try:
            assert entered.wait(5)
            fp._scene_geometry.cache_clear()
        finally:release.set()
        assert future.result(timeout=5).obstacles==obstacles
    assert fp._scene_geometry.cache_info().currsize==0
    assert fp.scene_geometry(obstacles).obstacles==obstacles
    assert fp._scene_geometry.cache_info().currsize==1


def test_parallel_scene_builds_return_one_cached_immutable_result():
    fp._scene_geometry.cache_clear()
    obstacles=[Obstacle(str(i),i*.02,1,.02,.02) for i in range(100)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        scenes=list(pool.map(lambda _:fp.scene_geometry(list(obstacles)),range(12)))
    assert all(scene is scenes[0] for scene in scenes)
    assert fp._scene_geometry.cache_info().currsize==1
    assert not scenes[0].tree.geometries.flags.writeable
