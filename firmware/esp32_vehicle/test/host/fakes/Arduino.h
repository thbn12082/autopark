#pragma once
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <deque>
#include <vector>
#include <algorithm>
using portMUX_TYPE=int;
#define portMUX_INITIALIZER_UNLOCKED 0
#define portENTER_CRITICAL(x) ((void)(x))
#define portEXIT_CRITICAL(x) ((void)(x))
#define portENTER_CRITICAL_ISR(x) ((void)(x))
#define portEXIT_CRITICAL_ISR(x) ((void)(x))
#define ARDUINO_ISR_ATTR
#define CHANGE 3
inline void (*fake_isr)()=nullptr;
inline void attachInterrupt(uint8_t, void(*fn)(), int) {fake_isr=fn;}
struct FakeSerial {
  std::deque<uint8_t> rx;
  std::vector<uint8_t> tx;
  unsigned calls=0;
  bool connected=true, stalled_until_probe=false;
  unsigned connection_probes=0, discarded_when_disconnected=0;
  explicit operator bool() {
    ++connection_probes;
    // Mô hình HWCDC: kiểm trạng thái kích lại đường IN khi USB cần nối lại.
    if(stalled_until_probe){stalled_until_probe=false;connected=true;}
    return connected;
  }
  int available() const {return static_cast<int>(rx.size());}
  int read() {if(rx.empty())return -1;auto b=rx.front();rx.pop_front();return b;}
  int availableForWrite() const {return stalled_until_probe?0:7;}
  size_t write(const uint8_t* p,size_t n) {
    // HWCDC có thể nhận vào FIFO khi mất liên kết; không coi đó là byte đã tới host.
    if(!connected){discarded_when_disconnected+=static_cast<unsigned>(n);return n;}
    // Xen kẽ không ghi được / ghi một phần: exporter phải giữ nguyên cursor.
    if(++calls%4==0)return 0;
    n=std::min(n,size_t(1+calls%3));tx.insert(tx.end(),p,p+n);return n;
  }
};
inline FakeSerial Serial;
