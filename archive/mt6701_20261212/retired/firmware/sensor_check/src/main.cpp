// Firmware KIỂM TRA cảm biến, mapping đã xác minh 02/12/2026. GPIO4/5 (ESC, servo) KHÔNG được cấu hình.
// Bus I2C 0 (GPIO6 SDA, GPIO7 SCL): bốn VL53L1X; XSHUT trước GPIO21, sau GPIO2, trái GPIO18, phải nối 3V3.
// Bus I2C 1 (GPIO8 SDA, GPIO9 SCL): MT6701 (0x06). SPI: BNO085 CS10 MOSI11 SCK12 MISO13 INT14 RST15 PS0/WAKE16.
#include <Arduino.h>
#include <SPI.h>
#include <Wire.h>
#include <VL53L1X.h>
#include <Adafruit_BNO08x.h>

#ifndef AP_TOF_XSHUT_FRONT
#define AP_TOF_XSHUT_FRONT 21
#endif
#ifndef AP_TOF_XSHUT_REAR
#define AP_TOF_XSHUT_REAR 2
#endif
static_assert(AP_TOF_XSHUT_FRONT == 21 && AP_TOF_XSHUT_REAR == 2,
              "Current ToF wiring is GPIO21/GPIO2/GPIO18/3V3; do not use the obsolete mapping");
static const int XSHUT_PINS[3] = {AP_TOF_XSHUT_FRONT, AP_TOF_XSHUT_REAR, 18};  // trước, sau, trái
static const char *TOF_NAMES[4] = {"truoc", "sau", "trai", "phai"};
static const uint8_t TOF_ADDR[4] = {0x30, 0x31, 0x32, 0x33};
static VL53L1X tof[4];
static bool tof_ok[4] = {false, false, false, false};
static Adafruit_BNO08x bno(15);
static bool bno_ok = false;

static int scan(TwoWire &bus, const char *name, uint8_t *found = nullptr) {
  Serial.printf("SCAN %s:", name);
  int n = 0;
  for (uint8_t a = 1; a < 127; a++) {
    bus.beginTransmission(a);
    if (bus.endTransmission() == 0) { Serial.printf(" 0x%02X", a); if (found && n < 8) found[n] = a; n++; }
  }
  Serial.printf("  (%d)\n", n);
  return n;
}

static bool present(uint8_t addr) {
  Wire.beginTransmission(addr);
  return Wire.endTransmission() == 0;
}

static bool writeReg8(uint8_t addr, uint16_t reg, uint8_t val) {
  Wire.beginTransmission(addr);
  Wire.write(reg >> 8); Wire.write(reg & 0xFF); Wire.write(val);
  return Wire.endTransmission() == 0;
}

static bool readMt6701(float &deg) {
  Wire1.beginTransmission(0x06);
  Wire1.write(0x03);
  if (Wire1.endTransmission(false) != 0) return false;
  if (Wire1.requestFrom(0x06, 2) != 2) return false;
  uint8_t hi = Wire1.read(), lo = Wire1.read();
  deg = (((uint16_t)hi << 6) | (lo >> 2)) * 360.0f / 16384.0f;
  return true;
}

static bool initTof(int i) {
  if (!present(0x29)) { Serial.printf("TOF %s: khong co 0x29 tren bus\n", TOF_NAMES[i]); return false; }
  tof[i] = VL53L1X();   // bỏ state driver cũ trước khi thử lại sau XSHUT
  tof[i].setBus(&Wire);
  tof[i].setTimeout(300);
  if (!tof[i].init()) { Serial.printf("TOF %s: init LOI\n", TOF_NAMES[i]); return false; }
  tof[i].setAddress(TOF_ADDR[i]);
  if (!present(TOF_ADDR[i]) || !tof[i].setDistanceMode(VL53L1X::Short) || !tof[i].setMeasurementTimingBudget(33000)) {
    Serial.printf("TOF %s: configure LOI\n", TOF_NAMES[i]);
    return false;
  }
  tof[i].startContinuous(50);
  Serial.printf("TOF %s: OK -> 0x%02X\n", TOF_NAMES[i], TOF_ADDR[i]);
  return true;
}

static void driveXshut(int k, bool enabled) {
  const int p = XSHUT_PINS[k];
  if (k == 0) {
    if (enabled) { pinMode(p, INPUT); }             // module front đã xác minh pull-up; không ép HIGH 3V3
    else { pinMode(p, OUTPUT_OPEN_DRAIN); digitalWrite(p, LOW); }
  } else {
    pinMode(p, OUTPUT);
    digitalWrite(p, enabled ? HIGH : LOW);          // giữ hành vi rear/left đã kiểm với dây thật
  }
}

static bool startFront(bool* alias) {
  for (int attempt = 1; attempt <= 4; ++attempt) {
    driveXshut(0, false);
    delay(60);
    const bool ack29 = present(0x29), ack30 = present(0x30);
    Serial.printf("FRONT #%d OFF level=%d ack29=%d ack30=%d\n", attempt, digitalRead(XSHUT_PINS[0]), ack29, ack30);
    if (ack29 || ack30) { *alias = true; break; }   // địa chỉ vẫn trả lời khi LOW: alias, không giải phóng con kế
    driveXshut(0, true);
    bool ack = false;
    for (int wait_ms : {20, 50, 100, 200}) {
      delay(wait_ms);
      ack = present(0x29);
      Serial.printf("FRONT #%d ON wait=%d level=%d ACK29=%d\n", attempt, wait_ms, digitalRead(XSHUT_PINS[0]), ack);
      if (ack) break;
    }
    if (ack && initTof(0)) {
      if (!present(0x29)) return true;
      *alias = true;
      break;
    }
  }
  driveXshut(0, false);
  delay(60);
  return false;
}

