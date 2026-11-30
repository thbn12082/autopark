// IMU BNO085 (thêm 30/11/2026): đổi trục bo sang hệ xe, kiểm số đo còn mới, điền telemetry. C++17 thuần, không
// Arduino: test trên máy tính bằng test/host. main.cpp đọc báo cáo SH-2 (thư viện Adafruit) và gọi gyro()/accel().
//
// Hệ xe như mọi nơi trong dự án: x tiến, y sang trái, z lên; quay dương ngược chiều kim đồng hồ nhìn từ trên.
// Telemetry có 3 số: gyro_z (tốc độ quay quanh trục lên, mrad/s), accel_x (gia tốc tiến), accel_y (gia tốc ngang), mm/s².
// Gia tốc là "linear acceleration" của BNO085 (đã bỏ trọng lực). Hợp lệ khi CẢ con quay lẫn gia tốc còn mới.
//
// Gá: mỗi trục xe = ±một trục bo. Mặc định trục bo trùng trục xe. Gá khác thì đặt AP_IMU_* trong platformio.ini.
#pragma once

#include <cstdint>

namespace ap {

struct Inputs;

struct ImuAxes {
  // Trục bo (0 = x, 1 = y, 2 = z) và dấu cho từng trục xe: tiến, trái, lên.
  int8_t forward_axis = 0;
  int8_t forward_sign = 1;
  int8_t left_axis = 1;
  int8_t left_sign = 1;
  int8_t up_axis = 2;
  int8_t up_sign = 1;
};

struct ImuConfig {
  ImuAxes axes{};
  int32_t stale_ms = 100;          // báo cáo 100 Hz; quá 100 ms không có số mới thì coi như mất
};

class ImuBank {
 public:
  // false: ba trục không phải một hoán vị của x, y, z, hoặc dấu khác ±1 (cấu hình gá sai).
  bool begin(const ImuConfig& config);
  // Con quay hiệu chỉnh (rad/s, trục bo).
  void gyro(uint32_t now_ms, float x, float y, float z);
  // Gia tốc tuyến tính (m/s², trục bo, không có trọng lực).
  void accel(uint32_t now_ms, float x, float y, float z);
  void set_present(bool present) { present_ = present; }
  void fill(uint32_t now_ms, Inputs* in) const;

  bool present() const { return present_; }
  bool configured() const { return ok_; }

 private:
  float pick(const float* v, int8_t axis, int8_t sign) const { return static_cast<float>(sign) * v[axis]; }

  ImuConfig cfg_{};
  bool ok_ = false;
  bool present_ = false;
  bool has_gyro_ = false;
  bool has_accel_ = false;
  uint32_t gyro_ms_ = 0;
  uint32_t accel_ms_ = 0;
  float gyro_up_ = 0.0f;           // rad/s quanh trục lên của xe
  float accel_forward_ = 0.0f;     // m/s²
  float accel_left_ = 0.0f;
};

}  // namespace ap
