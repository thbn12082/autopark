// Kiểm thử độc lập C++17; liên kết motion_trace_protocol, protocol, cobs và crc16.
// Không dùng Arduino, thiết bị hay giao tiếp phần cứng.
#include "../../src/core/motion_trace_protocol.h"
#include "../../src/core/protocol.h"
#include "../../src/core/cobs.h"
#include "../../src/core/crc16.h"

#include <array>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

namespace {

using Bytes = std::vector<uint8_t>;
using ap::trace::FeedResult;
using ap::trace::Result;
using ap::trace::Router;

void check(bool condition, int line) {
  if (!condition) {
    std::fprintf(stderr, "Kiểm tra thất bại ở dòng %d\n", line);
    std::exit(EXIT_FAILURE);
  }
}
#define CHECK(condition) check(static_cast<bool>(condition), __LINE__)

Bytes frame(Bytes body, bool valid_crc = true) {
  uint16_t crc = ap::crc16_ccitt_false(body.data(), body.size());
  if (!valid_crc) crc ^= 1;
  body.push_back(static_cast<uint8_t>(crc));
  body.push_back(static_cast<uint8_t>(crc >> 8));
  Bytes out(ap::cobs_max_encoded(body.size()) + 1);
  const size_t n = ap::cobs_encode(body.data(), body.size(), out.data(), out.size() - 1);
  CHECK(n != 0);
  out[n] = 0;
  out.resize(n + 1);
  return out;
}

Bytes request_body(uint32_t sid = 0x12345678u, uint16_t seq = 0x9ABCu,
                   uint8_t op = 1, uint32_t argument = 4000) {
  Bytes body = {2, 0xB0, 0, 0, 0, 0, 0, 0, op, 0, 0, 0, 0};
  for (size_t i = 0; i < 4; ++i) {
    body[2 + i] = static_cast<uint8_t>(sid >> (8 * i));
    body[9 + i] = static_cast<uint8_t>(argument >> (8 * i));
  }
  body[6] = static_cast<uint8_t>(seq);
  body[7] = static_cast<uint8_t>(seq >> 8);
  return body;
}

Bytes vehicle_body() {
  return {1, 3, 0x78, 0x56, 0x34, 0x12, 7, 0, 100, 0, 1, 50, 0, 0, 0};
}

FeedResult deliver(Router& router, const Bytes& wire) {
  CHECK(!wire.empty() && wire.back() == 0);
  for (size_t i = 0; i + 1 < wire.size(); ++i) {
    CHECK(wire[i] != 0);
    CHECK(router.feed(wire[i]) == FeedResult::None);
    CHECK(router.vehicle_size() == 0 && router.request().op == 0);
  }
  return router.feed(0);
}

void expect_vehicle(Router& router, const Bytes& wire) {
  const uint32_t errors = router.errors();
  CHECK(deliver(router, wire) == FeedResult::Vehicle);
  CHECK(router.vehicle_size() == wire.size());
  CHECK(std::memcmp(router.vehicle_frame(), wire.data(), wire.size()) == 0);
  CHECK(router.errors() == errors);
}

void expect_invalid(Router& router, const Bytes& wire) {
  const uint32_t errors = router.errors();
  CHECK(deliver(router, wire) == FeedResult::InvalidDiagnostic);
  CHECK(router.vehicle_size() == 0 && router.request().op == 0);
  CHECK(router.errors() == errors + 1);
}

void test_fragmented_interleaving() {
  const std::vector<Bytes> frames = {
      frame(vehicle_body()), frame(request_body()), frame(vehicle_body(), false),
      frame(request_body(0x12345678u, 0x9ABDu, 2, 0)), frame(vehicle_body())};
  Bytes stream;
  for (const auto& wire : frames) stream.insert(stream.end(), wire.begin(), wire.end());
  // Các điểm dừng mô phỏng mảnh USB, kể cả mảnh vượt qua ranh giới khung.
  const size_t chunks[] = {1, 3, 7, 2, 13};
  size_t cursor = 0, frame_index = 0, chunk_index = 0;
  Router router;
  while (cursor < stream.size()) {
    size_t remaining = chunks[chunk_index++ % 5];
    while (remaining-- != 0 && cursor < stream.size()) {
      const uint8_t byte = stream[cursor++];
      const FeedResult event = router.feed(byte);
      if (byte != 0) {
        CHECK(event == FeedResult::None && router.vehicle_size() == 0);
        continue;
      }
      CHECK(frame_index < frames.size());
      if (frame_index == 1 || frame_index == 3) {
        CHECK(event == FeedResult::Diagnostic && router.vehicle_size() == 0);
        CHECK(router.request().session_id == 0x12345678u);
        CHECK(router.request().sequence == (frame_index == 1 ? 0x9ABCu : 0x9ABDu));
        CHECK(router.request().op == (frame_index == 1 ? 1 : 2));
        CHECK(router.request().argument == (frame_index == 1 ? 4000u : 0u));
      } else {
        CHECK(event == FeedResult::Vehicle);
        CHECK(router.vehicle_size() == frames[frame_index].size());
        CHECK(std::memcmp(router.vehicle_frame(), frames[frame_index].data(),
                          router.vehicle_size()) == 0);
      }
      ++frame_index;
    }
  }
  CHECK(frame_index == frames.size() && router.errors() == 0);
}

void test_arbitrary_binary() {
  Router router;
  ap::FrameParser parser;
  ap::HostMessage message = {};
  const Bytes garbage[] = {
      {0}, {1, 0}, {5, 1, 2, 0}, {0xFF, 0x02, 0xB0, 0x80, 0},
      {0x41, 0x52, 0x4D, 0x0A, 0},
      frame({3, 0xB0, 0, 0, 0, 0, 0, 0}), frame(vehicle_body(), false)};
  // Rác được bảo toàn nhưng không trở thành thông điệp điều khiển v1.
  for (const auto& wire : garbage) {
    expect_vehicle(router, wire);
    for (size_t i = 0; i < router.vehicle_size(); ++i)
      CHECK(!parser.feed(router.vehicle_frame()[i], &message));
  }
  CHECK(parser.stats().errors() != 0);
  expect_vehicle(router, frame(vehicle_body()));
  size_t messages = 0;
  for (size_t i = 0; i < router.vehicle_size(); ++i)
    if (parser.feed(router.vehicle_frame()[i], &message)) ++messages;
  CHECK(messages == 1 && message.type == ap::MsgType::Command);
  CHECK(message.command.speed_mm_s == 50 && router.errors() == 0);
}

void test_invalid_diagnostic() {
  Router router;
  expect_invalid(router, frame(request_body(), false));
  Bytes body = request_body();
  body[1] = 0xB1;
  expect_invalid(router, frame(body));
  body[1] = 0xA0;
  expect_invalid(router, frame(body));
  body = request_body();
  body.pop_back();
  expect_invalid(router, frame(body));
  body = request_body();
  body.push_back(0);
  expect_invalid(router, frame(body));
  expect_invalid(router, {2, 2, 0});
  expect_invalid(router, frame({2}));
  expect_vehicle(router, frame({3}));
  const uint32_t errors = router.errors();
  CHECK(deliver(router, frame(request_body())) == FeedResult::Diagnostic);
  CHECK(router.errors() == errors);
}

void test_fields_for_adapter() {
  // Ngữ nghĩa thuộc bộ điều hợp để trả ACK lỗi; Router chỉ xác thực khuôn dạng.
  // Bao gồm SID bằng 0, sequence trùng, op lạ và argument không hợp lệ.
  struct Case { uint32_t sid; uint16_t seq; uint8_t op; uint32_t argument; };
  const Case cases[] = {
      {1, 1, 1, 4000}, {1, 2, 2, 0}, {1, 3, 3, 0xFFFFFFFFu},
      {1, 4, 4, 0}, {1, 5, 5, 0}, {0, 0, 1, 4000},
      {1, 6, 1, 3999}, {1, 7, 2, 1}, {1, 8, 4, 1}, {1, 9, 5, 1},
      {0xFFFFFFFFu, 0xFFFFu, 0xFFu, 0xFFFFFFFFu}, {1, 5, 0, 0}};
  Router router;
  for (const auto& item : cases) {
    const Bytes wire = frame(request_body(item.sid, item.seq, item.op, item.argument));
    for (int repeat = 0; repeat < 2; ++repeat) {
      CHECK(deliver(router, wire) == FeedResult::Diagnostic);
      CHECK(router.request().session_id == item.sid);
      CHECK(router.request().sequence == item.seq);
      CHECK(router.request().op == item.op);
      CHECK(router.request().argument == item.argument);
    }
  }
  CHECK(router.errors() == 0);
}

void test_limits_and_reset() {
  Router router;
  Bytes limit(ap::trace::kMaxWireSize, 1);
  limit.back() = 0;
  expect_vehicle(router, limit);
  const Bytes valid = frame(request_body());
  for (size_t i = 0; i < ap::trace::kMaxEncoded + 1; ++i)
    CHECK(router.feed(1) == FeedResult::None);
  // Yêu cầu hợp lệ nằm trong phần đuôi khung quá dài cũng không được nhận.
  for (size_t i = 0; i + 1 < valid.size(); ++i)
    CHECK(router.feed(valid[i]) == FeedResult::None);
  CHECK(router.errors() == 0);
  CHECK(router.feed(0) == FeedResult::InvalidDiagnostic);
  CHECK(router.errors() == 1 && router.vehicle_size() == 0);
  expect_vehicle(router, frame(vehicle_body()));
  CHECK(deliver(router, valid) == FeedResult::Diagnostic);
  for (size_t i = 0; i < 4096; ++i) CHECK(router.feed(1) == FeedResult::None);
  CHECK(router.feed(0) == FeedResult::InvalidDiagnostic);
  CHECK(router.errors() == 2);
  for (size_t i = 0; i < 5; ++i) CHECK(router.feed(valid[i]) == FeedResult::None);
  router.reset();
  CHECK(router.errors() == 0 && router.vehicle_size() == 0);
  CHECK(router.request().session_id == 0 && router.request().op == 0);
  CHECK(deliver(router, valid) == FeedResult::Diagnostic);
  for (size_t i = 0; i < ap::trace::kMaxEncoded + 1; ++i)
    CHECK(router.feed(1) == FeedResult::None);
  router.reset();
  expect_vehicle(router, frame(vehicle_body()));
  CHECK(router.errors() == 0);
}

void test_ack_golden_and_capacity() {
  // Mẫu cố định: CRC của 20 byte thân là 0x4BB2, truyền B2 rồi 4B.
  const uint8_t golden[] = {
      0x0A, 0x02, 0xB1, 0x78, 0x56, 0x34, 0x12, 0xBC, 0x9A, 0x03,
      0x02, 0x02, 0x0B, 0x44, 0x33, 0x22, 0x11, 0x88, 0x77, 0x66,
      0x55, 0xB2, 0x4B, 0x00};
  std::array<uint8_t, 32> out;
  out.fill(0xA5);
  const size_t n = ap::trace::encode_ack(
      0x12345678u, 0x9ABCu, 3, Result::Ok, 2, 0x11223344u, 0x55667788u,
      out.data(), sizeof(golden));
  CHECK(n == sizeof(golden) && n == ap::trace::kAckWireSize);
  CHECK(std::memcmp(out.data(), golden, n) == 0);
  for (size_t i = n; i < out.size(); ++i) CHECK(out[i] == 0xA5);
  for (size_t cap = 0; cap < ap::trace::kAckWireSize; ++cap) {
    out.fill(0xA5);
    CHECK(ap::trace::encode_ack(1, 2, 3, Result::Ok, 2, 4, 5, out.data(), cap) == 0);
    for (uint8_t byte : out) CHECK(byte == 0xA5);
  }
  CHECK(ap::trace::encode_ack(1, 2, 3, Result::Ok, 2, 4, 5, nullptr, 24) == 0);
  for (uint8_t result = 0; result <= 5; ++result) {
    for (uint8_t phase = 0; phase <= 2; ++phase) {
      CHECK(ap::trace::encode_ack(0, 0xFFFFu, 0xFFu, static_cast<Result>(result),
                                  phase, 0, 0, out.data(), out.size()) == 24);
      uint8_t raw[22] = {};
      size_t size = 0;
      CHECK(ap::cobs_decode(out.data(), 23, raw, sizeof(raw), &size));
      CHECK(size == 22 && raw[0] == 2 && raw[1] == 0xB1 && out[23] == 0);
      CHECK(raw[6] == 0xFF && raw[7] == 0xFF && raw[8] == 0xFF);
      CHECK(raw[9] == result && raw[10] == phase && raw[11] == 0);
      const uint16_t crc = ap::crc16_ccitt_false(raw, 20);
      CHECK(raw[20] == static_cast<uint8_t>(crc));
      CHECK(raw[21] == static_cast<uint8_t>(crc >> 8));
    }
  }
}

}

int main() {
  test_fragmented_interleaving();
  test_arbitrary_binary();
  test_invalid_diagnostic();
  test_fields_for_adapter();
  test_limits_and_reset();
  test_ack_golden_and_capacity();
  return 0;
}
