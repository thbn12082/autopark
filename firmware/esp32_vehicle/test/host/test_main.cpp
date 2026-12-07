// Test trên máy tính (không cần bo, không cần Arduino) cho lõi firmware src/core.
// Đọc test/vectors.json — sinh từ bản tham chiếu Python (python -m autopark.transport.vectors --write) — và kiểm:
//   CRC-16, COBS, mã hóa từng thông điệp, bộ tách khung với luồng lỗi, và từng bước của các kịch bản máy trạng
//   thái (trạng thái, lỗi, lý do dừng, phiên, mục tiêu, effort, số khung bị bỏ vì đầy bộ đệm gửi, TOÀN BỘ byte
//   gửi đi).
//
// Build (từ firmware/esp32_vehicle):
//   cmake -S test/host -B build/host -DCMAKE_BUILD_TYPE=Release && cmake --build build/host --config Release
//   ctest --test-dir build/host -C Release --output-on-failure
// hoặc: mkdir -p build
//       g++ -std=c++17 -O1 -Wall -Wextra -Isrc/core src/core/*.cpp test/host/test_main.cpp -static -o build/host_tests
//       ./build/host_tests test/vectors.json
// (-static với MinGW: xem CMakeLists.txt.) Chạy lần đầu 29/09/2026, g++ 16.1.0: 703 checks, 0 failures.
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <sstream>
#include <string>
#include <utility>
#include <vector>

#include "cobs.h"
#include "crc16.h"
#include "optical_encoder.h"
#include "protocol.h"
#include "speed_estimator.h"
#include "tof_bank.h"
#include "imu_bank.h"
#include "vehicle_core.h"

namespace {

int g_checks = 0;
int g_failures = 0;

#define CHECK(cond, ...)                                              \
  do {                                                                \
    ++g_checks;                                                       \
    if (!(cond)) {                                                    \
      ++g_failures;                                                   \
      std::fprintf(stderr, "FAIL %s:%d: ", __FILE__, __LINE__);       \
      std::fprintf(stderr, __VA_ARGS__);                              \
      std::fprintf(stderr, "\n");                                     \
    }                                                                 \
  } while (0)

[[noreturn]] void die(const std::string& what) {
  std::fprintf(stderr, "fatal: %s\n", what.c_str());
  std::exit(2);
}

// ---- JSON tối giản: object, array, string (ASCII, \uXXXX bị thay bằng '?'), số nguyên, true/false/null ----------
struct Json {
  enum class Kind { Null, Bool, Number, String, Array, Object };
  Kind kind = Kind::Null;
  bool boolean = false;
  long long number = 0;
  std::string text;
  std::vector<Json> items;
  std::vector<std::pair<std::string, Json>> members;

  const Json* find(const std::string& key) const {
    for (const auto& member : members) {
      if (member.first == key) {
        return &member.second;
      }
    }
    return nullptr;
  }
  const Json& at(const std::string& key) const {
    const Json* value = find(key);
    if (value == nullptr) {
      die("missing key " + key);
    }
    return *value;
  }
  long long i() const {
    if (kind == Kind::Bool) {
      return boolean ? 1 : 0;
    }
    if (kind != Kind::Number) {
      die("expected a number");
    }
    return number;
  }
  bool b() const {
    if (kind != Kind::Bool) {
      die("expected a bool");
    }
    return boolean;
  }
  const std::string& s() const {
    if (kind != Kind::String) {
      die("expected a string");
    }
    return text;
  }
};

class JsonReader {
 public:
  explicit JsonReader(const std::string& source) : src_(source) {}

  Json parse() {
    Json value = parse_value();
    skip_ws();
    if (pos_ != src_.size()) {
      fail("trailing characters");
    }
    return value;
  }

 private:
  [[noreturn]] void fail(const char* what) const {
    std::fprintf(stderr, "JSON error at byte %zu: %s\n", pos_, what);
    std::exit(2);
  }
  void skip_ws() {
    while (pos_ < src_.size() &&
           (src_[pos_] == ' ' || src_[pos_] == '\n' || src_[pos_] == '\r' || src_[pos_] == '\t')) {
      ++pos_;
    }
  }
  char peek() {
    skip_ws();
    if (pos_ >= src_.size()) {
      fail("unexpected end");
    }
    return src_[pos_];
  }
  void expect(char c) {
    if (peek() != c) {
      fail("unexpected character");
    }
    ++pos_;
  }
  Json parse_value() {
    const char c = peek();
    if (c == '{') {
      return parse_object();
    }
    if (c == '[') {
      return parse_array();
    }
    if (c == '"') {
      Json value;
      value.kind = Json::Kind::String;
      value.text = parse_string();
      return value;
    }
    if (c == 't' || c == 'f' || c == 'n') {
      return parse_literal();
    }
    return parse_number();
  }
  Json parse_object() {
    expect('{');
    Json value;
    value.kind = Json::Kind::Object;
    if (peek() == '}') {
      ++pos_;
      return value;
    }
    for (;;) {
      if (peek() != '"') {
        fail("expected key");
      }
      std::string key = parse_string();
      expect(':');
      Json member = parse_value();
      value.members.emplace_back(std::move(key), std::move(member));
      const char c = peek();
      ++pos_;
      if (c == '}') {
        return value;
      }
      if (c != ',') {
        fail("expected , or }");
      }
    }
  }
  Json parse_array() {
    expect('[');
    Json value;
    value.kind = Json::Kind::Array;
    if (peek() == ']') {
      ++pos_;
      return value;
    }
    for (;;) {
      value.items.push_back(parse_value());
      const char c = peek();
      ++pos_;
      if (c == ']') {
        return value;
      }
      if (c != ',') {
        fail("expected , or ]");
      }
    }
  }
  std::string parse_string() {
    expect('"');
    std::string out;
    for (;;) {
      if (pos_ >= src_.size()) {
        fail("unterminated string");
      }
      const char c = src_[pos_++];
      if (c == '"') {
        return out;
      }
      if (c != '\\') {
        out += c;
        continue;
      }
      if (pos_ >= src_.size()) {
        fail("bad escape");
      }
      const char e = src_[pos_++];
      switch (e) {
        case '"': out += '"'; break;
        case '\\': out += '\\'; break;
        case '/': out += '/'; break;
        case 'n': out += '\n'; break;
        case 't': out += '\t'; break;
        case 'r': out += '\r'; break;
        case 'b': out += '\b'; break;
        case 'f': out += '\f'; break;
        case 'u':
          if (pos_ + 4 > src_.size()) {
            fail("bad \\u escape");
          }
          pos_ += 4;
          out += '?';  // chỉ mô tả tiếng Việt dùng \u; test không so sánh chúng
          break;
        default: fail("unknown escape");
      }
    }
  }
  Json parse_literal() {
    Json value;
    if (src_.compare(pos_, 4, "true") == 0) {
      value.kind = Json::Kind::Bool;
      value.boolean = true;
      pos_ += 4;
    } else if (src_.compare(pos_, 5, "false") == 0) {
      value.kind = Json::Kind::Bool;
      pos_ += 5;
    } else if (src_.compare(pos_, 4, "null") == 0) {
      pos_ += 4;
    } else {
      fail("bad literal");
    }
    return value;
  }
  Json parse_number() {
    const size_t start = pos_;
    if (src_[pos_] == '-') {
      ++pos_;
    }
    while (pos_ < src_.size() && src_[pos_] >= '0' && src_[pos_] <= '9') {
      ++pos_;
    }
    if (pos_ == start || (pos_ == start + 1 && src_[start] == '-')) {
      fail("bad number");
    }
    if (pos_ < src_.size() && (src_[pos_] == '.' || src_[pos_] == 'e' || src_[pos_] == 'E')) {
      fail("only integers are expected in vectors.json");
    }
    Json value;
    value.kind = Json::Kind::Number;
    value.number = std::stoll(src_.substr(start, pos_ - start));
    return value;
  }

