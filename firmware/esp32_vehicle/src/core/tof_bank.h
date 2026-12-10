// Bốn cảm biến khoảng cách VL53L1X (thêm 30/11/2026): số đo mới nhất, tuổi số đo, mặt nạ hợp lệ cho telemetry.
// C++17 thuần, không Arduino: test trên máy tính bằng test/host. main.cpp đọc cảm biến (thư viện Pololu) và gọi sample().
//
// Chỉ số 0..3 là kênh dây 0x30..0x33, giữ nguyên trong tof_mm[0..3] trên dây. Phía laptop đổi sang thứ tự logic
// trước/sau/trái/phải bằng configs/tof_channels.json (logical_to_wire = [3,2,0,1]); tên chân cũ không xác định hướng gá.
// Một số đo chỉ hợp lệ khi: cảm biến khởi tạo được, lần đọc gần nhất có trạng thái "range valid", còn mới (≤ stale_ms)
// và trong tầm (0 < mm ≤ max_mm). "Không có vật trong tầm" (tín hiệu yếu, ngoài tầm) là KHÔNG HỢP LỆ, không phải
// "trống": laptop không được coi hướng đó là an toàn.
#pragma once

#include <cstdint>

#include "protocol.h"

namespace ap {

struct Inputs;

struct TofConfig {
  int32_t stale_ms = 200;          // đo 50 ms một lần; quá 200 ms không có số mới thì coi như mất
  int32_t max_mm = 4000;           // VL53L1X đo tối đa ≈ 4 m (chế độ dài); chế độ ngắn ≈ 1,3 m
};

class TofBank {
 public:
  void begin(const TofConfig& config);
  void set_present(int index, bool present);
  // Một lần đọc xong: `ok` = I²C thành công và trạng thái đo hợp lệ; `mm` = khoảng cách.
  void sample(int index, uint32_t now_ms, bool ok, int32_t mm);
  // Độc lập health khởi tạo/giao tiếp/kết quả mới với range hợp lệ (ngoài tầm vẫn có thể healthy).
  void sample_status(int index, uint32_t now_ms, bool healthy, bool valid, int32_t mm);
  // Ghi tof_valid_mask và tof_mm vào `in` theo thời điểm `now_ms`.
  void fill(uint32_t now_ms, Inputs* in) const;

  bool present(int index) const;
  uint32_t errors(int index) const;

 private:
  struct Slot {
    bool present = false;
    bool ok = false;
    bool healthy = false;
    bool has_sample = false;
    uint32_t at_ms = 0;
    int32_t mm = 0;
    uint32_t errors = 0;
  };
  static bool in_range(int index) { return index >= 0 && index < kNumTof; }

  TofConfig cfg_{};
  Slot slots_[kNumTof] = {};
};

}  // namespace ap
