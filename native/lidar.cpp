#include "lidar.hpp"

#include <algorithm>
#include <cmath>
#include <cstring>
#include <stdexcept>
#include <utility>

namespace ap {
namespace {

constexpr double degree = pi / 180.0;
constexpr double min_range = .05;
constexpr double max_range = 12.0;
constexpr unsigned full_turn = 360u * 64u;
constexpr unsigned char descriptor[] = {0xa5, 0x5a, 5, 0, 0, 0x40, 0x81};

bool finite_pose(Pose p) noexcept {
    return std::isfinite(p.x) && std::isfinite(p.y) && std::isfinite(p.yaw);
}

double sq(double x) noexcept { return x * x; }
double norm2(Point p) noexcept { return sq(p.x) + sq(p.y); }
Point minus(Point a, Point b) noexcept { return {a.x - b.x, a.y - b.y}; }
Point rotate(Point p, double c, double s) noexcept {
    return {c * p.x - s * p.y, s * p.x + c * p.y};
}

unsigned angle_q6(const unsigned char* p) noexcept {
    return (unsigned(p[2]) << 7) | (p[1] >> 1);
}

bool valid_header(const unsigned char* p) noexcept {
    const unsigned flags = p[0] & 3u;
    return (flags == 1 || flags == 2) && (p[1] & 1u) && angle_q6(p) < full_turn;
}

// Second moments for local surface normals and scan spread checks.
struct Scatter {
    int n{};
    double x{}, y{}, xx{}, xy{}, yy{};

    void add(Point p) noexcept {
        ++n;
        x += p.x;
        y += p.y;
        xx += p.x * p.x;
        xy += p.x * p.y;
        yy += p.y * p.y;
    }

    void center() noexcept {
        if (!n) return;
        xx -= x * x / n;
        xy -= x * y / n;
        yy -= y * y / n;
    }

    Point normal() noexcept {
        if (n < 3) return {};
        center();
        const double sum = xx + yy;
        const double gap = std::hypot(xx - yy, 2 * xy);
        if (sum < n * .00025 || gap < .80 * sum) return {};
        const double a = .5 * std::atan2(2 * xy, xx - yy);
        return {-std::sin(a), std::cos(a)};
    }

    bool spread() noexcept {
        center();
        const double sum = xx + yy;
        return sum > n * .01 && xx * yy - xy * xy > .0025 * sum * sum;
    }
};

// Symmetric normal equations for world translation and body yaw increments.
struct Equations {
    double xx{}, xy{}, yy{}, xt{}, yt{}, tt{}, bx{}, by{}, bt{};

    void add(Point r, Point normal, double residual, double weight) noexcept {
        const double a = normal.x, b = normal.y;
        const double t = b * r.x - a * r.y;
        xx += weight * a * a;
        xy += weight * a * b;
        yy += weight * b * b;
        xt += weight * a * t;
        yt += weight * b * t;
        tt += weight * t * t;
        bx -= weight * a * residual;
        by -= weight * b * residual;
        bt -= weight * t * residual;
    }

