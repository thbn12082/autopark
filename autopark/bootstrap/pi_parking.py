"""Chạy riêng trên Pi. Giao thức SSH chỉ nhận đích, duyệt đường và DỪNG."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from importlib.machinery import EXTENSION_SUFFIXES
import ipaddress
import os
import signal
from threading import Event
import sys
import time
from contextlib import contextmanager

from autopark.application.pi_parking import AwaitingStandstill, PiParking, UnreachableGoal
from autopark.application.vehicle_link import POSE_OK
from autopark.storage.scenario_store import CONFIGS_DIR, load_vehicle_config
from autopark.transport.pi_console import PiConsole, encode, plan_digest, scan_payload
from autopark.transport.pi_devices import LocalScans, devices
from autopark.transport.pi_channel import listen, connect_client


def require_native():
    from autopark.application import fsd_control, fsd_vehicle_link
    from autopark.control import (_drive_native, lidar_motion, lidar_fusion, imu_motion,
                                  lidar_throttle, steering_response, tracker, _kernels as motion)
    from autopark.geometry import _kernels as sweep, fast_collision, footprint
    from autopark.lidar import (_c1_native, _kernels as maps, occupancy, scan_odometry,
                                localize, pose_estimator)
    from autopark.planning import (cand_reference, portfolio, heuristic, _kernels as search,
                                   trajectory, cand_maneuver_arcs, cand_lattice_macro)
    from autopark.safety import c1_guard
    names = (fsd_control, fsd_vehicle_link, _drive_native, lidar_motion, lidar_fusion, imu_motion,
             lidar_throttle, steering_response, tracker, motion, sweep, fast_collision, footprint,
             _c1_native, maps, occupancy, scan_odometry, localize, pose_estimator, cand_reference,
             portfolio, heuristic, search, trajectory, cand_maneuver_arcs, cand_lattice_macro, c1_guard)
    for module in names:
        if not module.__file__.endswith(tuple(EXTENSION_SUFFIXES)):
            raise RuntimeError(f"Chưa nạp bản biên dịch {module.__name__}")
    return len(names)


def plan_data(session):
    path = session.trajectory.points
    goal = session.scenario.goal.pose
    return {"goal": [goal.x, goal.y, goal.yaw],
            "legs": [[path[a].direction, [[p.pose.x, p.pose.y] for p in path[a:b+1]]]
                     for a, b in session.trajectory.segments]}


@contextmanager
def _session_interval():
    """Nhường CPU cho luồng phản hồi cả trong lúc lập đường và kiểm START."""
    previous = sys.getswitchinterval()
    try:
        if previous > .001:
            sys.setswitchinterval(.001)
        yield
    finally:
        if previous > .001 and abs(sys.getswitchinterval()-.001) < 1e-9:
            sys.setswitchinterval(previous)


def serve(car, scans, wire, output, clock=time.perf_counter):
    # Không lập đường trong lúc bám. Khi đứng yên vẫn phục vụ màn hình,
    # DỪNG và các phản hồi SSH trong lúc khớp bản đồ và tính quỹ đạo.
    with _session_interval(), ThreadPoolExecutor(max_workers=1, thread_name_prefix="pi-session") as worker:
        try:
            _exchange(car, scans, wire, output, clock, worker)
        finally:
            # Hủy quyền trước khi đợi tác vụ kiểm START trả về.
            wire.stop()


def _exchange(car, scans, wire, output, clock, worker):
    note = "Chờ C1"
    job = request_id = arming = permit = None
    revoked = False
    last_scan, last_reply = None, clock()
    drawing = route = queued_plan = final_goal = None
    while not wire.closed.is_set() and not (wire.shutdown and wire.shutdown.is_set()):
        if scans.stop.is_set() or not car.io.connected:
            raise RuntimeError(scans.error or "Đã mất kết nối xe")
        now = clock()
        frames = scans.window(car.after, now)
        fresh = bool(frames and frames[-1].stamp.fresh(now, .20))
        full = fresh and frames[-1].stamp.t-frames[0].stamp.t >= 5.4
        action = wire.action()
        # Chỉ xếp đích, không bao giờ xếp START để chạy muộn. Kiểm
        # proof ngay khi nhận để thời gian chờ worker cũ không làm
        # quá hạn yêu cầu B. Phải giữ liên lạc liên tục trong lúc chờ.
        if action and action["op"] == "plan" and job is not None:
            queued_plan = (action, wire.lease())
            request_id = action.get("request_id")
            revoked = True
            action = None
        if job is None and queued_plan is not None:
            pending, valid = queued_plan
            queued_plan = None
            if valid() and (not action or action["op"] != "plan"):
                action = pending
        if wire.connected():
            last_reply = now
        if arming is not None:
            # Vẫn gửi khung SSH trong khi Session kiểm đường và
            # đợi các phản hồi mới của bo. Chỉ worker được đọc USB.
            if arming.done():
                done, arming = arming, None
                try:
                    done.result()
                    note = "Đang bám đường"
                except (ValueError, RuntimeError, OSError) as exc:
                    note = str(exc)
                    if car.locked:
                        raise
                continue
        elif car.loop is not None:
            if not permit or not permit():
                car.loop.request_stop()
            else:
                car.loop.pulse()
            if not car.loop.running:
                car.finish()
                # Tính lại đích theo tư thế lúc dừng. Khung cuối khi xe
                # còn chạy có thể cũ hơn kết quả chốt của vòng điều khiển.
                report = car.session.report
                if report is not None and report.final_state.usable():
                    end = report.final_state.pose
                    goal = car.session.scenario.goal.pose
                    final_goal = [*end.to_body(goal.x, goal.y), end.heading_error_to(goal)]
                note = car.receipt.get("reason") or car.receipt["outcome"]
                continue
        else:
            # Chỉ lấy hàng đợi lúc nhàn. Khi chạy, vòng điều khiển sở hữu toàn bộ telemetry.
            telemetry = car.io.poll(block=False)
            sample_idle = getattr(car, "sample_idle", None)
            if sample_idle is not None:
                sample_idle(telemetry)
            if wire.cancelled.is_set():
                car.ticket = final_goal = None
                note = "Đã dừng"
            elif car.ticket and permit is not None and not permit():
                # Đường chờ duyệt cũng thuộc phiên đã lập nó. Một phản hồi
                # đến muộn sau khi đứt Wi-Fi không thể cấp lại quyền cũ.
                car.ticket = None
                note = "Mất liên lạc, cần lập lại đường"
            try:
                if job is not None:
                    # Mất kết nối trong lúc tính không cho hồi sinh đường
                    # cũ sau khi Wi-Fi trở lại, kể cả nếu kết quả vừa xong.
                    revoked |= not permit()
                    if job.done():
                        done, job = job, None
                        real, session = done.result()
                        if revoked:
                            session.close()
                            note = "Đang đổi đích…" if queued_plan is not None else "Đã hủy đường"
                        else:
                            car.accept_plan(real, session, permitted=permit)
                            if car.ticket:
                                drawing = plan_data(car.session)
                                route = plan_digest(request_id, car.ticket, drawing)
                            note = "Chờ C1 xác nhận vị trí"
                elif action and action["op"] == "start" and wire.allowed():
                    if (request_id and request_id == action.get("request_id") and car.ticket
                            and action.get("ticket") == car.ticket and permit is not None and permit()
                            and action.get("review") == route and wire.reviewed(route)):
                        if (car.session is None
                                or plan_digest(request_id, car.ticket, plan_data(car.session)) != route):
                            car.ticket = None
                            raise RuntimeError("Đường đã thay đổi, cần lập lại")
                        wire.begin_run()
                        car.connection_health = wire.health
                        arming = worker.submit(car.start, action.get("ticket"), permit)
                        note = "Đang kiểm tra trước khi chạy"
                elif wire.allowed() and action and action["op"] == "plan":
                    # Một lần bấm Lập đường cho đúng một yêu cầu. Đổi chiều
                    # thuộc lượt đang chạy, không được cấp vé hay đổi đường.
                    final_goal = car.ticket = None
                    request_id = action.get("request_id")
                    if not isinstance(request_id, str) or not 1 <= len(request_id) <= 48:
                        raise ValueError("Thiếu mã yêu cầu lập đường")
                    permit = wire.lease()
                    revoked = False
                    compute = car.prepare(frames, action.get("goal"), refresh=action.get("refresh") is True)
                    job = worker.submit(compute)
                    note = "Đang lập đường…"
            except UnreachableGoal as exc:
                if not revoked and permit is not None and permit() and car.idle() and car.source is None:
                    car.bind_reference(exc.reference)
                note = str(exc)
            except AwaitingStandstill as exc:
                note = str(exc)
            except (ValueError, RuntimeError, OSError) as exc:
                note = str(exc)
                if car.locked:
                    raise
            if car.io.hello is None or car.io.hello.boot_id != car.boot:
                raise RuntimeError("ESP32 đã đổi phiên")
        if now-last_reply > 12.:
            return
        # Không gửi nhầm vòng quét cũ sau khi lập đường. Qt chỉ cần
        # ảnh mới nhất, không được dùng thời điểm nhận để cấp phép lái.
        t = clock()
        if t-now > .20:
            last_reply = t
            continue
        active = arming is not None or car.loop is not None
        advertised = route if not active and car.ticket else None
        seen = wire.reviewed(advertised)
        ready = not active and fresh and seen and car.ready()
        idle = not active and job is None and queued_plan is None and car.idle()
        # Khi đã có bản đồ, một lô quét dài không thay được tư thế
        # đứng yên trong hệ đó. Chỉ Ctrl+R mới yêu cầu dựng lại.
        mapped = getattr(car, "real", None) is not None
        can_refresh = bool(idle and full)
        can_plan = bool(idle and fresh and (car.parked_pose() is not None if mapped else full))
        label = note
        if note == "Chờ C1" and fresh:
            label = "Chọn đích" if can_plan else (
                "Chờ đứng yên trên bản đồ đã lưu" if mapped else "Đang thu bản đồ C1")
        if ready:
            label = "Đường đã sẵn sàng"
            requested = getattr(car.session, "requested_goal", None)
            if requested is not None:
                shift = requested.distance_to(car.session.scenario.goal.pose)
                if shift > .001:
                    label = f"Đích đề xuất cách điểm chọn {shift*100:.0f} cm"
        elif car.ticket and not active and car.source and not car.source.available:
            if car.source.last_scan is None:
                label = "Chờ vòng C1 đầu tiên trên bản đồ mới"
            else:
                label = car.source.reason or "Chờ C1 xác nhận vị trí"
        packet = dict(ticket=None if active else car.ticket, route=advertised,
                      running=active, ready=ready, can_plan=can_plan, can_refresh=can_refresh,
                      request_id=request_id, planning=job is not None or queued_plan is not None, note=label)
        if getattr(car, "real", None) is not None and car.real.sources:
            packet["map_id"] = os.path.basename(car.real.sources[0])
        if active and car.loop is not None and drawing:
            target = getattr(car.session, "last_output", None)
            if target is not None and 0 <= target.segment < len(drawing["legs"]):
                leg = target.segment + 1
                phase = "Đang đổi chiều" if target.phase == "STOP_AT_CUSP" else "Đang bám đường"
                packet["note"] = f"{phase} · Chặng {leg}/{len(drawing['legs'])}"
        # Chỉ xác nhận khi đã thu vé, worker xong và bo về trung tính.
        # Khung phát trước DỪNG không thể mang mã thu hồi mới.
        if idle and not car.ticket:
            stop_id = wire.stopped_id()
            if stop_id:
                packet["stop_id"] = stop_id
        if final_goal is not None and not active and not car.ticket:
            packet["final_goal"] = final_goal
        if car.session is not None and (active or car.ticket):
            if advertised and not seen:
                packet["plan"] = drawing
            sample = car.source.latest()
            if (sample and sample.status == POSE_OK and 0 <= car.io.now()-sample.t <= .25):
                # Khi chưa chạy, giữ hệ tọa độ bản đồ cho thao tác kéo
                # xe đích. Dao động dưới milimét không được hủy thao tác.
                p = sample.pose if active else car.session.scenario.start
                packet["pose"] = [p.x,p.y,p.yaw]
                packet["speed"] = sample.longitudinal_mps
        if fresh and frames[-1] is not last_scan:
            last_scan = frames[-1]
            packet["scan"] = scan_payload(last_scan)
        # Báo cáo đứng yên lấy từ mẫu đã đọc, không poll USB lần hai.
        if idle:
            tel = car.io.latest()
            if tel is not None and tel.imu is not None:
                packet["stationary"] = dict(pid=os.getpid(), boot=car.boot, state=tel.state.name,
                    fw=car.io.hello.firmware_version, fault=tel.fault.name, effort=tel.effort,
                    device_ms=tel.device_time_ms, gyro=tel.imu.gyro_z_rad_s,
                    ax=tel.imu.accel_x_mps2, ay=tel.imu.accel_y_mps2,
                    scans=len(frames), fresh=fresh)
        packet["proof"] = wire.challenge(advertised)
        output.write(encode(packet))
        output.flush()
        # Không cộng cả thời gian ghi khung vào chu kỳ khi worker bận.
        wire.closed.wait(max(.005, .030-(clock()-now)) if job is not None else .030)


def run_service(cfg, host):
    """Giữ thiết bị qua các lần đứt SSH, mỗi kết nối có quyền và đích mới."""
    shutdown = Event()
    # Không lấy khóa nối tiếp từ signal handler. Quyền START mất hiệu
    # lực ngay, vòng ngoài sẽ trả cổng sau khi STOP và DISARM.
    signal.signal(signal.SIGTERM, lambda *_: shutdown.set())
    with listen() as server, devices() as (io, lidar):
        car = PiParking(io, cfg, host)
        with LocalScans(lidar, car.ingest) as scans:
            while not shutdown.is_set() and not scans.stop.is_set() and io.connected:
                io.poll(block=False)
                if io.hello is None or io.hello.boot_id != car.boot or car.locked:
                    raise RuntimeError("Đã mất phiên ESP32 hoặc chưa xác nhận ga 0")
                try:
                    peer, _ = server.accept()
                except TimeoutError:
                    continue
                with peer:
                    wire = PiConsole(shutdown=shutdown)
                    car.after = car.clock()
                    car.ticket = None
                    try:
                        with connect_client(peer, wire) as output:
                            serve(car, scans, wire, output)
                    finally:
                        wire.stop()
                        car.close()
                        car.connection_health = None
                        car.ticket = None
                print("Đã thu hồi phiên điều khiển, chờ người dùng kết nối lại", flush=True)
            if not shutdown.is_set():
                raise RuntimeError(scans.error or "Mất thiết bị USB, không tự mở lại")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--service", action="store_true")
    parser.add_argument("--host", type=ipaddress.IPv4Address)
    args = parser.parse_args()
    count = require_native()
    cfg = load_vehicle_config(CONFIGS_DIR/"vehicle_measured.json")
    if args.check:
        from autopark.application.sensor_monitor import readiness_blockers
        from autopark.lidar.pose_config import load_lidar_pose_config
        issues = [*readiness_blockers(), *load_lidar_pose_config().unmet()]
        if issues:
            raise RuntimeError(" · ".join(issues))
        print(f"Đã nạp {count} mô-đun C/C++ · không mở USB")
        return
    if not args.host:
        parser.error("Thiếu địa chỉ Pi")
    if args.service:
        return run_service(cfg, str(args.host))
    wire = PiConsole()
    wire.listen(sys.stdin.buffer.raw)
    with devices() as (io, lidar):
        car = PiParking(io, cfg, str(args.host))
        with LocalScans(lidar, car.ingest) as scans:
            try:
                serve(car, scans, wire, sys.stdout.buffer)
            finally:
                wire.stop()
                car.close()


if __name__ == "__main__":
    main()
