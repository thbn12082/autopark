#include "drive.hpp"
#include <algorithm>
#include <cmath>

namespace ap {
namespace {
constexpr double stop_band = .025;
constexpr double motion_eps = .010;
constexpr double progress_eps = .005;
constexpr double speed_cap = .12;
constexpr double start_level = .90;
constexpr double tracking_cap = .80;
constexpr double overspeed = .24;
constexpr double max_age = .25;
constexpr double max_gap = .15;
constexpr double dwell = .20;
constexpr double timeout = 1.;
constexpr double delay = .20;
constexpr double tolerance = 1e-9;
constexpr double rad = pi / 180.;

bool finite_pose(Pose p) noexcept {
    return std::isfinite(p.x) && std::isfinite(p.y) && std::isfinite(p.yaw);
}

double distance(Pose a, Pose b) noexcept {
    return std::hypot(a.x-b.x, a.y-b.y);
}

double unit(double x) noexcept {
    return std::clamp(x, 0., 1.);
}

bool valid_vehicle(const Vehicle& c) noexcept {
    for (double v : {c.wheelbase, c.width, c.max_speed, c.max_accel,
                     c.max_decel, c.max_steer, c.max_steer_rate}) {
        if (!std::isfinite(v) || v <= 0.) return false;
    }
    return std::isfinite(c.front) && c.front >= 0. &&
           std::isfinite(c.rear) && c.rear >= 0. &&
           c.max_steer < pi/2 && c.max_speed > motion_eps;
}

// The planner supplies geometric bicycle angles. The actuator angle needs
// the inverse of the measured curvature gain for this direction and side.
double feedforward(double nominal, int direction) noexcept {
    const double gain = direction > 0
        ? (nominal > 0. ? .49 : .65)
        : (nominal > 0. ? .63 : .95);
    return std::atan(std::tan(nominal) / gain);
}
} // namespace

Drive::Drive(Vehicle car) : car_(car) {}

void Drive::reset() {
    *this = Drive(car_);
}

Command Drive::neutral() const noexcept {
    return {0., steer_, 0., left_, fault_, done_};
}

Command Drive::fail() noexcept {
    fault_ = true;
    done_ = false;
    effort_ = 0.;
    return neutral();
}

void Drive::begin_leg(std::size_t first) {
    first_ = first;
    edge_ = end_ = first + 1;
    direction_ = path_[edge_].direction;
    while (end_ + 1 < path_.size() &&
           path_[end_ + 1].direction == direction_) ++end_;
    progress_ = arc_[first_];
    left_ = arc_[end_] - progress_;
    tracking_ = holding_ = still_ = moved_ = coasting_ = false;
    launch_ = true;
    effort_ = 0.;
}

void Drive::set_path(const Path& path) {
    reset();
    if (!valid_vehicle(car_) || path.size() < 2) return;
    path_ = path;
    arc_.resize(path.size(), 0.);
    for (std::size_t i = 0; i < path_.size(); ++i) {
        auto& w = path_[i];
        if (!finite_pose(w.pose) || !std::isfinite(w.steer)) return;
        w.pose.yaw = wrap(w.pose.yaw);
        if (i == 0) continue;
        if ((w.direction != 1 && w.direction != -1) ||
            std::abs(w.steer) > car_.max_steer + tolerance) return;
        const Pose a = path_[i-1].pose;
        const double length = distance(a, w.pose);
        if (!(length > 1e-8 && length <= .025 + tolerance)) return;
        const double dx = w.pose.x - a.x, dy = w.pose.y - a.y;
        const double along = w.direction * (dx*std::cos(a.yaw) + dy*std::sin(a.yaw));
        if (along < .85*length || std::abs(wrap(w.pose.yaw-a.yaw)) > .35) return;
        arc_[i] = arc_[i-1] + length;
        if (!std::isfinite(arc_[i]) || arc_[i] <= arc_[i-1]) return;
    }
    begin_leg(0);
    fault_ = false;
}

Command Drive::tick(Pose pose, double speed, double actual_steer,
                    double t, double pose_time, bool transition_ready) {
    if (fault_ || done_) return neutral();
    const double age = t - pose_time;
    const double dt = initialized_ ? t - last_t_ : .02;
    const double limit = std::min(overspeed, car_.max_speed);
    if (!finite_pose(pose) || !std::isfinite(speed) ||
        !std::isfinite(actual_steer) || !std::isfinite(t) ||
        !std::isfinite(pose_time) || age < 0. || age > max_age + tolerance ||
        !(dt > 0. && dt <= max_gap + tolerance) ||
        std::abs(speed) > limit ||
        std::abs(actual_steer) > car_.max_steer + tolerance ||
        (initialized_ && pose_time < stamp_)) return fail();

    pose.yaw = wrap(pose.yaw);
    const bool fresh = !initialized_ || pose_time > stamp_;
    const double gap = initialized_ ? pose_time - stamp_ : 0.;
    const double along = direction_ * speed;
    if (along < -motion_eps) return fail();
    if (!fresh && (distance(pose, last_pose_) > tolerance ||
                   std::abs(wrap(pose.yaw-last_pose_.yaw)) > tolerance)) return fail();
    if (!initialized_) steer_ = actual_steer;
    initialized_ = true;
    last_t_ = t;
    stamp_ = pose_time;
    last_pose_ = pose;

    // Project locally in path order. Never search across a cusp or select
    // a later crossing merely because it is spatially close.
    double u = 0., length = 0.;
    for (;;) {
        const Pose a = path_[edge_-1].pose, b = path_[edge_].pose;
        length = arc_[edge_] - arc_[edge_-1];
        u = ((pose.x-a.x)*(b.x-a.x) + (pose.y-a.y)*(b.y-a.y)) / length;
        if (!std::isfinite(u)) return fail();
        if (u < length || edge_ == end_) break;
        ++edge_;
    }
    const Pose a = path_[edge_-1].pose, b = path_[edge_].pose;
    const double q = unit(u / length);
    const Pose ref{a.x + q*(b.x-a.x), a.y + q*(b.y-a.y),
                   wrap(a.yaw + q*wrap(b.yaw-a.yaw))};
    const double heading = wrap(ref.yaw-pose.yaw);
    const double lateral = -(pose.x-ref.x)*std::sin(ref.yaw)
                           + (pose.y-ref.y)*std::cos(ref.yaw);
    const double raw = arc_[edge_-1] + u;
    if (distance(pose, ref) > .10 || std::abs(heading) > .75 ||
        raw > arc_[end_] + stop_band + tolerance ||
        (tracking_ && raw < progress_ - progress_eps - tolerance &&
         progress_ > arc_[first_] + progress_eps) ||
        raw < arc_[first_] - .04) return fail();

    const double prior_progress = progress_;
    if (fresh) progress_ = std::max(progress_, std::min(raw, arc_[end_]));
    left_ = std::max(0., arc_[end_] - progress_);
    // The first confirmed displacement on a short leg can also be
    // the first observation inside its braking zone.
    if (fresh && tracking_ && along > motion_eps && progress_-origin_ >= progress_eps-tolerance)
        moved_ = true;

    // Preview curvature only. Heading and cross-track feedback are relative
    // to the projection, so a vehicle exactly on an arc has zero feedback.
    const double preview = std::min(arc_[end_], progress_ + .015 + .15*std::abs(speed));
    std::size_t look = edge_;
    while (look < end_ && arc_[look] < preview) ++look;
    // Exact joins may end with a sub-millimetre arc to absorb pose noise.
    // Don't request a steering step for a turn wholly inside the stop band.
    while (look > edge_ && arc_[end_] - arc_[look-1] < stop_band) --look;
    const double nominal = left_ <= stop_band ? 0. : path_[look].steer;
    const double ff = feedforward(nominal, direction_);
    double wheel_limit = car_.max_steer;
    if (direction_ < 0 && std::abs(nominal) >= 10*rad-tolerance &&
        std::abs(nominal) <= 11*rad+tolerance) {
        wheel_limit = std::min(wheel_limit, (17.5 + unit((along-.045)/.045))*rad);
    }
    const double request = std::clamp(ff + direction_*1.5*heading
        - std::atan(1.2*lateral/(std::abs(speed)+.10)), -wheel_limit, wheel_limit);
    const double step = car_.max_steer_rate * std::min(dt, .02);
    steer_ += std::clamp(request-steer_, -step, step);
    steer_ = std::clamp(steer_, -car_.max_steer, car_.max_steer);
    if (!std::isfinite(steer_)) return fail();

    const double decel = std::min(.25, car_.max_decel);
    const double cap = std::min(speed_cap, car_.max_speed);
    const double reserve = decel * delay;
    const double safe = std::sqrt(reserve*reserve +
        2*decel*std::max(0., left_-stop_band)) - reserve;
    const double demand = std::min(cap, safe);

    if (holding_ || demand <= motion_eps) {
        effort_ = 0.;
        launch_ = false;
        if (!holding_) {
            holding_ = true;
            hold_at_ = t;
        }
        if (t-hold_at_ >= timeout || distance(pose, path_[end_].pose) > .045 ||
            std::abs(wrap(path_[end_].pose.yaw-pose.yaw)) > .30) return fail();
        if (std::abs(speed) > motion_eps) {
            still_ = false;
            return neutral();
        }
        if (!fresh) return neutral();
        // No board feedback exists in this API. Require continuous commanded
        // neutral plus distinct, stationary pose observations across the dwell.
        if (!still_ || distance(pose, still_pose_) > .002 ||
            std::abs(wrap(pose.yaw-still_pose_.yaw)) > rad) {
            still_ = true;
            still_at_ = t;
            still_stamp_ = pose_time;
            still_pose_ = pose;
            return neutral();
        }
        if (!transition_ready || t-still_at_ < dwell-tolerance ||
            pose_time-still_stamp_ < dwell-tolerance || pose_time <= hold_at_ ||
            age > .12 + tolerance) return neutral();
        if (end_ + 1 == path_.size()) {
            done_ = true;
        } else {
            if (!moved_) return fail();
            begin_leg(end_);
        }
        return neutral();
    }

    if (!tracking_) {
        tracking_ = true;
        progress_from_ = origin_ = progress_;
        motion_at_ = progress_at_ = t;
        launch_stamp_ = pose_time;
    } else if (t-std::min(motion_at_, progress_at_) >= timeout-tolerance) {
        return fail();
    }
    if (fresh) {
        if (along > motion_eps) motion_at_ = t;
        if (progress_ - progress_from_ >= progress_eps-tolerance) {
            progress_from_ = progress_;
            progress_at_ = t;
        }
    }
    if (along >= safe) {
        coasting_ = true;
        launch_ = false;
        effort_ = 0.;
        return neutral();
    }
    if (coasting_) {
        if (!fresh || along > motion_eps) return neutral();
        coasting_ = false;
    }

    const double launch_room = stop_band + limit*max_age + limit*limit/(2*decel);
    if (speed != 0. || progress_-origin_ >= progress_eps-tolerance ||
        left_ <= launch_room || gap > max_gap+tolerance ||
        pose_time-launch_stamp_ >= timeout) launch_ = false;

    const double base = .45*(.78 + .22*unit(safe/cap)) + demand-along;
    double level = std::clamp(base, 0., .52);
    if (launch_ && age <= .12+tolerance) {
        const double room = unit((max_gap-age)/.06);
        level += room*std::max(0., start_level-level);
    } else if (moved_ && along > motion_eps) {
        // Compare measured speed and progress on independent frames.
        const bool matched = nominal*actual_steer > 0. && steer_*actual_steer > 0. &&
                             std::abs(steer_-actual_steer) < 3*rad;
        const double angle = matched ? std::min(std::abs(steer_), std::abs(actual_steer)) : 0.;
        const double x = unit(angle/(21*rad));
        const double turn = x*x*(3.-2.*x);
        const double drag = direction_ < 0 ? .05 : 0.;
        const double fade = std::min(unit((safe-along)/.025), unit(1.+(demand-along)/.025));
        level = std::min(.52, level + fade*(drag + turn*(.07-drag)));
        if (fresh && gap >= .075 && gap <= max_gap + tolerance && age <= .12 &&
            left_ > launch_room && std::abs(steer_ - actual_steer) <= 3*rad) {
            const double observed = (progress_-prior_progress)/gap;
            const double deficit = demand - std::max(observed,along);
            if (observed > motion_eps && deficit > 0.) {
                const double extra = (tracking_cap-.52)*unit(deficit/.025)*fade;
                level = std::min({tracking_cap, level+extra,
                                  std::max(level,effort_) + (tracking_cap-.52)*gap/.20});
            }
        }
    }
    if (!fresh) level = std::min(level, effort_);
    const double limit_level = launch_ ? start_level : tracking_cap;
    // Step the magnitude up, preserving the signed direction and zero.
    const double steps = 10.*std::clamp(level, 0., limit_level);
    effort_ = steps > 0. ? std::max(1.,std::ceil(std::nextafter(steps,0.))) / 10. : 0.;
    return {direction_*effort_, steer_, direction_*demand, left_, false, false};
}

} // namespace ap
