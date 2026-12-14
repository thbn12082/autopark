// Read-only MT6701 angle diagnostic. SDA8, SCL9, address 0x06.
// The register pointer is written before reading angle registers 0x03/0x04.
// No sensor configuration, ESC or servo outputs are written.
#include <Arduino.h>
#include <Wire.h>

namespace {
constexpr int kSda = 8;
constexpr int kScl = 9;
constexpr uint8_t kAddress = 0x06;
constexpr uint32_t kSampleMs = 50;
uint32_t boot = 0, seq = 0, nextSampleMs = 0, successes = 0, errors = 0;
uint32_t nextScanMs = 0, busHz = 100000;
bool busReady = false;

void scanBus() {
  busHz = busHz == 100000 ? 50000 : 100000;
  Wire1.setClock(busHz);
  uint16_t statuses[6] = {};
  uint8_t found = 0;
  Serial.printf("MT_SCAN boot=%08lx hz=%lu addresses=",
                static_cast<unsigned long>(boot), static_cast<unsigned long>(busHz));
  for (uint8_t address = 1; address < 127; ++address) {
    Wire1.beginTransmission(address);
    const uint8_t status = Wire1.endTransmission(true);
    if (status < 6) ++statuses[status];
    if (status == 0) {
      ++found;
      Serial.printf("%02X,", address);
    }
  }
  Serial.printf(" found=%u nack=%u timeout=%u other=%u sda=%d scl=%d\n",
                found, statuses[2], statuses[5],
                statuses[1] + statuses[3] + statuses[4],
                digitalRead(kSda), digitalRead(kScl));
}

int readAngle(uint16_t& angle) {
  // A STOP transaction actually tests ACK in Arduino-ESP32 2.x.
  // endTransmission(false) alone only queues the register pointer.
  Wire1.beginTransmission(kAddress);
  const uint8_t ack = Wire1.endTransmission(true);
  if (ack != 0) return ack;
  Wire1.beginTransmission(kAddress);
  Wire1.write(0x03);
  const uint8_t status = Wire1.endTransmission(false);
  if (status != 0) return status;
  const size_t count = Wire1.requestFrom(kAddress, static_cast<uint8_t>(2));
  if (count != 2) {
    while (Wire1.available()) Wire1.read();
    return 10;  // incomplete read
  }
  const uint8_t high = Wire1.read();
  const uint8_t low = Wire1.read();
  angle = (static_cast<uint16_t>(high) << 6) | (low >> 2);
  return 0;
}
}  // namespace

void setup() {
  Serial.begin(115200);
#if defined(ARDUINO_USB_MODE) && ARDUINO_USB_MODE == 1
  Serial.setTxTimeoutMs(0);
#endif
  boot = esp_random();
  busReady = Wire1.begin(kSda, kScl, 100000);
  Wire1.setTimeOut(20);
  nextSampleMs = millis() + 200;
}

void loop() {
  const uint32_t now = millis();
  if (busReady && static_cast<int32_t>(now - nextScanMs) >= 0) {
    scanBus();
    nextScanMs = millis() + 5000;
  }
  if (static_cast<int32_t>(now - nextSampleMs) < 0) {
    delay(1);
    return;
  }
  nextSampleMs = now + kSampleMs;
  uint16_t angle = 0;
  const int status = busReady ? readAngle(angle) : 11;
  if (status == 0) ++successes;
  else ++errors;
  Serial.printf(
      "MT_PROBE boot=%08lx seq=%lu ms=%lu addr=06 sda=8 scl=9 ok=%u "
      "raw=%d deg=%.4f good=%lu errors=%lu status=%d sda_level=%d scl_level=%d\n",
      static_cast<unsigned long>(boot), static_cast<unsigned long>(++seq),
      static_cast<unsigned long>(now), status == 0, status == 0 ? angle : -1,
      status == 0 ? angle * (360.0 / 16384.0) : -1.0,
      static_cast<unsigned long>(successes), static_cast<unsigned long>(errors),
      status, digitalRead(kSda), digitalRead(kScl));
}
