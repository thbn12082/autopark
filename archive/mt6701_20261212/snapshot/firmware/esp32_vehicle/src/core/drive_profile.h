// Explicit commissioning profile. No change to the normal Config defaults.
#pragma once
#include "vehicle_core.h"

namespace ap {
constexpr uint8_t kLowDriveBenchMinor = 5;
constexpr int32_t kLowDriveBenchEffortCap = 80;  // +/-40 us around the 1500 us request
constexpr uint8_t kThresholdBenchMinor = 6;
constexpr int32_t kThresholdBenchEffortCap = 120;  // +/-60 us; bounded startup-threshold test only

inline void apply_low_drive_bench_profile(Config& config) {
  config.fw_major = 1;
  config.fw_minor = kLowDriveBenchMinor;
  config.deadzone_comp_permille = 0;
  config.ff_permille_per_mps = 2000;
  config.max_effort_permille = kLowDriveBenchEffortCap;
  config.stall_effort_permille = kLowDriveBenchEffortCap;
  config.close_speed_loop = false;  // MT6701 scale has not been accepted.
}

inline void apply_threshold_bench_profile(Config& config) {
  apply_low_drive_bench_profile(config);
  config.fw_minor = kThresholdBenchMinor;
  config.max_effort_permille = kThresholdBenchEffortCap;
  config.stall_effort_permille = kThresholdBenchEffortCap;
}

// Ứng viên chạy thử có giám sát; chưa phải bản nghiệm thu hoặc tự đỗ.
// Giới hạn quanh trung tính +/-45 us; chưa nghiệm thu chiều lùi hoặc khởi động có tải.
inline void apply_supervised_candidate_profile(Config& config) {
  apply_low_drive_bench_profile(config);
  config.fw_minor = 8;
  config.max_speed_mm_s = 45;
  config.max_effort_permille = 90;
  config.stall_effort_permille = 90;
  config.max_validity_ms = 150;
  config.require_speed_feedback = true;
}
}  // namespace ap

namespace ap {
// Một nhịp tiến trên sàn có người giám sát. MT chỉ ghi, không điều chỉnh ga theo số đo.
inline void apply_ground_trial_profile(Config& config) {
  apply_threshold_bench_profile(config);
  config.fw_minor = 9;
  config.max_speed_mm_s = 60;
  config.max_validity_ms = 150;
  config.max_motion_ms = 300;
  config.require_speed_feedback = false;
  config.require_trace_recording = true;
}

// Chạy một đoạn theo mốc C1 do host giám sát; bo vẫn tự kết thúc trong 3 giây.
inline void apply_distance_trial_profile(Config& config) {
  apply_ground_trial_profile(config);
  config.fw_minor = 10;
  config.max_speed_mm_s = 100;
  config.max_effort_permille = 200;
  config.stall_effort_permille = 200;
  config.max_motion_ms = 3000;
}
}  // namespace ap
