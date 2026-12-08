// MT6701 wheel-speed bench with finite GPIO4 drive pulses and raw I2C angle capture.
#include <Arduino.h>
#include <driver/gpio.h>
#include <driver/rmt.h>
#include <esp_rom_gpio.h>
#include <esp_system.h>
#include <esp_task_wdt.h>
#include <esp_timer.h>
#include <hal/gpio_ll.h>
#include <soc/gpio_reg.h>
#include <soc/gpio_sig_map.h>
#include <soc/soc.h>

#include <atomic>
#include <cstring>

#include "mt_capture.h"

namespace {
constexpr gpio_num_t ESC = GPIO_NUM_4;
constexpr rmt_channel_t CH = RMT_CHANNEL_0;
constexpr uint32_t N = 40, ACTIVE = 30, PERIOD_US = 20000,
                   TRAIN_US = N * PERIOD_US;
constexpr uint32_t NEUTRAL_BLOCKS = 4, PREP_LIMIT_MS = 180000, COAST_MS = 2000;
constexpr uint16_t NEUTRAL_US = 1500, TEST_US = 1600;
static_assert(N + 1 <= RMT_MEM_ITEM_NUM,
              "Full RMT train fits in a single memory block");
static_assert(TRAIN_US == 800000 && ACTIVE * PERIOD_US == 600000 &&
                  TEST_US <= 1625,
              "No unbounded throttle");
static_assert(ESC == 4, "Bench ESC wiring fixed");
enum class Phase { IDLE, DRY, DRY_OK, ARMING, READY, SHOT, DONE, FAULT };
Phase phase = Phase::IDLE;
std::atomic<bool> faulted{false}, configured{false};
std::atomic<uint32_t> last_loop{0};
esp_timer_handle_t guard = nullptr;
portMUX_TYPE pad_mux = portMUX_INITIALIZER_UNLOCKED;
volatile uint32_t rises = 0, falls = 0, bad = 0, prev_rise = 0, rise_at = 0,
                  low_width = 65535, high_width = 0;
volatile uint32_t last_global_rise = 0;
volatile bool measuring = false, block_shot = false, require_cross = false;
uint32_t nonce = 0, token = 0, last_report = 0, tx_started = 0,
         prep_started = 0, neutral_count = 0;
uint32_t done_at = 0;
bool wdt_registered = false, block_active = false, used = false, dry_ok = false,
     pending = false, tx_shot = false, capture_frozen = false, log_done = false;
char command[48] = {};
size_t command_len = 0;
bool command_overflow = false;
const char* fault_reason = "none";

IRAM_ATTR void low_now() {
  REG_WRITE(GPIO_OUT_W1TC_REG, 1u << 4);
  REG_WRITE(GPIO_ENABLE_W1TS_REG, 1u << 4);
  esp_rom_gpio_connect_out_signal(4, SIG_GPIO_OUT_IDX, false, false);
}
void fail(const char* why) {
  fault_reason = why;
  faulted.store(true);
  low_now();
}
void guard_cb(void*) {
  if (configured.load()) {
    const auto last = last_loop.load();
    if (static_cast<int32_t>(millis() - last) > 100) {
      faulted.store(true);
      low_now();
    }
  }
}
bool ok(esp_err_t e, const char* why) {
  if (e != ESP_OK) {
    fail(why);
    return false;
  }
  return true;
}
const char* name(Phase p) {
  switch (p) {
    case Phase::IDLE:
      return "IDLE";
    case Phase::DRY:
      return "DRY";
    case Phase::DRY_OK:
      return "DRY_OK";
    case Phase::ARMING:
      return "ARMING";
    case Phase::READY:
      return "READY";
    case Phase::SHOT:
      return "SHOT";
    case Phase::DONE:
      return "DONE";
    default:
      return "FAULT";
  }
}
void IRAM_ATTR pad_edge() {
  uint32_t t = static_cast<uint32_t>(esp_timer_get_time());
  bool high = (REG_READ(GPIO_IN_REG) & (1u << 4)) != 0;
  portENTER_CRITICAL_ISR(&pad_mux);
  if (measuring) {
    if (high) {
      if (rises) {
        uint32_t dt = t - prev_rise;
        if (dt < 19900 || dt > 20100) ++bad;
      } else if (require_cross) {
        uint32_t dt = t - last_global_rise;
        if (dt < 19900 || dt > 30000) ++bad;
      }
      if (rises != falls) ++bad;
      ++rises;
      prev_rise = rise_at = last_global_rise = t;
    } else {
      if (rises != falls + 1) ++bad;
      uint32_t width = t - rise_at,
               expect = (block_shot && falls < ACTIVE) ? TEST_US : NEUTRAL_US;
      if (width + 40 < expect || width > expect + 40) ++bad;
      if (width < low_width) low_width = width;
      if (width > high_width) high_width = width;
      ++falls;
    }
  }
  portEXIT_CRITICAL_ISR(&pad_mux);
}
bool wheel_is_still() {
  return mt_capture::still();
}
bool clock_good() {
  uint32_t hz = 0;
  bool loop = true;
  rmt_source_clk_t clk = RMT_BASECLK_APB;
  if (!ok(rmt_get_counter_clock(CH, &hz), "clock_read") ||
      !ok(rmt_get_source_clk(CH, &clk), "source_read") ||
      !ok(rmt_get_tx_loop_mode(CH, &loop), "loop_read"))
    return false;
  if (hz != 1000000 || clk != RMT_BASECLK_XTAL || loop ||
      RMT.sys_conf.sclk_sel != 3 || RMT.chnconf0[0].div_cnt_n != 40 ||
      RMT.sys_conf.sclk_div_num != 0 || RMT.sys_conf.sclk_div_a != 0) {
    fail("clock_mismatch");
    return false;
  }
  return true;
}
void print_status() {
  Serial.printf(
      "BENCH_STATUS nonce=%08lx phase=%s configured=%u fault=%u dry=%u used=%u "
      "token=%08lx sensor=MT6701\n",
      (unsigned long)nonce, name(phase), configured.load(), faulted.load(),
      dry_ok && !faulted.load(), used, (unsigned long)token);
}
void start_block(bool shot, bool cross) {
  if (block_active || faulted.load() || !configured.load() || !clock_good()) {
    fail("start_block");
    return;
  }
  if (shot && (phase != Phase::SHOT || !used || !dry_ok)) {
    fail("shot_guard");
    return;
  }
  rmt_item32_t items[N + 1] = {};
  for (uint32_t i = 0; i < N; ++i) {
    uint16_t h = (shot && i < ACTIVE) ? TEST_US : NEUTRAL_US;
    items[i].level0 = 1;
    items[i].duration0 = h;
    items[i].level1 = 0;
    items[i].duration1 = PERIOD_US - h;
  }
  // No RMT driver refill, no loop. Last item is explicit zero terminator.
  if (!ok(rmt_fill_tx_items(CH, items, N + 1, 0), "fill")) return;
  portENTER_CRITICAL(&pad_mux);
  rises = falls = bad = prev_rise = rise_at = high_width = 0;
  low_width = 65535;
  measuring = true;
  block_shot = shot;
  require_cross = cross;
  portEXIT_CRITICAL(&pad_mux);
  if (faulted.load()) {
    low_now();
    return;
  }
  if (cross) {
    portENTER_CRITICAL(&pad_mux);
    uint32_t last = last_global_rise;
    portEXIT_CRITICAL(&pad_mux);
    uint32_t gap = static_cast<uint32_t>(esp_timer_get_time()) - last;
    if (gap < 19900 || gap > 28500) {
      fail("stale_cross_gap");
      return;
    }
  }
  if (phase == Phase::SHOT && !wheel_is_still()) {
    fail("pre_shot_motion");
    return;
  }
  tx_started = static_cast<uint32_t>(esp_timer_get_time());
  tx_shot = shot;
  if (phase == Phase::SHOT) {
    mt_capture::start(tx_started);
  }
  if (!ok(rmt_tx_start(CH, true), "tx_start")) return;
  block_active = true;
}
void start_dry() {
  if (phase != Phase::IDLE || !configured.load() || faulted.load()) {
    fail("dry_state");
    return;
  }
  phase = Phase::DRY;
  neutral_count = 0;
  start_block(false, false);
}
void start_prep() {
  if (phase != Phase::DRY_OK || !dry_ok || used || faulted.load()) {
    fail("prep_state");
    return;
  }
  phase = Phase::ARMING;
  neutral_count = 0;
  prep_started = millis();
  token = esp_random();
  if (!token || token == nonce) token = nonce ^ 0xa5b6c7d8u;
  if (!token) token = 1;
  start_block(false, false);
}
void request_shot() {
  if (phase != Phase::READY || !dry_ok || used || !block_active || tx_shot ||
      faulted.load() || millis() - prep_started >= PREP_LIMIT_MS ||
      !wheel_is_still()) {
    fail("shot_state");
    return;
  }
  // Consumed before any actual non-neutral powered output. Never cleared before
  // physical reset.
  used = true;
  pending = true;
}
void read_command() {
  for (unsigned i = 0; i < 64 && Serial.available(); ++i) {
    char c = (char)Serial.read();
    if (c == '\n') {
      command[command_len] = 0;
      char dry[32], prep[32], shot[32];
      snprintf(dry, sizeof(dry), "DRY %08lx", (unsigned long)nonce);
      snprintf(prep, sizeof(prep), "PREP %08lx", (unsigned long)nonce);
      snprintf(shot, sizeof(shot), "SHOT %08lx", (unsigned long)token);
      if (command_overflow)
        fail("command_overflow");
      else if (strcmp(command, "STOP") == 0)
        fail("stop");
      else if (strcmp(command, dry) == 0)
        start_dry();
      else if (strcmp(command, prep) == 0)
        start_prep();
      else if (strcmp(command, shot) == 0 && token)
        request_shot();
      else
        fail("invalid_command");
      command_len = 0;
      command_overflow = false;
    } else if (c < 32 || c > 126) {
      fail("non_ascii_command");
      return;
    } else {
      if (command_len < sizeof(command) - 1)
        command[command_len++] = c;
      else
        command_overflow = true;
    }
  }
}
void complete_block() {
  if (!block_active) return;
  uint32_t now = static_cast<uint32_t>(esp_timer_get_time());
  if (now - tx_started < TRAIN_US + 500) return;
  block_active = false;
  portENTER_CRITICAL(&pad_mux);
  measuring = false;
  uint32_t r = rises, f = falls, b = bad, lo = low_width, hi = high_width;
  portEXIT_CRITICAL(&pad_mux);
  bool idle = (REG_READ(GPIO_IN_REG) & (1u << 4)) == 0;
  bool pass = !faulted.load() && r == N && f == N && !b && idle && clock_good();
  if (!pass) {
    fail("pad_validation");
    Serial.printf(
        "BLOCK kind=%s pass=0 rises=%lu falls=%lu bad=%lu min_us=%lu "
        "max_us=%lu idle_low=%u\n",
        tx_shot ? "SHOT" : "NEUTRAL", (unsigned long)r, (unsigned long)f,
        (unsigned long)b, (unsigned long)lo, (unsigned long)hi, idle);
    return;
  }
  Serial.printf(
      "BLOCK kind=%s pass=1 rises=%lu falls=%lu bad=%lu min_us=%lu max_us=%lu "
      "idle_low=%u\n",
      tx_shot ? "SHOT" : "NEUTRAL", (unsigned long)r, (unsigned long)f,
      (unsigned long)b, (unsigned long)lo, (unsigned long)hi, idle);
  if (phase == Phase::DRY) {
    if (++neutral_count == NEUTRAL_BLOCKS) {
      dry_ok = true;
      phase = Phase::DRY_OK;
      Serial.println("DRY_RESULT pass=1");
    } else {
      start_block(false, true);
    }
    return;
  }
  if (phase == Phase::ARMING || phase == Phase::READY) {
    if (!wheel_is_still() ||
        millis() - prep_started >= PREP_LIMIT_MS) {
      fail("motion_or_prep_timeout");
      return;
    }
    ++neutral_count;
    if (pending) {
      pending = false;
      phase = Phase::SHOT;
      start_block(true, true);
      return;
    }
    if (neutral_count >= NEUTRAL_BLOCKS) phase = Phase::READY;
    start_block(false, true);
    return;
  }
  if (phase == Phase::SHOT && tx_shot) {
    // End of the single finite shot: no signal restoration or automatic
    // restart.
    low_now();
    phase = Phase::DONE;
    done_at = millis();
    Serial.printf(
        "MT_SHOT_RESULT pass=1 rises=%lu falls=%lu bad=%lu idle_low=%u "
        "samples=%lu errors=%lu\n",
        (unsigned long)r, (unsigned long)f, (unsigned long)b, idle,
        (unsigned long)mt_capture::count, (unsigned long)mt_capture::errors);
    return;
  }
  fail("unexpected_block");
}
void capture_done() {
  if (!capture_frozen && millis() - done_at >= COAST_MS) {
    mt_capture::finish();
    capture_frozen = true;
  }
  if (capture_frozen && !log_done) {
    log_done = mt_capture::print_capture();
  }
}
}  // namespace
extern "C" void __real_esp_panic_handler(void*);
extern "C" IRAM_ATTR void __wrap_esp_panic_handler(void* p) {
  low_now();
  __real_esp_panic_handler(p);
}
void setup() {
  low_now();
  Serial.begin(115200);
#if defined(ARDUINO_USB_MODE) && ARDUINO_USB_MODE == 1
  Serial.setTxTimeoutMs(0);
#endif
  if (!ok(esp_register_shutdown_handler(low_now), "shutdown")) return;
  if (!ok(esp_task_wdt_init(1, true), "watchdog_init")) return;
  if (esp_task_wdt_status(nullptr) != ESP_OK &&
      !ok(esp_task_wdt_add(nullptr), "watchdog_add"))
    return;
  wdt_registered = true;
  esp_timer_create_args_t args = {};
  args.callback = guard_cb;
  args.name = "bench_guard";
  if (!ok(esp_timer_create(&args, &guard), "guard_create") ||
      !ok(esp_timer_start_periodic(guard, 10000), "guard_start"))
    return;
  rmt_config_t cfg = {};
  cfg.rmt_mode = RMT_MODE_TX;
  cfg.channel = CH;
  cfg.gpio_num = ESC;
  cfg.clk_div = 40;
  cfg.mem_block_num = 1;
  cfg.flags = RMT_CHANNEL_FLAGS_AWARE_DFS;
  cfg.tx_config.loop_en = false;
  cfg.tx_config.carrier_en = false;
  cfg.tx_config.idle_output_en = true;
  cfg.tx_config.idle_level = RMT_IDLE_LEVEL_LOW;
  if (!ok(rmt_config(&cfg), "rmt_config") ||
      !ok(rmt_set_clk_div(CH, 40), "div") ||
      !ok(rmt_set_tx_loop_mode(CH, false), "loop") ||
      !ok(rmt_set_idle_level(CH, true, RMT_IDLE_LEVEL_LOW), "idle") ||
      !clock_good())
    return;
  gpio_ll_input_enable(&GPIO, ESC);
  attachInterrupt(digitalPinToInterrupt(ESC), pad_edge, CHANGE);
  if (!mt_capture::begin()) {
    fail("mt_i2c_begin");
    return;
  }
  nonce = esp_random();
  if (!nonce) nonce = 1;
  last_loop.store(millis());
  configured.store(true);
}
void loop() {
  last_loop.store(millis());
  if (wdt_registered && esp_task_wdt_reset() != ESP_OK) fail("watchdog_feed");
  if (faulted.load()) {
    low_now();
    phase = Phase::FAULT;
  }
  if (!faulted.load()) {

    if ((phase == Phase::ARMING || phase == Phase::READY) &&
        (millis() - prep_started >= PREP_LIMIT_MS || !wheel_is_still()))
      fail("motion_or_timeout");
    if (block_active) {
      portENTER_CRITICAL(&pad_mux);
      uint32_t b = bad;
      portEXIT_CRITICAL(&pad_mux);
      if (b) fail("pad_edge_fault");
    }
    if (!faulted.load()) read_command();
    if (!faulted.load()) complete_block();
    if (phase == Phase::DONE) capture_done();
    // Finish a neutral block before an I2C transaction can delay its successor.
    const uint32_t elapsed = static_cast<uint32_t>(esp_timer_get_time()) - tx_started;
    if (!capture_frozen && (!block_active || elapsed < TRAIN_US - 10000)) {
      mt_capture::poll();
    }
  }
  if (millis() - last_report >= 250) {
    last_report = millis();
    print_status();
    mt_capture::print_status();
    if (faulted.load()) Serial.printf("BENCH_FAULT reason=%s\n", fault_reason);
  }
  delay(1);
}
