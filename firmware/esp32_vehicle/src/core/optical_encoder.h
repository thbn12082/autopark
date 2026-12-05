// Encoder quang A/B hai kênh, x4. Chỉ dùng để đo thử (TCRT5000, 05/12/2026).
// Không coi không có cạnh là bằng chứng bánh đứng yên: dây hở hoặc mắt thu bị che cũng cho mức logic cố định.
// Bộ đếm/ISR không cấp phát, không chia, số đếm uint32_t quay vòng. Snapshot phải lấy khi đã khóa bộ đếm.
#pragma once

#include <cstdint>

namespace ap {

// Đọc đồng thời A/B: bit 1 = A, bit 0 = B. Thuận mặc định 00→01→11→10→00.
// Đảo dấu trong config sau thử tay nếu hướng này không phải chiều tiến.
struct OpticalSnapshot {
  uint32_t counts = 0;
  uint32_t transitions = 0;
  uint32_t invalid_transitions = 0;
  uint64_t last_edge_us = 0;
  uint32_t period_sum_us = 0;
  uint8_t period_count = 0;
  int8_t edge_direction = 0;
  bool qualified = false;
  bool faulted = false;
};

#if defined(__GNUC__)
#define AP_OPTICAL_ISR_INLINE inline __attribute__((always_inline))
#else
#define AP_OPTICAL_ISR_INLINE inline
#endif

class OpticalQuadratureCounter {
 public:
  // 0,5 ms/cạnh: 80 cạnh/vòng với lốp 74 mm tương đương ~5,8 m/s, vượt xa tốc độ tối đa xe mô hình 0,3 m/s.
  // Xem đây là ngưỡng loại nhiễu rộng của bản đo thử, KHÔNG phải giới hạn tốc độ an toàn đã đo.
  static constexpr uint32_t kMinEdgeUs = 500;
  static constexpr uint32_t kMaxPeriodUs = 1000000;
  static constexpr uint8_t kPeriods = 4;

  void begin(uint8_t state, uint32_t initial_counts = 0) {
    state_ = state & 3u;
    counts_ = initial_counts;
    transitions_ = invalid_transitions_ = 0;
    last_edge_us_ = 0;
    direction_ = 0;
    consecutive_ = 0;
    qualified_ = faulted_ = has_edge_ = false;
    clear_periods();
  }

  // Gọi từ ISR CHANGE của hai GPIO, cùng một critical section, dùng đọc thanh ghi cho cả A/B.
  // Nếu bỏ lỡ trạng thái (hai bit đổi cùng lúc), cạnh quá nhanh hoặc thời gian sai: chốt lỗi tới reset;
  // không đoán chiều/đếm bù. Một xung ISR lặp lại với trạng thái không đổi không phải cạnh nên bỏ qua.
  AP_OPTICAL_ISR_INLINE void observe(uint8_t state, uint64_t now_us) {
    state &= 3u;
    const uint8_t changed = state_ ^ state;
    if (changed == 0 || faulted_) {
      return;
    }
    const uint64_t dt = now_us - last_edge_us_;
    if (changed == 3u || (has_edge_ && (now_us < last_edge_us_ || dt < kMinEdgeUs))) {
      ++invalid_transitions_;
      faulted_ = true;
      return;
    }
    const int8_t direction = ((state_ >> 1u) ^ (state & 1u)) != 0 ? 1 : -1;
    state_ = state;
    counts_ += direction > 0 ? 1u : UINT32_MAX;
    ++transitions_;
    if (!has_edge_ || direction != direction_ || dt > kMaxPeriodUs) {
      clear_periods();
      consecutive_ = 1;
      // Sau đổi chiều / khoảng nghỉ dài, phải chứng minh chuỗi đủ bốn cạnh hợp lệ mới báo tốc độ lại.
      qualified_ = false;
    } else {
      if (consecutive_ < 4) {
        ++consecutive_;
      }
      const uint32_t period = static_cast<uint32_t>(dt);
      if (period_count_ == kPeriods) {
        period_sum_us_ -= periods_[period_head_];
      } else {
        ++period_count_;
      }
      periods_[period_head_] = period;
      period_sum_us_ += period;
      period_head_ = (period_head_ + 1u) & (kPeriods - 1u);
      qualified_ = consecutive_ >= 4;
    }
    direction_ = direction;
    last_edge_us_ = now_us;
    has_edge_ = true;
  }

  OpticalSnapshot snapshot() const {
    return OpticalSnapshot{counts_, transitions_, invalid_transitions_, last_edge_us_, period_sum_us_, period_count_,
                           direction_, qualified_, faulted_};
  }

 private:
  AP_OPTICAL_ISR_INLINE void clear_periods() {
    // Bỏ bộ đệm cũ bằng chỉ số/độ dài, không cần xóa từng phần tử từ ISR.
    period_sum_us_ = 0;
    period_count_ = 0;
    period_head_ = 0;
  }

  uint32_t counts_ = 0;
  uint32_t transitions_ = 0;
  uint32_t invalid_transitions_ = 0;
  uint64_t last_edge_us_ = 0;
  uint32_t periods_[kPeriods] = {};
  uint32_t period_sum_us_ = 0;
  uint8_t period_count_ = 0;
  uint8_t period_head_ = 0;
  uint8_t state_ = 0;
  uint8_t consecutive_ = 0;
  int8_t direction_ = 0;
  bool qualified_ = false;
  bool faulted_ = false;
  bool has_edge_ = false;
};

#undef AP_OPTICAL_ISR_INLINE

struct OpticalSpeedConfig {
  int32_t um_per_rev = 232478;     // tạm tính từ lốp Ø74 mm; PHẢI đo lại quãng đường thực
  int32_t edges_per_rev = 80;      // 20 cặp đen + trắng trên bánh; 4 cạnh/cặp của hai kênh lệch pha 90° điện
  int32_t direction = 1;           // +1 hoặc -1: kiểm chiều tiến sau lắp
  uint32_t min_stale_us = 120000;
  uint32_t max_stale_us = 1000000; // dừng lâu hoặc không thấy cạnh mới: speed_valid = false, chưa được dùng để lái
};

class OpticalSpeedEstimator {
 public:
  bool begin(const OpticalSpeedConfig& config, const OpticalSnapshot& initial = {});
  void update(uint64_t now_us, const OpticalSnapshot& sample);

  bool valid() const { return valid_; }
  bool faulted() const { return faulted_; }
  int32_t speed_mm_s() const { return speed_mm_s_; }
  int64_t distance_um() const;
  int64_t counts() const { return total_counts_; }
  uint32_t invalid_transitions() const { return invalid_transitions_; }

 private:
  OpticalSpeedConfig cfg_{};
  uint32_t last_counts_ = 0;
  int64_t total_counts_ = 0;
  uint32_t invalid_transitions_ = 0;
  bool configured_ = false;
  bool valid_ = false;
  bool faulted_ = false;
  int32_t speed_mm_s_ = 0;
};

}  // namespace ap
