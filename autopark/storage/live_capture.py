"""Ghi lô C1 đã chốt để dựng bản đồ, dùng chung cho laptop và Pi."""
from __future__ import annotations
from pathlib import Path

def save_live_recording(scans, root=None, *, survey=None) -> "Path":
    """Ghi các vòng C1 nhận từ xe thành bản ghi .npz (cùng định dạng ghi ở trang Quan sát xe), để bản đồ đỗ xe
    dựng đúng một lối với bản ghi và để xem lại sau."""
    from datetime import datetime
    from autopark.application.lidar_mapping import RECORD_ROOT
    from autopark.lidar.recording import ScanRecorder, default_meta
    folder = Path(root) if root is not None else RECORD_ROOT / "fsd"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"c1_dung_yen_{datetime.now():%Y%m%d_%H%M%S_%f}.npz"
    rec = ScanRecorder(path, default_meta("pi_lidar", device="fsd_live", note="Tìm ô đỗ trên tab FSD"))
    for scan in scans:
        rec.add(scan)
    rec.close({"fsd_survey": survey} if survey is not None else None)
    return rec.path


