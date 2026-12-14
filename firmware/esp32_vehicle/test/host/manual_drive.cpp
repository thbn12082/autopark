// Lái liên tục không cần số đo vận tốc; nhả ga, mất liên lạc và lỗi vẫn dừng.
#include <cstdio>
#include <initializer_list>
#include "drive_profile.h"
int failures=0,checks=0;
#define CHECK(x) do {++checks;if(!(x)){++failures;std::printf("FAIL %d: %s\n",__LINE__,#x);}} while(0)
template<typename M> void send(ap::VehicleCore& c,const M& m,uint32_t t) {
 uint8_t raw[ap::kMaxRaw],wire[ap::kMaxEncoded+1];auto n=ap::encode(m,raw);
 auto w=ap::frame_from_raw(raw,n,wire,sizeof(wire));CHECK(w>0);c.receive(wire,w,t);c.tx_clear();
}
// Chạy vòng lặp trên máy tính. Tách kiểm dốc tăng khỏi dốc hạ, STOP và giới hạn cuối.
static void check_rise(int sign, int requested) {
  ap::Config cfg;
  cfg.boot_hold_ms=0;
  cfg.max_accel_mm_s2=cfg.max_decel_mm_s2=cfg.stop_decel_mm_s2=1500;
  ap::apply_manual_drive_profile(cfg);
  ap::VehicleCore c;
  ap::Inputs in;
  c.begin(cfg,0,777,ap::ResetReason::PowerOn);
  c.step(0,in);
  c.tx_clear();
  send(c,ap::Hello{123,1,20,10},0);
  send(c,ap::Request{123,2,static_cast<uint8_t>(ap::Action::Arm)},0);
  send(c,ap::Command{123,3,200,1,static_cast<int16_t>(sign*requested),0},0);
  const int limit=requested<250 ? requested : 250;
  for (int tick=1;tick<=12;++tick) {
    auto o=c.step(tick*10,in);
    c.tx_clear();
    CHECK(o.state==ap::State::Running);
    CHECK(o.effort_permille==sign*(tick*30<limit ? tick*30 : limit));
  }
  // Lệnh 0 trong RUNNING, sau đó STOP và DISARM đều phải giảm đúng 15‰/nhịp.
  send(c,ap::Command{123,4,100,1,0,0},120);
  for (int tick=1;tick<=18;++tick) {
    if (tick==3) send(c,ap::Command{123,5,100,0,0,0},140);
    if (tick==4) send(c,ap::Request{123,6,static_cast<uint8_t>(ap::Action::Disarm)},150);
    auto o=c.step(120+tick*10,in);
    c.tx_clear();
    CHECK(o.effort_permille==sign*(limit>tick*15 ? limit-tick*15 : 0));
    if (tick>=4) CHECK(o.state==ap::State::Disarmed);
  }
}
int main() {
 ap::Config monitor;
 monitor.max_accel_mm_s2=1500;
 ap::apply_manual_drive_profile(monitor,false);
 CHECK(monitor.fw_minor==14 && monitor.max_accel_mm_s2==1500);
 for(int direction:{-1,1}) for(int level:{0,1,60,90,120,125,150,200,250,300}) check_rise(direction,level);
 for(int sign:{-1,1}) {
  ap::Config cfg;cfg.boot_hold_ms=0;
  cfg.max_accel_mm_s2=cfg.max_decel_mm_s2=cfg.stop_decel_mm_s2=1500;
  ap::apply_manual_drive_profile(cfg);
  CHECK(cfg.max_accel_mm_s2==3000 && cfg.max_decel_mm_s2==1500 && cfg.stop_decel_mm_s2==1500);
  CHECK(cfg.fw_minor==13 && !cfg.require_speed_feedback && !cfg.close_speed_loop && cfg.max_motion_ms==0);
  ap::VehicleCore c;ap::Inputs in;in.speed_valid=false;
  c.begin(cfg,0,777,ap::ResetReason::PowerOn);c.step(0,in);c.tx_clear();uint16_t seq=1;
  send(c,ap::Hello{123,seq++,20,10},0);
  send(c,ap::Request{123,seq++,static_cast<uint8_t>(ap::Action::Arm)},0);
  ap::Outputs out{};
  for(uint32_t t=10;t<=2010;t+=10) {
   if(t%20==10)send(c,ap::Command{123,seq++,150,1,static_cast<int16_t>(sign*200),0},t);
   out=c.step(t,in);c.tx_clear();
   if(t>=200)CHECK(out.state==ap::State::Running && out.effort_permille==sign*200);
  }
  send(c,ap::Command{123,seq++,150,0,0,0},2020);
  for(uint32_t t=2020;t<=2220;t+=10){out=c.step(t,in);c.tx_clear();}
  CHECK(out.effort_permille==0 && out.speed_ref_mm_s==0);
  for(uint32_t t=2230;t<=2600;t+=10){out=c.step(t,in);c.tx_clear();}
  CHECK(out.state==ap::State::Disarmed);
  send(c,ap::Command{123,seq++,150,1,200,0},2610);out=c.step(2610,in);c.tx_clear();
  CHECK(out.state==ap::State::Disarmed && out.effort_permille==0);
  send(c,ap::Hello{124,seq++,20,10},2620);out=c.step(2620,in);c.tx_clear();
  CHECK(out.state==ap::State::Disarmed && out.effort_permille==0);
 }
 std::printf("manual drive: %d checks, %d failures\n",checks,failures);return failures?1:0;
}
