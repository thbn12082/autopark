"""Phiên đỗ cục bộ. Pi sở hữu bản đồ, quỹ đạo và vòng điều khiển.

Giao diện chỉ gửi tư thế đích trong hệ trục sau, duyệt đường cụ thể và
giữ liên lạc. Chỉ chặng đã được duyệt mới đi qua Session.start_run.
"""
from dataclasses import replace
import gc
import math
from secrets import token_hex
import time

from autopark.application.fsd_control import FsdControlLoop
from autopark.application.fsd_localization import build_fsd_source
from autopark.application.fsd_vehicle_link import FsdVehicleLink
from autopark.application.lidar_real_parking import MAP_RESOLUTION_M, build_real_map, scenario_from_map
from autopark.application.parking_recovery import ReplanTicket, reframe
from autopark.application.session import Session, SessionState
from autopark.application.vehicle_link import DriveMode, LinkParams, POSE_OK
from autopark.control.imu_motion import LongitudinalMotion
from autopark.domain.computation import planning_timeslice
from autopark.domain.types import Pose
from autopark.lidar.pose_config import load_lidar_pose_config
from autopark.lidar.scan_odometry import OdometryConfig, ScanOdometry
from autopark.planning.portfolio import PortfolioParams, parking_score
from autopark.control.lidar_throttle import LidarThrottle
from autopark.geometry.footprint import check_pose
from autopark.planning.trajectory import reverse_left_approach
from autopark.storage import drive_profile
from autopark.storage.live_capture import save_live_recording
from autopark.storage.vehicle_trial import TRIAL_ROOT, save_trial
from autopark.transport.protocol import State


class AwaitingStandstill(RuntimeError):
    """C1 vẫn ở đúng mốc dừng nhưng cửa sổ vận tốc chưa xác nhận đứng yên."""


class UnreachableGoal(ValueError):
    """Đích bị từ chối sau khi đã dựng được bản đồ của phiên."""
    def __init__(self, message, reference):
        super().__init__(message)
        self.reference = reference


def relative_goal(start, xyz):
    if (not isinstance(xyz, (tuple, list)) or len(xyz) != 3
            or any(type(v) not in (float, int) or not math.isfinite(v) for v in xyz)):
        raise ValueError("Đích cần x, y theo mét và góc theo radian")
    return reframe(Pose(*xyz), Pose(0., 0., 0.), start)


def nearby_goal(scenario, cfg, requested):
    """Gợi ý điểm gần nhất cùng hướng nếu chỉ mép xe chạm vùng khuất."""
    def test(pose):
        return check_pose(cfg, pose, scenario.obstacles, scenario.bounds)

    hit = test(requested)
    if hit.ok or hit.out_of_bounds or not hit.obstacle_ids:
        return requested
    kinds = {o.kind for o in scenario.obstacles if o.id in hit.obstacle_ids}
    if kinds != {"unknown"}:
        return requested
    # Tìm từ gần ra xa, không dời qua vật cản hoặc tự xoay hướng đỗ.
    # Trả vị trí đề xuất cho màn hình trước khi cấp quyền chạy.
    for cm in range(1, 5):
        if cm / 100. > scenario.goal.tolerance_xy:
            break
        best, clearance = None, .005
        for i in range(24):
            angle = math.tau*i/24
            p = Pose(requested.x + cm*.01*math.cos(angle),
                     requested.y + cm*.01*math.sin(angle), requested.yaw)
            result = test(p)
            if result.ok and result.min_clearance >= clearance:
                best, clearance = p, result.min_clearance
        if best is not None:
            return best
    return requested


