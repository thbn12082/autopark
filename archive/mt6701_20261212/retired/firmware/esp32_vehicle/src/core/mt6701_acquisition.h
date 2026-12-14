// Tiền xử lý góc ở 1 kHz trước khi giảm về nhịp điều khiển 100 Hz.
// Không nhận trạng thái ARM/STOP hoặc dấu lệnh: chuyển động lùi thật vẫn được giữ.
#pragma once
#include <cstdint>

namespace ap {
class Mt6701Acquisition {
 public:
  static constexpr int kWindow = 10;

  void update(uint64_t now_us, bool transport_ok, uint8_t hi, uint8_t lo) {
    // Đã bắt được FFFF giữa hai góc gần nhau dù Wire báo đủ byte. Từ này
    // được coi là nghi ngờ và báo mất số đo; góc hợp lệ 16383 (FFFC) vẫn nhận.
    if (!transport_ok || (hi == 255 && lo == 255)) {
      ++read_errors_; reset_window(); return;
    }
    const uint16_t raw = static_cast<uint16_t>((static_cast<uint16_t>(hi) << 6) | (lo >> 2));
    if (has_last_) {
      if (now_us <= last_us_ || now_us-last_us_ < 500 || now_us-last_us_ > 1500) {
        ++timing_errors_; reset_window();
      } else {
        int32_t delta = static_cast<int32_t>(raw)-last_raw_;
        if (delta >= 8192) delta -= 16384;
        if (delta < -8192) delta += 16384;
        // Cận rộng 8 vòng/s + 32 count nhiễu: vượt xa ngưỡng vận tốc thử.
        // Áp ở 1 ms để bắt bước góc lỗi trước khi lấy trung bình; không kẹp vận tốc.
        const int32_t limit = static_cast<int32_t>((now_us-last_us_)*131072/1000000)+32;
        if (delta > limit || delta < -limit) {
          ++glitches_; reset_window(); return;
        }
        unwrapped_ += delta;
      }
    }
    if (!has_last_) { unwrapped_=raw; has_last_=true; }
    last_raw_=raw;last_us_=now_us;
    angles_[head_]=unwrapped_;times_[head_]=now_us;
    head_=(head_+1)%kWindow;
    if (count_<kWindow)++count_;
    valid_=count_==kWindow;
    if (!valid_)return;
    int64_t sum=0;
    uint64_t age_sum=0;
    for(int i=0;i<kWindow;++i) {sum+=angles_[i];age_sum+=now_us-times_[i];}
    const int64_t mean=sum>=0?(sum+kWindow/2)/kWindow:-((-sum+kWindow/2)/kWindow);
    int64_t wrapped=mean%16384;
    if(wrapped<0)wrapped+=16384;
    raw_=static_cast<uint16_t>(wrapped);
    sample_us_=now_us-age_sum/kWindow;
  }

  bool valid() const {return valid_;}
  uint16_t raw() const {return raw_;}
  uint64_t sample_us() const {return sample_us_;}
  uint32_t errors() const {return read_errors_+glitches_+timing_errors_;}
  uint32_t read_errors() const {return read_errors_;}
  uint32_t glitches() const {return glitches_;}
  uint32_t timing_errors() const {return timing_errors_;}

 private:
  void reset_window() {has_last_=false;valid_=false;count_=head_=0;}
  int64_t angles_[kWindow]={},unwrapped_=0;
  uint64_t times_[kWindow]={},last_us_=0,sample_us_=0;
  uint16_t last_raw_=0,raw_=0;
  int count_=0,head_=0;
  bool has_last_=false,valid_=false;
  uint32_t read_errors_=0,glitches_=0,timing_errors_=0;
};
} // namespace ap
