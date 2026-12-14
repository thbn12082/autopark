// Định tuyến khung v1 và yêu cầu trace v2; không cấp quyền chuyển động.
#pragma once

#include <cstddef>
#include <cstdint>

namespace ap::trace {

constexpr uint8_t kVersion = 2;
constexpr uint8_t kRequestType = 0xB0;
constexpr uint8_t kAckType = 0xB1;
constexpr size_t kMaxEncoded = 80;
constexpr size_t kMaxWireSize = kMaxEncoded + 1;
constexpr size_t kAckWireSize = 24;

enum class FeedResult { None, Vehicle, Diagnostic, InvalidDiagnostic };

struct Request {
  uint32_t session_id;
  uint16_t sequence;
  uint8_t op;
  uint32_t argument;
};

enum class Op : uint8_t { Start = 1, Status = 2, Page = 3, Clear = 4, Abort = 5 };
enum class Result : uint8_t {
  Ok = 0, BadState = 1, BadSession = 2, BadSequence = 3, BadField = 4, Busy = 5,
};

class Router {
 public:
  // Chỉ phát kết quả khác None khi nhận dấu phân cách kết thúc khung.
  FeedResult feed(uint8_t byte);
  // Sau Vehicle: trả nguyên khung COBS, gồm cả dấu phân cách.
  // Bên gọi phải sao chép trước lần feed/reset tiếp theo.
  const uint8_t* vehicle_frame() const { return wire_; }
  size_t vehicle_size() const { return vehicle_size_; }
  // Chỉ đọc sau Diagnostic và trước lần feed/reset tiếp theo.
  const Request& request() const { return request_; }
  // Đếm khung v2 không hợp lệ và khung quá dài; không đếm lỗi của v1.
  uint32_t errors() const { return errors_; }
  // Xóa khung đang nhận, kết quả gần nhất và bộ đếm lỗi.
  void reset();

 private:
  uint8_t wire_[kMaxWireSize] = {};
  size_t length_ = 0;
  size_t vehicle_size_ = 0;
  bool overflow_ = false;
  Request request_ = {};
  uint32_t errors_ = 0;
};

// Mã hóa đúng các trường được cung cấp; reserved luôn bằng 0.
// Không cấp phát; trả 0 nếu out rỗng hoặc cap thiếu, không ghi khi thiếu chỗ.
// Bộ điều hợp chịu trách nhiệm chọn kết quả, pha và kiểm tra ngữ nghĩa yêu cầu.
size_t encode_ack(uint32_t sid, uint16_t seq, uint8_t op, Result result,
                  uint8_t phase, uint32_t capture_id, uint32_t frame_count,
                  uint8_t* out, size_t cap);

}
