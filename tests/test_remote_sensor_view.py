"""Kiểm hướng vẽ và cách cửa sổ xử lý dữ liệu dừng cập nhật."""

import os
from concurrent.futures import Future
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from autopark.domain.sensors import LidarScan, SourceStamp  # noqa: E402
from autopark.rig.remote_view_link import RemoteCameraSample  # noqa: E402
from autopark.ui import remote_sensor_view  # noqa: E402
from autopark.ui.remote_sensor_view import RemoteSensorWindow  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class FakeLink:
    def __init__(self, host, *, duration_s, camera_count):
        self.state = SimpleNamespace(status="stopped", detail="", cameras=(None,) * camera_count,
                                     scan=None, scan_seq=None, scan_at=None)
        self.closed = False

    def start(self):
        self.state.status = "connecting"

    def snapshot(self):
        return self.state

    def close(self):
        self.closed = True


def test_view_shows_fresh_sources_and_clears_stale_images(qapp):
    now = [100.0]
    window = RemoteSensorWindow("10.0.0.2", link_factory=FakeLink, clock=lambda: now[0])
    window.timer.stop()
    window.connect_link()
    link = window.link
    try:
        state = link.state
        state.status = "live"
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        state.cameras = (RemoteCameraSample(frame=frame, seq=1, at=100.0),)
        state.scan = LidarScan(SourceStamp("C1", 100.0), (0.0, 0.2, -0.2), (1.0, 1.5, 1.2))
        state.scan_seq = 1
        state.scan_at = 100.0
        window.refresh()
        assert window.camera_tiles[0].pixmap.width() == 1280
        assert window.scan_view.scan is state.scan
        assert window.camera_status[0].text() == window.scan_status.text() == "Trực tiếp"

        now[0] = 101.0
        state.scan_seq = 2
        state.scan_at = 101.0
        window.refresh()
        assert window.camera_tiles[0].pixmap is None
        assert window.camera_status[0].text() == "Dữ liệu cũ"
        assert window.scan_status.text() == "Trực tiếp"

        state.status = "error"
        state.detail = "SSH mất kết nối"
        window.refresh()
        assert window.scan_view.scan is None
        assert window.scan_status.text() == "Dữ liệu cũ"
        assert "SSH mất kết nối" in window.link_status.text()
        assert window.connect_button.isEnabled()
    finally:
        window.close()
    assert link.closed


def test_four_camera_tiles_keep_their_own_frame_and_freshness(qapp):
    now = [100.0]
    window = RemoteSensorWindow("10.0.0.2", camera_count=4, link_factory=FakeLink, clock=lambda: now[0])
    window.timer.stop()
    window.connect_link()
    try:
        state = window.link.state
        state.status = "live"
        frames = [np.full((24, 32, 3), i * 30, dtype=np.uint8) for i in range(1, 5)]
        state.cameras = tuple(RemoteCameraSample(frame=frame, seq=1, at=100.0) for frame in frames)
        window.refresh()
        assert [tile.pixmap.toImage().pixelColor(0, 0).red() for tile in window.camera_tiles] == [30, 60, 90, 120]
        assert "4/4 camera trực tiếp" in window.link_status.text()

        now[0] = 101.0
        state.cameras = (state.cameras[0], *(RemoteCameraSample(frame=frame, seq=2, at=101.0)
                                           for frame in frames[1:]))
        state.scan = LidarScan(SourceStamp("C1", 101.0), (0.0,), (1.0,))
        state.scan_seq = 1
        state.scan_at = 101.0
        window.refresh()
        assert window.camera_tiles[0].pixmap is None
        assert window.camera_status[0].text() == "Dữ liệu cũ"
        assert all(tile.pixmap is not None for tile in window.camera_tiles[1:])
        assert window.scan_view.scan is state.scan
        assert "3/4 camera trực tiếp" in window.link_status.text()
    finally:
        window.close()


