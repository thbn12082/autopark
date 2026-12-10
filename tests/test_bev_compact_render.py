"""BEV chiếu gọn phải khớp bản toàn khung, giữ đầu vào và xóa đúng trạng thái ảnh cũ."""
import os
import cv2
import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtWidgets import QApplication
from autopark.perception import bev_inpaint as bi, surround_view as sv
from autopark.ui.surround_view_panel import SurroundViewPanel
from tests.test_surround_view import _measured_renderer


@pytest.mark.parametrize('count',[0,1,255,256,257,40000,480*480])
def test_compact_remap_keeps_every_used_pixel_in_original_order(count):
    rng=np.random.default_rng(401)
    map_x=rng.uniform(-2,1282,(480,480)).astype(np.float32)
    map_y=rng.uniform(-2,722,(480,480)).astype(np.float32)
    maps=cv2.convertMaps(map_x,map_y,cv2.CV_16SC2)
    weights=np.zeros((480,480),np.float32)
    pixels=np.sort(rng.choice(weights.size,count,replace=False))
    weights.ravel()[pixels]=rng.uniform(.01,1,count)
    view=sv._View(*maps,weights)
    compact=sv._compact_view(view)
    frame=rng.integers(0,256,(720,1280,3),dtype=np.uint8)
    expected=cv2.remap(frame,*maps,cv2.INTER_LINEAR).reshape(-1,3)[pixels]
    actual=cv2.remap(frame,compact.map_pixels,compact.map_fractions,cv2.INTER_LINEAR).reshape(-1,3)[:count]
    np.testing.assert_array_equal(actual,expected)
    np.testing.assert_array_equal(compact.pixels,pixels)
    np.testing.assert_array_equal(compact.weights,weights.ravel()[pixels])
    assert compact.map_pixels.shape[1]==256


def _full_blend(renderer,frames,gains):
    """Đối chứng bằng phép remap và trộn toàn khung trước tối ưu, không dùng bảng pixel gọn."""
    images={}
    for port,view in renderer._views.items():
        frame=frames.get(port)
        if frame is not None and frame.shape==(720,1280,3) and frame.dtype==np.uint8:
            images[port]=cv2.remap(frame,view.map_pixels,view.map_fractions,cv2.INTER_LINEAR).astype(np.float32)
    canvas=renderer._canvas_bg.copy()
    if not images:return canvas
    if not renderer.is_preview:
        means={p:image.reshape(-1,3)[renderer._samples[p]].mean(axis=0)+1.
               for p,image in images.items() if renderer._samples[p].size>=50}
        if len(means)>=2:
            target=np.mean(list(means.values()),axis=0)
            for p in images:
                if p in means:
                    gain=np.clip((target/means[p])**sv._GAIN_POWER,*sv._GAIN_LIMITS)
                    gain=gain if p not in gains else gains[p]+sv._GAIN_SMOOTH*(gain-gains[p])
                    gains[p]=gain
                    images[p]=images[p]*gain.astype(np.float32)
    color=np.zeros(canvas.shape,np.float32);total=np.zeros(canvas.shape[:2],np.float32)
    for p,image in images.items():
        weights=renderer._views[p].weights
        color+=image*weights[:,:,None];total+=weights
    mixed=color/np.maximum(total,1e-6)[:,:,None]
    return (np.where((total>0)[:,:,None],mixed,canvas)+.5).clip(0,255).astype(np.uint8)


@pytest.mark.parametrize('preview',[False,True])
def test_compact_blend_matches_full_frame_with_loss_recovery_and_inplace_input(monkeypatch,tmp_path,preview):
    renderer=(sv.SurroundViewRenderer(extrinsics_path=tmp_path/'absent.json',ai_fill=False) if preview
              else _measured_renderer(monkeypatch,ai_fill=False))
    renderer._fill_gaps=False
    rng=np.random.default_rng(560)
    frames={p:rng.integers(0,256,(720,1280,3),dtype=np.uint8) for p in (1,2,3,4)}
    gains={}
    try:
        for ports in ((1,2,3,4),(1,3),(2,),(),(1,2,3,4)):
            selected={p:frames[p] for p in ports}
            if len(ports)==2:selected[4]=frames[4][::2]
            before={p:image.copy() for p,image in selected.items()}
            expected=_full_blend(renderer,selected,gains)
            actual=renderer.render(selected)
            np.testing.assert_array_equal(actual,expected)
            assert renderer.camera_count==len(ports)
            for p,image in selected.items():np.testing.assert_array_equal(image,before[p])
            actual[:]=0
            for image in frames.values():image[:]=np.roll(image,1,axis=1)
    finally:renderer.close()


