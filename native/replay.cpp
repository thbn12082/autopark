// Offline, deterministic sensor log consumer. No USB, network or hardware IO.
#include "parking.hpp"
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <string>

namespace {
using namespace ap;

template<class T> T read() {
    T value{};
    if (!(std::cin >> value)) throw std::runtime_error("missing or invalid field");
    return value;
}
Pose pose() { return {read<double>(),read<double>(),read<double>()}; }

Cloud cloud() {
    const int n = read<int>();
    if (n < 1 || n > 4096) throw std::runtime_error("invalid scan size");
    Cloud points(n);
    for (Point& p : points) {
        p = {read<double>(),read<double>()};
        if (!std::isfinite(p.x) || !std::isfinite(p.y))
            throw std::runtime_error("nonfinite point");
    }
    return points;
}

int replay() {
    using Id = Supervisor::Id;
    if (read<std::string>() != "BOOT") throw std::runtime_error("BOOT required");
    Parking session(read<Id>());
    std::string event;
    std::cout << std::setprecision(12);
    while (std::cin >> event) {
        if (event == "REF") {
            const auto start = pose();
            session.reference(cloud(),start);
        } else if (event == "IMU") {
            const Telemetry tel{read<Id>(),read<Id>(),read<std::uint32_t>(),read<double>(),
                                read<double>(),read<double>(),read<double>(),read<double>(),
                                read<bool>(),read<bool>()};
            session.telemetry(tel);
        } else if (event == "SCAN") {
            const Supervisor::Stamp stamp{read<Id>(),read<double>(),true};
            if (session.observe(cloud(),stamp)) {
                const auto p = session.pose();
                std::cout << "POSE " << p.x << ' ' << p.y << ' ' << p.yaw << ' ';
                if (session.speed()) std::cout << *session.speed();
                else std::cout << "unknown";
                std::cout << '\n';
            }
        } else if (event == "PLAN") {
            if (!session.prepare(pose())) throw std::runtime_error("plan rejected");
            std::cout << "PATH " << session.path().size() << '\n';
            for (const auto& w : session.path())
                std::cout << w.pose.x << ' ' << w.pose.y << ' ' << w.pose.yaw << ' '
                          << w.direction << ' ' << w.steer << '\n';
        } else if (event == "PULSE") {
            const double now = read<double>();
            session.pulse(now,read<double>());
        } else if (event == "START" || event == "STEP") {
            const double now = read<double>();
            auto out = event == "START" ? session.start(now) : session.step(now);
            if (out.command.done) {
                std::cout << "DONE 0\n";
                return 0;
            }
            if (!(out.ttl > 0)) throw std::runtime_error("command inhibited");
            std::cout << "SAMPLE " << now << ' ' << out.command.throttle << ' '
                      << out.command.steer << ' ' << out.ttl << '\n';
        } else if (event == "STOP") {
            session.stop();
            std::cout << "STOP 0\n";
            return 0;
        } else throw std::runtime_error("unknown event");
        if (session.state() == Supervisor::State::stopped)
            throw std::runtime_error("session revoked");
    }
    throw std::runtime_error("truncated log");
}
} // namespace

int main() {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    try {
        return replay();
    } catch (const std::exception& e) {
        std::cout << "STOP 0\n";
        std::cerr << e.what() << '\n';
        return 1;
    }
}
