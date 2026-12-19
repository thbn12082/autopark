"""Cổng giả và C1 tổng hợp. Không mở thiết bị, không ghi kết quả vào thư mục xe thật."""
from time import sleep, monotonic
from types import SimpleNamespace

from autopark.application.pi_parking import PiParking
from autopark.application.session import Session, SessionState
from autopark.transport.protocol import State
from tests.test_fsd_c1_drive import Rig, CFG


def test_local_controller_requires_live_lease_and_confirms_stop(tmp_path, monkeypatch):
    rig = Rig(.5)
    try:
        # Bo giả có đồng hồ riêng. Đưa đúng những mẫu của cảm biến tổng hợp
        # vào luồng thử. Không cho phép mở cổng hay phát lệnh tới thiết bị.
        car = PiParking(rig.io, CFG, "127.0.0.1", root=tmp_path/"trials", clock=rig.clock)
        car.source = rig.source
        car.session = Session(rig.session.scenario, CFG)
        assert car.session.plan_sync().ok
        car.real = SimpleNamespace(sources=("synthetic",))
        car.ticket = "offline"
        car.source.bind_clock(rig.io.now)
        # Hợp đồng nguồn phải từ chối bản mô phỏng ở cổng thật.
        assert not car.ready()
        assert car.idle()
        assert rig.io.transport is rig.port
        car.source.set_feed_kind("live")
        assert car.ready(), (car.source.start_problems(), car.source.latest())
        events = []
        original = car.session.advance
        permit = [True]

        def tick(dt):
            rig.port.advance(5)
            events.append(True)
            if len(events) % 20 == 0:
                rig.scan()
            return original(dt)

        monkeypatch.setattr(car.session, "advance", tick)
        # Sau DISARM, mô phỏng cả khung ga 0 mới hơn ACK.
        service = rig.io.service
        def pump(*args,**kwargs):
            if events and rig.fw.state == State.DISARMED:
                rig.port.advance(5)
            return service(*args,**kwargs)
        monkeypatch.setattr(rig.io,"service",pump)
        car.start("offline",lambda:permit[0])
        assert car.ticket is None
        end=monotonic()+2
        while car.loop.running and len(events)<34 and monotonic()<end:
            car.loop.pulse()
            sleep(.01)
        permit[0]=False
        while car.loop.running and monotonic()<end:
            car.loop.pulse()
            sleep(.01)
        assert not car.loop.running
        car.finish()
        assert car.session.state == SessionState.STOPPED
        assert car.receipt["neutral_confirmed"] and car.receipt["control_host"] == "pi"
        assert car.receipt["commands_sent"]>0
        assert rig.fw.state == State.DISARMED and rig.fw.effort_permille == 0
        assert not car.locked and not car.ready()
        car.close()
        assert len(list(car.root.glob("*.json"))) == 1
        assert not list(car.root.glob("*.partial"))
    finally:
        rig.close()
