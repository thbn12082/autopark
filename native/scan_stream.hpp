#pragma once
#include <array>
#include <cstdint>
#include <utility>
#include <vector>

namespace ap {
// Lossless variant for acquisition and recording. Keep no-return nodes,
// unfiltered angles and the arrival times of the first and last packet.
// Unlike C1Decoder, the driver already consumed the SLAMTEC descriptor.
struct RawRevolution {
    double first{}, last{};
    // Start, quality, angle in degrees, distance in mm.
    std::vector<std::array<double,4>> rows;
};

class ScanStream {
    std::array<unsigned char,5> buffer_{};
    std::size_t used_{};
    RawRevolution current_;
public:
    std::uint64_t nodes{}, resync{}, completed{}, dropped{}, discarded{}, splits{};
    template<class Emit>
    void feed(const unsigned char* data, std::size_t size, double t, Emit emit) {
        while (size--) {
            buffer_[used_++] = *data++;
            if (used_ != 5) continue;
            const auto& b = buffer_;
            const auto flags = b[0] & 3;
            if ((flags != 1 && flags != 2) || !(b[1]&1)) {
                ++resync;
                for (std::size_t k=1; k<5; ++k) buffer_[k-1] = buffer_[k];
                used_ = 4;
                continue;
            }
            used_ = 0;
            ++nodes;
            const double angle = ((b[2]<<7) | (b[1]>>1))/64.;
            const double range = ((b[4]<<8) | b[3])/4.;
            const bool wrap = current_.rows.size() >= 100 && angle < current_.rows.back()[2]-180.;
            const bool start = flags == 1;
            if (start || wrap) {
                if (!start) ++splits;
                if (!current_.rows.empty()) {
                    emit(current_);
                    ++completed;
                    current_.rows.clear();
                }
                current_.first = t;
            } else if (current_.rows.empty()) {
                ++discarded;
                continue;
            }
            if (current_.rows.size() >= 4096) {
                current_.rows.clear();
                ++dropped;
                continue;
            }
            current_.rows.push_back({start ? 1. : 0., double(b[0]>>2), angle, range});
            current_.last = t;
        }
    }
};
} // namespace ap
