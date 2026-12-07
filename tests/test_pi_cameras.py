"""Bốn camera trên xe qua Pi cho ngăn Camera tìm vùng trống (autopark/video/pi_cameras.py, 04/12/2026).

Không chạm mạng: luồng APW1 giả đọc từ bộ nhớ (như tests/test_remote_lidar_recording.py), người nghe giả cho
PiCameraFeed, và ngăn camera dựng trong cửa sổ đỗ xe với ảnh tổng hợp đẩy thẳng vào người nghe."""
from __future__ import annotations

import dataclasses
import io
import json
import math
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
np = pytest.importorskip("numpy")
cv2 = pytest.importorskip("cv2")

from autopark.domain.types import Pose  # noqa: E402
from autopark.perception.ground_memory import vehicle_pose_from_sensor  # noqa: E402
from autopark.rig import remote_view_link as rvl  # noqa: E402
from autopark.video.multicam import CameraSpec  # noqa: E402
from autopark.video.pi_cameras import PI_CAMERA_SIZE, PiCameraFeed, vehicle_from_sensor  # noqa: E402
from autopark.video.sources import FrameReadError  # noqa: E402

MOUNT = ((0.18, 0.03), 0.0)


def packet(kind: str, body: bytes, **header) -> bytes:
    return json.dumps({"kind": kind, "nbytes": len(body), **header}).encode() + b"\n" + body


def jpeg(value: int) -> bytes:
    img = np.full((rvl.CAMERA_HEIGHT, rvl.CAMERA_WIDTH, 3), value, np.uint8)
    ok, data = cv2.imencode(".jpg", img)
    assert ok
    return data.tobytes()


class Listeners:
    """Thay add/remove_camera_listener, add/remove_pose_listener của remote_view_link."""

    def __init__(self):
        self.camera, self.pose = [], []

    def api(self):
        return (self.camera.append, self.camera.remove, self.pose.append, self.pose.remove)

    def frame(self, port, t_pi_s, received, value=100):
        img = np.full((PI_CAMERA_SIZE[1], PI_CAMERA_SIZE[0], 3), value, np.uint8)
        for fn in list(self.camera):
            fn(port, img, int(round(t_pi_s * 1e9)), received)

    def sensor(self, t_pi_s, pose, epoch=1):
        for fn in list(self.pose):
            fn(int(round(t_pi_s * 1e9)), pose, epoch, 0.0)


def make_feed(**kwargs):
    hub = Listeners()
    feed = PiCameraFeed(listeners=hub.api(), mount=MOUNT, read_timeout_s=0.05, **kwargs)
    return hub, feed


# ---- luồng Quan sát xe phát ảnh và tư thế cho người nghe ---------------------------------------------------------------
def test_link_publishes_each_camera_frame_and_each_odometry_step():
    frames, poses = [], []

    def broken(*_):
        raise RuntimeError("người nghe hỏng")
    on_frame = lambda port, img, t_ns, perf: frames.append((port, img.shape, t_ns))   # noqa: E731
    on_pose = lambda t_ns, pose, epoch, perf: poses.append((t_ns, pose, epoch))       # noqa: E731
    for add, fn in ((rvl.add_camera_listener, broken), (rvl.add_camera_listener, on_frame),
                    (rvl.add_pose_listener, broken), (rvl.add_pose_listener, on_pose)):
        add(fn)
    try:
        parts = [rvl._MAGIC, packet("start", b"{}")]
        for seq in (1, 2):
            for cam in range(1, 5):
                t = 7_000_000_000 + seq * 33_000_000 + cam * 1000
                parts.append(packet(f"camera_{cam}", jpeg(40 * cam), seq=seq, t_ns=t, tx_ns=t + 10))
            t = 7_000_000_000 + seq * 100_000_000
            scan = json.dumps({"angles_rad": [0.0, 1.0, 2.0], "ranges_m": [1.0, 1.2, None]}).encode()
            parts.append(packet("lidar", scan, seq=seq, t_ns=t, tx_ns=t + 10))
        link = rvl.RemoteSensorLink("10.0.0.2", camera_count=4)
        with pytest.raises(ValueError, match="đóng trước"):
            link._read(io.BytesIO(b"".join(parts)))          # luồng thử không có gói kết thúc
    finally:
        for remove, fn in ((rvl.remove_camera_listener, broken), (rvl.remove_camera_listener, on_frame),
                           (rvl.remove_pose_listener, broken), (rvl.remove_pose_listener, on_pose)):
            remove(fn)
    assert [f[0] for f in frames] == [1, 2, 3, 4, 1, 2, 3, 4]
    assert frames[5] == (2, (720, 1280, 3), 7_000_000_000 + 66_000_000 + 2000)
    assert [p[0] for p in poses] == [7_100_000_000, 7_200_000_000]
    assert all(p[2] >= 1 for p in poses)                     # odometry đã khởi động (epoch ≥ 1)
    assert link.snapshot().cameras[3] is not None            # người nghe hỏng không làm đứt luồng


