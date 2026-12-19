#pragma once
#include "types.hpp"
#include <array>
#include <cstdint>
#include <deque>
#include <functional>
#include <mutex>
#include <optional>
#include <vector>

namespace ap {

using GyroDelta = std::function<std::optional<double>(double, double)>;

struct LidarConfig {
    double speed_window{.30}, idle_time{.40}, idle_distance{.006};
    double idle_yaw{.04}, max_gap{.25}, max_speed{.55}, max_yaw_rate{2.};
};

struct C1Sample {
    double t{};
    Pose pose{};
    std::optional<double> speed;
};

struct Turn { double dt{}, delta{}; };

double slope(double dt, double dx, double dy, double yaw, double turn,
             std::optional<double> gyro = std::nullopt,
             double max_rate = 2., double tolerance = .04);

class LidarMotion {
public:
    explicit LidarMotion(LidarConfig config = {}, GyroDelta gyro = {});
    void reset() noexcept;
    bool stationary() const noexcept { return speed_ && *speed_ == 0.; }
    std::optional<double> speed() const noexcept { return speed_; }
    std::optional<double> update(Pose pose, double t);
private:
    struct Scan { double t; Pose pose; };
    double pair_speed(const Scan& a, const Scan& b) const;
    LidarConfig cfg_;
    GyroDelta gyro_;
    std::deque<Scan> history_;
    std::optional<double> speed_;
    std::vector<double> slopes_, older_;
};

namespace fusion_detail {
struct Reading { double t, value; };
enum class Tick { duplicate, restart, next };
struct SampleClock {
    std::optional<double> rx;
    std::optional<std::uint32_t> device;
    double elapsed{}, offset{};
    Tick push(double received, std::optional<std::uint32_t> ms,
              double max_gap, bool check_rx) noexcept;
};
} // namespace fusion_detail

class GyroMotion {
public:
    explicit GyroMotion(double max_gap_s = .08, double max_tail_s = .04);
    void reset();
    // Omit the device clock for timestamps already in host seconds.
    void add(double received_at, std::optional<std::uint32_t> device_ms,
             double yaw_rate);
    void add(double t, double yaw_rate) { add(t, std::nullopt, yaw_rate); }
    std::optional<std::vector<Turn>> turns(double start, double end) const;
    std::optional<double> angle(double start, double end) const;
private:
    std::optional<double> integrate(double start, double end,
                                    std::vector<Turn>* output) const;
    double max_gap_, max_tail_;
    mutable std::mutex mutex_;
    fusion_detail::SampleClock clock_;
    std::deque<fusion_detail::Reading> samples_;
};

Pose advance_with_gyro(Pose pose, double speed, const std::vector<Turn>& turns);
double decel_speed(const std::optional<C1Sample>& previous, const C1Sample& sample,
                   double speed, double age, double max_gap = .15) noexcept;

class LongitudinalMotion {
public:
    explicit LongitudinalMotion(char axis = 'y', int sign = -1);
    void reset() noexcept;
    void reset_motion() noexcept;
    void add(double rx, std::optional<std::uint32_t> device_ms,
             double acceleration, bool at_rest = false);
    void telemetry(double rx, std::optional<std::uint32_t> device_ms,
                   double ax, double ay, bool at_rest = false);
    void observe(double stamp, std::optional<double> speed, Pose pose);
    std::optional<double> predict(double stamp, double speed, double now) const;
    std::optional<double> bias() const noexcept { return bias_; }
    std::optional<double> noise() const noexcept { return noise_; }
    int votes() const noexcept { return votes_; }
    char axis() const noexcept { return axis_; }
    int sign() const noexcept { return sign_; }
private:
    std::optional<double> integrate(double start, double end) const noexcept;
    char axis_;
    int sign_;
    fusion_detail::SampleClock clock_;
    std::deque<fusion_detail::Reading> samples_, idle_;
    std::optional<double> bias_, noise_;
    double calibrated_at_{};
    std::optional<C1Sample> anchor_;
    std::optional<fusion_detail::Reading> interval_;
    int votes_{}, direction_{};
};

using Matrix3 = std::array<std::array<double, 3>, 3>;
struct EkfResult {
    std::array<double, 3> delta{};
    Matrix3 covariance{};
};
EkfResult ekf(const Matrix3& p, const Matrix3& r, double dt, double dx,
              double dy, double ex, double ey, double et);

class C1GyroEkf {
public:
    C1GyroEkf() { reset(); }
    void reset() noexcept;
    Pose update(Pose pose, double t, std::optional<double> speed,
                const GyroDelta& gyro_delta);
    bool corrected() const noexcept { return corrected_; }
    const Matrix3& covariance() const noexcept { return p_; }
private:
    Matrix3 p_{};
    std::optional<C1Sample> last_;
    Pose estimate_{};
    bool corrected_{};
};

class Fusion {
public:
    explicit Fusion(char axis = 'y', int sign = -1);
    void reset();
    void imu(double t, double gyro_z, double ax, double ay);
    void imu_device(double rx, std::uint32_t device_ms, double gyro_z,
                    double ax, double ay, bool at_rest);
    std::optional<double> update(Pose measured, double t);
    Pose estimate() const;
    bool stationary() const;
    std::optional<double> predict_speed(double now) const;
private:
    mutable std::mutex mutex_;
    GyroMotion gyro_;
    LongitudinalMotion accel_;
    GyroDelta gyro_delta_;
    LidarMotion lidar_;
    C1GyroEkf ekf_;
    std::optional<C1Sample> last_;
    Pose estimate_{};
};

} // namespace ap
