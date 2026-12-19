#include "planner.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <limits>
#include <queue>
#include <unordered_map>
#include <utility>
#include <vector>

namespace ap {
namespace {

constexpr double pitch = .005;
constexpr double tileSize = 8 * pitch;
constexpr double infinity = std::numeric_limits<double>::infinity();
constexpr double tiny = 1e-10;
constexpr int expansionLimit = 24000;
constexpr int nodeLimit = 120000;

struct Motion {
    double distance{}; // signed arc length
    double curvature{};
};

using Word = std::array<Motion, 3>;

int direction(double distance) {
    return distance < 0 ? -1 : 1;
}

double separation(Pose a, Pose b) {
    return std::hypot(a.x - b.x, a.y - b.y);
}

bool matches(Pose a, Pose b) {
    return separation(a, b) <= 1e-7 && std::abs(wrap(a.yaw - b.yaw)) <= 1e-8;
}

// Exact constant-curvature bicycle integration, stable near zero curvature.
Pose advance(Pose p, Motion m) {
    const double half = .5 * m.distance * m.curvature;
    const double chord = m.distance * (std::abs(half) < 1e-8 ? 1.0 : std::sin(half) / half);
    const double angle = p.yaw + half;
    return {p.x + chord * std::cos(angle), p.y + chord * std::sin(angle),
            wrap(p.yaw + 2 * half)};
}

Point offset(Pose p, double x) {
    return {p.x + x * std::cos(p.yaw), p.y + x * std::sin(p.yaw)};
}

Point circle(Pose p, double signedRadius) {
    return {p.x - signedRadius * std::sin(p.yaw),
            p.y + signedRadius * std::cos(p.yaw)};
}

// Each tile caches 64 point predicates. Empty tiles skip all fine tests.
struct Tile {
    enum State : unsigned char { unseen, clear, mixed, solid };
    State state{unseen};
    std::array<unsigned char, 8> rows{};
};

class Collision {
    const std::function<bool(Point)>& free_;
    const double front_, rear_, halfWidth_, reach_, center_;
    int x0_, y0_, nx_, ny_;
    std::vector<Tile> tiles_;
    std::vector<double> guide_;

    static int tileIndex(double coordinate) {
        return static_cast<int>(std::floor((coordinate + .5 * pitch) / tileSize));
    }

    int index(int x, int y) const { return y * nx_ + x; }

    bool inside(int x, int y) const {
        return x >= 0 && x < nx_ && y >= 0 && y < ny_;
    }

    int centerIndex(Pose p) const {
        const Point c = offset(p, center_);
        const int x = tileIndex(c.x) - x0_, y = tileIndex(c.y) - y0_;
        return inside(x, y) ? index(x, y) : -1;
    }

    const Tile& tile(int x, int y) {
        Tile& t = tiles_[index(x, y)];
        if (t.state != Tile::unseen) return t;
        int count = 0;
        const int ix = (x + x0_) * 8, iy = (y + y0_) * 8;
        for (int j = 0; j < 8; ++j) {
            unsigned int row = 0;
            for (int i = 0; i < 8; ++i) {
                if (!free_({(ix + i) * pitch, (iy + j) * pitch})) {
                    row |= 1u << i;
                    ++count;
                }
            }
            t.rows[j] = static_cast<unsigned char>(row);
        }
        t.state = count == 0 ? Tile::clear : (count == 64 ? Tile::solid : Tile::mixed);
        return t;
    }