def test_hidden_camera_tiles_and_scan_do_not_convert_or_draw_when_fsd_selected(qapp, monkeypatch):
    """FSD and BEV keep raw samples/freshness, skip hidden QImage/QPixmap work, restore latest on return."""
    from autopark.ui import remote_sensor_view as rv
    now = [100.0]
    window = RemoteSensorWindow("10.0.0.2", camera_count=4, link_factory=FakeLink, clock=lambda: now[0])
    window.timer.stop()
    window.connect_link()
    convert = rv.to_qimage
    converted = []
    def counted(frame):
        converted.append(frame)
        return convert(frame)
    monkeypatch.setattr(rv, "to_qimage", counted)
    try:
        state = window.link.state
        state.status = "live"
        frames = [np.full((24, 32, 3), i * 10, np.uint8) for i in range(1, 5)]
        state.cameras = tuple(RemoteCameraSample(frame, 1, now[0]) for frame in frames)
        state.scan = LidarScan(SourceStamp("pi_lidar", now[0], frame_id="lidar"), (0.,), (1.,))
        state.scan_seq, state.scan_at = 1, now[0]
        window.refresh()
        assert len(converted) == 4 and window.shown_frames == [1] * 4 and window.shown_scan == 1
        old_scan = window.scan_view.scan
        window.tabs.setCurrentWidget(window.fsd_beta)
        now[0] += 0.1
        new_frames = [np.full((24, 32, 3), i * 20, np.uint8) for i in range(1, 5)]
        state.cameras = tuple(RemoteCameraSample(frame, 2, now[0]) for frame in new_frames)
        state.scan = LidarScan(SourceStamp("pi_lidar", now[0], frame_id="lidar"), (0.,), (.8,))
        state.scan_seq, state.scan_at = 2, now[0]
        window.refresh()
        assert len(converted) == 4 and window.shown_frames == [1] * 4
        assert window.scan_view.scan is old_scan and window.shown_scan == 1
        assert window.fsd_beta._camera_count == 4 and window.fsd_beta.schematic.evidence is not None
        assert "4/4 camera trực tiếp" in window.link_status.text()
        window.tabs.setCurrentWidget(window.camera_page)
        assert len(converted) == 8 and all(got is want for got, want in zip(converted[-4:], new_frames))
        assert window.shown_frames == [2] * 4 and window.scan_view.scan is state.scan
        window.tabs.setCurrentWidget(window.fsd_beta)
        now[0] += 2.0
        window.refresh()
        assert window.fsd_beta.schematic.evidence is None
        window.tabs.setCurrentWidget(window.camera_page)
        assert all(tile.pixmap is None for tile in window.camera_tiles) and window.scan_view.scan is None
    finally:
        window.close()


def test_tof_overlay_reuses_one_source_across_bev_and_fsd_and_releases_on_hide(qapp):
    """No extra device is needed to check UI routing, and hidden/camera tabs relinquish overlay polling."""
    from autopark.application.sensor_monitor import Reading
    from autopark.perception.tof_overlay import build_tof_overlay, empty_tof_overlay
    frame = build_tof_overlay([Reading(250., "mm", True) for _ in range(4)],
                              source="fake replay", firmware="1.0", age_s=0.1)
    class FakeTof:
        def __init__(self, connection, **kwargs):
            self.calls = []
            self.closed = False
        def poll(self, host, *, enabled):
            self.calls.append((host, enabled))
            return frame if enabled else empty_tof_overlay("Tắt")
        def close(self):
            self.closed = True
    window = RemoteSensorWindow("10.0.0.2", camera_count=4, link_factory=FakeLink,
                                tof_source_factory=FakeTof)
    window.timer.stop()
    try:
        window.show()
        qapp.processEvents()
        window.connect_link()
        window.link.state.status = "live"
        source = window.tof_source
        assert window.tof_box.isChecked()
        window.tabs.setCurrentWidget(window.bird_eye)
        assert source.calls[-1] == ("10.0.0.2", True)
        assert window.bird_eye._tof_frame == frame and window.fsd_beta._tof_frame is None
        window.tabs.setCurrentWidget(window.fsd_beta)
        assert window.tof_source is source and source.calls[-1] == ("10.0.0.2", True)
        assert window.bird_eye._tof_frame is None and window.fsd_beta._tof_frame == frame
        window.tabs.setCurrentWidget(window.camera_page)
        assert source.calls[-1] == ("", False) and window.fsd_beta._tof_frame is None
        window.tabs.setCurrentWidget(window.fsd_beta)
        window.tof_box.setChecked(False)
        assert source.calls[-1] == ("", False) and window.fsd_beta._tof_frame is None
        window.tof_box.setChecked(True)
        assert source.calls[-1] == ("10.0.0.2", True)
        window.hide()
        assert source.calls[-1] == ("", False)
    finally:
        window.close()
    assert source.closed


