#pragma once
// Adapter ASCII chỉ dùng trong profile chẩn đoán trung tính.
#include "diagnostic_store.h"
#include "core/diagnostic_command.h"
namespace ap::diagnostic {
static diag::CommandParser parser;
static bool dumping=false;
static uint8_t tx[192];
static size_t tx_size=0,tx_offset=0,frame_index=0;
static void text_reply(const char* kind, diag::Phase phase, uint32_t id) {
  const char* name=phase==diag::Idle?"IDLE":phase==diag::Capturing?"CAPTURING":"FROZEN";
  const int n=snprintf(reinterpret_cast<char*>(tx),sizeof(tx),
      "APDIAG1 %s neutral_only=1 max_ms=4000 phase=%s capture=%lu pwm_setup_ok=%u\n",
      kind,name,static_cast<unsigned long>(id),pwm_ok?1:0);
  tx_size=n>0 && static_cast<size_t>(n)<sizeof(tx)?static_cast<size_t>(n):0; tx_offset=0;
}
static void receive() {
  uint64_t now=static_cast<uint64_t>(esp_timer_get_time());
  portENTER_CRITICAL(&mux);
  if(capturing_at(now)) recorder.expire(static_cast<uint32_t>(now-recorder.header().started_us));
  portEXIT_CRITICAL(&mux);
  // Không trộn đáp lời vào dump đang xuất; phần đọc giới hạn mỗi vòng.
  if(dumping || tx_offset<tx_size) return;
  for(int i=0;i<64 && Serial.available();++i) {
    const auto command=parser.feed(static_cast<uint8_t>(Serial.read()));
    if(command.kind==diag::CommandKind::None) continue;
    bool reply=true, dump=false; const char* response="ERROR";
    portENTER_CRITICAL(&mux);
    now=static_cast<uint64_t>(esp_timer_get_time());
    const auto before=recorder.phase();
    if(before==diag::Capturing) {
      // Không ghi Serial trong lúc thu; ABORT chỉ ngừng ghi, không điều khiển motor.
      if(command.kind==diag::CommandKind::Abort)
        recorder.abort(static_cast<uint32_t>(now-recorder.header().started_us));
      else recorder.reject_command();
      reply=false;
    } else {
      switch(command.kind) {
      case diag::CommandKind::Hello: response="READY"; break;
      case diag::CommandKind::Status: response="STATUS"; break;
      case diag::CommandKind::Capture:
        if(before==diag::Idle) {
          if(++capture_id==0)++capture_id;
          const diag::Header h{capture_id,boot_id,now,command.duration_ms*1000,um_per_rev,
              mt_direction,esc_direction,static_cast<uint8_t>(1|(pwm_ok?2:0)),reset_reason};
          reply=!recorder.start(h);
        }
        break;
      case diag::CommandKind::Dump:
        if(before==diag::Frozen) {dump=true;reply=false;} break;
      case diag::CommandKind::Clear:
        if(recorder.clear()) response="CLEARED";
        break;
      default: recorder.reject_command(); break;
      }
    }
    const auto phase=recorder.phase(); const auto id=recorder.header().capture_id;
    portEXIT_CRITICAL(&mux);
    if(dump) {dumping=true;frame_index=0;tx_size=tx_offset=0;}
    if(reply)text_reply(response,phase,id);
    break;
  }
}
static void flush() {
  portENTER_CRITICAL(&mux);
  const bool active=recorder.phase()==diag::Capturing;
  portEXIT_CRITICAL(&mux);
  if(active)return;
  if(!Serial)return; // Thăm dò HWCDC và giữ nguyên cursor khi USB chưa nối lại.
  // Đã Frozen: producer không còn ghi. Không giữ khóa khi mã hóa/gửi USB.
  if(dumping && tx_offset==tx_size) {
    if(frame_index==recorder.frame_count()) {dumping=false;return;}
    tx_size=recorder.frame_at(frame_index++,tx,sizeof(tx));tx_offset=0;
    if(!tx_size) {dumping=false;return;}
  }
  if(tx_offset<tx_size) {
    const int available=Serial.availableForWrite();
    if(available>0) {
      const size_t left=tx_size-tx_offset;
      const size_t n=left<static_cast<size_t>(available)?left:static_cast<size_t>(available);
      tx_offset+=Serial.write(tx+tx_offset,n);
    }
  }
}
}
