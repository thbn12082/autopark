"""Tích hợp trên cổng giả với FirmwareModel; không truy cập bo hoặc chạy motor thật."""
from dataclasses import replace
from pathlib import Path
import json
import struct

import pytest

from autopark.application.motion_trace import (TraceSession, PreparedTrace, prepare_neutral_trace,
                                               run_single_trace, main)
from autopark.application.motion_bench import ThresholdBenchStep, execute_step
from autopark.transport.protocol import (cobs_decode, frame_from_raw, State, Fault, Request, Action,
                                         FrameParser, HOST_TO_DEVICE)
from autopark.transport.firmware_model import FirmwareModel, FirmwareConfig, FirmwareInputs
from autopark.transport.vehicle_io import SerialVehicleIO, VehicleIOError
from autopark.transport.loopback import ManualClock
from autopark.transport.diagnostic_recorder import _SPECS
from autopark.storage.scenario_store import load_vehicle_config
from tests.test_motion_bench import IO


class Board:
    """Đồng hồ và hai giao thức thật, dữ liệu góc/PWM tổng hợp có nhãn rõ."""
    def __init__(self):
        self.clock=ManualClock();self.rx=bytearray();self.incoming=bytearray();self.closed=False
        self.writes=[];self.phase=0;self.cid=0;self.started_ms=0;self.capture=None;self.frames=[]
        self.reject_start=False;self.wrong_dump_id=False
        self.corrupt_page=False;self.suppress_trace_telemetry=False
        self.inject_bad_v1_on_drive=False;self.bad_v1_injected=False
        self.trace_sid=0;self.trace_sequence=None
        self.fw=FirmwareModel(replace(FirmwareConfig(),fw_minor=7,boot_hold_ms=0,require_trace_recording=True,
            require_speed_feedback=True,close_speed_loop=False,deadzone_comp_permille=0,
            max_effort_permille=120,stall_effort_permille=120,max_steer_mrad=450,
            max_accel_mm_s2=1500,max_decel_mm_s2=1500,stop_decel_mm_s2=1500),now_ms=0,boot_id=777)
        self.fw.step(0,FirmwareInputs(speed_valid=True,steer_valid=True))

    @property
    def in_waiting(self): return len(self.rx)

    def read(self,n):
        out=bytes(self.rx[:min(n,57)]);del self.rx[:len(out)];return out

    def reset_input_buffer(self):self.rx.clear()
    def close(self):self.closed=True

    def sleep(self,seconds):
        count=max(1,round(seconds*1000))
        for _ in range(count):
            self.clock.advance_ms(1);now=self.clock.t_ms
            if self.phase==1 and now-self.started_ms>=4000:
                self.phase=2;self._freeze()
            if now%10==0:
                self.fw.step(now,FirmwareInputs(speed_valid=True,steer_valid=True,trace_recording_ready=self.phase==1))
                outgoing=self.fw.take_tx()
                if not (self.suppress_trace_telemetry and self.phase==1):self.rx.extend(outgoing)
                if self.inject_bad_v1_on_drive and self.fw.effort_permille and not self.bad_v1_injected:
                    self.rx.extend(b'\x01\x01\0');self.bad_v1_injected=True
            if self.phase==1:
                t=(now-self.started_ms)*1000
                self.capture['raw'].append(dict(t_us=t,sample_us=t-4500,mean_raw=1000,hi=15,lo=160,
                    read_errors=0,glitches=0,timing_errors=0,flags=3))
                if now%10==0:
                    self.capture['control'].append(dict(t_us=t,sample_us=t-5000,received_us=t,counts=1234,
                        speed_mm_s=0,errors=0,mean_raw=1000,pwm_requested_us=1500+self.fw.effort_permille//2,
                        effort_permille=self.fw.effort_permille,state=int(self.fw.state),flags=3))
                if now%20==0:
                    width=1500+self.fw.effort_permille//2
                    if t+width<4000000:
                        self.capture['edges'] += [dict(t_us=t,level=1),dict(t_us=t+width,level=0)]

    def _freeze(self):
        c=self.capture
        c['end']=dict(ended_us=4000000,raw_count=len(c['raw']),control_count=len(c['control']),
            edge_count=len(c['edges']),guard_count=0,raw_dropped=0,control_dropped=0,
            edge_dropped=0,guard_dropped=0,reason=1,rejected_commands=0)
        records=[(0xA0,c['header'])]+[(0xA1,r) for r in c['raw']]+[(0xA2,r) for r in c['control']]+[(0xA3,r) for r in c['edges']]+[(0xA5,c['end'])]
        self.frames=[]
        for seq,(kind,row) in enumerate(records):
            layout,names=_SPECS[kind]
            cid=self.cid+1 if self.wrong_dump_id else self.cid
            self.frames.append(frame_from_raw(struct.pack('<BBIH',2,kind,cid,seq)+layout.pack(*(row[k] for k in names))))

    def write(self,data):
        assert not self.closed
        self.writes.append(bytes(data));self.incoming.extend(data)
        while 0 in self.incoming:
            index=self.incoming.index(0);wire=bytes(self.incoming[:index+1]);del self.incoming[:index+1]
            raw=cobs_decode(wire[:-1])
            if raw[0]==1:
                self.fw.receive(wire,self.clock.t_ms);self.rx.extend(self.fw.take_tx());continue
            version,kind,sid,seq,op,arg=struct.unpack('<BBIHBI',raw[:-2]);assert (version,kind)==(2,0xB0)
            result=0;page=[]
            if sid!=self.fw.session_id:result=2
            elif sid==self.trace_sid and self.trace_sequence is not None and not 0<(seq-self.trace_sequence)&65535<32768:
                result=3
            elif op==1:
                if self.reject_start or self.phase!=0 or self.fw.state!=State.DISARMED:result=1
                else:
                    assert arg==4000;self.cid+=1;self.phase=1;self.started_ms=self.clock.t_ms
                    self.capture={'capture_id':self.cid,'header':dict(boot_id=self.fw.boot_id,started_us=self.started_ms*1000,
                        duration_us=4000000,um_per_rev=220980,mt_direction=1,esc_direction=1,flags=2,reset_reason=1),
                        'raw':[],'control':[],'edges':[],'guards':[],'end':{}}
            elif op==3:
                if self.phase!=2 or self.fw.state not in (State.DISARMED,State.FAULT):result=1
                else:
                    page=self.frames[arg:arg+32]
                    if self.corrupt_page and page:
                        damaged=bytearray(cobs_decode(page[0][:-1]));damaged[-1]^=1
                        from autopark.transport.protocol import cobs_encode
                        page[0]=cobs_encode(bytes(damaged))+b'\0'
            elif op==4:
                assert self.phase==2;self.phase=0;self.frames=[]
            elif op!=2:raise AssertionError('Không tự dùng ABORT hoặc lệnh khác')
            if result not in (2,3):self.trace_sid=sid;self.trace_sequence=seq
            ack=struct.pack('<BBIHBBBBII',2,0xB1,sid,seq,op,result,self.phase,0,self.cid,len(self.frames) if self.phase==2 else 0)
            self.rx.extend(frame_from_raw(ack))
            for frame in page:self.rx.extend(frame)
        return len(data)


