#include "lidar.hpp"

#include <cmath>
#include <cstdlib>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <utility>
#include <vector>

namespace {
using namespace ap;
using Bytes = std::vector<unsigned char>;

void check(bool ok, const char* expression, int line) {
    if (!ok) {
        std::cerr << "lidar test failed at line " << line << ": " << expression << '\n';
        std::exit(EXIT_FAILURE);
    }
}
#define CHECK(expr) check(static_cast<bool>(expr), #expr, __LINE__)

bool close(double a, double b, double tolerance = 1e-9) {
    return std::abs(a - b) <= tolerance;
}

void node(Bytes& out, bool start, double angle, unsigned distance = 4000, unsigned quality = 15) {
    const unsigned a = static_cast<unsigned>(std::lround(angle * 64));
    out.push_back(static_cast<unsigned char>((quality << 2) | (start ? 1 : 2)));
    out.push_back(static_cast<unsigned char>(((a & 127) << 1) | 1));
    out.push_back(static_cast<unsigned char>(a >> 7));
    out.push_back(static_cast<unsigned char>(distance & 255));
    out.push_back(static_cast<unsigned char>(distance >> 8));
}

void decoder_test() {
    Bytes data{0xa5, 0x5a, 5, 0, 0, 0x40, 0x81};
    node(data, false, 345);
    node(data, true, 0);
    node(data, false, 90, 8000);
    node(data, false, 100, 0);
    node(data, false, 110, 4000, 0);
    node(data, false, 120, 199);
    node(data, false, 130, 48001);
    node(data, false, 180, 200);
    node(data, false, 270, 48000);
    node(data, true, 0, 0);
    node(data, true, 0);
    C1Decoder decoder(Pose{});
    CHECK(decoder.feed(nullptr, 0).empty());
    std::vector<Cloud> scans;
    for (unsigned char b : data) {
        auto part = decoder.feed(&b, 1);
        for (auto& scan : part) scans.push_back(std::move(scan));
    }
    CHECK(scans.size() == 2 && scans[0].size() == 4 && scans[1].empty());
    CHECK(close(scans[0][0].x, 1) && close(scans[0][0].y, 0));
    CHECK(close(scans[0][1].x, 0) && close(scans[0][1].y, -2));
    CHECK(close(scans[0][2].x, -.05) && close(scans[0][3].y, 12));
    CHECK(decoder.stats().discarded_nodes == 1);
    CHECK(decoder.stats().revolutions == 2);
    decoder.reset();
    CHECK(decoder.stats().nodes == 0);
    C1Decoder measured;
    const auto a = measured.feed(data.data(), data.size());
    CHECK(a.size() == 2);
    CHECK(close(a[0][0].x, .18 + std::cos(c1_mount.yaw)));
    CHECK(close(a[0][0].y, .03 + std::sin(c1_mount.yaw)));
    C1Decoder mirrored(Pose{}, true);
    const auto b = mirrored.feed(data.data(), data.size());
    CHECK(close(b[0][1].y, 2));
    bool threw = false;
    try { decoder.feed(nullptr, 1); } catch (const std::invalid_argument&) { threw = true; }
    CHECK(threw);
}

void malformed_test() {
    Bytes data{0, 0, 0, 0};
    node(data, true, 357);
    node(data, false, 0);
    data.insert(data.end(), {0, 0, 0, 0, 0});
    node(data, false, 90);
    node(data, false, 180);
    node(data, true, 357);
    C1Decoder d;
    auto scans = d.feed(data.data(), data.size());
    CHECK(scans.size() == 1 && scans[0].size() == 4);
    CHECK(d.stats().resync_bytes == 9);
    d.reset();
    data.clear();
    node(data, true, 357);
    for (int i = 0; i < 120; ++i) node(data, false, 3.0 * i, 0);
    node(data, false, 0);
    node(data, true, 357);
    scans = d.feed(data.data(), data.size());
    CHECK(scans.size() == 2 && scans[0].size() == 1 && scans[1].size() == 1);
    CHECK(d.stats().wrap_splits == 1);
    d.reset();
    data.clear();
    node(data, true, 0);
    for (int i = 0; i < 4096; ++i) node(data, false, 1, 0);
    node(data, false, 2);
    node(data, true, 0);
    node(data, true, 0);
    scans = d.feed(data.data(), data.size());
    CHECK(d.stats().dropped_revolutions == 1);
    CHECK(scans.size() == 1 && scans[0].size() == 1);
}

void map_test() {
    Localizer map;
    CHECK(!map.free({0, 0}));
    map.set_reference({{1.18, .03}, {2.18, .03}, {.18, 1.03}}, {});
    CHECK(map.free({.18, .03}) && map.free({.68, .03}));
    CHECK(map.free({.18, .53}));
    CHECK(map.occupied({1.18, .03}) && !map.free({1.18, .03}));
    CHECK(!map.free({1.68, .03}));
    CHECK(!map.free({.55, .55}) && !map.free({100, 100}));
    const double nan = std::numeric_limits<double>::quiet_NaN();
    CHECK(!map.free({nan, 0}));
    Localizer diagonal(Pose{}, -1);
    diagonal.set_reference({{1, 1}, {nan, 1}, {30, 0}}, {});
    CHECK(diagonal.free({.5, .5}));
    CHECK(!diagonal.free({.02, 0}));
    diagonal.set_reference({{1, 0}}, {2, -1, pi / 2});
    CHECK(diagonal.free({2, -.5}) && diagonal.occupied({2, 0}));
    diagonal.set_reference({}, {});
    CHECK(!diagonal.free({2, -.5}) && !diagonal.occupied({2, 0}));
}

Cloud room(Pose pose, bool noisy) {
    const double c = std::cos(pose.yaw), s = std::sin(pose.yaw);
    const double x = pose.x + c * c1_mount.x - s * c1_mount.y;
    const double y = pose.y + s * c1_mount.x + c * c1_mount.y;
    Cloud out;
    for (int i = 0; i < 510; ++i) {
        if (noisy && i % 10 == 0) continue;
        const double a = 2 * pi * i / 510 + c1_mount.yaw;
        const double dx = std::cos(a + pose.yaw), dy = std::sin(a + pose.yaw);
        const double tx = dx == 0 ? 100 : ((dx > 0 ? 2.1 : -1.4) - x) / dx;
        const double ty = dy == 0 ? 100 : ((dy > 0 ? 1.6 : -1.25) - y) / dy;
        double r = tx < ty ? tx : ty;
        if (noisy) {
            r += .009 * std::sin(31.73 * i);
            if (i % 9 == 0) r = 3.8;
        }
        out.push_back({c1_mount.x + r * std::cos(a), c1_mount.y + r * std::sin(a)});
    }
    return out;
}

void tracking_test() {
    const Pose initial{.34, -.19, pi - .04};
    const Pose truth{.41, -.24, -pi + .04};
    Localizer map;
    const Cloud reference = room(initial, false);
    const Cloud scan = room(truth, true);
    CHECK(!map.match(scan, initial));
    map.set_reference(reference, initial);
    const auto result = map.match(scan, initial);
    CHECK(result.has_value());
    CHECK(std::hypot(result->x - truth.x, result->y - truth.y) < .012);
    CHECK(std::abs(wrap(result->yaw - truth.yaw)) < .008);
    CHECK(!map.match({}, truth));
    CHECK(!map.match(scan, {30, 30, 0}));
    CHECK(!map.match(scan, {0, 0, std::numeric_limits<double>::infinity()}));
    CHECK(!map.match(Cloud(100, reference[0]), initial));

    Cloud corridor, circle;
    for (int i = -60; i <= 60; ++i) {
        corridor.push_back({.025 * i, 1});
        corridor.push_back({.025 * i, -1});
    }
    for (int i = 0; i < 360; ++i) {
        const double a = i * pi / 180;
        circle.push_back({1.5 * std::cos(a), 1.5 * std::sin(a)});
    }
    map.set_reference(corridor, {});
    CHECK(!map.match(corridor, {}));
    map.set_reference(circle, {});
    CHECK(!map.match(circle, {}));
    map.set_reference({}, {});
    CHECK(!map.match(reference, initial));
}
} // namespace

int main() {
    decoder_test();
    malformed_test();
    map_test();
    tracking_test();
    std::cout << "lidar tests passed\n";
    return EXIT_SUCCESS;
}