static void isolationFault() {
  for (int k = 0; k < 3; ++k) driveXshut(k, false);
  for (bool& ok : tof_ok) ok = false;
  Serial.println("TOF isolation LOI: dia chi van tra loi khi XSHUT LOW; khong tin bank, ngat nguon de kiem day");
}

static void setupTof() {
  // Không renumber hàng loạt các địa chỉ còn sót lại: chỉ #4 có thể trả lời ở 0x29 hoặc 0x33 khi #1–#3 LOW.
  scan(Wire, "I2C0, XSHUT 1-3 THAP (chi con phai)");
  for (int k = 0; k < 3; ++k) {
    if (present(TOF_ADDR[k])) { isolationFault(); return; }
  }
  const bool default_ack = present(0x29), right_ack = present(0x33);
  if (default_ack && right_ack) { isolationFault(); return; }
  if (!default_ack && right_ack) {
    if (!writeReg8(0x33, 0x0001, 0x29)) { isolationFault(); return; }
    delay(5);
    if (!present(0x29) || present(0x33)) { isolationFault(); return; }
  }
  // Giống firmware chính: con phải trước, front retry riêng, sau/trái lần lượt.
  tof_ok[3] = initTof(3);
  if (present(0x29)) { isolationFault(); return; }
  bool front_alias = false;
  tof_ok[0] = startFront(&front_alias);
  if (front_alias || (!tof_ok[0] && (present(0x29) || present(0x30)))) { isolationFault(); return; }
  for (int k = 1; k < 3; ++k) {
    driveXshut(k, true);
    delay(15);
    tof_ok[k] = initTof(k);
    if (!tof_ok[k]) {
      driveXshut(k, false);
      delay(60);
      if (present(0x29) || present(TOF_ADDR[k])) { isolationFault(); return; }
    } else if (present(0x29)) {
      isolationFault(); return;
    }
  }
}

void setup() {
  Serial.begin(115200);
  unsigned long t0 = millis();
  while (!Serial && millis() - t0 < 4000) delay(10);
  delay(300);
  Serial.println("=== KIEM TRA CAM BIEN AUTOPARK: FRONT GPIO21 LOW/HI-Z RETRY, REAR GPIO2 ===");

  // 1) Thấy pull-up bằng kéo xuống yếu; không thay cho phép đo điện áp và kiểm thông mạch bằng đồng hồ.
  for (int k = 0; k < 3; k++) { pinMode(XSHUT_PINS[k], INPUT_PULLDOWN); }
  delay(5);
  for (int k = 0; k < 3; k++) {
    Serial.printf("XSHUT %s (GPIO%d) de troi: %s\n", TOF_NAMES[k], XSHUT_PINS[k],
                  digitalRead(XSHUT_PINS[k]) ? "CAO (thay pull-up)" : "THAP (khong thay pull-up)");
  }
  for (int k = 0; k < 3; ++k) driveXshut(k, false);
  pinMode(16, OUTPUT); digitalWrite(16, HIGH);
  delay(60);

  Wire.begin(6, 7, 100000);
  Wire1.begin(8, 9, 400000);
  Wire.setTimeOut(20);

  setupTof();
  scan(Wire1, "I2C1 (MT6701)");
  scan(Wire, "I2C0 cuoi cung");

  float deg;
  Serial.printf("MT6701: %s\n", readMt6701(deg) ? "tra loi I2C" : "KHONG tra loi");
  SPI.begin(12, 13, 11, 10);
  bno_ok = bno.begin_SPI(10, 14, &SPI);
  Serial.printf("BNO085: %s\n", bno_ok ? "OK qua SPI" : "KHONG khoi dong duoc");
  if (bno_ok) {
    bool en = bno.enableReport(SH2_GAME_ROTATION_VECTOR, 50000);
    Serial.printf("BNO085: bat game rotation vector: %s\n", en ? "ok" : "loi");
  }
  Serial.println("=== DOC LIEN TUC ===");
}

void loop() {
  static unsigned long last = 0, beat = 0;
  static float yaw = NAN;
  static int events = 0;
  if (bno_ok && digitalRead(14) == LOW) {                 // INT thấp: có dữ liệu, đọc không phải chờ
    sh2_SensorValue_t v;
    if (bno.getSensorEvent(&v) && v.sensorId == SH2_GAME_ROTATION_VECTOR) {
      float r = v.un.gameRotationVector.real, i = v.un.gameRotationVector.i;
      float j = v.un.gameRotationVector.j, k = v.un.gameRotationVector.k;
      yaw = atan2f(2.0f * (r * k + i * j), 1.0f - 2.0f * (j * j + k * k)) * 57.2958f;
      events++;
    }
  }
  if (millis() - last < 300) return;
  last = millis();
  Serial.printf("DOC #%lu", ++beat);
  for (int i = 0; i < 4; i++) {
    if (!tof_ok[i]) { Serial.printf(" %s=--", TOF_NAMES[i]); continue; }
    // Không in cache/giá trị khởi tạo 0 mm thành một lần đo mới.
    if (!tof[i].dataReady() || tof[i].last_status != 0) { Serial.printf(" %s=--", TOF_NAMES[i]); continue; }
    tof[i].read(false);
    if (tof[i].last_status != 0) { Serial.printf(" %s=--", TOF_NAMES[i]); continue; }
    Serial.printf(" %s=%umm(%s)", TOF_NAMES[i], tof[i].ranging_data.range_mm,
                  VL53L1X::rangeStatusToString(tof[i].ranging_data.range_status));
  }
  float deg;
  if (readMt6701(deg)) Serial.printf(" mt6701=%.1fdeg", deg); else Serial.print(" mt6701=--");
  Serial.printf(" yaw=%.1fdeg imu_su_kien=%d\n", yaw, events);
}
