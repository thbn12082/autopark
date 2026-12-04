"""Tìm vùng trống không huấn luyện (autopark/perception/floor_free.py), kiểm bằng ảnh tổng hợp.

Camera trước của rig tổng hợp (`bev.synthetic_rig`, nội tham danh định) chụp một sa bàn ảo: sàn có vân theo tọa độ sàn,
hộp nằm trên sàn. Ảnh được dựng bằng dò tia (tia qua từng pixel → hộp hay sàn gần nhất), nên điểm sàn trùng nhau giữa
hai khung đúng như hình học thật — đủ để kiểm cả màu sàn lẫn thị sai. Đây KHÔNG phải số đo trên camera thật.
"""
import math

import pytest

np = pytest.importorskip("numpy")
cv2 = pytest.importorskip("cv2")

from autopark.domain.types import Pose  # noqa: E402
from autopark.fusion import camera_ai  # noqa: E402
from autopark.perception import bev, floor_free  # noqa: E402
from autopark.perception.bev import SyntheticBox  # noqa: E402
from autopark.perception.floor_free import P_UNSURE, FloorFreeSegmenter, FloorParams  # noqa: E402

SIZE = (640, 480)
FLOOR_BGR = np.array([120.0, 135.0, 150.0])       # xám ấm
RED_BGR = np.array([40.0, 40.0, 200.0])


def floor_texture(x, y):
    """Vân sàn theo tọa độ bản đồ (mét): đủ để thị sai thấy được, đủ nhẹ để không đổi màu sàn."""
    return 18.0 * np.sin(31.0 * x + 2.0 * np.sin(17.0 * y)) * np.cos(23.0 * y)


@pytest.fixture(scope="module")
def rig():
    return camera_ai.synthetic_camera_rig((1,), SIZE)


@pytest.fixture(scope="module")
def front(rig):
    return rig.cameras["p1"]


def printed_box(x, y, z):
    """Vân của một hộp giấy có in hình: cùng màu trung bình với sàn nhưng hoa văn mịn hơn."""
    return 30.0 * np.sign(np.sin(90.0 * x + 70.0 * z) * np.sin(90.0 * y + 50.0 * z))


def render(camera, pose: Pose, boxes=(), *, box_color=None, box_texture=None, side_shade=0.85):
    """(ảnh BGR uint8, mặt nạ pixel thấy hộp). `boxes` theo hệ bản đồ. `box_color` None = hộp cùng màu trung bình với
    sàn, mang vân `box_texture(x, y, z)` (None: vân của sàn lệch theo chiều cao); không thì màu đặc đó. Mặt đứng của hộp
    tối hơn mặt trên `side_shade` lần (đèn chiếu từ trên xuống)."""
    calib = camera.calibration
    w, h = SIZE
    uu, vv = np.meshgrid(np.arange(w, dtype=np.float64), np.arange(h, dtype=np.float64))
    rays = calib.intrinsics.unproject(uu.ravel(), vv.ravel()) @ calib.extrinsics.rotation.T
    origin = np.asarray(calib.extrinsics.translation, float)
    c, s = math.cos(pose.yaw), math.sin(pose.yaw)
    rot = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
    o = rot @ origin + np.array([pose.x, pose.y, 0.0])
    d = rays @ rot.T
    ok = np.isfinite(d).all(axis=1)
    d = np.where(ok[:, None], d, np.array([0.0, 0.0, 1.0]))
    with np.errstate(divide="ignore", invalid="ignore"):
        t_ground = np.where(d[:, 2] < -1e-9, -o[2] / d[:, 2], np.inf)
    t_box = np.full(len(d), np.inf)
    for b in boxes:
        t_box = np.minimum(t_box, bev._box_hit(o, d, b))
    hit_box = ok & (t_box < t_ground)
    t = np.where(hit_box, t_box, t_ground)
    p = o + np.where(np.isfinite(t), t, 0.0)[:, None] * d
    img = np.empty((len(d), 3))
    img[:] = FLOOR_BGR
    img += floor_texture(p[:, 0], p[:, 1])[:, None]
    if box_color is not None:
        img[hit_box] = box_color
    else:
        tex = (floor_texture(p[:, 0], p[:, 1] + 0.8 * p[:, 2]) if box_texture is None
               else box_texture(p[:, 0], p[:, 1], p[:, 2]))
        img[hit_box] = FLOOR_BGR + tex[hit_box, None]
    top = np.zeros(len(d), bool)
    for b in boxes:
        top |= np.abs(p[:, 2] - b.height) < 1e-6
    img[hit_box & ~top] *= side_shade
    img[~ok | ~np.isfinite(t)] = (30, 30, 30)                   # trời / ngoài vùng hiệu chuẩn
    return np.clip(img, 0, 255).astype(np.uint8).reshape(h, w, 3), hit_box.reshape(h, w)


