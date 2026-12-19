#include "c1grid.hpp"
#include <iostream>
#include <limits>
#include <stdexcept>

using namespace ap::grid;

#define CHECK(expr) do { if (!(expr)) throw std::runtime_error(#expr); } while (false)

template<class F>
void rejects(F fn) {
    try { fn(); }
    catch (const std::invalid_argument&) { return; }
    throw std::runtime_error("Expected invalid_argument");
}

void test_refine() {
    const double field[]{0, 2, 4, 6}, points[]{1, 1, 5, 6};
    const Matrix<double> f{field, 2, 2};
    const Index b = sizeof(double);
    const Matrix<double> p{points + 3, 2, 2, -2*b, -b};
    double v[8]{};
    Byte mask[2]{};
    refine_samples(f, p, 1, 0, 0, 0, 0, 0, 1, 9, 4, 2, v, mask);
    CHECK(!mask[0] && mask[1]);
    CHECK(v[0] == 9 && v[1] == 3 && v[2] == 0 && v[3] == 2);
    CHECK(v[4] == 0 && v[5] == 4 && v[6] == 4 && v[7] == 2.25);
    rejects([&] { refine_samples(f, p, 1, 0, 0, 0, 0, 0, 1, 9, 4, 0, v, mask); });
}

void test_trace() {
    std::int32_t p[4]{}, cross[4]{};
    const Counters passes{p, 2, 2}, crossings{cross, 2, 2};
    const std::int64_t n[]{2, -1};
    const double directions[]{1, 1};
    const Rays rays{{n, 2}, {directions, 2}, {directions, 2}};
    trace(passes, &crossings, rays, .8, .7, 0, 0, 1);
    CHECK(p[0] == 1 && p[3] == 1 && p[1] == 0 && p[2] == 0);
    CHECK(cross[1] == 1 && cross[2] == 0);
    trace(passes, &crossings, rays, .7, .8, 0, 0, 1);
    trace(passes, &crossings, rays, .8, .8, 0, 0, 1);
    CHECK(cross[1] == 1 && cross[2] == 1);
    trace(passes, nullptr, rays, .1, .1, 0, 0, 1);
    CHECK(p[0] == 4 && p[3] == 3);
    rejects([&] { trace(passes, nullptr, rays, 0, 0, 0, 0, 0); });
}

void test_jacobian() {
    const double x[]{2, 0, 4}, y[]{1, 1, 1}, d[]{.25, 1, .5};
    const double gx[]{2, 2, 2}, gy[]{3, 3, 3};
    double j[9], r[3], w[3];
    const Index used = jacobian({x + 2, 3, -Index(sizeof(double))}, {y, 3}, {d, 3},
        {gx, 3}, {gy, 3}, 1, 0, 1, .5, j, r, w);
    CHECK(used == 2 && r[0] == .25 && r[1] == .5);
    CHECK(j[0] == 2 && j[1] == 3 && j[2] == 10 && j[5] == 4);
    CHECK(w[0] == .8 && w[1] == .5);
    rejects([&] { jacobian({}, {}, {d, 3}, {}, {}, 1, 0, 1, 1, j, r, w); });
}

void test_walls() {
    const double field[]{0, 1, 1, 1};
    const Byte empty[4]{}, diagonal[]{1, 0, 0, 1}, other[]{0, 1, 1, 0};
    WallGrid grid{{field, 2, 2}, {empty, 2, 2}, 0, 0, 1, 99};
    const double x[]{.5, 1.5, std::nextafter(.5, 0.), std::nextafter(1.5, 0.)};
    const double y = .5;
    double out[4];
    core_distance(grid, {x + 3, 4, -Index(sizeof(double))}, {&y, 4, 0}, out);
    CHECK(out[0] < 1 && out[1] == 99 && out[2] == 99 && out[3] == 0);
    CHECK(grid.distance(std::numeric_limits<double>::quiet_NaN(), .5) == 99);
    const std::int64_t counts[]{0, 1, 2, -1};
    const double cs = -1, sn = 0;
    bool hit[3]{};
    Rays rays{{counts, 3}, {&cs, 3, 0}, {&sn, 3, 0}};
    through_walls(grid, rays, .75, .5, 0, hit);
    CHECK(!hit[0] && !hit[1] && hit[2]);
    rays.counts.data = counts + 1;
    rejects([&] { through_walls(grid, rays, .75, .5, 0, hit); });
    grid.occ = {diagonal, 2, 2};
    CHECK(grid.distance(.75, .75) == 0);
    grid.occ = {other, 2, 2};
    CHECK(grid.distance(.75, 1.25) == 0);
    core_distance(grid, {}, {}, nullptr);
    through_walls(grid, {}, 0, 0, 0, nullptr);
    rejects([&] { core_distance(grid, {x, 4}, {}, out); });
    grid.occ.rows = 1;
    rejects([&] { core_distance(grid, {}, {}, nullptr); });
}

int main() {
    try {
        test_refine();
        test_trace();
        test_jacobian();
        test_walls();
        return 0;
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