def plan_session(real, cfg, goal, key, profile=None, intent=None, *, suggest=False):
    """Dùng chung bộ lập đường và các giới hạn hiệu chuẩn với màn hình FSD."""
    scenario = scenario_from_map(real, cfg)
    requested = goal
    if suggest and intent is None:
        goal = nearby_goal(scenario, cfg, requested)
    left = reverse_left_approach(scenario.start, goal, intent)
    gain = getattr(profile, "steering_gain", None)
    params = PortfolioParams(prefer_aligned=True, prefer_reverse_corner=True,
                             c1_latency_s=load_lidar_pose_config().max_pose_age_s,
                             steering_gain=gain,
                             min_planning_radius_m=drive_profile.planning_radius(key, reverse_left=left)
                             if gain is None else None)
    # Xét thêm một bán kính khi không đủ chỗ hoặc cần hơn ba chặng.
    # Mỗi phương án đều qua đầy đủ bước kiểm của Session trước khi so.
    candidates = [params]
    if params.min_planning_radius_m is not None and intent in (None, "forward_entry", "reverse_entry"):
        radius = params.min_planning_radius_m + cfg.width/2.
        candidates.append(replace(params, min_planning_radius_m=radius))
    result = best = best_score = None
    throttle = LidarThrottle()
    reserve = throttle.launch_stop_reserve_m + throttle.stop_band
    deadline = time.monotonic()+params.time_limit
    for candidate in candidates:
        budget = deadline-time.monotonic()
        if budget < .1:
            break
        session = Session(scenario_from_map(real,cfg), cfg,
                          planner_params=replace(candidate, time_limit=budget))
        session.set_goal_pose(goal)
        if intent:
            session.set_case_requirements(intent, session.scenario.goal)
        result = session.plan_sync()
        if result.ok and session.state == SessionState.READY:
            path = session.trajectory
            # Khi so bán kính, không đổi chiều vào ô của phương án đã có.
            score = parking_score(path, cfg, reserve)
            if best is None or (score < best_score and
                    path.points[-1].direction == best.trajectory.points[-1].direction):
                if best is not None:
                    best.close()
                best, best_score = session, score
            else:
                session.close()
            if best.trajectory.n_cusps <= 2 and (best_score[1] == 0. or best.trajectory.n_cusps == 0):
                break
        else:
            session.close()
            if result.status == "CANCELLED":
                if best is not None:
                    best.close()
                raise ValueError(result.message or result.status)
            if result.status != "NO_PATH":
                break
    if best is not None:
        best.requested_goal = requested
        return best
    if result is None:
        raise ValueError("Hết thời gian tìm đường")
    raise ValueError(result.message or result.status)


def verify_capture(scans):
    """Đối chiếu chuyển động khi dựng bản đồ trước khi chốt đích kéo tay."""
    # Lưới 5 cm của odometry tổng quát có thể làm phòng tĩnh lệch
    # quá 2 cm tại mép ô. Dùng cùng độ phân giải với bản đồ đỗ xe,
    # không ngoại suy vận tốc giữa các vòng khi kiểm đứng yên.
    odom = ScanOdometry(OdometryConfig(resolution_m=MAP_RESOLUTION_M, motion_model="zero"))
    for scan in scans:
        step = odom.update(scan.angles_rad, scan.ranges_m, scan.stamp.t)
        if (step.status not in ("INIT", "OK") or math.hypot(step.x, step.y) > .02
                or abs(step.theta) > math.radians(2.)):
            raise ValueError("C1 chưa xác nhận xe đứng yên trong cửa sổ dựng bản đồ")