def link():
    board=Board();io=SerialVehicleIO(board,clock=board.clock,telemetry_period_ms=20)
    return board,io


def control_requests(board):
    parser=FrameParser(accept_types=HOST_TO_DEVICE)
    result=[]
    for chunk in board.writes:
        for msg in parser.feed(chunk):
            if isinstance(msg,Request):result.append(msg.action)
    return result


def test_full_prepare_then_one_step_uses_same_port_and_preserves_no_motion(tmp_path):
    board,io=link()
    proof=prepare_neutral_trace(io,tmp_path/'neutral',esc_off_confirmed=True,sleep=board.sleep)
    assert not board.closed and Action.ARM not in control_requests(board)
    cfg=load_vehicle_config(Path('configs/vehicle_measured.json'))
    result=run_single_trace(proof,cfg,tmp_path/'motion',esc_on_confirmed=True,wheels_raised_confirmed=True,
        operator_present_confirmed=True,physical_observer_ready=True,sleep=board.sleep)
    assert board.closed and proof.used and control_requests(board).count(Action.ARM)==1
    assert result['pulse_complete'] and result['stopped_confirmed']
    assert not result['ok'] and not result['physical_motion_verified']  # Bánh giả giữ 0.
    assert result['trace']['capture_complete'] and result['trace']['data_quality_ok']
    assert result['trace']['pwm_exercised'] and result['trace']['pwm_match_status']=='pass'
    assert (tmp_path/'motion/capture.bin').exists()
    assert board.fw.state==State.DISARMED and board.fw.effort_permille==0


