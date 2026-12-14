#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>

namespace ap::diag {
// Giao thức chỉ thu dữ liệu; không có thao tác ARM, ga hoặc đổi cấu hình.
enum class CommandKind { None, Invalid, Hello, Capture, Status, Dump, Abort, Clear };
struct DiagnosticCommand { CommandKind kind = CommandKind::None; uint32_t duration_ms = 0; };
class CommandParser {
 public:
  DiagnosticCommand feed(uint8_t b) {
    if (b != '\n') {
      if (b < 32 || b > 126 || used_ == sizeof(line_) - 1) bad_ = true;
      else if (!bad_) line_[used_++] = static_cast<char>(b);
      return {};
    }
    line_[used_] = 0;
    DiagnosticCommand result{CommandKind::Invalid, 0};
    if (!bad_) {
      if (!std::strcmp(line_, "HELLO")) result.kind = CommandKind::Hello;
      else if (!std::strcmp(line_, "STATUS")) result.kind = CommandKind::Status;
      else if (!std::strcmp(line_, "DUMP")) result.kind = CommandKind::Dump;
      else if (!std::strcmp(line_, "ABORT")) result.kind = CommandKind::Abort;
      else if (!std::strcmp(line_, "CLEAR")) result.kind = CommandKind::Clear;
      else if (used_ >= 9 && used_ <= 12 && !std::strncmp(line_, "CAPTURE ", 8)) {
        uint32_t value = 0; bool digits = true;
        for (std::size_t i = 8; i < used_; ++i) {
          if (line_[i] < '0' || line_[i] > '9') { digits = false; break; }
          value = value * 10 + static_cast<uint32_t>(line_[i] - '0');
        }
        if (digits && value >= 100 && value <= 4000) result = {CommandKind::Capture, value};
      }
    }
    used_ = 0; bad_ = false;
    return result;
  }
 private:
  char line_[48]{};
  std::size_t used_ = 0;
  bool bad_ = false;
};
}