def make_segmenter(rig, pose_box, params=None):
    return FloorFreeSegmenter(lambda: rig, lambda: pose_box[0], lambda: rig.ego, params or FloorParams())


def at_work(mask, seg):
    w, h = floor_free.work_size_for(SIZE[0], SIZE[1], seg.p)
    return cv2.resize(mask.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST) > 0


def run(seg, img, size=None, port=1):
    probs, timing = seg.infer_ports([port], [img], [size or SIZE])
    assert timing.total_ms >= 0
    return probs[0]


def test_geometry_has_ground_and_a_seed_band_next_to_the_body(rig, front):
    geo = floor_free.camera_geometry(front, rig.ego, FloorParams())
    assert geo.work_size == (320, 240)
    assert geo.ground_ok.sum() > 5000 and geo.seed.sum() > 300
    xy = geo.ground_xy[geo.seed]
    d = floor_free._box_distance(xy[:, 0], xy[:, 1], rig.ego)
    assert d.min() >= 0.03 - 1e-9 and d.max() <= 0.18 + 1e-9
    assert np.isnan(geo.ground_xy[~geo.ground_ok]).all()


def test_before_learning_everything_is_unsure_and_never_free(rig, front):
    seg = FloorFreeSegmenter(lambda: rig, None, lambda: None)            # không có hộp thân xe: không có dải mồi
    img, _ = render(front, Pose(0, 0, 0))
    prob = run(seg, img)
    assert prob.shape == (SIZE[1], SIZE[0])
    assert np.allclose(prob, P_UNSURE)
    assert seg.status()["p1"]["learned"] is False


def test_colour_model_flags_an_object_of_another_colour(rig, front):
    pose = [Pose(0, 0, 0)]
    seg = make_segmenter(rig, pose)
    clear, _ = render(front, pose[0])
    run(seg, clear)                                                     # học màu sàn khi quanh xe trống
    assert seg.status()["p1"]["learned"] is True
    box = SyntheticBox(0.7, 0.85, -0.1, 0.1, 0.08)
    img, on_box = render(front, pose[0], [box], box_color=RED_BGR)
    prob = run(seg, img)
    geo = seg._states["p1"].geometry
    floor = cv2.resize(geo.ground_ok.astype(np.uint8), SIZE, interpolation=cv2.INTER_NEAREST) > 0
    floor &= ~cv2.dilate(on_box.astype(np.uint8), np.ones((15, 15), np.uint8)).astype(bool)
    assert on_box.sum() > 500
    assert np.median(prob[on_box]) > 0.9
    assert (prob[floor] > 0.5).mean() < 0.02                            # sàn có vân vẫn là sàn


@pytest.fixture(scope="module")
def side_rig():
    return camera_ai.synthetic_camera_rig((3,), SIZE)


def test_parallax_catches_a_printed_box_with_the_floor_colour(side_rig):
    """Camera hông, xe tiến 10 cm: hộp in hình cùng màu trung bình với sàn. Màu sàn gần như không thấy; thị sai thấy."""
    left = side_rig.cameras["p3"]
    pose = [Pose(0, 0, 0)]
    seg = make_segmenter(side_rig, pose)
    run(seg, render(left, pose[0])[0], port=3)                                  # học màu khi quanh xe trống
    box = SyntheticBox(0.0, 0.2, 0.45, 0.6, 0.10)
    still, on_box0 = render(left, pose[0], [box], box_texture=printed_box)
    p_still = run(seg, still, port=3)
    pose[0] = Pose(0.10, 0.0, 0.0)
    moved, on_box = render(left, pose[0], [box], box_texture=printed_box)
    prob = run(seg, moved, port=3)
    assert "so với khung cách 10.0 cm" in seg.status()["p3"]["parallax"]
    geo = seg._states["p3"].geometry
    ground = cv2.resize(geo.ground_ok.astype(np.uint8), SIZE, interpolation=cv2.INTER_NEAREST) > 0
    seen = on_box & ground
    assert seen.sum() > 2000
    assert (prob[seen] > 0.5).mean() > (p_still[on_box0 & ground] > 0.5).mean() + 0.15
    assert (prob[seen] > 0.5).mean() > 0.3
    floor = ground & ~cv2.dilate(on_box.astype(np.uint8), np.ones((31, 31), np.uint8)).astype(bool)
    assert (prob[floor] > 0.5).mean() < 0.02                            # sàn có vân trùng khít sau khi kéo về


