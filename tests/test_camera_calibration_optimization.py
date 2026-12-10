"""Kiểm độ hội tụ ngoại tham và cache lớp hướng dẫn nội tham, không dùng phần cứng."""
import os
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication
from autopark.perception import extrinsics_calib as ec, fisheye_calib as fc
from autopark.perception.calib_board import BoardSpec
from autopark.ui.calib_app import CalibWindow


@pytest.mark.parametrize('rvec,shift,noise', [
    ((0., 0., 0.), (0., 0., .5), 0.),
    ((.2, -.4, .1), (.1, -.04, .7), .4),
    ((.5, .15, -.3), (.45, .05, .3), .2),
    ((-.3, .2, .1), (-.3, -.1, .4), .3),
])
def test_analytic_refinement_minimizes_pixel_error_with_bounded_projections(rvec, shift, noise, monkeypatch):
    rng = np.random.default_rng(1201)
    obj = BoardSpec(9, 6, 20).object_points()
    K = np.array([[340., 0., 320.], [0., 350., 240.], [0., 0., 1.]])
    D = np.array([-.06, .013, -.002, .0003])
    truth = ec.project_points(obj, rvec, shift, K, D)
    img = truth + rng.normal(0., noise, truth.shape)
    initial_r = np.asarray(rvec) + [.04, -.03, .02]
    initial_t = np.asarray(shift) + [.01, -.015, .02]
    project = Mock(wraps=cv2.fisheye.projectPoints)
    monkeypatch.setattr(cv2.fisheye, 'projectPoints', project)
    rv, tv, error = ec.refine_pose(obj, img, initial_r, initial_t, K, D, iterations=30)
    assert project.call_count < 45
    assert np.all(np.isfinite(error))
    assert np.sqrt(np.mean(error**2)) < max(1e-6, 2*noise)
    if noise == 0:
        np.testing.assert_allclose(tv, shift, atol=1e-8)
        np.testing.assert_allclose(rv, rvec, atol=1e-8)
    # Kiểm cực tiểu bằng sai phân trung tâm độc lập, không dùng Jacobian của bộ giải.
    p = np.r_[rv, tv]
    residual = (ec.project_points(obj, rv, tv, K, D)-img).ravel()
    for k in range(6):
        delta = np.zeros(6)
        delta[k] = 1e-6
        plus, minus = p+delta, p-delta
        derivative = ((ec.project_points(obj, plus[:3], plus[3:], K, D)
                       - ec.project_points(obj, minus[:3], minus[3:], K, D))/2e-6).ravel()
        assert abs(float(derivative @ residual)) < .002


def _reference_overlay(window, live):
    image = live.image.copy()
    if window.chk_cov.isChecked() and window._same_size(live):
        image = fc.draw_coverage(image, fc.coverage_counts([c.corners for c in window.captures], window.frame_size(live)))
    radius = max(1, image.shape[1]//400)
    for capture in window.captures:
        for x,y in capture.corners:
            cv2.circle(image, (int(round(x)), int(round(y))), radius, (0,220,255), -1)
    if live.detection.found:
        cv2.drawChessboardCorners(image, window.spec.pattern_size, live.detection.corners.reshape(-1,1,2), True)
    return image


def test_capture_overlay_is_pixel_exact_and_refreshes_without_rebuilding_each_frame(monkeypatch):
    app = QApplication.instance() or QApplication([])
    factory = Mock(side_effect=AssertionError('Không mở camera thật'))
    window = CalibWindow(factory, start=False)
    rng = np.random.default_rng(123)
    frame = rng.integers(0,256,(480,640,3),dtype=np.uint8)
    corners = np.array([(80+x*40,70+y*40) for y in range(6) for x in range(9)],np.float32)
    live = SimpleNamespace(image=frame, detection=SimpleNamespace(found=True,corners=corners))
    window.captures = [SimpleNamespace(image=frame,corners=corners+i*3.35) for i in range(20)]
    window._captures_version += 1
    try:
        actual = window._draw_live(live)
        np.testing.assert_array_equal(actual,_reference_overlay(window,live))
        pixels = window._capture_pixels
        count = Mock(wraps=fc.coverage_counts)
        monkeypatch.setattr(fc,'coverage_counts',count)
        live.image = np.flip(frame,axis=0).copy()
        window._draw_live(live)
        count.assert_not_called()
        assert window._capture_pixels is pixels
        for cov in (False,True):
            window.chk_cov.setChecked(cov)
            np.testing.assert_array_equal(window._draw_live(live),_reference_overlay(window,live))
        for change in ('delete','append','clear','resize','session'):
            previous = window._capture_pixels
            if change == 'delete':
                window.captures.pop()
                window._captures_version += 1
            elif change == 'append':
                window.captures.append(SimpleNamespace(image=frame,corners=corners+.5))
                window._captures_version += 1
            elif change == 'clear':
                window.captures.clear()
                window._captures_version += 1
            elif change == 'resize':
                live.image = np.zeros((720,1280,3),np.uint8)
            else:
                window._session += 1
            actual = window._draw_live(live)
            assert window._capture_pixels is not previous
            np.testing.assert_array_equal(actual,_reference_overlay(window,live))
        factory.assert_not_called()
    finally:
        window.close()
        app.processEvents()
