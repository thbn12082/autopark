#pragma once

#include <cstddef>
#include <cstdint>

namespace ap::diag {

enum Phase : uint8_t { Idle, Capturing, Frozen };

struct Header {
    uint32_t capture_id;
    uint32_t boot_id;
    uint64_t started_us;
    uint32_t duration_us;
    int32_t um_per_rev;
    int8_t mt_direction;
    int8_t esc_direction;
    uint8_t flags;
    uint8_t reset_reason;
};

struct RawRecord {
    uint32_t t_us;
    int32_t sample_us;
    uint16_t mean_raw;
    uint8_t hi, lo;
    uint32_t read_errors, glitches, timing_errors;
    uint8_t flags;
};

struct ControlRecord {
    uint32_t t_us;
    int32_t sample_us, received_us;
    int64_t counts;
    int32_t speed_mm_s;
    uint32_t errors;
    uint16_t mean_raw, pwm_requested_us;
    int16_t effort_permille;
    uint8_t state, flags;
};

struct EdgeRecord { uint32_t t_us; uint8_t level; };
struct GuardRecord { uint32_t t_us, loop_gap_ms; };

struct End {
    uint32_t ended_us;
    uint32_t raw_count, control_count, edge_count, guard_count;
    uint32_t raw_dropped, control_dropped, edge_dropped, guard_dropped;
    uint8_t reason;
    uint32_t rejected_commands;
};

// Bên gọi phải đồng bộ mọi truy cập khi đang thu; lớp không có khóa ẩn.
// Không sao chép đối tượng hoặc xuất khung trong ngắt.
class Recorder {
public:
    static constexpr std::size_t kRawCapacity = 4200;
    static constexpr std::size_t kControlCapacity = 512;
    static constexpr std::size_t kEdgeCapacity = 512;
    static constexpr std::size_t kGuardCapacity = 64;
    static constexpr std::size_t kMaxRawFrameSize = 64;
    static constexpr std::size_t kMaxEncodedFrameSize = 80;

    Recorder() = default;
    bool start(const Header& header);
    bool add_raw(const RawRecord& record);
    bool add_control(const ControlRecord& record);
    bool add_edge(const EdgeRecord& record);
    bool add_guard(const GuardRecord& record);
    bool expire(uint32_t elapsed_us);
    bool abort(uint32_t elapsed_us);
    bool clear();
    void reject_command();

    Phase phase() const { return phase_; }
    const Header& header() const { return header_; }
    const End& end() const { return end_; }

    // Chỉ xuất bản ghi đã đóng băng; chỉ số sai trả nullptr.
    const RawRecord* raw(std::size_t i) const {
        return phase_ == Frozen && i < end_.raw_count ? &raw_[i] : nullptr;
    }
    const ControlRecord* control(std::size_t i) const {
        return phase_ == Frozen && i < end_.control_count ? &control_[i] : nullptr;
    }
    const EdgeRecord* edge(std::size_t i) const {
        return phase_ == Frozen && i < end_.edge_count ? &edges_[i] : nullptr;
    }
    const GuardRecord* guard(std::size_t i) const {
        return phase_ == Frozen && i < end_.guard_count ? &guards_[i] : nullptr;
    }
    std::size_t frame_count() const;
    std::size_t frame_at(std::size_t index, uint8_t* out, std::size_t cap) const;

private:
    template<class T, std::size_t N>
    bool append(const T& record, T (&buffer)[N], uint32_t& count,
                uint32_t& dropped, bool valid);
    void freeze(uint32_t elapsed_us, uint8_t reason);

    Phase phase_ = Idle;
    Header header_{};
    End end_{};
    uint32_t latest_t_us_ = 0;
    RawRecord raw_[kRawCapacity];
    ControlRecord control_[kControlCapacity];
    EdgeRecord edges_[kEdgeCapacity];
    GuardRecord guards_[kGuardCapacity];
};

}
