#include "tof_bank.h"

#include "vehicle_core.h"

namespace ap {

void TofBank::begin(const TofConfig& config) {
  cfg_ = config;
  for (Slot& slot : slots_) {
    slot = Slot{};
  }
}

void TofBank::set_present(int index, bool present) {
  if (in_range(index)) {
    if (slots_[index].present != present) slots_[index] = Slot{};
    slots_[index].present = present;
  }
}

void TofBank::sample(int index, uint32_t now_ms, bool ok, int32_t mm) {
  sample_status(index, now_ms, ok, ok, mm);
}

void TofBank::sample_status(int index, uint32_t now_ms, bool healthy, bool valid, int32_t mm) {
  if (!in_range(index)) {
    return;
  }
  Slot& slot = slots_[index];
  slot.has_sample = true;
  slot.at_ms = now_ms;
  slot.healthy = healthy;
  slot.ok = healthy && valid && mm > 0 && mm <= cfg_.max_mm;
  slot.mm = slot.ok ? mm : 0;
  if (!healthy) {
    ++slot.errors;
  }
}

void TofBank::fill(uint32_t now_ms, Inputs* in) const {
  in->tof_valid_mask = 0;
  in->tof_healthy_mask = 0;
  for (int k = 0; k < kNumTof; ++k) {
    const Slot& slot = slots_[k];
    const int32_t age = static_cast<int32_t>(now_ms - slot.at_ms);
    const bool fresh = slot.has_sample && age >= 0 && age <= cfg_.stale_ms;
    if (slot.present && slot.healthy && fresh) {
      in->tof_healthy_mask = static_cast<uint8_t>(in->tof_healthy_mask | (1u << k));
    }
    if (slot.present && slot.ok && fresh) {
      in->tof_valid_mask = static_cast<uint8_t>(in->tof_valid_mask | (1u << k));
      in->tof_mm[k] = slot.mm;
    } else {
      in->tof_mm[k] = 0;
    }
  }
}

bool TofBank::present(int index) const { return in_range(index) && slots_[index].present; }

uint32_t TofBank::errors(int index) const { return in_range(index) ? slots_[index].errors : 0; }

}  // namespace ap
