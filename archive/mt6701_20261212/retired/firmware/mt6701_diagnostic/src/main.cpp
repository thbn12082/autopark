// Chỉ đọc MT6701 trên SDA8/SCL9. Không cấu hình chân ESC/servo, không phát PWM.
// START mở một lượt 24 s: 400 kHz, 100 kHz, 400 kHz, 100 kHz; mỗi pha 6 s.
// Lần lượt đọc burst hai byte (cách cũ), từng thanh ghi theo datasheet, burst đối chứng.
#include <Arduino.h>
#include <Wire.h>

namespace {
constexpr uint8_t kAddress=0x06;
constexpr uint32_t kPeriodUs=10000;
constexpr uint32_t kSamples=2400;
bool active=false;
uint32_t seq=0, start_us=0, next_us=0, last_ready=0, bus_hz=400000, dropped=0;
char command[24]={};
size_t command_len=0;

int read_reg(uint8_t reg, uint8_t &value) {
  Wire1.beginTransmission(kAddress); Wire1.write(reg);
  const int status=Wire1.endTransmission(false);
  if(status) return status;
  if(Wire1.requestFrom(static_cast<uint16_t>(kAddress),static_cast<uint8_t>(1),true)!=1) {
    while(Wire1.available()) Wire1.read();
    return 10;
  }
  int data=Wire1.read();
  if(data<0)return 11;
  value=static_cast<uint8_t>(data);return 0;
}

int burst(uint8_t &hi,uint8_t &lo) {
  Wire1.beginTransmission(kAddress); Wire1.write(static_cast<uint8_t>(0x03));
  const int status=Wire1.endTransmission(false);
  if(status)return status;
  if(Wire1.requestFrom(static_cast<uint16_t>(kAddress),static_cast<uint8_t>(2),true)!=2) {
    while(Wire1.available())Wire1.read();
    return 10;
  }
  int a=Wire1.read(),b=Wire1.read();
  if(a<0||b<0)return 11;
  hi=static_cast<uint8_t>(a);lo=static_cast<uint8_t>(b);return 0;
}

int angle(uint8_t hi,uint8_t lo) {return (static_cast<int>(hi)<<6)|(lo>>2);}

void input() {
  while(Serial.available()) {
    const char c=static_cast<char>(Serial.read());
    if(c=='\n') {
      command[command_len]=0;
      if(!active && strcmp(command,"START")==0) {
        active=true;seq=dropped=0;start_us=micros();next_us=start_us;
        Serial.println("MTD_BEGIN version=1 samples=2400 period_us=10000 pwm=disabled");
      } else if(strcmp(command,"STOP")==0) {
        active=false;Serial.println("MTD_STOP");
      }
      command_len=0;
    } else if(c!='\r' && command_len<sizeof(command)-1)command[command_len++]=c;
  }
}
}

void setup() {
  Serial.begin(115200);
  Serial.setTxTimeoutMs(0);
  Wire1.begin(8,9,400000);Wire1.setTimeOut(2);
}

void loop() {
  input();
  if(!active) {
    if(millis()-last_ready>=500) {last_ready=millis();Serial.println("MTD_READY pwm=disabled");}
    delay(1);return;
  }
  const uint32_t now=micros();
  if(static_cast<int32_t>(now-next_us)<0) {delay(1);return;}
  next_us+=kPeriodUs;
  if(static_cast<int32_t>(now-next_us)>=0)next_us=now+kPeriodUs;
  const uint32_t phase=seq/600;
  const uint32_t hz=(phase%2)==0?400000:100000;
  if(hz!=bus_hz){Wire1.setClock(hz);bus_hz=hz;}
  uint8_t ah=0,al=0,bh=0,bl=0,ch=0,cl=0;
  const uint32_t t0=micros();
  const int ea=burst(ah,al);
  const uint32_t t1=micros();
  int eb=read_reg(0x03,bh);if(!eb)eb=read_reg(0x04,bl);
  const uint32_t t2=micros();
  const int ec=burst(ch,cl);
  const uint32_t t3=micros();
  char row[256];
  const int len=snprintf(row,sizeof(row),"MTD %lu %lu %lu %lu %lu %lu %d %d %d %u %u %u %u %u %u %d %d %d\n",
      static_cast<unsigned long>(seq),static_cast<unsigned long>(hz),
      static_cast<unsigned long>(t0-start_us),static_cast<unsigned long>(t1-start_us),
      static_cast<unsigned long>(t2-start_us),static_cast<unsigned long>(t3-start_us),
      ea,eb,ec,ah,al,bh,bl,ch,cl,ea?-1:angle(ah,al),eb?-1:angle(bh,bl),ec?-1:angle(ch,cl));
  if(len>0 && len<static_cast<int>(sizeof(row))) {
    if(Serial.write(reinterpret_cast<const uint8_t*>(row),static_cast<size_t>(len))!=static_cast<size_t>(len))++dropped;
  } else ++dropped;
  if(++seq>=kSamples) {
    active=false;Serial.printf("MTD_DONE samples=%lu dropped=%lu pwm=disabled\n",
      static_cast<unsigned long>(seq),static_cast<unsigned long>(dropped));
  }
}