def test_floor_warps_onto_itself_and_a_box_does_not(side_rig):
    """Phép kéo khung trước về theo mặt sàn: sàn trùng gần như từng điểm; trên hộp thì lệch."""
    left = side_rig.cameras["p3"]
    p = FloorParams()
    geo = floor_free.camera_geometry(left, side_rig.ego, p)
    box = SyntheticBox(0.0, 0.2, 0.45, 0.6, 0.10)

    def gray(img):
        small = cv2.resize(img, geo.work_size, interpolation=cv2.INTER_AREA)
        return cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (5, 5), 0)
    a, _ = render(left, Pose(0, 0, 0), [box], box_texture=printed_box)
    b, on_box = render(left, Pose(0.08, 0, 0.0), [box], box_texture=printed_box)
    warped, valid = floor_free.warp_previous(gray(a), geo, left.calibration, Pose(0, 0, 0), Pose(0.08, 0, 0.0))
    valid &= geo.ground_ok
    ob = cv2.resize(on_box.astype(np.uint8), geo.work_size, interpolation=cv2.INTER_NEAREST) > 0
    far = ~cv2.dilate(ob.astype(np.uint8), np.ones((15, 15), np.uint8)).astype(bool)
    diff = np.abs(gray(b).astype(float) - warped)
    assert valid.sum() > 5000
    assert np.median(diff[valid & far]) <= 2.0
    assert np.median(diff[valid & ob]) > 3 * max(np.median(diff[valid & far]), 1.0)


def test_parallax_compares_with_the_nearest_frame_far_enough_back(rig, front):
    pose = [Pose(0, 0, 0)]
    seg = make_segmenter(rig, pose)
    for x in (0.0, 0.02, 0.04):
        pose[0] = Pose(x, 0, 0)
        run(seg, render(front, pose[0])[0])
    assert "chờ thêm" in seg.status()["p1"]["parallax"]                 # mới đi 4 cm < 6 cm
    pose[0] = Pose(0.07, 0, 0)
    run(seg, render(front, pose[0])[0])
    assert seg.status()["p1"]["parallax"] == "so với khung cách 7.0 cm"   # khung ở 0 cm: gần nhất mà đủ xa
    pose[0] = Pose(0.09, 0, 0)
    run(seg, render(front, pose[0])[0])
    assert seg.status()["p1"]["parallax"] == "so với khung cách 7.0 cm"   # khung ở 2 cm
    pose[0] = Pose(0.6, 0, 0)
    run(seg, render(front, pose[0])[0])
    assert "chờ thêm" in seg.status()["p1"]["parallax"]                 # mọi khung cũ quá xa: không dùng


def test_old_frames_expire(rig, front):
    clock = [0.0]
    pose = [Pose(0, 0, 0)]
    seg = FloorFreeSegmenter(lambda: rig, lambda: pose[0], lambda: rig.ego, FloorParams(), clock=lambda: clock[0])
    run(seg, render(front, pose[0])[0])
    clock[0] = 5.0
    pose[0] = Pose(0.1, 0, 0)
    run(seg, render(front, pose[0])[0])
    assert seg.status()["p1"]["parallax"] == "chưa có khung mốc"


def test_without_a_pose_only_the_colour_model_runs(rig, front):
    seg = FloorFreeSegmenter(lambda: rig, lambda: None, lambda: rig.ego)
    run(seg, render(front, Pose(0, 0, 0))[0])
    assert seg.status()["p1"]["parallax"] == "không có tư thế xe"


