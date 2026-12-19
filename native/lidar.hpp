#pragma once

#include "types.hpp"
#include <array>
#include <cstddef>
#include <optional>
#include <vector>

namespace ap {

inline constexpr Pose c1_mount{.18, .03, -1.14 * pi / 180.0};

struct C1Stats {
    std::size_t nodes{}, resync_bytes{}, discarded_nodes{};
    std::size_t revolutions{}, dropped_revolutions{}, wrap_splits{};
};

class C1Decoder {
public:
    explicit C1Decoder(Pose mount = c1_mount, bool mirror = false);
    std::vector<Cloud> feed(const unsigned char* data, std::size_t size);
    void reset() noexcept;
    const C1Stats& stats() const noexcept { return stats_; }

private:
    void consume(const unsigned char* node, std::vector<Cloud>& output);
    Pose mount_;
    bool mirror_, locked_{};
    std::array<unsigned char, 8> pending_{};
    std::size_t used_{}, count_{};
    unsigned last_angle_{};
    Cloud scan_;
    C1Stats stats_{};
};

// Fixed reference map. All public poses refer to the rear axle.
// Free space is observed ray coverage, without vehicle-footprint inflation.
class Localizer {
public:
    explicit Localizer(Pose mount = c1_mount, double self_margin = .03);
    void set_reference(const Cloud& body_points, Pose initial);
    std::optional<Pose> match(const Cloud& body_points, Pose guess) const;
    bool free(Point world) const noexcept;
    bool occupied(Point world) const noexcept;
    static constexpr double resolution = .02;

private:
    struct Site { Point p, normal; };
    enum Cell : unsigned char { Unknown, Free, Occupied };
    bool usable(Point p) const noexcept;
    int cell(Point relative, int padding = 0) const noexcept;
    void trace(Point endpoint) noexcept;
    void build_field();

    Pose mount_;
    double self_margin_;
    Point center_{};
    int half_{}, width_{};
    std::vector<unsigned char> cells_;
    std::vector<Site> sites_;
    std::vector<int> nearest_;
    std::vector<float> score_;
};

} // namespace ap
