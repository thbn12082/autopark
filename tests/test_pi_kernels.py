"""Đối chiếu hai cách tính, không nạp mã hoặc mở cổng xe."""
import math
import numpy as np
import pytest

from autopark.domain.types import Pose
from autopark.control import lidar_motion, lidar_fusion
from autopark.planning import heuristic
from autopark.lidar import occupancy, localize
from autopark.domain.sensors import SourceStamp, LidarScan
from autopark.safety import c1_guard as guard


def native(module):
    if module._kernels is None:
        pytest.skip("Chạy trong thư mục bản dựng AUTOPARK_NATIVE=1")
    return module._kernels


def test_grid_cost_and_cancellation(monkeypatch):
    native(heuristic)
    rng = np.random.default_rng(113)
    blocked = rng.integers(0,2,(41,53),dtype=np.uint8).tobytes()
    args = (blocked,53,.041,10,20)
    solve = heuristic._distance_grid.__wrapped__
    dist = solve(*args)
    with pytest.raises(InterruptedError):
        native(heuristic).distances(*args, lambda: (_ for _ in ()).throw(InterruptedError()))
    monkeypatch.setattr(heuristic,"_kernels",None)
    assert dist == solve(*args)


def test_speed_and_ekf(monkeypatch):
    native(lidar_motion)
    native(lidar_fusion)
    def trajectory():
        gyro = lambda a,b: (b-a)*.07
        speed = lidar_motion.LidarMotion(gyro_delta=gyro)
        ekf = lidar_fusion.C1GyroEkf()
        rows=[]
        for j in range(90):
            t=j*.1002
            pose=Pose(1.2*math.sin(t*.07), 1.2*(1-math.cos(t*.07)), t*.07)
            v=speed.update(pose,t)
            ekf.update(pose,t,v,gyro)
            if ekf.origin:
                p=ekf.origin[2]
                rows.append((v,p.x,p.y,p.yaw,*ekf._p.flat))
        assert len(rows)>80
        return rows
    actual = trajectory()
    monkeypatch.setattr(lidar_motion,"_kernels",None)
    monkeypatch.setattr(lidar_fusion,"_kernels",None)
    np.testing.assert_allclose(actual, trajectory(), atol=1e-12, rtol=1e-12)


@pytest.mark.parametrize("cross",[False, True])
def test_crossings_and_passes(cross,monkeypatch):
    from autopark.perception.costmap import GridSpec
    native(occupancy)
    rng = np.random.default_rng(100)
    seq=[]
    for i in range(6):
        a = np.linspace(-math.pi, math.pi, 512)
        r = rng.uniform(.01,3.,len(a))
        r[::13] = np.nan
        seq.append(LidarScan(SourceStamp("test",i),tuple(a),tuple(r)))
    def build():
        state=occupancy.OccupancyCounts(GridSpec(-1.,1.,-1.,1.,.02), trace_crossings=cross)
        for i,scan in enumerate(seq):
            state.add_scan(scan, (i*.01,-.02,i*.04),max_range=2.)
        return state
    actual=build()
    monkeypatch.setattr(occupancy,"_kernels",None)
    ref=build()
    for key in ("passes","hits","_crossings"):
        np.testing.assert_array_equal(getattr(actual,key),getattr(ref,key))


def test_jacobian():
    kernels=native(localize)
    rng=np.random.default_rng(114)
    x,y,gx,gy=rng.normal(size=(4,101))
    d=rng.random(101)
    limit,sigma=.32,.075
    c,s=math.cos(.4),math.sin(.4)
    j,r,w=kernels.jacobian(x,y,d,gx,gy,c,s,limit,sigma)
    jt=gx*(-s*x-c*y)+gy*(c*x-s*y)
    np.testing.assert_allclose(j,np.column_stack((gx,gy,jt))[d<limit],atol=1e-14)
    np.testing.assert_array_equal(r,d[d<limit])
    np.testing.assert_allclose(w,1./(1.+(r/sigma)**2),atol=1e-14)


def test_sweep_checks_the_same_first_point():
    kernels=native(guard)
    body=guard.Body(-.047,.247,.08,.21)
    rng=np.random.default_rng(118)
    for direction in (-1,1):
        for i in range(120):
            x,y=rng.uniform(-.8,.8,(2,18))
            ks=(0.,.6,-1.32)
            h=.205+i/1000.
            ref=next((j for j,(a,b) in enumerate(zip(x,y))
                      if guard.swept_contains(float(a),float(b),direction,h,ks,body,.01)), -1)
            actual=kernels.hit(x,y,direction,h,ks,body.x_min,body.x_max,body.half_width+.01,
                               math.ceil(h/guard.SWEEP_STEP_M))
            assert actual==ref


