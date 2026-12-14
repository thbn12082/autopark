#pragma once
// Kho ghi dùng chung: ISR và tác vụ chỉ thêm bản ghi dưới khóa ngắn.
#include <Arduino.h>
#include <esp_timer.h>
#include <driver/gpio.h>
#include <climits>
#include "core/diagnostic_recorder.h"
#ifndef AP_GPIO4_HW_CAPTURE
#define AP_GPIO4_HW_CAPTURE 0
#endif
#if AP_GPIO4_HW_CAPTURE
#include <driver/mcpwm.h>
#include <soc/gpio_sig_map.h>
#include <soc/mcpwm_struct.h>
#include <soc/io_mux_reg.h>
#include <esp32-hal-cpu.h>
#include "core/capture_clock.h"
#endif

namespace ap::diagnostic {
static diag::Recorder recorder;
static portMUX_TYPE mux = portMUX_INITIALIZER_UNLOCKED;
static uint32_t boot_id = 0, capture_id = 0;
static uint8_t reset_reason = 0;
static bool pwm_ok = false;
static int esc_pin = 4;
static int32_t um_per_rev = 220980;
static int8_t mt_direction = 1, esc_direction = 1;
static diag::ControlRecord pending{};
static uint64_t pending_sample = 0, pending_received = 0;
static diag::ControlRecord latest_output{};
static uint64_t latest_output_time=0, latest_sample=0, latest_received=0;
static bool has_output=false;

static int32_t relative(uint64_t time, uint64_t start) {
  const int64_t d = time >= start ? static_cast<int64_t>(time-start) : -static_cast<int64_t>(start-time);
  return d < INT32_MIN ? INT32_MIN : d > INT32_MAX ? INT32_MAX : static_cast<int32_t>(d);
}
static uint64_t sample_ms_to_us(uint64_t now_us, uint32_t sample_ms) {
  // Nối lại epoch của millis(), nhân bằng 64 bit để không tràn sau 71 phút.
  const uint64_t now_ms=now_us/1000;
  const uint64_t age_ms=static_cast<uint32_t>(static_cast<uint32_t>(now_ms)-sample_ms);
  return age_ms<=now_ms?(now_ms-age_ms)*1000:0;
}
static bool capturing_at(uint64_t now) {
  return recorder.phase() == diag::Capturing && now >= recorder.header().started_us;
}
// Caller giữ mux. Đây là trạng thái đầu ra đang có hiệu lực, không phải một mẫu MT mới.
static bool initial_output_available(uint64_t now) {
  return has_output && now>=latest_output_time && now-latest_output_time<=20000 &&
      latest_output.state==1 && latest_output.effort_permille==0 &&
      latest_output.pwm_requested_us==1500 && latest_output.flags==3;
}
static bool record_initial_output(uint64_t start) {
  if(!initial_output_available(start))return false;
  auto snapshot=latest_output;
  snapshot.t_us=0;
  snapshot.sample_us=relative(latest_sample,start);
  snapshot.received_us=relative(latest_received,start);
  return recorder.add_control(snapshot);
}
#if AP_GPIO4_HW_CAPTURE
static bool capture_edge(mcpwm_unit_t, mcpwm_capture_channel_id_t,
                         const cap_event_data_t* event, void*) {
  // CAP0 chốt thời điểm cạnh bằng phần cứng. CAP1 chỉ làm mốc phần mềm,
  // không nối chân mới và không bật ngắt CAP1.
  const uint64_t before=static_cast<uint64_t>(esp_timer_get_time());
  MCPWM0.cap_chn_cfg[1].capn_sw=1;
  const uint32_t reference=MCPWM0.cap_chn[1].capn_value;
  const uint64_t after=static_cast<uint64_t>(esp_timer_get_time());
  uint64_t edge=0;
  const bool valid=ap::capture_time_us(event->cap_value,reference,before,after,edge);
  portENTER_CRITICAL_ISR(&mux);
  if (!valid && capturing_at(after)) {
    // Bản ghi không đáng tin được đánh dấu mất cạnh và đóng băng, không bỏ im lặng.
    recorder.add_edge({static_cast<uint32_t>(after-recorder.header().started_us),2});
  } else if (valid && capturing_at(edge)) {
    const uint8_t level=event->cap_edge==MCPWM_POS_EDGE?1:0;
    recorder.add_edge({static_cast<uint32_t>(edge-recorder.header().started_us),level});
  }
  portEXIT_CRITICAL_ISR(&mux);
  return false;
}
#endif
static uint8_t capture_flags() { return AP_GPIO4_HW_CAPTURE?4:0; }
// ISR chỉ ghi thời điểm/mức chân; không Serial, không tính COBS hoặc cấp phát.
static void ARDUINO_ISR_ATTR edge_isr() {
  const uint64_t now = static_cast<uint64_t>(esp_timer_get_time());
  const uint8_t level = static_cast<uint8_t>(gpio_get_level(static_cast<gpio_num_t>(esc_pin)));
  portENTER_CRITICAL_ISR(&mux);
  if (capturing_at(now)) recorder.add_edge({static_cast<uint32_t>(now-recorder.header().started_us),level});
  portEXIT_CRITICAL_ISR(&mux);
}
static void begin(uint32_t boot, uint8_t reset, bool setup_ok, int pin, int32_t scale, int8_t mt, int8_t esc) {
  boot_id=boot; reset_reason=reset; pwm_ok=setup_ok; esc_pin=pin;
  has_output=false;
  um_per_rev=scale; mt_direction=mt; esc_direction=esc;
  // Arduino 2.0.17 bật input của pad khi gắn ngắt, giữ nguyên chức năng LEDC output.
#if AP_GPIO4_HW_CAPTURE
  // Bật ngõ vào cùng pad, giữ ma trận ngõ ra LEDC đang nối GPIO4.
  // gpio_set_direction(INPUT_OUTPUT) của IDF 4.4 nối OUT về GPIO_OUT,
  // làm mất đường LEDC. Chỉ bật bit IE của pad, tuyệt đối không đổi OUT_SEL.
  PIN_INPUT_ENABLE(GPIO_PIN_MUX_REG[esc_pin]);
  gpio_matrix_in(static_cast<uint32_t>(esc_pin),PWM0_CAP0_IN_IDX,false);
  mcpwm_capture_config_t config{};
  config.cap_edge=static_cast<mcpwm_capture_on_edge_t>(MCPWM_POS_EDGE|MCPWM_NEG_EDGE);
  config.cap_prescale=1;config.capture_cb=capture_edge;
  pwm_ok=pwm_ok && getApbFrequency()==80000000 &&
      mcpwm_capture_enable_channel(MCPWM_UNIT_0,MCPWM_SELECT_CAP0,&config)==ESP_OK;
  MCPWM0.cap_chn_cfg[1].val=0;
  MCPWM0.cap_chn_cfg[1].capn_en=1;
#else
  attachInterrupt(static_cast<uint8_t>(esc_pin),edge_isr,CHANGE);
#endif
}
static void raw(uint64_t now, uint64_t sample, uint8_t hi, uint8_t lo, bool transport_ok,
                uint16_t mean, bool valid, uint32_t reads, uint32_t jumps, uint32_t timing) {
  portENTER_CRITICAL(&mux);
  if (capturing_at(now)) {
    const auto start=recorder.header().started_us;
    recorder.add_raw({static_cast<uint32_t>(now-start),relative(sample,start),mean,hi,lo,
                      reads,jumps,timing,static_cast<uint8_t>((transport_ok?1:0)|(valid?2:0))});
  }
  portEXIT_CRITICAL(&mux);
}
static void input(uint64_t /*thời điểm đọc đầu vào*/, uint64_t sample, uint64_t received, int64_t counts,
                  int32_t speed, uint32_t errors, uint16_t mean, bool input_ok, bool speed_valid) {
  pending_sample=sample; pending_received=received;
  pending={}; pending.counts=counts; pending.speed_mm_s=speed; pending.errors=errors;
  pending.mean_raw=mean; pending.flags=static_cast<uint8_t>((input_ok?1:0)|(speed_valid?2:0));
}
static void output(uint8_t state, int16_t effort, uint16_t requested, uint64_t output_time=0) {
  // Mốc yêu cầu đầu ra, không lấy mốc đầu vào trước I²C/ToF để ghi lùi thời gian phát xung.
  // Thời điểm lấy mẫu và nhận MT vẫn giữ riêng để phát lại tốc độ đúng cửa sổ.
  if(!output_time)output_time=static_cast<uint64_t>(esp_timer_get_time());
  portENTER_CRITICAL(&mux);
  latest_output=pending;
  latest_output.state=state;latest_output.effort_permille=effort;latest_output.pwm_requested_us=requested;
  latest_output_time=output_time;latest_sample=pending_sample;latest_received=pending_received;has_output=true;
  if (capturing_at(output_time)) {
    const auto start=recorder.header().started_us;
    pending.t_us=static_cast<uint32_t>(output_time-start);
    pending.sample_us=relative(pending_sample,start); pending.received_us=relative(pending_received,start);
    pending.state=state; pending.effort_permille=effort; pending.pwm_requested_us=requested;
    recorder.add_control(pending);
  }
  portEXIT_CRITICAL(&mux);
}
static void guard(uint64_t now, uint32_t gap) {
  portENTER_CRITICAL(&mux);
  if(capturing_at(now)) recorder.add_guard({static_cast<uint32_t>(now-recorder.header().started_us),gap});
  portEXIT_CRITICAL(&mux);
}
}
