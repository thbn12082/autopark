#pragma once

#include "types.hpp"
#include <cstddef>
#include <cstdint>
#include <vector>

namespace ap {

// Return the first input point intersecting any sampled body frame, or -1.
// Both endpoints of the sweep are included. Bounds are inclusive.
// Invalid arrays, nonfinite geometry or n outside [1,100000] throw
// std::invalid_argument. Each nonempty array must contain count elements.
int first_hit(const double* xs, const double* ys, std::size_t count,
              int direction, double horizon, const std::vector<double>& kappas,
              double left, double right, double half, int n);

// SI units, rear-axle body coordinates. Endpoints have already been rotated
// and translated using the mount. Its origin is needed to recover ray angles.
// The caller supplies a valid scan and separately supervises its timestamp.
// False means stop, including invalid inputs and computational failures.
bool corridor_clear(const Cloud& body_points, const Vehicle& car,
                    double observed_speed, double actual_steer,
                    double target_speed, double target_steer,
                    double remaining, double latency, double decel,
                    Pose mount = {.18, .03, -1.14*pi/180}) noexcept;

// Single-threaded, single-run authorization gate. All times are seconds on
// one local monotonic session clock. Serialize all events and check ttl()
// even when input stops arriving. Zero authorization means immediate stop.
// STOP, DISARM, faults and expiry are terminal for this instance. A new run
// requires a new Supervisor, a trusted boot identity, a lease and start().
class Supervisor final {
public:
    using Id = std::uint64_t;
    enum class State { waiting, running, stopped, disarmed };

    struct Stamp {
        Id sequence{};
        double at{-1};
        bool valid{};
    };

    struct Input {
        Stamp c1, telemetry;
        Id boot{};             // Current controller boot identity, nonzero.
        bool clear{};          // corridor_clear for this exact command.
        bool fault{true};
        bool stop{};
        bool disarm{};
    };

    // TTLs must be finite and positive. Invalid configuration throws.
    Supervisor(Id expected_boot, double c1_ttl, double telemetry_ttl,
               double command_ttl);
    Supervisor(const Supervisor&) = delete;
    Supervisor& operator=(const Supervisor&) = delete;

    // Only call for a matched, distinct reply to a local challenge.
    // sent is the local challenge issue time. RTT must be below 200 ms.
    // The lease expires 250 ms after issue. Renewal cannot revive a run
    // or extend an already issued command's original deadline.
    bool pulse(double now, double sent) noexcept;

    // start() is a one-shot explicit operator action authorizing the first
    // command. command() never starts a run. Every authorized command needs
    // strictly newer sequence AND timestamp from each independent source.
    // Return the maximum command lifetime in seconds from now, or zero.
    // Enforce this lifetime at the consumer as well as polling ttl().
    double start(double now, const Input& input) noexcept;
    double command(double now, const Input& input) noexcept;
    double ttl(double now) noexcept;

    // Unconditional revocation, independent of input validity or time.
    void stop() noexcept;
    void disarm() noexcept;
    State state() const noexcept { return state_; }

private:
    bool advance(double now) noexcept;
    double gate(double now, const Input& input, bool starting) noexcept;
    static bool fresh(const Stamp& next, const Stamp& last,
                      double now, double limit) noexcept;

    Id boot_;
    double c1_ttl_, telemetry_ttl_, command_ttl_;
    double clock_{-1}, sent_{-1}, lease_{-1}, deadline_{-1};
    Stamp c1_, telemetry_;
    State state_{State::waiting};
};

} // namespace ap
