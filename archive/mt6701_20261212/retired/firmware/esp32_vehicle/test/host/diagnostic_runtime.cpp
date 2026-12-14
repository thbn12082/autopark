// Kiểm adapter bằng serial/đồng hồ/chân giả; không phụ thuộc thiết bị thật.
#include "diagnostic_runtime.h"
#include "core/cobs.h"
#include <cstdlib>
#include <fstream>
#include <string>
#include <iostream>
#define CHECK(x) do {if(!(x)){std::cerr<<"FAIL "<<__LINE__<<": "<<#x<<"\n";std::exit(1);}} while(0)
namespace d=ap::diagnostic;
void command(const char* s){while(*s)Serial.rx.push_back(static_cast<uint8_t>(*s++));}
void service(unsigned n=1000){for(unsigned i=0;i<n;++i){d::receive();d::flush();}}
int main(int argc,char** argv){
  CHECK(d::sample_ms_to_us(7200000123ULL,0)==0);
  CHECK(d::sample_ms_to_us(((1ULL<<32)+5)*1000+123,0xFFFFFFFEU)==((1ULL<<32)-2)*1000);
  d::begin(123,1,true,4,220980,1,1);
  CHECK(fake_isr!=nullptr);
  Serial.connected=false;
  command("HELLO\n");service();
  CHECK(Serial.tx.empty() && Serial.discarded_when_disconnected==0);
  Serial.stalled_until_probe=true;
  service();
  std::string hello(Serial.tx.begin(),Serial.tx.end());
  CHECK(hello.find("neutral_only=1")!=std::string::npos);
  Serial.tx.clear();
  command("ARM\nCAPTURE -1\nCAPTURE 999999999999\n");service();
  CHECK(d::recorder.phase()==ap::diag::Idle);
  Serial.tx.clear();command("CAPTURE 400\n");service();
  CHECK(d::recorder.phase()==ap::diag::Capturing);
  const auto start=fake_time;
  for(int t=0;t<400000;t+=1000){
    fake_time=start+t;
    d::raw(fake_time,fake_time-4500,15,160,true,1000,true,0,0,0);
    if(t%10000==0){
      d::input(fake_time,(fake_time/1000)*1000-5000,fake_time,10000000000LL,0,0,1000,true,true);
      d::output(1,0,1500);
    }
    if(t%20000==0){fake_level=1;fake_isr();fake_time+=1500;fake_level=0;fake_isr();}
    if(t==100000)command("ARM\nCLEAR\nCAPTURE 200\nSTATUS\n");
    service(4);
  }
  CHECK(Serial.tx.empty());CHECK(d::recorder.header().capture_id==1);
  fake_time=start+400000;service();
  CHECK(d::recorder.phase()==ap::diag::Frozen);
  CHECK(d::recorder.end().raw_count==400);
  CHECK(d::recorder.end().edge_count==40);
  CHECK(d::recorder.end().rejected_commands==4);
  command("DUMP\n");service(40000);
  auto dump=Serial.tx;
  CHECK(dump.size()>10000);CHECK(dump.back()==0);
  CHECK(!d::dumping);
  if(argc>1){std::ofstream file(argv[1],std::ios::binary);file.write(reinterpret_cast<const char*>(dump.data()),dump.size());CHECK(file.good());}
  Serial.tx.clear();command("DUMP\n");service(40000);CHECK(Serial.tx==dump);
  Serial.tx.clear();command("CAPTURE 200\n");service();CHECK(d::recorder.header().capture_id==1);
  command("CLEAR\n");service();CHECK(d::recorder.phase()==ap::diag::Idle);
  command("CAPTURE 100\n");service();CHECK(d::recorder.header().capture_id==2);
  fake_time+=1000;d::guard(fake_time,150);command("ABORT\n");service();
  CHECK(d::recorder.end().reason==2);CHECK(d::recorder.end().guard_count==1);

  // Đầu vào được lấy trước I²C/ToF; bản ghi CONTROL phải mang thời điểm phát đầu ra thực.
  CHECK(d::recorder.clear());
  fake_time=3000000;
  CHECK(d::recorder.start({77,123,static_cast<uint64_t>(fake_time),100000,220980,-1,1,2,0}));
  d::input(fake_time,fake_time-5000,fake_time,1234,0,0,1000,true,true);
  fake_time+=6000;
  const auto output_requested_at=fake_time;
  fake_time+=25;
  d::output(1,0,1500,output_requested_at);
  CHECK(d::recorder.expire(100000));
  uint8_t wire[128]{},plain[128]{};size_t plain_size=0;
  const auto n=d::recorder.frame_at(1,wire,sizeof(wire));
  CHECK(n>1 && ap::cobs_decode(wire,n-1,plain,sizeof(plain),&plain_size));
  CHECK(plain_size>20 && plain[1]==0xA2);
  const auto le32=[&](size_t at){return uint32_t(plain[at])|(uint32_t(plain[at+1])<<8)|
      (uint32_t(plain[at+2])<<16)|(uint32_t(plain[at+3])<<24);};
  CHECK(le32(8)==6000);               // Không ghi lùi đầu ra về lúc đọc đầu vào.
  CHECK(static_cast<int32_t>(le32(12))==-5000); // Tuổi mẫu vẫn giữ mốc thật.
  CHECK(le32(16)==0);

  // Đầu vào trước hạn nhưng đầu ra sau hạn: không được chèn một CONTROL giả vào cửa sổ cũ.
  CHECK(d::recorder.clear());
  fake_time=4000000;
  CHECK(d::recorder.start({78,123,static_cast<uint64_t>(fake_time),100000,220980,-1,1,2,0}));
  fake_time+=99000;
  d::input(fake_time,fake_time-5000,fake_time,1234,0,0,1000,true,true);
  fake_time+=2000;
  d::output(1,0,1500);
  CHECK(d::recorder.phase()==ap::diag::Frozen && d::recorder.end().control_count==0);

  // Snapshot mở cửa sổ giữ nguyên thời điểm/giá trị mẫu trước đó, không kéo mẫu tương lai về t=0.
  CHECK(d::recorder.clear());
  fake_time=5000000;
  d::input(fake_time,fake_time-5000,fake_time,4321,0,0,2222,true,true);
  d::output(1,0,1500);
  fake_time+=8000;
  CHECK(d::initial_output_available(fake_time));
  CHECK(d::recorder.start({79,123,static_cast<uint64_t>(fake_time),100000,220980,-1,1,2,0}));
  CHECK(d::record_initial_output(fake_time));
  CHECK(d::recorder.expire(100000));
  const auto context_size=d::recorder.frame_at(1,wire,sizeof(wire));
  CHECK(ap::cobs_decode(wire,context_size-1,plain,sizeof(plain),&plain_size));
  CHECK(le32(8)==0 && static_cast<int32_t>(le32(12))==-13000 && static_cast<int32_t>(le32(16))==-8000);
  CHECK(!d::initial_output_available(fake_time+20000));
  d::output(3,50,1525);
  CHECK(!d::initial_output_available(fake_time));
  std::cout<<"Diagnostic runtime: partial writes, rejected commands, bounded capture and immutable dump passed\n";
}
