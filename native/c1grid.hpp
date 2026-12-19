#pragma once

#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <stdexcept>

namespace ap::grid {

using Index = std::ptrdiff_t;
using Byte = std::uint8_t;

// Borrowed views use signed byte strides. Fixed-size memcpy also permits
// unaligned buffers and compiles to ordinary loads on supported targets.
template<class T>
inline T load(const void* data, Index offset) noexcept {
    T value;
    std::memcpy(&value, static_cast<const unsigned char*>(data) + offset, sizeof(T));
    return value;
}

template<class T>
struct Vector {
    const void* data{};
    Index size{};
    Index stride = sizeof(T);

    T operator[](Index i) const noexcept {
        return load<T>(data, i * stride);
    }
};

template<class T>
struct Matrix {
    const void* data{};
    Index rows{}, cols{};
    Index row_stride = cols * Index(sizeof(T));
    Index col_stride = sizeof(T);

    T operator()(Index r, Index c) const noexcept {
        return load<T>(data, r * row_stride + c * col_stride);
    }
};

struct Counters {
    void* data{};
    Index rows{}, cols{};

    void increment(Index r, Index c) const noexcept {
        const Index offset = (r * cols + c) * Index(sizeof(std::uint32_t));
        // Unsigned arithmetic gives defined 32-bit counter wraparound.
        std::uint32_t value = load<std::uint32_t>(data, offset) + 1u;
        std::memcpy(static_cast<unsigned char*>(data) + offset, &value, sizeof(value));
    }
};

struct Rays {
    Vector<std::int64_t> counts;
    Vector<double> cs, sn;

    bool matched() const noexcept {
        return counts.size == cs.size && counts.size == sn.size;
    }
};

// Force a separate binary64 rounding before adding, including on ARM64.
inline double product(double a, double b) noexcept {
    volatile double p = a * b;
    return p;
}

// data contains four contiguous rows of n doubles: distance, two spatial
// derivatives and squared normalized residual. inside holds n bytes.
inline void refine_samples(Matrix<double> field, Matrix<double> points,
                           double c, double s, double tx, double ty,
                           double x0, double y0, double res, double outside,
                           double trunc, double sigma, double* data, Byte* inside) {
    if (points.cols != 2 || field.rows < 2 || field.cols < 2 ||
        !(res > 0.0 && sigma > 0.0))
        throw std::invalid_argument(u8"Sai lưới hoặc tỷ lệ khi tinh chỉnh C1");

    const Index n = points.rows;
    for (Index i = 0; i < n; ++i) {
        const double x = points(i, 0), y = points(i, 1);
        const double u = (product(c, x) - product(s, y) + tx - x0) / res - .5;
        const double t = (product(s, x) + product(c, y) + ty - y0) / res - .5;
        double d = outside, gx = 0., gy = 0.;
        const bool valid = 0. <= u && u < field.cols - 1 &&
                           0. <= t && t < field.rows - 1;
        if (valid) {
            const Index col = static_cast<Index>(u), row = static_cast<Index>(t);
            const double p = u - col, q = t - row;
            const double a = field(row, col), b = field(row, col + 1);
            const double e = field(row + 1, col), f = field(row + 1, col + 1);
            const double top = product(1. - p, a) + product(p, b);
            const double bottom = product(1. - p, e) + product(p, f);
            d = product(1. - q, top) + product(q, bottom);
            gx = (product(1. - q, b - a) + product(q, f - e)) / res;
            gy = (product(1. - p, e - a) + product(p, f - b)) / res;
        }
        inside[i] = static_cast<Byte>(valid);
        data[i] = d;
        data[n + i] = gx;
        data[2 * n + i] = gy;
        const double r = (d > trunc ? trunc : d) / sigma;
        data[3 * n + i] = r * r;
    }
}

inline void trace(Counters passes, const Counters* crossings, Rays rays,
                  double px, double py, double x0, double y0, double res) {
    if (!rays.matched() || !std::isfinite(res) || res <= 0.)
        throw std::invalid_argument(u8"Sai kích thước chùm tia C1");
    if (crossings && (crossings->rows != passes.rows || crossings->cols != passes.cols))
        throw std::invalid_argument(u8"Sai kích thước lưới giao cắt");

    const double step = res / 2.;
    for (Index i = 0; i < rays.counts.size; ++i) {
        const double cs = rays.cs[i], sn = rays.sn[i];
        const std::int64_t count = rays.counts[i];
        Index ra = 0, ca = 0;
        bool prev = false;
        for (std::int64_t k = 0; k < count; ++k) {
            const double d = static_cast<double>(k) * step;
            const double dr = std::floor((py + product(d, sn) - y0) / res);
            const double dc = std::floor((px + product(d, cs) - x0) / res);
            if (!(0. <= dr && dr < passes.rows && 0. <= dc && dc < passes.cols)) {
                prev = false;
                continue;
            }
            const Index r = static_cast<Index>(dr), c = static_cast<Index>(dc);
            if (!prev || r != ra || c != ca)
                passes.increment(r, c);
            if (crossings && prev && r != ra && c != ca && cs != 0. && sn != 0.) {
                const double tx = (x0 + product(double(ca > c ? ca : c), res) - px) / cs;
                const double ty = (y0 + product(double(ra > r ? ra : r), res) - py) / sn;
                const double end = std::fmin(std::fmax(tx, ty), d);
                const double begin = std::fmax(std::fmin(tx, ty), double(k - 1) * step);
                if (end - begin > 1e-6) {
                    if (tx < ty) crossings->increment(ra, c);
                    else crossings->increment(r, ca);
                }
            }
            ra = r;
            ca = c;
            prev = true;
        }
    }
}

// Outputs have capacity n, with three doubles per row of jac.
inline Index jacobian(Vector<double> px, Vector<double> py, Vector<double> d,
                      Vector<double> gx, Vector<double> gy, double c, double s,
                      double trunc, double sigma, double* jac, double* r, double* w) {
    const Index n = d.size;
    if (n != px.size || n != py.size || n != gx.size || n != gy.size || sigma <= 0.)
        throw std::invalid_argument(u8"Thiếu điểm hoặc sai độ lệch chuẩn C1");
    Index j = 0;
    for (Index i = 0; i < n; ++i) {
        const double di = d[i];
        if (!(di < trunc)) continue;
        const double x = px[i], y = py[i], dx = gx[i], dy = gy[i];
        const double q = di / sigma;
        r[j] = di;
        w[j] = 1. / (1. + product(q, q));
        jac[3 * j] = dx;
        jac[3 * j + 1] = dy;
        jac[3 * j + 2] = product(dx, product(-s, x) - product(c, y)) +
                         product(dy, product(c, x) - product(s, y));
        ++j;
    }
    return j;
}

struct WallGrid {
    Matrix<double> field;
    Matrix<Byte> occ;
    double x0, y0, res, outside;

