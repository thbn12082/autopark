// Chỉ chạy trên máy tính: kiểm hành vi lõi ứng viên, không nghiệm thu xe thật.
#include <cstdio>
#include <cstdlib>
#include <initializer_list>
#include "drive_profile.h"

namespace {
int checks = 0, failures = 0;
void check(bool value, const char* label) {
  ++checks;
  if (!value) { ++failures; std::fprintf(stderr, "FAIL: %s\n", label); }
}
template<typename Message>
void deliver(ap::VehicleCore& core, const Message& message, uint32_t now) {
  uint8_t raw[ap::kMaxRaw], framed[ap::kMaxEncoded + 1];
  const auto size = ap::encode(message, raw);
  const auto count = ap::frame_from_raw(raw, size, framed, sizeof(framed));
  check(count > 0, "encode");
  core.receive(framed, count, now);
  core.tx_clear();
}
struct Rig {
  ap::Config config;
  ap::VehicleCore core;
  ap::Inputs inputs{};
  uint16_t sequence = 1;
  uint32_t now = 0;
  uint32_t session = 12345;
  Rig() {
    ap::apply_supervised_candidate_profile(config);
    config.boot_hold_ms = 0;
    config.max_accel_mm_s2 = config.max_decel_mm_s2 = config.stop_decel_mm_s2 = 1500;
    inputs.speed_valid = true;
    core.begin(config, 0, 123, ap::ResetReason::PowerOn);
    advance(10);
    hello();
  }
  void hello() { deliver(core, ap::Hello{session, sequence++, 20, 10}, now); }
  void request(ap::Action action) { deliver(core, ap::Request{session, sequence++, static_cast<uint8_t>(action)}, now); }
  void command(int speed, bool enable = true) {
    deliver(core, ap::Command{session, sequence++, 60000, static_cast<uint8_t>(enable ? 1 : 0),
                             static_cast<int16_t>(speed), 0}, now);
  }
  ap::Outputs advance(int ms) {
    ap::Outputs out{};
    for (int elapsed=0; elapsed<ms; elapsed+=10) {
      now+=10; out=core.step(now, inputs); core.tx_clear();
      check(std::abs(out.effort_permille)<=90, "effort cap throughout");
    }
    return out;
  }
};
}
int main() {
  ap::Config config;
  ap::apply_supervised_candidate_profile(config);
  check(config.fw_minor==8 && config.max_speed_mm_s==45 && config.max_validity_ms==150, "distinct bounded candidate");
  check(config.require_speed_feedback && !config.close_speed_loop && config.deadzone_comp_permille==0, "feedback required without deadzone jump");
  for (int sign : {-1, 1}) {
    Rig rig;
    rig.command(sign*300);
    check(rig.advance(40).effort_permille==0, "unarmed cannot move");
    rig.request(ap::Action::Arm); rig.command(sign*300);
    auto out=rig.advance(40);
    check(out.effort_permille==sign*90 && out.speed_ref_mm_s==sign*45, "oversized command clamped");
    // PING giữ phiên nhưng không kéo dài TTL của lệnh chuyển động.
    for (int n=0;n<5;++n) { rig.request(ap::Action::Ping);out=rig.advance(40); }
    check(out.effort_permille==0 && out.speed_ref_mm_s==0, "TTL clipped to 150 ms despite ping");
    check(out.state==ap::State::Armed, "expiry follows existing core state contract");
    rig.request(ap::Action::Disarm);rig.command(sign*45);
    check(rig.advance(20).effort_permille==0, "command cannot restart after disarm");

    Rig stop;stop.request(ap::Action::Arm);stop.command(sign*45);stop.advance(40);
    stop.command(0,false);out=stop.advance(40);
    check(out.effort_permille==0 && out.speed_ref_mm_s==0, "STOP neutral");
    stop.request(ap::Action::Disarm);
    check(stop.advance(20).state==ap::State::Disarmed, "STOP then DISARM");

    Rig lost;lost.request(ap::Action::Arm);lost.command(sign*45);lost.advance(40);
    out=lost.advance(600);
    check(out.state==ap::State::Disarmed && out.effort_permille==0, "link loss disarms");
    lost.request(ap::Action::Ping);lost.command(sign*45);out=lost.advance(20);
    check(out.state==ap::State::Disarmed && out.effort_permille==0, "link recovery cannot restart old run");
    ++lost.session;lost.hello();lost.command(sign*45);
    check(lost.advance(20).effort_permille==0, "HELLO does not grant ARM");

    Rig feedback;feedback.request(ap::Action::Arm);feedback.command(sign*45);feedback.advance(40);
    feedback.inputs.speed_valid=false;out=feedback.advance(10);
    check(out.state==ap::State::Fault && out.effort_permille==0 && feedback.core.fault()==ap::Fault::FeedbackLost, "missing speed faults");
    feedback.inputs.speed_valid=true;feedback.command(sign*45);
    check(feedback.advance(20).state==ap::State::Fault, "speed recovery does not clear fault");
  }
  std::printf("supervised candidate: %d checks, %d failures\n",checks,failures);
  return failures ? 1 : 0;
}
