#include "diagnostic_recorder.h"
#include "cobs.h"
#include "crc16.h"
#include <limits>

namespace ap::diag {
namespace {

// Ghi từng trường theo thứ tự byte thấp trước, không sao chép bố cục cấu trúc.
struct Writer {
    uint8_t data[Recorder::kMaxRawFrameSize];
    std::size_t size = 0;
    void u8(uint8_t v) { data[size++] = v; }
    void u16(uint16_t v) {
        for (unsigned i = 0; i < 2; ++i) u8(static_cast<uint8_t>(v >> (8 * i)));
    }
    void u32(uint32_t v) {
        for (unsigned i = 0; i < 4; ++i) u8(static_cast<uint8_t>(v >> (8 * i)));
    }
    void u64(uint64_t v) {
        for (unsigned i = 0; i < 8; ++i) u8(static_cast<uint8_t>(v >> (8 * i)));
    }
};

static_assert(Recorder::kMaxRawFrameSize >= 51);
static_assert(Recorder::kRawCapacity + Recorder::kControlCapacity +
              Recorder::kEdgeCapacity + Recorder::kGuardCapacity + 2 <= 65536);
}

bool Recorder::start(const Header& h) {
    if (phase_ != Idle || h.capture_id == 0 ||
        h.duration_us < 100000 || h.duration_us > 4000000 ||
        h.um_per_rev <= 0 || h.flags > 7 ||
        (h.mt_direction != 1 && h.mt_direction != -1) ||
        (h.esc_direction != 1 && h.esc_direction != -1)) return false;
    header_ = h;
    end_ = End{};
    latest_t_us_ = 0;
    phase_ = Capturing;
    return true;
}

void Recorder::freeze(uint32_t elapsed_us, uint8_t reason) {
    end_.ended_us = elapsed_us > header_.duration_us ? header_.duration_us : elapsed_us;
    // Các loại có thể được thêm xen kẽ; kết thúc không đứng trước dữ liệu đã lưu.
    if (end_.ended_us < latest_t_us_) end_.ended_us = latest_t_us_;
    end_.reason = reason;
    phase_ = Frozen;
}

bool Recorder::expire(uint32_t elapsed_us) {
    if (phase_ != Capturing || elapsed_us < header_.duration_us) return false;
    freeze(header_.duration_us, 1);
    return true;
}

bool Recorder::abort(uint32_t elapsed_us) {
    if (phase_ != Capturing) return false;
    freeze(elapsed_us, 2);
    return true;
}

bool Recorder::clear() {
    if (phase_ == Capturing) return false;
    phase_ = Idle;
    header_ = Header{};
    end_ = End{};
    latest_t_us_ = 0;
    // Không xóa các mảng lớn; số lượng bằng không làm dữ liệu cũ không thể truy cập.
    return true;
}

void Recorder::reject_command() {
    // Bản đã đóng băng bất biến, kể cả siêu dữ liệu trong khung kết thúc.
    if (phase_ != Frozen && end_.rejected_commands != std::numeric_limits<uint32_t>::max())
        ++end_.rejected_commands;
}

template<class T, std::size_t N>
bool Recorder::append(const T& record, T (&buffer)[N], uint32_t& count,
                      uint32_t& dropped, bool valid) {
    if (phase_ != Capturing) return false;
    if (record.t_us >= header_.duration_us) {
        expire(record.t_us);
        return false;
    }
    // Mọi mẫu không lưu được trong thời gian thu đều có dấu vết. Sai miền/đồng hồ
    // cũng đóng bộ đệm như overflow; không được lặng lẽ bỏ mẫu rồi báo đủ dữ liệu.
    if (!valid || (count != 0 && record.t_us < buffer[count - 1].t_us) || count == N) {
        ++dropped;
        freeze(record.t_us, 3);
        return false;
    }
    buffer[count++] = record;
    if (record.t_us > latest_t_us_) latest_t_us_ = record.t_us;
    return true;
}

bool Recorder::add_raw(const RawRecord& r) {
    // Cờ không hợp lệ về phép đo vẫn được lưu; chỉ từ chối bit ngoài hợp đồng.
    return append(r, raw_, end_.raw_count, end_.raw_dropped, r.flags <= 3);
}
bool Recorder::add_control(const ControlRecord& r) {
    return append(r, control_, end_.control_count, end_.control_dropped, r.flags <= 3);
}
bool Recorder::add_edge(const EdgeRecord& r) {
    // Giữ cả mức lặp để bộ phân tích phát hiện cạnh bị thiếu.
    return append(r, edges_, end_.edge_count, end_.edge_dropped, r.level <= 1);
}
bool Recorder::add_guard(const GuardRecord& r) {
    return append(r, guards_, end_.guard_count, end_.guard_dropped, true);
}

std::size_t Recorder::frame_count() const {
    if (phase_ != Frozen) return 0;
    return 2 + end_.raw_count + end_.control_count + end_.edge_count + end_.guard_count;
}

std::size_t Recorder::frame_at(std::size_t index, uint8_t* out, std::size_t cap) const {
    if (phase_ != Frozen || out == nullptr || index >= frame_count()) return 0;
    uint8_t type = 0xA0;
    std::size_t slot = 0;
    if (index != 0) {
        slot = index - 1;
        if (slot < end_.raw_count) type = 0xA1;
        else {
            slot -= end_.raw_count;
            if (slot < end_.control_count) type = 0xA2;
            else {
                slot -= end_.control_count;
                if (slot < end_.edge_count) type = 0xA3;
                else {
                    slot -= end_.edge_count;
                    type = slot < end_.guard_count ? 0xA4 : 0xA5;
                }
            }
        }
    }
    Writer w;
    w.u8(2); w.u8(type); w.u32(header_.capture_id); w.u16(static_cast<uint16_t>(index));
    switch (type) {
    case 0xA0:
        w.u32(header_.boot_id); w.u64(header_.started_us); w.u32(header_.duration_us);
        w.u32(static_cast<uint32_t>(header_.um_per_rev));
        w.u8(static_cast<uint8_t>(header_.mt_direction));
        w.u8(static_cast<uint8_t>(header_.esc_direction));
        w.u8(header_.flags); w.u8(header_.reset_reason);
        break;
    case 0xA1: {
        const auto& r = raw_[slot];
        w.u32(r.t_us); w.u32(static_cast<uint32_t>(r.sample_us));
        w.u16(r.mean_raw); w.u8(r.hi); w.u8(r.lo);
        w.u32(r.read_errors); w.u32(r.glitches); w.u32(r.timing_errors); w.u8(r.flags);
        break;
    }
    case 0xA2: {
        const auto& r = control_[slot];
        w.u32(r.t_us); w.u32(static_cast<uint32_t>(r.sample_us));
        w.u32(static_cast<uint32_t>(r.received_us)); w.u64(static_cast<uint64_t>(r.counts));
        w.u32(static_cast<uint32_t>(r.speed_mm_s)); w.u32(r.errors);
        w.u16(r.mean_raw); w.u16(r.pwm_requested_us);
        w.u16(static_cast<uint16_t>(r.effort_permille)); w.u8(r.state); w.u8(r.flags);
        break;
    }
    case 0xA3:
        w.u32(edges_[slot].t_us); w.u8(edges_[slot].level);
        break;
    case 0xA4:
        w.u32(guards_[slot].t_us); w.u32(guards_[slot].loop_gap_ms);
        break;
    case 0xA5:
        w.u32(end_.ended_us); w.u32(end_.raw_count); w.u32(end_.control_count);
        w.u32(end_.edge_count); w.u32(end_.guard_count);
        w.u32(end_.raw_dropped); w.u32(end_.control_dropped);
        w.u32(end_.edge_dropped); w.u32(end_.guard_dropped);
        w.u8(end_.reason); w.u32(end_.rejected_commands);
        break;
    default: return 0;
    }
    const uint16_t crc = ap::crc16_ccitt_false(w.data, w.size);
    w.u16(crc);
    const std::size_t needed = ap::cobs_max_encoded(w.size) + 1;
    // Kiểm tra trước để bộ đệm thiếu chỗ không nhận một phần khung.
    if (needed > kMaxEncodedFrameSize || cap < needed) return 0;
    const std::size_t n = ap::cobs_encode(w.data, w.size, out, cap - 1);
    if (n == 0 || n >= cap) return 0;
    out[n] = 0;
    return n + 1;
}

}
