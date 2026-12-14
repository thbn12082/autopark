// Kiểm thử máy chủ: liên kết cùng diagnostic_recorder.cpp, crc16.cpp và cobs.cpp.
#include "../../src/core/diagnostic_recorder.h"
#include "../../src/core/capture_clock.h"
#include "../../src/core/cobs.h"
#include "../../src/core/crc16.h"
#include <cstdlib>

#define CHECK(expr) do { if (!(expr)) std::abort(); } while (false)

using namespace ap::diag;
static Recorder recorder;

static Header make_header() {
    Header h{};
    h.capture_id = 0x12345678; h.boot_id = 0x11223344;
    h.started_us = 0x0102030405060708ULL; h.duration_us = 100000;
    h.um_per_rev = 220980; h.mt_direction = 1; h.esc_direction = 1;
    h.flags = 3; h.reset_reason = 7;
    return h;
}
static uint16_t u16(const uint8_t* p) {
    return static_cast<uint16_t>(p[0] | (static_cast<uint16_t>(p[1]) << 8));
}
static uint32_t u32(const uint8_t* p) {
    uint32_t v = 0;
    for (unsigned i = 0; i < 4; ++i) v |= static_cast<uint32_t>(p[i]) << (8 * i);
    return v;
}
static uint64_t u64(const uint8_t* p) {
    uint64_t v = 0;
    for (unsigned i = 0; i < 8; ++i) v |= static_cast<uint64_t>(p[i]) << (8 * i);
    return v;
}
static std::size_t unpack(std::size_t index, uint8_t* raw) {
    uint8_t encoded[Recorder::kMaxEncodedFrameSize];
    const auto n = recorder.frame_at(index, encoded, sizeof encoded);
    CHECK(n > 1 && n <= sizeof encoded && encoded[n - 1] == 0);
    for (std::size_t i = 0; i + 1 < n; ++i) CHECK(encoded[i] != 0);
    std::size_t len = 0;
    CHECK(ap::cobs_decode(encoded, n - 1, raw, Recorder::kMaxRawFrameSize, &len));
    CHECK(len >= 10 && len <= Recorder::kMaxRawFrameSize);
    CHECK(ap::crc16_ccitt_false(raw, len - 2) == u16(raw + len - 2));
    CHECK(raw[0] == 2 && u32(raw + 2) == recorder.header().capture_id);
    CHECK(u16(raw + 6) == index);
    return len;
}