def test_fsd_tab_clears_scan_on_timeout_and_accepts_same_seq_after_reconnect(qapp):
    now = [100.]
    window = RemoteSensorWindow("10.0.0.2", camera_count=4, link_factory=FakeLink, clock=lambda: now[0])
    window.timer.stop()
    window.connect_link()
    try:
        window.tabs.setCurrentWidget(window.fsd_beta)
        state = window.link.state
        state.status = "live"
        state.scan = LidarScan(SourceStamp("pi_lidar", now[0], frame_id="lidar"), (0.,), (1.,))
        state.scan_at, state.scan_seq = now[0], 1
        window.refresh()
        assert window.fsd_beta.schematic.evidence.usable_beams == 1
        now[0] += 1.
        window.refresh()
        assert window.fsd_beta.schematic.evidence is None
        window.stop_link()
        window.connect_link()
        state = window.link.state
        state.status = "live"
        state.scan = LidarScan(SourceStamp("pi_lidar", now[0], frame_id="lidar"), (0.,), (.8,))
        state.scan_at, state.scan_seq = now[0], 1
        window.refresh()
        assert window.fsd_beta.schematic.evidence is not None
        assert window.fsd_beta.schematic.evidence.usable_beams == 1
    finally:
        window.close()


def test_orientation_view_draws_front_up_and_vehicle_left_to_screen_left(qapp):
    window = RemoteSensorWindow(link_factory=FakeLink)
    try:
        scan = window.scan_view
        scan.resize(400, 360)
        origin = scan._to_widget(0, 0)
        assert scan._to_widget(1, 0).y() < origin.y()
        assert scan._to_widget(0, 1).x() < origin.x()
        assert scan._to_widget(0, -1).x() > origin.x()
    finally:
        window.close()


def test_bird_eye_tab_uses_only_current_camera_samples(qapp):
    now = [100.0]
    window = RemoteSensorWindow("10.0.0.2", camera_count=4, link_factory=FakeLink, clock=lambda: now[0])
    window.timer.stop()
    window.connect_link()
    submitted = []
    cleared = []
    lidar_seen = []
    window.bird_eye.submit = lambda frames, lidar=None: (submitted.append(frames), lidar_seen.append(lidar))
    window.bird_eye.clear = lambda: cleared.append(True)
    try:
        state = window.link.state
        state.status = "live"
        frames = [np.full((24, 32, 3), i, dtype=np.uint8) for i in range(1, 5)]
        state.cameras = tuple(RemoteCameraSample(frame=frame, seq=1, at=100.0) for frame in frames)
        window.refresh()
        assert not submitted

        window.tabs.setCurrentWidget(window.bird_eye)
        assert list(submitted[-1]) == [1, 2, 3, 4]
        assert all(submitted[-1][i] is frames[i - 1] for i in range(1, 5))

        now[0] = 101.0
        state.cameras = (state.cameras[0], *(RemoteCameraSample(frame=frame, seq=2, at=101.0)
                                           for frame in frames[1:]))
        window.refresh()
        assert cleared and list(submitted[-1]) == [2, 3, 4]

        state.status = "error"
        window.refresh()
        assert len(cleared) == 2
        assert len(submitted) == 2
    finally:
        window.close()


def test_auto_calibration_saves_distinct_held_poses_once(qapp, tmp_path, monkeypatch):
    class ImmediateExecutor:
        def __init__(self, *args, **kwargs):
            pass

        def submit(self, work, *args, **kwargs):
            future = Future()
            future.set_result(work(*args, **kwargs))
            return future

        def shutdown(self, *args, **kwargs):
            pass

    assessed = []
    first_corners = np.array([(100 + 12 * x, 100 + 12 * y) for y in range(6) for x in range(9)],
                             dtype=np.float32)
    second_corners = first_corners + np.array([170, 45], dtype=np.float32)

    def assess(frame, _spec, **_kwargs):
        pose = int(frame[0, 0, 0])
        assessed.append(pose)
        corners = first_corners if pose == 1 else second_corners
        return (remote_sensor_view.fisheye_calib.Detection(True, corners),
                remote_sensor_view.fisheye_calib.FrameQuality(True))

    monkeypatch.setattr(remote_sensor_view, "ThreadPoolExecutor", ImmediateExecutor)
    monkeypatch.setattr(remote_sensor_view.fisheye_calib, "assess_frame", assess)
    now = [100.0]
    window = RemoteSensorWindow("10.0.0.2", calibration_dir=tmp_path, link_factory=FakeLink,
                                clock=lambda: now[0])
    window.timer.stop()
    window.connect_link()
    try:
        state = window.link.state
        state.status = "live"
        first = np.full((720, 1280, 3), 1, dtype=np.uint8)
        second = np.full((720, 1280, 3), 2, dtype=np.uint8)
        state.cameras = (RemoteCameraSample(frame=first, seq=1, at=now[0]),)
        window.calibration_auto.setChecked(True)

        saved_dir = tmp_path / "cam_p1"
        for tick in (100.0, 100.18, 100.36, 100.54, 100.72):
            now[0] = tick
            window.refresh()
            window.refresh()
        assert assessed == [1]
        assert not list(saved_dir.glob("cap_*.png"))

        for seq, frame in enumerate([first] * 12 + [second] * 12, start=2):
            now[0] += 0.25
            state.cameras = (RemoteCameraSample(frame=frame, seq=seq, at=now[0]),)
            window.refresh()
            window.refresh()
            if seq == 13:
                assert len(list(saved_dir.glob("cap_*.png"))) == 1

        assert len(list(saved_dir.glob("cap_*.png"))) == 2
    finally:
        window.close()


