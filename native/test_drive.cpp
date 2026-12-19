#include "drive.hpp"
#include <cmath>
#include <cstdlib>
#include <iostream>
#include <limits>

namespace {
using namespace ap;

void check(bool condition, int line) {
    if (!condition) {
        std::cerr << "Drive check failed at line " << line << '\n';
        std::exit(EXIT_FAILURE);
    }
}
#define CHECK(condition) check((condition), __LINE__)

Path straight(int direction = 1, int count = 25) {
    Path p{{{0.,0.,0.}, 0., 1}};
    for (int i = 1; i <= count; ++i)
        p.push_back({{direction*.02*i,0.,0.}, 0., direction});
    return p;
}

void nominal() {
    auto tail = straight();
    tail.push_back({{.50004,0.,.00003},.15,1});
    Drive exact;
    exact.set_path(tail);
    const auto stop = exact.tick({.48,0.,0.},.10,0.,1.,1.);
    CHECK(!stop.stopped && stop.throttle == 0 && std::abs(stop.steer) < 1e-9);
    for (int d : {1,-1}) {
        Drive drive;
        drive.set_path(straight(d));
        auto c = drive.tick({}, 0., 0., 0., 0.);
        CHECK(!c.stopped && !c.done);
        CHECK(std::abs(c.throttle - d*.90) < 1e-9);
        CHECK(std::abs(c.target_speed-d*.12) < 1e-9);
        CHECK(std::abs(c.remaining-.5) < 1e-9);
        c = drive.tick({}, 0., 0., .02, 0.);
        CHECK(std::abs(c.throttle) <= .90);
        c = drive.tick({d*.013,0.,0.}, d*.10, 0., .1, .1);
        CHECK(std::abs(c.remaining-.487) < 1e-9);
        CHECK(d*c.throttle > 0. && std::abs(c.throttle) <= .80);
        CHECK(c.throttle*10. == std::round(c.throttle*10.));
        CHECK(c.steer == 0.);
        c = drive.tick({d*.027,0.,0.},d*.14,0.,.2,.2);
        CHECK(!c.stopped && !c.done && c.throttle == d*.50);
        drive.set_path(straight(d));
        CHECK(drive.tick({},0.,0.,0.,0.).throttle == d*.90);
        for (int k=1; k<=4; ++k) {
            c = drive.tick({d*k*.004,0.,0.},d*.04,0.,.1*k,.1*k);
            CHECK(!c.stopped && d*c.throttle > 0. && d*c.throttle <= .80);
        }
        CHECK(c.throttle == d*.80);
    }
    Drive drive;
    drive.set_path(straight(1, 6));
    CHECK(drive.tick({}, 0., 0., 0., 0.).throttle <= .60);
    auto c = drive.tick({.07,0.,0.}, .12, 0., .1, .1);
    CHECK(!c.done && !c.stopped && c.throttle == 0.);
    CHECK(drive.tick({.08,0.,0.}, .08, 0., .2, .2).throttle == 0.);
}

void steering() {
    for (int d : {1,-1}) for (double angle : {.18,-.18}) {
        const double radius = .21/std::tan(angle);
        auto point = [=](double s) {
            const double a = d*s/radius;
            return Pose{radius*std::sin(a), radius*(1.-std::cos(a)), a};
        };
        Path p{{point(0.),0.,1}};
        for (int i=1; i<=30; ++i) p.push_back({point(.02*i), angle, d});
        Drive drive;
        drive.set_path(p);
        double previous = 0.;
        for (int i=0; i<=20; ++i) {
            const double t = .02*i;
            auto c = drive.tick(point(.002*i), d*.10, previous, t, t);
            CHECK(!c.stopped && c.steer*angle > 0.);
            CHECK(std::abs(c.steer-previous) <= pi*.01 + 1e-9);
            CHECK(std::abs(c.steer) <= .45);
            previous = c.steer;
        }
        const double gain = d > 0 ? (angle > 0 ? .49 : .65)
                                  : (angle > 0 ? .63 : .95);
        CHECK(std::abs(previous-std::atan(std::tan(angle)/gain)) < .001);
    }
    Drive drive;
    drive.set_path(straight());
    CHECK(drive.tick({0.,.015,0.}, 0., 0., 0., 0.).steer < 0.);
}

void faults() {
    Drive drive;
    const auto p = straight();
    CHECK(drive.tick({},0.,0.,0.,0.).stopped);
    for (int i=0; i<8; ++i) {
        drive.set_path(p);
        CHECK(!drive.tick({},0.,0.,1.,1.).stopped);
        const double nan = std::numeric_limits<double>::quiet_NaN();
        Command c;
        switch (i) {
        case 0: c=drive.tick({},.241,0.,1.02,1.02); break;
        case 1: c=drive.tick({},-.02,0.,1.02,1.02); break;
        case 2: c=drive.tick({},0.,0.,1.2,1.2); break;
        case 3: c=drive.tick({},0.,0.,1.02,1.03); break;
        case 4: c=drive.tick({nan,0.,0.},0.,0.,1.02,1.02); break;
        case 5: c=drive.tick({},0.,nan,1.02,1.02); break;
        case 6: c=drive.tick({},0.,0.,.99,.99); break;
        default: c=drive.tick({.54,0.,0.},.1,0.,1.02,1.02);
        }
        CHECK(c.stopped && !c.done && c.throttle == 0.);
        CHECK(drive.tick({},0.,0.,1.3,1.3).stopped);
    }
    drive.set_path(p);
    CHECK(drive.tick({},0.,0.,1.,.74).stopped);
    drive.set_path(p);
    for (int i=0; i<10; ++i)
        CHECK(!drive.tick({},0.,0.,i*.1,i*.1).stopped);
    CHECK(drive.tick({},0.,0.,1.,1.).stopped);
    auto invalid = p;
    invalid[2].direction = 0;
    drive.set_path(invalid);
    CHECK(drive.tick({},0.,0.,0.,0.).stopped);
    drive.set_path({});
    CHECK(drive.tick({},0.,0.,0.,0.).stopped);
    drive.set_path(p);
    drive.reset();
    CHECK(drive.tick({},0.,0.,0.,0.).stopped);
}

void cusp_and_end() {
    for (int d : {1,-1}) {
        // The first measured advance ends inside the braking band.
        // A delayed neutral ACK must not cause a gear change or a new start.
        Path short_leg{{{},0.,d},{{d*.0175,0.,0.},0.,d},{{d*.035,0.,0.},0.,d}};
        for (int i=1; i<=10; ++i)
            short_leg.push_back({{d*(.035-.02*i),0.,0.},0.,-d});
        Drive car;
        car.set_path(short_leg);
        auto tick = [&](double x, double v, double t, bool ready) {
            const auto c = car.tick({d*x,0.,0.},d*v,0.,t,t,ready);
            CHECK(!c.stopped && !c.done);
            return c.throttle;
        };
        CHECK(tick(0,0,0,true)*d > 0.);
        CHECK(tick(.012,.12,.1,false) == 0.);
        for (int i=2; i<=5; ++i) CHECK(tick(.019,0,i*.1,false) == 0.);
        CHECK(tick(.019,0,.6,true) == 0.);
        CHECK(tick(.019,0,.7,true)*d < 0.);
    }
    Path p = straight(1,10);
    for (int i=1; i<=10; ++i) p.push_back({{.2-.02*i,0.,0.},0.,-1});
    Drive drive;
    drive.set_path(p);
    auto tick = [&](double x, double v, double t, double stamp) {
        auto c = drive.tick({x,0.,0.}, v, 0., t, stamp);
        CHECK(!c.stopped);
        return c;
    };
    for (int i=0; i<=18; ++i) {
        auto c = tick(.01*i, i ? .1 : 0., .1*i, .1*i);
        CHECK(c.throttle >= 0. && !c.done);
        if (i == 18) CHECK(c.throttle == 0.);
    }
    CHECK(tick(.19,.05,1.9,1.9).throttle == 0.);
    CHECK(tick(.19,0.,2.,2.).throttle == 0.);
    CHECK(tick(.19,0.,2.1,2.).throttle == 0.);
    CHECK(tick(.19,0.,2.2,2.).throttle == 0.);
    CHECK(tick(.191,.03,2.22,2.22).throttle == 0.);
    for (int i=23; i<=25; ++i)
        CHECK(tick(.191,0.,.1*i,.1*i).throttle == 0.);
    auto reverse = tick(.191,0.,2.6,2.6);
    CHECK(reverse.throttle < 0. && reverse.target_speed < 0.);
    for (int i=1; i<=17; ++i) {
        const double t = 2.6+.1*i;
        auto c = tick(.191-.01*i,-.1,t,t);
        CHECK(c.throttle <= 0. && !c.done);
        if (i == 17) CHECK(c.throttle == 0.);
    }
    Command c;
    for (int i=44; i<=47; ++i) {
        c = tick(.018,0.,.1*i,.1*i);
        CHECK(c.throttle == 0.);
    }
    CHECK(c.done && !c.stopped && c.target_speed == 0.);
    CHECK(tick(.018,0.,4.8,4.8).done);
    drive.set_path(straight());
    CHECK(drive.tick({},0.,0.,0.,0.).throttle > 0.);
}
} // namespace

int main() {
    nominal();
    steering();
    faults();
    cusp_and_end();
    std::cout << "Drive checks passed\n";
    return EXIT_SUCCESS;
}
