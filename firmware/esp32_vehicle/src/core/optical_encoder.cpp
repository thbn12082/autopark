#include "optical_encoder.h"

namespace ap {

bool OpticalSpeedEstimator::begin(const OpticalSpeedConfig& config, const OpticalSnapshot& initial) {
  cfg_ = config;
  const bool channels_ok =
      (cfg_.channels == 2 && cfg_.idle_sign == 0) ||
      (cfg_.channels == 1 && cfg_.direction == 1 && cfg_.idle_sign >= 0 && cfg_.idle_sign <= 1);
  configured_ = channels_ok && cfg_.um_per_rev > 0 && cfg_.edges_per_rev > 0 &&
                (cfg_.direction == 1 || cfg_.direction == -1) && cfg_.min_stale_us > 0 &&
                cfg_.max_stale_us >= cfg_.min_stale_us && cfg_.max_stale_us <= OpticalQuadratureCounter::kMaxPeriodUs;
  held_sign_ = 0;
  last_counts_ = initial.counts;
  total_counts_ = 0;
  invalid_transitions_ = initial.invalid_transitions;
  faulted_ = initial.faulted;
  speed_mm_s_ = 0;
  valid_ = false;
  return configured_;
}

void OpticalSpeedEstimator::update(uint64_t now_us, const OpticalSnapshot& sample, int8_t command_sign) {
  valid_ = false;
  speed_mm_s_ = 0;
  if (!configured_) {
    return;
  }
  if (cfg_.channels == 1) {
    update_single(now_us, sample, command_sign);
    return;
  }
  // Hiệu modular uint32_t rồi chuyển dấu một cách có xác định. Hai lần snapshot kề nhau cách ~10 ms,
  // không thể đi nửa không gian bộ đếm. Trong bộ đếm, số đếm đóng băng tại lỗi đầu tiên.
  const uint32_t delta = sample.counts - last_counts_;
  last_counts_ = sample.counts;
  total_counts_ += delta <= INT32_MAX ? static_cast<int64_t>(delta) : static_cast<int64_t>(delta) - (INT64_C(1) << 32);
  invalid_transitions_ = sample.invalid_transitions;
  faulted_ = faulted_ || sample.faulted || sample.invalid_transitions != 0;
  if (faulted_ || !sample.qualified || sample.period_count == 0 || sample.period_count > OpticalQuadratureCounter::kPeriods ||
      sample.period_sum_us == 0 || now_us < sample.last_edge_us || (sample.edge_direction != 1 && sample.edge_direction != -1)) {
    return;
  }
  const uint64_t age = now_us - sample.last_edge_us;
  const uint64_t avg_period = sample.period_sum_us / sample.period_count;
  // Khi giảm tốc và chưa đến cạnh tiếp: ước lượng không lớn hơn quãng 1 cạnh / thời gian chờ cạnh.
  // Hết khoảng chờ thích nghi (3 chu kỳ, kẹp [120 ms, 1 s]) thì báo *không có số đo*, không tự báo đứng yên.
  uint64_t stale = avg_period * 3u;
  if (stale < cfg_.min_stale_us) stale = cfg_.min_stale_us;
  if (stale > cfg_.max_stale_us) stale = cfg_.max_stale_us;
  if (age >= stale) {
    return;
  }
  const uint64_t waited = age * sample.period_count;
  const uint64_t period_sum = waited > sample.period_sum_us ? waited : sample.period_sum_us;
  // µm / µs × 1000 = mm/s. Dùng trung bình tối đa 4 khoảng cạnh để giảm lượng tử/nhiễu do lệch pha/sọc.
  const int64_t speed = static_cast<int64_t>(cfg_.um_per_rev) * 1000 * sample.period_count /
                        (static_cast<int64_t>(cfg_.edges_per_rev) * static_cast<int64_t>(period_sum));
  speed_mm_s_ = static_cast<int32_t>(speed > 32767 ? 32767 : speed) * sample.edge_direction * cfg_.direction;
  valid_ = true;
}

// Một kênh: số đếm không dấu; dấu lấy từ lệnh (giữ dấu khác 0 gần nhất), hoặc idle_sign khi chưa từng có lệnh.
void OpticalSpeedEstimator::update_single(uint64_t now_us, const OpticalSnapshot& sample, int8_t command_sign) {
  if (command_sign > 0) {
    held_sign_ = 1;
  } else if (command_sign < 0) {
    held_sign_ = -1;
  }
  const int8_t sign = held_sign_ != 0 ? held_sign_ : cfg_.idle_sign;
  const uint32_t delta = sample.counts - last_counts_;
  last_counts_ = sample.counts;
  if (delta <= INT32_MAX) {                 // một kênh chỉ đếm lên; hiệu "âm" chỉ có khi snapshot hỏng
    total_counts_ += static_cast<int64_t>(delta) * sign;
  }
  invalid_transitions_ = sample.invalid_transitions;
  faulted_ = faulted_ || sample.faulted || sample.invalid_transitions != 0 || delta > INT32_MAX;
  if (faulted_ || sign == 0 || !sample.qualified || sample.period_count == 0 ||
      sample.period_count > OpticalEdgeCounter::kPeriods || sample.period_sum_us == 0 || now_us < sample.last_edge_us ||
      sample.edge_direction != 1) {
    return;
  }
  const uint64_t age = now_us - sample.last_edge_us;
  const uint64_t avg_period = sample.period_sum_us / sample.period_count;
  uint64_t stale = avg_period * 3u;
  if (stale < cfg_.min_stale_us) stale = cfg_.min_stale_us;
  if (stale > cfg_.max_stale_us) stale = cfg_.max_stale_us;
  if (age >= stale) {
    return;
  }
  const uint64_t waited = age * sample.period_count;
  const uint64_t period_sum = waited > sample.period_sum_us ? waited : sample.period_sum_us;
  const int64_t speed = static_cast<int64_t>(cfg_.um_per_rev) * 1000 * sample.period_count /
                        (static_cast<int64_t>(cfg_.edges_per_rev) * static_cast<int64_t>(period_sum));
  speed_mm_s_ = static_cast<int32_t>(speed > 32767 ? 32767 : speed) * sign;
  valid_ = true;
}

int64_t OpticalSpeedEstimator::distance_um() const {
  return configured_ ? total_counts_ * cfg_.um_per_rev / cfg_.edges_per_rev * cfg_.direction : 0;
}

}  // namespace ap