class RecordingLink(FakeLink):
    made = []

    def __init__(self, host, *, duration_s, camera_count, check_esp32=True):
        super().__init__(host, duration_s=duration_s, camera_count=camera_count)
        self.host, self.check_esp32 = host, check_esp32
        RecordingLink.made.append(self)


def test_app_viewer_follows_only_requested_central_connection(qapp):
    """Chỉ một luồng camera/C1 theo Kết nối xe; không tự mở/đổi IP theo thông tin cũ đã lưu."""
    RecordingLink.made.clear()
    now = [0.0]
    conn = SimpleNamespace(mode="pi", target="192.168.1.40", io=None, requested=False,
                           connected=False, connecting=False)
    window = RemoteSensorWindow("", camera_count=4, link_factory=RecordingLink, connection=conn, check_esp32=False,
                                saved_host=lambda: "192.168.1.50", clock=lambda: now[0])
    window.timer.stop()
    try:
        assert not any(w.isVisibleTo(window) for w in (window.host, window.connect_button, window.stop_button))
        assert RecordingLink.made == [] and "Kết nối xe" in window.link_status.text()
        conn.target, conn.requested, conn.connecting = "192.168.1.60", True, True
        window._tick()                                                            # bấm Kết nối ở tab trung tâm
        assert len(RecordingLink.made) == 1
        first = RecordingLink.made[0]
        assert first.host == "192.168.1.60" and first.check_esp32 is False
        window._tick()
        assert len(RecordingLink.made) == 1

        first.state.status = "error"                                                # Pi tắt / Wi-Fi rớt
        conn.connecting = False                                                    # ESP32 cũng chưa nối được, vẫn giữ yêu cầu xem
        now[0] = 1.0
        window._tick()
        assert len(RecordingLink.made) == 1                                         # chưa đủ RECONNECT_S
        now[0] = 1.0 + remote_sensor_view.RECONNECT_S
        window._tick()
        assert len(RecordingLink.made) == 2 and RecordingLink.made[1].state.status == "connecting"

        conn.target = "192.168.1.70"                                                # tab Kết nối xe nối Pi khác
        window._tick()
        assert RecordingLink.made[1].closed and RecordingLink.made[-1].host == "192.168.1.70"
        last = RecordingLink.made[-1]
        conn.requested = False                                                     # Ngắt ở trung tâm, dù target cũ còn đó
        window._tick()
        assert last.closed and window.link is None
        now[0] += 2 * remote_sensor_view.RECONNECT_S
        window._tick()
        assert len(RecordingLink.made) == 3 and window.link is None
    finally:
        window.close()


def test_app_viewer_without_ip_waits(qapp):
    RecordingLink.made.clear()
    conn = SimpleNamespace(mode="pi", target="", io=None)
    window = RemoteSensorWindow("", camera_count=4, link_factory=RecordingLink, connection=conn, check_esp32=False)
    window.timer.stop()
    try:
        assert RecordingLink.made == [] and "Kết nối xe" in window.link_status.text()
    finally:
        window.close()


