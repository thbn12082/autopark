#include "motion_trace_protocol.h"

#include "cobs.h"
#include "crc16.h"

namespace ap::trace {
namespace {

constexpr size_t kRequestBodySize = 13;
constexpr size_t kAckBodySize = 20;

uint16_t get16(const uint8_t* p) {
  return static_cast<uint16_t>(p[0] | (static_cast<uint16_t>(p[1]) << 8));
}

uint32_t get32(const uint8_t* p) {
  return static_cast<uint32_t>(p[0]) | (static_cast<uint32_t>(p[1]) << 8) |
         (static_cast<uint32_t>(p[2]) << 16) | (static_cast<uint32_t>(p[3]) << 24);
}

void put16(uint8_t* p, uint16_t value) {
  p[0] = static_cast<uint8_t>(value);
  p[1] = static_cast<uint8_t>(value >> 8);
}

void put32(uint8_t* p, uint32_t value) {
  for (size_t i = 0; i < 4; ++i) p[i] = static_cast<uint8_t>(value >> (8 * i));
}

}

void Router::reset() {
  length_ = 0;
  vehicle_size_ = 0;
  overflow_ = false;
  request_ = {};
  errors_ = 0;
}

FeedResult Router::feed(uint8_t byte) {
  vehicle_size_ = 0;
  request_ = {};
  if (byte != 0) {
    if (!overflow_) {
      if (length_ < kMaxEncoded) {
        wire_[length_++] = byte;
      } else {
        overflow_ = true;
        length_ = 0;
      }
    }
    return FeedResult::None;
  }
  if (overflow_) {
    overflow_ = false;
    length_ = 0;
    ++errors_;
    return FeedResult::InvalidDiagnostic;
  }

  const size_t encoded_size = length_;
  length_ = 0;
  wire_[encoded_size] = 0;
  uint8_t raw[kMaxEncoded] = {};
  size_t raw_size = 0;
  // COBS hỏng không xác định chắc phiên bản: chuyển nguyên khung cho bộ phân tích v1.
  // Cả dấu phân cách rỗng cũng được giữ nguyên để v1 tự thống kê.
  if (!ap::cobs_decode(wire_, encoded_size, raw, sizeof(raw), &raw_size) ||
      raw_size == 0 || raw[0] != kVersion) {
    vehicle_size_ = encoded_size + 1;
    return FeedResult::Vehicle;
  }
  if (raw_size != kRequestBodySize + 2 || raw[1] != kRequestType ||
      get16(raw + kRequestBodySize) != ap::crc16_ccitt_false(raw, kRequestBodySize)) {
    ++errors_;
    return FeedResult::InvalidDiagnostic;
  }
  // Giữ nguyên trường sai ngữ nghĩa để bộ điều hợp trả ACK BadField,
  // BadSession hoặc BadSequence. Router không quyết định trạng thái hay quyền ARM.
  request_.session_id = get32(raw + 2);
  request_.sequence = get16(raw + 6);
  request_.op = raw[8];
  request_.argument = get32(raw + 9);
  return FeedResult::Diagnostic;
}

size_t encode_ack(uint32_t sid, uint16_t seq, uint8_t op, Result result,
                  uint8_t phase, uint32_t capture_id, uint32_t frame_count,
                  uint8_t* out, size_t cap) {
  if (out == nullptr || cap < kAckWireSize) return 0;
  uint8_t raw[kAckBodySize + 2] = {kVersion, kAckType};
  put32(raw + 2, sid);
  put16(raw + 6, seq);
  raw[8] = op;
  raw[9] = static_cast<uint8_t>(result);
  raw[10] = phase;
  put32(raw + 12, capture_id);
  put32(raw + 16, frame_count);
  put16(raw + kAckBodySize, ap::crc16_ccitt_false(raw, kAckBodySize));
  const size_t encoded_size = ap::cobs_encode(raw, sizeof(raw), out, cap - 1);
  if (encoded_size == 0) return 0;
  out[encoded_size] = 0;
  return encoded_size + 1;
}

}