class PiParking:
    """Chủ duy nhất của Session trên Pi. Luồng thu C1 chỉ gọi ingest()."""

    def __init__(self, io, cfg, host, *, root=TRIAL_ROOT, clock=time.perf_counter):
        self.io, self.cfg, self.root, self.clock = io, cfg, root, clock
        self.context = (host, token_hex(12))
        self.boot = io.hello.boot_id
        self.key = drive_profile.vehicle_key(cfg, host, io.hello.firmware_version)
        self.profile = drive_profile.load_profile(root, self.key)
        self.rolling = drive_profile.load_rolling(self.key)
        self.source = self.session = self.real = self.loop = None
        self.ticket = self.replan = None
        self.capture_root = self.root.parent/"lidar_pi"/"fsd"
        self.replanned = self._cusp_retry_used = False
        self.after = clock()
        self.receipt = None
        self.connection_health = None
        self.locked = False
        self._writers = []
        self.accel = LongitudinalMotion()
        self._gc_settings = None

    def idle(self):
        io = self.io
        tel = io.latest()
        return (not self.locked and io.connected and io.hello is not None
                and io.hello.boot_id == self.boot and io.hello.firmware_version == "1.13"
                and io.hello.manual_drive and tel is not None and io.telemetry_fresh(max_age_s=.30)
                and tel.state == State.DISARMED and not tel.fault
                and tel.effort == 0 and tel.speed_ref_mps == 0)

    def sample_idle(self, frames):
        """Đo độ lệch khi C1 xác nhận đứng yên, trước khi giao cổng cho vòng lái."""
        if not frames or self.source is None or not self.idle():
            return
        sample = self.source.latest()
        if (sample is None or sample.simulated or sample.status != POSE_OK or sample.longitudinal_mps != 0.
                or not 0. <= self.io.now()-sample.t <= self.source.config.max_pose_age_s):
            self.accel = LongitudinalMotion()
            return
        for tel in frames:
            if tel.state == State.DISARMED and tel.effort == 0. and not tel.fault:
                self.accel.telemetry(tel, at_rest=True)

    def ingest(self, scan):
        source = self.source
        if source is None or source.closed:
            return
        if (scan.stamp.source_id != "pi_lidar" or scan.stamp.frame_id != "lidar"
                or not scan.stamp.fresh(self.clock(), source.config.max_pose_age_s)):
            source.delayed_scan()
            return
        source.on_scan(scan, t_perf=scan.stamp.t, pi_wait_s=0.)

    def invalidate(self, *, keep_map=False):
        if self.loop is not None:
            raise RuntimeError("Đang bám đường")
        self.ticket = None
        if self.session is not None:
            self.session.close()
            self.session = None
        if keep_map:
            return
        self.real = None
        source, self.source = self.source, None
        if source is not None:
            source.set_feed_kind(None)
            source.close()

    def parked_pose(self):
        """Chỉ dùng vị trí đo mới trên bản đồ đang mở, không lấy gốc của lượt trước."""
        src = self.source
        if self.real is None or src is None or src.closed or src.worker_error:
            return None
        sample = src.latest()
        if (sample is None or sample.status != POSE_OK or sample.simulated or sample.pose is None
                or sample.longitudinal_mps != 0. or not 0. <= self.io.now()-sample.t <= src.config.max_pose_age_s):
            return None
        return sample.pose

    def bind_reference(self, real):
        """Luồng chính giữ một gốc và một worker định vị cho cả phiên."""
        if self.source is not None or self.real is not None:
            raise RuntimeError("Phiên đã có bản đồ")
        src = build_fsd_source(real, self.cfg, load_lidar_pose_config(), mirror=False, perf=self.clock)
        src.full_start_window = True
        src.set_lidar_mirror(False)
        src.set_feed_kind("live")
        src.bind_clock(self.io.now)
        src.start()
        self.real, self.source = real, src

    def prepare(self, scans, goal, *, recovery=None, refresh=False):
        """Chốt lô và phiên trên luồng chính. Hàm trả về chỉ đọc bản chụp."""
        if self.loop is not None:
            raise RuntimeError("Chưa dừng xe")
        self.ticket = None
        if not self.idle():
            raise RuntimeError("Chờ ESP32 trung tính, cùng phiên khởi động")
        now = self.clock()
        reuse = self.real is not None and not refresh
        if refresh and recovery is not None:
            raise ValueError("Không đổi hệ tọa độ trong lúc tính lại đường")
        if not reuse and (not scans or scans[-1].stamp.t-scans[0].stamp.t < 5.4
                or any(s.stamp.source_id != "pi_lidar" or s.stamp.frame_id != "lidar"
                       or not s.stamp.fresh(now, 6.5) or s.stamp.t <= self.after for s in scans)
                or any(not 0 < b.stamp.t-a.stamp.t <= .25 for a,b in zip(scans, scans[1:]))
                or now-scans[-1].stamp.t > .20):
            raise ValueError("Chờ đủ vòng C1 mới khi xe đứng yên")
        if reuse and (not scans or scans[-1].stamp.source_id != "pi_lidar"
                      or scans[-1].stamp.frame_id != "lidar" or not scans[-1].stamp.fresh(now, .20)):
            raise AwaitingStandstill("Chờ vòng C1 mới")
        if recovery is not None:
            if recovery is not self.replan or self.source is None or self.io.now() > recovery.deadline:
                raise RuntimeError("Hết hạn lập lại đường")
            sample = self.source.latest()
            stamp, age = self.io.now(), self.source.config.max_pose_age_s
            # Vòng thô có thể tới trước khi định vị kịp công bố tư thế
            # sau DISARM. Giữ yêu cầu cũ trong hạn, không dùng tư thế cũ.
            if reuse and (sample is None or sample.t <= recovery.stop_t):
                raise AwaitingStandstill("Chờ C1 xác nhận vị trí sau khi dừng")
            if not recovery.same_stop(sample, stamp, age):
                raise RuntimeError("C1 chưa xác nhận đúng vị trí dừng, cần lập đường mới")
            recovery = recovery.at_capture(sample, stamp, age)
            if recovery is None:
                # Không tiêu lượt lập lại vì một mẫu vận tốc dao động. Mỗi
                # vòng chờ kiểm lại tư thế, quyền và hạn ban đầu của lượt.
                raise AwaitingStandstill("Chờ C1 xác nhận xe đứng yên để lập lại đường")
        if reuse:
            pose = recovery.stop if recovery else self.parked_pose()
            if pose is None:
                raise AwaitingStandstill("Chờ xe đứng yên trên bản đồ hiện tại")
            # Chỉ thay tư thế đầu của bài toán. Bản đồ và đích vật lý
            # của lượt tự tính lại vẫn nằm trong hệ tọa độ ban đầu.
            reference = replace(self.real, start=pose)
        else:
            reference = None
        if recovery is None:
            self._cusp_retry_used = False
        elif recovery.continuation:
            self._cusp_retry_used = True
        self.replan = None
        self.invalidate(keep_map=reuse)
        captured = () if reuse else tuple(scans)
        relative = None if recovery else relative_goal(Pose(0.,0.,0.), goal)
        root, cfg, key, profile = self.capture_root, self.cfg, self.key, self.profile

        @planning_timeslice()
        def compute():
            real = reference
            if real is None:
                verify_capture(captured)
                real = build_real_map([save_live_recording(captured, root)], vehicle=cfg, live_route=True)
            dest = (recovery.goal.pose if recovery else reframe(relative, Pose(0.,0.,0.), real.start))
            if recovery and recovery.continuation:
                # Ưu tiên đi nốt chặng cuối từ vị trí dừng thật. Nếu không
                # có cung khả thi, vẫn giữ yêu cầu về chiều vào đích.
                try:
                    return real, plan_session(real, cfg, dest, key, profile, recovery.continuation)
                except ValueError:
                    return real, plan_session(real, cfg, dest, key, profile,
                                              recovery.intent or recovery.continuation + "_entry")
            try:
                return real, plan_session(real, cfg, dest, key, profile,
                                          recovery.intent if recovery else None, suggest=recovery is None)
            except ValueError as exc:
                if reference is None:
                    raise UnreachableGoal(str(exc), real) from exc
                raise
        return compute

    def accept_plan(self, real, session, *, replanned, permitted):
        """Chỉ luồng chính có thể công bố kết quả và cấp mã đường."""
        if self.loop is not None or not self.idle() or not permitted():
            session.close()
            raise RuntimeError("Đã hủy đường vì phiên xe hoặc giao diện thay đổi")
        try:
            if self.real is None:
                self.bind_reference(real)
            else:
                if self.real.states is not real.states or self.source is None:
                    raise RuntimeError("Bản đồ đã đổi trong khi tính đường")
                self.source.set_hint(real.start)
        except Exception:
            session.close()
            raise
        self.accel = LongitudinalMotion()
        self.session = session
        self.replanned = replanned
        self.ticket = token_hex(16)
        return self.ticket

    def ready(self):
        if (self.loop is not None or not self.ticket or not self.idle()
                or self.source is None or not self.source.available):
            return False
        sample = self.source.latest()
        return bool(self.session is not None and self.source.estimator.hint == self.session.scenario.start
                    and sample and sample.status == POSE_OK and not sample.simulated
                    and sample.longitudinal_mps == 0.
                    and 0 <= self.io.now()-sample.t <= self.source.config.max_pose_age_s
                    and not self.source.start_problems()[0]
                    and not self.source.start_gate("VEHICLE_IO", hardware=True)[0])

    def _defer_full_collection(self):
        """Tiến trình Pi có duy nhất một phiên lái, giới hạn bởi thời gian chạy."""
        # Trên Pi 4 một lần quét thế hệ 2 đã giữ GIL 72,6 ms, lâu hơn
        # hạn còn lại của gói bù. Giữ thu gom thường xuyên ở hai thế hệ
        # đầu, chỉ dời lần quét lớn đến khi trả quyền điều khiển.
        if self._gc_settings is None and gc.isenabled():
            current = gc.get_threshold()
            deferred = (*current[:2], max(current[2], 1 << 30))
            if current != deferred:
                gc.set_threshold(*deferred)
                self._gc_settings = (current, deferred)

    def _restore_collection(self):
        settings, self._gc_settings = self._gc_settings, None
        if settings is not None:
            previous, deferred = settings
            if gc.get_threshold() == deferred:
                gc.set_threshold(*previous)

    def start(self, ticket, permitted):
        if not ticket or ticket != self.ticket or self.loop is not None:
            raise RuntimeError("Đường không còn hiệu lực")
        if not self.idle():
            self.ticket = None
            raise RuntimeError("Mất xác nhận trung tính hoặc ESP32 đổi phiên")
        if not self.ready() or not permitted():
            # Chưa ARM. Chờ C1 mới rồi cho bấm lại, không tự phát lại START.
            raise RuntimeError("Thiếu xác nhận mới từ C1, bo hoặc giao diện")
        self.ticket = None
        src, session = self.source, self.session
        params = replace(LinkParams.for_pi(src.config.max_pose_age_s),
                         max_pose_age_s=src.config.max_pose_age_s)
        link = FsdVehicleLink.shared(DriveMode.VEHICLE_IO, self.io, self._release,
                                     pose_source=src, params=params)
        self.locked = True
        link.local_pi = True
        link.longitudinal, self.accel = self.accel, LongitudinalMotion()
        link.start_permitted = permitted
        link.parking_demo = True
        link.drive_profile = self.profile
        link.rolling_map = self.rolling
        if self.profile is None:
            link.reverse_gains = drive_profile.reverse_gains(self.key)
            link.forward_gains = drive_profile.forward_gains(self.key)
        self.receipt = None
        link.on_trial_end = self._finished
        try:
            self._defer_full_collection()
            session.set_vehicle_link(link)
            session.start_run()
            loop = FsdControlLoop(session)
            if not permitted():
                loop.request_stop()
            loop.start()
            self.loop = loop
        except BaseException:
            try:
                link.close()
            finally:
                self._restore_collection()
            raise

    def _release(self):
        self.locked = False

    def _finished(self, result, commands, events):
        s = self.session
        result.update(vehicle_key=self.key, map_sources=list(self.real.sources),
                      start_pose=s.scenario.start.to_dict(), replanned=self.replanned,
                      trajectory_m=s.trajectory.length, min_planning_radius_m=getattr(s.planner_params, 'min_planning_radius_m', None))
        if getattr(s, "requested_goal", None) is not None:
            result["requested_goal"] = s.requested_goal.to_dict()
        report = s.report
        if report is not None:
            result["final_estimate"] = dict(pose=report.final_state.pose.to_dict(),
                position_error_m=report.position_error, heading_error_deg=math.degrees(report.heading_error),
                within_goal_and_stopped=report.completed)
            if (not self.replanned or not self._cusp_retry_used) and result.get("neutral_confirmed"):
                ticket = ReplanTicket.from_stop(
                    result, events, self.context, self.io, s.scenario.start, report.final_state,
                    s.scenario.goal, s.goal_slot, s.route_intent)
                # Chỉ sửa điểm đổi chiều một lần sau khi lập lại. Đường mới
                # nhận vé mới và cần lệnh START riêng.
                if ticket and (not self.replanned or ticket.continuation):
                    self.replan = ticket
                    result["cusp_continuation"] = ticket.continuation
        if self.connection_health:
            result["pi_link"] = self.connection_health()
        self.receipt = result
        self._writers = [w for w in self._writers if w.is_alive()]
        self._writers.append(save_trial(self.root, s.scenario.goal, result, commands, events, lambda _: None))

    def finish(self):
        loop = self.loop
        if loop is None:
            return
        try:
            loop.finish()
        finally:
            self.loop = None
            self.after = self.clock()
            try:
                self.session.run_link.close()
            finally:
                self._restore_collection()
        if not self.receipt or not self.receipt.get("neutral_confirmed"):
            self.locked = True
            self.replan = None
            raise RuntimeError("Chưa xác nhận DISARM và ga 0, kết thúc phiên")

    def close(self):
        try:
            self.finish()
        finally:
            self.invalidate()
            # Chỉ đợi ghi tệp khi kết thúc phiên, ngoài vòng bám và sau khi
            # đã trả quyền điều khiển. Không để tệp dở khi đóng tiến trình.
            for writer in self._writers:
                writer.join()
            self._writers.clear()