    // Test an oriented rectangle against occupied sample squares. The world
    // axes are handled by the tile range and the body axes by projection.
    bool rectangle(Pose p, double longitudinal, double lateral) {
        const double c = std::cos(p.yaw), s = std::sin(p.yaw);
        const double ac = std::abs(c), as = std::abs(s);
        const double cx = p.x + c * center_, cy = p.y + s * center_;
        const double hl = .5 * (front_ + rear_) + longitudinal;
        const double hw = halfWidth_ + lateral;
        const double guard = pitch + 2e-7;
        const double ex = ac * hl + as * hw + guard;
        const double ey = as * hl + ac * hw + guard;
        const int left = tileIndex(cx - ex) - x0_, right = tileIndex(cx + ex) - x0_;
        const int bottom = tileIndex(cy - ey) - y0_, top = tileIndex(cy + ey) - y0_;
        if (!inside(left, bottom) || !inside(right, top)) return false;

        const double pad = (ac + as) * guard;
        const double tilePad = (ac + as) * (3.5 * pitch + guard);
        for (int y = bottom; y <= top; ++y) {
            const double dy = (y + y0_) * tileSize + 3.5 * pitch - cy;
            for (int x = left; x <= right; ++x) {
                const Tile& t = tile(x, y);
                if (t.state == Tile::clear) continue;
                const double dx = (x + x0_) * tileSize + 3.5 * pitch - cx;
                const double u = c * dx + s * dy, v = -s * dx + c * dy;
                if (std::abs(u) > hl + tilePad || std::abs(v) > hw + tilePad) continue;
                if (t.state == Tile::solid) return false;
                for (int j = 0; j < 8; ++j) {
                    unsigned int bits = t.rows[j];
                    if (!bits) continue;
                    const double rowU = u + s * (j - 3.5) * pitch;
                    const double rowV = v + c * (j - 3.5) * pitch;
                    for (int i = 0; bits; ++i, bits >>= 1) {
                        if (!(bits & 1u)) continue;
                        const double delta = (i - 3.5) * pitch;
                        if (std::abs(rowU + c * delta) <= hl + pad &&
                            std::abs(rowV - s * delta) <= hw + pad) return false;
                    }
                }
            }
        }
        return true;
    }

    // In the midpoint frame, axle displacement is bounded by h along x and
    // |k|h^2/2 along y. Rotation adds at most halfWidth*angle along x and
    // reach*angle along y. The midpoint box therefore covers the whole sweep,
    // including corner motion. Split ambiguous boxes to recover tight turns.
    bool interval(Pose a, Motion m) {
        const Motion half{.5 * m.distance, m.curvature};
        const Pose mid = advance(a, half);
        const double h = std::abs(half.distance);
        const double angle = h * std::abs(m.curvature);
        if (rectangle(mid, h + halfWidth_ * angle, (reach_ + .5 * h) * angle)) return true;
        if (angle == 0 || h + reach_ * angle <= .0025) return false;
        return interval(a, half) && interval(mid, half);
    }

public:
    Collision(Pose a, Pose b, const Vehicle& car, double radius,
              const std::function<bool(Point)>& freeSpace)
        : free_(freeSpace), front_(car.wheelbase + car.front), rear_(car.rear),
          halfWidth_(car.width * .5), reach_(std::max(front_, rear_)),
          center_((front_ - rear_) * .5) {
        const double margin = std::clamp(4 * radius, 1.5, 2.5) + reach_ + halfWidth_ + .05;
        x0_ = tileIndex(std::min(a.x, b.x) - margin);
        y0_ = tileIndex(std::min(a.y, b.y) - margin);
        nx_ = tileIndex(std::max(a.x, b.x) + margin) - x0_ + 1;
        ny_ = tileIndex(std::max(a.y, b.y) + margin) - y0_ + 1;
        tiles_.resize(static_cast<std::size_t>(nx_) * ny_);
    }

    bool pose(Pose p) {
        return free_({p.x, p.y}) && rectangle(p, 0, 0);
    }

    bool sweep(Pose p, Motion m) {
        const double length = std::abs(m.distance);
        const int n = std::max(1, static_cast<int>(std::ceil(std::max(
            length / .16, length * std::abs(m.curvature) / .35))));
        const Motion part{m.distance / n, m.curvature};
        for (int i = 0; i < n; ++i) {
            if (!interval(p, part)) return false;
            if (i + 1 < n) p = advance(p, part);
        }
        return true;
    }

