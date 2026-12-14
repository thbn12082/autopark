// Hạn 300 ms nằm trên bo: lệnh mới/PING không được kéo dài hoặc tự chạy lại.
#include <cstdio>
#include <initializer_list>
#include "drive_profile.h"
int failures=0, checks=0;
#define CHECK(x) do {++checks;if(!(x)){++failures;std::printf("FAIL %d: %s\n",__LINE__,#x);}} while(0)
template<typename M> void send(ap::VehicleCore& c,const M& m,uint32_t t) {
  uint8_t raw[ap::kMaxRaw],wire[ap::kMaxEncoded+1];
  auto n=ap::encode(m,raw);auto w=ap::frame_from_raw(raw,n,wire,sizeof(wire));
  CHECK(w>0);c.receive(wire,w,t);c.tx_clear();
}
int main() {
 for(uint32_t base:{0u,0xffffff00u}) {
  ap::Config cfg;ap::apply_ground_trial_profile(cfg);cfg.boot_hold_ms=0;
  cfg.max_accel_mm_s2=cfg.max_decel_mm_s2=cfg.stop_decel_mm_s2=1500;
  CHECK(cfg.fw_minor==9 && cfg.max_motion_ms==300 && cfg.max_validity_ms==150);
  CHECK(!cfg.close_speed_loop && !cfg.require_speed_feedback && cfg.require_trace_recording);
  for(int scenario=0;scenario<4;++scenario) {
   ap::VehicleCore c;ap::Inputs in;in.trace_recording_ready=true;in.speed_valid=false;
   c.begin(cfg,base,777,ap::ResetReason::PowerOn);c.step(base,in);c.tx_clear();
   uint16_t seq=1;
   send(c,ap::Hello{123,seq++,20,10},base);
   send(c,ap::Request{123,seq++,static_cast<uint8_t>(ap::Action::Arm)},base);
   for(uint32_t dt=10;dt<=700;dt+=10) {
    if(dt==10 || (scenario!=1 && dt%20==10))
      send(c,ap::Command{123,seq++,60000,1,60,0},base+dt);
    if(scenario==2 && dt==70)send(c,ap::Command{123,seq++,150,0,0,0},base+dt);
    if(scenario==3 && dt==70)in.trace_recording_ready=false;
    auto out=c.step(base+dt,in);c.tx_clear();
    CHECK(out.effort_permille>=0 && out.effort_permille<=120);
    if(dt==50)CHECK(out.effort_permille==120);
    uint32_t end=scenario==0?310:(scenario==1?160:70);
    if(dt>=end)CHECK(out.effort_permille==0 && out.speed_ref_mm_s==0);
    if(dt>=end)CHECK(out.state==(scenario==3?ap::State::Fault:ap::State::Disarmed));
   }
  }
 }
 std::printf("ground trial: %d checks, %d failures\n",checks,failures);
 return failures?1:0;
}
