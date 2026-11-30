#include "imu_bank.h"

#include <cmath>

#include "vehicle_core.h"

namespace ap {

namespace {
bool valid_axis(int8_t axis, int8_t sign) { return axis >= 0 && axis <= 2 && (sign == 1 || sign == -1); }

int32_t to_milli(float value) {
  if (!std::isfinite(value)) {
    return 0;
  }
  const double scaled = static_cast<double>(value) * 1000.0;
  const double clamped = scaled > 2.0e9 ? 2.0e9 : (scaled < -2.0e9 ? -2.0e9 : scaled);
  return static_cast<int32_t>(std::lround(clamped));
}
}  // namespace

bool ImuBank::begin(const ImuConfig& config) {
  cfg_ = config;
  const ImuAxes& a = cfg_.axes;
  ok_ = valid_axis(a.forward_axis, a.forward_sign) && valid_axis(a.left_axis, a.left_sign) &&
        valid_axis(a.up_axis, a.up_sign) && a.forward_axis != a.left_axis && a.forward_axis != a.up_axis &&
        a.left_axis != a.up_axis;
  present_ = false;
  has_gyro_ = has_accel_ = false;
  return ok_;
}

void ImuBank::gyro(uint32_t now_ms, float x, float y, float z) {
  if (!ok_) {
    return;
  }
  const float v[3] = {x, y, z};
  gyro_up_ = pick(v, cfg_.axes.up_axis, cfg_.axes.up_sign);
  gyro_ms_ = now_ms;
  has_gyro_ = std::isfinite(gyro_up_);
}

void ImuBank::accel(uint32_t now_ms, float x, float y, float z) {
  if (!ok_) {
    return;
  }
  const float v[3] = {x, y, z};
  accel_forward_ = pick(v, cfg_.axes.forward_axis, cfg_.axes.forward_sign);
  accel_left_ = pick(v, cfg_.axes.left_axis, cfg_.axes.left_sign);
  accel_ms_ = now_ms;
  has_accel_ = std::isfinite(accel_forward_) && std::isfinite(accel_left_);
}

void ImuBank::fill(uint32_t now_ms, Inputs* in) const {
  const bool gyro_fresh = has_gyro_ && static_cast<int32_t>(now_ms - gyro_ms_) <= cfg_.stale_ms;
  const bool accel_fresh = has_accel_ && static_cast<int32_t>(now_ms - accel_ms_) <= cfg_.stale_ms;
  in->imu_valid = ok_ && present_ && gyro_fresh && accel_fresh;
  if (!in->imu_valid) {
    in->gyro_z_mrad_s = in->accel_x_mm_s2 = in->accel_y_mm_s2 = 0;
    return;
  }
  in->gyro_z_mrad_s = to_milli(gyro_up_);
  in->accel_x_mm_s2 = to_milli(accel_forward_);
  in->accel_y_mm_s2 = to_milli(accel_left_);
}

}  // namespace ap
