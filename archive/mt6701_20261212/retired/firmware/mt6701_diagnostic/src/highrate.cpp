// Đối chứng aliasing của góc MT6701: chỉ SDA8/SCL9, không PWM hoặc lệnh motor.
// START: 6 s ở 100 Hz, 6 s ở 1 kHz, rồi lặp lại. Giữ toàn bộ góc chưa lọc.
#include <Arduino.h>
#include <Wire.h>

namespace {
constexpr uint32_t kTotal = 13200;
uint32_t seq=0, start_us=0, next_us=0, late=0, dropped=0, ready_ms=0;
bool active=false;
char command[20]={};
size_t command_len=0;

int read_angle(uint8_t &hi, uint8_t &lo) {
  Wire1.beginTransmission(0x06);
  Wire1.write(static_cast<uint8_t>(0x03));
  const int err=Wire1.endTransmission(false);
  if(err)return err;
  if(Wire1.requestFrom(static_cast<uint16_t>(0x06),static_cast<uint8_t>(2),true)!=2) {
    while(Wire1.available())Wire1.read();
    return 10;
  }
  const int a=Wire1.read(),b=Wire1.read();
  if(a<0||b<0)return 11;
  hi=static_cast<uint8_t>(a);lo=static_cast<uint8_t>(b);
  return 0;
}

void input() {
  while(Serial.available()) {
    const char c=static_cast<char>(Serial.read());
    if(c=='\n') {
      command[command_len]=0;
      if(!active && strcmp(command,"START")==0) {
        seq=late=dropped=0;start_us=next_us=micros();active=true;
        Serial.println("MTH_BEGIN samples=13200 pwm=disabled");
      } else if(strcmp(command,"STOP")==0) {
        active=false;Serial.println("MTH_STOP pwm=disabled");
      }
      command_len=0;
    } else if(c!='\r' && command_len<sizeof(command)-1)command[command_len++]=c;
  }
}
}

void setup() {
  Serial.begin(115200);Serial.setTxTimeoutMs(0);
  Wire1.begin(8,9,400000);Wire1.setTimeOut(2);
}

void loop() {
  input();
  if(!active) {
    if(millis()-ready_ms>=500) {ready_ms=millis();Serial.println("MTH_READY pwm=disabled");}
    delay(1);return;
  }
  const uint32_t now=micros();
  if(static_cast<int32_t>(now-next_us)<0) {delayMicroseconds(25);return;}
  const uint32_t phase=seq<600?0:seq<6600?1:seq<7200?2:3;
  const uint32_t period=(phase%2)==0?10000:1000;
  const uint32_t lateness=now-next_us;
  if(lateness>=period) {++late;next_us=now;}
  next_us+=period;
  uint8_t hi=0,lo=0;
  const int err=read_angle(hi,lo);
  const uint32_t end=micros();
  const int raw=err?-1:(static_cast<int>(hi)<<6)|(lo>>2);
  char row[128];
  const int len=snprintf(row,sizeof(row),"MTH %lu %lu %lu %lu %lu %lu %d %u %u %d\n",
    static_cast<unsigned long>(seq),static_cast<unsigned long>(phase),
    static_cast<unsigned long>(period),static_cast<unsigned long>(now-start_us),
    static_cast<unsigned long>(end-start_us),static_cast<unsigned long>(lateness),err,hi,lo,raw);
  if(len<=0||len>=static_cast<int>(sizeof(row))||
     Serial.write(reinterpret_cast<const uint8_t*>(row),static_cast<size_t>(len))!=static_cast<size_t>(len))++dropped;
  if(++seq>=kTotal) {
    active=false;
    Serial.printf("MTH_DONE samples=%lu dropped=%lu late=%lu pwm=disabled\n",
      static_cast<unsigned long>(seq),static_cast<unsigned long>(dropped),static_cast<unsigned long>(late));
  }
}
