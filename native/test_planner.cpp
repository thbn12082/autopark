#include "planner.hpp"

#include <algorithm>
#include <cmath>
#include <exception>
#include <functional>
#include <iostream>
#include <limits>
#include <stdexcept>

namespace {
using namespace ap;
using Map = std::function<bool(Point)>;

void check(bool condition, const char* message) {
    if (!condition) throw std::runtime_error(message);
}

bool same(Pose a, Pose b) {
    return std::hypot(a.x - b.x, a.y - b.y) < 1e-7 &&
           std::abs(wrap(a.yaw - b.yaw)) < 1e-7;
}

// Independent integration using the instantaneous centre of rotation.
Pose integrate(Pose p, double distance, double curvature) {
    const double end = p.yaw + distance * curvature;
    if (std::abs(curvature) < 1e-8) {
        p.x += distance * std::cos(p.yaw);
        p.y += distance * std::sin(p.yaw);
    } else {
        p.x += (std::sin(end) - std::sin(p.yaw)) / curvature;
        p.y += (std::cos(p.yaw) - std::cos(end)) / curvature;
    }
    p.yaw = wrap(end);
    return p;
}

void footprint(Pose p, const Vehicle& car, const Map& freeSpace) {
    const double c = std::cos(p.yaw), s = std::sin(p.yaw);
    const double length = car.rear + car.wheelbase + car.front;
    const int nx = static_cast<int>(std::ceil(length / .008));
    const int ny = static_cast<int>(std::ceil(car.width / .008));
    for (int i = 0; i <= nx; ++i) {
        const double x = -car.rear + length * i / nx;
        for (int j = 0; j <= ny; ++j) {
            const double y = car.width * (static_cast<double>(j) / ny - .5);
            check(freeSpace({p.x + c * x - s * y, p.y + s * x + c * y}),
                  "swept body enters blocked or unknown space");
        }
    }
}

void verify(const Path& path, Pose start, Pose goal, const Vehicle& car, const Map& freeSpace) {
    check(!path.empty(), "expected a feasible path");
    check(same(path.front().pose, start), "wrong start");
    check(same(path.back().pose, goal), "wrong goal");
    footprint(start, car, freeSpace);
    for (std::size_t i = 1; i < path.size(); ++i) {
        const Pose a = path[i - 1].pose;
        const Waypoint& w = path[i];
        const double chord = std::hypot(w.pose.x - a.x, w.pose.y - a.y);
        check(chord > 0 && chord <= .02500001, "invalid waypoint spacing");
        check(w.direction == 1 || w.direction == -1, "invalid direction");
        check(std::abs(w.steer) <= car.max_steer + 1e-10, "steering limit exceeded");
        const double k = std::tan(w.steer) / car.wheelbase;
        const double half = .5 * std::abs(wrap(w.pose.yaw - a.yaw));
        const double length = w.direction * chord * (half < 1e-9 ? 1.0 : half / std::sin(half));
        const Pose end = integrate(a, length, k);
        check(std::hypot(end.x - w.pose.x, end.y - w.pose.y) < 2e-7 &&
              std::abs(wrap(end.yaw - w.pose.yaw)) < 3e-7,
              "incoming controls violate bicycle integration");
        const int steps = std::max(1, static_cast<int>(std::ceil(std::abs(length) / .003)));
        for (int j = 1; j <= steps; ++j)
            footprint(integrate(a, length * j / steps, k), car, freeSpace);
    }
}

void tests() {
    const Vehicle car{};
    const Map open = [](Point p) { return std::abs(p.x) < 3 && std::abs(p.y) < 3; };
    const Pose origin{};
    const Pose straight{1.1, 0, 0};
    const Path forward = plan(origin, straight, car, open);
    verify(forward, origin, straight, car, open);
    for (const auto& w : forward)
        check(w.direction == 1 && std::abs(w.steer) < 1e-9, "straight motion should be direct");

    const Pose behind{-.73, 0, 0};
    const Path reverse = plan(origin, behind, car, open);
    verify(reverse, origin, behind, car, open);
    for (const auto& w : reverse)
        check(w.direction == -1 && std::abs(w.steer) < 1e-9, "expected straight reverse");

    const Pose quarter{.5, .5, pi / 2};
    const Path turn = plan(origin, quarter, car, open);
    verify(turn, origin, quarter, car, open);
    check(turn.size() > 2 && turn[1].steer > 0, "missing left steering arc");

    const Pose rotated{-.35, .2, 3.05};
    const Pose reverseGoal = integrate(rotated, -.56, -1.8);
    const Path reverseTurn = plan(rotated, reverseGoal, car, open);
    verify(reverseTurn, rotated, reverseGoal, car, open);
    check(reverseTurn[1].direction == -1 && reverseTurn[1].steer < 0,
          "reverse turn or angle wrapping failed");

    const Pose flipped{0, 0, pi};
    const Path manoeuvre = plan(origin, flipped, car, open);
    verify(manoeuvre, origin, flipped, car, open);
    bool cusp = false;
    for (std::size_t i = 2; i < manoeuvre.size(); ++i)
        cusp = cusp || manoeuvre[i].direction != manoeuvre[i - 1].direction;
    check(cusp, "expected a direction change in the three-point turn");

    const Map obstacle = [](Point p) {
        return p.x > -.55 && p.x < 2.1 && std::abs(p.y) < .85 &&
               !(p.x >= .55 && p.x <= .76 && std::abs(p.y) <= .14);
    };
    const Pose beyond{1.4, 0, 0};
    const Path detour = plan(origin, beyond, car, obstacle);
    verify(detour, origin, beyond, car, obstacle);
    double excursion = 0;
    for (const auto& w : detour) excursion = std::max(excursion, std::abs(w.pose.y));
    check(excursion > .14, "obstacle did not force a detour");

    const Map wall = [](Point p) {
        return p.x > -.4 && p.x < 1.9 && std::abs(p.y) < .7 &&
               (p.x < .56 || p.x > .58);
    };
    check(plan(origin, beyond, car, wall).empty(), "crossed a separating wall");

    // The axle centreline is clear, but the body cannot pass the side post
    // without crossing the unknown edges of this narrow corridor.
    const Map corridor = [](Point p) {
        return p.x > -.12 && p.x < 1.8 && std::abs(p.y) < .097 &&
               !(p.x >= .604 && p.x <= .617 && p.y >= .04);
    };
    check(plan(origin, beyond, car, corridor).empty(), "body clipped a side obstacle");

    const Map nose = [](Point p) { return !(p.x > .21 && p.x < .24 && p.y > .045 && p.y < .07); };
    check(plan(origin, straight, car, nose).empty(), "invalid front overhang accepted");
    const Map unknown = [](Point p) { return p.x < 1.25; };
    check(plan(origin, straight, car, unknown).empty(), "goal extends into unknown space");
    check(plan(origin, origin, car, open).size() == 1, "stationary plan failed");
    check(plan(origin, origin, car, nose).empty(), "stationary collision accepted");
    check(plan(origin, straight, car, Map{}).empty(), "missing map accepted");
    Vehicle invalid = car;
    invalid.wheelbase = 0;
    check(plan(origin, straight, invalid, open).empty(), "invalid wheelbase accepted");
    const Pose bad{std::numeric_limits<double>::quiet_NaN(), 0, 0};
    check(plan(bad, straight, car, open).empty(), "nonfinite pose accepted");
}
} // namespace

int main() {
    try {
        tests();
        std::cout << "Planner tests passed\n";
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "Planner test failed: " << e.what() << '\n';
        return 1;
    }
}
