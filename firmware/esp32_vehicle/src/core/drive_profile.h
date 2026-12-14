// Bản chạy mô hình: ga/lái trực tiếp, không phụ thuộc cảm biến vận tốc.
#pragma once
#include "vehicle_core.h"
namespace ap {
inline void apply_manual_drive_profile(Config& config, bool pwm_enabled=true) {
  config.fw_major = 1;
  config.fw_minor = pwm_enabled ? 13 : 14;
  // Trường tốc độ của giao thức cũ dùng làm mức ga chuẩn hóa; không phải vận tốc đo.
  config.max_speed_mm_s = 250;
  config.ff_permille_per_mps = 1000;
  // 1.7: 1500 đơn vị/s × hệ số 2 = 3000‰/s. Với ga trực tiếp hệ số 1,
  // tăng 30‰ mỗi 10 ms (15 µs), kẹp đúng đích. Không đổi dốc giảm và STOP.
  if (pwm_enabled) {
    config.max_accel_mm_s2 = 3000;
  }
  config.deadzone_comp_permille = 0;
  config.max_effort_permille = 250;
  config.close_speed_loop = false;
  config.require_speed_feedback = false;
  config.require_trace_recording = false;
  config.max_motion_ms = 0;  // Giữ nút thì chạy, không còn giới hạn nhịp 0,3 giây.
  config.max_validity_ms = 300;
  config.link_timeout_ms = 500;
}
}  // namespace ap