def test_an_object_in_the_seed_band_does_not_get_learnt_as_floor(rig, front):
    pose = [Pose(0, 0, 0)]
    seg = make_segmenter(rig, pose)
    run(seg, render(front, pose[0])[0])
    before = seg._states["p1"].model.hist_ab.copy()
    near = SyntheticBox(0.37, 0.55, -0.2, 0.2, 0.05)                     # phủ gần hết dải mồi phía trước
    img, on_box = render(front, pose[0], [near], box_color=RED_BGR)
    prob = run(seg, img)
    assert "không cập nhật" in seg.status()["p1"]["note"]
    assert np.array_equal(seg._states["p1"].model.hist_ab, before)
    assert np.median(prob[on_box]) > 0.9


def test_relearn_forgets_the_floor_colour(rig, front):
    pose = [Pose(0, 0, 0)]
    seg = make_segmenter(rig, pose)
    run(seg, render(front, pose[0])[0])
    seg.relearn()
    blue_floor = render(front, pose[0])[0][..., ::-1].copy()            # đổi sàn sang màu khác rồi học lại
    prob = run(seg, blue_floor)
    geo = seg._states["p1"].geometry
    floor = cv2.resize(geo.ground_ok.astype(np.uint8), SIZE, interpolation=cv2.INTER_NEAREST) > 0
    assert (prob[floor] > 0.5).mean() < 0.02


def test_unknown_port_and_warm_up_batches_are_unsure(rig, front):
    seg = make_segmenter(rig, [Pose(0, 0, 0)])
    probs, _ = seg.infer_ports([7], [np.zeros((480, 640, 3), np.uint8)], [(320, 240)])
    assert probs[0].shape == (240, 320) and np.allclose(probs[0], P_UNSURE)
    probs, timing = seg.infer([np.zeros((480, 640, 3), np.uint8)] * 2, [(640, 480)] * 2)
    assert len(probs) == 2 and timing.batch == 2 and np.allclose(probs[1], P_UNSURE)
    assert seg.status() == {}                                           # lô làm nóng không học gì


def test_pose_at_frame_stamps_replaces_the_current_pose_and_epochs_never_mix(side_rig):
    """Camera qua Pi (04/12/2026): tư thế lấy theo dấu giờ chụp của từng khung (`pose_at`), không theo lúc chấm; khung
    thuộc lần khởi động odometry khác (epoch khác) không được đem so."""
    left = side_rig.cameras["p3"]
    track = {0.0: (Pose(0, 0, 0), 1), 0.5: (Pose(0.10, 0, 0), 1), 1.0: (Pose(0.20, 0, 0), 2)}
    asked = []

    def pose_at(t):
        asked.append(t)
        return track.get(t)
    current = [Pose(5.0, 5.0, 0.0)]                      # tư thế "lúc chấm" sai hẳn: không được dùng
    seg = FloorFreeSegmenter(lambda: side_rig, lambda: current[0], lambda: side_rig.ego, FloorParams(),
                             clock=lambda: 99.0, pose_at=pose_at)
    box = SyntheticBox(0.0, 0.2, 0.45, 0.6, 0.10)

    def run_at(t, pose):
        img = render(left, pose, [box], box_texture=printed_box)[0]
        return seg.infer_ports([3], [img], [SIZE], stamps=[t])[0][0]
    run_at(0.0, Pose(0, 0, 0))
    run_at(0.5, Pose(0.10, 0, 0))
    assert asked == [0.0, 0.5]
    assert seg.status()["p3"]["parallax"] == "so với khung cách 10.0 cm"
    run_at(1.0, Pose(0.20, 0, 0))                         # epoch 2: hệ odometry mới, khung mốc cũ bị bỏ
    assert seg.status()["p3"]["parallax"] == "chưa có khung mốc"
    run_at(1.2, Pose(0.20, 0, 0))                         # pose_at không có tư thế lúc đó
    assert seg.status()["p3"]["parallax"] == "không có tư thế xe"
    # không có dấu giờ (AIWorker cũ, test cũ): quay về tư thế lúc chấm
    seg.infer_ports([3], [render(left, Pose(0, 0, 0))[0]], [SIZE])
    assert seg.status()["p3"]["parallax"] == "chưa có khung mốc"