# ---- đồng hồ và hàng đợi ảnh --------------------------------------------------------------------------------------------
def test_frames_of_all_cameras_share_one_pi_clock_offset():
    hub, feed = make_feed()
    hub.frame(1, 10.000, 110.020)            # trễ Wi-Fi 20 ms
    hub.frame(2, 10.010, 110.090)            # khung sau, tới muộn vì Wi-Fi giật 80 ms
    hub.frame(3, 10.020, 110.030)            # trễ nhỏ nhất 10 ms → độ lệch chung = 100,010 s
    sources = {p: feed.open_camera(spec) for p, spec in zip((1, 2, 3, 4), feed.specs())}
    t1 = sources[1].read().meta.stamp.t
    t2 = sources[2].read().meta.stamp.t
    f3 = sources[3].read()
    assert t2 - t1 == pytest.approx(0.010, abs=1e-6)          # cách nhau đúng như trên Pi, không mang độ giật Wi-Fi
    assert f3.meta.stamp.t == pytest.approx(110.030)
    assert (f3.meta.width, f3.meta.height) == PI_CAMERA_SIZE and f3.meta.stamp.source_id == "cam_p3"
    with pytest.raises(FrameReadError, match="trang Quan sát xe"):
        sources[4].read()                                     # camera 4 chưa có ảnh: lỗi đọc, không treo
    assert [s.name for s in feed.specs()] == ["trước", "sau", "trái", "phải"]
    with pytest.raises(ValueError, match="cổng 7"):
        feed.open_camera(CameraSpec(7, -1))


def test_a_slow_reader_gets_the_newest_frames_and_close_stops_listening():
    hub, feed = make_feed()
    source = feed.open_camera(feed.specs()[0])
    for k in range(5):
        hub.frame(1, 1.0 + 0.033 * k, 2.0 + 0.033 * k, value=10 * k)
    assert feed.dropped[1] == 3 and feed.received[1] == 5
    assert source.read().image[0, 0, 0] == 30 and source.read().image[0, 0, 0] == 40
    feed.close()
    assert hub.camera == [] and hub.pose == []
    with pytest.raises(FrameReadError, match="đã đóng"):
        source.read()
    with pytest.raises(RuntimeError, match="đã đóng"):
        feed.open_camera(feed.specs()[0])


# ---- tư thế xe đúng lúc chụp ----------------------------------------------------------------------------------------------
def test_vehicle_pose_from_the_lidar_pose_matches_ground_memory():
    for sensor, mount_xy, mount_yaw in (((0.4, -0.2, 0.3), (0.18, 0.03), 0.0), ((1.0, 2.0, -2.5), (0.1, -0.05), 0.2)):
        assert vehicle_from_sensor(sensor, mount_xy, mount_yaw) == pytest.approx(
            tuple(vehicle_pose_from_sensor(sensor, mount_xy, mount_yaw)))


def test_pose_at_interpolates_between_scans_and_extrapolates_a_little():
    hub, feed = make_feed()
    assert feed.pose_at(110.0) is None                         # chưa có ảnh: chưa biết độ lệch đồng hồ
    hub.frame(1, 10.0, 110.0)                                  # độ lệch 100 s
    assert feed.pose_at(110.0) is None                         # chưa có vòng quét
    hub.sensor(10.0, (0.18, 0.03, 0.0))                        # LiDAR ở gá → xe ở gốc
    hub.sensor(10.1, (0.20, 0.03, 0.0))
    pose, epoch = feed.pose_at(110.05)
    assert (pose.x, pose.y, pose.yaw, epoch) == pytest.approx((0.01, 0.0, 0.0, 1))
    pose, _ = feed.pose_at(110.15)                             # ảnh mới hơn vòng quét cuối: ngoại suy theo vận tốc
    assert pose.x == pytest.approx(0.03)
    assert feed.pose_at(110.5) is None                         # ngoại suy quá pose_gap_s
    assert feed.pose_at(109.9) is None                         # cũ hơn mọi vòng quét đang nhớ
    hub.sensor(10.2, (0.25, 0.03, math.radians(10)))
    pose, _ = feed.pose_at(110.15)
    assert pose.yaw == pytest.approx(math.radians(5))
    # quay: tư thế xe suy đúng theo gá, góc nội suy qua ±180°
    hub2, feed2 = make_feed()
    hub2.frame(1, 0.0, 0.0)
    hub2.sensor(1.0, (0.0, 0.0, math.radians(175)))
    hub2.sensor(1.1, (0.0, 0.0, math.radians(-175)))
    pose, _ = feed2.pose_at(1.05)
    assert abs(math.remainder(pose.yaw - math.pi, 2 * math.pi)) < 1e-9
    assert (pose.x, pose.y) == pytest.approx((0.18, 0.03), abs=1e-3)   # xe sau LiDAR 18 cm, quay ngược (nội suy thẳng)


