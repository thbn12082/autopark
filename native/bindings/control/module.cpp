#include "fusion.hpp"
#include <pybind11/functional.h>
#include <pybind11/numpy.h>
#include <pybind11/stl.h>
#include <algorithm>
#include <limits>

namespace py = pybind11;
using namespace ap;

static Matrix3 read_matrix(const py::array_t<double>& array) {
    auto src = array.unchecked<2>();
    if (src.shape(0) != 3 || src.shape(1) != 3)
        throw py::value_error("Expected a 3x3 covariance matrix");
    Matrix3 matrix;
    for (int i = 0; i < 3; ++i)
        for (int j = 0; j < 3; ++j)
            matrix[i][j] = src(i, j);
    return matrix;
}

PYBIND11_MODULE(_kernels, m) {
    m.def("slope", &slope);
    m.def("ekf", [](const py::array_t<double>& p, const py::array_t<double>& r,
                     double dt, double dx, double dy, double ex, double ey, double et) {
        const auto result = ekf(read_matrix(p), read_matrix(r), dt, dx, dy, ex, ey, et);
        py::array_t<double> delta(3), covariance({3, 3});
        std::copy_n(result.delta.data(), 3, delta.mutable_data());
        for (int i = 0; i < 3; ++i)
            std::copy_n(result.covariance[i].data(), 3, covariance.mutable_data(i, 0));
        return py::make_tuple(delta, covariance);
    });
    py::class_<LidarMotion>(m, "LidarMotion")
        .def(py::init([](double window, double idle, double distance, double yaw,
                         double gap, double speed, double rate, GyroDelta gyro) {
            return LidarMotion({window, idle, distance, yaw, gap, speed, rate}, std::move(gyro));
        }))
        .def("reset", &LidarMotion::reset)
        .def("update", [](LidarMotion& self, double x, double y, double yaw, double t) {
            return self.update({x, y, yaw}, t);
        });
    py::class_<GyroMotion>(m, "GyroMotion")
        .def(py::init<double,double>(), py::kw_only(), py::arg("max_gap_s")=.08,
             py::arg("max_tail_s")=.04)
        .def("reset", &GyroMotion::reset)
        .def("add", [](GyroMotion& self, double t, std::optional<std::uint32_t> ms,
                       std::optional<double> rate) {
            self.add(t, ms, rate.value_or(std::numeric_limits<double>::quiet_NaN()));
        })
        .def("angle", &GyroMotion::angle)
        .def("turns", [](const GyroMotion& self, double start, double end) -> py::object {
            const auto turns = self.turns(start, end);
            if (!turns) return py::none();
            py::tuple result(turns->size());
            for (std::size_t i = 0; i < turns->size(); ++i)
                result[i] = py::make_tuple((*turns)[i].dt, (*turns)[i].delta);
            return result;
        });
    py::class_<LongitudinalMotion>(m, "LongitudinalMotion")
        .def(py::init<char,int>(), py::kw_only(), py::arg("axis")='y', py::arg("sign")=-1)
        .def_property_readonly("bias", &LongitudinalMotion::bias)
        .def_property_readonly("noise", &LongitudinalMotion::noise)
        .def_property_readonly("votes", &LongitudinalMotion::votes)
        .def_property_readonly("axis", &LongitudinalMotion::axis)
        .def_property_readonly("sign", &LongitudinalMotion::sign)
        .def("reset_motion", &LongitudinalMotion::reset_motion)
        .def("add", [](LongitudinalMotion& self, double rx, std::optional<std::uint32_t> ms,
                       std::optional<double> accel, bool idle) {
            // Device telemetry without the ESP32 clock cannot be paired with
            // a C1 interval. The standalone host-clock API is separate.
            const auto invalid = std::numeric_limits<double>::quiet_NaN();
            self.add(rx, ms, ms ? accel.value_or(invalid) : invalid, idle);
        }, py::arg("rx"), py::arg("device"), py::arg("acceleration"), py::kw_only(),
           py::arg("at_rest")=false)
        .def("observe", [](LongitudinalMotion& self, std::optional<double> stamp,
                           std::optional<double> speed, py::object pose) {
            if (!stamp || !speed || pose.is_none()) return self.reset_motion();
            self.observe(*stamp, speed, {pose.attr("x").cast<double>(), pose.attr("y").cast<double>(),
                                        pose.attr("yaw").cast<double>()});
        })
        .def("predict", [](const LongitudinalMotion& self, std::optional<double> stamp,
                           std::optional<double> speed, double now) -> std::optional<double> {
            if (!stamp || !speed) return std::nullopt;
            return self.predict(*stamp, *speed, now);
        });
}