@pytest.mark.parametrize("count", [0, 31, 32, 811])
@pytest.mark.parametrize("margin", [0., .04])
def test_cpp_boxes_match_scalar_and_exact_footprint(monkeypatch,count,margin):
    """Đối chiếu khi chưa chia ô, vừa đủ chia và với lưới dày của C1."""
    from copy import deepcopy
    from autopark.domain.types import Bounds, Obstacle
    from autopark.geometry import fast_collision as fast
    from autopark.geometry.footprint import check_pose
    from autopark.storage.scenario_store import load_vehicle_config, CONFIGS_DIR

    native(fast)
    cfg=load_vehicle_config(CONFIGS_DIR/"vehicle_measured.json")
    bounds=Bounds(-3.8,-3.4,3.8,3.4)
    rng=np.random.default_rng(20261218+count)
    obstacles=[Obstacle(str(i), x,y,w,h,yaw,"unknown" if i%3 else "box")
               for i,(x,y,w,h,yaw) in enumerate(rng.uniform(
                   [-3.,-2.9,.01,.01,-math.pi],[3.,2.9,.12,.10,math.pi],size=(count,5)))]
    if count>=32:
        # Tường cắt hơn 64 ô, vẫn phải kiểm mọi giao điểm.
        obstacles[0]=Obstacle("tuong",0.,2.9,90.,.02,.02)
    compiled=fast.FastCollisionChecker(cfg,obstacles,bounds,margin)
    assert compiled._native is not None
    copied=deepcopy(compiled)
    monkeypatch.setattr(fast,"_kernels",None)
    scalar=fast.FastCollisionChecker(cfg,obstacles,bounds,margin)
    assert scalar._native is None
    # Bao gồm các tư thế sát biên và hướng âm.
    queries=rng.uniform([-4.,-3.6,-math.pi],[4.,3.6,math.pi],size=(600,3))
    for i,(x,y,yaw) in enumerate(queries):
        wanted=scalar.pose_ok(x,y,yaw)
        assert compiled.pose_ok(x,y,yaw)==copied.pose_ok(x,y,yaw)==wanted
        if i%15==0:
            assert wanted == check_pose(cfg,Pose(x,y,yaw),obstacles,bounds,margin).ok


def test_cpp_boxes_contacts_big_coordinates_and_cancel(monkeypatch):
    from autopark.domain.types import Bounds, Obstacle
    from autopark.domain.computation import ComputationCancelled
    from autopark.geometry import fast_collision as fast
    from autopark.storage.scenario_store import load_vehicle_config, CONFIGS_DIR

    lib=native(fast)
    cfg=load_vehicle_config(CONFIGS_DIR/"vehicle_measured.json")
    bounds=Bounds(-3e8,-3e8,3e8,3e8)
    for x in (-1.1e7,0.,1.1e7):
        obstacles=[Obstacle(str(i),x+2.,1.+i*.2,.02,.02,0.) for i in range(65)]
        obstacles.append(Obstacle("sat",x+cfg.wheelbase+cfg.front_overhang+.125,0.,.25,.10,0.))
        checker=fast.FastCollisionChecker(cfg,obstacles,bounds)
        with monkeypatch.context() as patch:
            patch.setattr(fast,"_kernels",None)
            scalar=fast.FastCollisionChecker(cfg,obstacles,bounds)
        for dx in (-.001,-1e-7,0.,1e-7,.001):
            assert checker.pose_ok(x+dx,0.,0.)==scalar.pose_ok(x+dx,0.,0.)
        assert not checker.pose_ok(x+.001,0.,0.) and checker.pose_ok(x-.001,0.,0.)
        assert not checker.pose_ok(math.nan,0.,0.)
    checks=[]
    def cancel():
        checks.append(True)
        if len(checks)==2:
            raise ComputationCancelled("hủy khi dựng chỉ mục")
    with pytest.raises(ComputationCancelled):
        lib.BoxIndex(checker.obs,checker.hl,checker.hw,checker.offset,checker._cell_size,bounds,cancel)