static void test_frames() {
    CHECK(recorder.phase() == Idle && recorder.frame_count() == 0);
    recorder.reject_command();
    const Header h = make_header();
    CHECK(recorder.start(h) && recorder.end().rejected_commands == 0);
    CHECK(!recorder.start(h) && !recorder.clear());
    RawRecord r{2000, -50, 65535, 0xF3, 0xA5, 7, 8, 9, 0};
    CHECK(recorder.add_raw(r));
    r.mean_raw = 42; r.flags = 3;
    CHECK(recorder.add_raw(r));
    ControlRecord c{};
    c.t_us = 1000; c.sample_us = -40; c.received_us = -30;
    c.counts = -9223372036854775807LL - 1; c.speed_mm_s = -123;
    c.errors = 5; c.mean_raw = 411; c.pwm_requested_us = 1500;
    c.effort_permille = -7; c.state = 0; c.flags = 1;
    CHECK(recorder.add_control(c));
    CHECK(recorder.add_edge(EdgeRecord{10, 1}));
    CHECK(recorder.add_edge(EdgeRecord{1510, 0}));
    CHECK(recorder.add_guard(GuardRecord{1999, 20}));
    CHECK(recorder.raw(0) == nullptr && recorder.control(0) == nullptr);
    CHECK(recorder.edge(0) == nullptr && recorder.guard(0) == nullptr);
    uint8_t bytes[80];
    CHECK(recorder.frame_at(0, bytes, sizeof bytes) == 0);
    recorder.reject_command(); recorder.reject_command();
    CHECK(!recorder.expire(h.duration_us - 1));
    CHECK(recorder.expire(h.duration_us) && recorder.phase() == Frozen);
    CHECK(recorder.frame_count() == 8 && recorder.end().reason == 1);
    CHECK(recorder.end().ended_us == h.duration_us);
    const uint8_t types[] = {0xA0, 0xA1, 0xA1, 0xA2, 0xA3, 0xA3, 0xA4, 0xA5};
    const std::size_t lengths[] = {34, 35, 35, 46, 15, 15, 18, 51};
    for (std::size_t i = 0; i < 8; ++i) {
        CHECK(unpack(i, bytes) == lengths[i] && bytes[1] == types[i]);
        uint8_t encoded[80];
        const auto n = recorder.frame_at(i, encoded, sizeof encoded);
        for (std::size_t cap = 0; cap < n; ++cap) {
            uint8_t small[80];
            for (auto& b : small) b = 0x5A;
            CHECK(recorder.frame_at(i, small, cap) == 0);
            for (auto b : small) CHECK(b == 0x5A);
        }
        uint8_t exact[81];
        exact[n] = 0x5A;
        CHECK(recorder.frame_at(i, exact, n) == n && exact[n] == 0x5A);
        for (std::size_t j = 0; j < n; ++j) CHECK(exact[j] == encoded[j]);
    }
    unpack(0, bytes);
    CHECK(u32(bytes + 8) == h.boot_id && u64(bytes + 12) == h.started_us);
    CHECK(u32(bytes + 20) == h.duration_us && u32(bytes + 24) == 220980);
    CHECK(bytes[28] == 1 && bytes[29] == 1 && bytes[30] == 3 && bytes[31] == 7);
    const auto raw_len = unpack(1, bytes);
    CHECK(u32(bytes + 8) == 2000 && u32(bytes + 12) == static_cast<uint32_t>(-50));
    CHECK(u16(bytes + 16) == 65535 && bytes[18] == 0xF3 && bytes[19] == 0xA5);
    CHECK(u32(bytes + 20) == 7 && u32(bytes + 24) == 8 && u32(bytes + 28) == 9);
    CHECK(bytes[32] == 0);
    bytes[18] ^= 1;
    CHECK(ap::crc16_ccitt_false(bytes, raw_len - 2) != u16(bytes + raw_len - 2));
    unpack(3, bytes);
    CHECK(u32(bytes + 12) == static_cast<uint32_t>(-40));
    CHECK(u32(bytes + 16) == static_cast<uint32_t>(-30));
    CHECK(u64(bytes + 20) == 0x8000000000000000ULL);
    CHECK(u32(bytes + 28) == static_cast<uint32_t>(-123) && u32(bytes + 32) == 5);
    CHECK(u16(bytes + 36) == 411 && u16(bytes + 38) == 1500);
    CHECK(u16(bytes + 40) == static_cast<uint16_t>(-7) && bytes[42] == 0 && bytes[43] == 1);
    unpack(7, bytes);
    CHECK(u32(bytes + 12) == 2 && u32(bytes + 16) == 1);
    CHECK(u32(bytes + 20) == 2 && u32(bytes + 24) == 1);
    for (unsigned i = 0; i < 4; ++i) CHECK(u32(bytes + 28 + 4 * i) == 0);
    CHECK(bytes[44] == 1 && u32(bytes + 45) == 2);
    CHECK(recorder.raw(0)->hi == 0xF3 && recorder.raw(2) == nullptr);
    CHECK(recorder.control(0)->counts == c.counts && recorder.control(1) == nullptr);
    CHECK(recorder.edge(1)->level == 0 && recorder.edge(2) == nullptr);
    CHECK(recorder.guard(0)->loop_gap_ms == 20 && recorder.guard(1) == nullptr);
    recorder.reject_command();
    CHECK(recorder.end().rejected_commands == 2);
    CHECK(!recorder.start(h) && !recorder.abort(0) && !recorder.expire(h.duration_us));
    CHECK(!recorder.add_raw(r) && recorder.frame_at(8, bytes, sizeof bytes) == 0);
    CHECK(recorder.frame_at(0, nullptr, 80) == 0);
}

static void test_validation() {
    CHECK(recorder.clear());
    Header h = make_header(), bad = h;
    bad.capture_id = 0; CHECK(!recorder.start(bad));
    bad = h; bad.duration_us = 99999; CHECK(!recorder.start(bad));
    bad = h; bad.duration_us = 4000001; CHECK(!recorder.start(bad));
    bad = h; bad.flags = 8; CHECK(!recorder.start(bad));
    bad = h; bad.um_per_rev = 0; CHECK(!recorder.start(bad));
    bad = h; bad.mt_direction = 0; CHECK(!recorder.start(bad));
    bad = h; bad.esc_direction = 0; CHECK(!recorder.start(bad));
    h.duration_us = 4000000;
    CHECK(recorder.start(h) && recorder.abort(40));
    CHECK(recorder.end().reason == 2 && recorder.end().ended_us == 40);
    CHECK(recorder.frame_count() == 2 && recorder.clear());
    CHECK(recorder.start(make_header()));
    RawRecord r{}; r.t_us = 20; r.flags = 4;
    CHECK(!recorder.add_raw(r));
    CHECK(recorder.phase()==Frozen && recorder.end().raw_dropped==1);
    CHECK(recorder.clear() && recorder.start(make_header()));
    r.flags = 0; CHECK(recorder.add_raw(r));
    r.t_us = 19; CHECK(!recorder.add_raw(r));
    CHECK(recorder.phase()==Frozen && recorder.end().raw_dropped==1);
    CHECK(recorder.clear() && recorder.start(make_header()));
    ControlRecord c{}; c.flags = 4; CHECK(!recorder.add_control(c));
    CHECK(recorder.phase()==Frozen && recorder.end().control_dropped==1);
    CHECK(recorder.clear() && recorder.start(make_header()));
    CHECK(!recorder.add_edge(EdgeRecord{1, 2}));
    CHECK(recorder.phase()==Frozen && recorder.end().edge_dropped==1);
    CHECK(recorder.clear() && recorder.start(make_header()));
    CHECK(recorder.add_edge(EdgeRecord{1, 1}));
    CHECK(recorder.add_edge(EdgeRecord{1, 1}));
    CHECK(!recorder.add_guard(GuardRecord{100000, 5}));
    CHECK(recorder.end().reason == 1 && recorder.end().ended_us == 100000);
    CHECK(recorder.end().raw_count == 0 && recorder.end().edge_count == 2);
    CHECK(recorder.end().guard_count == 0 && recorder.end().guard_dropped == 0);
    CHECK(recorder.clear() && recorder.start(make_header()) && recorder.abort(0));
    CHECK(recorder.end().ended_us == 0 && recorder.frame_count() == 2);
    CHECK(recorder.clear() && recorder.start(make_header()) && recorder.abort(0xFFFFFFFF));
    CHECK(recorder.end().ended_us == 100000 && recorder.end().reason == 2);
}

