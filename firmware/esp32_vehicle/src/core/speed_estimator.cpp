#include "speed_estimator.h"

namespace ap {

namespace {
int32_t clamp_window(int32_t n) {
  return n < 1 ? 1 : (n > SpeedEstimator::kMaxWindow ? SpeedEstimator::kMaxWindow : n);
}
}  // namespace

void SpeedEstimator::begin(const SpeedEstimatorConfig& config) {
  cfg_ = config;
  cfg_.window_samples = clamp_window(cfg_.window_samples);
  cfg_.direction = cfg_.direction < 0 ? -1 : 1;
  has_last_ = false;
  total_counts_ = 0;
  failures_ = 0;
  read_errors_ = 0;
  glitches_ = 0;
  count_ = 0;
  head_ = 0;
  speed_mm_s_ = 0;
}

void SpeedEstimator::restart_window(uint32_t now_ms) {
  count_ = 0;
  head_ = 0;
  speed_mm_s_ = 0;
  push(now_ms);
}

void SpeedEstimator::push(uint32_t now_ms) {
  const int size = cfg_.window_samples + 1;
  times_[head_] = now_ms;
  marks_[head_] = total_counts_;
  head_ = (head_ + 1) % size;
  if (count_ < size) {
    ++count_;
  }
  if (count_ < size) {
    speed_mm_s_ = 0;
    return;
  }
  const int newest = (head_ + size - 1) % size;
  const int oldest = head_;                      // cửa sổ đầy: vị trí ghi tiếp theo đang giữ mẫu cũ nhất
  const int32_t dt = static_cast<int32_t>(times_[newest] - times_[oldest]);
  if (dt <= 0) {
    speed_mm_s_ = 0;
    return;
  }
  // µm / ms = mm / s
  const int64_t um = (marks_[newest] - marks_[oldest]) * cfg_.um_per_rev / kCountsPerRev * cfg_.direction;
  const int64_t v = um / dt;
  speed_mm_s_ = static_cast<int32_t>(v > 32767 ? 32767 : (v < -32767 ? -32767 : v));
}

void SpeedEstimator::update(uint32_t now_ms, bool ok, uint16_t raw) {
  if (!ok) {
    ++read_errors_;
    if (++failures_ > cfg_.max_failures) {
      count_ = 0;                                // báo không hợp lệ tới khi đủ cửa sổ mới
      head_ = 0;
      speed_mm_s_ = 0;
      has_last_ = false;                         // mẫu sau là điểm nối vòng mới (không cộng bước nhảy)
    }
    return;
  }
  failures_ = 0;
  raw &= static_cast<uint16_t>(kCountsPerRev - 1);
  if (!has_last_) {
    has_last_ = true;
    last_raw_ = raw;
    last_ms_ = now_ms;
    restart_window(now_ms);
    return;
  }
  int32_t delta = static_cast<int32_t>(raw) - static_cast<int32_t>(last_raw_);
  if (delta >= kCountsPerRev / 2) {
    delta -= kCountsPerRev;
  } else if (delta < -kCountsPerRev / 2) {
    delta += kCountsPerRev;
  }
  const bool gap = static_cast<int32_t>(now_ms - last_ms_) > cfg_.max_gap_ms;
  last_raw_ = raw;
  last_ms_ = now_ms;
  if (delta > cfg_.max_counts_per_sample || delta < -cfg_.max_counts_per_sample) {
    ++glitches_;                                 // nhảy vô lý: không cộng, đo lại từ đây
    restart_window(now_ms);
    return;
  }
  total_counts_ += delta;
  if (gap) {
    restart_window(now_ms);                      // quãng đường vẫn cộng, tốc độ tính lại từ đầu
    return;
  }
  push(now_ms);
}

bool SpeedEstimator::valid() const {
  return has_last_ && failures_ <= cfg_.max_failures && count_ == cfg_.window_samples + 1;
}

int64_t SpeedEstimator::distance_um() const {
  return total_counts_ * cfg_.um_per_rev / kCountsPerRev * cfg_.direction;
}

}  // namespace ap