def test_pose_at_refuses_lost_scans_restarts_and_gaps():
    hub, feed = make_feed()
    hub.frame(1, 0.0, 0.0)
    hub.sensor(1.0, (0.18, 0.03, 0.0))
    hub.sensor(1.1, None)                                       # odometry mất dấu ở vòng này
    hub.sensor(1.2, (0.20, 0.03, 0.0))
    assert feed.pose_at(1.05) is None and feed.pose_at(1.15) is None
    hub.sensor(1.3, (0.18, 0.03, 0.0), epoch=2)                 # khởi động lại: hệ mới
    assert feed.pose_at(1.25) is None
    hub.sensor(1.4, (0.19, 0.03, 0.0), epoch=2)
    assert feed.pose_at(1.35)[1] == 2
    hub.sensor(2.0, (0.30, 0.03, 0.0), epoch=2)                 # quãng trống 0,6 s > pose_gap_s
    assert feed.pose_at(1.7) is None
    assert feed.poses_lost == 1 and feed.describe()["poses"] == 5


# ---- ngăn camera tìm vùng trống chạy bằng camera qua Pi --------------------------------------------------------------------
def test_dock_runs_the_floor_finder_on_pi_frames(monkeypatch):
    """Ô "Camera trên xe qua Pi": ngăn dựng Rig 1280×720 trên ảnh người nghe nhận, nạp hiệu chuẩn 1280×720, bộ tìm vùng
    trống lấy tư thế từ odometry; tắt ngăn thì thôi nghe luồng Pi."""
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from autopark.fusion import camera_ai
    from autopark.ui import camera_dock
    from autopark.ui.lidar_app import build_window

    QApplication.instance() or QApplication([])
    hub = Listeners()
    real_feed = PiCameraFeed

    def fake_feed(**kwargs):
        return real_feed(listeners=hub.api(), mount=MOUNT, read_timeout_s=0.2, **kwargs)
    monkeypatch.setattr("autopark.video.pi_cameras.PiCameraFeed", fake_feed)
    loaded = []

    def fake_rig(ports, size, **kwargs):
        loaded.append((list(ports), tuple(size)))
        # hình học của rig ảo đóng vai rig THẬT đã đủ bước hiệu chuẩn (ngoại tham đo, có ROI): nguồn camera thật từ chối
        # rig tổng hợp, và mọi lô bị chặn khi thiếu ROI
        rig = camera_ai.synthetic_camera_rig(ports, size)
        full = np.full((size[1], size[0]), 255, np.uint8)
        cameras = {name: dataclasses.replace(cam, roi=full, extrinsics_measured=True, synthetic=(),
                                         acceptance_all_pass=True)
                   for name, cam in rig.cameras.items()}
        return dataclasses.replace(rig, cameras=cameras, synthetic=False)
    monkeypatch.setattr(camera_ai, "load_camera_rig", fake_rig)

    window, _ = build_window(None, port=None, recording=None, camera_ai={"pi": True})
    dock = window.camera_dock
    try:
        assert dock.chk_pi.isChecked() and dock.combo_pose.currentIndex() == camera_dock.POSE_CAR
        assert not dock.edit_ports.isEnabled() and not dock.edit_replay.isEnabled()
        assert dock.start_ai()
        assert dock.pi_feed is not None and len(hub.camera) == 1 and len(hub.pose) == 1
        assert loaded and loaded[-1] == ([1, 2, 3, 4], PI_CAMERA_SIZE)
        assert "qua Pi" in dock.lbl_source.text() and not dock.chk_pi.isEnabled()
        start = time.perf_counter()
        t_pi = 50.0
        deadline = start + 8.0
        while time.perf_counter() < deadline:
            now = time.perf_counter()
            hub.sensor(t_pi, (0.18, 0.03, 0.0))
            for port in (1, 2, 3, 4):
                hub.frame(port, t_pi, now)
            t_pi += 0.033
            QApplication.processEvents()
            dock.tick()
            status = dock.floor.status() if dock.floor is not None else {}
            if dock.mapper is not None and dock.mapper.batches >= 3 and len(status) == 4:
                break
            time.sleep(0.03)
        assert dock.floor is not None and dock.floor.pose_at == dock.pi_feed.pose_at
        status = dock.floor.status()
        assert sorted(status) == ["p1", "p2", "p3", "p4"]
        assert all("tư thế" not in s.get("parallax", "") for s in status.values())   # có tư thế từ odometry
        assert dock.mapper.batches >= 3
        assert dock.last_update is not None and not dock.last_update.reasons, dock.last_update.reasons   # BEV dùng được
        info = dock.recording_info()
        assert info["pi"] is True and info["ports"] == [1, 2, 3, 4]
        dock.stop_ai()
        assert dock.pi_feed is None and hub.camera == [] and hub.pose == []
        assert dock.chk_pi.isEnabled()
    finally:
        dock.shutdown()
        window.close()
