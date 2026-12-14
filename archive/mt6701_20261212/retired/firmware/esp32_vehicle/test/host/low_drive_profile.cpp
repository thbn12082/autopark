#include <cstdio>
#include <cstdlib>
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
  check(count > 0, "host frame encodes");
  core.receive(framed, count, now);
  core.tx_clear();
}
struct Rig {
  ap::Config config;
  ap::VehicleCore core;
  ap::Inputs inputs{};
  uint16_t sequence = 1;
  static constexpr uint32_t session = 12345;
  explicit Rig(bool threshold = false) {
    if (threshold) ap::apply_threshold_bench_profile(config);
    else ap::apply_low_drive_bench_profile(config);
    config.boot_hold_ms = 0;
    config.max_accel_mm_s2 = 1500;
    config.max_decel_mm_s2 = 1500;
    config.stop_decel_mm_s2 = 1500;
    inputs.speed_valid = true;
    inputs.steer_valid = true;
    core.begin(config, 0, 123, ap::ResetReason::PowerOn);
    tick(10);
    deliver(core, ap::Hello{session, sequence++, 50, 10}, 10);
  }
  ap::Outputs tick(uint32_t now) {
    const auto out = core.step(now, inputs);
    core.tx_clear();
    return out;
  }
  void arm() { deliver(core, ap::Request{session, sequence++, static_cast<uint8_t>(ap::Action::Arm)}, 10); }
  void command(int speed, uint32_t now, bool enable = true) {
    deliver(core, ap::Command{session, sequence++, 150, static_cast<uint8_t>(enable ? 1 : 0),
                             static_cast<int16_t>(speed), 0}, now);
  }
};
}
void exercise(bool threshold) {
  const int cap = threshold ? 120 : 80;
  ap::Config original, low = original;
  if (threshold) ap::apply_threshold_bench_profile(low);
  else ap::apply_low_drive_bench_profile(low);
  check(original.deadzone_comp_permille == 100 && original.max_effort_permille == 250, "normal defaults retained");
  check(low.fw_major == 1 && low.fw_minor == (threshold ? 6 : 5) && !low.close_speed_loop, "distinct open-loop profile");
  check(low.deadzone_comp_permille == 0 && low.ff_permille_per_mps == 2000 && low.max_effort_permille == cap,
        "bench mapping");
  check(low.stall_effort_permille <= low.max_effort_permille, "stall threshold remains reachable");
  check(low.max_validity_ms == original.max_validity_ms && low.link_timeout_ms == original.link_timeout_ms &&
        low.max_tick_gap_ms == original.max_tick_gap_ms && low.direction_change_hold_ms == original.direction_change_hold_ms &&
        low.stop_decel_mm_s2 == original.stop_decel_mm_s2, "stop and watchdog settings retained");
  Rig unarmed(threshold);
  unarmed.command(40, 20);
  check(unarmed.tick(20).effort_permille == 0, "unarmed command cannot drive");
  const int speeds[] = {0,1,5,10,20,30,40,45,50,55,60,300,-1,-5,-10,-20,-30,-40,-45,-50,-55,-60,-300};
  for (int speed : speeds) {
    Rig rig(threshold); rig.arm();
    ap::Outputs out{};
    for (uint32_t now = 20; now <= 620; now += 10) {
      if (now % 20 == 0) rig.command(speed, now);
      out = rig.tick(now);
      check(std::abs(out.effort_permille) <= cap, "entire step respects selected effort cap");
    }
    const int magnitude = std::abs(speed)*2 > cap ? cap : std::abs(speed)*2;
    check(out.effort_permille == (speed < 0 ? -magnitude : magnitude), "integer command maps without deadzone jump");
    rig.command(0, 630, false);
    for (uint32_t now=630; now<=900; now+=10) out=rig.tick(now);
    check(out.effort_permille == 0 && out.speed_ref_mm_s == 0, "STOP returns to neutral");
    deliver(rig.core, ap::Request{Rig::session, rig.sequence++, static_cast<uint8_t>(ap::Action::Disarm)}, 910);
    out=rig.tick(920);
    check(out.state == ap::State::Disarmed && out.effort_permille == 0, "DISARM neutral");
  }
  Rig expiry(threshold); expiry.arm(); expiry.command(60,20);
  ap::Outputs out{};
  for(uint32_t now=20;now<=400;now+=10) out=expiry.tick(now);
  check(out.effort_permille==0 && out.speed_ref_mm_s==0, "command expiry stops drive");
  for(uint32_t now=410;now<=600;now+=10) out=expiry.tick(now);
  check(out.state==ap::State::Disarmed, "link timeout disarms");
  Rig fault(threshold); fault.arm(); fault.command(60,20); fault.tick(20);
  fault.inputs.estop=true; out=fault.tick(30);
  check(out.state==ap::State::Fault && out.effort_permille==0, "E-stop still latches and removes effort");
  fault.inputs.estop=false; fault.command(30,40); out=fault.tick(40);
  check(out.state==ap::State::Fault && out.effort_permille==0, "fault never auto-clears");
}
int main() {
  exercise(false);
  exercise(true);
  std::printf("bench profiles 1.5/1.6: %d checks, %d failures\n",checks,failures);
  return failures ? 1 : 0;
}
