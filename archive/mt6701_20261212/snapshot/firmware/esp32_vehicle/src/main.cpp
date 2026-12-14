// Firmware ESP32-S3 cho xe mô hình tự đỗ — lớp dán Arduino quanh lõi portable (src/core).
//
// Các profile thử bàn chọn tường minh; profile chẩn đoán riêng chỉ ghi và khóa ga trung tính.
// platformio.ini mặc định build bản 1.3 chỉ đo; GPIO4/5 không phát PWM trong bản này. Bản có PWM phải chọn tường minh.
// Tốc độ dùng MT6701; tỉ lệ/chiều cảm biến và hành vi cơ cấu vẫn cần nghiệm thu trên xe. Build/host test chỉ chứng
// minh phần mềm, không thay phép đo phần cứng. Các hằng số chân, hiệu chuẩn và giới hạn bên dưới giữ nguyên.
//
// Luồng: USB CDC (Serial) -> VehicleCore::receive -> mỗi 10 ms VehicleCore::step -> (nếu bật) xung 50 Hz cho ESC
// và servo -> telemetry qua USB CDC. Đường dừng vật lý (E-stop cắt động lực) phải độc lập với firmware này; chân
// E-stop ở đây chỉ để firmware biết và chốt lỗi, không thay được phần cứng ngắt.
#include <Arduino.h>
#include <esp_system.h>
#include <esp_task_wdt.h>
#include <esp_timer.h>
#if __has_include(<esp_arduino_version.h>)
#include <esp_arduino_version.h>
#endif
#if __has_include(<esp_random.h>)
#include <esp_random.h>
#endif

#include <atomic>

#include "core/imu_bank.h"
#include "core/speed_estimator.h"
#include "core/mt6701_acquisition.h"
#include "core/tof_bank.h"
#include "core/vehicle_core.h"
#include "core/drive_profile.h"

#ifndef AP_DIAGNOSTIC_RECORDER
#define AP_DIAGNOSTIC_RECORDER 0
#endif
#ifndef AP_MOTION_TRACE
#define AP_MOTION_TRACE 0
#endif
#if AP_DIAGNOSTIC_RECORDER && AP_MOTION_TRACE
#error "Select only one recorder profile"
#endif
#if AP_DIAGNOSTIC_RECORDER
#include "diagnostic_runtime.h"
namespace trace_hook = ap::diagnostic;
#elif AP_MOTION_TRACE
#include "motion_trace_runtime.h"
namespace trace_hook = ap::motion_trace;
#endif

#ifndef AP_MT6701_ENABLE
#define AP_MT6701_ENABLE 0
#endif
#ifndef AP_TOF_ENABLE
#define AP_TOF_ENABLE 0
#endif
#if AP_MT6701_ENABLE || AP_TOF_ENABLE
#include <Wire.h>
#endif
#if AP_TOF_ENABLE
#include <VL53L1X.h>           // pololu/VL53L1X @ 1.3.1 (lib_deps của env esp32s3_16mb_pwm)
#endif
#ifndef AP_IMU_ENABLE
#define AP_IMU_ENABLE 0
#endif
#if AP_IMU_ENABLE
#include <Adafruit_BNO08x.h>   // adafruit/Adafruit BNO08x @ 1.2.7
#include <SPI.h>
#endif

#ifndef AP_ENABLE_PWM_OUTPUTS
#define AP_ENABLE_PWM_OUTPUTS 0
#endif

#if defined(AP_SENSOR_ONLY) && AP_SENSOR_ONLY && AP_ENABLE_PWM_OUTPUTS
#error "AP_SENSOR_ONLY must never enable PWM outputs"
#endif



#if AP_ENABLE_PWM_OUTPUTS
#include <esp_rom_gpio.h>      // esp_rom_gpio_connect_out_signal: hàm ROM, gọi được trong panic
#include <soc/gpio_reg.h>      // GPIO_OUT_W1TC_REG, GPIO_ENABLE_W1TS_REG, ...
#include <soc/gpio_sig_map.h>  // SIG_GPIO_OUT_IDX
#include <soc/soc.h>           // REG_WRITE
#endif

#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
#define AP_ARDUINO_V3 1
#else
#define AP_ARDUINO_V3 0
#endif

