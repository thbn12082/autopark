// Kiểm thử ngoại tuyến cho điều kiện ghi trace; không truy cập phần cứng.
#include <cstdio>
#include "vehicle_core.h"

namespace {
int checks = 0, failures = 0;
void check(bool value, const char* label) {
  ++checks;
  if (!value) { ++failures; std::fprintf(stderr, "KHONG DAT: %s\n", label); }
}
uint16_t le16(const uint8_t* p) {
  return static_cast<uint16_t>(p[0] | (static_cast<uint16_t>(p[1]) << 8));
}
uint16_t crc16(const uint8_t* data, size_t size) {
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < size; ++i) {
    crc ^= static_cast<uint16_t>(data[i]) << 8;
    for (int bit = 0; bit < 8; ++bit)
      crc = static_cast<uint16_t>((crc << 1) ^ ((crc & 0x8000) ? 0x1021 : 0));
  }
  return crc;
}
// Đọc ACK độc lập để kiểm cả kết quả trả trên dây, không chỉ trạng thái nội bộ.
void check_ack(const ap::VehicleCore& core, uint16_t sequence, ap::Result expected) {
  const uint8_t* frame = core.tx_data();
  const size_t n = core.tx_size();
  if (n < 2 || n > ap::kMaxEncoded + 1 || frame[n - 1] != 0) {
    check(false, "ACK phải là một khung có delimiter"); return;
  }
  uint8_t raw[ap::kMaxRaw + 2] = {};
  size_t pos = 0, size = 0;
  while (pos < n - 1) {
    const uint8_t code = frame[pos++];
    if (code == 0 || pos + code - 1 > n - 1 || size + code > sizeof(raw)) {
      check(false, "ACK phải có COBS hợp lệ"); return;
    }
    for (unsigned k = 1; k < code; ++k) raw[size++] = frame[pos++];
    if (code != 255 && pos < n - 1) raw[size++] = 0;
  }
  if (size != ap::kSizeAck + 2) { check(false, "Độ dài ACK"); return; }
  check(crc16(raw, size - 2) == le16(raw + size - 2), "CRC của ACK");
  check(raw[0] == 1 && raw[1] == static_cast<uint8_t>(ap::MsgType::Ack), "ACK vẫn thuộc v1");
  check(raw[8] == static_cast<uint8_t>(ap::MsgType::Request) && le16(raw + 9) == sequence,
        "ACK trả đúng yêu cầu");
  check(raw[11] == static_cast<uint8_t>(expected), "Mã kết quả ACK");
  check(raw[12] == static_cast<uint8_t>(core.state()) && raw[13] == static_cast<uint8_t>(core.fault()),
        "ACK phản ánh trạng thái và lỗi");
}
struct Rig {
  ap::Config config{};
  ap::Inputs inputs{};
  ap::VehicleCore core;
  uint16_t sequence = 1;
  static constexpr uint32_t session = 12345;
  explicit Rig(bool required = true, bool ready = false, bool feedback = false) {
    config.boot_hold_ms = 0;
    config.require_trace_recording = required;
    config.require_speed_feedback = feedback;
    config.close_speed_loop = false;
    inputs.trace_recording_ready = ready;
    inputs.speed_valid = true;
    core.begin(config, 0, 123, ap::ResetReason::PowerOn);
    tick(10);
    send(ap::Hello{session, sequence++, 50, 10}, 10);
  }
  template<typename Message> void send(const Message& message, uint32_t now) {
    uint8_t raw[ap::kMaxRaw], frame[ap::kMaxEncoded + 1];
    const size_t length = ap::encode(message, raw);
    const size_t size = ap::frame_from_raw(raw, length, frame, sizeof(frame));
    check(size != 0, "Đóng khung yêu cầu v1");
    core.tx_clear();
    if (size != 0) core.receive(frame, size, now);
  }
  ap::Outputs tick(uint32_t now) {
    const auto out = core.step(now, inputs);
    core.tx_clear();
    return out;
  }
  void request(ap::Action action, uint32_t now, ap::Result expected = ap::Result::Ok) {
    const uint16_t seq = sequence++;
    send(ap::Request{session, seq, static_cast<uint8_t>(action)}, now);
    check_ack(core, seq, expected);
  }
  void command(uint32_t now, uint16_t validity = 150, int16_t steer = 0) {
    send(ap::Command{session, sequence++, validity, ap::kCommandFlagEnable, 60, steer}, now);
  }
};
void neutral(const ap::Outputs& out) {
  check(out.speed_ref_mm_s == 0 && out.steer_ref_mrad == 0 && out.effort_permille == 0,
        "Hai tham chiếu và effort phải bằng không ngay");
}
void test_arm_gate() {
  Rig rig;
  rig.request(ap::Action::Arm, 10, ap::Result::NotReady);
  check(rig.core.state() == ap::State::Disarmed && rig.core.fault() == ap::Fault::None,
        "Thiếu recorder chỉ từ chối ARM khi đang Disarmed");
  rig.command(20); neutral(rig.tick(20));
  check(rig.core.state() == ap::State::Disarmed, "COMMAND không vượt qua ARM bị từ chối");
  rig.inputs.trace_recording_ready = true;
  rig.request(ap::Action::Arm, 21, ap::Result::NotReady);
  rig.tick(30);
  rig.request(ap::Action::Arm, 30);
  check(rig.core.state() == ap::State::Armed, "ARM thành công sau mẫu ngõ vào mới sẵn sàng");
}
void test_lost(bool running) {
  Rig rig(true, true);
  rig.request(ap::Action::Arm, 10);
  if (running) rig.command(20, 150, 40);
  const auto before = rig.tick(20);
  check(before.state == (running ? ap::State::Running : ap::State::Armed), "Trạng thái trước khi mất recorder");
  if (running) check(before.speed_ref_mm_s > 0 && before.steer_ref_mrad > 0 && before.effort_permille > 0,
                     "Có tham chiếu và effort trước sự cố");
  rig.inputs.trace_recording_ready = false;
  const auto lost = rig.tick(30);
  check(lost.state == ap::State::Fault && rig.core.fault() == ap::Fault::TraceRecorderLost,
        "Mất recorder chốt lỗi trong chính bước hiện tại");
  neutral(lost);
  check(rig.core.speed_ref_mm_s() == 0 && rig.core.steer_ref_mrad() == 0 && rig.core.effort_permille() == 0,
        "Giá trị công khai cũng được xóa ngay");
  rig.inputs.trace_recording_ready = true;
  neutral(rig.tick(40));
  rig.request(ap::Action::Arm, 50, ap::Result::FaultActive);
  rig.command(60); neutral(rig.tick(60));
  check(rig.core.state() == ap::State::Fault && rig.core.fault() == ap::Fault::TraceRecorderLost,
        "Recorder phục hồi và COMMAND không tự xóa lỗi hoặc ARM");
  rig.request(ap::Action::ClearFault, 70); neutral(rig.tick(70));
  check(rig.core.state() == ap::State::Disarmed, "CLEAR_FAULT chỉ trở về Disarmed");
  rig.request(ap::Action::Arm, 80);
  check(rig.tick(80).state == ap::State::Armed, "Phải ARM lại một cách tường minh");
}
void test_default_unchanged() {
  check(!ap::Config{}.require_trace_recording && !ap::Inputs{}.trace_recording_ready, "Mặc định mới đều false");
  Rig a(false, false), b(false, true);
  a.request(ap::Action::Arm, 10); b.request(ap::Action::Arm, 10);
  a.command(20); b.command(20);
  for (uint32_t now = 20; now <= 100; now += 10) {
    a.inputs.trace_recording_ready = now % 20 == 0;
    b.inputs.trace_recording_ready = !a.inputs.trace_recording_ready;
    const auto x = a.tick(now), y = b.tick(now);
    check(x.state == ap::State::Running && x.state == y.state && x.speed_ref_mm_s == y.speed_ref_mm_s &&
          x.steer_ref_mrad == y.steer_ref_mrad && x.effort_permille == y.effort_permille && x.effort_permille > 0,
          "Cấu hình thường bỏ qua trạng thái recorder");
    check(a.core.fault() == ap::Fault::None && b.core.fault() == ap::Fault::None, "Không phát sinh lỗi trace khi tắt điều kiện");
  }
}
void test_watchdogs() {
  Rig rig(true, true); rig.request(ap::Action::Arm, 10); rig.command(20, 60);
  for (uint32_t now = 20; now <= 70; now += 10)
    check(rig.tick(now).state == ap::State::Running, "Lệnh còn hạn trước mốc TTL");
  check(rig.tick(80).state == ap::State::Armed && rig.core.stop_reason() == ap::StopReason::CommandTimeout,
        "TTL vẫn hết hạn đúng mốc");
  for (uint32_t now = 90; now <= 150; now += 10) rig.tick(now);
  neutral(rig.tick(160));
  for (uint32_t now = 170; now <= 520; now += 10) rig.tick(now);
  check(rig.core.state() == ap::State::Disarmed && rig.core.stop_reason() == ap::StopReason::LinkTimeout,
        "Recorder sẵn sàng không vô hiệu watchdog liên lạc");
}
void test_existing_faults() {
  Rig speed(true, true, true); speed.request(ap::Action::Arm, 10); speed.command(20); speed.tick(20);
  speed.inputs.speed_valid = false; neutral(speed.tick(30));
  check(speed.core.state() == ap::State::Fault && speed.core.fault() == ap::Fault::FeedbackLost, "Mất phản hồi tốc độ vẫn chốt lỗi");
  speed.inputs.speed_valid = true; speed.inputs.trace_recording_ready = false; neutral(speed.tick(40));
  check(speed.core.fault() == ap::Fault::FeedbackLost, "Lỗi trace sau đó không ghi đè lỗi đầu tiên");
  Rig estop(true, true); estop.request(ap::Action::Arm, 10);
  estop.inputs.estop = true; neutral(estop.tick(20));
  estop.inputs.estop = false; estop.inputs.trace_recording_ready = false; neutral(estop.tick(30));
  check(estop.core.state() == ap::State::Fault && estop.core.fault() == ap::Fault::Estop, "E-stop vẫn được chốt và giữ nguyên");
}
}  // namespace
int main() {
  static_assert(static_cast<uint8_t>(ap::Fault::TraceRecorderLost) == 6, "Ma loi trace phai bang 6");
  test_arm_gate(); test_lost(false); test_lost(true); test_default_unchanged();
  test_watchdogs(); test_existing_faults();
  std::printf("Dieu kien motion trace: %d kiem tra, %d loi\n", checks, failures);
  return failures ? 1 : 0;
}
