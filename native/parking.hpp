#pragma once
#include "drive.hpp"
#include "fusion.hpp"
#include "guard.hpp"
#include "lidar.hpp"
#include "planner.hpp"

namespace ap {

// Single-owner session. All times use the same monotonic clock in seconds.
// Neither this API nor the replay executable owns serial ports.
struct Telemetry {
    Supervisor::Id sequence{}, boot{};
    std::uint32_t device_ms{};
    double time{}, gyro_z{}, ax{}, ay{}, steer{};
    bool neutral{}, fault{true};
};
struct Decision {
    Command command;
    double ttl{};
};

class Parking {
public:
    explicit Parking(Supervisor::Id boot);
    void reference(const Cloud& body, Pose start);
    bool telemetry(const Telemetry& frame);
    bool observe(const Cloud& body, Supervisor::Stamp stamp);
    bool prepare(Pose goal);
    bool pulse(double now, double sent);
    Decision start(double now);
    Decision step(double now);
    double ttl(double now);
    void stop() noexcept;
    const Path& path() const noexcept { return path_; }
    Pose pose() const noexcept { return estimate_; }
    std::optional<double> speed() const noexcept { return speed_; }
    Supervisor::State state() const noexcept { return gate_.state(); }
private:
    Decision decide(double now, bool starting);
    const Supervisor::Id boot_;
    Supervisor gate_;
    Localizer map_;
    Fusion fusion_;
    Vehicle car_;
    Drive drive_;
    Telemetry last_{};
    Supervisor::Stamp scan_{};
    Cloud body_;
    Path path_;
    Pose estimate_{};
    std::optional<double> speed_;
    bool initialized_{}, ready_{};
    int last_direction_{};
};
} // namespace ap
