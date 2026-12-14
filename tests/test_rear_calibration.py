"""Kiểm bộ chấm bằng dữ liệu tổng hợp có mốc độc lập."""
import numpy as np
import pytest

from autopark.evaluation.rear_calibration import signed_turns, wall_response


def test_turns_integrate_both_directions_and_keep_actual_scale():
    t = np.arange(0, 8000, 50)
    w = np.deg2rad(np.where((t >= 1000) & (t < 3000), 45., np.where((t >= 4500) & (t < 6500), -44., 0.)))
    assert [e.angle_deg for e in signed_turns(t, w)] == pytest.approx([90, -88])
    assert not signed_turns(t, 0*t)
    with pytest.raises(ValueError):
        signed_turns(t[::4], w[::4])
    with pytest.raises(ValueError):
        signed_turns(t[:35], w[:35])


def test_wall_does_not_treat_invalid_as_free_or_bias_oblique_beam():
    ref = np.array([100., 200., 300.])
    v = [[np.nan, -1, d / np.cos(np.deg2rad(35))] for d in ref]
    report = wall_response(ref, v, 35.)
    assert report["worst_mm"] == 0 and report["valid_total"] == [[1, 3]] * 3
    with pytest.raises(ValueError):
        wall_response(ref, [v[0], [-1, np.nan], v[2]], 35.)
    with pytest.raises(ValueError):
        wall_response([100, 100, 100], v, 0.)
