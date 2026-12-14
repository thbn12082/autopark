"""Chuẩn bị/thu một lượt trace trên cùng USB; CLI chỉ in kế hoạch, không mở thiết bị."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
import struct
import time

from autopark.transport.protocol import State, cobs_decode
from autopark.transport.vehicle_io import TRACE_BENCH_FIRMWARE_VERSION, GROUND_TRIAL_FIRMWARE_VERSION, DISTANCE_TRIAL_FIRMWARE_VERSION
from autopark.transport.motion_trace import TraceTransport, encode_request, decode_ack
from autopark.transport.diagnostic_recorder import decode_capture
from autopark.evaluation.motion_trace import analyze_motion_trace
from autopark.application.motion_bench import ThresholdBenchStep, execute_step


class TraceSession:
    """Sở hữu yêu cầu trace và tệp; VehicleIO vẫn sở hữu vòng điều khiển và đóng cổng."""
    def __init__(self, io, destination, *, expected_boot_id=None, sleep=time.sleep, hold_neutral_s=0.,
                 expected_mt_direction=1, expected_firmware=TRACE_BENCH_FIRMWARE_VERSION):
        if expected_firmware not in (TRACE_BENCH_FIRMWARE_VERSION, GROUND_TRIAL_FIRMWARE_VERSION, DISTANCE_TRIAL_FIRMWARE_VERSION):
            raise ValueError('Phiên bản không hỗ trợ bộ ghi trace')
        self.expected_firmware = expected_firmware
        if type(expected_mt_direction) is not int or expected_mt_direction not in (-1, 1):
            raise ValueError('Chiều MT6701 phải được chọn rõ là +1 hoặc -1')
        self.expected_mt_direction=expected_mt_direction
        self.io, self.sleep = io, sleep
        self.directory = Path(destination)
        self.directory.mkdir(parents=True, exist_ok=False)
        if not isinstance(io.transport, TraceTransport):
            io.transport = TraceTransport(io.transport, owns_source=True)
        self.transport = io.transport
        if self.transport.record_received is not None:
            raise ValueError('Đường trace đang có chủ ghi khác; không thay thế phiên đang chạy')
        self._wire = (self.directory/'received.bin').open('xb')
        self._record_received = self._save_received
        self.transport.record_received = self._record_received
        self.expected_boot_id = expected_boot_id
        self.hold_neutral_s = hold_neutral_s
        self.sequence = 0
        self.capture_id = None
        self.started = False
        self.frames = []
        self.acks = []
        self.last_report = None
        self.error_baseline = self.transport.diagnostic_errors
        self.commands = []
        self.link_baseline = None
        self.exporting = False

    def _save_received(self, chunk):
        # Giữ cả CRC lỗi/khung dở trước demux, kể cả khi không xuất được capture.
        self._wire.write(chunk)
        self._wire.flush()

    def inspect_capture(self, operation, value):
        """Phân tích dữ liệu đã chụp; luồng sở hữu phiên vẫn đọc USB và gửi PING.

        Tác vụ nền chỉ nhận bytes/dict, không nhận IO. Không tăng hạn telemetry
        để bù thời gian giải mã trên Pi; lỗi đường truyền vẫn được giữ nguyên.
        """
        with ThreadPoolExecutor(max_workers=1) as pool:
            job = pool.submit(operation, value)
            while not job.done():
                self._pump()
                wait((job,), timeout=.005)
                if not job.done():
                    self.sleep(.005)
            self._pump()
            return job.result()

    def finish(self, report=None):
        """Chỉ đóng tệp do phiên sở hữu; không gửi CLEAR hoặc mở lại thiết bị."""
        if self.transport.record_received is self._record_received:
            self.transport.record_received = None
        self._wire.close()
        summary = dict(capture_started=self.started, capture_id=self.capture_id,
                       diagnostic_errors_initial=self.error_baseline,
                       diagnostic_errors_final=self.transport.diagnostic_errors,
                       link_counters=self._link_counters(self.io), report=report)
        (self.directory/'session.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')

    @staticmethod
    def _link_counters(io):
        return dict(parser_errors=io.parser.stats.errors,
                    missing_messages=io.stats.device_messages_missed,
                    bad_values=io.stats.bad_values,link_errors=io.stats.link_errors,
                    dropped_telemetry=io.stats.telemetry_unpolled_dropped)

    def check_health(self, io):
        if io.transport is not self.transport:
            raise ValueError('Đường trace đã bị thay thế; không tiếp tục phiên')
        # Sau STOP vẫn cho đọc bằng chứng của lượt hỏng. ACK/trang/neutral luôn
        # được kiểm; bộ đếm lỗi giữ nguyên và buộc báo cáo không đạt.
        if self.exporting:
            return
        if self.transport.diagnostic_errors != self.error_baseline:
            raise ValueError('Mất hoặc hỏng đường trace; không tiếp tục thử')
        if self.link_baseline is not None and self._link_counters(io)!=self.link_baseline:
            raise ValueError('Giao tiếp điều khiển có lỗi hoặc mất gói mới; dừng lượt trace')

    def _pump(self):
        io = self.io
        if io.now()-io.last_tx_time >= .1:
            io.ping()
        for frame in io.poll(block=False):
            with (self.directory/'side_telemetry.jsonl').open('a',encoding='utf-8') as log:
                log.write(json.dumps(asdict(frame),ensure_ascii=False)+'\n')
        self.check_health(io)
        for wire in self.transport.take_diagnostics():
            raw = cobs_decode(wire[:-1])
            if raw[1] == 0xB1:
                self.acks.append(decode_ack(wire))
            elif 0xA0 <= raw[1] <= 0xA5:
                self.frames.append(wire)
            else:
                raise ValueError('Loại khung trace không được chờ')
        if len(self.acks)>4 or len(self.frames)>32:
            raise ValueError('Trace gửi quá số khung của một yêu cầu')

    def _request(self, op, argument=0, timeout_s=.8):
        io = self.io
        seq = self.sequence
        self.sequence = (seq+1)&65535
        wire = encode_request(io.session_id,seq,op,argument)
        self.commands.append(dict(sequence=seq,op=op,argument=argument,session_id=io.session_id))
        (self.directory/'requests.json').write_text(json.dumps(self.commands,indent=2),encoding='utf-8')
        end = io.now()+timeout_s
        offset = 0
        while offset<len(wire):
            if io.now()>=end:raise TimeoutError('Không gửi hết yêu cầu trace')
            n=self.transport.write(wire[offset:])
            if type(n) is not int or not 0<=n<=len(wire)-offset:raise ValueError('Số byte ghi không hợp lệ')
            offset+=n
            if not n:self.sleep(.002)
        while io.now()<end:
            self._pump()
            if self.acks:
                ack=self.acks.pop(0)
                if (ack['session_id'],ack['sequence'],ack['op'])!=(io.session_id,seq,op):
                    raise ValueError('ACK trace sai phiên/số thứ tự/thao tác')
                if ack['result']!=0:raise ValueError(f"Trace từ chối yêu cầu: {ack}")
                return ack
            self.sleep(.002)
        raise TimeoutError('Thiếu ACK trace; không tự gửi lại')

    def _stopped(self):
        frame=self.io.latest()
        return bool(frame and frame.stamp.valid and 0<=self.io.now()-frame.stamp.t<=.25 and
                    frame.state in (State.DISARMED,State.FAULT) and frame.effort==0 and frame.speed_ref_mps==0)

    def before_arm(self, io):
        if io is not self.io or io.hello is None or io.hello.firmware_version!=self.expected_firmware:
            raise ValueError('Phiên ghi không khớp firmware trace đã chọn')
        if self.expected_boot_id is not None and io.hello.boot_id!=self.expected_boot_id:
            raise ValueError('Bo đã reset sau chuẩn bị; không ARM')
        if not self._stopped():raise ValueError('Chưa có mẫu trung tính mới trước khi bắt đầu trace')
        self.link_baseline=self._link_counters(io)
        if self.hold_neutral_s:
            begin=io.now();first=io.latest().device_time_ms;deadline=begin+self.hold_neutral_s+1
            while io.now()<deadline:
                self._pump();f=io.latest()
                if not self._stopped() or f.state!=State.DISARMED or f.speed_mps is None or abs(f.speed_mps)>.005:
                    raise ValueError('Mất điều kiện đứng yên trong lúc chờ ESC khởi động; không ARM')
                span=(f.device_time_ms-first)&0xFFFFFFFF
                if io.now()-begin>=self.hold_neutral_s and round(self.hold_neutral_s*1000)<=span<0x80000000:break
                self.sleep(.01)
            else:raise ValueError('Chưa đủ dữ liệu trung tính sau xác nhận bật ESC')
        status=self._request(2)
        if status['phase']!=0:raise ValueError('Recorder còn capture cũ; không tự xóa')
        ack=self._request(1,4000)
        if ack['phase']!=1 or not ack['capture_id']:raise ValueError('Recorder không xác nhận đang thu')
        self.capture_id=ack['capture_id'];self.started=True
        # Bảo đảm core đã nhận ngõ vào recording_ready ở nhịp mới, không ARM cùng nhịp START.
        previous=io.latest().device_time_ms
        deadline=io.now()+.2
        not_before=io.now()+.025
        while io.now()<deadline:
            self._pump()
            f=io.latest()
            if io.now()>=not_before and self._stopped() and 0<((f.device_time_ms-previous)&0xFFFFFFFF)<0x80000000:
                return
            self.sleep(.005)
        raise ValueError('Thiếu telemetry mới sau khi bắt đầu ghi; không ARM')

    def after_stop(self, io, report):
        if not self.started:return {'capture_started':False,'capture_complete':False,'data_quality_ok':False}
        self.exporting = True
        previous=io.latest().device_time_ms if io.latest() is not None else None
        deadline=io.now()+.5
        while io.now()<deadline:
            self._pump()
            latest=io.latest()
            fresh=latest is not None and (previous is None or 0<((latest.device_time_ms-previous)&0xFFFFFFFF)<0x80000000)
            if fresh and self._stopped():break
            self.sleep(.01)
        else:raise ValueError('Chưa xác nhận output trung tính bằng mẫu mới; không xin PAGE')
        deadline=io.now()+5
        while io.now()<deadline:
            ack=self._request(2)
            if ack['capture_id']!=self.capture_id:raise ValueError('Capture ID đổi trong khi chờ Frozen')
            if ack['phase']==2:break
            if ack['phase']!=1:raise ValueError('Bộ ghi mất capture')
            self.sleep(.02)
        else:raise TimeoutError('Bộ ghi không Frozen đúng hạn')
        count=ack['frame_count']
        if not 2<=count<=5290:raise ValueError('Số khung dump ngoài giới hạn')
        destination=self.directory/'capture.bin'
        with destination.open('xb') as file:
            for offset in range(0,count,32):
                self._pump()
                if not self._stopped():raise ValueError('Output không còn trung tính trong lúc lấy trace')
                if self.frames:raise ValueError('Có khung trace ngoài trang được yêu cầu')
                page=self._request(3,offset)
                if (page['phase'],page['capture_id'],page['frame_count'])!=(2,self.capture_id,count):
                    raise ValueError('Siêu dữ liệu trang bị thay đổi')
                needed=min(32,count-offset);end=io.now()+2
                while len(self.frames)<needed and io.now()<end:
                    self._pump();self.sleep(.002)
                if len(self.frames)!=needed:raise TimeoutError('Trang trace thiếu/thừa khung; giữ tệp dở')
                for index,wire in enumerate(self.frames):
                    raw=cobs_decode(wire[:-1]);_,kind,cid,seq=struct.unpack_from('<BBIH',raw)
                    if cid!=self.capture_id or seq!=offset+index or not 0xA0<=kind<=0xA5:
                        raise ValueError('Khung trace sai vị trí hoặc capture ID')
                    file.write(wire)
                file.flush();self.frames.clear()
        capture=self.inspect_capture(decode_capture,destination.read_bytes())
        if capture['header']['boot_id']!=io.hello.boot_id:raise ValueError('Dump sai boot ID')
        if capture['header']['mt_direction']!=self.expected_mt_direction:
            raise ValueError('Chiều MT6701 trên bo khác cấu hình được chọn; giữ capture để kiểm')
        self.last_report=self.inspect_capture(analyze_motion_trace,capture)
        self.last_report['trace_transport_errors']={'initial':self.error_baseline,'final':self.transport.diagnostic_errors}
        self.last_report['control_link_counters']={'initial':self.link_baseline,'final':self._link_counters(io)}
        if self.transport.diagnostic_errors!=self.error_baseline:
            self.last_report['quality_failures'].append('trace_transport_errors')
        if self.link_baseline is not None and self._link_counters(io)!=self.link_baseline:
            self.last_report['quality_failures'].append('control_link_errors')
        self.last_report['data_quality_ok']=not self.last_report['quality_failures']
        (self.directory/'analysis.json').write_text(json.dumps(self.last_report,ensure_ascii=False,indent=2),encoding='utf-8')
        return self.last_report


@dataclass
class PreparedTrace:
    """Giữ đúng đối tượng IO và cùng boot qua bước người vận hành bật ESC."""
    io: object
    transport: object
    boot_id: int
    used: bool=False
    mt_direction: int=1
    firmware_version: str=TRACE_BENCH_FIRMWARE_VERSION
    trace_sequence: int=0


def prepare_neutral_trace(io, destination, *, esc_off_confirmed=False, sleep=time.sleep,
                          expected_mt_direction=1, expected_firmware=TRACE_BENCH_FIRMWARE_VERSION):
    """Chỉ HELLO/PING/trace, không ARM; giữ cổng mở để bật nguồn sau khi kiểm đạt."""
    if esc_off_confirmed is not True:raise ValueError('Cần xác nhận ESC tắt để chuẩn bị cùng phiên USB')
    session=TraceSession(io,destination,sleep=sleep,expected_mt_direction=expected_mt_direction,
                         expected_firmware=expected_firmware)
    outcome = None
    try:
        hello=io.connect(timeout_s=3.)
        if hello.firmware_version!=expected_firmware:raise ValueError('Firmware không khớp phiên chuẩn bị trace')
        end=io.now()+5;first=None;last=None
        while io.now()<end:
            session._pump();f=io.latest()
            valid=session._stopped() and f.state==State.DISARMED and f.speed_mps is not None and abs(f.speed_mps)<=.005
            if valid:
                if first is None:first=f.device_time_ms
                last=f.device_time_ms
                if ((last-first)&0xFFFFFFFF)>=3000:break
            else:first=None
            sleep(.01)
        else:raise ValueError('Chưa có 3 s dữ liệu trung tính mới')
        session.before_arm(io)  # Chỉ bắt đầu ghi; hàm này không gửi ARM.
        result=session.after_stop(io,{'arm_attempted':False})
        capture=session.inspect_capture(decode_capture,(session.directory/'capture.bin').read_bytes())
        result['neutral_preflight_ok'] = bool(result['capture_complete'] and result['data_quality_ok']
            and not result['pwm_exercised'] and capture['control'] and all(
                row['state']==State.DISARMED and row['effort_permille']==0 and
                row['pwm_requested_us']==1500 and abs(row['speed_mm_s'])<=5
                for row in capture['control']))
        (session.directory/'analysis.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        if not result['neutral_preflight_ok']:
            raise ValueError('Trace trung tính chưa đạt; không chuẩn bị chạy motor')
        session.exporting=False
        session._pump()
        session.check_health(io)
        if not session._stopped() or io.rearm_required or not io.connected:
            raise ValueError('Mất phiên trung tính sau phân tích; không chuẩn bị chạy motor')
        session._request(4)  # Chỉ xóa sau khi đã lưu và kiểm capture của chính phiên này.
        session.check_health(io)
        outcome={'neutral_preflight_ok':True,'boot_id':hello.boot_id}
        return PreparedTrace(io,io.transport,hello.boot_id,mt_direction=expected_mt_direction,
                             firmware_version=expected_firmware,trace_sequence=session.sequence)
    except BaseException as exc:
        outcome={'error':str(exc) or type(exc).__name__,'neutral_preflight_ok':False}
        io.close();raise
    finally:
        session.finish(outcome)


def run_single_trace(prepared, cfg, destination, *, esc_on_confirmed=False, wheels_raised_confirmed=False,
                     operator_present_confirmed=False, physical_observer_ready=False,
                     speed_mps=.045, duration_s=.3, sleep=time.sleep):
    """Một nhịp hữu hạn qua motion_bench; không mở cổng, tăng mức hoặc tự đổi chiều."""
    if not all(v is True for v in (esc_on_confirmed,wheels_raised_confirmed,operator_present_confirmed,physical_observer_ready)):
        raise ValueError('Cần ESC bật, bánh kê, người ở cạnh và sẵn sàng quan sát bánh')
    if not isinstance(prepared,PreparedTrace) or prepared.used or prepared.io.transport is not prepared.transport:
        raise ValueError('Phiên chuẩn bị không còn nguyên; không mở lại USB hoặc tự thử lại')
    # Người vận hành chọn một mức; trần này khớp ThresholdBenchStep và
    # effort 120 phần nghìn của firmware. Không có quét hoặc tự tăng mức.
    if isinstance(speed_mps,bool) or not math.isfinite(speed_mps) or not 0<abs(speed_mps)<=.06:
        raise ValueError('Chỉ một mức trong ±60 mm/s, không vượt trần profile thử')
    step=ThresholdBenchStep(speed_mps=speed_mps,duration_s=duration_s)
    io=prepared.io
    session=TraceSession(io,destination,expected_boot_id=prepared.boot_id,sleep=sleep,hold_neutral_s=3.5,
                         expected_mt_direction=prepared.mt_direction)
    prepared.used=True
    result=None
    try:
        with (session.directory/'events.jsonl').open('x',encoding='utf-8') as events:
            def record(row):
                events.write(json.dumps(row,ensure_ascii=False,allow_nan=False)+'\n');events.flush()
            result=execute_step(io,cfg,step,require_threshold=True,observe_after_stop_s=3.,
                                sleep=sleep,record=record,trace_session=session)
    finally:
        try:
            if result is None:io.close()
        finally:
            session.finish(result)
    result['physical_motion_verified']=False
    (session.directory/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    return result


def main():
    print(json.dumps({'mode':'offline_plan','opens_connection':False,'required_firmware':'1.7',
        'preflight':'ESC OFF, same open USB, 3s neutral then 4s capture verified',
        'motor_step':{'neutral_after_power_on_s':3.5,'duration_s':.3,'max_requested_pwm_offset_us':60,'effort_cap_permille':120,
                      'speed_abort_mps':.15,'validity_ms':150,'post_stop_s':3},
        'automatic_retry':False,'sweep':False,'live_requires_fresh_operator_confirmation':True},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