def test_default_arm_permission_does_not_allow_trace_profile():
    board,io=link();hello=io.connect()
    assert hello.trace_bench and hello.bench_only and hello.speed_source=='mt6701'
    count=len(board.writes)
    for kwargs in ({},{'allow_threshold_bench':True},{'allow_trace_bench':1}):
        with pytest.raises(VehicleIOError):io.arm(**kwargs)
    assert len(board.writes)==count
    with pytest.raises(VehicleIOError):io.arm(allow_trace_bench=True)  # Core chưa có recording_ready.
    io.close()


@pytest.mark.parametrize('expected',[1,-1])
def test_preflight_requires_explicit_mount_direction(tmp_path,expected):
    """Đọc được capture âm không tự cho phép dùng cấu hình chiều khác."""
    board,io=link();freeze=board._freeze
    def negative_header():
        board.capture['header']['mt_direction']=-1
        freeze()
    board._freeze=negative_header
    if expected==-1:
        proof=prepare_neutral_trace(io,tmp_path/'neutral',esc_off_confirmed=True,
                                    sleep=board.sleep,expected_mt_direction=-1)
        assert proof.mt_direction==-1 and not board.closed
        io.close()
    else:
        with pytest.raises(ValueError,match='khác cấu hình'):
            prepare_neutral_trace(io,tmp_path/'neutral',esc_off_confirmed=True,sleep=board.sleep)
        assert board.closed and board.phase==2
    assert Action.ARM not in control_requests(board)
    assert (tmp_path/'neutral/capture.bin').exists()


def test_start_refused_never_arms_and_preserves_session_failure(tmp_path):
    board,io=link();board.reject_start=True
    with pytest.raises(ValueError):prepare_neutral_trace(io,tmp_path/'neutral',esc_off_confirmed=True,sleep=board.sleep)
    assert board.closed and Action.ARM not in control_requests(board)


def test_cold_reset_after_preflight_never_arms(tmp_path):
    board,io=link();proof=prepare_neutral_trace(io,tmp_path/'neutral',esc_off_confirmed=True,sleep=board.sleep)
    board.fw.boot_id+=1
    cfg=load_vehicle_config(Path('configs/vehicle_measured.json'))
    result=run_single_trace(proof,cfg,tmp_path/'motion',esc_on_confirmed=True,wheels_raised_confirmed=True,
        operator_present_confirmed=True,physical_observer_ready=True,sleep=board.sleep)
    assert not result['arm_attempted'] and not result['ok'] and 'reset' in result['error']
    assert Action.ARM not in control_requests(board)


def test_pending_flags_do_not_send_anything_or_create_live_session(tmp_path):
    board,io=link();proof=PreparedTrace(io,io.transport,777)
    with pytest.raises(ValueError):run_single_trace(proof,object(),tmp_path/'motion')
    assert not board.writes and not proof.used
    with pytest.raises(ValueError):prepare_neutral_trace(io,tmp_path/'neutral')
    assert not board.writes


