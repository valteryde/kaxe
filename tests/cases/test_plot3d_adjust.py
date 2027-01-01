"""
Plot3D preserves window dimensions and padded 2D overlays when saving,
so Window.adjust() font sizing stays calibrated to the requested width.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
from PIL import Image

import kaxe
from kaxe.core.d3.openglrender import OpenGLRender
from kaxe.core.window import compute_adjust_styles
from runner import unit


@unit()
def test_plot3d_small_adjust_keeps_positive_scale():
    plot = kaxe.Plot3D([-10, 10, -10, 10, -10, 10])
    plot.adjust(0.1)
    plot.__start__()
    assert plot.render.SCL > 0


@unit()
def test_overlay_to_numpy_respects_padding_offset():
    render = OpenGLRender(width=100, height=80, guiwidth=100, guiheight=80)
    render.guiRatio = 1
    render.guiWidth = 100
    render.guiHeight = 80
    render.overlayPadding = (10, 20, 30, 40)  # left, bottom, right, top
    overlay = np.zeros((140, 140, 4), dtype=np.uint8)
    overlay[40:120, 10:110] = [255, 0, 0, 255]
    cropped = render._overlay_to_numpy(overlay)
    assert cropped.shape == (80, 100, 4)
    assert np.all(cropped == [255, 0, 0, 255])


@unit()
def test_plot3d_save_does_not_crop_to_getbbox():
    kaxe.setSetting(removeInfo=True)
    styles = compute_adjust_styles(0.3)
    outer = styles["outerPadding"]
    plot = kaxe.Plot3D([-10, 10, -10, 10, -10, 10])
    plot.title("X axis", "Y axis", "Z axis")
    plot.adjust(0.3)
    image = plot.save(None)
    assert isinstance(image, Image.Image)
    pad_left, pad_bottom, pad_right, pad_top = plot.padding
    expected_w = styles["width"] + pad_left + pad_right + outer[0] + outer[2]
    expected_h = styles["height"] + pad_bottom + pad_top + outer[1] + outer[3]
    assert image.size == (expected_w, expected_h)
    assert image.width >= styles["width"] + outer[0] + outer[2]
    assert image.height >= styles["height"] + outer[1] + outer[3]


@unit()
def test_plot3d_save_preserves_transparent_background():
    kaxe.setSetting(removeInfo=True)
    plot = kaxe.Plot3D([-10, 10, -10, 10, -10, 10])
    plot.style(backgroundColor=(255, 255, 255, 0))
    plot.adjust(0.3)
    image = plot.save(None)
    assert image.mode == "RGBA"
    assert image.size[0] >= plot.getAttr("width")
    assert image.size[1] >= plot.getAttr("height")