    // A blocked sample anywhere in a tile excludes every possible body centre
    // in that tile when the inscribed disk covers the tile diagonal. Otherwise
    // disable this pruning. Eight-neighbour connectivity allows corner contact.
    bool buildGuide(Pose start, Pose goal) {
        if (std::min(halfWidth_, .5 * (front_ + rear_)) < std::sqrt(2.0) * tileSize)
            return true;
        const int source = centerIndex(goal), target = centerIndex(start);
        if (source < 0 || target < 0) return false;
        using Entry = std::pair<double, int>;
        std::priority_queue<Entry, std::vector<Entry>, std::greater<Entry>> open;
        guide_.assign(tiles_.size(), infinity);
        guide_[source] = 0;
        open.emplace(0, source);
        while (!open.empty()) {
            const auto [cost, id] = open.top();
            open.pop();
            if (cost > guide_[id]) continue;
            const int x = id % nx_, y = id / nx_;
            for (int j = -1; j <= 1; ++j) {
                for (int i = -1; i <= 1; ++i) {
                    if ((!i && !j) || !inside(x + i, y + j)) continue;
                    const int next = index(x + i, y + j);
                    const double d = cost + tileSize * ((i && j) ? std::sqrt(2.0) : 1.0);
                    if (d >= guide_[next] || tile(x + i, y + j).state != Tile::clear) continue;
                    guide_[next] = d;
                    open.emplace(d, next);
                }
            }
        }
        return std::isfinite(guide_[target]);
    }

    double guide(Pose p) const {
        if (guide_.empty()) return 0;
        const int id = centerIndex(p);
        return id < 0 ? infinity : guide_[id];
    }
};

struct Node {
    Pose pose;
    Motion incoming;
    double cost;
    int parent;
    std::uint64_t key;
};

struct Candidate {
    Word word;
    double cost;
};

class Planner {
    const Vehicle& car_;
    Pose start_, goal_;
    double k_, radius_, step_, cell_;
    int headings_;
    Collision collision_;
    std::vector<Node> nodes_;
    int finish_{-1};
    Word tail_{};
    double best_{32.0}; // total weighted travel budget in metre-equivalent units

    double cost(Motion previous, Motion m) const {
        if (std::abs(m.distance) <= tiny) return 0;
        double result = std::abs(m.distance) * (m.distance < 0 ? 1.08 : 1.0);
        if (previous.distance * m.distance < 0) result += .15;
        if (k_ > 0) {
            result += .025 * std::abs(m.distance * m.curvature) / k_;
            if (std::abs(previous.distance) > tiny)
                result += .012 * std::abs(m.curvature - previous.curvature) / k_;
        }
        return result;
    }

    // Construct common tangents to the start/end turning circles (CSC) and
    // middle circles tangent to both same-side circles (CCC). Signed shortest
    // arc lengths permit reverse travel and cusps at either join.
    bool connect(int id, bool initial) {
        const Node& node = nodes_[id];
        const Pose a = node.pose, b = goal_;
        std::array<Candidate, 25> choices{};
        int count = 0;
        auto add = [&](Word word) {
            double total = node.cost;
            Motion previous = node.incoming;
            Pose end = a;
            for (Motion& m : word) {
                if (std::abs(m.distance) <= tiny) { m = {}; continue; }
                total += cost(previous, m);
                if (!(total < best_)) return;
                end = advance(end, m);
                previous = m;
            }
            if (matches(end, b)) choices[count++] = {word, total};
        };

        // A single exact line or arc may use less than full steering.
        const double yaw = wrap(b.yaw - a.yaw), angle = a.yaw + .5 * yaw;
        const double chord = (b.x - a.x) * std::cos(angle) + (b.y - a.y) * std::sin(angle);
        if (std::abs(chord) > tiny) {
            const double curvature = 2 * std::sin(.5 * yaw) / chord;
            if (std::abs(curvature) <= k_ + 1e-12) {
                const double length = std::abs(yaw) < 1e-9 ? chord : yaw / curvature;
                add(Word{Motion{length, std::clamp(curvature, -k_, k_)}, {}, {}});
            }
        } else if (matches(a, b)) {
            add(Word{});
        }

        for (int pass = 0; k_ > 1e-8 && pass < (initial ? 2 : 1); ++pass) {
            const double k = k_ * (pass ? .85 : 1.0), r = 1 / k;
            auto arc = [r, k](double from, double to, int side) {
                return Motion{wrap(to - from) * r * side, side * k};
            };
            for (int s1 : {-1, 1}) {
                const Point first = circle(a, s1 * r);
                for (int s2 : {-1, 1}) {
                    const Point last = circle(b, s2 * r);
                    const double dx = last.x - first.x, dy = last.y - first.y;
                    const double d = std::hypot(dx, dy);
                    if (d < tiny) continue;
                    const double delta = (s2 - s1) * r;
                    if (d + 1e-10 >= std::abs(delta)) {
                        const double tangent = std::sqrt(std::max(0.0, (d - delta) * (d + delta)));
                        for (int sign : {-1, 1}) {
                            const double length = sign * tangent;
                            const double t = std::atan2(dy, dx) - std::atan2(delta, length);
                            add(Word{arc(a.yaw, t, s1), Motion{length, 0}, arc(t, b.yaw, s2)});
                        }
                    }
                    if (s1 != s2 || d > 4 * r + 1e-10) continue;
                    const double h = std::sqrt(std::max(0.0, 4 * r * r - .25 * d * d));
                    for (int sign : {-1, 1}) {
                        const double mx = .5 * dx - sign * h * dy / d;
                        const double my = .5 * dy + sign * h * dx / d;
                        const double t1 = std::atan2(my, mx) + s1 * pi * .5;
                        const double t2 = std::atan2(my - dy, mx - dx) + s1 * pi * .5;
                        add(Word{arc(a.yaw, t1, s1), arc(t1, t2, -s1), arc(t2, b.yaw, s1)});
                    }
                }
            }
        }
        std::sort(choices.begin(), choices.begin() + count,
                  [](const Candidate& x, const Candidate& y) { return x.cost < y.cost; });
        for (int i = 0; i < count; ++i) {
            Pose p = a;
            bool clear = true;
            for (Motion m : choices[i].word) {
                if (m.distance == 0) continue;
                if (!collision_.sweep(p, m)) { clear = false; break; }
                p = advance(p, m);
            }
            if (clear) {
                best_ = choices[i].cost;
                finish_ = id;
                tail_ = choices[i].word;
                return true;
            }
        }
        return false;
    }

