#pragma once
#include <cstdint>

namespace ap {
// Chuyển mốc MCPWM APB 80 MHz sang esp_timer; không dùng thời điểm vào ISR
// làm thời điểm cạnh. CAP1 phần mềm lấy mốc tham chiếu trong khoảng [before,after].
inline bool capture_time_us(uint32_t edge, uint32_t reference,
                            uint64_t before, uint64_t after, uint64_t& result) {
  if (after < before || after-before > 4) return false;
  const uint32_t ticks=reference-edge;  // modulo 2^32, kể cả lúc counter tràn
  if (ticks > 800000) return false;     // quá 10 ms: không tin cạnh còn nguyên
  const uint64_t age=(static_cast<uint64_t>(ticks)+40)/80;
  const uint64_t middle=before+(after-before)/2;
  if (middle < age) return false;
  result=middle-age;
  return true;
}
}