def test_central_connection_adopts_existing_mapping_stream_once(qapp):
    RecordingLink.made.clear()
    conn = SimpleNamespace(mode="pi", target="", io=None, requested=False)
    window = RemoteSensorWindow("", camera_count=1, connection=conn, link_factory=RecordingLink,
                                check_esp32=False)
    window.timer.stop()
    try:
        first = window.mapping_connect("10.0.0.2")
        assert len(RecordingLink.made) == 1
        conn.target, conn.requested = "10.0.0.2", True
        window._tick()
        assert window.mapping_connect("10.0.0.2") is first and len(RecordingLink.made) == 1
        conn.requested = False
        window._tick()
        assert window.link is None and first.closed
        assert not window.connection_host()
    finally:
        window.close()


def test_central_sim_request_does_not_open_live_camera(qapp):
    RecordingLink.made.clear()
    conn = SimpleNamespace(mode="pi", target="", io=None, requested=False)
    window = RemoteSensorWindow("", camera_count=1, connection=conn, link_factory=RecordingLink,
                                check_esp32=False, saved_host=lambda: "10.0.0.2")
    window.timer.stop()
    try:
        first = window.mapping_connect("10.0.0.2")
        conn.mode, conn.requested = "sim", True
        window._tick()
        assert first.closed and window.link is None and "mô phỏng" in window.link_status.text()
        with pytest.raises(RuntimeError, match="mô phỏng"):
            window.mapping_connect("10.0.0.3")
        window._tick()
        assert len(RecordingLink.made) == 1
    finally:
        window.close()


def test_app_tof_uses_central_telemetry_only(qapp):
    from autopark.perception.tof_overlay import empty_tof_overlay

    class FakeTof:
        def __init__(self, connection, **kwargs):
            self.calls = []

        def poll(self, host, *, enabled=True):
            self.calls.append((host, enabled))
            return empty_tof_overlay("Dữ liệu kiểm thử")

        def close(self):
            pass

    conn = SimpleNamespace(mode="pi", target="10.0.0.2", requested=True, connected=False, connecting=False)
    window = RemoteSensorWindow("", camera_count=4, connection=conn, link_factory=RecordingLink,
                                tof_source_factory=FakeTof, check_esp32=False)
    window.timer.stop()
    try:
        window.show()
        qapp.processEvents()
        window.tabs.setCurrentWidget(window.bird_eye)
        window.refresh()
        assert window.tof_source.calls[-1] == ("", False)                            # Pi/C1 có phiên, ESP32 thất bại
        conn.connected = True
        window.refresh()
        assert window.tof_source.calls[-1] == ("10.0.0.2", True)
        conn.connected, conn.requested = False, False
        window.refresh()
        assert window.link is None and window.tof_source.calls[-1] == ("", False)
    finally:
        window.close()


def test_app_tof_auto_reads_shared_pi_with_or_without_camera_link(qapp):
    """One click on Kết nối xe: independent camera faults/old ToF check state cannot suppress real telemetry."""
    from autopark.application.sensor_monitor import Reading
    from autopark.perception.tof_overlay import build_tof_overlay, empty_tof_overlay

    frame = build_tof_overlay([Reading(125., "mm", True) for _ in range(4)],
                              source="shared replay", firmware="1.0", age_s=0.1)

    class FakeTof:
        def __init__(self, connection, **kwargs):
            self.calls = []

        def poll(self, host, *, enabled=True):
            self.calls.append((host, enabled))
            return frame if enabled else empty_tof_overlay("Tắt")

        def close(self):
            pass

    RecordingLink.made.clear()
    host = "10.0.0.2"
    conn = SimpleNamespace(mode="pi", target=host, requested=False, connected=False, connecting=False)
    window = RemoteSensorWindow("", camera_count=4, connection=conn, link_factory=RecordingLink,
                                tof_source_factory=FakeTof, check_esp32=False)
    window.timer.stop()
    try:
        window.show()
        qapp.processEvents()
        window.tabs.setCurrentWidget(window.bird_eye)
        assert window.link is None
        # Old UI preference (or programmatically restored unchecked state) cannot require another click.
        window.tof_box.setChecked(False)
        conn.requested, conn.connected = True, True
        window.refresh()  # Pi telemetry is ready before Camera/C1 starts.
        assert window.tof_box.isChecked() and not window.tof_box.isEnabled()
        assert window.link is None and window.tof_source.calls[-1] == (host, True)
        assert window.bird_eye._tof_frame == frame

        window._sync_connection()
        assert len(RecordingLink.made) == 1 and window.link is RecordingLink.made[0]
        window.link.state.status = "error"  # Camera/C1 stream failed; telemetry is not part of that stream.
        window.refresh()
        assert window.tof_source.calls[-1] == (host, True) and window.bird_eye._tof_frame == frame
        window.tabs.setCurrentWidget(window.fsd_beta)
        assert window.fsd_beta._tof_frame == frame and window.bird_eye._tof_frame is None
        window.stop_link()
        assert window.link is None and window.fsd_beta._tof_frame == frame

        window.hide()
        assert window.tof_source.calls[-1] == ("", False) and window.fsd_beta._tof_frame is None
        window.show()
        window.refresh()
        assert window.fsd_beta._tof_frame == frame
        conn.connected, conn.requested = False, False
        window._sync_connection()
        assert window.link is None and window.tof_source.calls[-1] == ("", False)
        assert window.fsd_beta._tof_frame is None
    finally:
        window.close()