def test_explicit_threshold_level_keeps_firmware_cap_and_stop(tmp_path):
    """Mức 60 được chọn rõ: xung tối đa 1560, cùng giới hạn dừng và bộ ghi."""
    board,io=link()
    proof=prepare_neutral_trace(io,tmp_path/'neutral',esc_off_confirmed=True,sleep=board.sleep)
    cfg=load_vehicle_config(Path('configs/vehicle_measured.json'))
    result=run_single_trace(proof,cfg,tmp_path/'motion',esc_on_confirmed=True,wheels_raised_confirmed=True,
        operator_present_confirmed=True,physical_observer_ready=True,speed_mps=.06,sleep=board.sleep)
    assert result['pulse_complete'] and result['stopped_confirmed']
    assert max(r['pwm_requested_us'] for r in board.capture['control'])==1560
    assert max(abs(r['effort_permille']) for r in board.capture['control'])<=120
    assert result['plan']['speed_abort_mps']==.15 and result['plan']['validity_s']==.15
    assert result['trace']['capture_complete'] and result['trace']['data_quality_ok']
    assert control_requests(board).count(Action.ARM)==1 and board.closed


@pytest.mark.parametrize('speed',[.0601,-.0601,True,float('nan')])
def test_level_above_threshold_cap_rejected_before_io(tmp_path,speed):
    board,io=link();proof=PreparedTrace(io,io.transport,777)
    with pytest.raises(ValueError):
        run_single_trace(proof,object(),tmp_path/'motion',esc_on_confirmed=True,wheels_raised_confirmed=True,
            operator_present_confirmed=True,physical_observer_ready=True,speed_mps=speed)
    assert not board.writes and not proof.used


def test_model_trace_loss_is_latched_and_no_auto_rearm():
    board,io=link();io.connect();board.phase=1
    board.fw.step(10,FirmwareInputs(speed_valid=True,trace_recording_ready=True));board.clock.advance_ms(10)
    io.arm(allow_trace_bench=True);io.send(.045,0)
    board.fw.step(20,FirmwareInputs(speed_valid=True,trace_recording_ready=False))
    assert board.fw.fault==Fault.TRACE_RECORDER_LOST and board.fw.effort_permille==0
    board.fw.step(30,FirmwareInputs(speed_valid=True,trace_recording_ready=True))
    assert board.fw.state==State.FAULT
    io.close()


def test_cli_plan_opens_nothing(monkeypatch,capsys):
    monkeypatch.setattr(SerialVehicleIO,'open',lambda *a,**k:pytest.fail('Không được mở cổng'))
    main();plan=json.loads(capsys.readouterr().out)
    assert not plan['opens_connection'] and not plan['automatic_retry'] and not plan['sweep']


def test_slow_capture_analysis_keeps_io_on_session_thread(tmp_path,monkeypatch):
    """Giải mã chậm vẫn nhận mẫu mới; chỉ tác vụ thuần chạy ngoài luồng USB."""
    import threading
    import time
    import autopark.application.motion_trace as module
    owner=threading.get_ident()
    threads=[]
    analyze=module.analyze_motion_trace
    def slow(capture):
        threads.append(threading.get_ident())
        time.sleep(.36)
        return analyze(capture)
    monkeypatch.setattr(module,'analyze_motion_trace',slow)
    board,io=link()
    poll=io.poll
    def checked_poll(*a,**kw):
        assert threading.get_ident()==owner
        return poll(*a,**kw)
    monkeypatch.setattr(io,'poll',checked_poll)
    proof=prepare_neutral_trace(io,tmp_path/'neutral',esc_off_confirmed=True,sleep=board.sleep)
    assert threads and all(t!=owner for t in threads)
    assert proof.io is io and not board.closed and not io.rearm_required
    assert io.telemetry_fresh() and Action.ARM not in control_requests(board)
    assert not any(TraceSession._link_counters(io).values())
    io.close()


