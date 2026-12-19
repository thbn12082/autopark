#include "fusion.hpp"
#include <cmath>
#include <cstdlib>
#include <iostream>
#include <limits>
#include <stdexcept>

namespace {
using namespace ap;
#define CHECK(expr) do { if (!(expr)) { std::cerr << "Failed at line " << __LINE__ << ": " #expr << '\n'; std::exit(1); } } while (false)
bool near(double a, double b) { return std::abs(a-b) < 1e-10; }
void expect(std::optional<double> v, double wanted) { CHECK(v && near(*v,wanted)); }
template<class F> void rejects(F f) {
    try { f(); } catch (const std::invalid_argument&) { return; }
    CHECK(false);
}
const double bad = std::numeric_limits<double>::quiet_NaN();

void lidar_tests() {
    LidarMotion m;
    for (int i = 0; i < 4; ++i) CHECK(!m.update({},i*.1));
    expect(m.update({},.4),0.);
    CHECK(m.stationary());
    expect(m.update({},.400001),0.);
    rejects([&]{ m.update({.001,0.,0.},.4); });
    rejects([&]{ m.update({},.3); });
    rejects([&]{ m.update({bad,0.,0.},.5); });
    rejects([&]{ m.update({},bad); });
    rejects([&]{ m.update({.1,0.,0.},.5); });
    rejects([&]{ m.update({0.,0.,.3},.5); });
    CHECK(m.stationary());
    CHECK(!m.update({},.7));
    CHECK(!m.stationary());
    rejects([]{ LidarConfig c; c.max_gap = 0.; LidarMotion invalid(c); });
    for (double v : {-.12,.12}) {
        m.reset();
        for (int i = 0; i < 20; ++i) {
            const double t = i*.10035;
            const auto s = m.update({0.,v*t,pi/2.},t);
            if (i < 2) CHECK(!s);
            else expect(s,v);
        }
    }
    m.reset();
    m.update({},0.);
    m.update({.003,0.,0.},.1);
    m.update({.016,0.,0.},.2);
    expect(m.update({.029,0.,0.},.3),.13);
    m.reset();
    for (int i = 0; i <= 4; ++i)
        m.update({0.,0.,i%2 ? -pi+.005 : pi-.005},.1*i);
    CHECK(m.stationary());
    const double h = .1, ds = .02*std::sin(h)/h;
    const double dx = ds*std::cos(h), dy = ds*std::sin(h);
    CHECK(near(slope(.2,dx,dy,0.,.2,.2),.1));
    CHECK(near(slope(.2,dx,dy,0.,.2,bad),ds/.2));
    rejects([]{ slope(0.,0.,0.,0.,0.); });
}
void gyro_tests() {
    GyroMotion g;
    g.add(1.,0xfffffff0u,0.);
    g.add(1.032,16u,1.);
    g.add(1.032,16u,2.);
    expect(g.angle(1.,1.032),.016);
    expect(g.angle(1.008,1.024),.008);
    expect(g.angle(1.032,1.052),.02);
    CHECK(!g.angle(.99,1.02));
    CHECK(!g.angle(1.,1.08));
    CHECK(!g.angle(1.,1.));
    g.add(1.2,184u,1.);
    CHECK(!g.angle(1.03,1.2));
    g.reset();
    g.add(0.,1.);
    g.add(.05,1.);
    g.add(.1,1.);
    const auto turns = g.turns(0.,.1);
    CHECK(turns && turns->size() == 2);
    const auto p = advance_with_gyro({},-.2,*turns);
    CHECK(near(p.x,-.2*std::sin(.1)) && near(p.y,-.2*(1.-std::cos(.1))));
    CHECK(near(p.yaw,.1));
    g.add(.12,bad);
    CHECK(!g.angle(0.,.1));
    C1Sample a{0.,{},.15}, b{.1,{.004,0.,0.},.1};
    CHECK(near(decel_speed(a,b,.1,.05),.05));
    CHECK(near(decel_speed(a,b,.1,.3),.1));
}
void acceleration_tests() {
    rejects([]{ LongitudinalMotion invalid('z'); });
    LongitudinalMotion m;
    for (unsigned ms = 0; ms <= 400; ms += 20) m.add(ms*.001,ms,-.05,true);
    expect(m.bias(),.05);
    expect(m.noise(),.025);
    for (unsigned ms = 420; ms <= 860; ms += 20) {
        m.add(ms*.001,ms,-.45);
        if (ms == 500) m.observe(.5,.04,{});
        if (ms == 600) m.observe(.6,.04,{.004,0.,0.});
        if (ms == 700) m.observe(.7,.08,{.012,0.,0.});
        if (ms == 800) m.observe(.8,.12,{.024,0.,0.});
    }
    CHECK(m.votes() == 2);
    expect(m.predict(.8,.12,.86),.132);
    CHECK(!m.predict(.8,.11,.86));
    CHECK(!m.predict(.8,.12,.91));
    m.observe(.8,.12,{.025,0.,0.});
    CHECK(m.votes() == 0);
    m.add(.88,880u,bad);
    CHECK(!m.predict(.8,.12,.88));
    m.reset();
    CHECK(!m.bias());
}
void fusion_tests() {
    Fusion f;
    for (int i = 0; i <= 15; ++i) {
        f.imu(i*.02,0.,0.,0.);
        if (i%5 == 0) {
            const double x = i == 15 ? .031 : i*.002;
            const auto v = f.update({x,0.,0.},i*.02);
            if (i == 10) expect(v,.1);
        }
    }
    const auto p = f.estimate();
    CHECK(p.x < .031 && p.x > .029 && near(p.y,0.));
    f.update({.031,0.,0.},.3);
    CHECK(f.estimate().x == p.x);
    rejects([&]{ f.update({bad,0.,0.},.4); });
    CHECK(f.estimate().x == p.x);
    f.update({.041,0.,0.},.4);
    CHECK(near(f.estimate().x,.041));
    f.reset();
    CHECK(!f.stationary() && !f.predict_speed(1.));
    CHECK(!f.update({},0.));
    for (int i = 1; i <= 5; ++i) f.update({},i*.1);
    CHECK(f.stationary());
    C1GyroEkf filter;
    GyroDelta zero = [](double,double) { return 0.; };
    filter.update({},0.,.1,zero);
    filter.update({.01,0.,0.},.1,.1,zero);
    CHECK(filter.corrected());
    filter.update({.04,0.,0.},.2,.1,zero);
    CHECK(!filter.corrected());
    filter.update({.05,0.,0.},.3,-.1,zero);
    CHECK(!filter.corrected());
    rejects([]{ ekf({},{},0.,0.,0.,0.,0.,0.); });
}
} // namespace

int main() {
    lidar_tests();
    gyro_tests();
    acceleration_tests();
    fusion_tests();
    std::cout << "Fusion tests passed\n";
    return 0;
}