    bool solve(Pose& step, bool check_geometry) const noexcept {
        const double sum = xx + yy;
        const double det = xx * yy - xy * xy;
        const double threshold = check_geometry ? .015 : 1e-7;
        if (!(det > threshold * sum * sum)) return false;
        const double ux = (yy * xt - xy * yt) / det;
        const double uy = (xx * yt - xy * xt) / det;
        const double vx = (yy * bx - xy * by) / det;
        const double vy = (xx * by - xy * bx) / det;
        // Remaining rotational information after eliminating translation.
        const double pivot = tt - xt * ux - yt * uy;
        if (!(pivot > threshold * (tt + .25 * sum))) return false;
        step.yaw = (bt - xt * vx - yt * vy) / pivot;
        step.x = vx - ux * step.yaw;
        step.y = vy - uy * step.yaw;
        return finite_pose(step);
    }
};

} // namespace

C1Decoder::C1Decoder(Pose mount, bool mirror) : mount_(mount), mirror_(mirror) {
    if (!finite_pose(mount)) throw std::invalid_argument("Invalid C1 mount");
    scan_.reserve(640);
}

void C1Decoder::reset() noexcept {
    used_ = count_ = 0;
    last_angle_ = 0;
    locked_ = false;
    scan_.clear();
    stats_ = {};
}

std::vector<Cloud> C1Decoder::feed(const unsigned char* data, std::size_t size) {
    if (size && !data) throw std::invalid_argument("Null C1 input");
    std::vector<Cloud> output;
    while (size) {
        // Once locked, decode whole nodes directly from the input buffer.
        if (locked_ && !used_ && size >= 5 && valid_header(data)) {
            consume(data, output);
            data += 5;
            size -= 5;
            continue;
        }
        const std::size_t need = locked_ ? 5 : 8;
        const std::size_t take = (std::min)(size, need - used_);
        std::memcpy(pending_.data() + used_, data, take);
        used_ += take;
        data += take;
        size -= take;
        if (used_ < need) continue;
        auto* p = pending_.data();
        if (locked_ && !valid_header(p)) {
            locked_ = false;
            continue;
        }
        if (!locked_) {
            // Two consecutive headers suppress false locks on range bytes.
            if (std::memcmp(p, descriptor, sizeof descriptor) == 0) {
                used_ -= sizeof descriptor;
                std::memmove(p, p + sizeof descriptor, used_);
                continue;
            }
            if (!valid_header(p) || !valid_header(p + 5)) {
                ++stats_.resync_bytes;
                --used_;
                std::memmove(p, p + 1, used_);
                continue;
            }
            locked_ = true;
        }
        consume(p, output);
        used_ -= 5;
        if (used_) std::memmove(p, p + 5, used_);
    }
    return output;
}

void C1Decoder::consume(const unsigned char* p, std::vector<Cloud>& output) {
    ++stats_.nodes;
    const unsigned angle = angle_q6(p);
    const bool start = (p[0] & 1u) != 0;
    const bool wrapped = count_ >= 100 && last_angle_ > angle + full_turn / 2;
    if (start || wrapped) {
        if (wrapped && !start) ++stats_.wrap_splits;
        if (count_) {
            output.emplace_back(std::move(scan_));
            ++stats_.revolutions;
            scan_.clear();
            scan_.reserve(640);
        }
        count_ = 0;
    } else if (!count_) {
        ++stats_.discarded_nodes;
        return;
    }
    if (++count_ > 4096) {
        ++stats_.dropped_revolutions;
        count_ = 0;
        scan_.clear();
        return;
    }
    last_angle_ = angle;
    const unsigned distance = unsigned(p[3]) | (unsigned(p[4]) << 8);
    if (!(p[0] >> 2) || distance < 200 || distance > 48000) return;
    const double range = distance / 4000.0;
    const double a = mount_.yaw + (mirror_ ? 1.0 : -1.0) * angle * (degree / 64.0);
    scan_.push_back({mount_.x + range * std::cos(a), mount_.y + range * std::sin(a)});
}

Localizer::Localizer(Pose mount, double self_margin)
    : mount_(mount), self_margin_(self_margin) {
    if (!finite_pose(mount) || !std::isfinite(self_margin))
        throw std::invalid_argument("Invalid lidar geometry");
}

bool Localizer::usable(Point p) const noexcept {
    const double d2 = norm2({p.x - mount_.x, p.y - mount_.y});
    if (!(d2 >= sq(min_range) - 1e-12 && d2 <= sq(max_range) + 1e-10)) return false;
    if (self_margin_ < 0) return true;
    constexpr Vehicle vehicle{};
    return p.x < -vehicle.rear - self_margin_ ||
           p.x > vehicle.wheelbase + vehicle.front + self_margin_ ||
           std::abs(p.y) > .5 * vehicle.width + self_margin_;
}

int Localizer::cell(Point p, int padding) const noexcept {
    const double x = p.x / resolution + half_ + .5;
    const double y = p.y / resolution + half_ + .5;
    if (!(x >= padding && y >= padding && x < width_ - padding && y < width_ - padding))
        return -1;
    return static_cast<int>(y) * width_ + static_cast<int>(x);
}

bool Localizer::free(Point world) const noexcept {
    const int i = cell(minus(world, center_));
    return i >= 0 && cells_[i] == Free;
}

bool Localizer::occupied(Point world) const noexcept {
    const int i = cell(minus(world, center_));
    return i >= 0 && cells_[i] == Occupied;
}

void Localizer::trace(Point endpoint) noexcept {
    // Grid DDA from the optical center. A corner touch alone clears no cell.
    const double length = std::sqrt(norm2(endpoint));
    const int sx = endpoint.x < 0 ? -1 : 1;
    const int sy = endpoint.y < 0 ? -width_ : width_;
    const double dx = endpoint.x == 0 ? 4.0 : resolution / std::abs(endpoint.x);
    const double dy = endpoint.y == 0 ? 4.0 : resolution / std::abs(endpoint.y);
    double tx = .5 * dx, ty = .5 * dy, t = 0;
    int i = half_ * width_ + half_;
    while (t < 1) {
        const double next = (std::min)(1.0, (std::min)(tx, ty));
        if ((next - t) * length > 1e-6) {
            if (cells_[i] == Occupied) return;
            cells_[i] = Free;
        }
        if (next >= 1) break;
        if (tx <= next) { i += sx; tx += dx; }
        if (ty <= next) { i += sy; ty += dy; }
        t = next;
    }
}

void Localizer::set_reference(const Cloud& body_points, Pose initial) {
    cells_.clear();
    sites_.clear();
    nearest_.clear();
    score_.clear();
    half_ = width_ = 0;
    center_ = {};
    if (!finite_pose(initial)) return;
    const double c = std::cos(initial.yaw), s = std::sin(initial.yaw);
    const Point offset = rotate({mount_.x, mount_.y}, c, s);
    center_ = {initial.x + offset.x, initial.y + offset.y};
    if (!std::isfinite(center_.x) || !std::isfinite(center_.y)) return;
    Cloud endpoints;
    endpoints.reserve(body_points.size());
    double radius = 0;
    for (Point p : body_points) {
        if (!usable(p)) continue;
        const Point hit = rotate({p.x - mount_.x, p.y - mount_.y}, c, s);
        endpoints.push_back(hit);
        radius = (std::max)(radius, (std::max)(std::abs(hit.x), std::abs(hit.y)));
    }
    if (endpoints.empty()) return;
    // Padding covers both the surface fit and the translation search stencil.
    half_ = static_cast<int>(std::ceil(radius / resolution)) + 20;
    width_ = 2 * half_ + 1;
    const std::size_t n = static_cast<std::size_t>(width_) * width_;
    cells_.assign(n, Unknown);
    nearest_.assign(n, -1);
    score_.assign(n, 0.f);
    sites_.reserve(endpoints.size());
    // Insert every obstacle first, so tracing order cannot erase a hit.
    for (Point p : endpoints) {
        const int i = cell(p);
        if (cells_[i] == Occupied) continue;
        cells_[i] = Occupied;
        nearest_[i] = static_cast<int>(sites_.size());
        sites_.push_back({p, {}});
    }
    for (Point p : endpoints) trace(p);
    build_field();
}

void Localizer::build_field() {
    // Fit normals to actual measurements, avoiding staircase grid normals.
    for (auto& site : sites_) {
        const int i = cell(site.p);
        Scatter scatter;
        for (int y = -9; y <= 9; ++y) {
            for (int x = -9; x <= 9; ++x) {
                const int j = nearest_[i + y * width_ + x];
                if (j < 0) continue;
                const Point delta = minus(sites_[j].p, site.p);
                if (norm2(delta) <= sq(.18)) scatter.add(delta);
            }
        }
        site.normal = scatter.normal();
    }
    // Truncated endpoint likelihood and nearest-site lookup for constant-time
    // correspondence queries. Unknown space never creates a matching surface.
    for (std::size_t j = 0; j < sites_.size(); ++j) {
        const Point p = sites_[j].p;
        const int i = cell(p);
        const double x0 = (i % width_ - half_) * resolution - p.x;
        const double y0 = (i / width_ - half_) * resolution - p.y;
        for (int y = -8; y <= 8; ++y) {
            const double dy2 = sq(y0 + y * resolution);
            for (int x = -8; x <= 8; ++x) {
                const double d2 = dy2 + sq(x0 + x * resolution);
                if (d2 >= sq(.16)) continue;
                const int k = i + y * width_ + x;
                const float value = static_cast<float>(1.0 / (1.0 + d2 / sq(.04)) - 1.0 / 17.0);
                if (value > score_[k]) {
                    score_[k] = value;
                    nearest_[k] = static_cast<int>(j);
                }
            }
        }
    }
}

std::optional<Pose> Localizer::match(const Cloud& body_points, Pose guess) const {
    constexpr std::size_t minimum = 16;
    if (sites_.size() < minimum || !finite_pose(guess)) return std::nullopt;
    Cloud points;
    points.reserve(body_points.size());
    for (Point p : body_points) if (usable(p)) points.push_back(p);
    if (points.size() < minimum) return std::nullopt;

    const Pose base{guess.x - center_.x, guess.y - center_.y, wrap(guess.yaw)};
    Pose pose = base;
    double best = 0;
    const std::size_t stride = 1 + (points.size() - 1) / 160;
    // Rotate once per yaw, then score 81 translations by contiguous grid reads.
    for (int a = -20; a <= 20; ++a) {
        const double yaw = base.yaw + a * .5 * degree;
        const double c = std::cos(yaw), s = std::sin(yaw);
        std::array<double, 81> scores{};
        for (std::size_t j = 0; j < points.size(); j += stride) {
            const Point r = rotate(points[j], c, s);
            const int i = cell({base.x + r.x, base.y + r.y}, 8);
            if (i < 0) continue;
            int k = 0;
            for (int y = -8; y <= 8; y += 2) {
                const float* row = score_.data() + i + y * width_;
                for (int x = -8; x <= 8; x += 2) scores[k++] += row[x];
            }
        }
        for (int k = 0; k < 81; ++k) {
            if (scores[k] > best) {
                best = scores[k];
                pose = {base.x + (k % 9 - 4) * 2 * resolution,
                        base.y + (k / 9 - 4) * 2 * resolution, yaw};
            }
        }
    }
    if (!(best > 0)) return std::nullopt;

    std::vector<unsigned char> seen(sites_.size(), 0);
    bool converged = false;
    for (int iteration = 0; iteration <= 14; ++iteration) {
        const bool validate = converged || iteration == 14;
        const double c = std::cos(pose.yaw), s = std::sin(pose.yaw);
        const double gate = validate ? .065 : (iteration < 4 ? .14 : .09);
        const double sigma = iteration < 3 && !validate ? .04 : .022;
        Equations fit, planes;
        Scatter support;
        std::size_t inliers = 0, lines = 0;
        double error = 0;
        for (Point p : points) {
            const Point r = rotate(p, c, s);
            const Point q{r.x + pose.x, r.y + pose.y};
            const int i = cell(q);
            if (i < 0) continue;
            const int j = nearest_[i];
            if (j < 0) continue;
            const Site& site = sites_[j];
            const Point d = minus(q, site.p);
            const double d2 = norm2(d);
            if (d2 > sq(gate)) continue;
            const Point n = site.normal;
            const bool line = norm2(n) > .5;
            const double residual = n.x * d.x + n.y * d.y;
            const double e2 = line ? sq(residual) : d2;
            if (validate) {
                if (e2 > sq(.04)) continue;
                ++inliers;
                error += e2;
                // Repeated beams must not manufacture independent constraints.
                if (seen[j]) continue;
                seen[j] = 1;
                support.add(site.p);
            }
            const double weight = 1.0 / (1.0 + e2 / sq(sigma));
            if (line) {
                fit.add(r, n, residual, weight);
                if (validate) {
                    planes.add(r, n, residual, weight);
                    ++lines;
                }
            } else {
                // Isolated landmarks and corners have no stable line normal.
                fit.add(r, {1, 0}, d.x, .35 * weight);
                fit.add(r, {0, 1}, d.y, .35 * weight);
            }
        }
        Pose step{};
        if (validate) {
            if (inliers < minimum || inliers < .55 * points.size() ||
                error > sq(.022) * inliers || support.n < 12 || !support.spread())
                return std::nullopt;
            if (!fit.solve(step, true) || std::hypot(step.x, step.y) > .008 ||
                std::abs(step.yaw) > .5 * degree) return std::nullopt;
            // In a predominantly planar scene, require the walls themselves
            // to constrain all three axes, independent of sampled endpoints.
            if (lines >= .6 * support.n && !planes.solve(step, true)) return std::nullopt;
            if (std::abs(pose.x - base.x) > .15 || std::abs(pose.y - base.y) > .15 ||
                std::abs(wrap(pose.yaw - base.yaw)) > 10 * degree) return std::nullopt;
            return Pose{pose.x + center_.x, pose.y + center_.y, wrap(pose.yaw)};
        }
        if (!fit.solve(step, false)) return std::nullopt;
        const double scale = (std::max)({1.0, std::hypot(step.x, step.y) / .06,
                                         std::abs(step.yaw) / (3 * degree)});
        pose.x += step.x / scale;
        pose.y += step.y / scale;
        pose.yaw += step.yaw / scale;
        converged = std::hypot(step.x, step.y) < .0001 && std::abs(step.yaw) < .0001;
    }
    return std::nullopt;
}

} // namespace ap
