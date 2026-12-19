#pragma once
#include <cmath>
#include <vector>

namespace ap {
constexpr double pi = 3.14159265358979323846;
inline double wrap(double x) noexcept { return std::remainder(x, 2*pi); }

// SI units. Pose is the rear axle center, +x forward, +y left, CCW positive.
struct Point { double x{}, y{}; };
struct Pose { double x{}, y{}, yaw{}; };
struct Vehicle {
    double wheelbase{.21}, width{.16}, front{.037}, rear{.047};
    double max_steer{.45}, max_speed{.30}, max_accel{1.5}, max_decel{1.5}, max_steer_rate{pi/2};
};
struct Waypoint { Pose pose; double steer{}; int direction{1}; };
using Path = std::vector<Waypoint>;
using Cloud = std::vector<Point>;
} // namespace ap
