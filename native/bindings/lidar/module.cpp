#include "c1grid.hpp"
#include "scan_stream.hpp"
#include <pybind11/pybind11.h>
#include <pybind11/numpy.h>
#include <exception>
#include <stdexcept>
#include <string>
#include <type_traits>

namespace py = pybind11;
namespace g = ap::grid;
using namespace pybind11::literals;

namespace {
using Arg = py::handle;
using g::Index;

enum class Layout { strided, contiguous, writable };

// Keep each export alive until the GIL has been reacquired. No conversion
// or temporary copy is permitted, particularly for the mutable counters.
template<class T>
struct Buffer {
    py::buffer_info info;

    Buffer(Arg obj, int ndim, Layout layout = Layout::strided, bool nullable = false) {
        if (nullable && obj.is_none()) {
            info.shape.assign(ndim, 0);
            info.strides.assign(ndim, 0);
            return;
        }
        if (!PyObject_CheckBuffer(obj.ptr()))
            throw py::type_error("Expected a buffer");
        info = py::reinterpret_borrow<py::buffer>(obj).request();
        if (info.ndim != ndim)
            throw py::value_error("Buffer has wrong number of dimensions");
        if (layout == Layout::writable && info.readonly)
            throw py::value_error("Buffer is read-only");
        if (layout != Layout::strided && !PyBuffer_IsContiguous(info.view(), 'C'))
            throw py::value_error("Buffer is not C-contiguous");

        std::string fmt = info.format;
        if (fmt.size() == 2) {
            const std::uint16_t one = 1;
            const bool little = *reinterpret_cast<const unsigned char*>(&one) == 1;
            if (fmt[0] == '@' || fmt[0] == '=' || fmt[0] == (little ? '<' : '>') ||
                (!little && fmt[0] == '!'))
                fmt.erase(0, 1);
        }
        bool matches;
        if constexpr (std::is_same_v<T, double>) matches = fmt == "d";
        else if constexpr (std::is_same_v<T, g::Byte>) matches = fmt == "B" || fmt == "?";
        else matches = fmt == "i" || fmt == "l" || fmt == "q" || fmt == "n";
        if (!matches || info.itemsize != Index(sizeof(T)))
            throw py::value_error("Buffer dtype mismatch");
    }

    g::Vector<T> vector() const {
        return {info.ptr, info.shape[0], info.strides[0]};
    }
    g::Matrix<T> matrix() const {
        return {info.ptr, info.shape[0], info.shape[1], info.strides[0], info.strides[1]};
    }
    g::Counters counters() const {
        return {info.ptr, info.shape[0], info.shape[1]};
    }
};

struct RayBuffers {
    Buffer<std::int64_t> counts;
    Buffer<double> cs, sn;
    RayBuffers(Arg n, Arg c, Arg s, bool nullable = false)
        : counts(n, 1, Layout::contiguous, nullable),
          cs(c, 1, Layout::contiguous, nullable), sn(s, 1, Layout::contiguous, nullable) {}
    g::Rays view() const { return {counts.vector(), cs.vector(), sn.vector()}; }
};

py::tuple refine(Arg field, Arg points, double c, double s, double tx, double ty,
                 double x0, double y0, double res, double outside, double trunc, double sigma) {
    Buffer<double> f(field, 2, Layout::contiguous), p(points, 2);
    const Index n = p.info.shape[0];
    py::array_t<double> data({Index(4), n});
    py::array_t<g::Byte> mask(n);
    auto* values = data.mutable_data();
    auto* bits = mask.mutable_data();
    {
        py::gil_scoped_release release;
        g::refine_samples(f.matrix(), p.matrix(), c, s, tx, ty, x0, y0, res, outside,
                          trunc, sigma, values, bits);
    }
    auto np = py::module_::import("numpy");
    const double cost = np.attr("log1p")(data[py::int_(3)]).attr("sum")().cast<double>();
    return py::make_tuple(cost, py::make_tuple(data[py::int_(0)], data[py::int_(1)],
        data[py::int_(2)], mask.attr("view")(py::dtype::of<bool>())));
}

void trace(Arg passes, Arg crossings, Arg counts, Arg cs, Arg sn,
           double px, double py, double x0, double y0, double res) {
    Buffer<std::int32_t> p(passes, 2, Layout::writable, true);
    Buffer<std::int32_t> cross(crossings, 2, Layout::writable, true);
    RayBuffers rays(counts, cs, sn, true);
    const auto cells = cross.counters();
    const auto* optional = crossings.is_none() ? nullptr : &cells;
    py::gil_scoped_release release;
    g::trace(p.counters(), optional, rays.view(), px, py, x0, y0, res);
}

py::tuple jacobian(Arg px, Arg py0, Arg d, Arg gx, Arg gy, double c, double s,
                   double trunc, double sigma) {
    constexpr auto layout = Layout::strided;
    Buffer<double> x(px, 1, layout, true), y(py0, 1, layout, true),
        dist(d, 1, layout, true), dx(gx, 1, layout, true), dy(gy, 1, layout, true);
    const Index n = dist.info.shape[0];
    py::array_t<double> jac({n, Index(3)}), r(n), w(n);
    auto* jj = jac.mutable_data();
    auto* rr = r.mutable_data();
    auto* ww = w.mutable_data();
    Index used;
    {
        py::gil_scoped_release release;
        used = g::jacobian(x.vector(), y.vector(), dist.vector(), dx.vector(), dy.vector(),
                           c, s, trunc, sigma, jj, rr, ww);
    }
    const py::slice prefix(0, used, 1);
    return py::make_tuple(jac[prefix], r[prefix], w[prefix]);
}

py::array_t<double> core_distance(Arg field, Arg occ, double x0, double y0,
                                  double res, double outside, Arg x, Arg y) {
    Buffer<double> f(field, 2, Layout::contiguous), xs(x, 1), ys(y, 1);
    Buffer<g::Byte> o(occ, 2, Layout::contiguous);
    const g::WallGrid grid{f.matrix(), o.matrix(), x0, y0, res, outside};
    py::array_t<double> result(xs.info.shape[0]);
    auto* out = result.mutable_data();
    {
        py::gil_scoped_release release;
        g::core_distance(grid, xs.vector(), ys.vector(), out);
    }
    return result;
}

py::array_t<bool> through_walls(Arg field, Arg occ, double x0, double y0, double res,
                                double outside, Arg counts, Arg cs, Arg sn,
                                double px, double py, double min_range) {
    Buffer<double> f(field, 2, Layout::contiguous);
    Buffer<g::Byte> o(occ, 2, Layout::contiguous);
    RayBuffers rays(counts, cs, sn);
    const g::WallGrid grid{f.matrix(), o.matrix(), x0, y0, res, outside};
    py::array_t<bool> result(rays.counts.info.shape[0]);
    auto* out = result.mutable_data();
    {
        py::gil_scoped_release release;
        g::through_walls(grid, rays.view(), px, py, min_range, out);
    }
    return result;
}
} // namespace

