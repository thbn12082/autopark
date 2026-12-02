// Firmware KIỂM TRA cảm biến (tạm thời, bản 2). GPIO4/5 (ESC, servo) KHÔNG được cấu hình.
// Bus I2C 0 (GPIO6 SDA, GPIO7 SCL): bốn VL53L1X; XSHUT trước GPIO1, sau GPIO17, trái GPIO18, phải nối 3V3.
// Bus I2C 1 (GPIO8 SDA, GPIO9 SCL): MT6701 (0x06). SPI: BNO085 CS10 MOSI11 SCK12 MISO13 INT14 RST15 PS0/WAKE16.
#include <Arduino.h>
#include <SPI.h>
#include <Wire.h>
#include <VL53L1X.h>
#include <Adafruit_BNO08x.h>

#ifndef AP_TOF_XSHUT_REAR
#define AP_TOF_XSHUT_REAR 17
#endif
static const int XSHUT_PINS[3] = {1, AP_TOF_XSHUT_REAR, 18};          // trước, sau (thử GPIO2), trái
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
  tof[i].setBus(&Wire);
  tof[i].setTimeout(300);
  tof[i].setAddress(0x29);
  if (!tof[i].init()) { Serial.printf("TOF %s: init LOI\n", TOF_NAMES[i]); return false; }
  tof[i].setAddress(TOF_ADDR[i]);
  tof[i].setDistanceMode(VL53L1X::Short);
  tof[i].setMeasurementTimingBudget(33000);
  tof[i].startContinuous(50);
  Serial.printf("TOF %s: OK -> 0x%02X\n", TOF_NAMES[i], TOF_ADDR[i]);
  return true;
}

void setup() {
  Serial.begin(115200);
  unsigned long t0 = millis();
  while (!Serial && millis() - t0 < 4000) delay(10);
  delay(300);
  Serial.println("=== KIEM TRA CAM BIEN AUTOPARK (ban 2) ===");

  // 1) Dây XSHUT có tới bo không: kéo xuống yếu bên trong, bo VL53L1X có pull-up lên 3V3 thì đọc ra mức cao.
  for (int k = 0; k < 3; k++) { pinMode(XSHUT_PINS[k], INPUT_PULLDOWN); }
  delay(5);
  for (int k = 0; k < 3; k++) {
    Serial.printf("XSHUT %s (GPIO%d) de troi: %s\n", TOF_NAMES[k], XSHUT_PINS[k],
                  digitalRead(XSHUT_PINS[k]) ? "CAO (co pull-up cua bo -> day co noi)" : "THAP (khong thay pull-up)");
  }
  for (int p : XSHUT_PINS) { pinMode(p, OUTPUT); digitalWrite(p, LOW); }
  pinMode(16, OUTPUT); digitalWrite(16, HIGH);
  delay(20);

  Wire.begin(6, 7, 100000);
  Wire1.begin(8, 9, 400000);
  Wire.setTimeOut(20);

  // 2) Đưa các con đã đổi địa chỉ ở lần chạy trước về 0x29 (con phải không reset được vì XSHUT nối 3V3).
  for (uint8_t a = 0x30; a <= 0x33; a++) {
    if (present(a)) { Serial.printf("dua 0x%02X ve 0x29: %s\n", a, writeReg8(a, 0x0001, 0x29) ? "ok" : "loi"); delay(5); }
  }
  scan(Wire, "I2C0, XSHUT 1-3 THAP (chi con phai)");
  scan(Wire1, "I2C1 (MT6701)");

  // 3) Bật riêng từng XSHUT: xem chân đó đánh thức con nào. Tạm cho con phải sang 0x33 để không trùng 0x29.
  if (present(0x29)) { writeReg8(0x29, 0x0001, 0x33); delay(5); }
  for (int k = 0; k < 3; k++) {
    digitalWrite(XSHUT_PINS[k], HIGH);
    delay(15);
    char label[64];
    snprintf(label, sizeof label, "I2C0, chi GPIO%d (%s) CAO", XSHUT_PINS[k], TOF_NAMES[k]);
    scan(Wire, label);
    digitalWrite(XSHUT_PINS[k], LOW);
    delay(10);
  }
  if (present(0x33)) { writeReg8(0x33, 0x0001, 0x29); delay(5); }

  // 4) Trình tự đúng: con phải (0x29) -> 0x33, rồi trước/sau/trái lần lượt -> 0x30/0x31/0x32.
  tof_ok[3] = initTof(3);
  for (int k = 0; k < 3; k++) {
    digitalWrite(XSHUT_PINS[k], HIGH);
    delay(15);
    tof_ok[k] = initTof(k);
  }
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
    if (tof[i].dataReady()) tof[i].read(false);
    Serial.printf(" %s=%umm(%s)", TOF_NAMES[i], tof[i].ranging_data.range_mm,
                  VL53L1X::rangeStatusToString(tof[i].ranging_data.range_status));
  }
  float deg;
  if (readMt6701(deg)) Serial.printf(" mt6701=%.1fdeg", deg); else Serial.print(" mt6701=--");
  Serial.printf(" yaw=%.1fdeg imu_su_kien=%d\n", yaw, events);
}
