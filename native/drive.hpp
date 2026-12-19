#pragma once
#include "types.hpp"
#include <cstddef>

namespace ap {

struct Command {
    double throttle{}, steer{}, target_speed{}, remaining{};
    bool stopped{}, done{};
};

// Offline controller. Times are monotonic seconds in the same clock domain.
// remaining is arc length to the next cusp or final endpoint.
// stopped denotes a latched fault or an unarmed controller.
class Drive {
public:
    explicit Drive(Vehicle car = {});
    void set_path(const Path&);
    Command tick(Pose pose, double speed, double actual_steer,
                 double t, double pose_time, bool transition_ready = true);
    void reset();

private:
    Vehicle car_;
    Path path_;
    std::vector<double> arc_;
    std::size_t first_{}, edge_{}, end_{};
    int direction_{};
    bool fault_{true}, done_{}, initialized_{}, tracking_{};
    bool holding_{}, still_{}, moved_{}, launch_{}, coasting_{};
    double last_t_{}, stamp_{}, steer_{}, effort_{}, progress_{}, left_{};
    double motion_at_{}, progress_at_{}, progress_from_{}, origin_{};
    double hold_at_{}, still_at_{}, still_stamp_{}, launch_stamp_{};
    Pose last_pose_{}, still_pose_{};

    void begin_leg(std::size_t first);
    Command fail() noexcept;
    Command neutral() const noexcept;
};

} // namespace ap
