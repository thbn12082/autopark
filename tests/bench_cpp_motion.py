"""Đo tốc độ dọc từ cùng bản ghi, gồm cả chi phí gọi từ ứng dụng."""
from pathlib import Path
from statistics import median
from timeit import repeat
from unittest.mock import patch

import numpy as np

from autopark.control import lidar_motion
from autopark.domain.sensors import SourceStamp
from autopark.domain.types import Pose
from autopark.lidar import rplidar_protocol as proto


def main():
    with np.load(Path(__file__).with_name("data")/"rail2_imu_c1.npz", allow_pickle=False) as f:
        scans = f["scans"]
    rows = [(Pose(float(x), float(y), float(yaw)), float(t))
            for i, (t,x,y,yaw) in enumerate(scans) if i == 0 or t > scans[i-1,0]]
    kernel = lidar_motion._kernels
    if not hasattr(kernel, "LidarMotion"):
        raise RuntimeError("Cần dựng phần mở rộng C++ trước khi đo")

    def replay():
        motion = lidar_motion.LidarMotion()
        return [motion.update(p, t) for p,t in rows]

    def measure(module):
        with patch.object(lidar_motion, "_kernels", module):
            values = replay()
            seconds = median(repeat(replay, repeat=9, number=10))/10
            return np.array(values, dtype=float), seconds*1000

    original, before = measure(None)
    actual, after = measure(kernel)
    np.testing.assert_allclose(original, actual, equal_nan=True, atol=1e-12, rtol=1e-12)
    print(f"{len(rows)} scans | Python {before:.3f} ms | C++ {after:.3f} ms | {before/after:.2f}x")

    # Same complete stream across irregular USB read boundaries.
    revolution = b"".join(proto.encode_node(proto.Node(i == 0, i % 32, i*360/508, 850 + i))
                          for i in range(508))
    stream = revolution*25 + revolution[:5]
    chunks = [stream[i:i+257] for i in range(0, len(stream), 257)]

    def decode():
        queue = proto.ScanQueue()
        result = []
        for i, block in enumerate(chunks):
            queue.feed(block, i*.01)
            while (rev := queue.pop()) is not None:
                stamp = SourceStamp("c1", rev.t_last)
                result.append(proto.revolution_to_scan(rev, stamp)[0])
        return result

    if proto.ScanStream is None:
        raise RuntimeError("Chưa có bộ giải mã luồng C1")
    with patch.object(proto, "ScanStream", None):
        expected = decode()
        before = 1000*median(repeat(decode, repeat=9, number=3))/3
    observed = decode()
    after = 1000*median(repeat(decode, repeat=9, number=3))/3
    assert len(expected) == len(observed) == 25
    for a,b in zip(expected, observed):
        assert a.stamp == b.stamp
        np.testing.assert_array_equal(a.angles_rad,b.angles_rad)
        np.testing.assert_array_equal(a.ranges_m,b.ranges_m)
    print(f"25 x 508 nodes | Python {before:.3f} ms | C++ {after:.3f} ms | {before/after:.2f}x")


if __name__ == "__main__":
    main()