    void validate() const {
        if (field.rows < 2 || field.cols < 2 || !std::isfinite(res) || res <= 0. ||
            field.rows != occ.rows || field.cols != occ.cols)
            throw std::invalid_argument(u8"Lưới khoảng cách và mặt nạ vật cản không hợp lệ");
    }

    // Call validate once before entering a sampling loop.
    double distance(double x, double y) const noexcept {
        const double u = (x - x0) / res - .5, v = (y - y0) / res - .5;
        const double col = std::floor(u), row = std::floor(v);
        if (!(0. <= col && col < field.cols - 1 && 0. <= row && row < field.rows - 1))
            return outside;
        const Index r = static_cast<Index>(row), c = static_cast<Index>(col);
        const double fu = u - col, fv = v - row;
        const double top = product(1. - fu, field(r, c)) + product(fu, field(r, c + 1));
        const double bottom = product(1. - fu, field(r + 1, c)) +
                              product(fu, field(r + 1, c + 1));
        double d = product(1. - fv, top) + product(fv, bottom);
        if (occ(r, c) && occ(r + 1, c + 1)) {
            const double gap = std::fabs(fu - fv) * res / std::sqrt(2.);
            if (gap < d) d = gap;
        }
        if (occ(r, c + 1) && occ(r + 1, c)) {
            const double gap = std::fabs(fu + fv - 1.) * res / std::sqrt(2.);
            if (gap < d) d = gap;
        }
        return d;
    }
};

inline void core_distance(const WallGrid& grid, Vector<double> x, Vector<double> y,
                          double* out) {
    grid.validate();
    if (x.size != y.size)
        throw std::invalid_argument(u8"Hai mảng tọa độ phải cùng chiều dài");
    for (Index i = 0; i < x.size; ++i)
        out[i] = grid.distance(x[i], y[i]);
}

inline void through_walls(const WallGrid& grid, Rays rays, double px, double py,
                          double min_range, bool* out) {
    grid.validate();
    if (!rays.matched())
        throw std::invalid_argument(u8"Sai kích thước chùm tia kiểm xuyên tường");
    const double step = grid.res / 4.;
    for (Index i = 0; i < rays.counts.size; ++i) {
        const std::int64_t count = rays.counts[i];
        if (count < 0)
            throw std::invalid_argument(u8"Số mẫu trên tia không được âm");
        out[i] = false;
        const double cs = rays.cs[i], sn = rays.sn[i];
        for (std::int64_t k = 0; k < count; ++k) {
            const double dist = min_range + product(double(k), step);
            const double x = px + product(dist, cs), y = py + product(dist, sn);
            if (grid.distance(x, y) < .25 * grid.res) {
                out[i] = true;
                break;
            }
        }
    }
}

} // namespace ap::grid