  const std::string& src_;
  size_t pos_ = 0;
};

// ---- tiện ích ---------------------------------------------------------------------------------------------------
std::vector<uint8_t> from_hex(const std::string& hex) {
  if (hex.size() % 2 != 0) {
    die("odd hex length");
  }
  std::vector<uint8_t> out;
  out.reserve(hex.size() / 2);
  for (size_t i = 0; i < hex.size(); i += 2) {
    out.push_back(static_cast<uint8_t>(std::stoi(hex.substr(i, 2), nullptr, 16)));
  }
  return out;
}

std::string to_hex(const uint8_t* data, size_t len) {
  static const char kDigits[] = "0123456789abcdef";
  std::string out;
  out.reserve(len * 2);
  for (size_t i = 0; i < len; ++i) {
    out += kDigits[data[i] >> 4];
    out += kDigits[data[i] & 0x0F];
  }
  return out;
}

std::string framed(const uint8_t* raw, size_t len) {
  uint8_t frame[ap::kMaxFrame];
  const size_t n = ap::frame_from_raw(raw, len, frame, sizeof(frame));
  return to_hex(frame, n);
}

template <typename T>
T get(const Json& fields, const char* key) {
  return static_cast<T>(fields.at(key).i());
}

// ---- CRC, COBS ----------------------------------------------------------------------------------------------------
void test_crc(const Json& root) {
  for (const Json& item : root.at("crc16").items) {
    const std::vector<uint8_t> data = from_hex(item.at("data").s());
    const uint16_t crc = ap::crc16_ccitt_false(data.data(), data.size());
    CHECK(crc == item.at("crc").i(), "crc16(%s) = %u, expected %lld", item.at("data").s().c_str(), crc,
          item.at("crc").i());
  }
}

void test_cobs(const Json& root) {
  for (const Json& item : root.at("cobs").items) {
    const std::vector<uint8_t> decoded = from_hex(item.at("decoded").s());
    std::vector<uint8_t> out(ap::cobs_max_encoded(decoded.size()));
    const size_t n = ap::cobs_encode(decoded.data(), decoded.size(), out.data(), out.size());
    CHECK(to_hex(out.data(), n) == item.at("encoded").s(), "cobs_encode mismatch for %zu bytes", decoded.size());
    const std::vector<uint8_t> encoded = from_hex(item.at("encoded").s());
    std::vector<uint8_t> back(encoded.size() + 1);
    size_t m = 0;
    const bool ok = ap::cobs_decode(encoded.data(), encoded.size(), back.data(), back.size(), &m);
    CHECK(ok && to_hex(back.data(), m) == item.at("decoded").s(), "cobs_decode mismatch for %zu bytes",
          decoded.size());
  }
  uint8_t small[2];
  const uint8_t data[4] = {1, 2, 3, 4};
  CHECK(ap::cobs_encode(data, 4, small, sizeof(small)) == 0, "cobs_encode must refuse a too-small buffer");
  size_t n = 0;
  const uint8_t bad[3] = {0x05, 0x11, 0x22};
  CHECK(!ap::cobs_decode(bad, 3, small, sizeof(small), &n), "cobs_decode must reject a block past the end");
}

// ---- thông điệp -----------------------------------------------------------------------------------------------------
std::string encode_from_fields(int type, const Json& f) {
  uint8_t raw[ap::kMaxRaw];
  size_t n = 0;
  switch (type) {
    case 0x01: {
      ap::Hello m{get<uint32_t>(f, "session_id"), get<uint16_t>(f, "sequence"), get<uint16_t>(f, "telemetry_period_ms"),
                  get<uint32_t>(f, "host_time_ms")};
      n = ap::encode(m, raw);
      break;
    }
    case 0x02: {
      ap::Request m{get<uint32_t>(f, "session_id"), get<uint16_t>(f, "sequence"), get<uint8_t>(f, "action")};
      n = ap::encode(m, raw);
      break;
    }
    case 0x03: {
      ap::Command m{get<uint32_t>(f, "session_id"), get<uint16_t>(f, "sequence"), get<uint16_t>(f, "validity_ms"),
                    get<uint8_t>(f, "flags"), get<int16_t>(f, "speed_mm_s"), get<int16_t>(f, "steer_mrad")};
      n = ap::encode(m, raw);
      break;
    }
    case 0x81: {
      ap::HelloAck m{};
      m.session_id = get<uint32_t>(f, "session_id");
      m.sequence = get<uint16_t>(f, "sequence");
      m.hello_sequence = get<uint16_t>(f, "hello_sequence");
      m.fw_major = get<uint8_t>(f, "fw_major");
      m.fw_minor = get<uint8_t>(f, "fw_minor");
      m.boot_id = get<uint32_t>(f, "boot_id");
      m.reset_reason = get<uint8_t>(f, "reset_reason");
      m.state = get<uint8_t>(f, "state");
      m.telemetry_period_ms = get<uint16_t>(f, "telemetry_period_ms");
      m.limits.max_speed_mm_s = get<uint16_t>(f, "max_speed_mm_s");
      m.limits.max_steer_mrad = get<uint16_t>(f, "max_steer_mrad");
      m.limits.max_steer_rate_mrad_s = get<uint16_t>(f, "max_steer_rate_mrad_s");
      m.limits.max_accel_mm_s2 = get<uint16_t>(f, "max_accel_mm_s2");
      m.limits.max_decel_mm_s2 = get<uint16_t>(f, "max_decel_mm_s2");
      m.limits.stop_decel_mm_s2 = get<uint16_t>(f, "stop_decel_mm_s2");
      m.limits.max_validity_ms = get<uint16_t>(f, "max_validity_ms");
      m.limits.link_timeout_ms = get<uint16_t>(f, "link_timeout_ms");
      n = ap::encode(m, raw);
      break;
    }
    case 0x82: {
      ap::Ack m{get<uint32_t>(f, "session_id"), get<uint16_t>(f, "sequence"), get<uint8_t>(f, "acked_type"),
                get<uint16_t>(f, "acked_sequence"), get<uint8_t>(f, "result"), get<uint8_t>(f, "state"),
                get<uint8_t>(f, "fault")};
      n = ap::encode(m, raw);
      break;
    }
    case 0x83: {
      ap::Telemetry m{};
      m.session_id = get<uint32_t>(f, "session_id");
      m.sequence = get<uint16_t>(f, "sequence");
      m.sample_time_ms = get<uint32_t>(f, "sample_time_ms");
      m.state = get<uint8_t>(f, "state");
      m.fault = get<uint8_t>(f, "fault");
      m.stop_reason = get<uint8_t>(f, "stop_reason");
      m.flags = get<uint8_t>(f, "flags");
      m.last_cmd_seq = get<uint16_t>(f, "last_cmd_seq");
      m.cmd_age_ms = get<uint16_t>(f, "cmd_age_ms");
      m.speed_measured_mm_s = get<int16_t>(f, "speed_measured_mm_s");
      m.steer_measured_mrad = get<int16_t>(f, "steer_measured_mrad");
      m.speed_ref_mm_s = get<int16_t>(f, "speed_ref_mm_s");
      m.steer_ref_mrad = get<int16_t>(f, "steer_ref_mrad");
      m.effort_permille = get<int16_t>(f, "effort_permille");
      m.gyro_z_mrad_s = get<int16_t>(f, "gyro_z_mrad_s");
      m.accel_x_mm_s2 = get<int16_t>(f, "accel_x_mm_s2");
      m.accel_y_mm_s2 = get<int16_t>(f, "accel_y_mm_s2");
      m.tof_valid_mask = get<uint8_t>(f, "tof_valid_mask");
      const Json& tof = f.at("tof_mm");
      if (tof.items.size() != static_cast<size_t>(ap::kNumTof)) {
        die("tof_mm must have 4 values");
      }
      for (int k = 0; k < ap::kNumTof; ++k) {
        m.tof_mm[k] = static_cast<uint16_t>(tof.items[static_cast<size_t>(k)].i());
      }
      m.supply_mv = get<uint16_t>(f, "supply_mv");
      m.rx_errors = get<uint16_t>(f, "rx_errors");
      m.rejects = get<uint16_t>(f, "rejects");
      n = ap::encode(m, raw);
      break;
    }
    case 0x84: {
      ap::FaultMsg m{get<uint32_t>(f, "session_id"), get<uint16_t>(f, "sequence"), get<uint8_t>(f, "fault"),
                     get<uint8_t>(f, "state"), get<uint32_t>(f, "time_ms"), get<uint16_t>(f, "detail")};
      n = ap::encode(m, raw);
      break;
    }
    default:
      die("unknown message type in vectors");
  }
  return to_hex(raw, n);
}

std::string reencode_host(const ap::HostMessage& m) {
  uint8_t raw[ap::kMaxRaw];
  size_t n = 0;
  switch (m.type) {
    case ap::MsgType::Hello: n = ap::encode(m.hello, raw); break;
    case ap::MsgType::Request: n = ap::encode(m.request, raw); break;
    case ap::MsgType::Command: n = ap::encode(m.command, raw); break;
    default: return "<not a host message>";
  }
  return to_hex(raw, n);
}

void test_messages(const Json& root) {
  for (const Json& item : root.at("messages").items) {
    const int type = static_cast<int>(item.at("type").i());
    const std::string& name = item.at("name").s();
    const std::string raw_hex = encode_from_fields(type, item.at("fields"));
    CHECK(raw_hex == item.at("raw").s(), "message %s: raw %s, expected %s", name.c_str(), raw_hex.c_str(),
          item.at("raw").s().c_str());
    const std::vector<uint8_t> raw = from_hex(item.at("raw").s());
    CHECK(framed(raw.data(), raw.size()) == item.at("frame").s(), "message %s: frame mismatch", name.c_str());
    if (type <= 0x03) {
      ap::HostMessage decoded{};
      const ap::FrameError error = ap::decode_host_message(raw.data(), raw.size(), &decoded);
      CHECK(error == ap::FrameError::None && reencode_host(decoded) == item.at("raw").s(),
            "message %s: host decode/re-encode mismatch", name.c_str());
    }
  }
}

void test_streams(const Json& root) {
  for (const Json& item : root.at("streams_to_device").items) {
    const std::string& name = item.at("name").s();
    const std::vector<uint8_t> stream = from_hex(item.at("stream").s());
    ap::FrameParser parser;
    ap::HostMessage msg{};
    std::vector<std::string> got;
    for (uint8_t byte : stream) {
      if (parser.feed(byte, &msg)) {
        got.push_back(reencode_host(msg));
      }
    }
    const Json& expected = item.at("messages");
    bool same = got.size() == expected.items.size();
    for (size_t k = 0; same && k < got.size(); ++k) {
      same = got[k] == expected.items[k].s();
    }
    CHECK(same, "stream %s: got %zu messages, expected %zu", name.c_str(), got.size(), expected.items.size());
    const Json& errors = item.at("errors");
    const ap::ParserStats& st = parser.stats();
    CHECK(st.cobs == errors.at("cobs").i() && st.short_frames == errors.at("short").i() &&
              st.crc == errors.at("crc").i() && st.version == errors.at("version").i() &&
              st.type == errors.at("type").i() && st.length == errors.at("length").i() &&
              st.oversize == errors.at("oversize").i() && st.empty == item.at("empty").i(),
          "stream %s: error counters differ (cobs %u short %u crc %u version %u type %u length %u oversize %u "
          "empty %u)", name.c_str(), st.cobs, st.short_frames, st.crc, st.version, st.type, st.length, st.oversize,
          st.empty);
  }
  // Fuzz: rác ngẫu nhiên (LCG cố định) không được làm hỏng parser; khung hợp lệ sau 0x00 vẫn được nhận.
  ap::FrameParser parser;
  ap::HostMessage msg{};
  uint32_t lcg = 20260924u;
  for (int k = 0; k < 200000; ++k) {
    lcg = lcg * 1664525u + 1013904223u;
    parser.feed(static_cast<uint8_t>(lcg >> 24), &msg);
  }
  uint8_t raw[ap::kMaxRaw];
  const size_t n = ap::encode(ap::Request{0xA1B2C3D4u, 7, 4}, raw);
  uint8_t frame[ap::kMaxFrame];
  const size_t f = ap::frame_from_raw(raw, n, frame, sizeof(frame));
  bool received = false;
  parser.feed(0, &msg);
  for (size_t i = 0; i < f; ++i) {
    received = parser.feed(frame[i], &msg) || received;
  }
  CHECK(received && msg.type == ap::MsgType::Request && msg.request.sequence == 7,
        "valid frame after random garbage was not received");
  CHECK(parser.stats().errors() > 0, "random garbage produced no parser errors");
}

// ---- kịch bản máy trạng thái ----------------------------------------------------------------------------------------
struct IntField {
  const char* name;
  int32_t ap::Config::*member;
};

const IntField kIntFields[] = {
    {"boot_hold_ms", &ap::Config::boot_hold_ms},
    {"max_speed_mm_s", &ap::Config::max_speed_mm_s},
    {"max_steer_mrad", &ap::Config::max_steer_mrad},
    {"max_steer_rate_mrad_s", &ap::Config::max_steer_rate_mrad_s},
    {"max_accel_mm_s2", &ap::Config::max_accel_mm_s2},
    {"max_decel_mm_s2", &ap::Config::max_decel_mm_s2},
    {"stop_decel_mm_s2", &ap::Config::stop_decel_mm_s2},
    {"max_validity_ms", &ap::Config::max_validity_ms},
    {"link_timeout_ms", &ap::Config::link_timeout_ms},
    {"default_telemetry_period_ms", &ap::Config::default_telemetry_period_ms},
    {"min_telemetry_period_ms", &ap::Config::min_telemetry_period_ms},
    {"max_telemetry_period_ms", &ap::Config::max_telemetry_period_ms},
    {"max_tick_gap_ms", &ap::Config::max_tick_gap_ms},
    {"direction_change_hold_ms", &ap::Config::direction_change_hold_ms},
    {"standstill_mm_s", &ap::Config::standstill_mm_s},
    {"ff_permille_per_mps", &ap::Config::ff_permille_per_mps},
    {"deadzone_comp_permille", &ap::Config::deadzone_comp_permille},
    {"kp_permille_per_mps", &ap::Config::kp_permille_per_mps},
    {"ki_permille_per_m", &ap::Config::ki_permille_per_m},
    {"integ_limit_permille", &ap::Config::integ_limit_permille},
    {"max_effort_permille", &ap::Config::max_effort_permille},
    {"stall_effort_permille", &ap::Config::stall_effort_permille},
    {"stall_timeout_ms", &ap::Config::stall_timeout_ms},
    {"min_supply_mv", &ap::Config::min_supply_mv},
    {"tx_capacity", &ap::Config::tx_capacity},
};

ap::Config config_from_json(const Json& j) {
  ap::Config config;
  for (const auto& member : j.members) {
    bool known = false;
    for (const IntField& field : kIntFields) {
      if (member.first == field.name) {
        config.*(field.member) = static_cast<int32_t>(member.second.i());
        known = true;
      }
    }
    if (member.first == "require_speed_feedback") {
      config.require_speed_feedback = member.second.b();
      known = true;
    } else if (member.first == "close_speed_loop") {
      config.close_speed_loop = member.second.b();
      known = true;
    } else if (member.first == "fw_major") {
      config.fw_major = static_cast<uint8_t>(member.second.i());
      known = true;
    } else if (member.first == "fw_minor") {
      config.fw_minor = static_cast<uint8_t>(member.second.i());
      known = true;
    }
    if (!known) {
      die("unknown config key " + member.first + " (C++ Config out of date?)");
    }
  }
  return config;
}

ap::Inputs inputs_from_json(const Json& j) {
  ap::Inputs in;  // trường vắng mặt = mặc định (giống FirmwareInputs.to_dict chỉ ghi trường khác mặc định)
  for (const auto& member : j.members) {
    const std::string& key = member.first;
    const Json& v = member.second;
    if (key == "estop") in.estop = v.b();
    else if (key == "speed_valid") in.speed_valid = v.b();
    else if (key == "speed_mm_s") in.speed_mm_s = static_cast<int32_t>(v.i());
    else if (key == "steer_valid") in.steer_valid = v.b();
    else if (key == "steer_mrad") in.steer_mrad = static_cast<int32_t>(v.i());
    else if (key == "imu_valid") in.imu_valid = v.b();
    else if (key == "gyro_z_mrad_s") in.gyro_z_mrad_s = static_cast<int32_t>(v.i());
    else if (key == "accel_x_mm_s2") in.accel_x_mm_s2 = static_cast<int32_t>(v.i());
    else if (key == "accel_y_mm_s2") in.accel_y_mm_s2 = static_cast<int32_t>(v.i());
    else if (key == "tof_valid_mask") in.tof_valid_mask = static_cast<uint8_t>(v.i());
    else if (key == "tof_healthy_mask") in.tof_healthy_mask = static_cast<uint8_t>(v.i());
    else if (key == "tof_mm") {
      for (int k = 0; k < ap::kNumTof; ++k) {
        in.tof_mm[k] = static_cast<int32_t>(v.items.at(static_cast<size_t>(k)).i());
      }
    } else if (key == "supply_valid") in.supply_valid = v.b();
    else if (key == "supply_mv") in.supply_mv = static_cast<int32_t>(v.i());
    else die("unknown input key " + key);
  }
  return in;
}

// Tốc độ từ góc MT6701 (30/11/2026): không có vector Python, kiểm thẳng ở đây.
void test_speed_estimator() {
  ap::SpeedEstimatorConfig cfg;
  cfg.um_per_rev = 163840;                       // 10 µm mỗi số đếm: dễ tính tay
  ap::SpeedEstimator est;
  est.begin(cfg);
  // 100 số đếm / 10 ms = 1000 µm / 10 ms = 100 mm/s; góc đi qua mốc 16383 → 0 (nối vòng)
  uint16_t raw = 16000;
  uint32_t t = 1000;
  for (int i = 0; i <= cfg.window_samples; ++i) {
    CHECK(!est.valid(), "speed not valid before the window fills (sample %d)", i);
    est.update(t, true, raw);
    raw = static_cast<uint16_t>((raw + 100) % 16384);
    t += 10;
  }
  CHECK(est.valid() && est.speed_mm_s() == 100, "speed %d valid %d, expected 100 mm/s", est.speed_mm_s(),
        static_cast<int>(est.valid()));
  CHECK(est.distance_um() == 5000, "distance %lld um, expected 5000", static_cast<long long>(est.distance_um()));
  // lùi: số đếm giảm
  for (int i = 0; i < 10; ++i) {
    raw = static_cast<uint16_t>((raw + 16384 - 50) % 16384);
    est.update(t, true, raw);
    t += 10;
  }
  CHECK(est.valid() && est.speed_mm_s() == -50, "reverse speed %d, expected -50", est.speed_mm_s());
  // chiều ngược (direction = -1) đổi dấu cả tốc độ lẫn quãng đường
  ap::SpeedEstimatorConfig inv = cfg;
  inv.direction = -1;
  ap::SpeedEstimator neg;
  neg.begin(inv);
  for (int i = 0; i <= inv.window_samples; ++i) {
    neg.update(static_cast<uint32_t>(i * 10), true, static_cast<uint16_t>(i * 100));
  }
  CHECK(neg.speed_mm_s() == -100 && neg.distance_um() == -5000, "direction -1: speed %d distance %lld",
        neg.speed_mm_s(), static_cast<long long>(neg.distance_um()));
  // vài lần đọc lỗi ngắn: vẫn hợp lệ; lỗi kéo dài: không hợp lệ tới khi đủ cửa sổ mới
  const int64_t before = est.distance_um();
  est.update(t, false, 0);
  t += 10;
  CHECK(est.valid() && est.read_errors() == 1, "one failed read keeps speed valid");
  for (int i = 0; i < cfg.max_failures; ++i) {
    est.update(t, false, 0);
    t += 10;
  }
  CHECK(!est.valid() && est.speed_mm_s() == 0, "speed must be invalid after %d failed reads", cfg.max_failures + 1);
  est.update(t, true, 7000);                     // góc bất kỳ sau khi mất cảm biến: không cộng bước nhảy
  t += 10;
  CHECK(est.distance_um() == before && !est.valid(), "reconnect must not add a jump (distance %lld, before %lld)",
        static_cast<long long>(est.distance_um()), static_cast<long long>(before));
  // nhảy vô lý giữa hai mẫu tốt (nhiễu đọc): bỏ, không cộng
  ap::SpeedEstimator glitch;
  glitch.begin(cfg);
  glitch.update(0, true, 100);
  glitch.update(10, true, 6000);
  CHECK(glitch.glitches() == 1 && glitch.distance_um() == 0, "glitch: count %u distance %lld",
        static_cast<unsigned>(glitch.glitches()), static_cast<long long>(glitch.distance_um()));
  // khoảng trống thời gian: tốc độ tính lại, quãng đường vẫn cộng
  ap::SpeedEstimator gap;
  gap.begin(cfg);
  for (int i = 0; i <= cfg.window_samples; ++i) {
    gap.update(static_cast<uint32_t>(i * 10), true, static_cast<uint16_t>(i * 20));
  }
  CHECK(gap.valid(), "gap estimator valid before the gap");
  gap.update(500, true, 300);
  CHECK(!gap.valid() && gap.distance_um() == 3000, "after a gap: valid %d distance %lld",
        static_cast<int>(gap.valid()), static_cast<long long>(gap.distance_um()));
}

// Bốn VL53L1X (30/11/2026): mặt nạ hợp lệ, tuổi số đo, "ngoài tầm" không phải "trống".
void test_optical_encoder() {
  ap::OpticalSpeedConfig cfg;
  ap::OpticalQuadratureCounter counter;
  ap::OpticalSpeedEstimator est;
  const uint8_t forward[4] = {1, 3, 2, 0};
  const uint8_t reverse[4] = {2, 3, 1, 0};
  counter.begin(0);
  CHECK(est.begin(cfg, counter.snapshot()), "optical config should be valid");
  est.update(1000, counter.snapshot());
  CHECK(!est.valid() && est.speed_mm_s() == 0, "no optical edges cannot prove standstill or wiring health");
  uint64_t t = 1000;
  // 20 black+white pairs, x4: 80 counts per full wheel turn. dt=29ms -> ~100 mm/s.
  for (int k = 0; k < 80; ++k) {
    t += 29000;
    counter.observe(forward[k % 4], t);
    est.update(t, counter.snapshot());
    if (k < 3) {
      CHECK(!est.valid(), "optical qualification needs a complete sequence: edge %d", k + 1);
    } else {
      CHECK(est.valid() && est.speed_mm_s() == 100, "optical forward speed at edge %d: %d", k + 1, est.speed_mm_s());
    }
  }
  CHECK(est.counts() == 80 && est.distance_um() == cfg.um_per_rev, "80 optical edges must mean one full revolution");
  const auto full = counter.snapshot();
  counter.observe(0, t + 1);  // duplicate ISR pending flag, unchanged A/B
  CHECK(counter.snapshot().transitions == full.transitions && !counter.snapshot().faulted, "unchanged A/B is not an edge");
  est.update(t + 58000, counter.snapshot());
  CHECK(est.valid() && est.speed_mm_s() == 50, "optical speed decays when the next edge is late");
  est.update(t + 120000, counter.snapshot());
  CHECK(!est.valid() && est.speed_mm_s() == 0, "stale optical signal is unavailable, not a certified zero");
  t += 1200000;  // long gap resets cadence at the next edge
  for (int k = 0; k < 80; ++k) {
    t += 29000;
    counter.observe(reverse[k % 4], t);
    est.update(t, counter.snapshot());
    if (k < 3) {
      CHECK(!est.valid(), "reverse must requalify, edge %d", k + 1);
    } else {
      CHECK(est.valid() && est.speed_mm_s() == -100, "optical reverse speed at edge %d: %d", k + 1, est.speed_mm_s());
    }
  }
  CHECK(est.counts() == 0 && est.distance_um() == 0, "signed optical distance cancels forward/reverse turns");
  // Reversal before a long gap must not combine movement in opposite directions into one period.
  t += 29000;
  counter.observe(1, t);
  est.update(t, counter.snapshot());
  CHECK(!est.valid() && est.counts() == 1, "instantaneous direction change requalifies the estimate");
  // Inversion and modular counter rollover in both directions, long timestamp beyond 32-bit micros.
  ap::OpticalQuadratureCounter wrap;
  wrap.begin(0, UINT32_MAX - 1);
  ap::OpticalSpeedEstimator inverted;
  cfg.direction = -1;
  CHECK(inverted.begin(cfg, wrap.snapshot()), "inverted optical config valid");
  t = static_cast<uint64_t>(UINT32_MAX) - 50000;
  for (int k = 0; k < 4; ++k) {
    t += 29000;
    wrap.observe(forward[k], t);
    inverted.update(t, wrap.snapshot());
  }
  CHECK(wrap.snapshot().counts == 2 && inverted.counts() == 4 && inverted.distance_um() == -11623 &&
        inverted.valid() && inverted.speed_mm_s() == -100, "positive modular optical rollover, reverse calibration");
  for (int k = 0; k < 4; ++k) {
    t += 29000;
    wrap.observe(reverse[k], t);
    inverted.update(t, wrap.snapshot());
  }
  CHECK(wrap.snapshot().counts == UINT32_MAX - 1 && inverted.counts() == 0 && inverted.distance_um() == 0 &&
        inverted.valid() && inverted.speed_mm_s() == 100, "negative modular optical rollover");
  inverted.update(t + (UINT64_C(1) << 32), wrap.snapshot());
  CHECK(!inverted.valid(), "long idle around 32-bit microsecond wrap must not become fresh again");
  // A stuck single channel or bouncing one edge at a plausible pace cannot qualify.
  wrap.begin(0);
  inverted.begin(cfg, wrap.snapshot());
  for (int k = 0; k < 10; ++k) {
    t += 10000;
    wrap.observe(k % 2 == 0 ? 1 : 0, t);
    inverted.update(t, wrap.snapshot());
    CHECK(!inverted.valid(), "only one changing optical channel must not qualify");
  }
  CHECK(inverted.counts() == 0, "single-channel alternating edges cancel, not accumulate bogus travel");
  // Skipping two bits or seeing an unreasonably quick next edge latches fault until reset.
  wrap.begin(0);
  inverted.begin(cfg, wrap.snapshot());
  t += 10000;
  wrap.observe(3, t);
  inverted.update(t, wrap.snapshot());
  CHECK(inverted.faulted() && inverted.invalid_transitions() == 1 && !inverted.valid() && inverted.counts() == 0,
        "two-bit optical jump must fail closed, no invented count");
  for (int k = 0; k < 8; ++k) {
    t += 10000;
    wrap.observe(forward[k % 4], t);
    inverted.update(t, wrap.snapshot());
  }
  CHECK(inverted.faulted() && !inverted.valid() && inverted.counts() == 0, "latched optical fault cannot self-clear");
  wrap.begin(0);
  inverted.begin(cfg, wrap.snapshot());
  t += 10000;
  wrap.observe(1, t);
  wrap.observe(3, t + ap::OpticalQuadratureCounter::kMinEdgeUs - 1);
  inverted.update(t + 1000, wrap.snapshot());
  CHECK(inverted.faulted() && !inverted.valid() && inverted.counts() == 1, "too-quick optical edge latches; preserve only accepted count");
  // Invalid scaling configuration never yields a number.
  cfg.edges_per_rev = 0;
  CHECK(!inverted.begin(cfg, full), "zero optical edge scale should be rejected");
  inverted.update(t, full);
  CHECK(!inverted.valid() && inverted.distance_um() == 0, "bad optical scale remains unavailable");
}

// Một kênh A (07/12/2026, sa bàn phẳng): 40 cạnh/vòng, chiều theo dấu lệnh tốc độ.
void test_optical_single_channel() {
  ap::OpticalSpeedConfig cfg;
  cfg.channels = 1;
  cfg.edges_per_rev = 40;
  ap::OpticalEdgeCounter counter;
  ap::OpticalSpeedEstimator est;
  counter.begin(0);
  CHECK(est.begin(cfg, counter.snapshot()), "single-channel optical config should be valid");
  uint64_t t = 1000;
  uint8_t level = 0;
  // 40 edges per turn; dt = 58 ms per edge -> 232478 um / 40 / 58 ms = ~100 mm/s.
  for (int k = 0; k < 40; ++k) {
    t += 58000;
    level ^= 1u;
    counter.observe(level, t);
    est.update(t, counter.snapshot(), 1);
    if (k < 3) {
      CHECK(!est.valid(), "single-channel qualification needs four edges: edge %d", k + 1);
    } else {
      CHECK(est.valid() && est.speed_mm_s() == 100, "single-channel forward speed at edge %d: %d", k + 1, est.speed_mm_s());
    }
  }
  CHECK(est.counts() == 40 && est.distance_um() == cfg.um_per_rev, "40 single-channel edges must mean one revolution");
  // Phanh về 0: dấu tiến được giữ tới khi bánh dừng (lệnh 0 không làm mất chiều).
  t += 58000;
  level ^= 1u;
  counter.observe(level, t);
  est.update(t, counter.snapshot(), 0);
  CHECK(est.valid() && est.speed_mm_s() == 100 && est.counts() == 41, "zero command keeps the last direction while rolling");
  est.update(t + 400000, counter.snapshot(), 0);
  CHECK(!est.valid(), "stale single-channel signal is unavailable, not a certified zero");
  // Đổi chiều theo lệnh: sau khoảng dừng, cạnh mới được tính là lùi.
  t += 2000000;
  for (int k = 0; k < 40; ++k) {
    t += 58000;
    level ^= 1u;
    counter.observe(level, t);
    est.update(t, counter.snapshot(), -1);
    if (k >= 4) {
      CHECK(est.valid() && est.speed_mm_s() == -100, "single-channel reverse speed at edge %d: %d", k + 1, est.speed_mm_s());
    }
  }
  CHECK(est.counts() == 1, "reverse edges subtract by command sign: %lld", static_cast<long long>(est.counts()));
  // Duty đen/trắng không đều (40/60): trung bình 4 cạnh = 2 cặp vạch, tốc độ không dao động theo từng cạnh.
  ap::OpticalEdgeCounter uneven;
  ap::OpticalSpeedEstimator est2;
  uneven.begin(0);
  est2.begin(cfg, uneven.snapshot());
  level = 0;
  for (int k = 0; k < 12; ++k) {
    t += (k % 2 == 0) ? 46400 : 69600;
    level ^= 1u;
    uneven.observe(level, t);
    est2.update(t, uneven.snapshot(), 1);
    if (k >= 4) {
      CHECK(est2.valid() && est2.speed_mm_s() == 100, "uneven stripes still give steady speed at edge %d: %d", k + 1,
            est2.speed_mm_s());
    }
  }
  // Chưa từng có lệnh: idle_sign 0 không báo tốc độ; idle_sign 1 (bản chỉ đo, đẩy tay) coi là tiến.
  ap::OpticalEdgeCounter idle;
  ap::OpticalSpeedEstimator strict;
  ap::OpticalSpeedEstimator bench;
  idle.begin(0);
  strict.begin(cfg, idle.snapshot());
  cfg.idle_sign = 1;
  bench.begin(cfg, idle.snapshot());
  level = 0;
  for (int k = 0; k < 6; ++k) {
    t += 58000;
    level ^= 1u;
    idle.observe(level, t);
    strict.update(t, idle.snapshot(), 0);
    bench.update(t, idle.snapshot(), 0);
  }
  CHECK(!strict.valid() && strict.counts() == 0, "unknown direction without idle_sign must not report speed");
  CHECK(bench.valid() && bench.speed_mm_s() == 100 && bench.counts() == 6, "bench idle_sign treats hand pushes as forward");
  // Cạnh quá sát nhau: chốt lỗi như bản hai kênh.
  idle.observe(level ^ 1u, t + ap::OpticalEdgeCounter::kMinEdgeUs - 1);
  bench.update(t + 1000, idle.snapshot(), 0);
  CHECK(bench.faulted() && !bench.valid(), "too-quick single-channel edge latches a fault");
  // Cấu hình sai: một kênh không được đảo dấu (chiều đến từ lệnh), hai kênh không dùng idle_sign.
  cfg.direction = -1;
  CHECK(!bench.begin(cfg, idle.snapshot()), "single-channel optical must not invert direction");
  cfg.direction = 1;
  cfg.channels = 2;
  CHECK(!bench.begin(cfg, idle.snapshot()), "two-channel optical must not guess direction when idle");
}

void test_speed_estimator_vectors(const Json& root) {
  for (const Json& item : root.at("speed_estimator").items) {
    const std::string& name = item.at("name").s();
    const Json& c = item.at("config");
    ap::SpeedEstimatorConfig cfg;
    cfg.um_per_rev = static_cast<int32_t>(c.at("um_per_rev").i());
    cfg.direction = static_cast<int32_t>(c.at("direction").i());
    cfg.window_samples = static_cast<int32_t>(c.at("window_samples").i());
    cfg.max_counts_per_sample = static_cast<int32_t>(c.at("max_counts_per_sample").i());
    cfg.max_failures = static_cast<int32_t>(c.at("max_failures").i());
    cfg.max_gap_ms = static_cast<int32_t>(c.at("max_gap_ms").i());
    ap::SpeedEstimator est;
    est.begin(cfg);
    const auto& samples = item.at("samples").items;
    const auto& expect = item.at("expect").items;
    int failures = 0;
    for (size_t k = 0; k < samples.size() && failures < 3; ++k) {
      const Json& s = samples[k];
      est.update(static_cast<uint32_t>(s.items.at(0).i()), s.items.at(1).b(), static_cast<uint16_t>(s.items.at(2).i()));
      const Json& e = expect[k];
      const bool ok = static_cast<long long>(est.valid()) == e.items.at(0).i() && est.speed_mm_s() == e.items.at(1).i() &&
                      est.distance_um() == e.items.at(2).i();
      CHECK(ok, "speed estimator %s sample %zu: valid %d speed %d distance %lld (expected %lld %lld %lld)",
            name.c_str(), k, static_cast<int>(est.valid()), est.speed_mm_s(), static_cast<long long>(est.distance_um()),
            e.items.at(0).i(), e.items.at(1).i(), e.items.at(2).i());
      if (!ok) {
        ++failures;
      }
    }
  }
}

void test_tof_bank() {
  ap::TofBank bank;
  bank.begin(ap::TofConfig{});
  bank.set_present(0, true);
  bank.set_present(1, true);
  bank.set_present(2, true);                     // #4 (phải) không khởi tạo được: luôn không hợp lệ
  bank.sample(0, 1000, true, 230);
  bank.sample(1, 1000, false, 0);                // I²C lỗi
  bank.sample(2, 1000, true, 0);                 // đọc được nhưng 0 mm: không tin
  bank.sample(3, 1000, true, 500);               // có số nhưng chưa khởi tạo: bỏ
  ap::Inputs in;
  bank.fill(1100, &in);
  CHECK(in.tof_valid_mask == 0x01 && in.tof_mm[0] == 230 && in.tof_mm[1] == 0 && in.tof_mm[3] == 0,
        "tof mask 0x%02x mm %d %d %d %d", in.tof_valid_mask, in.tof_mm[0], in.tof_mm[1], in.tof_mm[2], in.tof_mm[3]);
  CHECK(in.tof_healthy_mask == 0x05, "initialized, recent read may be healthy without valid range");
  CHECK(bank.errors(1) == 1 && bank.errors(0) == 0, "tof error count %u", static_cast<unsigned>(bank.errors(1)));
  bank.fill(1201, &in);                          // quá 200 ms không có số mới
  CHECK(in.tof_valid_mask == 0 && in.tof_mm[0] == 0 && in.tof_healthy_mask == 0,
        "stale tof must be invalid and unhealthy (mask 0x%02x)", in.tof_valid_mask);
  bank.sample(0, 1300, true, 5000);              // ngoài tầm tối đa
  bank.fill(1300, &in);
  CHECK(in.tof_valid_mask == 0, "out-of-range tof must be invalid");
  CHECK(in.tof_healthy_mask == 0x01, "out-of-range reading can have healthy sensor");
  bank.sample_status(0, 1301, true, false, 0);      // no target, but healthy read
  bank.fill(1301, &in);
  CHECK(in.tof_valid_mask == 0 && in.tof_healthy_mask == 1, "no range does not mean lost sensor");
  bank.sample_status(0, 1302, false, true, 100);    // I2C failure must invalidate even a claimed range
  bank.fill(1302, &in);
  CHECK(in.tof_valid_mask == 0 && in.tof_healthy_mask == 0, "lost sensor cannot publish range");
  bank.sample(0, 0xFFFFFFF0u, true, 120);        // đồng hồ quay vòng
  bank.fill(0x00000010u, &in);
  CHECK(in.tof_valid_mask == 0x01 && in.tof_mm[0] == 120, "tof across millis wrap (mask 0x%02x)", in.tof_valid_mask);
}

// BNO085 (30/11/2026): đổi trục gá, độ mới, cấu hình gá sai.
void test_imu_bank() {
  ap::ImuBank imu;
  CHECK(imu.begin(ap::ImuConfig{}), "default IMU axes must be accepted");
  imu.set_present(true);
  ap::Inputs in;
  imu.gyro(1000, 0.0f, 0.0f, 0.5f);              // quay trái 0,5 rad/s
  imu.fill(1000, &in);
  CHECK(!in.imu_valid, "IMU needs both gyro and acceleration before it is valid");
  imu.accel(1005, 0.2f, -0.1f, 0.0f);
  imu.fill(1010, &in);
  CHECK(in.imu_valid && in.gyro_z_mrad_s == 500 && in.accel_x_mm_s2 == 200 && in.accel_y_mm_s2 == -100,
        "imu valid %d gyro %d ax %d ay %d", static_cast<int>(in.imu_valid), in.gyro_z_mrad_s, in.accel_x_mm_s2,
        in.accel_y_mm_s2);
  imu.fill(1101, &in);                           // con quay quá 100 ms
  CHECK(!in.imu_valid && in.gyro_z_mrad_s == 0, "stale gyro must make the IMU invalid");
  // bo gá úp ngược (quay 180° quanh trục y của bo): tiến = −x, trái = +y, lên = −z
  ap::ImuConfig flipped;
  flipped.axes = ap::ImuAxes{0, -1, 1, 1, 2, -1};
  ap::ImuBank f;
  CHECK(f.begin(flipped), "flipped mount must be accepted");
  f.set_present(true);
  f.gyro(0, 0.0f, 0.0f, -0.3f);
  f.accel(0, -0.4f, 0.05f, 9.0f);
  f.fill(0, &in);
  CHECK(in.imu_valid && in.gyro_z_mrad_s == 300 && in.accel_x_mm_s2 == 400 && in.accel_y_mm_s2 == 50,
        "flipped mount: gyro %d ax %d ay %d", in.gyro_z_mrad_s, in.accel_x_mm_s2, in.accel_y_mm_s2);
  ap::ImuConfig bad;
  bad.axes = ap::ImuAxes{0, 1, 0, 1, 2, 1};      // hai trục xe cùng một trục bo
  ap::ImuBank b;
  CHECK(!b.begin(bad), "duplicate axes must be rejected");
  b.set_present(true);
  b.gyro(0, 1.0f, 1.0f, 1.0f);
  b.accel(0, 1.0f, 1.0f, 1.0f);
  b.fill(0, &in);
  CHECK(!in.imu_valid, "misconfigured IMU must never be valid");
  ap::ImuBank absent;
  absent.begin(ap::ImuConfig{});
  absent.gyro(0, 0.0f, 0.0f, 1.0f);
  absent.accel(0, 0.0f, 0.0f, 0.0f);
  absent.fill(0, &in);
  CHECK(!in.imu_valid, "IMU that failed to start must never be valid");
}

void test_scenarios(const Json& root) {
  for (const Json& scenario : root.at("scenarios").items) {
    const std::string& name = scenario.at("name").s();
    ap::VehicleCore core;
    core.begin(config_from_json(scenario.at("config")), static_cast<uint32_t>(scenario.at("boot_ms").i()),
               static_cast<uint32_t>(scenario.at("boot_id").i()),
               static_cast<ap::ResetReason>(scenario.at("reset_reason").i()));
    int index = 0;
    int scenario_failures = 0;
    for (const Json& step : scenario.at("steps").items) {
      const uint32_t t = static_cast<uint32_t>(step.at("t").i());
      const std::vector<uint8_t> rx = from_hex(step.at("rx").s());
      if (!rx.empty()) {
        core.receive(rx.data(), rx.size(), t);
      }
      const ap::Outputs out = core.step(t, inputs_from_json(step.at("in")));
      const std::string tx = to_hex(core.tx_data(), core.tx_size());
      core.tx_clear();
      const Json& e = step.at("expect");
      const bool ok = static_cast<int>(out.state) == e.at("state").i() &&
                      static_cast<int>(core.fault()) == e.at("fault").i() &&
                      static_cast<int>(core.stop_reason()) == e.at("stop_reason").i() &&
                      core.session_id() == static_cast<uint32_t>(e.at("session_id").i()) &&
                      out.speed_ref_mm_s == e.at("speed_ref_mm_s").i() &&
                      out.steer_ref_mrad == e.at("steer_ref_mrad").i() &&
                      out.effort_permille == e.at("effort_permille").i() && tx == e.at("tx").s() &&
                      static_cast<long long>(core.tx_overflow()) == e.at("tx_overflow").i();
      CHECK(ok, "scenario %s step %d t=%u: state %d fault %d reason %d speed %d steer %d effort %d tx_overflow %u "
                "tx %s (expected state %lld speed %lld steer %lld effort %lld tx_overflow %lld tx %s)",
            name.c_str(), index, t, static_cast<int>(out.state), static_cast<int>(core.fault()),
            static_cast<int>(core.stop_reason()), out.speed_ref_mm_s, out.steer_ref_mrad, out.effort_permille,
            static_cast<unsigned>(core.tx_overflow()), tx.c_str(), e.at("state").i(), e.at("speed_ref_mm_s").i(),
            e.at("steer_ref_mrad").i(), e.at("effort_permille").i(), e.at("tx_overflow").i(), e.at("tx").s().c_str());
      if (!ok && ++scenario_failures >= 3) {
        std::fprintf(stderr, "  (stopping scenario %s after 3 failures)\n", name.c_str());
        break;
      }
      ++index;
    }
  }
}

}  // namespace

int main(int argc, char** argv) {
  const char* path = argc > 1 ? argv[1] : "test/vectors.json";
  std::ifstream file(path, std::ios::binary);
  if (!file) {
    std::fprintf(stderr, "cannot open %s\n", path);
    return 2;
  }
  std::stringstream buffer;
  buffer << file.rdbuf();
  const std::string text = buffer.str();
  const Json root = JsonReader(text).parse();
  if (root.at("format").s() != "autopark-vehicle-vectors" || root.at("protocol_version").i() != ap::kProtocolVersion) {
    die("unexpected vectors file format or protocol version");
  }
  test_crc(root);
  test_cobs(root);
  test_messages(root);
  test_streams(root);
  test_speed_estimator();
  test_optical_encoder();
  test_optical_single_channel();
  test_speed_estimator_vectors(root);
  test_tof_bank();
  test_imu_bank();
  test_scenarios(root);
  std::printf("%d checks, %d failures\n", g_checks, g_failures);
  return g_failures == 0 ? 0 : 1;
}
