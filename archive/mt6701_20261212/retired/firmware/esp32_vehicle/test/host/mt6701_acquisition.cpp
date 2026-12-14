// Kiểm chiều thật, nối vòng, trễ, đọc hỏng và alias; không mở phần cứng.
#include <cmath>
#include <cstdio>
#include <cstdint>
#include <initializer_list>
#include "mt6701_acquisition.h"
#include "speed_estimator.h"

int failures=0,checks=0;
#define CHECK(x) do {++checks;if(!(x)){++failures;std::printf("FAIL line %d: %s\n",__LINE__,#x);}} while(0)
void push(ap::Mt6701Acquisition& a,uint64_t t,int raw) {
  raw=(raw%16384+16384)%16384;
  a.update(t,true,static_cast<uint8_t>(raw>>6),static_cast<uint8_t>((raw&63)<<2));
}

int main() {
  for(int direction:{-1,1}) {
    ap::Mt6701Acquisition a;
    ap::SpeedEstimator est;ap::SpeedEstimatorConfig cfg;cfg.um_per_rev=220980;est.begin(cfg);
    for(int i=0;i<1000;++i) {
      push(a,static_cast<uint64_t>(i)*1000,16000+direction*i*7);
      if(i<9)CHECK(!a.valid());else CHECK(a.valid());
      if(i>=9 && i%10==9)est.update(static_cast<uint32_t>(a.sample_us()/1000),true,a.raw());
    }
    CHECK(a.errors()==0);CHECK(est.valid());CHECK(est.speed_mm_s()==direction*94);
    CHECK(est.distance_um()*direction>90000);
  }
  // Góc cực đại thật khác từ FFFF nghi ngờ; không cấm đi qua mốc 0.
  ap::Mt6701Acquisition a;
  for(int i=0;i<12;++i)push(a,i*1000,16383);
  CHECK(a.valid() && a.raw()==16383);
  a.update(12000,true,255,255);CHECK(!a.valid() && a.read_errors()==1);
  for(int i=13;i<22;++i)push(a,i*1000,2);
  CHECK(!a.valid());push(a,22000,2);CHECK(a.valid() && a.raw()==2);
  push(a,23000,1026);CHECK(!a.valid() && a.glitches()==1);
  for(int i=24;i<34;++i)push(a,i*1000,2);
  CHECK(a.valid());push(a,37000,2);CHECK(!a.valid() && a.timing_errors()==1);
  a.update(38000,false,0,0);CHECK(!a.valid() && a.read_errors()==2);
  // Mốc micro giây rộng, không tạo nhảy lùi thời gian sau 71 phút hoặc 49 ngày.
  for(uint64_t base:{UINT64_C(4294967296)-5000,UINT64_C(4294967296000)-5000}) {
    ap::Mt6701Acquisition wrap;
    for(int i=0;i<50;++i)push(wrap,base+i*1000,8000+i);
    CHECK(wrap.valid() && wrap.errors()==0);
    CHECK(wrap.sample_us()==base+44500);
  }
  // Bước vị trí không bị giữ ở 0: sau một cửa sổ phải theo đủ góc mới.
  ap::Mt6701Acquisition step;
  for(int i=0;i<30;++i)push(step,i*1000,i<10?1000:1060);
  CHECK(step.valid() && step.raw()==1060);
  // Hai thành phần >Nyquist 50 Hz: giảm mẫu sau tiền lọc, không lọc vận tốc có dấu.
  ap::Mt6701Acquisition noise;ap::SpeedEstimator est;
  ap::SpeedEstimatorConfig cfg;cfg.um_per_rev=220980;est.begin(cfg);
  int peak=0;
  for(int i=0;i<6000;++i) {
    double t=i*.001;
    int raw=static_cast<int>(std::lround(9000+15*std::sin(2*3.141592653589793*125*t)+10*std::sin(2*3.141592653589793*119*t)));
    push(noise,i*1000,raw);
    if(i>=9 && i%10==9) {
      est.update(static_cast<uint32_t>(noise.sample_us()/1000),noise.valid(),noise.raw());
      if(est.valid() && std::abs(est.speed_mm_s())>peak)peak=std::abs(est.speed_mm_s());
    }
  }
  CHECK(noise.errors()==0 && peak<=5);
  // Vẫn nhận chuyển động chậm 1 mm/s theo cả hai chiều, không có vùng ép về 0.
  for(int direction:{-1,1}) {
    ap::Mt6701Acquisition slow;ap::SpeedEstimator measured;measured.begin(cfg);
    for(int i=0;i<2000;++i) {
      push(slow,i*1000,5000+direction*(i/10));
      if(i%10==9)measured.update(static_cast<uint32_t>(slow.sample_us()/1000),slow.valid(),slow.raw());
    }
    CHECK(slow.errors()==0 && measured.valid() && measured.speed_mm_s()==direction);
    CHECK(measured.distance_um()*direction>2500 && measured.distance_um()*direction<2700);
  }
  // Quá tốc thật kéo dài vẫn tới bộ giám sát; từ lỗi phải mất valid ngay.
  ap::Mt6701Acquisition fast;ap::SpeedEstimator measured;
  cfg.max_failures=0;measured.begin(cfg);
  for(int i=0;i<300;++i) {
    push(fast,i*1000,3000+i*20);
    if(i%10==9)measured.update(static_cast<uint32_t>(fast.sample_us()/1000),fast.valid(),fast.raw());
  }
  CHECK(fast.errors()==0 && measured.valid() && measured.speed_mm_s()>150);
  fast.update(300000,true,255,255);
  measured.update(300,fast.valid(),fast.raw());
  CHECK(!measured.valid());
  std::printf("%d checks, %d failures\n",checks,failures);
  return failures?1:0;
}
