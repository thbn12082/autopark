#pragma once
// Bộ ghép trace v2 với điều khiển v1; không có lệnh ga riêng hoặc tự ARM.
#include <cstring>
#include "diagnostic_store.h"
#include "core/motion_trace_protocol.h"
#include "core/vehicle_core.h"

namespace ap::motion_trace {
using diagnostic::begin;
using diagnostic::raw;
using diagnostic::input;
using diagnostic::output;
using diagnostic::guard;
using diagnostic::sample_ms_to_us;
using diagnostic::recorder;
using diagnostic::mux;
static trace::Router router;
static uint32_t capture_sid=0,sequence_sid=0;
static uint16_t last_sequence=0;
static bool has_sequence=false;
static uint32_t page_next=0,page_end=0;
struct Reply {uint32_t sid;uint16_t seq;uint8_t op;trace::Result result;uint8_t phase;uint32_t id,count;};
static Reply replies[4]{};
static size_t reply_head=0,reply_count=0;
static uint8_t tx[trace::kMaxWireSize]{};
static size_t tx_size=0,tx_pos=0;
static bool last_was_core=false;

static bool stopped(const ap::VehicleCore& core) {
  return (core.state()==State::Disarmed || core.state()==State::Fault) &&
         core.speed_ref_mm_s()==0 && core.effort_permille()==0;
}
static bool ready(uint64_t now, uint32_t sid) {
  portENTER_CRITICAL(&mux);
  if(recorder.phase()==diag::Capturing) {
    if(sid!=capture_sid || !sid) {
      const auto start=recorder.header().started_us;
      recorder.abort(now>=start?static_cast<uint32_t>(now-start):0);
    } else if(now>=recorder.header().started_us) {
      recorder.expire(static_cast<uint32_t>(now-recorder.header().started_us));
    }
  }
  const bool result=diagnostic::pwm_ok && sid && sid==capture_sid && recorder.phase()==diag::Capturing;
  portEXIT_CRITICAL(&mux);
  return result;
}
static void request(const trace::Request& req, ap::VehicleCore& core, uint64_t now) {
  // Mỗi ACK chiếm một ô cố định; không ghi đè ACK chưa gửi.
  if(reply_count==4) {
    portENTER_CRITICAL(&mux);recorder.reject_command();portEXIT_CRITICAL(&mux);return;
  }
  trace::Result result=trace::Result::Ok;
  portENTER_CRITICAL(&mux);
  if(!req.session_id || req.session_id!=core.session_id()) result=trace::Result::BadSession;
  else {
    if(sequence_sid!=req.session_id) {sequence_sid=req.session_id;has_sequence=false;}
    const uint16_t delta=static_cast<uint16_t>(req.sequence-last_sequence);
    if(has_sequence && (!delta || delta>=0x8000)) result=trace::Result::BadSequence;
    else {has_sequence=true;last_sequence=req.sequence;}
  }
  if(result==trace::Result::Ok) {
    const auto op=static_cast<trace::Op>(req.op);
    const auto phase=recorder.phase();
    if(req.op<1 || req.op>5 || (op==trace::Op::Start && req.argument!=4000) ||
       (op!=trace::Op::Start && op!=trace::Op::Page && req.argument!=0)) result=trace::Result::BadField;
    else if(page_next<page_end && op!=trace::Op::Status) result=trace::Result::Busy;
    else switch(op) {
      case trace::Op::Start:
        if(core.state()!=State::Disarmed || !stopped(core) || phase!=diag::Idle || !diagnostic::pwm_ok ||
           !diagnostic::initial_output_available(now))
          result=trace::Result::BadState;
        else {
          if(++diagnostic::capture_id==0)++diagnostic::capture_id;
          diag::Header h{diagnostic::capture_id,diagnostic::boot_id,now,4000000,
              diagnostic::um_per_rev,diagnostic::mt_direction,diagnostic::esc_direction,
              static_cast<uint8_t>((diagnostic::pwm_ok?2:0)|diagnostic::capture_flags()),diagnostic::reset_reason};
          if(recorder.start(h) && diagnostic::record_initial_output(now))capture_sid=req.session_id;
          else result=trace::Result::BadState;
        }
        break;
      case trace::Op::Status: break;
      case trace::Op::Page:
        if(!stopped(core) || phase!=diag::Frozen)result=trace::Result::BadState;
        else if(req.argument>=recorder.frame_count())result=trace::Result::BadField;
        else {page_next=req.argument;page_end=page_next+32;
              if(page_end>recorder.frame_count())page_end=static_cast<uint32_t>(recorder.frame_count());}
        break;
      case trace::Op::Clear:
        if(!stopped(core) || phase==diag::Capturing)result=trace::Result::BadState;
        else {recorder.clear();capture_sid=0;}
        break;
      case trace::Op::Abort:
        if(phase!=diag::Capturing)result=trace::Result::BadState;
        else {const auto start=recorder.header().started_us;recorder.abort(now>=start?static_cast<uint32_t>(now-start):0);}
        break;
    }
  }
  if(result!=trace::Result::Ok)recorder.reject_command();
  const auto slot=(reply_head+reply_count)%4;
  replies[slot]={req.session_id,req.sequence,req.op,result,static_cast<uint8_t>(recorder.phase()),
      recorder.header().capture_id,static_cast<uint32_t>(recorder.frame_count())};
  ++reply_count;
  portEXIT_CRITICAL(&mux);
}
static void feed(uint8_t byte, ap::VehicleCore& core, uint32_t now_ms, uint64_t now_us) {
  const auto event=router.feed(byte);
  if(event==trace::FeedResult::Vehicle)core.receive(router.vehicle_frame(),router.vehicle_size(),now_ms);
  else if(event==trace::FeedResult::Diagnostic)request(router.request(),core,now_us);
  else if(event==trace::FeedResult::InvalidDiagnostic) {
    portENTER_CRITICAL(&mux);recorder.reject_command();portEXIT_CRITICAL(&mux);
  }
  // HELLO phiên mới hủy khả năng ghi của phiên cũ trước chu kỳ phát xung kế tiếp.
  ready(now_us,core.session_id());
}
static void receive(ap::VehicleCore& core, uint32_t now_ms) {
  ready(static_cast<uint64_t>(esp_timer_get_time()),core.session_id());
  for(int n=0;n<128 && Serial.available();++n)
    feed(static_cast<uint8_t>(Serial.read()),core,now_ms,static_cast<uint64_t>(esp_timer_get_time()));
}
static bool stage_core(ap::VehicleCore& core) {
  const auto size=core.tx_size();const auto* bytes=core.tx_data();
  size_t n=0;while(n<size && n<sizeof(tx) && bytes[n]!=0)++n;
  if(n==size || n==sizeof(tx))return false;
  ++n;std::memcpy(tx,bytes,n);core.tx_consume(n);tx_size=n;tx_pos=0;last_was_core=true;return true;
}
static bool stage_trace() {
  if(reply_count) {
    const auto r=replies[reply_head];reply_head=(reply_head+1)%4;--reply_count;
    tx_size=trace::encode_ack(r.sid,r.seq,r.op,r.result,r.phase,r.id,r.count,tx,sizeof(tx));
  } else if(page_next<page_end) {
    // PAGE chỉ tồn tại khi Frozen và chặn CLEAR/START cho tới khi trang được đưa vào TX.
    tx_size=recorder.frame_at(page_next++,tx,sizeof(tx));
  } else return false;
  tx_pos=0;last_was_core=false;return tx_size>0;
}
static void flush(ap::VehicleCore& core) {
  // HWCDC cần kiểm kết nối để kích lại IN; không tiến cursor khi host chưa nhận được.
  // Giữ khung đang gửi dở và trang Frozen, không đẩy chúng vào FIFO có thể loại byte cũ.
  if(!Serial)return;
  // Giữ nguyên một khung tới byte 0 cuối: không chen ACK/telemetry vào khung đang gửi dở.
  if(tx_pos==tx_size) {
    tx_pos=tx_size=0;
    if(reply_count)stage_trace();
    else if(last_was_core) {if(!stage_trace())stage_core(core);}
    else {if(!stage_core(core))stage_trace();}
  }
  if(tx_pos<tx_size) {
    const int room=Serial.availableForWrite();
    if(room>0) {
      const size_t remain=tx_size-tx_pos;
      const size_t n=remain<static_cast<size_t>(room)?remain:static_cast<size_t>(room);
      tx_pos+=Serial.write(tx+tx_pos,n);
    }
  }
}
}
