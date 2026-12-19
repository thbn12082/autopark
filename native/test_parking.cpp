#include "parking.hpp"
#include <algorithm>
#include <string>
#include <cstdlib>
#include <iostream>
#include <stdexcept>

namespace {
using namespace ap;
void check(bool ok, int line) {
    if (!ok) throw std::runtime_error("parking check failed at line " + std::to_string(line));
}
#define CHECK(expr) check(bool(expr), __LINE__)

// Generate the actual 5-byte standard packet stream at a known rear-axle x.
Cloud room(double x) {
    std::vector<unsigned char> packets;
    for (int i=0; i<=720; ++i) {
        const int q = (i%720)*32;
        const double a = c1_mount.yaw - q*pi/(180.*64.);
        const double dx = std::cos(a), dy = std::sin(a);
        const double tx = ((dx > 0 ? 1.5 : -1.2) - x - c1_mount.x) / dx;
        const double ty = ((dy > 0 ? 1.1 : -1.) - c1_mount.y) / dy;
        const int d = int(std::lround(std::min(tx, ty)*4000));
        for (int b : {q ? 62 : 61, (q<<1)|1, q>>7, d, d>>8})
            packets.push_back(static_cast<unsigned char>(b));
    }
    C1Decoder decoder;
    auto scans = decoder.feed(packets.data(), packets.size());
    CHECK(scans.size() == 1 && scans[0].size() == 720);
    return std::move(scans[0]);
}

void input(Parking& car, int i, const Cloud& scan, bool neutral = true) {
    for (int k=0; k<5; ++k) {
        const std::uint32_t n = i*5+k+1;
        CHECK(car.telemetry({n,42,n*20,n*.02,0,0,0,0,neutral,false}));
    }
    CHECK(car.observe(scan, {unsigned(i+1), (i+1)*.1, true}));
}

void ready(Parking& session, const Cloud& origin, int sign) {
    session.reference(origin, {});
    CHECK(!session.prepare({.5,0,0}));
    for (int i=0; i<5; ++i) input(session,i,origin);
    CHECK(session.speed() == 0.);
    CHECK(session.prepare({.5*sign,0,0}));
    CHECK(session.path().size() >= 26);
    CHECK(session.pulse(.501,.48));
}

void tests() {
    const auto origin = room(0);
    for (int sign : {1,-1}) {
        Parking session(42);
        ready(session,origin,sign);
        auto first = session.start(.502);
        CHECK(first.ttl > 0 && first.command.throttle*sign > 0);
        for (int i=5; i<12; ++i) {
            const double now = (i+1)*.1+.002;
            input(session,i,room((i-4)*.010*sign),false);
            CHECK(session.pulse(now,now-.01));
            auto next = session.step(now);
            CHECK(next.ttl > 0 && next.command.throttle*sign >= 0);
        }
        CHECK(std::abs(session.pose().x - .070*sign) < .002);
        CHECK(std::abs(*session.speed() - .10*sign) < .01);
        CHECK(session.ttl(1.40) == 0);
        CHECK(session.step(1.41).command.stopped);
        CHECK(!session.pulse(1.42,1.41));
    }
    Parking blocked(42);
    ready(blocked,origin,1);
    CHECK(blocked.start(.502).ttl > 0);
    auto obstacle = origin;
    obstacle.push_back({.30,0});
    input(blocked,5,obstacle);
    const auto denied = blocked.step(.602);
    CHECK(denied.ttl == 0 && denied.command.throttle == 0 && denied.command.stopped);
    Parking replay(42);
    ready(replay,origin,1);
    CHECK(replay.start(.502).ttl > 0);
    CHECK(replay.step(.53).ttl == 0);
    Parking reboot(42);
    ready(reboot,origin,1);
    CHECK(!reboot.telemetry({26,43,520,.52,0,0,0,0,true,false}));
    CHECK(reboot.start(.53).ttl == 0);
    for (int sign : {1,-1}) {
        Parking complete(42);
        ready(complete,origin,sign);
        auto out = complete.start(.502);
        for (int i=5; i<=65 && !out.command.done; ++i) {
            const double now = (i+1)*.1+.002;
            const double x = std::min((i-4)*.01,.48);
            input(complete,i,room(sign*x),out.command.throttle==0);
            CHECK(complete.pulse(now,now-.01));
            out = complete.step(now);
            CHECK(!out.command.stopped);
        }
        CHECK(out.command.done && out.command.throttle == 0 && out.ttl == 0);
    }
}
} // namespace

int main() {
    try {
        tests();
        std::cout << "C1 to guarded control passed\n";
        return 0;
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
