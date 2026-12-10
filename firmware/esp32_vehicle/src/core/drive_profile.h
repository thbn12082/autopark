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
}  // namespace ap
