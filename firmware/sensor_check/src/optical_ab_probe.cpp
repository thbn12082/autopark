// TCRT5000 A/B pre-mount bench probe. INPUT only; no ESC, servo, or PWM.
#include <Arduino.h>

namespace {
constexpr int kPinA = 41;
constexpr int kPinB = 42;
static_assert(kPinA == 41 && kPinB == 42, "AutoPark current optical wiring");
constexpr uint32_t kReportMs = 100;
uint32_t seq = 0, edgesA = 0, edgesB = 0, lastReport = 0;
int previousA = 0, previousB = 0;
}  // namespace

void setup() {
  // Read open collector / 3.3V digital output. Stable high/low alone is not proof of wiring.
  pinMode(kPinA, INPUT_PULLUP);
  pinMode(kPinB, INPUT_PULLUP);
  previousA = digitalRead(kPinA);
  previousB = digitalRead(kPinB);
  Serial.begin(115200);
}

void loop() {
  const int a = digitalRead(kPinA), b = digitalRead(kPinB);
  if (a != previousA) { ++edgesA; previousA = a; }
  if (b != previousB) { ++edgesB; previousB = b; }
  const uint32_t now = millis();
  if (now - lastReport >= kReportMs) {
    lastReport = now;
    Serial.printf("OPT_AB_V1 seq=%lu ms=%lu a=%d b=%d edges_a=%lu edges_b=%lu\n",
                  static_cast<unsigned long>(++seq), static_cast<unsigned long>(now), a, b,
                  static_cast<unsigned long>(edgesA), static_cast<unsigned long>(edgesB));
  }
  delay(2); // slow hand movement only; not a calibrated quadrature speed estimate.
}
