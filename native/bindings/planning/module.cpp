#include <pybind11/pybind11.h>
#include <algorithm>
#include <cmath>
#include <limits>
#include <queue>
#include <vector>

namespace py = pybind11;
using Index = py::ssize_t;

// Soft cell penalty matches the Python heuristic. Hard collisions are checked
// separately. Keep the (cost, index) tie-breaker and cancellation checkpoints.
static py::tuple distances(py::bytes blocked, Index ny, double res,
                           Index gi, Index gj, py::function check) {
    const auto n = PyBytes_GET_SIZE(blocked.ptr());
    const char* cells = PyBytes_AS_STRING(blocked.ptr());
    if (ny <= 0 || n % ny || gi < 0 || gi >= n/ny || gj < 0 || gj >= ny ||
        !std::isfinite(res) || res <= 0) throw py::value_error("Invalid cost grid");
    const Index nx = n / ny;
    const double diagonal = res * std::sqrt(2.);
    std::vector<double> cost(n, std::numeric_limits<double>::infinity());
    using Entry = std::pair<double, Index>;
    std::priority_queue<Entry, std::vector<Entry>, std::greater<Entry>> queue;
    cost[gi*ny + gj] = 0;
    queue.emplace(0, gi*ny + gj);
    while (!queue.empty()) {
        check();
        const auto [d, idx] = queue.top();
        queue.pop();
        if (d > cost[idx]) continue;
        const Index i = idx/ny, j = idx%ny;
        for (Index x = std::max<Index>(0,i-1); x <= std::min(nx-1,i+1); ++x)
            for (Index y = std::max<Index>(0,j-1); y <= std::min(ny-1,j+1); ++y) {
                const Index q = x*ny+y;
                if (q == idx) continue;
                const double step = (x!=i && y!=j) ? diagonal : res;
                const double candidate = d + (cells[q] ? 4*step : step);
                if (candidate < cost[q]) {
                    cost[q] = candidate;
                    queue.emplace(candidate, q);
                }
            }
    }
    check();
    py::tuple result(n);
    for (Index i = 0; i < n; ++i) result[i] = cost[i];
    return result;
}

PYBIND11_MODULE(_kernels, m) {
    m.def("distances", &distances);
}