    std::uint64_t key(Pose p, int gear) const {
        const auto x = static_cast<std::uint64_t>(std::llround((p.x - start_.x) / cell_) + 32768);
        const auto y = static_cast<std::uint64_t>(std::llround((p.y - start_.y) / cell_) + 32768);
        const int yaw = static_cast<int>(std::llround((wrap(p.yaw) + pi) * headings_ / (2 * pi))) % headings_;
        return (((x << 16) | y) * headings_ + yaw) * 2 + (gear < 0 ? 1u : 0u);
    }

    double heuristic(Pose p) const {
        const double yaw = std::abs(wrap(goal_.yaw - p.yaw));
        const double dx = goal_.x - p.x, dy = goal_.y - p.y;
        const double middle = p.yaw + .5 * wrap(goal_.yaw - p.yaw);
        const double lateral = std::abs(dy * std::cos(middle) - dx * std::sin(middle));
        // Heading can depart from the nearer endpoint heading by at most
        // curvature times distance travelled from that endpoint, even at cusps.
        const double a = radius_ * std::sin(.5 * yaw);
        const double sideways = 2 * (std::sqrt(a * a + radius_ * lateral) - a);
        return std::max({std::hypot(dx, dy), radius_ * yaw, sideways, collision_.guide(p)});
    }

    Path result() const {
        if (finish_ < 0) return {};
        std::vector<Motion> moves;
        for (int i = finish_; nodes_[i].parent >= 0; i = nodes_[i].parent)
            moves.push_back(nodes_[i].incoming);
        std::reverse(moves.begin(), moves.end());
        for (Motion m : tail_) if (m.distance != 0) moves.push_back(m);
        Path path{{start_, 0, 1}};
        for (Motion m : moves) {
            const Pose base = path.back().pose;
            const int n = std::max(1, static_cast<int>(std::ceil(std::max(
                std::abs(m.distance) / .02, std::abs(m.distance * m.curvature) / .15))));
            const double steer = std::clamp(std::atan(m.curvature * car_.wheelbase),
                                            -car_.max_steer, car_.max_steer);
            for (int i = 1; i <= n; ++i) {
                const Pose p = advance(base, {m.distance * (static_cast<double>(i) / n), m.curvature});
                path.push_back({p, steer, direction(m.distance)});
            }
        }
        if (!matches(path.back().pose, goal_)) return {};
        if (path.size() > 1) {
            path.front().steer = path[1].steer;
            path.front().direction = path[1].direction;
            path.back().pose = goal_;
        }
        return path;
    }

public:
    Planner(Pose start, Pose goal, const Vehicle& car, double k,
            const std::function<bool(Point)>& freeSpace)
        : car_(car), start_(start), goal_(goal), k_(k), radius_(k > 1e-8 ? 1 / k : 1e8),
          step_(std::clamp(.225 * radius_, .04, .12)), cell_(step_ * .36),
          headings_(static_cast<int>(std::clamp(std::ceil(4 * pi * radius_ / step_), 72.0, 720.0))),
          collision_(start, goal, car, radius_, freeSpace) {}