namespace {

// ===================== CHƯA CHỐT theo bo thực (đo/đối chiếu ở giai đoạn 4-5 rồi mới điền) =====================
// Chân đặt bằng cờ biên dịch trong platformio.ini. 25/11/2026: ESC = GPIO4, servo = GPIO5, đã chạy với sketch
// MN300_Bench_Test (người dùng xác nhận 24/11/2026). Thiết kế đã bỏ E-stop (docs/LAP_RAP_DIEN_2D.md): env
// esp32s3_16mb_pwm đặt AP_PIN_ESTOP=-1 và AP_ALLOW_NO_ESTOP=1.
#ifndef AP_PIN_ESC
#define AP_PIN_ESC -1
#endif
#ifndef AP_PIN_SERVO
#define AP_PIN_SERVO -1
#endif
#ifndef AP_PIN_ESTOP
#define AP_PIN_ESTOP -1
#endif
#ifndef AP_ALLOW_NO_ESTOP
#define AP_ALLOW_NO_ESTOP 0
#endif
#ifndef AP_SERVO_MIN_US
#define AP_SERVO_MIN_US 1000
#endif
#ifndef AP_SERVO_MAX_US
#define AP_SERVO_MAX_US 2000
#endif
constexpr int kPinEsc = AP_PIN_ESC;        // chân xung ESC
constexpr int kPinServo = AP_PIN_SERVO;    // chân xung servo lái
constexpr int kPinEstop = AP_PIN_ESTOP;    // chân đọc trạng thái nút E-stop (chỉ để báo/chốt lỗi)
// E-stop AN TOÀN KHI HỞ MẠCH: tiếp điểm NC (loại mở cưỡng bức, khối NC của nút) nối giữa chân và GND, điện trở kéo
// LÊN (trong ≈ 45 kΩ; nên thêm 4,7–10 kΩ ngoài lên 3V3 ngay tại bo vì dây đi cạnh ESC/động cơ). Nhả nút: NC đóng, chân
// LOW. Nhấn nút, đứt dây, tuột đầu nối: chân HIGH = E-stop → FAULT. Cắm nhầm tiếp điểm NO thì xe luôn ở FAULT (hướng
// an toàn). setup() luôn đặt điện trở kéo về phía mức TÍCH CỰC, nên kiểu đấu ngược (kEstopActiveLow = true) chỉ an
// toàn khi đi kèm NC nối 3V3 + kéo xuống; kiểu "kéo về phía không nhấn" (đứt dây = nhả) không cấu hình được nữa.
constexpr bool kEstopActiveLow = false;    // false: HIGH = nhấn HOẶC đứt dây (NC nối GND, kéo lên)
constexpr uint32_t kPwmHz = 50;            // chu kỳ 20 ms, kiểu RC phổ biến — chưa xác nhận với ESC/servo thật
constexpr uint8_t kPwmBits = 14;           // ESP32-S3 LEDC tối đa 14 bit
constexpr int kEscNeutralUs = 1500;        // xung trung tính ESC
constexpr int kEscSpanUs = 500;            // effort ±1000 ‰ -> ±kEscSpanUs
#ifndef AP_ESC_DIRECTION
#define AP_ESC_DIRECTION 1
#endif
static_assert(AP_ESC_DIRECTION == 1 || AP_ESC_DIRECTION == -1, "ESC direction must be +1 or -1");
constexpr int kEscDirection = AP_ESC_DIRECTION;  // Dấu xung theo chiều tiến vật lý; không đổi dấu đo MT6701 để bù.
constexpr int kServoCenterUs = 1500;       // xung servo khi góc lái 0 (từ steering_calibration.yaml)
constexpr int kServoUsPerRad = 1000;       // µs trên mỗi rad góc lái tương đương
constexpr int kServoDirection = 1;         // +1/-1: dương = rẽ trái
constexpr int kServoMinUs = AP_SERVO_MIN_US;   // giới hạn cơ khí servo (env thử bàn: hẹp hơn, chưa đo điểm chặn)
constexpr int kServoMaxUs = AP_SERVO_MAX_US;
// ===============================================================================================================

// ---- MT6701: tốc độ, quãng đường (30/11/2026) -------------------------------------------------------------------
// Module 5 chân (VDD, GND, Analog/PWM, SCL, SDA), không có A/B: đọc góc 14 bit qua I²C. Bus I²C thứ hai của ESP32-S3
// (Wire1, "I²C 1" trong sơ đồ), riêng với 4 × VL53L1X ở bus 0. Sơ đồ đề xuất: SDA GPIO8, SCL GPIO9, nguồn 3V3.
// Thanh ghi 0x03 = ANGLE[13:6], 0x04 bit 7..2 = ANGLE[5:0] (datasheet MagnTek MT6701, giao tiếp I²C). Địa chỉ 7 bit
// mặc định 0x06. Chưa nối thì mọi lần đọc lỗi nhanh (NACK địa chỉ): telemetry báo không có số đo, xe chạy như cũ.
#ifndef AP_MT6701_SDA
#define AP_MT6701_SDA 8
#endif
#ifndef AP_MT6701_SCL
#define AP_MT6701_SCL 9
#endif
#ifndef AP_MT6701_ADDR
#define AP_MT6701_ADDR 0x06
#endif
#ifndef AP_MT6701_I2C_HZ
#define AP_MT6701_I2C_HZ 400000
#endif
// µm xe đi được mỗi vòng trục gắn nam châm. CHƯA ĐO: mặc định chu vi lốp Ø 74 mm (nam châm đồng trục với bánh). Gắn ở
// trục truyền động thì nhân thêm tỉ số truyền tới bánh. Đo: đẩy xe đúng 1 m, đọc quãng đường bo báo, sửa tỉ lệ.
#ifndef AP_MT6701_UM_PER_REV
#define AP_MT6701_UM_PER_REV 232478
#endif
#ifndef AP_MT6701_DIRECTION
#define AP_MT6701_DIRECTION 1           // đổi thành -1 nếu đẩy xe tới mà bo báo tốc độ âm
#endif
// 1 = vòng tốc độ dùng số đo (PI + kiểm STALL). 0 = chỉ đo: telemetry có tốc độ, ga vẫn feedforward như mạch hở.
// Để 0 tới khi đã kiểm chiều và tỉ lệ trên xe (README, "Thử MT6701"; tools/thu_mt6701.py).
#ifndef AP_CLOSE_SPEED_LOOP
#define AP_CLOSE_SPEED_LOOP 1
#endif

#ifndef AP_LOW_DRIVE_BENCH
#define AP_LOW_DRIVE_BENCH 0
#endif
#ifndef AP_THRESHOLD_BENCH
#define AP_THRESHOLD_BENCH 0
#endif
#ifndef AP_SUPERVISED_CANDIDATE
#define AP_SUPERVISED_CANDIDATE 0
#endif
#ifndef AP_GROUND_TRIAL
#define AP_GROUND_TRIAL 0
#endif
#ifndef AP_DISTANCE_TRIAL
#define AP_DISTANCE_TRIAL 0
#endif
#if AP_DISTANCE_TRIAL && !AP_GROUND_TRIAL
#error "Distance trial requires the bounded ground trial"
#endif
#if AP_GROUND_TRIAL && (!AP_MOTION_TRACE || AP_SUPERVISED_CANDIDATE)
#error "Ground trial requires trace and its own profile"
#endif
#if AP_SUPERVISED_CANDIDATE && (AP_LOW_DRIVE_BENCH || AP_THRESHOLD_BENCH || AP_MOTION_TRACE || AP_DIAGNOSTIC_RECORDER)
#error "Supervised candidate must have a separate profile"
#endif
#if AP_SUPERVISED_CANDIDATE && (!AP_ENABLE_PWM_OUTPUTS || !AP_MT6701_ENABLE || !AP_TOF_ENABLE || AP_CLOSE_SPEED_LOOP)
#error "Supervised candidate requires PWM, MT6701, ToF and open speed loop"
#endif
#if (AP_DIAGNOSTIC_RECORDER || AP_MOTION_TRACE) && (!AP_ENABLE_PWM_OUTPUTS || !AP_MT6701_ENABLE || AP_ARDUINO_V3)
#error "Diagnostic recorder requires existing PWM/MT6701 and Arduino 2.x pad observation"
#endif
#if AP_MOTION_TRACE && !AP_THRESHOLD_BENCH
#error "Motion trace requires threshold caps and open speed loop"
#endif

#if AP_LOW_DRIVE_BENCH && AP_THRESHOLD_BENCH
#error "Select only one bench profile"
#endif
#if (AP_LOW_DRIVE_BENCH || AP_THRESHOLD_BENCH) && (!AP_ENABLE_PWM_OUTPUTS || !AP_MT6701_ENABLE || !AP_TOF_ENABLE || AP_CLOSE_SPEED_LOOP)
#error "Bench profiles require PWM, MT6701, ToF and an open speed loop"
#endif

// ---- 4 × VL53L1X: khoảng cách gần (02/12/2026) ----------------------------------------------------------------------
// Chung bus I²C 0 (Wire): SDA GPIO6, SCL GPIO7. XSHUT: #1 trước GPIO21, #2 sau GPIO2, #3 trái GPIO18, #4 phải nối 3V3.
// GPIO21 có pull-up trên module đã thử: kéo LOW open-drain, thả INPUT Hi-Z, không ép HIGH 3.3 V vào chân XSHUT.
// Khởi tạo trước: giữ LOW 60 ms, thả rồi chờ ít nhất 20 ms, thử lại hữu hạn như bản chỉ đo v1.0 đã chạy trên bo.
// Cả bốn bật nguồn ở 0x29. Vì #4 luôn bật, phải đổi #4 sang 0x33 TRƯỚC (lúc #1–#3 còn tắt và nó là con duy nhất ở
// 0x29), rồi mới thả từng con #1–#3 và đổi sang 0x30–0x32. Thả #1 khi #4 còn ở 0x29 thì lệnh đổi địa chỉ tới cả hai.
// #4 không bị reset khi ESP32 khởi động lại (XSHUT nối cứng), nên có thể đã ở 0x33 sẵn: đưa về 0x29 rồi làm lại.
#ifndef AP_TOF_SDA
#define AP_TOF_SDA 6
#endif
#ifndef AP_TOF_SCL
#define AP_TOF_SCL 7
#endif
#ifndef AP_TOF_I2C_HZ
#define AP_TOF_I2C_HZ 100000          // mức đã đọc ổn định trên dây thật bằng firmware kiểm tra
#endif
#ifndef AP_TOF_XSHUT_FRONT
#define AP_TOF_XSHUT_FRONT 21
#endif
#ifndef AP_TOF_XSHUT_REAR
#define AP_TOF_XSHUT_REAR 2
#endif
#ifndef AP_TOF_XSHUT_LEFT
#define AP_TOF_XSHUT_LEFT 18
#endif
#if AP_TOF_ENABLE
static_assert(AP_TOF_XSHUT_FRONT == 21 && AP_TOF_XSHUT_REAR == 2 && AP_TOF_XSHUT_LEFT == 18,
              "Current ToF wiring is GPIO21/GPIO2/GPIO18/3V3; do not use the obsolete mapping");
#endif
#ifndef AP_TOF_PERIOD_MS
#define AP_TOF_PERIOD_MS 50            // đo liên tục 20 Hz; ưu tiên mức kiểm tra trên dây thật
#endif
#ifndef AP_TOF_TIMING_BUDGET_US
#define AP_TOF_TIMING_BUDGET_US 33000  // chế độ ngắn, tới ≈ 1,3 m
#endif

// ---- BNO085: tốc độ quay thân xe, gia tốc (30/11/2026) -------------------------------------------------------------
// SPI (chọn SPI để tránh trục trặc I²C của BNO08X với ESP32-S3): SCK GPIO12, MISO GPIO13, MOSI (chân ADO) GPIO11,
// CS GPIO10, INT GPIO14, RST GPIO15, PS0/WAKE GPIO16 giữ mức cao, PS1 nối 3V3. Báo cáo 100 Hz: con quay hiệu chỉnh và gia
// tốc tuyến tính (đã bỏ trọng lực).
// Thư viện Adafruit CHỜ chân INT tới 500 ms rồi reset IMU khi đọc/ghi lúc chưa có dữ liệu, và begin_SPI() reset rồi chờ
// IMU khởi động. Không được để việc đó chặn vòng điều khiển 10 ms (LOOP_OVERRUN sau 100 ms): mọi lời gọi thư viện nằm
// trong tác vụ FreeRTOS riêng trên lõi 0 (`imu_task`), chỉ đọc khi INT đang ở mức thấp; vòng điều khiển chỉ lấy số
// mới nhất qua vùng khóa ngắn (`g_imu_mux`). IMU hỏng hay treo thì telemetry báo không hợp lệ, xe vẫn chạy như cũ.
#ifndef AP_IMU_SCK
#define AP_IMU_SCK 12
#endif
#ifndef AP_IMU_MISO
#define AP_IMU_MISO 13
#endif
#ifndef AP_IMU_MOSI
#define AP_IMU_MOSI 11
#endif
#ifndef AP_IMU_CS
#define AP_IMU_CS 10
#endif
#ifndef AP_IMU_INT
#define AP_IMU_INT 14
#endif
#ifndef AP_IMU_RST
#define AP_IMU_RST 15
#endif
#ifndef AP_IMU_WAKE
#define AP_IMU_WAKE 16
#endif
// Gá: trục bo (0 = x, 1 = y, 2 = z) và dấu cho trục xe tiến / trái / lên. Mặc định: trục bo trùng trục xe.
#ifndef AP_IMU_FWD_AXIS
#define AP_IMU_FWD_AXIS 0
#endif
#ifndef AP_IMU_FWD_SIGN
#define AP_IMU_FWD_SIGN 1
#endif
#ifndef AP_IMU_LEFT_AXIS
#define AP_IMU_LEFT_AXIS 1
#endif
#ifndef AP_IMU_LEFT_SIGN
#define AP_IMU_LEFT_SIGN 1
#endif
#ifndef AP_IMU_UP_AXIS
#define AP_IMU_UP_AXIS 2
#endif
#ifndef AP_IMU_UP_SIGN
#define AP_IMU_UP_SIGN 1
#endif


// ---- Góc lái suy từ xung servo (30/11/2026) ----------------------------------------------------------------------
// Xe không gá cảm biến góc lái: servo là cơ cấu bám vị trí, nhanh hơn dốc góc lái của lõi (max_steer_rate 1571 mrad/s),
// nên góc lái "đo" = góc đặt của chu kỳ trước. 1 = báo STEER_VALID với số này (laptop cần để chạy phiên đỗ: thiếu thì
// NO_MEASURED_STATE). Đây là SUY RA, không phải đo: servo kẹt hay bánh trượt thì số này vẫn đúng lệnh.
#ifndef AP_STEER_FROM_SERVO
#define AP_STEER_FROM_SERVO 0
#endif

constexpr uint32_t kTickMs = 10;               // chu kỳ điều khiển
constexpr uint32_t kTaskWatchdogMs = 300;      // treo vòng loop lâu hơn -> chip khởi động lại (Arduino 3.x)
constexpr uint32_t kOutputGuardMs = 100;       // loop im lặng lâu hơn -> bộ hẹn giờ ép ESC về trung tính
constexpr uint8_t kEscChannel = 0;             // chỉ dùng với Arduino 2.x (API ledc theo kênh)
constexpr uint8_t kServoChannel = 1;

#if AP_ENABLE_PWM_OUTPUTS
static_assert(kPinEsc >= 0 && kPinServo >= 0 && (kPinEstop >= 0 || AP_ALLOW_NO_ESTOP),
              "CHUA CHOT: dat chan ESC/servo/E-stop da doi chieu voi so do day truoc khi bat AP_ENABLE_PWM_OUTPUTS");
static_assert(kPinEsc != kPinServo && kPinEsc != kPinEstop && kPinServo != kPinEstop, "trung chan");
// 500–2500 µs là khoảng xung mở rộng phổ biến của servo RC; điểm chặn thật của cơ cấu lái do người dùng dò bằng tab Lái
// tay rồi đặt AP_SERVO_MIN_US/AP_SERVO_MAX_US theo (27/11/2026: 1000–2000 vẫn chưa tới điểm chặn).
static_assert(kServoMinUs >= 500 && kServoMaxUs <= 2500 && kServoMinUs < kServoCenterUs &&
              kServoCenterUs < kServoMaxUs, "gioi han servo sai");
static_assert(kPinEsc <= 48, "ESP32-S3 chi co GPIO 0..48 (esc_line_low_now ghi thanh ghi theo so chan)");
#endif

ap::VehicleCore g_core;
ap::SpeedEstimator g_speed;
ap::TofBank g_tof;
ap::ImuBank g_imu;
portMUX_TYPE g_imu_mux = portMUX_INITIALIZER_UNLOCKED;
#if AP_TOF_ENABLE
VL53L1X g_tof_sensor[ap::kNumTof];
constexpr int kTofXshut[ap::kNumTof] = {AP_TOF_XSHUT_FRONT, AP_TOF_XSHUT_REAR, AP_TOF_XSHUT_LEFT, -1};
constexpr uint8_t kTofDefaultAddr = 0x29;
constexpr uint8_t kTofAddr[ap::kNumTof] = {0x30, 0x31, 0x32, 0x33};
uint32_t g_tof_retry_at[ap::kNumTof] = {};               // lỗi bus: không đọc dồn dập cả 100 Hz
constexpr uint32_t kTofErrorRetryMs = 100;
int g_tof_next_index = 0;                               // mỗi tick tối đa một kết quả, quay vòng giữa các con
#endif
#if AP_MT6701_ENABLE
TwoWire& g_mt_wire = Wire1;
// Tác vụ MT sở hữu Wire1 và tiền lọc; vòng điều khiển chỉ đọc bản chụp nhất quán.
struct MtSample {
  bool valid=false;
  uint16_t raw=0;
  uint32_t sample_ms=0, errors=0;
  uint64_t received_us=0;
};
MtSample g_mt_sample;
portMUX_TYPE g_mt_mux = portMUX_INITIALIZER_UNLOCKED;
uint32_t g_mt_seen_errors=0;
#endif
uint32_t g_next_tick_ms = 0;
// loop() (lõi 1) ghi, output_guard (tác vụ esp_timer, lõi 0) đọc: atomic để thứ tự đọc/ghi giữa hai lõi có nghĩa.
std::atomic<uint32_t> g_last_loop_ms{0};
volatile bool g_outputs_attached = false;
#if AP_DIAGNOSTIC_RECORDER || AP_MOTION_TRACE
bool g_diagnostic_pwm_ok = true;
#endif
esp_timer_handle_t g_guard_timer = nullptr;

uint32_t pulse_to_duty(int pulse_us) {
  const uint32_t period_us = 1000000u / kPwmHz;
  const uint32_t max_duty = (1u << kPwmBits) - 1u;
  return static_cast<uint32_t>(static_cast<uint64_t>(pulse_us) * max_duty / period_us);
}

[[maybe_unused]] void pwm_attach(int pin, uint8_t channel) {
#if AP_ARDUINO_V3
  (void)channel;
  ledcAttach(static_cast<uint8_t>(pin), kPwmHz, kPwmBits);
#else
  const double configured_hz = ledcSetup(channel, kPwmHz, kPwmBits);
#if AP_DIAGNOSTIC_RECORDER || AP_MOTION_TRACE
  g_diagnostic_pwm_ok = g_diagnostic_pwm_ok && configured_hz > 49.9 && configured_hz < 50.1;
#else
  (void)configured_hz;
#endif
  ledcAttachPin(static_cast<uint8_t>(pin), channel);
#endif
}

void pwm_write_us(int pin, uint8_t channel, int pulse_us) {
#if AP_ARDUINO_V3
  (void)channel;
  ledcWrite(static_cast<uint8_t>(pin), pulse_to_duty(pulse_us));
#else
  (void)pin;
  ledcWrite(channel, pulse_to_duty(pulse_us));
#endif
}

[[maybe_unused]] int esc_pulse_us(int32_t effort_permille) {
  return kEscNeutralUs + kEscDirection * static_cast<int>(effort_permille * kEscSpanUs / 1000);
}

[[maybe_unused]] int servo_pulse_us(int32_t steer_mrad) {
  const long us = kServoCenterUs + kServoDirection * static_cast<long>(steer_mrad) * kServoUsPerRad / 1000;
  return static_cast<int>(us < kServoMinUs ? kServoMinUs : (us > kServoMaxUs ? kServoMaxUs : us));
}

void setup_outputs() {
#if AP_ENABLE_PWM_OUTPUTS
  pwm_attach(kPinEsc, kEscChannel);
  pwm_attach(kPinServo, kServoChannel);
  pwm_write_us(kPinEsc, kEscChannel, kEscNeutralUs);       // trung tính ngay khi khởi động
  pwm_write_us(kPinServo, kServoChannel, kServoCenterUs);
  g_outputs_attached = true;
#endif
}

void apply_outputs(const ap::Outputs& out) {
#if AP_ENABLE_PWM_OUTPUTS
  // Bản ghi chẩn đoán khóa trung tính ở adapter, độc lập với trạng thái lõi.
#if AP_DIAGNOSTIC_RECORDER
  pwm_write_us(kPinEsc, kEscChannel, kEscNeutralUs);
#elif AP_MOTION_TRACE
  // Chốt tại adapter nữa để đóng khoảng đua giữa ISR hết hạn ghi và chu kỳ core.
  const bool recording=ap::motion_trace::ready(static_cast<uint64_t>(esp_timer_get_time()),g_core.session_id());
  pwm_write_us(kPinEsc,kEscChannel,recording?esc_pulse_us(out.effort_permille):kEscNeutralUs);
#else
  pwm_write_us(kPinEsc, kEscChannel, esc_pulse_us(out.effort_permille));
#endif
  pwm_write_us(kPinServo, kServoChannel, servo_pulse_us(out.steer_ref_mrad));
#else
  (void)out;
#endif
}

// Chạy trong tác vụ esp_timer (ưu tiên cao hơn loop): nếu loop không chạy quá kOutputGuardMs thì ép ESC trung
// tính. Lý do: LEDC tiếp tục phát xung cuối cùng khi CPU treo, và ESC không coi xung đều là mất tín hiệu.
// Watchdog/panic chỉ reset CPU, không dừng LEDC; khi ngắt bị tắt (tác vụ này không chạy) chỉ còn hook panic
// (esc_line_low_now) và E-stop phần cứng.
// g_last_loop_ms do loop() ghi trên lõi khác (Arduino loop: lõi 1; tác vụ esp_timer: lõi 0), không có thứ tự với lời
// gọi millis() ở đây. Vì vậy: (1) đọc last TRƯỚC khi gọi millis() — millis() là bộ đếm chung đơn điệu nên last <= now;
// (2) so bằng hiệu CÓ DẤU: nếu loop vừa ghi một mốc mới hơn "now" thì hiệu âm, nghĩa là loop còn sống, không ép. Viết
// `millis() - g_last_loop_ms` trong một biểu thức thì thứ tự tính hai toán hạng không được C++ quy định, và hiệu
// không dấu quay vòng thành ≈ 2^32 > 100 → ép trung tính giữa lúc chạy bình thường. Hiệu int32 vẫn đúng qua mốc tràn
// 2^32 ms của millis() với mọi khoảng im < 2^31 ms; task watchdog khởi động lại chip sớm hơn rất nhiều.
void output_guard(void*) {
  if (!g_outputs_attached) {
    return;
  }
  const uint32_t last = g_last_loop_ms.load(std::memory_order_acquire);  // trước millis(): không đổi thứ tự được
  const uint32_t now = millis();
  const int32_t silent_ms = static_cast<int32_t>(now - last);
  if (silent_ms > static_cast<int32_t>(kOutputGuardMs)) {
#if AP_DIAGNOSTIC_RECORDER || AP_MOTION_TRACE
    trace_hook::guard(static_cast<uint64_t>(esp_timer_get_time()),static_cast<uint32_t>(silent_ms));
#endif
    pwm_write_us(kPinEsc, kEscChannel, kEscNeutralUs);
  }
}

// ---- Reset CPU không dừng LEDC --------------------------------------------------------------------------------------
// Panic (abort, ngoại lệ, tràn stack), interrupt watchdog, task watchdog (trigger_panic) và esp_restart() trên
// ESP32-S3 với Arduino chỉ reset CPU (esp_restart_noos): LEDC và ma trận GPIO KHÔNG bị reset, và clk init sau reset
// CPU giữ các xung nhịp đang bật. Không làm gì thì xung ga cuối cùng tiếp tục suốt lúc in panic, ghi coredump, ROM,
// bootloader, initArduino, cho tới setup_outputs(). CPU chạy lại bằng XTAL nên APB có thể về 40 MHz và độ rộng xung
// LEDC có thể bị nhân đôi (1500 → ≈ 3000 µs): CẦN ĐO. Vì vậy, trong panic và trước esp_restart(): tách chân ESC khỏi
// LEDC và kéo xuống thấp (MẤT xung). Không ghi duty trung tính vì duty ở pha XTAL không đáng tin. Chân giữ thấp qua
// reset CPU tới khi setup_outputs() nối lại LEDC và ghi trung tính.
// Không phủ: bật nguồn/system reset/sụt áp (chân thả nổi lúc khởi động → cần điện trở kéo xuống ngoài, ví dụ ≈ 10 kΩ,
// trên dây tín hiệu ESC), treo cứng không vào được panic. Servo: có kéo thấp hay không là CHƯA CHỐT (giữ nguyên).
// Hành vi ESC khi mất xung: CHƯA CHỐT. Chỉ dùng thanh ghi và hàm ROM, nằm trong IRAM: gọi được khi cache flash tắt.
// CHƯA ĐO: xem README, "Trình tự thử trên bo", bước 2. (Biên dịch 29/09/2026 với chân giả: nằm ở IRAM, chỉ ghi thanh
// ghi và gọi esp_rom_gpio_connect_out_signal trong ROM — kiểm bằng objdump, cả 2.0.17 lẫn 3.3.12.)
[[maybe_unused]] IRAM_ATTR void esc_line_low_now() {
#if AP_ENABLE_PWM_OUTPUTS
  const uint32_t bit = 1u << (static_cast<uint32_t>(kPinEsc) & 31u);
  if (kPinEsc < 32) {
    REG_WRITE(GPIO_OUT_W1TC_REG, bit);       // mức ra = 0 TRƯỚC khi đổi nguồn tín hiệu: không có gai lên
    REG_WRITE(GPIO_ENABLE_W1TS_REG, bit);
  } else {
    REG_WRITE(GPIO_OUT1_W1TC_REG, bit);
    REG_WRITE(GPIO_ENABLE1_W1TS_REG, bit);
  }
  // Như gpio_output_enable() của ESP-IDF: chân lấy tín hiệu từ thanh ghi GPIO_OUT thay vì LEDC.
  esp_rom_gpio_connect_out_signal(static_cast<uint32_t>(kPinEsc), SIG_GPIO_OUT_IDX, false, false);
#endif
}

#if AP_ARDUINO_V3
// Arduino-ESP32 3.x: __wrap_esp_panic_handler của lõi (esp32-hal-misc.c) gọi hàm đăng ký bằng set_arduino_panic_handler()
// trước trình xử lý panic mặc định — CHỈ KHI liên kết có -Wl,--wrap=esp_panic_handler. Arduino IDE thêm cờ đó
// (platform.txt); PlatformIO/pioarduino 55.3.312 thì KHÔNG: không có cờ trong platformio.ini thì móc này không bao giờ
// được gọi (kiểm 29/09/2026 bằng objdump: panic_handler gọi thẳng esp_panic_handler). Trước móc, lõi còn dựng
// backtrace (handle_custom_backtrace, chạy từ flash), nên chân ESC xuống thấp muộn hơn bản 2.x: CẦN ĐO.
[[maybe_unused]] IRAM_ATTR void ap_on_panic(arduino_panic_info_t*, void*) { esc_line_low_now(); }
#endif

void setup_reset_hooks() {
#if AP_ENABLE_PWM_OUTPUTS
#if AP_ARDUINO_V3
  set_arduino_panic_handler(ap_on_panic, nullptr);
#endif
  // esp_restart()/ESP.restart(): chạy trước khi reset CPU. Arduino 2.x: panic đi qua __wrap_esp_panic_handler (dưới).
  (void)esp_register_shutdown_handler(&esc_line_low_now);
#endif
}

void start_output_guard() {
  esp_timer_create_args_t args = {};
  args.callback = &output_guard;
  args.name = "ap_out_guard";
  if (esp_timer_create(&args, &g_guard_timer) == ESP_OK) {
    esp_timer_start_periodic(g_guard_timer, 10 * 1000);
  }
}

void setup_task_watchdog() {
#if AP_ARDUINO_V3
  esp_task_wdt_config_t config = {};
  config.timeout_ms = kTaskWatchdogMs;
  config.idle_core_mask = 0;
  config.trigger_panic = true;
  if (esp_task_wdt_reconfigure(&config) != ESP_OK) {
    esp_task_wdt_init(&config);
  }
#else
  // IDF 4.4: đơn vị giây. Arduino 2.0.17 đã khởi tạo TWDT sẵn (5 s, sdkconfig); khi đó esp_task_wdt_init() ĐỔI thời
  // hạn và chế độ panic chứ không báo lỗi (esp_task_wdt.h của IDF 4.4). Sửa 30/09/2026, trước đó ghi nhầm "trả lỗi, giữ
  // 5 s". Kiểm 29/09/2026: thanh ghi TIMG0 của bản build này trong QEMU = 1 s (tầng ngắt) / 2 s (tầng reset hệ thống).
  // esp-emulator: một sketch thử (KHÔNG phải firmware này) gọi cùng esp_task_wdt_init(1, true) bị TWDT kích hoạt
  // ≈ 1,2 s sau khi loop() treo (docs/PHAN_CUNG_VA_HIEU_CHUAN.md). Firmware này CHƯA THỬ treo trong trình giả lập có
  // watchdog; trên bo thật: CẦN KIỂM.
  esp_task_wdt_init(1, true);
#endif
  esp_task_wdt_add(nullptr);
}

ap::ResetReason map_reset_reason(esp_reset_reason_t reason) {
  switch (reason) {
    case ESP_RST_POWERON: return ap::ResetReason::PowerOn;
    case ESP_RST_SW: return ap::ResetReason::Software;
    case ESP_RST_INT_WDT:
    case ESP_RST_TASK_WDT:
    case ESP_RST_WDT: return ap::ResetReason::Watchdog;
    case ESP_RST_BROWNOUT: return ap::ResetReason::Brownout;
    case ESP_RST_UNKNOWN: return ap::ResetReason::Unknown;
    default: return ap::ResetReason::Other;
  }
}

#if AP_MT6701_ENABLE
// Giữ nguyên hai byte để lớp thu nhận còn kiểm được từ FFFF nghi ngờ.
bool read_mt6701_word(uint8_t* high, uint8_t* low) {
  g_mt_wire.beginTransmission(static_cast<uint8_t>(AP_MT6701_ADDR));
  g_mt_wire.write(static_cast<uint8_t>(0x03));
  if (g_mt_wire.endTransmission(false) != 0) {
    return false;
  }
  if (g_mt_wire.requestFrom(static_cast<uint16_t>(AP_MT6701_ADDR), static_cast<uint8_t>(2), true) != 2) {
    while (g_mt_wire.available()) g_mt_wire.read();
    return false;
  }
  const int hi = g_mt_wire.read();
  const int lo = g_mt_wire.read();
  if (hi < 0 || lo < 0) {
    return false;
  }
  *high=static_cast<uint8_t>(hi);*low=static_cast<uint8_t>(lo);
  return true;
}

void mt6701_task(void*) {
  static_assert(configTICK_RATE_HZ>=1000,"MT6701 acquisition requires a 1 ms RTOS tick");
  ap::Mt6701Acquisition acquisition;
  TickType_t wake=xTaskGetTickCount();
  for (;;) {
    uint8_t hi=0,lo=0;
    const bool ok=read_mt6701_word(&hi,&lo);
    const uint64_t now_us=static_cast<uint64_t>(esp_timer_get_time());
    acquisition.update(now_us,ok,hi,lo);
#if AP_DIAGNOSTIC_RECORDER || AP_MOTION_TRACE
    trace_hook::raw(now_us,acquisition.sample_us(),hi,lo,ok,acquisition.raw(),acquisition.valid(),
                        acquisition.read_errors(),acquisition.glitches(),acquisition.timing_errors());
#endif
    MtSample sample;
    sample.valid=acquisition.valid();sample.raw=acquisition.raw();
    sample.sample_ms=static_cast<uint32_t>(acquisition.sample_us()/1000);
    sample.received_us=now_us;sample.errors=acquisition.errors();
    portENTER_CRITICAL(&g_mt_mux);
    g_mt_sample=sample;
    portEXIT_CRITICAL(&g_mt_mux);
    // Đọc quá hạn: bỏ nhịp đã lỡ, không chạy dồn nhiều lần để giả đủ cửa sổ.
    if(static_cast<int32_t>(xTaskGetTickCount()-wake)>1)wake=xTaskGetTickCount();
    vTaskDelayUntil(&wake,pdMS_TO_TICKS(1));
  }
}

void setup_mt6701() {
  g_mt_wire.begin(AP_MT6701_SDA, AP_MT6701_SCL, AP_MT6701_I2C_HZ);
  g_mt_wire.setTimeOut(2);
  ap::SpeedEstimatorConfig config;
  config.um_per_rev=AP_MT6701_UM_PER_REV;config.direction=AP_MT6701_DIRECTION;
  // Một lỗi thu nhận phải báo mất số đo ngay; không dùng lại tốc độ trước lỗi.
  config.max_failures=0;
  g_speed.begin(config);
  xTaskCreatePinnedToCore(mt6701_task,"ap_mt",4096,nullptr,2,nullptr,0);
}
#endif


#if AP_TOF_ENABLE
bool i2c_answers(uint8_t address) {
  Wire.beginTransmission(address);
  return Wire.endTransmission() == 0;
}

// Ghi thanh ghi I2C_SLAVE__DEVICE_ADDRESS (0x0001) của cảm biến đang ở `from`.
bool tof_move_address(uint8_t from, uint8_t to) {
  Wire.beginTransmission(from);
  Wire.write(static_cast<uint8_t>(0x00));
  Wire.write(static_cast<uint8_t>(0x01));
  Wire.write(static_cast<uint8_t>(to & 0x7F));
  return Wire.endTransmission() == 0;
}

// Khởi tạo cảm biến đang ở 0x29, đổi sang địa chỉ riêng, đo liên tục.
bool tof_start(int k) {
  if (!i2c_answers(kTofDefaultAddr)) {
    return false;                                      // cảm biến hỏng / chưa nối: không gọi driver trên địa chỉ trống
  }
  VL53L1X& sensor = g_tof_sensor[k];
  sensor.setBus(&Wire);
  sensor.setTimeout(300);                              // chỉ lúc khởi tạo, trước khi chạy vòng 10 ms
  if (!sensor.init()) {
    return false;
  }
  sensor.setAddress(kTofAddr[k]);
  if (!i2c_answers(kTofAddr[k])) {
    return false;
  }
  if (!sensor.setDistanceMode(VL53L1X::Short) || !sensor.setMeasurementTimingBudget(AP_TOF_TIMING_BUDGET_US)) {
    return false;
  }
  sensor.startContinuous(AP_TOF_PERIOD_MS);
  sensor.setTimeout(30);
  return true;
}

void tof_hold_shutdown(int k) {
  const uint8_t pin = static_cast<uint8_t>(kTofXshut[k]);
  // Con trước dùng open-drain khi LOW; không cấu hình push-pull HIGH ở bất kỳ lần thử lại nào.
  pinMode(pin, k == 0 ? OUTPUT_OPEN_DRAIN : OUTPUT);
  digitalWrite(pin, LOW);
}

// Riêng front khởi tạo theo trình tự đã xác minh lúc 20:36–20:42 ngày 02/12.
// Chỉ chạy trước vòng điều khiển (chưa có lệnh chạy); không tái khởi tạo chặn vòng 10 ms.
bool tof_start_front(bool* alias) {
  const uint8_t front_pin = static_cast<uint8_t>(kTofXshut[0]);
  for (int attempt = 0; attempt < 4; ++attempt) {
    tof_hold_shutdown(0);
    delay(60);
    if (i2c_answers(kTofDefaultAddr) || i2c_answers(kTofAddr[0])) {
      *alias = true;
      break;   // LOW nhưng địa chỉ vẫn trả lời: không thả thêm thiết bị vào bus đang mơ hồ
    }
    pinMode(front_pin, INPUT);                          // nhả Hi-Z, pull-up trên module kéo lên rail logic của nó
    bool ack = false;
    for (int wait_ms : {20, 50, 100, 200}) {
      delay(wait_ms);
      if (i2c_answers(kTofDefaultAddr)) { ack = true; break; }
    }
    if (ack) {
      g_tof_sensor[0] = VL53L1X();                       // reset vật lý trả địa chỉ mặc định, bỏ state driver cũ
      if (tof_start(0)) {
        if (!i2c_answers(kTofDefaultAddr)) return true;
        *alias = true;  // đã đổi địa chỉ nhưng 0x29 vẫn có thiết bị; giữ chốt dù ACK mất ở lần kiểm sau
        break;
      }
    }
  }
  tof_hold_shutdown(0);                                 // thất bại: giữ front tắt để cô lập với các con sau
  delay(60);
  return false;
}

// Khi vẫn thấy địa chỉ của con đáng ra đã tắt, không tin cả bank: tránh báo nhầm hướng vì alias.
void tof_isolation_fault() {
  for (int k = 0; k < 3; ++k) tof_hold_shutdown(k);
  g_tof.begin(ap::TofConfig{});                         // clear present, health và range cho tất cả
  Wire.setTimeOut(2);
}

void setup_tof() {
  g_tof.begin(ap::TofConfig{});
  Wire.begin(AP_TOF_SDA, AP_TOF_SCL, AP_TOF_I2C_HZ);
  Wire.setTimeOut(20);                                  // riêng bước khởi tạo; hạ về 2 ms trước vòng điều khiển
  for (int k = 0; k < 3; ++k) tof_hold_shutdown(k);       // #1–#3 tắt
  delay(60);
  // Chỉ #4 có thể tồn tại ở 0x29 hoặc 0x33 khi ba chân XSHUT đang LOW.
  for (int k = 0; k < 3; ++k) {
    if (i2c_answers(kTofAddr[k])) { tof_isolation_fault(); return; }
  }
  const bool default_ack = i2c_answers(kTofDefaultAddr);
  const bool right_ack = i2c_answers(kTofAddr[3]);
  if (default_ack && right_ack) { tof_isolation_fault(); return; }
  if (!default_ack && right_ack) {
    if (!tof_move_address(kTofAddr[3], kTofDefaultAddr)) { tof_isolation_fault(); return; }
    delay(2);
    if (!i2c_answers(kTofDefaultAddr) || i2c_answers(kTofAddr[3])) { tof_isolation_fault(); return; }
  }
  const bool right_ok = tof_start(3);
  g_tof.set_present(3, right_ok);
  if (i2c_answers(kTofDefaultAddr)) {                    // con phải chưa rời 0x29 hoặc có alias: không thả con khác
    tof_isolation_fault();
    return;
  }
  bool front_alias = false;
  const bool front_ok = tof_start_front(&front_alias);
  g_tof.set_present(0, front_ok);
  if (front_alias || (!front_ok && (i2c_answers(kTofDefaultAddr) || i2c_answers(kTofAddr[0])))) {
    tof_isolation_fault();
    return;
  }
  for (int k = 1; k < 3; ++k) {                          // rear/left: giữ trình tự đã đo tốt với dây thật
    digitalWrite(static_cast<uint8_t>(kTofXshut[k]), HIGH);
    delay(10);                                           // cảm biến khởi động ≈ 1,2 ms
    const bool ok = tof_start(k);
    g_tof.set_present(k, ok);
    if (!ok) {                                         // cô lập con lỗi để không trùng địa chỉ của con kế tiếp
      tof_hold_shutdown(k);
      delay(60);
      if (i2c_answers(kTofDefaultAddr) || i2c_answers(kTofAddr[k])) { tof_isolation_fault(); return; }
    } else if (i2c_answers(kTofDefaultAddr)) {
      tof_isolation_fault(); return;
    }
  }
  Wire.setTimeOut(2);
}

// Tương đương dataReady() của Pololu (GPIO__TIO_HV_STATUS bit 0 tích cực thấp), nhưng kiểm cả số byte thực nhận.
// last_status của thư viện chỉ theo endTransmission, không phát hiện requestFrom() bị lỗi.
bool tof_data_ready(int k, bool* ready) {
  const uint8_t addr = kTofAddr[k];
  const uint16_t reg = VL53L1X::GPIO__TIO_HV_STATUS;
  Wire.beginTransmission(addr);
  Wire.write(static_cast<uint8_t>(reg >> 8));
  Wire.write(static_cast<uint8_t>(reg));
  if (Wire.endTransmission() != 0 || Wire.requestFrom(static_cast<uint16_t>(addr), static_cast<uint8_t>(1), true) != 1) {
    return false;
  }
  const int v = Wire.read();
  if (v < 0) {
    return false;
  }
  *ready = (v & 1) == 0;
  return true;
}

// Pololu 1.3.1 readResults() không kiểm số byte requestFrom(17), last_status có thể chỉ là ghi cuối.
// Đọc đủ cùng burst RESULT__RANGE_STATUS trước read(false), rồi đối chiếu kết quả mà thư viện công bố.
// Phép đọc trước không xóa interrupt; read(false) vẫn làm DSS/calibration/interrupt clear như driver gốc.
bool tof_verified_result(int k, uint16_t* expected_mm, VL53L1X::RangeStatus* expected_status) {
  const uint8_t addr = kTofAddr[k];
  const uint16_t reg = VL53L1X::RESULT__RANGE_STATUS;
  Wire.beginTransmission(addr);
  Wire.write(static_cast<uint8_t>(reg >> 8));
  Wire.write(static_cast<uint8_t>(reg));
  if (Wire.endTransmission() != 0 || Wire.requestFrom(static_cast<uint16_t>(addr), static_cast<uint8_t>(17), true) != 17) {
    return false;
  }
  uint8_t raw[17];
  for (uint8_t& byte : raw) {
    const int v = Wire.read();
    if (v < 0) return false;
    byte = static_cast<uint8_t>(v);
  }
  // Layout và gain như Pololu 1.3.1 getRangingData (raw[2] stream_count; raw[13:15] corrected range).
  const uint16_t range = static_cast<uint16_t>((static_cast<uint16_t>(raw[13]) << 8) | raw[14]);
  *expected_mm = static_cast<uint16_t>((static_cast<uint32_t>(range) * 2011u + 0x400u) / 0x800u);
  switch (raw[0]) {
    case 1: case 2: case 3: case 17: *expected_status = VL53L1X::HardwareFail; break;
    case 13: *expected_status = VL53L1X::MinRangeFail; break;
    case 18: *expected_status = VL53L1X::SynchronizationInt; break;
    case 5: *expected_status = VL53L1X::OutOfBoundsFail; break;
    case 4: *expected_status = VL53L1X::SignalFail; break;
    case 6: *expected_status = VL53L1X::SigmaFail; break;
    case 7: *expected_status = VL53L1X::WrapTargetFail; break;
    case 12: *expected_status = VL53L1X::XtalkSignalFail; break;
    case 8: *expected_status = VL53L1X::RangeValidMinRangeClipped; break;
    case 9: *expected_status = raw[2] == 0 ? VL53L1X::RangeValidNoWrapCheckFail : VL53L1X::RangeValid; break;
    default: *expected_status = VL53L1X::None; break;
  }
  return true;
}

// Mỗi chu kỳ: chỉ đọc cảm biến đã có số mới (không chờ); lỗi bus không làm ngập vòng lặp.
void poll_tof(uint32_t now) {
  for (int offset = 0; offset < ap::kNumTof; ++offset) {
    const int k = (g_tof_next_index + offset) % ap::kNumTof;
    if (!g_tof.present(k)) {
      continue;
    }
    if (g_tof_retry_at[k] != 0 && static_cast<int32_t>(now - g_tof_retry_at[k]) < 0) {
      continue;
    }
    g_tof_retry_at[k] = 0;
    VL53L1X& sensor = g_tof_sensor[k];
    bool ready = false;
    if (!tof_data_ready(k, &ready)) {
      g_tof.sample(k, now, false, 0);                    // bus lỗi
      g_tof_retry_at[k] = now + kTofErrorRetryMs;
      continue;
    }
    if (!ready) {
      continue;
    }
    uint16_t expected_mm = 0;
    VL53L1X::RangeStatus expected_status = VL53L1X::None;
    if (!tof_verified_result(k, &expected_mm, &expected_status)) {
      g_tof.sample_status(k, now, false, false, 0);
      g_tof_retry_at[k] = now + kTofErrorRetryMs;
      continue;
    }
    const uint16_t mm = sensor.read(false);
    const auto status = sensor.ranging_data.range_status;
    // Health cần burst đủ byte + kết quả nhất quán và ghi cuối thành công. Không coi cache/đọc rỗng là kết quả mới.
    // SignalFail/SigmaFail/ngoài tầm vẫn có health nếu thực sự đọc ra status đó; health không phải hiệu chuẩn.
    const bool healthy = sensor.last_status == 0 && mm == expected_mm && status == expected_status && status != VL53L1X::None &&
                         status != VL53L1X::HardwareFail && status != VL53L1X::SynchronizationInt &&
                         (status != VL53L1X::RangeValid || mm > 0);  // "range valid" nhưng 0 mm: không tin stream
    g_tof.sample_status(k, now, healthy, status == VL53L1X::RangeValid, mm);
    if (!healthy) {
      g_tof_retry_at[k] = now + kTofErrorRetryMs;
    }
    g_tof_next_index = (k + 1) % ap::kNumTof;
    break; // 17-byte verified burst + driver read(false), không dồn 4 kết quả vào một tick 10 ms
  }
}
#endif

#if AP_IMU_ENABLE
constexpr uint32_t kImuReportUs = 10000;                 // 100 Hz

bool imu_enable_reports(Adafruit_BNO08x& bno) {
  return bno.enableReport(SH2_GYROSCOPE_CALIBRATED, kImuReportUs) &&
         bno.enableReport(SH2_LINEAR_ACCELERATION, kImuReportUs);
}

// Tác vụ riêng (lõi 0): khởi động, đọc báo cáo SH-2, bật lại báo cáo khi IMU tự reset. Luôn nhường CPU mỗi vòng.
void imu_task(void*) {
  static Adafruit_BNO08x bno(AP_IMU_RST);
  bool started = false;
  for (;;) {
    if (!started) {
      started = bno.begin_SPI(AP_IMU_CS, AP_IMU_INT, &SPI) && imu_enable_reports(bno);
      portENTER_CRITICAL(&g_imu_mux);
      g_imu.set_present(started);
      portEXIT_CRITICAL(&g_imu_mux);
      if (!started) {
        vTaskDelay(pdMS_TO_TICKS(2000));                 // chưa nối hay lỗi: thử lại sau 2 s
        continue;
      }
    }
    if (bno.wasReset()) {
      imu_enable_reports(bno);
    }
    if (digitalRead(AP_IMU_INT) == LOW) {                // có dữ liệu: đọc không phải chờ INT
      sh2_SensorValue_t value;
      if (bno.getSensorEvent(&value)) {
        const uint32_t now = millis();
        portENTER_CRITICAL(&g_imu_mux);
        if (value.sensorId == SH2_GYROSCOPE_CALIBRATED) {
          g_imu.gyro(now, value.un.gyroscope.x, value.un.gyroscope.y, value.un.gyroscope.z);
        } else if (value.sensorId == SH2_LINEAR_ACCELERATION) {
          g_imu.accel(now, value.un.linearAcceleration.x, value.un.linearAcceleration.y,
                      value.un.linearAcceleration.z);
        }
        portEXIT_CRITICAL(&g_imu_mux);
      }
    }
    vTaskDelay(1);
  }
}

void setup_imu() {
  ap::ImuConfig config;
  config.axes = ap::ImuAxes{AP_IMU_FWD_AXIS, AP_IMU_FWD_SIGN, AP_IMU_LEFT_AXIS, AP_IMU_LEFT_SIGN, AP_IMU_UP_AXIS,
                            AP_IMU_UP_SIGN};
  if (!g_imu.begin(config)) {
    return;                                              // gá cấu hình sai: không bao giờ báo IMU hợp lệ
  }
  pinMode(static_cast<uint8_t>(AP_IMU_WAKE), OUTPUT);
  digitalWrite(static_cast<uint8_t>(AP_IMU_WAKE), HIGH);  // PS0/WAKE cao: chế độ SPI, không đánh thức
  SPI.begin(AP_IMU_SCK, AP_IMU_MISO, AP_IMU_MOSI, AP_IMU_CS);
  xTaskCreatePinnedToCore(imu_task, "ap_imu", 4096, nullptr, 1, nullptr, 0);
}
#endif

ap::Inputs read_inputs(uint32_t now) {
  ap::Inputs in;
#if AP_MT6701_ENABLE
  MtSample sample;
  portENTER_CRITICAL(&g_mt_mux);
  sample=g_mt_sample;
  portEXIT_CRITICAL(&g_mt_mux);
  const uint64_t now_us=static_cast<uint64_t>(esp_timer_get_time());
  const bool ok=sample.valid && now_us>=sample.received_us && now_us-sample.received_us<=3000 &&
                sample.errors==g_mt_seen_errors;
  g_mt_seen_errors=sample.errors;
  g_speed.update(sample.sample_ms, ok, sample.raw);
  in.speed_valid = g_speed.valid();
  in.speed_mm_s = g_speed.speed_mm_s();
#if AP_DIAGNOSTIC_RECORDER || AP_MOTION_TRACE
  // Dùng mốc ms đúng như estimator đã nhận, đưa về đồng hồ us để lưu.
  const uint64_t sample_absolute_us = trace_hook::sample_ms_to_us(now_us,sample.sample_ms);
  trace_hook::input(now_us,sample_absolute_us,sample.received_us,g_speed.counts(),
      in.speed_mm_s,sample.errors,sample.raw,ok,in.speed_valid);
#endif
#endif
#if AP_TOF_ENABLE
  poll_tof(now);
#endif
  g_tof.fill(now, &in);
  portENTER_CRITICAL(&g_imu_mux);
  g_imu.fill(now, &in);                                  // không có IMU: luôn không hợp lệ
  portEXIT_CRITICAL(&g_imu_mux);
#if AP_STEER_FROM_SERVO
  in.steer_valid = true;
  in.steer_mrad = g_core.steer_ref_mrad();               // góc đặt của chu kỳ trước (lõi đã kẹp và dốc)
#endif
  (void)now;
  if (kPinEstop >= 0) {
    const int level = digitalRead(static_cast<uint8_t>(kPinEstop));
    in.estop = kEstopActiveLow ? (level == LOW) : (level == HIGH);
  }
  // CHƯA CÓ: đo điện áp. Góc lái: suy từ xung servo khi AP_STEER_FROM_SERVO=1.
  // Các số đo đó để *_valid = false: telemetry báo "không có số đo".
#if AP_MOTION_TRACE
  in.trace_recording_ready=ap::motion_trace::ready(static_cast<uint64_t>(esp_timer_get_time()),g_core.session_id());
#endif
  return in;
}

void read_host_bytes(uint32_t now) {
#if AP_DIAGNOSTIC_RECORDER
  (void)now; ap::diagnostic::receive(); return;
#elif AP_MOTION_TRACE
  ap::motion_trace::receive(g_core,now); return;
#else
  uint8_t buffer[64];
  int available = Serial.available();
  while (available > 0) {
    const size_t want = available < static_cast<int>(sizeof(buffer)) ? static_cast<size_t>(available) : sizeof(buffer);
    const size_t got = Serial.read(buffer, want);
    if (got == 0) {
      break;
    }
    g_core.receive(buffer, got, now);
    available = Serial.available();
  }
#endif
}

void flush_tx() {
#if AP_DIAGNOSTIC_RECORDER
  ap::diagnostic::flush(); return;
#elif AP_MOTION_TRACE
  ap::motion_trace::flush(g_core); return;
#else
  const size_t pending = g_core.tx_size();
  if (pending == 0) {
    return;
  }
  if (!Serial) {
    g_core.tx_clear();   // không có máy chủ USB: bỏ, tránh gửi telemetry cũ khi cắm lại (laptop thấy khoảng hở)
    return;
  }
  const int room = Serial.availableForWrite();
  if (room <= 0) {
    return;
  }
  const size_t n = Serial.write(g_core.tx_data(), pending < static_cast<size_t>(room) ? pending : static_cast<size_t>(room));
  g_core.tx_consume(n);
#endif
}

}  // namespace

