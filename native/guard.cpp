#include "guard.hpp"

#include <algorithm>
#include <cmath>
#include <initializer_list>
#include <limits>
#include <stdexcept>

namespace ap {
namespace {

constexpr double sweep_step = .01;
constexpr double margin = .03;
constexpr double side_margin = .01;
constexpr double corner_lookahead = .10;
constexpr double moving = .01;
constexpr int max_steps = 100000;

bool finite_all(std::initializer_list<double> values) noexcept {
    for (double value : values)
        if (!std::isfinite(value)) return false;
    return true;
}

struct Frame {
    double x, y, c, s;
};

void require_valid(bool ok) {
    if (!ok) throw std::invalid_argument("Invalid swept body input");
}

} // namespace

int first_hit(const double* xs, const double* ys, std::size_t count,
              int direction, double horizon, const std::vector<double>& kappas,
              double left, double right, double half, int n) {
    require_valid(n > 0 && n <= max_steps &&
                  finite_all({horizon, left, right, half}) &&
                  left <= right && half >= 0 &&
                  count <= static_cast<std::size_t>((std::numeric_limits<int>::max)()));
    if (count == 0) return -1;
    require_valid(xs != nullptr && ys != nullptr);
    for (std::size_t i = 0; i < count; ++i)
        require_valid(finite_all({xs[i], ys[i]}));

    std::vector<Frame> frames;
    const auto samples = static_cast<std::size_t>(n) + 1;
    require_valid(kappas.size() <= frames.max_size() / samples);
    frames.reserve(kappas.size() * samples);
    for (double k : kappas) {
        require_valid(std::isfinite(k));
        for (int j = 0; j <= n; ++j) {
            const double dist = direction * horizon * j / n;
            require_valid(std::isfinite(dist));
            if (std::abs(k) < 1e-9) {
                frames.push_back({dist, 0., 1., 0.});
            } else {
                const double angle = dist * k;
                require_valid(std::isfinite(angle));
                const double c = std::cos(angle), s = std::sin(angle);
                const Frame f{s / k, (1. - c) / k, c, s};
                require_valid(finite_all({f.x, f.y, f.c, f.s}));
                frames.push_back(f);
            }
        }
    }

    // Point order takes precedence over sweep distance and curvature.
    for (std::size_t i = 0; i < count; ++i) {
        for (const auto& f : frames) {
            const double dx = xs[i] - f.x, dy = ys[i] - f.y;
            const double lx = f.c * dx + f.s * dy;
            const double ly = -f.s * dx + f.c * dy;
            require_valid(finite_all({lx, ly}));
            if (left <= lx && lx <= right && std::abs(ly) <= half)
                return static_cast<int>(i);
        }
    }
    return -1;
}

bool corridor_clear(const Cloud& body_points, const Vehicle& car,
                    double observed_speed, double actual_steer,
                    double target_speed, double target_steer,
                    double remaining, double latency, double decel,
                    Pose mount) noexcept {
    try {
        if (!finite_all({observed_speed, actual_steer, target_speed,
                         target_steer, remaining, latency, decel,
                         mount.x, mount.y, mount.yaw, car.wheelbase,
                         car.width, car.front, car.rear, car.max_steer,
                         car.max_speed, car.max_accel, car.max_decel,
                         car.max_steer_rate}) ||
            latency < 0 || decel <= 0 || car.wheelbase <= 0 ||
            car.width <= 0 || car.front < 0 || car.rear < 0 ||
            std::abs(actual_steer) >= pi / 2 ||
            std::abs(target_steer) >= pi / 2) return false;

        const double left = -car.rear;
        const double right = car.wheelbase + car.front;
        const double half = car.width / 2.;
        const double padded = half + side_margin;
        if (!finite_all({right, padded})) return false;
        for (const auto& p : body_points)
            if (!finite_all({p.x, p.y})) return false;

        // When coasting through a direction change, inspect both directions.
        const bool forward = target_speed > 1e-3 || observed_speed > moving;
        const bool reverse = target_speed < -1e-3 || observed_speed < -moving;
        if (!forward && !reverse) return true;
        if (body_points.empty()) return false;

        const double speed = (std::max)(std::abs(target_speed),
                                         std::abs(observed_speed));
        const double divisor = 2. * decel;
        if (!std::isfinite(divisor)) return false;
        const double brake = speed * latency + speed * speed / divisor;
        if (!std::isfinite(brake)) return false;
        const double horizon = (std::max)(brake, (std::min)(remaining,
                                      brake + corner_lookahead)) + margin;
        const double steps = std::ceil(horizon / sweep_step);
        if (!std::isfinite(steps) || steps > max_steps) return false;
        const int n = (std::max)(1, static_cast<int>(steps));
        const double radius = std::hypot((std::max)(car.rear, right), padded);
        const double near_limit = std::hypot(mount.x, mount.y) + radius + horizon;
        if (!std::isfinite(near_limit)) return false;

        const double cone = std::cos(15. * pi / 180.);
        bool front_seen = false, rear_seen = false;
        std::vector<double> xs, ys;
        xs.reserve(body_points.size());
        ys.reserve(body_points.size());
        for (const auto& p : body_points) {
            const double dx = p.x - mount.x, dy = p.y - mount.y;
            const double range = std::hypot(dx, dy);
            if (!std::isfinite(range)) return false;
            if (range <= 0) continue;
            const double cosine = dx / range;
            front_seen = front_seen || cosine >= cone;
            rear_seen = rear_seen || -cosine >= cone;
            if (range > near_limit) continue;
            // Ignore self returns using the unpadded physical body.
            if (left <= p.x && p.x <= right && std::abs(p.y) <= half)
                continue;
            xs.push_back(p.x);
            ys.push_back(p.y);
        }
        if ((forward && !front_seen) || (reverse && !rear_seen)) return false;

        std::vector<double> kappas;
        for (double steer : {actual_steer, target_steer,
                             (actual_steer + target_steer) / 2.}) {
            const double k = std::tan(steer) / car.wheelbase;
            if (!std::isfinite(k)) return false;
            if (std::find(kappas.begin(), kappas.end(), k) == kappas.end())
                kappas.push_back(k);
        }
        for (int direction : {-1, 1}) {
            if (direction < 0 ? !reverse : !forward) continue;
            if (first_hit(xs.data(), ys.data(), xs.size(), direction,
                          horizon, kappas, left, right, padded, n) >= 0)
                return false;
        }
        return true;
    } catch (...) {
        return false;
    }
}

Supervisor::Supervisor(Id expected_boot, double c1_ttl, double telemetry_ttl,
                       double command_ttl)
    : boot_(expected_boot), c1_ttl_(c1_ttl), telemetry_ttl_(telemetry_ttl),
      command_ttl_(command_ttl) {
    if (boot_ == 0 || !finite_all({c1_ttl_, telemetry_ttl_, command_ttl_}) ||
        c1_ttl_ <= 0 || telemetry_ttl_ <= 0 || command_ttl_ <= 0)
        throw std::invalid_argument("Invalid supervisor configuration");
}

void Supervisor::stop() noexcept {
    lease_ = deadline_ = -1;
    state_ = State::stopped;
}

void Supervisor::disarm() noexcept {
    lease_ = deadline_ = -1;
    if (state_ != State::stopped) state_ = State::disarmed;
}

bool Supervisor::advance(double now) noexcept {
    if (state_ == State::stopped || state_ == State::disarmed) return false;
    if (!std::isfinite(now) || now < 0 || now < clock_ ||
        (state_ == State::running && (now >= deadline_ || now >= lease_))) {
        stop();
        return false;
    }
    clock_ = now;
    return true;
}

bool Supervisor::pulse(double now, double sent) noexcept {
    if (!advance(now)) return false;
    const double expiry = sent + .25;
    if (!finite_all({sent, expiry}) || sent < 0 || sent <= sent_ ||
        sent > now || now - sent >= .20 || expiry <= now) {
        stop();
        return false;
    }
    sent_ = sent;
    lease_ = expiry;
    return true;
}

bool Supervisor::fresh(const Stamp& next, const Stamp& last,
                       double now, double limit) noexcept {
    return next.valid && std::isfinite(next.at) && next.at >= 0 &&
           next.at <= now && now - next.at < limit &&
           (!last.valid || (next.sequence > last.sequence && next.at > last.at));
}

double Supervisor::gate(double now, const Input& in, bool starting) noexcept {
    if (in.stop) { stop(); return 0; }
    if (in.disarm) { disarm(); return 0; }
    if (!advance(now)) return 0;
    if (in.fault || in.boot != boot_ || !in.clear) {
        stop();
        return 0;
    }
    if (!starting && state_ == State::waiting) return 0;
    if ((starting && state_ != State::waiting) || now >= lease_ ||
        !fresh(in.c1, c1_, now, c1_ttl_) ||
        !fresh(in.telemetry, telemetry_, now, telemetry_ttl_)) {
        stop();
        return 0;
    }
    const double c1_end = in.c1.at + c1_ttl_;
    const double telemetry_end = in.telemetry.at + telemetry_ttl_;
    const double command_end = now + command_ttl_;
    if (!finite_all({c1_end, telemetry_end, command_end})) {
        stop();
        return 0;
    }
    deadline_ = (std::min)({lease_, c1_end, telemetry_end, command_end});
    if (deadline_ <= now) { stop(); return 0; }
    c1_ = in.c1;
    telemetry_ = in.telemetry;
    state_ = State::running;
    return deadline_ - now;
}

double Supervisor::start(double now, const Input& in) noexcept {
    return gate(now, in, true);
}

double Supervisor::command(double now, const Input& in) noexcept {
    return gate(now, in, false);
}

double Supervisor::ttl(double now) noexcept {
    if (!advance(now) || state_ != State::running) return 0;
    return deadline_ - now;
}

} // namespace ap