    Path run(const std::function<void()>& checkpoint) {
        if (!collision_.pose(start_) || !collision_.pose(goal_)) return {};
        if (separation(start_, goal_) <= tiny && std::abs(wrap(start_.yaw - goal_.yaw)) <= tiny)
            return {{start_, 0, 1}};
        nodes_.push_back({start_, {}, 0, -1, key(start_, 1)});
        const double distance = separation(start_, goal_);
        const double turn = radius_ * std::abs(wrap(start_.yaw - goal_.yaw));
        if (connect(0, true) && best_ <= 1.5 * std::max(distance, turn) + .20) return result();
        if (k_ <= 1e-8 || turn >= best_ || !collision_.buildGuide(start_, goal_)) return result();

        using Entry = std::pair<double, int>;
        std::priority_queue<Entry, std::vector<Entry>, std::greater<Entry>> open;
        std::unordered_map<std::uint64_t, int> visited;
        visited.reserve(32768);
        nodes_.reserve(32768);
        visited.emplace(nodes_[0].key, 0);
        open.emplace(0, 0);
        int expanded = 0;
        int stop = finish_ < 0 ? expansionLimit : 400;
        while (!open.empty() && expanded < stop && static_cast<int>(nodes_.size()) < nodeLimit) {
            if (checkpoint && expanded%32 == 0) checkpoint();
            const auto [priority, id] = open.top();
            open.pop();
            if (priority >= best_) break;
            const Node current = nodes_[id]; // vector growth cannot invalidate this copy
            if (visited.at(current.key) != id) continue;
            ++expanded;
            const double remaining = separation(current.pose, goal_);
            if (id != 0 && (remaining < 1.5 || expanded % 12 == 0)) {
                if (connect(id, false)) stop = std::min(stop, expanded + 180);
            }
            for (int gear : {1, -1}) {
                for (double fraction : {0.0, -1.0, 1.0, -.5, .5}) {
                    const Motion move{gear * step_, fraction * k_};
                    const double g = current.cost + cost(current.incoming, move);
                    if (g >= best_) continue;
                    const Pose p = advance(current.pose, move);
                    const std::uint64_t state = key(p, gear);
                    const auto old = visited.find(state);
                    if (old != visited.end() && nodes_[old->second].cost <= g + 1e-8) continue;
                    const double h = heuristic(p);
                    if (!(g + h < best_) || !collision_.sweep(current.pose, move)) continue;
                    const int next = static_cast<int>(nodes_.size());
                    if (next >= nodeLimit) break;
                    nodes_.push_back({p, move, g, id, state});
                    visited[state] = next;
                    open.emplace(g + 1.25 * h, next);
                }
            }
        }
        return result();
    }
};

bool validPose(Pose p) {
    return std::isfinite(p.x) && std::isfinite(p.y) && std::isfinite(p.yaw) &&
           std::abs(p.x) <= 1e5 && std::abs(p.y) <= 1e5 && std::abs(p.yaw) <= 1e6;
}

} // namespace

Path plan(Pose start, Pose goal, const Vehicle& car,
          const std::function<bool(Point)>& free_space, const std::function<void()>& checkpoint) {
    // Bound raster allocation, integer conversions and integration work for
    // malformed inputs. Geometry limits cover the scale-model vehicle family.
    if (!free_space || !validPose(start) || !validPose(goal) || separation(start, goal) > 12 ||
        !(car.wheelbase > 0 && car.front >= 0 && car.wheelbase + car.front <= 2 &&
          car.rear >= 0 && car.rear <= 2 && car.width > 0 && car.width <= 2 &&
          car.max_steer >= 0 && car.max_steer < pi * .5)) return {};
    const double k = std::tan(car.max_steer) / car.wheelbase;
    if (!std::isfinite(k) || k > 50) return {};
    return Planner(start, goal, car, k, free_space).run(checkpoint);
}

} // namespace ap
