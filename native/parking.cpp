#include "parking.hpp"
#include <algorithm>
#include <stdexcept>

namespace ap {
namespace {
constexpr double sensor_age = .25;
constexpr double telemetry_age = .15;
constexpr double command_age = .14;
constexpr double min_radius = 1.17; // conservative reverse-left limit of the measured chassis
constexpr double stop_decel = .25;
}

Parking::Parking(Supervisor::Id boot)
    : boot_(boot), gate_(boot, sensor_age, telemetry_age, command_age) {}

void Parking::stop() noexcept {
    gate_.stop();
    drive_.reset();
    ready_ = false;
}

void Parking::reference(const Cloud& body, Pose start) {
    if (initialized_ || state() != Supervisor::State::waiting) return stop();
    map_.set_reference(body, start);
    estimate_ = start;
    initialized_ = true;
}

bool Parking::telemetry(const Telemetry& frame) {
    const auto dt = std::uint32_t(frame.device_ms - last_.device_ms);
    if (frame.fault || frame.boot != boot_ || !frame.sequence ||
        !(std::isfinite(frame.time) && frame.time >= 0) ||
        !std::isfinite(frame.ax) || !std::isfinite(frame.ay) ||
        !(std::abs(frame.gyro_z) <= 2.) || !(std::abs(frame.steer) <= car_.max_steer) ||
        (last_.sequence && (frame.sequence <= last_.sequence || frame.time < last_.time ||
                            !dt || dt > 80 || frame.time-last_.time > telemetry_age)) ||
        (state() == Supervisor::State::waiting && !frame.neutral) ||
        state() == Supervisor::State::stopped) {
        stop();
        return false;
    }
    fusion_.imu_device(frame.time, frame.device_ms, frame.gyro_z, frame.ax, frame.ay,
                       frame.neutral && fusion_.stationary());
    last_ = frame;
    return true;
}

bool Parking::observe(const Cloud& body, Supervisor::Stamp stamp) {
    if (!initialized_ || state() == Supervisor::State::stopped || !stamp.valid ||
        !stamp.sequence || !(stamp.at >= 0 && std::isfinite(stamp.at)) ||
        (scan_.valid && (stamp.sequence <= scan_.sequence || stamp.at <= scan_.at ||
                         stamp.at - scan_.at > sensor_age)) ||
        body.empty() || body.size() > 4096 ||
        std::any_of(body.begin(), body.end(), [](Point p) {
            return !std::isfinite(p.x) || !std::isfinite(p.y);
        })) {
        stop();
        return false;
    }
    const auto measured = map_.match(body, estimate_);
    if (!measured) {
        stop();
        return false;
    }
    try {
        speed_ = fusion_.update(*measured, stamp.at);
    } catch (const std::invalid_argument&) {
        stop();
        return false;
    }
    estimate_ = fusion_.estimate();
    scan_ = stamp;
    body_ = body;
    return true;
}

bool Parking::prepare(Pose goal) {
    if (state() != Supervisor::State::waiting) {
        stop();
        return false;
    }
    ready_ = false;
    path_.clear();
    if (!fusion_.stationary() || !last_.neutral) return false;
    Vehicle geometry = car_;
    geometry.max_steer = std::min(geometry.max_steer, std::atan(geometry.wheelbase/min_radius));
    path_ = plan(estimate_, goal, geometry, [this](Point p){ return map_.free(p); });
    if (path_.size() < 2) return false;
    drive_.set_path(path_);
    ready_ = true;
    return true;
}

bool Parking::pulse(double now, double sent) { return gate_.pulse(now, sent); }
double Parking::ttl(double now) { return gate_.ttl(now); }
Decision Parking::start(double now) { return decide(now, true); }
Decision Parking::step(double now) { return decide(now, false); }

Decision Parking::decide(double now, bool starting) {
    auto reject = [this] {
        stop();
        return Decision{Command{0,0,0,0,true,false}, 0};
    };
    if (!ready_ || !speed_ || !last_.sequence || (starting &&
        (!last_.neutral || !fusion_.stationary() ||
         std::hypot(estimate_.x-path_.front().pose.x, estimate_.y-path_.front().pose.y) > .006 ||
         std::abs(wrap(estimate_.yaw-path_.front().pose.yaw)) > .04))) return reject();

    // Stay on the current leg at zero throttle while waiting for both
    // standstill and the board's neutral feedback. The hold timeout remains.
    auto out = drive_.tick(estimate_, *speed_, last_.steer, now, scan_.at,
                           last_.neutral && fusion_.stationary());
    if (out.stopped) return reject();
    const int direction = (out.throttle > 0) - (out.throttle < 0);
    if (direction && last_direction_ && direction != last_direction_ &&
        (!last_.neutral || !fusion_.stationary())) return reject();
    if (direction) last_direction_ = direction;
    const bool clear = corridor_clear(body_, car_, *speed_, last_.steer,
                                      out.target_speed, out.steer, out.remaining,
                                      sensor_age + command_age, stop_decel);
    Supervisor::Input in{scan_, {last_.sequence,last_.time,true}, last_.boot, clear, last_.fault};
    const double lifetime = starting ? gate_.start(now,in) : gate_.command(now,in);
    if (lifetime <= 0) return reject();
    if (out.done) {
        if (!last_.neutral || !fusion_.stationary()) return reject();
        stop();
        return {out,0};
    }
    return {out,lifetime};
}
} // namespace ap
