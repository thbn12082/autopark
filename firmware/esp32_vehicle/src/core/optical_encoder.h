// Encoder quang TCRT5000. Chỉ dùng để đo thử (05/12/2026).
// - Hai kênh A/B, x4 (OpticalQuadratureCounter): đo được chiều quay, triệt rung ở mép vạch.
// - Một kênh A (OpticalEdgeCounter, 07/12/2026, cho sa bàn phẳng): đếm mọi cạnh của A, KHÔNG biết chiều;
//   bộ ước lượng lấy chiều theo dấu lệnh tốc độ của bo (xe dừng hẳn ở điểm đổi chiều, sàn phẳng không trôi ngược).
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

// Một kênh: mỗi lần A đổi mức là một cạnh (20 cặp vạch -> 40 cạnh/vòng). Không có chiều: edge_direction luôn +1.
// Cùng chính sách lỗi với bản hai kênh: cạnh quá sát nhau hoặc thời gian lùi -> chốt lỗi tới reset, không đếm bù.
// Trung bình 4 khoảng cạnh = 2 cặp vạch, nên vạch đen/trắng không đều nhau không làm tốc độ dao động theo từng cạnh.
class OpticalEdgeCounter {
 public:
  static constexpr uint32_t kMinEdgeUs = OpticalQuadratureCounter::kMinEdgeUs;
  static constexpr uint32_t kMaxPeriodUs = OpticalQuadratureCounter::kMaxPeriodUs;
  static constexpr uint8_t kPeriods = OpticalQuadratureCounter::kPeriods;

  void begin(uint8_t level, uint32_t initial_counts = 0) {
    level_ = level & 1u;
    counts_ = initial_counts;
    transitions_ = invalid_transitions_ = 0;
    last_edge_us_ = 0;
    consecutive_ = 0;
    qualified_ = faulted_ = has_edge_ = false;
    clear_periods();
  }

  // Gọi từ ISR CHANGE của kênh A. Xung ngắt lặp lại với mức không đổi không phải cạnh nên bỏ qua.
  AP_OPTICAL_ISR_INLINE void observe(uint8_t level, uint64_t now_us) {
    level &= 1u;
    if (level == level_ || faulted_) {
      return;
    }
    const uint64_t dt = now_us - last_edge_us_;
    if (has_edge_ && (now_us < last_edge_us_ || dt < kMinEdgeUs)) {
      ++invalid_transitions_;
      faulted_ = true;
      return;
    }
    level_ = level;
    ++counts_;
    ++transitions_;
    if (!has_edge_ || dt > kMaxPeriodUs) {
      clear_periods();
      consecutive_ = 1;
      qualified_ = false;                 // sau khoảng nghỉ dài: phải có lại bốn cạnh liền mới báo tốc độ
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
    last_edge_us_ = now_us;
    has_edge_ = true;
  }

  OpticalSnapshot snapshot() const {
    return OpticalSnapshot{counts_, transitions_, invalid_transitions_, last_edge_us_, period_sum_us_, period_count_,
                           static_cast<int8_t>(has_edge_ ? 1 : 0), qualified_, faulted_};
  }

 private:
  AP_OPTICAL_ISR_INLINE void clear_periods() {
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
  uint8_t level_ = 0;
  uint8_t consecutive_ = 0;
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
  // Một kênh (07/12/2026): edges_per_rev = 40 và direction phải là +1 (chiều lấy từ lệnh, không từ tín hiệu).
  uint8_t channels = 2;
  // Một kênh, khi chưa từng có lệnh chạy (bản chỉ đo, đẩy xe bằng tay): +1 = coi là tiến; 0 = không báo tốc độ.
  int8_t idle_sign = 0;
};

class OpticalSpeedEstimator {
 public:
  bool begin(const OpticalSpeedConfig& config, const OpticalSnapshot& initial = {});
  // `command_sign`: dấu lệnh tốc độ của bo ở chu kỳ này (+1 tiến, −1 lùi, 0 dừng). Chỉ dùng ở chế độ một kênh:
  // giữ dấu khác 0 gần nhất, để lúc phanh về 0 vẫn tính đúng chiều cho tới khi bánh dừng.
  void update(uint64_t now_us, const OpticalSnapshot& sample, int8_t command_sign = 0);

  bool valid() const { return valid_; }
  bool faulted() const { return faulted_; }
  int32_t speed_mm_s() const { return speed_mm_s_; }
  int64_t distance_um() const;
  int64_t counts() const { return total_counts_; }
  uint32_t invalid_transitions() const { return invalid_transitions_; }

 private:
  void update_single(uint64_t now_us, const OpticalSnapshot& sample, int8_t command_sign);

  OpticalSpeedConfig cfg_{};
  uint32_t last_counts_ = 0;
  int64_t total_counts_ = 0;
  uint32_t invalid_transitions_ = 0;
  int8_t held_sign_ = 0;
  bool configured_ = false;
  bool valid_ = false;
  bool faulted_ = false;
  int32_t speed_mm_s_ = 0;
};

}  // namespace ap