def test_mapping_connect_reuses_one_stream_without_esp32(qapp):
    RecordingLink.made.clear()
    window = RemoteSensorWindow("", camera_count=1, link_factory=RecordingLink, auto_connect=False)
    window.timer.stop()
    try:
        with pytest.raises(ValueError, match="địa chỉ IP"):
            window.mapping_connect("  ")
        assert not RecordingLink.made
        with pytest.raises(ValueError):
            window.mapping_connect("-option")
        assert not RecordingLink.made

        link = window.mapping_connect(" 10.0.0.2 ")
        assert link is window.link and link.host == window.link_host == "10.0.0.2"
        assert link.check_esp32 is False and len(RecordingLink.made) == 1
        assert window.mapping_connect("10.0.0.2") is link
        with pytest.raises(RuntimeError, match="không ngắt luồng"):
            window.mapping_connect("10.0.0.3")
        assert not link.closed and window.link is link and len(RecordingLink.made) == 1
    finally:
        window.close()


def test_mapping_connect_respects_vehicle_target_and_keeps_explicit_host_for_reconnect(qapp):
    RecordingLink.made.clear()
    now = [0.0]
    conn = SimpleNamespace(mode="pi", target="10.0.0.1", io=object(), connector=None)
    window = RemoteSensorWindow("", camera_count=1, link_factory=RecordingLink, connection=conn,
                                check_esp32=False, auto_connect=False, clock=lambda: now[0])
    window.timer.stop()
    try:
        with pytest.raises(RuntimeError, match="Xe đang kết nối"):
            window.mapping_connect("10.0.0.2")
        assert not RecordingLink.made and conn.target == "10.0.0.1"

        conn.io = None           # target cũ còn lưu sau ngắt kết nối, không phải phiên lái đang hoạt động.
        first = window.mapping_connect("10.0.0.2")
        assert window.connection_host() == "10.0.0.2" and conn.target == "10.0.0.1"
        window.auto_connect = True
        first.state.status = "error"
        now[0] += remote_sensor_view.RECONNECT_S + 1.0
        window._sync_connection()
        assert first.closed and window.link.host == "10.0.0.2"
        assert len(RecordingLink.made) == 2

        conn.io = object()       # xe mở lại kết nối thật tới target cũ: ưu tiên target thật như trước.
        second = window.link
        window._sync_connection()
        assert second.closed and window.link.host == "10.0.0.1"
        assert len(RecordingLink.made) == 3
    finally:
        window.close()


def test_viewer_cannot_stop_map_owned_recording(qapp, tmp_path):
    from autopark.rig.remote_view_link import RemoteSensorLink

    class SyntheticLink(RemoteSensorLink):
        def start(self):
            self._update(status="live", detail="synthetic")

    window = RemoteSensorWindow("10.0.0.2", camera_count=1, link_factory=SyntheticLink,
                                clock=lambda: 100.0, auto_connect=False)
    window.timer.stop()
    try:
        link = window.mapping_connect("10.0.0.2")
        scan = LidarScan(SourceStamp("pi_lidar", 100.0), (0.0,), (1.0,))
        link._update(scan=scan, scan_seq=1, scan_at=100.0)
        window.refresh()
        assert window.lidar_record_button.isEnabled() and window.stop_button.isEnabled()

        owner = object()
        link.start_lidar_recording(tmp_path / "map", owner=owner)
        assert link.lidar_recording_count(owner=owner) == 0
        window.refresh()
        assert not window.lidar_record_button.isEnabled() and not window.lidar_record_cameras.isEnabled()
        assert not window.stop_button.isEnabled() and "Bản đồ LiDAR đang ghi" in window.lidar_record_status.text()
        # Chặn cả thao tác khi giao diện chưa kịp cập nhật và lệnh ngắt do người dùng, không dừng recorder của map.
        window.lidar_record_button.setChecked(True)
        assert not window.lidar_record_button.isChecked()
        window._stop_requested()
        assert window.link is link and link.lidar_recording_count(owner=owner) == 0

        link._record_scan(scan, 100_000_000_000)
        link.stop_lidar_recording(owner=owner)
        window.refresh()
        assert window.lidar_record_button.isEnabled() and window.lidar_record_cameras.isEnabled()
        assert window.stop_button.isEnabled()
    finally:
        window.close()