static bool add_kind(unsigned kind, uint32_t t) {
    if (kind == 0) { RawRecord r{}; r.t_us = t; return recorder.add_raw(r); }
    if (kind == 1) {
        ControlRecord r{}; r.t_us = t; r.pwm_requested_us = 1500;
        return recorder.add_control(r);
    }
    if (kind == 2) return recorder.add_edge(EdgeRecord{t, static_cast<uint8_t>(t & 1)});
    return recorder.add_guard(GuardRecord{t, 10});
}
static void test_capacity() {
    const uint32_t capacities[] = {4200, 512, 512, 64};
    uint8_t raw[64];
    for (unsigned kind = 0; kind < 4; ++kind) {
        CHECK(recorder.clear() && recorder.start(make_header()));
        for (uint32_t i = 0; i < capacities[kind]; ++i) CHECK(add_kind(kind, i));
        CHECK(!add_kind(kind, capacities[kind]));
        CHECK(recorder.phase() == Frozen && recorder.end().reason == 3);
        CHECK(recorder.end().ended_us == capacities[kind]);
        CHECK(recorder.frame_count() == capacities[kind] + 2);
        unpack(1, raw); CHECK(u32(raw + 8) == 0);
        unpack(recorder.frame_count() - 2, raw); CHECK(u32(raw + 8) == capacities[kind] - 1);
        unpack(recorder.frame_count() - 1, raw);
        for (unsigned j = 0; j < 4; ++j) {
            CHECK(u32(raw + 12 + 4 * j) == (j == kind ? capacities[kind] : 0));
            CHECK(u32(raw + 28 + 4 * j) == (j == kind ? 1U : 0U));
        }
        CHECK(raw[44] == 3 && !add_kind(kind, capacities[kind] + 1));
        unpack(recorder.frame_count() - 1, raw); CHECK(u32(raw + 28 + 4 * kind) == 1);
    }
    CHECK(recorder.clear() && recorder.start(make_header()));
    for (unsigned kind = 0; kind < 4; ++kind)
        for (uint32_t i = 0; i < capacities[kind]; ++i) CHECK(add_kind(kind, i));
    // Mẫu ngoài thời hạn không phải một lần tràn dù bộ đệm đã đầy.
    CHECK(!add_kind(0, 100000));
    CHECK(recorder.end().reason == 1 && recorder.frame_count() == 5290);
    for (std::size_t i = 0; i < recorder.frame_count(); ++i) unpack(i, raw);
    for (unsigned j = 0; j < 4; ++j) {
        CHECK(u32(raw + 12 + 4 * j) == capacities[j]);
        CHECK(u32(raw + 28 + 4 * j) == 0);
    }
    CHECK(recorder.clear() && recorder.phase() == Idle && recorder.frame_count() == 0);
    CHECK(recorder.raw(0) == nullptr && recorder.end().raw_count == 0);
}

int main() {
    // Thay độ trễ xử lý ISR không được thay thời điểm cạnh phần cứng.
    for(uint32_t delay=0;delay<2000;++delay) {
        uint64_t t=0;
        const uint32_t edge=0xFFFFF000u;
        CHECK(ap::capture_time_us(edge,edge+delay*80,100000+delay,100000+delay,t));
        CHECK(t==100000);
    }
    uint64_t t=0;
    CHECK(ap::capture_time_us(1000,3960,100035,100039,t) && t==100000);
    CHECK(!ap::capture_time_us(1,10,100,105,t));
    CHECK(!ap::capture_time_us(1,10,105,100,t));
    CHECK(!ap::capture_time_us(1,800002,100000,100001,t));
    CHECK(!ap::capture_time_us(100,10000,10,10,t));
    const uint8_t vector[] = {'1','2','3','4','5','6','7','8','9'};
    CHECK(ap::crc16_ccitt_false(vector, sizeof vector) == 0x29B1);
    test_frames();
    test_validation();
    test_capacity();
    return 0;
}
