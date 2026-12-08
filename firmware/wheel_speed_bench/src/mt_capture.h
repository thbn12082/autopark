// Raw MT6701 capture for the finite wheel-speed bench.
#pragma once
#include <Arduino.h>
#include <Wire.h>

namespace mt_capture {
constexpr uint8_t kAddress = 0x06;
constexpr uint32_t kPeriodUs = 10000;
constexpr size_t kCapacity = 400;
constexpr int32_t kStillLimit = 91;  // Two degrees at 14-bit resolution.

struct Reading {
  uint32_t time_us;
  uint32_t duration_us;
  int32_t raw;
  uint8_t error;
};
Reading readings[kCapacity];
size_t count = 0;
uint32_t errors = 0, overflow = 0, next_us = 0, origin_us = 0;
uint32_t last_good_us = 0, still_since_us = 0;
uint16_t latest = 0, anchor = 0;
bool have_angle = false, recording = false;
uint32_t log_index = 0;

int32_t angle_delta(uint16_t value, uint16_t reference) {
  return (static_cast<int32_t>(value) - reference + 8192 + 16384) % 16384 - 8192;
}

bool begin() {
  const bool result = Wire1.begin(8, 9, 100000);
  Wire1.setTimeOut(5);
  return result;
}

void poll() {
  const uint32_t before = static_cast<uint32_t>(esp_timer_get_time());
  if (static_cast<int32_t>(before - next_us) < 0) return;
  next_us = before + kPeriodUs;
  Wire1.beginTransmission(kAddress);
  Wire1.write(0x03);
  uint8_t error = Wire1.endTransmission(false);
  uint16_t angle = 0;
  if (!error) {
    if (Wire1.requestFrom(kAddress, static_cast<uint8_t>(2)) != 2) {
      error = 10;
      while (Wire1.available()) Wire1.read();
    } else {
      const uint8_t high = Wire1.read(), low = Wire1.read();
      angle = (static_cast<uint16_t>(high) << 6) | (low >> 2);
    }
  }
  const uint32_t after = static_cast<uint32_t>(esp_timer_get_time());
  if (error) {
    have_angle = false;
    still_since_us = after;
  } else {
    if (!have_angle || abs(angle_delta(angle, anchor)) > kStillLimit) {
      anchor = angle;
      still_since_us = after;
    }
    latest = angle;
    have_angle = true;
    last_good_us = after;
  }
  if (recording) {
    if (error) ++errors;
    if (count < kCapacity) {
      readings[count++] = {before - origin_us, after - before,
                           error ? -1 : static_cast<int32_t>(angle), error};
    } else {
      ++overflow;
    }
  }
}

bool still() {
  const uint32_t now = static_cast<uint32_t>(esp_timer_get_time());
  return have_angle && now - last_good_us < 50000 &&
         now - still_since_us >= 2000000;
}

void start(uint32_t origin) {
  count = errors = overflow = log_index = 0;
  origin_us = origin;
  recording = true;
  next_us = origin;  // First sample follows the RMT start.
}

void finish() { recording = false; }

void print_status() {
  Serial.printf("MT_HEALTH raw=%d fresh=%u still=%u\n",
                have_angle ? latest : -1, have_angle, still());
}

bool print_capture() {
  for (unsigned i = 0; i < 4 && log_index < count; ++i, ++log_index) {
    const Reading& r = readings[log_index];
    Serial.printf("MT_SAMPLE index=%lu t_us=%lu duration_us=%lu raw=%ld error=%u\n",
                  static_cast<unsigned long>(log_index),
                  static_cast<unsigned long>(r.time_us),
                  static_cast<unsigned long>(r.duration_us),
                  static_cast<long>(r.raw), r.error);
  }
  if (log_index != count) return false;
  Serial.printf("MT_CAPTURE_END samples=%lu errors=%lu overflow=%lu\n",
                static_cast<unsigned long>(count),
                static_cast<unsigned long>(errors),
                static_cast<unsigned long>(overflow));
  return true;
}
}  // namespace mt_capture