#if !AP_ARDUINO_V3
// Arduino-ESP32 2.x (ESP-IDF 4.4) không có móc panic cho người dùng: bọc esp_panic_handler bằng cờ liên kết
// -Wl,--wrap=esp_panic_handler (platformio.ini). Định nghĩa luôn có mặt (kể cả khi AP_ENABLE_PWM_OUTPUTS=0, khi đó
// esc_line_low_now không làm gì) vì cờ liên kết không phụ thuộc cờ biên dịch. Chuyển sang 3.x (pioarduino) thì nhánh
// này tắt và dùng set_arduino_panic_handler, nhưng VẪN GIỮ cờ --wrap (lõi 3.x tự định nghĩa __wrap, xem ap_on_panic).
// Biên dịch 29/09/2026 (2.0.17): panic_handler của IDF gọi hàm này, hàm này gọi esp_panic_handler thật (objdump).
// Móc có thật sự chạy lúc panic hay không vẫn phải đo trên bo (abort() trong loop).
extern "C" void __real_esp_panic_handler(void* info);
extern "C" IRAM_ATTR void __wrap_esp_panic_handler(void* info) {
  esc_line_low_now();
  __real_esp_panic_handler(info);
}
#endif

void setup() {
  setup_outputs();                                       // trung tính trước mọi việc khác
  setup_reset_hooks();                                   // panic/esp_restart: kéo chân ESC xuống thấp (mất xung)
  if (kPinEstop >= 0) {
    // Điện trở kéo về phía mức TÍCH CỰC: hở mạch (đứt dây/tuột đầu nối) đọc là "đang nhấn" → FAULT, không bao giờ là
    // "nhả". Lõi chốt FAULT ở mọi trạng thái kể cả BOOT, nên khởi động khi đầu nối đang tuột cũng vào FAULT.
    pinMode(static_cast<uint8_t>(kPinEstop), kEstopActiveLow ? INPUT_PULLDOWN : INPUT_PULLUP);
  }
  Serial.begin(115200);                                  // USB CDC: baudrate không có ý nghĩa
#if defined(ARDUINO_USB_MODE) && ARDUINO_USB_MODE == 1 && defined(ARDUINO_USB_CDC_ON_BOOT) && ARDUINO_USB_CDC_ON_BOOT
  Serial.setTxTimeoutMs(0);                              // HWCDC: không chặn loop khi laptop không đọc
#endif
  uint32_t boot_id = esp_random() ^ static_cast<uint32_t>(esp_timer_get_time());
  if (boot_id == 0) {
    boot_id = 1;
  }
  ap::Config config;                                     // mặc định = FirmwareConfig() của bản tham chiếu Python
#ifdef AP_MAX_STEER_MRAD
  // Env có servo rộng hơn 524 mrad (27/11/2026): bo kẹp và báo giới hạn góc lái này trong HELLO_ACK, để laptop biết
  // đúng tầm lái. Lõi và bản tham chiếu Python giữ mặc định 524, nên vector mẫu không đổi.
  config.max_steer_mrad = AP_MAX_STEER_MRAD;
#endif
  // Gia tốc/giảm tốc của dốc tốc độ đặt (27/11/2026): mặc định 300/600/600 mm/s² làm ga lên đủ mất ≈ 250 ms sau lệnh
  // (đo trên xe qua cầu nối), người lái thấy trễ. Env có PWM đặt lại; bo báo các giá trị này trong HELLO_ACK.
#ifdef AP_MAX_ACCEL_MM_S2
  config.max_accel_mm_s2 = AP_MAX_ACCEL_MM_S2;
#endif
#ifdef AP_MAX_DECEL_MM_S2
  config.max_decel_mm_s2 = AP_MAX_DECEL_MM_S2;
#endif
#ifdef AP_STOP_DECEL_MM_S2
  config.stop_decel_mm_s2 = AP_STOP_DECEL_MM_S2;
#endif
  // Feedforward ga theo bản đồ ESC đo trên xe (30/11/2026): đo bằng chế độ chỉ đo (tools/thu_quang_dung.py ban_do_ga)
  // rồi đặt ở platformio.ini. Mặc định của lõi (100 ‰ + 2000 ‰ cho 1 m/s) là giả định.
#ifdef AP_DEADZONE_COMP_PERMILLE
  config.deadzone_comp_permille = AP_DEADZONE_COMP_PERMILLE;
#endif
#ifdef AP_FF_PERMILLE_PER_MPS
  config.ff_permille_per_mps = AP_FF_PERMILLE_PER_MPS;
#endif
  config.close_speed_loop = AP_CLOSE_SPEED_LOOP != 0;
#if AP_MT6701_ENABLE
  setup_mt6701();
#endif
#if AP_TOF_ENABLE
  setup_tof();                                           // retry front hữu hạn, trước khi bật task watchdog
  config.fw_minor = 1;                                   // upper nibble health trong mask ToF (wire v1 không đổi)
#endif
#if AP_IMU_ENABLE
  setup_imu();                                           // chỉ tạo tác vụ; khởi động IMU chạy ở lõi 0
#endif
#if AP_MT6701_ENABLE && AP_TOF_ENABLE
  // MT6701 variants have distinct HELLO versions so the host can enforce sensor-only mode.
  config.fw_minor = AP_ENABLE_PWM_OUTPUTS ? 4 : 3;
#endif
#if AP_LOW_DRIVE_BENCH
  ap::apply_low_drive_bench_profile(config);
#elif AP_THRESHOLD_BENCH
  ap::apply_threshold_bench_profile(config);
#endif
#if AP_MOTION_TRACE
  config.fw_minor=7;
  config.require_trace_recording=true;
  config.require_speed_feedback=true;
#endif
#if AP_SUPERVISED_CANDIDATE
  ap::apply_supervised_candidate_profile(config);
#endif
#if AP_GROUND_TRIAL
  ap::apply_ground_trial_profile(config);
#endif
#if AP_DISTANCE_TRIAL
  ap::apply_distance_trial_profile(config);
#endif
  const uint32_t now = millis();
  g_core.begin(config, now, boot_id, map_reset_reason(esp_reset_reason()));
#if AP_DIAGNOSTIC_RECORDER || AP_MOTION_TRACE
  trace_hook::begin(boot_id,static_cast<uint8_t>(map_reset_reason(esp_reset_reason())),
      g_diagnostic_pwm_ok,kPinEsc,AP_MT6701_UM_PER_REV,AP_MT6701_DIRECTION,kEscDirection);
#endif
  g_next_tick_ms = now;
  g_last_loop_ms.store(now, std::memory_order_release);
  setup_task_watchdog();
  start_output_guard();
}