def test_analysis_failure_keeps_dump_and_does_not_clear(tmp_path,monkeypatch):
    """Lỗi xử lý trong luồng nền không biến lượt hỏng thành lượt đạt."""
    import autopark.application.motion_trace as module
    def failed(_):raise ValueError('loi phan tich gia lap')
    monkeypatch.setattr(module,'analyze_motion_trace',failed)
    board,io=link()
    with pytest.raises(ValueError,match='loi phan tich'):
        prepare_neutral_trace(io,tmp_path/'neutral',esc_off_confirmed=True,sleep=board.sleep)
    assert board.closed and board.phase==2 and Action.ARM not in control_requests(board)
    assert (tmp_path/'neutral/capture.bin').stat().st_size>100000


def test_missing_fresh_telemetry_after_start_never_arms(tmp_path):
    board,io=link();board.suppress_trace_telemetry=True
    with pytest.raises(ValueError):
        prepare_neutral_trace(io,tmp_path/'neutral',esc_off_confirmed=True,sleep=board.sleep)
    assert Action.ARM not in control_requests(board) and board.closed
    assert (tmp_path/'neutral/received.bin').stat().st_size>0
    assert json.loads((tmp_path/'neutral/session.json').read_text())['report']['error']


@pytest.mark.parametrize('corruption',['wrong_dump_id','corrupt_page'])
def test_failed_dump_keeps_original_wire_and_does_not_clear(tmp_path,corruption):
    board,io=link();setattr(board,corruption,True)
    with pytest.raises((ValueError,TimeoutError)):
        prepare_neutral_trace(io,tmp_path/'neutral',esc_off_confirmed=True,sleep=board.sleep)
    assert board.closed and board.phase==2 and Action.ARM not in control_requests(board)
    raw=(tmp_path/'neutral/received.bin').read_bytes()
    assert len(raw)>1000 and b'\0' in raw
    assert (tmp_path/'neutral/capture.bin').exists()  # Tệp dở vẫn được giữ.
    summary=json.loads((tmp_path/'neutral/session.json').read_text())
    assert summary['report']['neutral_preflight_ok'] is False
    if corruption=='corrupt_page':assert summary['diagnostic_errors_final']>0


def test_moving_during_neutral_capture_does_not_prepare_motor(tmp_path):
    from tests.test_motion_trace_evaluation import capture
    board,io=link();freeze=board._freeze
    def moving_capture():
        original=board.capture
        board.capture=capture(pulse=False,step=20)
        board.capture['header']=original['header']
        freeze()
    board._freeze=moving_capture
    with pytest.raises(ValueError,match='trung tính chưa đạt'):
        prepare_neutral_trace(io,tmp_path/'neutral',esc_off_confirmed=True,sleep=board.sleep)
    result=json.loads((tmp_path/'neutral/analysis.json').read_text())
    assert result['data_quality_ok'] and not result['neutral_preflight_ok']
    assert board.phase==2 and board.closed and Action.ARM not in control_requests(board)


def test_link_error_stops_then_still_exports_failed_trial_evidence(tmp_path):
    board,io=link()
    proof=prepare_neutral_trace(io,tmp_path/'neutral',esc_off_confirmed=True,sleep=board.sleep)
    board.inject_bad_v1_on_drive=True
    cfg=load_vehicle_config(Path('configs/vehicle_measured.json'))
    result=run_single_trace(proof,cfg,tmp_path/'motion',esc_on_confirmed=True,wheels_raised_confirmed=True,
        operator_present_confirmed=True,physical_observer_ready=True,sleep=board.sleep)
    assert board.bad_v1_injected and board.closed and control_requests(board).count(Action.ARM)==1
    assert not result['ok'] and not result['pulse_complete']
    assert 'trace' in result, result
    assert result['trace']['capture_complete'] and not result['trace']['data_quality_ok']
    assert 'control_link_errors' in result['trace']['quality_failures']
    assert (tmp_path/'motion/capture.bin').stat().st_size>100000
    assert b'\x01\x01\0' in (tmp_path/'motion/received.bin').read_bytes()
    assert board.fw.state==State.DISARMED and board.fw.effort_permille==0
