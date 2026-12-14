// Tốc độ và quãng đường từ góc trục đo bằng MT6701 (thêm 30/11/2026). C++17 thuần, không Arduino: test trên máy tính
// bằng test/host. main.cpp đọc góc 14 bit qua I²C mỗi chu kỳ 10 ms rồi gọi update().
//
//   góc 0..16383 ──► nối vòng (hiệu ngắn nhất, |Δ| < nửa vòng) ──► tổng số đếm (int64)
//                    ├── quãng đường = tổng × um_per_rev / 16384 × chiều
//                    └── tốc độ = Δ quãng đường / Δ thời gian trên cửa sổ window_samples mẫu gần nhất
//
// Bước nhảy quá max_counts_per_sample bị loại và làm cửa sổ bắt đầu lại, không cộng quãng đường. Khoảng hở quá
// max_gap_ms cũng khởi động lại cửa sổ tốc độ, nhưng vẫn cộng bước góc hợp lệ vào quãng đường. Đọc lỗi liên tiếp quá
// max_failures thì valid() = false cho tới khi cửa sổ đầy lại; ít lỗi hơn giữ cửa sổ và số đo gần nhất.
//
// Giới hạn: lấy mẫu 100 Hz nên trục đo phải quay chậm hơn nửa vòng mỗi 10 ms (< 50 vòng/s): gắn ở trục bánh hoặc trục
// truyền động, KHÔNG gắn ở trục động cơ. um_per_rev (µm mỗi vòng trục) CHƯA ĐO: mặc định là chu vi lốp Ø 74 mm, đúng
// khi nam châm gắn đồng trục với bánh.
#pragma once

#include <cstdint>

namespace ap {

struct SpeedEstimatorConfig {
  int32_t um_per_rev = 232478;            // π × 74 mm (lốp đo 24/11/2026), khi gắn ở trục bánh. CHƯA ĐO trên xe.
  int32_t direction = 1;                  // +1 / -1: dấu để xe tiến cho tốc độ dương
  int32_t window_samples = 5;             // số khoảng mẫu dùng để tính tốc độ (5 × 10 ms = 50 ms)
  int32_t max_counts_per_sample = 4096;   // > 1/4 vòng giữa hai mẫu coi là nhiễu đọc (≈ 4,6 m/s ở trục bánh)
  int32_t max_failures = 3;               // đọc lỗi liên tiếp quá số này: báo không hợp lệ
  int32_t max_gap_ms = 50;                // hai mẫu tốt cách nhau lâu hơn: bỏ cửa sổ cũ
};

class SpeedEstimator {
 public:
  static constexpr int32_t kCountsPerRev = 16384;
  static constexpr int kMaxWindow = 16;

  void begin(const SpeedEstimatorConfig& config);
  // `ok` = đọc I²C thành công; `raw` = góc 14 bit (0..16383) khi ok.
  void update(uint32_t now_ms, bool ok, uint16_t raw);

  bool valid() const;
  int32_t speed_mm_s() const { return speed_mm_s_; }
  int64_t distance_um() const;
  int64_t counts() const { return total_counts_; }
  uint32_t read_errors() const { return read_errors_; }
  uint32_t glitches() const { return glitches_; }

 private:
  void restart_window(uint32_t now_ms);
  void push(uint32_t now_ms);

  SpeedEstimatorConfig cfg_{};
  bool has_last_ = false;
  uint16_t last_raw_ = 0;
  uint32_t last_ms_ = 0;
  int64_t total_counts_ = 0;
  int32_t failures_ = 0;
  uint32_t read_errors_ = 0;
  uint32_t glitches_ = 0;
  uint32_t times_[kMaxWindow + 1] = {};
  int64_t marks_[kMaxWindow + 1] = {};
  int count_ = 0;          // số mẫu đang có trong cửa sổ (tối đa window_samples + 1)
  int head_ = 0;           // vị trí ghi mẫu tiếp theo
  int32_t speed_mm_s_ = 0;
};

}  // namespace ap