void loop() {
  const uint32_t now = millis();
  g_last_loop_ms.store(now, std::memory_order_release);  // mốc này luôn <= millis() mà output_guard đọc sau nó
  read_host_bytes(now);
  if (static_cast<int32_t>(now - g_next_tick_ms) >= 0) {
    g_next_tick_ms += kTickMs;
    if (static_cast<int32_t>(now - g_next_tick_ms) >= 0) {
      g_next_tick_ms = now + kTickMs;                    // trễ nhiều chu kỳ: không chạy bù; lõi tự báo LOOP_OVERRUN
    }
    const ap::Outputs out = g_core.step(now, read_inputs(now));
#if AP_DIAGNOSTIC_RECORDER || AP_MOTION_TRACE
    // Đánh dấu ngay trước yêu cầu cập nhật PWM; thao tác đọc ToF đã kết thúc.
    const uint64_t output_time_us=static_cast<uint64_t>(esp_timer_get_time());
#endif
    apply_outputs(out);
#if AP_DIAGNOSTIC_RECORDER
    ap::diagnostic::output(static_cast<uint8_t>(out.state),static_cast<int16_t>(out.effort_permille),kEscNeutralUs,output_time_us);
#elif AP_MOTION_TRACE
    trace_hook::output(static_cast<uint8_t>(out.state),static_cast<int16_t>(out.effort_permille),
        static_cast<uint16_t>(esc_pulse_us(out.effort_permille)),output_time_us);
#endif
  }
  flush_tx();
  esp_task_wdt_reset();
}