@pytest.mark.parametrize('missing',['all','partial','invalid'])
def test_loss_clears_memory_and_lidar_readouts_from_previous_frame(monkeypatch,missing):
    renderer=_measured_renderer(monkeypatch,ai_fill=False)
    rng=np.random.default_rng(19)
    frames={p:rng.integers(0,256,(720,1280,3),dtype=np.uint8) for p in (1,2,3,4)}
    try:
        for i in range(6):renderer.render(frames,lidar_pose=(i*.05,0,0),pose_epoch=1)
        assert renderer.memory_fraction>.05
        rows,cols=np.nonzero(renderer._gaps & ~renderer._car_mask)
        far=np.argmax((rows-240)**2+(cols-240)**2)
        x=sv._CENTER_X-(rows[far]+.5-sv._CANVAS_SIZE/2)*renderer._res
        y=-(cols[far]+.5-sv._CANVAS_SIZE/2)*renderer._res
        renderer.render(frames,lidar_pose=(.25,0,0),pose_epoch=1,lidar_xy=np.array([[x,y]]))
        assert renderer.lidar_blocked_px>0 and 'LiDAR thấy vật' in renderer.notice
        incoming={} if missing=='all' else {1:frames[1]} if missing=='partial' else {1:frames[1][::2],2:frames[2].astype(np.float32)}
        renderer.render(incoming)
        assert renderer.lidar_blocked_px==0 and renderer.memory_fraction==0
        assert 'LiDAR thấy vật' not in renderer.notice and 'Ảnh nhớ' not in renderer.notice
        assert renderer.camera_count==(1 if missing=='partial' else 0)
        assert ('Thiếu ảnh' if missing=='partial' else 'Chưa có ảnh') in renderer.notice
        renderer.render(frames)
        assert renderer.camera_count==4 and 'Thiếu ảnh' not in renderer.notice
    finally:renderer.close()


def test_panel_counts_only_images_accepted_by_renderer(monkeypatch):
    app=QApplication.instance() or QApplication([])
    renderer=_measured_renderer(monkeypatch,ai_fill=False)
    renderer._fill_gaps=False
    panel=SurroundViewPanel(renderer_factory=lambda:renderer)
    try:
        frame=np.zeros((720,1280,3),np.uint8)
        _,count,_,_=panel._render({1:frame,2:frame[::2],3:frame.astype(np.float32)})
        assert count==1
    finally:panel.close();app.processEvents()


@pytest.mark.parametrize('shape',[(480,480),(191,317),(1025,1025)])
def test_stripes_match_uncached_formula_and_do_not_change_input(shape):
    rng=np.random.default_rng(52)
    image=rng.integers(0,256,(*shape,3),dtype=np.uint8)
    region=rng.random(shape)>.6
    before=image.copy()
    yy,xx=np.mgrid[:shape[0],:shape[1]]
    stripes=region & (((xx+yy)%bi.STRIPE_PERIOD_PX)<bi.STRIPE_WIDTH_PX)
    expected=image.copy()
    expected[stripes]=((1-bi.STRIPE_ALPHA)*expected[stripes]+bi.STRIPE_ALPHA*bi.STRIPE_COLOR).astype(np.uint8)
    cached_before=bi._stripe_pattern.cache_info().currsize
    np.testing.assert_array_equal(bi.mark_ai_region(image,region),expected)
    np.testing.assert_array_equal(image,before)
    if shape[0]*shape[1]>1024*1024:assert bi._stripe_pattern.cache_info().currsize==cached_before


def test_stripe_cache_is_bounded_and_read_only():
    bi._stripe_pattern.cache_clear()
    for size in range(30,42):
        pattern=bi._stripe_pattern(size,size+1,9,1)
        assert not pattern.flags.writeable
    assert bi._stripe_pattern.cache_info().currsize==4