PYBIND11_MODULE(_kernels, m) {
    // The Pi extensions can each link their own libc++. Translate grid
    // validation errors here, before another module tries to identify them.
    py::register_local_exception_translator([](std::exception_ptr error) {
        try {
            if (error) std::rethrow_exception(error);
        } catch (const std::invalid_argument& exc) {
            PyErr_SetString(PyExc_ValueError, exc.what());
        }
    });
    py::class_<ap::ScanStream>(m, "ScanStream")
        .def(py::init<>())
        .def("feed", [](ap::ScanStream& self, py::bytes data, double t) {
            py::list output;
            const auto* bytes = reinterpret_cast<unsigned char*>(PyBytes_AS_STRING(data.ptr()));
            self.feed(bytes, PyBytes_GET_SIZE(data.ptr()), t, [&](const ap::RawRevolution& rev) {
                py::array_t<double> rows({Index(rev.rows.size()),Index(4)});
                static_assert(sizeof(rev.rows[0]) == 4*sizeof(double));
                std::memcpy(rows.mutable_data(),rev.rows.data(),rev.rows.size()*sizeof(rev.rows[0]));
                output.append(py::make_tuple(rev.first,rev.last,rows));
            });
            return output;
        })
        .def("stats", [](const ap::ScanStream& q) {
            return py::dict("nodes"_a=q.nodes,"resync_bytes"_a=q.resync,
                            "revolutions"_a=q.completed,"dropped_revolutions"_a=q.dropped,
                            "discarded_nodes"_a=q.discarded,"wrap_splits"_a=q.splits);
        });
    m.def("refine_samples", &refine, "field"_a, "points"_a, "c"_a, "s"_a, "tx"_a,
          "ty"_a, "x0"_a, "y0"_a, "res"_a, "outside"_a, "trunc"_a, "sigma"_a);
    m.def("trace", &trace, "passes"_a, "crossings"_a, "counts"_a, "cs"_a, "sn"_a,
          "px"_a, "py"_a, "x0"_a, "y0"_a, "res"_a);
    m.def("jacobian", &jacobian, "px"_a, "py"_a, "d"_a, "gx"_a, "gy"_a,
          "c"_a, "s"_a, "trunc"_a, "sigma"_a);
    m.def("core_distance", &core_distance, "field"_a, "occ"_a, "x0"_a, "y0"_a,
          "res"_a, "outside"_a, "x"_a, "y"_a);
    m.def("through_walls", &through_walls, "field"_a, "occ"_a, "x0"_a, "y0"_a,
          "res"_a, "outside"_a, "counts"_a, "cs"_a, "sn"_a, "px"_a, "py"_a,
          "min_range"_a);
}
