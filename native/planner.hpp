#pragma once

#include "types.hpp"
#include <functional>

namespace ap {

// Geometric rear-axle bicycle planner. All distances are metres, angles radians.
// free_space must remain stable during this call and return false for occupied,
// unknown and out-of-map points. The collision raster samples every 5 mm and
// expands samples by 5 mm per axis. Features finer than the sampling lattice
// cannot in general be detected through a point predicate alone.
//
// The search covers the start/goal bounding box plus 1.5 to 2.5 m of manoeuvre
// space and body clearance. Maximum endpoint separation is 12 m. Search stops
// after 24000 expansions or 120000 stored nodes. Failure returns an empty path
// and is not a proof of infeasibility. The search is weighted and discretised.
//
// Successful paths include start and goal, with at most 20 mm of arc length
// per step. Analytic joins must agree within 1e-7 m and 1e-8 rad before final
// roundoff correction. Each waypoint describes the incoming segment. The first
// copies the first motion's controls. Direction is +1 forward or -1 reverse.
// Steering changes and cusps require appropriate slowing/stopping by the
// trajectory controller. This API does not assign speeds or timestamps.
Path plan(Pose start, Pose goal, const Vehicle& car,
          const std::function<bool(Point)>& free_space,
          const std::function<void()>& checkpoint = {});

} // namespace ap
