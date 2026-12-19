#include "guard.hpp"

#include <cmath>
#include <cstdlib>
#include <iostream>
#include <limits>
#include <stdexcept>

namespace {
using namespace ap;
using S = Supervisor;
const double bad = std::numeric_limits<double>::quiet_NaN();
const double inf = std::numeric_limits<double>::infinity();

void check(bool ok, const char* expression, int line) {
    if (!ok) {
        std::cerr << "FAIL line " << line << "  " << expression << '\n';
        std::exit(EXIT_FAILURE);
    }
}
#define CHECK(expr) check(static_cast<bool>(expr), #expr, __LINE__)

template<class F> void invalid(F fn) {
    try { fn(); }
    catch (const std::invalid_argument&) { return; }
    CHECK(false);
}

void kernel_tests() {
    const double x[] = {.8, .2, -.4}, y[] = {0, 0, 0};
    CHECK(first_hit(x,y,3,1,1,{0},-.01,.01,.01,10) == 0);
    CHECK(first_hit(x,y,3,-1,1,{0},-.01,.01,.01,10) == 2);
    CHECK(first_hit(x,y,3,1,.1,{0},-.01,.01,.01,10) == -1);
    CHECK(first_hit(nullptr,nullptr,0,1,1,{0},0,1,1,1) == -1);
    CHECK(first_hit(x,y,3,1,1,{},0,1,1,1) == -1);
    const double a[] = {1}, b[] = {1};
    CHECK(first_hit(a,b,1,1,pi/2,{1},-.001,.001,.001,8) == 0);
    CHECK(first_hit(a,b,1,1,1,{1e-12},0,0,1,1) == 0);
    CHECK(first_hit(a,b,1,1,0,{0},1,1,1,1) == 0);
    invalid([&]{ first_hit(x,y,3,1,1,{0},0,1,1,0); });
    invalid([&]{ first_hit(x,y,3,1,1,{0},0,1,1,100001); });
    invalid([&]{ first_hit(x,y,3,1,bad,{0},0,1,1,1); });
    invalid([&]{ first_hit(nullptr,y,1,1,1,{0},0,1,1,1); });
    invalid([&]{ first_hit(x,y,3,1,1,{inf},0,1,1,1); });
    invalid([&]{ first_hit(&bad,y,1,1,1,{0},0,1,1,1); });
}

void corridor_tests() {
    Vehicle car;
    const Cloud front{{1,.03}}, back{{-1,.03}}, both{{1,.03},{-1,.03}};
    auto clear = [&](const Cloud& p, double v, double target,
                     double remaining = 1., double actual = 0., double steer = 0.) {
        return corridor_clear(p,car,v,actual,target,steer,remaining,.1,1.);
    };
    CHECK(clear({},0,0));
    CHECK(!clear({},0,.2));
    CHECK(clear(front,0,.2));
    CHECK(clear(back,0,-.2));
    CHECK(!clear(front,0,-.2));
    CHECK(!clear(back,0,.2));
    CHECK(!clear({{.18,.03}},0,.2));
    CHECK(!clear({{1,.4}},0,.2));
    CHECK(clear({{1,.2}},0,.2));
    CHECK(clear({{.22,.03},{.1,.08}},0,.2));
    CHECK(!clear({{1,.03},{.1,.089}},0,.2));
    CHECK(clear({{1,.03},{.1,.091}},0,.2));
    CHECK(!clear({{1,.03},{.30,0}},0,.2,0));
    CHECK(clear({{1,.03},{.32,0}},0,.2,0));
    CHECK(!clear({{1,.03},{.40,0}},0,.2));
    CHECK(clear({{1,.03},{.42,0}},0,.2));
    CHECK(!clear({{-1,.03},{-.115,0}},0,-.2,0));
    CHECK(clear({{-1,.03},{-.12,0}},0,-.2,0));
    CHECK(!clear({{-1,.03},{-.20,0}},0,-.2));
    CHECK(!clear(front,-.2,.2));
    CHECK(!clear(back,.2,-.2));
    CHECK(clear(both,-.2,.2));
    CHECK(!clear({{1,.03},{-1,.03},{-.1,0}},-.2,.2));
    CHECK(!clear({{1,.03},{.30,0}},.2,0,0));
    CHECK(!clear({{-1,.03},{-.1,0}},-.2,0,0));
    CHECK(!clear({{1,.03},{.34,0}},.3,.05,0));
    CHECK(!clear({{1,.03},{.32,.13}},0,.2,1,.4,0));
    CHECK(!clear({{1,.03},{.32,.13}},0,.2,1,0,.4));
    CHECK(!clear({{-1,.03},{-.145,.10}},0,-.2,1,.4,.4));
    CHECK(!clear({{1,.03},{.41,0}},0,.2,1,-.45,.45));
    CHECK(clear({{1,.03},{.32,.13}},0,.2));
    CHECK(corridor_clear({{1,.5}},car,0,0,.2,0,1,.1,1,{0,.5,1}));
    CHECK(!clear({{bad,0}},0,0));
    CHECK(!clear({{1,.03},{0,inf}},0,.2));
    CHECK(!clear(front,bad,0));
    CHECK(!clear(front,0,inf));
    CHECK(!clear(front,0,0,bad));
    CHECK(!clear(front,0,0,1,bad));
    CHECK(!clear(front,0,0,1,0,inf));
    CHECK(!corridor_clear(front,car,0,0,.2,0,1,-1,1));
    CHECK(!corridor_clear(front,car,0,0,.2,0,1,.1,0));
    CHECK(!corridor_clear(front,car,0,0,.2,0,1,.1,bad));
    CHECK(!corridor_clear(front,car,0,0,.2,0,1,.1,1,{0,0,inf}));
    CHECK(!clear(front,0,1000));
    car.wheelbase = 0;
    CHECK(!clear(front,0,.2));
    car = Vehicle{};
    car.width = bad;
    CHECK(!clear(front,0,0));
}

S::Input sample(double at, S::Id seq = 1) {
    return {{seq,at,true},{seq,at,true},42,true,false,false,false};
}

void supervisor_tests() {
    invalid([]{ S s(0,1,1,1); });
    invalid([]{ S s(42,0,1,1); });
    invalid([]{ S s(42,1,bad,1); });
    invalid([]{ S s(42,1,1,inf); });
    {
        S s(42,.25,.25,.125);
        CHECK(s.ttl(0) == 0);
        CHECK(s.pulse(0,0));
        CHECK(s.command(0,sample(0)) == 0);
        CHECK(s.start(0,sample(0)) == .125);
        CHECK(s.command(.0625,sample(.0625,2)) == .125);
        CHECK(s.ttl(.125) == .0625);
        CHECK(s.ttl(.1875) == 0);
        CHECK(s.state() == S::State::stopped);
        CHECK(!s.pulse(.2,.2));
        CHECK(s.start(.2,sample(.2,3)) == 0);
    }
    {
        S s(42,1,1,1);
        CHECK(s.start(0,sample(0)) == 0);
        CHECK(!s.pulse(.01,.01));
    }
    {
        S s(42,1,1,1);
        CHECK(s.pulse(.125,0));
        CHECK(s.start(.125,sample(.125)) == .125);
        CHECK(s.pulse(.1875,.1875));
        CHECK(s.ttl(.1875) == .0625);
        CHECK(s.command(.1875,sample(.1875,2)) == .25);
        CHECK(!s.pulse(.4375,.4375));
        CHECK(s.ttl(.4375) == 0);
    }
    {
        S s(42,.125,.25,1);
        CHECK(s.pulse(.0625,0));
        CHECK(s.start(.0625,sample(0)) == .0625);
        CHECK(s.command(.125,sample(.125,2)) == 0);
    }
    {
        S s(42,.25,.125,1);
        CHECK(s.pulse(.0625,0));
        CHECK(s.start(.0625,sample(0)) == .0625);
        CHECK(s.ttl(.125) == 0);
    }
    for (int i = 0; i < 15; ++i) {
        S s(42,.125,.125,.125);
        CHECK(s.pulse(1,1));
        CHECK(s.start(1,sample(1,5)) > 0);
        auto in = sample(1.0625,6);
        switch (i) {
        case 0: in.c1.sequence = 5; break;
        case 1: in.telemetry.sequence = 4; break;
        case 2: in.c1.at = 1; break;
        case 3: in.telemetry.at = .99; break;
        case 4: in.c1.valid = false; break;
        case 5: in.telemetry.valid = false; break;
        case 6: in.c1.at = 2; break;
        case 7: in.telemetry.at = bad; break;
        case 8: in.boot = 43; break;
        case 9: in.fault = true; break;
        case 10: in.clear = false; break;
        case 11: in.stop = true; break;
        case 12: in.disarm = true; break;
        case 13: in.telemetry.sequence = 5; break;
        case 14: in.c1.sequence = 4; break;
        }
        CHECK(s.command(1.0625,in) == 0);
        CHECK(s.ttl(1.0625) == 0);
        CHECK(!s.pulse(1.07,1.07));
        CHECK(s.command(1.08,sample(1.08,7)) == 0);
        CHECK(s.start(1.09,sample(1.09,8)) == 0);
    }
    for (int i = 0; i < 2; ++i) {
        S s(42,.125,.125,1);
        CHECK(s.pulse(1,1));
        auto in = sample(1);
        (i ? in.c1 : in.telemetry).at = .75;
        CHECK(s.start(1,in) == 0);
    }
    for (int i = 0; i < 7; ++i) {
        S s(42,1,1,1);
        CHECK(s.pulse(1,1));
        CHECK(s.start(1,sample(1)) > 0);
        switch (i) {
        case 0: s.stop(); break;
        case 1: s.disarm(); break;
        case 2: CHECK(s.ttl(.9) == 0); break;
        case 3: CHECK(s.ttl(bad) == 0); break;
        case 4: CHECK(!s.pulse(1.1,1)); break;
        case 5: CHECK(!s.pulse(1.1,1.2)); break;
        case 6: CHECK(s.start(1.1,sample(1.1,2)) == 0); break;
        }
        CHECK(s.ttl(1.1) == 0);
        CHECK(s.state() == (i == 1 ? S::State::disarmed : S::State::stopped));
        CHECK(s.start(1.125,sample(1.125,3)) == 0);
    }
    S late(42,1,1,1);
    CHECK(!late.pulse(.20,0));
    S skew(42,1,1,1);
    CHECK(!skew.pulse(0,bad));
}
} // namespace

int main() {
    kernel_tests();
    corridor_tests();
    supervisor_tests();
    std::cout << "guard tests passed\n";
    return EXIT_SUCCESS;
}
