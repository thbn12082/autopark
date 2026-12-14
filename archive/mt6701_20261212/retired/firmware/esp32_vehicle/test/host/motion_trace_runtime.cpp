// Kiểm ghép hai giao thức và serial ghi từng phần bằng thiết bị giả.
#include "motion_trace_runtime.h"
#include "core/cobs.h"
#include "core/crc16.h"
#include <fstream>
#include <iostream>
#include <vector>
#include <cstdlib>
#define CHECK(x) do{if(!(x)){std::cerr<<"FAIL "<<__LINE__<<": "<<#x<<"\n";std::exit(1);}}while(0)
namespace m=ap::motion_trace;
void diagnostic(ap::VehicleCore& core,uint32_t sid,uint16_t seq,uint8_t op,uint32_t arg=0){
  // Đóng gói độc lập với Router.
  uint8_t raw[15]={2,0xB0};
  for(int i=0;i<4;++i)raw[2+i]=static_cast<uint8_t>(sid>>(8*i));
  raw[6]=static_cast<uint8_t>(seq);raw[7]=static_cast<uint8_t>(seq>>8);raw[8]=op;
  for(int i=0;i<4;++i)raw[9+i]=static_cast<uint8_t>(arg>>(8*i));
  const auto crc=ap::crc16_ccitt_false(raw,13);raw[13]=static_cast<uint8_t>(crc);raw[14]=static_cast<uint8_t>(crc>>8);
  uint8_t wire[81];auto n=ap::cobs_encode(raw,15,wire,80);wire[n++]=0;
  for(size_t i=0;i<n;++i)m::feed(wire[i],core,static_cast<uint32_t>(fake_time/1000),fake_time);
}
template<class T>void vehicle(ap::VehicleCore& core,const T& msg){
  uint8_t raw[ap::kMaxRaw],wire[ap::kMaxFrame];const auto n=ap::frame_from_raw(raw,ap::encode(msg,raw),wire,sizeof(wire));
  for(size_t i=0;i<n;++i)m::feed(wire[i],core,static_cast<uint32_t>(fake_time/1000),fake_time);
}
void flush(ap::VehicleCore& core,int turns=3000){for(int i=0;i<turns;++i)m::flush(core);}
std::vector<std::vector<uint8_t>> decode(const std::vector<uint8_t>& data){
  std::vector<std::vector<uint8_t>> out;size_t start=0;
  for(size_t i=0;i<data.size();++i)if(data[i]==0){
    uint8_t raw[80];size_t n=0;CHECK(ap::cobs_decode(data.data()+start,i-start,raw,sizeof(raw),&n));
    CHECK(n>=10);CHECK(ap::crc16_ccitt_false(raw,n-2)==static_cast<uint16_t>(raw[n-2]|(raw[n-1]<<8)));
    out.emplace_back(raw,raw+n);start=i+1;
  }
  CHECK(start==data.size());return out;
}
int main(int argc,char**argv){
  m::begin(777,1,true,4,220980,1,1);
  ap::Config cfg;cfg.boot_hold_ms=0;cfg.require_trace_recording=true;cfg.close_speed_loop=false;
  cfg.default_telemetry_period_ms=20;cfg.fw_minor=7;
  ap::VehicleCore core;core.begin(cfg,static_cast<uint32_t>(fake_time/1000),777,ap::ResetReason::PowerOn);
  ap::Inputs input;input.speed_valid=true;core.step(static_cast<uint32_t>(fake_time/1000),input);
  m::input(fake_time-10000,fake_time-15000,fake_time-10000,1234,0,0,1000,true,true);
  m::output(1,0,1500,fake_time-10000);
  vehicle(core,ap::Hello{123,1,20,0});flush(core);Serial.tx.clear();
  Serial.connected=false;
  diagnostic(core,999,0,1,4000);flush(core);
  CHECK(Serial.tx.empty() && Serial.discarded_when_disconnected==0);
  const auto probes=Serial.connection_probes;
  Serial.stalled_until_probe=true;
  flush(core);
  CHECK(Serial.connection_probes>probes);
  auto frames=decode(Serial.tx);CHECK(frames.back()[9]==2);
  Serial.tx.clear();diagnostic(core,123,0,1,4000);flush(core);
  frames=decode(Serial.tx);CHECK(frames.back()[9]==0 && frames.back()[10]==1);
  CHECK(m::ready(fake_time,123));
  const auto start=fake_time;
  // Khung ARM vẫn do core v1 xử lý, ngõ vào trace cập nhật như main.
  input.trace_recording_ready=m::ready(fake_time,123);core.step(static_cast<uint32_t>(fake_time/1000),input);
  vehicle(core,ap::Request{123,2,static_cast<uint8_t>(ap::Action::Arm)});CHECK(core.state()==ap::State::Armed);
  diagnostic(core,123,1,3,0);flush(core);frames=decode(Serial.tx);
  bool denied_page=false;
  for(const auto& f:frames)if(f[0]==2 && f[1]==0xB1 && f[6]==1)denied_page=f[9]==1;
  CHECK(denied_page);
  vehicle(core,ap::Request{123,3,static_cast<uint8_t>(ap::Action::Disarm)});
  // Tổng hợp đúng các nhịp của bộ ghi, không mô phỏng kết quả phần cứng.
  for(uint32_t t=0;t<4000000;t+=1000){
    fake_time=start+t;
    m::raw(fake_time,fake_time-4500,15,160,true,1000,true,0,0,0);
    if(t%10000==1000){m::input(fake_time,fake_time-5000,fake_time,1234,0,0,1000,true,true);m::output(1,0,1500);}
    if(t%20000==0){fake_level=1;fake_isr();fake_time+=1500;fake_level=0;fake_isr();}
  }
  fake_time=start+4000000;CHECK(!m::ready(fake_time,123));CHECK(m::recorder.phase()==ap::diag::Frozen);
  CHECK(m::recorder.end().raw_count==4000);CHECK(m::recorder.end().control_count==401);
  core.step(static_cast<uint32_t>(fake_time/1000),input);core.tx_clear();Serial.tx.clear();
  // Cập nhật phiên không ARM; core vừa dừng ghi nhận LoopOverrun là dữ liệu của test, PAGE vẫn cho đọc Fault.
  std::vector<uint8_t> dump;
  uint16_t seq=2;
  for(uint32_t offset=0;offset<m::recorder.frame_count();offset+=32){
    diagnostic(core,123,seq++,3,offset);
    // Xen telemetry/ACK v1 trong khi USB trả 0 hoặc chỉ nhận 1..3 byte mỗi lần.
    vehicle(core,ap::Request{123,static_cast<uint16_t>(100+offset),static_cast<uint8_t>(ap::Action::Ping)});
    flush(core,10000);frames=decode(Serial.tx);
    bool ack_seen=false;unsigned records=0;
    for(const auto& f:frames){
      if(f[0]==2 && f[1]==0xB1){CHECK(f[9]==0);ack_seen=true;}
      if(f[0]==2 && f[1]>=0xA0 && f[1]<=0xA5){
        CHECK(ack_seen);CHECK(static_cast<uint16_t>(f[6]|(f[7]<<8))==offset+records);++records;
        uint8_t w[81];auto n=ap::cobs_encode(f.data(),f.size(),w,sizeof(w)-1);w[n++]=0;dump.insert(dump.end(),w,w+n);
      }
    }
    CHECK(records==std::min(uint32_t(32),static_cast<uint32_t>(m::recorder.frame_count())-offset));
    Serial.tx.clear();
  }
  CHECK(decode(dump).size()==m::recorder.frame_count());
  if(argc>1){std::ofstream file(argv[1],std::ios::binary);file.write(reinterpret_cast<const char*>(dump.data()),dump.size());CHECK(file.good());}
  diagnostic(core,123,seq++,4);flush(core);CHECK(m::recorder.phase()==ap::diag::Idle);
  // Thay session khi còn thu phải đóng băng và mất ready, không cho phiên mới dùng lại.
  ap::VehicleCore next;next.begin(cfg,0,778,ap::ResetReason::PowerOn);next.step(0,input);
  vehicle(next,ap::Hello{321,1,20,0});diagnostic(next,321,0,1,4000);CHECK(m::ready(fake_time,321));
  vehicle(next,ap::Hello{322,1,20,0});CHECK(!m::ready(fake_time,322));CHECK(m::recorder.phase()==ap::diag::Frozen);
  std::cout<<"Motion trace runtime: session gate, page order and partial-write multiplex passed\n";
}
