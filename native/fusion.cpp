#include "fusion.hpp"
#include <algorithm>
#include <cmath>
#include <limits>
#include <stdexcept>
#include <utility>

namespace ap {
namespace {
constexpr double epsilon = 1e-5;
constexpr double yaw_noise = .35 * pi / 180.;
constexpr Matrix3 measurement{{
    {{.002 * .002, 0., 0.}},
    {{0., .002 * .002, 0.}},
    {{0., 0., yaw_noise * yaw_noise}}
}};

bool finite_pose(Pose p) noexcept {
    return std::isfinite(p.x) && std::isfinite(p.y) && std::isfinite(p.yaw);
}
bool same(Pose a, Pose b) noexcept {
    return a.x == b.x && a.y == b.y && a.yaw == b.yaw;
}
Point body(Pose a, Pose b) noexcept {
    const double dx = b.x - a.x, dy = b.y - a.y;
    const double c = std::cos(a.yaw), s = std::sin(a.yaw);
    return {dx*c + dy*s, -dx*s + dy*c};
}
double distance(Pose a, Pose b) noexcept {
    return std::hypot(b.x - a.x, b.y - a.y);
}
double median(std::vector<double>& values) {
    auto mid = values.begin() + values.size()/2;
    std::nth_element(values.begin(), mid, values.end());
    if (values.size() % 2) return *mid;
    return .5 * (*std::max_element(values.begin(), mid) + *mid);
}
void append(std::deque<fusion_detail::Reading>& q, std::size_t capacity,
            double t, double value) {
    if (q.size() == capacity) q.pop_front();
    q.push_back({t, value});
}
} // namespace

double slope(double dt, double dx, double dy, double yaw, double turn,
             std::optional<double> gyro, double max_rate, double tolerance) {
    if (!(dt > 0.) || !std::isfinite(dt))
        throw std::invalid_argument("Invalid C1 interval");
    const double middle = yaw + .5*turn;
    const double raw = (dx*std::cos(middle) + dy*std::sin(middle))/dt;
    if (!gyro || raw == 0. || !std::isfinite(*gyro) ||
        std::abs(*gyro) > max_rate*dt || std::abs(*gyro-turn) > tolerance)
        return raw;
    const double h = .5 * *gyro;
    double arc = (dx*std::cos(yaw+h) + dy*std::sin(yaw+h))/dt;
    if (std::abs(h) > 1e-9 && std::abs(h) < pi/2.) arc *= h/std::sin(h);
    return std::abs(arc-raw) <= .025*std::abs(raw) ? arc : raw;
}

LidarMotion::LidarMotion(LidarConfig config, GyroDelta gyro)
    : cfg_(config), gyro_(std::move(gyro)) {
    for (double v : {cfg_.speed_window, cfg_.idle_time, cfg_.idle_distance,
                     cfg_.idle_yaw, cfg_.max_gap, cfg_.max_speed, cfg_.max_yaw_rate})
        if (!std::isfinite(v) || v <= 0.)
            throw std::invalid_argument("Invalid lidar motion configuration");
    slopes_.reserve(16);
    older_.reserve(8);
}
void LidarMotion::reset() noexcept {
    history_.clear();
    speed_.reset();
}
double LidarMotion::pair_speed(const Scan& a, const Scan& b) const {
    const double dx = b.pose.x-a.pose.x, dy = b.pose.y-a.pose.y;
    std::optional<double> angle;
    if (gyro_ && (dx != 0. || dy != 0.)) angle = gyro_(a.t, b.t);
    return slope(b.t-a.t, dx, dy, a.pose.yaw, wrap(b.pose.yaw-a.pose.yaw),
                 angle, cfg_.max_yaw_rate, cfg_.idle_yaw);
}
std::optional<double> LidarMotion::update(Pose pose, double t) {
    if (!std::isfinite(t) || !finite_pose(pose))
        throw std::invalid_argument("Nonfinite C1 sample");
    if (!history_.empty()) {
        const auto& last = history_.back();
        const double dt = t-last.t;
        if (std::abs(dt) < epsilon) {
            if (!same(pose, last.pose))
                throw std::invalid_argument("Conflicting C1 timestamp");
            return speed_;
        }
        if (dt < 0. || !std::isfinite(dt))
            throw std::invalid_argument("Invalid C1 timestamp order");
        const double turn = wrap(pose.yaw-last.pose.yaw);
        if (!std::isfinite(turn) ||
            distance(pose, last.pose) > cfg_.max_speed*dt + cfg_.idle_distance ||
            std::abs(turn) > cfg_.max_yaw_rate*dt + cfg_.idle_yaw)
            throw std::invalid_argument("Implausible C1 motion");
        if (dt > cfg_.max_gap) reset();
    }
    history_.push_back({t, pose});
    const double horizon = std::max(cfg_.speed_window, cfg_.idle_time);
    while (history_.size() > 1 && t-history_[1].t >= horizon-epsilon)
        history_.pop_front();
    const auto n = history_.size();
    std::size_t idle = n;
    for (auto i = n; i > 0; --i) {
        if (t-history_[i-1].t >= cfg_.idle_time-epsilon) {
            idle = i-1;
            break;
        }
    }
    bool stopped = n-idle >= 3;
    for (auto i = idle; stopped && i < n; ++i) {
        for (auto j = i+1; j < n; ++j) {
            const Pose a = history_[i].pose, b = history_[j].pose;
            if (distance(a,b) > cfg_.idle_distance ||
                std::abs(wrap(b.yaw-a.yaw)) > cfg_.idle_yaw) {
                stopped = false;
                break;
            }
        }
    }
    if (stopped) return speed_ = 0.;

    std::size_t first = 0;
    while (first < n && t-history_[first].t > cfg_.speed_window+epsilon) ++first;
    std::optional<double> result;
    if (n-first >= 3 && t-history_[first].t >= cfg_.speed_window/2.) {
        slopes_.clear();
        older_.clear();
        double va = 0., vb = 0.;
        for (auto i = first; i < n; ++i) {
            for (auto j = i+1; j < n; ++j) {
                const double v = pair_speed(history_[i], history_[j]);
                slopes_.push_back(v);
                if (j != i+1) continue;
                if (j == n-1) vb = v;
                else if (j == n-2) va = v;
                else older_.push_back(v);
            }
        }
        // Borrow the edge interval only for detecting a speed change.
        if (n-first == 3 && n >= 4 && t-history_[n-4].t <= cfg_.speed_window+.015)
            older_.push_back(pair_speed(history_[n-4], history_[n-3]));
        const double raw = median(slopes_);
        result = raw;
        if (!older_.empty()) {
            const double da = history_[n-2].t-history_[n-3].t;
            const double db = history_[n-1].t-history_[n-2].t;
            const double old = median(older_);
            const double threshold = cfg_.idle_distance/std::min(da,db);
            if (std::abs(raw) < .22 && va*vb > 0. && vb*raw > 0. &&
                (va-old)*(vb-old) > 0. &&
                std::min(std::abs(va-old),std::abs(vb-old)) > threshold &&
                std::abs(va-vb) <= threshold) {
                result = (da*va+db*vb)/(da+db);
            } else if (speed_ && *speed_ != 0.) {
                const auto range = std::minmax_element(slopes_.begin(), slopes_.end());
                if (*range.second-*range.first > 1e-8 && std::abs(raw) > .025 &&
                    std::abs(raw) < .20 && raw * *speed_ > 0. &&
                    std::abs(raw-*speed_) < threshold/2. && std::abs(vb-raw) <= threshold)
                    result = *speed_ + .4*(raw-*speed_);
            }
        }
    }
    if ((result && *result == 0.) || (!result && idle != n)) {
        const auto& a = history_.front();
        const double v = body(a.pose,pose).x/(t-a.t);
        if (v != 0.) result = v;
        else result.reset();
    }
    return speed_ = result;
}

fusion_detail::Tick fusion_detail::SampleClock::push(
        double received, std::optional<std::uint32_t> ms,
        double max_gap, bool check_rx) noexcept {
    Tick status = Tick::restart;
    if (rx && device.has_value() == ms.has_value()) {
        const double host_dt = received-*rx;
        double dt = host_dt;
        if (ms) {
            const auto ticks = static_cast<std::uint32_t>(*ms-*device);
            dt = check_rx ? ticks*.001 : ticks/1000.;
        }
        if (dt == 0.) return Tick::duplicate;
        if (dt > 0. && dt <= max_gap &&
            (!check_rx || (host_dt >= 0. && host_dt <= .09))) {
            status = Tick::next;
            if (ms) {
                elapsed += dt;
                offset = std::min(offset, received-elapsed);
            } else elapsed = received-offset;
        }
    }
    if (status == Tick::restart) {
        elapsed = 0.;
        offset = received;
    }
    rx = received;
    device = ms;
    return status;
}

GyroMotion::GyroMotion(double gap, double tail) : max_gap_(gap), max_tail_(tail) {
    if (!std::isfinite(gap) || gap <= 0. || !std::isfinite(tail) || tail < 0.)
        throw std::invalid_argument("Invalid gyro timing");
}
void GyroMotion::reset() {
    std::lock_guard<std::mutex> lock(mutex_);
    samples_.clear();
    clock_ = {};
}
void GyroMotion::add(double rx, std::optional<std::uint32_t> ms, double rate) {
    std::lock_guard<std::mutex> lock(mutex_);
    if (!std::isfinite(rx) || !(std::abs(rate) <= 2.)) {
        samples_.clear();
        return;
    }
    const auto tick = clock_.push(rx, ms, max_gap_+1e-9, false);
    if (tick == fusion_detail::Tick::duplicate) return;
    if (tick == fusion_detail::Tick::restart) samples_.clear();
    append(samples_, 64, clock_.elapsed, rate);
}
std::optional<double> GyroMotion::integrate(double start, double end,
                                             std::vector<Turn>* output) const {
    if (!std::isfinite(start) || !std::isfinite(end) || end <= start)
        return std::nullopt;
    std::lock_guard<std::mutex> lock(mutex_);
    const auto n = samples_.size();
    if (n < 2) return std::nullopt;
    double a = start-clock_.offset;
    const double last = end-clock_.offset;
    if (a < samples_.front().t-1e-9 || last > samples_.back().t+max_tail_+1e-9)
        return std::nullopt;
    a = std::max(a,samples_.front().t);
    if (last <= a) return std::nullopt;
    std::size_t i = 0;
    while (i+1 < n && samples_[i+1].t <= a) ++i;
    auto rate = [&](double t) {
        const auto& p = samples_[i];
        if (i+1 == n) return p.value;
        const auto& q = samples_[i+1];
        return p.value + (t-p.t)/(q.t-p.t)*(q.value-p.value);
    };
    double total = 0., ra = rate(a);
    while (a < last) {
        double b = last;
        if (i+1 < n && samples_[i+1].t <= last) b = samples_[++i].t;
        const double rb = rate(b), delta = (b-a)*(ra+rb)/2.;
        if (output) output->push_back({b-a,delta});
        total += delta;
        a = b;
        ra = rb;
    }
    return total;
}
std::optional<std::vector<Turn>> GyroMotion::turns(double start, double end) const {
    std::vector<Turn> result;
    if (!integrate(start,end,&result)) return std::nullopt;
    return result;
}
std::optional<double> GyroMotion::angle(double start, double end) const {
    return integrate(start,end,nullptr);
}
Pose advance_with_gyro(Pose p, double speed, const std::vector<Turn>& turns) {
    if (!finite_pose(p) || !std::isfinite(speed))
        throw std::invalid_argument("Invalid motion origin");
    for (const auto& turn : turns) {
        if (!std::isfinite(turn.dt) || turn.dt < 0. || !std::isfinite(turn.delta))
            throw std::invalid_argument("Invalid gyro interval");
        const double h = turn.delta/2.;
        const double ds = speed*turn.dt*(std::abs(h)>1e-9 ? std::sin(h)/h : 1.);
        p.x += ds*std::cos(p.yaw+h);
        p.y += ds*std::sin(p.yaw+h);
        p.yaw += turn.delta;
    }
    p.yaw = wrap(p.yaw);
    return p;
}
double decel_speed(const std::optional<C1Sample>& previous, const C1Sample& sample,
                   double speed, double age, double max_gap) noexcept {
    if (!previous || !(age > 0. && age <= .25) || std::abs(speed) <= .01 ||
        !previous->speed || *previous->speed*speed <= 0.) return speed;
    const double dt = sample.t-previous->t;
    if (!(dt >= .075 && dt <= max_gap) || std::abs(*previous->speed)<std::abs(speed))
        return speed;
    const auto d = body(previous->pose,sample.pose);
    const double raw = d.x/dt;
    if (raw*speed <= 0. || std::abs(d.y) > .004 || std::abs(raw)+.005 >= std::abs(speed) ||
        std::abs(wrap(sample.pose.yaw-previous->pose.yaw)) > 4.*pi/180.) return speed;
    return std::copysign(std::max(std::abs(raw),.5*std::abs(speed)),speed);
}

LongitudinalMotion::LongitudinalMotion(char axis, int sign) : axis_(axis), sign_(sign) {
    if ((axis != 'x' && axis != 'y') || (sign != 1 && sign != -1))
        throw std::invalid_argument("Invalid BNO085 longitudinal axis");
    reset();
}
void LongitudinalMotion::reset_motion() noexcept {
    samples_.clear();
    anchor_.reset();
    interval_.reset();
    votes_ = direction_ = 0;
}
void LongitudinalMotion::reset() noexcept {
    reset_motion();
    idle_.clear();
    bias_.reset();
    noise_.reset();
    calibrated_at_ = -std::numeric_limits<double>::infinity();
    clock_ = {};
}
void LongitudinalMotion::telemetry(double rx, std::optional<std::uint32_t> ms,
                                  double ax, double ay, bool at_rest) {
    add(rx,ms,axis_ == 'y' ? ay : ax,at_rest);
}
void LongitudinalMotion::add(double rx, std::optional<std::uint32_t> ms,
                             double acceleration, bool at_rest) {
    if (!std::isfinite(rx) || !(std::abs(acceleration) <= 3.)) {
        reset_motion();
        idle_.clear();
        clock_ = {};
        return;
    }
    const auto tick = clock_.push(rx,ms,.065,true);
    if (tick == fusion_detail::Tick::duplicate) return;
    if (tick == fusion_detail::Tick::restart) {
        reset_motion();
        idle_.clear();
    }
    const double t = clock_.elapsed, value = sign_*acceleration;
    if (rx-clock_.offset-t > .05) {
        reset_motion();
        idle_.clear();
        return;
    }
    if (at_rest) {
        reset_motion();
        append(idle_,40,t,value);
        if (rx-calibrated_at_ > 1. || std::abs(value) > .3) bias_.reset();
        if (idle_.size() >= 10 && t-idle_.front().t >= .36) {
            std::vector<double> values;
            values.reserve(idle_.size());
            for (const auto& s : idle_) values.push_back(s.value);
            const double bias = median(values);
            for (auto& v : values) v = std::abs(v-bias);
            const double noise = median(values);
            if (std::abs(bias) <= .18 && noise <= .06 &&
                *std::max_element(values.begin(),values.end()) < .25) {
                bias_ = bias;
                noise_ = std::max(.025,2.5*noise);
                calibrated_at_ = rx;
            } else bias_.reset();
        }
        return;
    }
    idle_.clear();
    if (bias_) append(samples_,32,t,value-*bias_);
}
std::optional<double> LongitudinalMotion::integrate(double start, double end) const noexcept {
    if (samples_.size() < 3 || !(end-start > 0. && end-start <= .15))
        return std::nullopt;
    const double lo = start-clock_.offset, hi = end-clock_.offset;
    const auto& last = samples_.back();
    if (lo < samples_.front().t || hi > last.t+.035) return std::nullopt;
    double total = 0.;
    for (std::size_t i = 1; i < samples_.size(); ++i) {
        const auto& a = samples_[i-1];
        const auto& b = samples_[i];
        const double dt = std::min(b.t,hi)-std::max(a.t,lo);
        if (dt > 0.) {
            if (std::max(std::abs(a.value),std::abs(b.value)) > 1.8) return std::nullopt;
            total += .5*(a.value+b.value)*dt;
        }
    }
    const double tail = std::max(0.,hi-std::max(lo,last.t));
    if (tail > 0. && std::abs(last.value) > 1.8) return std::nullopt;
    return total+tail*last.value;
}
void LongitudinalMotion::observe(double stamp, std::optional<double> speed, Pose pose) {
    if (!bias_ || !speed || !std::isfinite(stamp) || !std::isfinite(*speed) ||
        !finite_pose(pose)) {
        reset_motion();
        return;
    }
    if (anchor_ && stamp == anchor_->t) {
        if (!same(pose,anchor_->pose) || speed != anchor_->speed) reset_motion();
        return;
    }
    if (anchor_ && !(stamp-anchor_->t >= .065 && stamp-anchor_->t <= .15)) reset_motion();
    if (direction_ && direction_ * *speed < -.01) reset_motion();
    const auto previous = interval_;
    interval_.reset();
    if (std::abs(*speed) <= .01) votes_ = direction_ = 0;
    else {
        direction_ = *speed > 0. ? 1 : -1;
        if (anchor_) {
            const auto d = body(anchor_->pose,pose);
            const double v = d.x/(stamp-anchor_->t), mid = .5*(stamp+anchor_->t);
            if (std::abs(d.y) <= .004 && direction_*v > 0. && direction_*v < .24) {
                interval_ = fusion_detail::Reading{mid,v};
                if (previous) {
                    const auto delta = integrate(previous->t,mid);
                    const double change = v-previous->value;
                    if (delta && std::abs(change) > .015 &&
                        std::abs(*delta) > *noise_*(mid-previous->t)) {
                        if (change * *delta < 0. || std::abs(change-*delta) > .09) votes_ = 0;
                        else votes_ = std::min(3,votes_+1);
                    }
                }
            }
        }
    }
    anchor_ = C1Sample{stamp,pose,speed};
}
std::optional<double> LongitudinalMotion::predict(double stamp, double speed, double now) const {
    if (votes_ < 2 || !anchor_ || anchor_->t != stamp || anchor_->speed != speed ||
        !clock_.rx || !(std::abs(speed) > .02 && std::abs(speed) < .24) ||
        !(now-stamp > 0. && now-stamp <= .12) ||
        !(now-*clock_.rx >= 0. && now-*clock_.rx <= .04)) return std::nullopt;
    auto delta = integrate(stamp,now);
    if (!delta || std::abs(*delta) > .06) return std::nullopt;
    if (std::abs(*delta) <= *noise_*(now-stamp)) *delta = 0.;
    const double value = speed+std::clamp(.5 * *delta,-.015,.015);
    if (value*speed > 0. && std::abs(value) < .24) return value;
    return std::nullopt;
}

EkfResult ekf(const Matrix3& p, const Matrix3& r, double dt, double dx,
              double dy, double ex, double ey, double et) {
    Matrix3 f{}, pred{}, l{}, gain{}, rest{};
    const double residual[3] = {ex,ey,et};
    EkfResult result;
    for (int i = 0; i < 3; ++i) f[i][i] = 1.;
    f[0][2] = -dy;
    f[1][2] = dx;
    for (int i = 0; i < 3; ++i) {
        for (int j = 0; j < 3; ++j) {
            double s = 0.;
            for (int k = 0; k < 3; ++k)
                for (int m = 0; m < 3; ++m) s += f[i][k]*p[k][m]*f[j][m];
            const double q = (i == 2 ? .045 : .03)*dt;
            pred[i][j] = s + (i == j ? q*q : 0.);
        }
    }
    // Cholesky factorization of the innovation covariance.
    for (int i = 0; i < 3; ++i) {
        for (int j = 0; j <= i; ++j) {
            double s = pred[i][j]+r[i][j];
            for (int k = 0; k < j; ++k) s -= l[i][k]*l[j][k];
            if (i == j) {
                if (!std::isfinite(s) || s <= 0.)
                    throw std::invalid_argument("Covariance is not positive definite");
                l[i][j] = std::sqrt(s);
            } else l[i][j] = s/l[j][j];
        }
    }
    for (int i = 0; i < 3; ++i) {
        for (int j = 0; j < 3; ++j) {
            double s = pred[i][j];
            for (int k = 0; k < j; ++k) s -= l[j][k]*gain[i][k];
            gain[i][j] = s/l[j][j];
        }
        for (int j = 2; j >= 0; --j) {
            double s = gain[i][j];
            for (int k = j+1; k < 3; ++k) s -= l[k][j]*gain[i][k];
            gain[i][j] = s/l[j][j];
            rest[i][j] = (i == j ? 1. : 0.)-gain[i][j];
            result.delta[i] -= rest[i][j]*residual[j];
        }
    }
    // Joseph covariance update.
    for (int i = 0; i < 3; ++i)
        for (int j = 0; j < 3; ++j)
            for (int k = 0; k < 3; ++k)
                for (int m = 0; m < 3; ++m)
                    result.covariance[i][j] += rest[i][k]*pred[k][m]*rest[j][m]
                                              + gain[i][k]*r[k][m]*gain[j][m];
    return result;
}
void C1GyroEkf::reset() noexcept {
    p_ = measurement;
    last_.reset();
    estimate_ = {};
    corrected_ = false;
}
Pose C1GyroEkf::update(Pose pose, double t, std::optional<double> speed,
                       const GyroDelta& gyro) {
    if (!finite_pose(pose) || !std::isfinite(t))
        throw std::invalid_argument("Invalid EKF observation");
    if (last_ && t == last_->t && same(pose,last_->pose)) return estimate_;
    if (!speed || !std::isfinite(*speed) || std::abs(*speed) <= .02) {
        reset();
        return pose;
    }
    auto restart = [&]() {
        reset();
        last_ = C1Sample{t,pose,speed};
        return estimate_ = pose;
    };
    if (!last_ || !gyro) return restart();
    const double dt = t-last_->t, old = *last_->speed;
    if (dt < .02 || dt > .15 || old * *speed <= 0. || std::abs(old-*speed) > .06)
        return restart();
    const auto angle = gyro(last_->t,t);
    if (!angle || !std::isfinite(*angle) || std::abs(*angle) > 2.*dt ||
        std::abs(wrap(pose.yaw-last_->pose.yaw-*angle)) > .04) return restart();
    const double h = .5 * *angle;
    double ds = .5*(*speed+old)*dt;
    if (std::abs(h) > 1e-8) ds *= std::sin(h)/h;
    const double dx = ds*std::cos(estimate_.yaw+h), dy = ds*std::sin(estimate_.yaw+h);
    const auto result = ekf(p_,measurement,dt,dx,dy,pose.x-estimate_.x-dx,
                            pose.y-estimate_.y-dy,wrap(pose.yaw-estimate_.yaw-*angle));
    const auto& d = result.delta;
    if (!(std::hypot(d[0],d[1]) <= .002 && std::abs(d[2]) <= .5*pi/180.))
        return restart();
    p_ = result.covariance;
    estimate_ = {pose.x+d[0],pose.y+d[1],wrap(pose.yaw+d[2])};
    last_ = C1Sample{t,pose,speed};
    corrected_ = true;
    return estimate_;
}

Fusion::Fusion(char axis, int sign)
    : accel_(axis,sign), gyro_delta_([this](double a, double b) {
          return gyro_.angle(a,b);
      }), lidar_({},gyro_delta_) {}
void Fusion::reset() {
    std::lock_guard<std::mutex> lock(mutex_);
    gyro_.reset();
    accel_.reset();
    lidar_.reset();
    ekf_.reset();
    last_.reset();
    estimate_ = {};
}
void Fusion::imu(double t, double gyro_z, double ax, double ay) {
    std::lock_guard<std::mutex> lock(mutex_);
    gyro_.add(t,gyro_z);
    // With host-only telemetry, calibrate from a recent confirmed C1 stop.
    const bool rest = last_ && lidar_.stationary() && t >= last_->t && t-last_->t <= .25;
    accel_.telemetry(t,std::nullopt,ax,ay,rest);
}
void Fusion::imu_device(double rx, std::uint32_t ms, double gyro_z,
                        double ax, double ay, bool at_rest) {
    std::lock_guard<std::mutex> lock(mutex_);
    gyro_.add(rx,ms,gyro_z);
    accel_.telemetry(rx,ms,ax,ay,at_rest);
}
std::optional<double> Fusion::update(Pose measured, double t) {
    std::lock_guard<std::mutex> lock(mutex_);
    const auto speed = lidar_.update(measured,t);
    if (last_ && std::abs(t-last_->t) < epsilon) return speed;
    accel_.observe(t,speed,measured);
    estimate_ = ekf_.update(measured,t,speed,gyro_delta_);
    last_ = C1Sample{t,measured,speed};
    return speed;
}
Pose Fusion::estimate() const {
    std::lock_guard<std::mutex> lock(mutex_);
    return estimate_;
}
bool Fusion::stationary() const {
    std::lock_guard<std::mutex> lock(mutex_);
    return lidar_.stationary();
}
std::optional<double> Fusion::predict_speed(double now) const {
    std::lock_guard<std::mutex> lock(mutex_);
    if (!last_ || !last_->speed) return std::nullopt;
    return accel_.predict(last_->t,*last_->speed,now);
}
} // namespace ap
