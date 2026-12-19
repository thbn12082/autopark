#include "guard.hpp"
#include "planner.hpp"
#include <pybind11/numpy.h>
#include <pybind11/stl.h>
#include <array>
#include <cstdint>
#include <unordered_map>

namespace py = pybind11;
namespace {
struct Box {
    double x, y, ux, uy, vx, vy, hx, hy, rr;
    bool overlaps(double px, double py, double c, double s, double hl, double hw) const {
        const double dx = x-px, dy = y-py;
        if (dx*dx + dy*dy > rr) return false;
        const double a = std::abs(c*ux+s*uy), b = std::abs(c*vx+s*vy);
        return std::abs(dx*c+dy*s) <= hl+hx*a+hy*b &&
               std::abs(-dx*s+dy*c) <= hw+hx*b+hy*a &&
               std::abs(dx*ux+dy*uy) <= hx+hl*a+hw*b &&
               std::abs(dx*vx+dy*vy) <= hy+hl*b+hw*a;
    }
};

class BoxIndex {
    using List = std::vector<std::size_t>;
    std::vector<Box> boxes;
    std::unordered_map<std::uint64_t, List> grid;
    List large;
    double hl, hw, offset, size, xmin, ymin, xmax, ymax;

    // Skip indexing if the car or obstacle touches more than 64 cells, or
    // the coordinates make a 1 nm rounding allowance insufficient.
    template<class Visit>
    bool visit(double x, double y, double ex, double ey, Visit fn) const {
        if (!(std::abs(x) <= 1e6 && std::abs(y) <= 1e6 && ex >= 0 && ey >= 0 &&
              ex <= 1e6 && ey <= 1e6 && size >= .1 && std::isfinite(size))) return false;
        const int l = int(std::floor((x-ex-1e-9)/size)), r = int(std::floor((x+ex+1e-9)/size));
        const int b = int(std::floor((y-ey-1e-9)/size)), t = int(std::floor((y+ey+1e-9)/size));
        if (std::int64_t(r-l+1)*(t-b+1) > 64) return false;
        for (int i=l; i<=r; ++i)
            for (int j=b; j<=t; ++j)
                if (!fn((std::uint64_t(std::uint32_t(i)) << 32) | std::uint32_t(j)))
                    return true;
        return true;
    }
public:
    BoxIndex(py::tuple obs, double length, double width, double shift, double cell,
             py::object bounds, py::function check)
        : hl(length), hw(width), offset(shift), size(cell),
          xmin(bounds.attr("xmin").cast<double>()), ymin(bounds.attr("ymin").cast<double>()),
          xmax(bounds.attr("xmax").cast<double>()), ymax(bounds.attr("ymax").cast<double>()) {
        boxes.reserve(obs.size());
        for (std::size_t i=0; i<obs.size(); ++i) {
            if (i%64 == 0) check();
            const auto [x,y,ux,uy,vx,vy,hx,hy,rr] = obs[i].cast<std::array<double,9>>();
            boxes.push_back({x,y,ux,uy,vx,vy,hx,hy,rr});
            if (obs.size() < 32) continue;
            if (!visit(x,y,std::abs(ux)*hx + std::abs(vx)*hy,
                           std::abs(uy)*hx + std::abs(vy)*hy,
                       [&](auto key){ grid[key].push_back(i); return true; }))
                large.push_back(i);
        }
    }
    bool pose_ok(double x, double y, double yaw) const {
        if (!std::isfinite(x) || !std::isfinite(y) || !std::isfinite(yaw)) return false;
        const double c = std::cos(yaw), s = std::sin(yaw);
        x += c*offset;
        y += s*offset;
        const double ex = hl*std::abs(c)+hw*std::abs(s), ey = hl*std::abs(s)+hw*std::abs(c);
        if (!(x-ex >= xmin && x+ex <= xmax && y-ey >= ymin && y+ey <= ymax)) return false;
        auto clear = [&](const List& ids) {
            for (auto i : ids) if (boxes[i].overlaps(x,y,c,s,hl,hw)) return false;
            return true;
        };
        if (!clear(large)) return false;
        bool ok = true;
        if (boxes.size() >= 32 && visit(x,y,ex,ey,[&](auto key) {
            const auto found = grid.find(key);
            ok = found == grid.end() || clear(found->second);
            return ok;
        })) return ok;
        for (const auto& box : boxes) if (box.overlaps(x,y,c,s,hl,hw)) return false;
        return true;
    }
};
} // namespace

PYBIND11_MODULE(_kernels, m) {
    m.def("parking_path", [](const std::array<double,3>& start, const std::array<double,3>& goal,
                            const std::array<double,5>& dimensions, py::tuple obs, py::object bounds,
                            py::function check) {
        const auto [base,width,front,rear,limit] = dimensions;
        const ap::Vehicle car{base,width,front,rear,limit};
        // Query the obstacle index with an entire 5 mm raster cell. The radii
        // in obs already include the larger vehicle footprint.
        BoxIndex index(obs,.0025,.0025,0.,.10,bounds,check);
        ap::Path path;
        check();
        {
            py::gil_scoped_release unlock;
            auto poll = [&] { py::gil_scoped_acquire lock; check(); };
            unsigned queries = 0;
            auto clear = [&](ap::Point p) {
                if (++queries % 8192 == 0) poll();
                return index.pose_ok(p.x,p.y,0.);
            };
            path = ap::plan({start[0],start[1],start[2]}, {goal[0],goal[1],goal[2]},
                            car, clear, poll);
        }
        check();
        py::list result;
        for (const auto& p : path)
            result.append(py::make_tuple(p.pose.x,p.pose.y,p.pose.yaw,p.direction,p.steer));
        return result;
    });
    using Array = py::array_t<double, py::array::c_style | py::array::forcecast>;
    m.def("hit", [](Array x, Array y, int direction, double horizon,
                    const std::vector<double>& kappas, double left, double right,
                    double half, int n) {
        if (x.ndim()!=1 || y.ndim()!=1 || x.size()!=y.size())
            throw py::value_error("Mismatched scan arrays");
        py::gil_scoped_release unlock;
        return ap::first_hit(x.data(), y.data(), x.size(), direction, horizon,
                             kappas, left, right, half, n);
    });
    py::class_<BoxIndex>(m, "BoxIndex")
        .def(py::init<py::tuple,double,double,double,double,py::object,py::function>())
        .def("__deepcopy__", [](py::object self, py::object) { return self; })
        .def("pose_ok", &BoxIndex::pose_ok);
}