def test_sender_source_passes_esp32_flag():
    from autopark.rig.remote_view_link import _sender_source
    assert b"VIEW_CHECK_ESP32 = False\n" in _sender_source(10.0, 4, False)
    assert b"VIEW_CHECK_ESP32 = True\n" in _sender_source(10.0, 4)


def test_rig_calibration_button_captures_solves_and_rebuilds(qapp, tmp_path):
    """Nút Hiệu chuẩn camera (27/11/2026): gom 3 ảnh/camera, giải bằng 4 tờ in, ghi rig, dựng lại BEV và giữ FSD beta."""
    import sys
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
    import test_sheet_extrinsics as tse
    from autopark.perception import extrinsics_calib as ec
    from autopark.perception import rig_sheets as rs
    from autopark.perception.calib_board import render_rects_png

    textures = {}
    for sheet in rs.SHEETS:
        rects, _ = rs.page_content(sheet, rs.make_board(sheet["first_id"]))
        textures[sheet["key"]] = render_rects_png(rs.PAGE_MM, rects, (), tse.DPI)
    images = {port: tse.render(port, textures)[0] for port in (1, 2, 3, 4)}

    now = [100.0]
    window = RemoteSensorWindow("10.0.0.2", camera_count=4, link_factory=FakeLink, clock=lambda: now[0])
    window.timer.stop()
    window.rig_calib_folder = tmp_path / "phien"
    window.rig_calib_out = tmp_path / "rig_v1.json"
    window.rig_calib_kwargs = {"vehicle": dict(tse.VEHICLE), "intrinsics": tse._synth_intrinsics,
                               "allow_synthetic": True}
    try:
        window.connect_link()
        state = window.link.state
        state.status = "live"
        old_fsd, old_bev = window.fsd_beta, window.bird_eye
        window.start_rig_calibration()
        assert window.rig_calib_button.text() == "Đang chụp ảnh…" and not window.rig_calib_button.isEnabled()
        for seq in range(1, 4):                                      # ba khung mới của mỗi camera
            now[0] += 0.2
            state.cameras = tuple(RemoteCameraSample(frame=images[p], seq=seq, at=now[0]) for p in (1, 2, 3, 4))
            window._advance_rig_calibration()
        assert window._rig_calib["stage"] == "solve"
        window._rig_calib["future"].result(timeout=120)
        window._advance_rig_calibration()
        assert window._rig_calib is None and window.rig_calib_button.isEnabled()
        box = window._rig_calib_box
        assert box.text() == "Hiệu chuẩn xong: cả 4 camera đạt", box.informativeText()
        assert window.rig_calib_out.is_file() and (tmp_path / "phien" / "to_in" / "cam_p2" / "anh_3.png").is_file()
        assert window.fsd_beta is old_fsd and window.bird_eye is not old_bev
        assert [window.tabs.tabText(i) for i in range(window.tabs.count())] == [
            "Camera và C1", "Nhìn từ trên (BEV)", "FSD 2D", "FSD 3D",
        ]
        assert window.tabs.indexOf(window.fsd_beta) == 3 and window.tabs.indexOf(window.bird_eye) == 1
        box.close()
    finally:
        window.close()


def test_rig_calibration_needs_live_cameras(qapp):
    window = RemoteSensorWindow("10.0.0.2", camera_count=4, link_factory=FakeLink)
    window.timer.stop()
    try:
        window.start_rig_calibration()
        assert window._rig_calib is None and window._rig_calib_box.text() == "Chưa có hình từ Pi"
        window._rig_calib_box.close()
    finally:
        window.close()
