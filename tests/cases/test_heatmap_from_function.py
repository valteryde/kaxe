"""
Tests for HeatMap.fromFunction.
"""

import base64
import math
import re
import sys
import zlib
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import kaxe
from runner import sanity, smoke, unit

try:
    import reportlab  # noqa: F401
except ImportError:
    reportlab = None


def _inline_image_sizes(pdf: bytes):
    """Return (width, height) for each inline image in a kaxe PDF."""
    sizes = []
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", pdf, re.S):
        blob = match.group(1).strip()
        try:
            text = zlib.decompress(base64.a85decode(blob, adobe=True))
        except Exception:
            continue
        for header in re.finditer(rb"BI\s+/W\s+(\d+)\s+/H\s+(\d+)", text):
            sizes.append((int(header.group(1)), int(header.group(2))))
    return sizes


def _calc_borders(plot):
    plot.__calculateWindowBorders__()
    return plot.windowAxis


@unit()
def test_from_function_grid_shape():
    hm = kaxe.HeatMap.fromFunction(lambda x, y: x + y, numSamples=50)
    assert len(hm.data) == 50
    assert len(hm.data[0]) == 50


@unit()
def test_from_function_placement():
    hm = kaxe.HeatMap.fromFunction(
        lambda x, y: x * y,
        numSamples=50,
        domain=(-10, 10, -10, 10),
    )
    assert hm.position == (-10, -10)
    assert hm.unitPerPixel == [0.4, 0.4]


@unit()
def test_from_function_auto_scale():
    plot = kaxe.Plot()
    plot.add(kaxe.HeatMap.fromFunction(
        lambda x, y: math.sin(x) * math.cos(y),
        numSamples=100,
        domain=(-10, 10, -10, 10),
    ))
    wa = _calc_borders(plot)
    assert wa[0] == -10
    assert wa[1] == 10
    assert wa[2] == -10
    assert wa[3] == 10


@unit()
def test_heatmap_keeps_the_sample_grid_for_vector_export():
    plot = kaxe.Plot([-1, 1, -1, 1])
    plot.style(width=900, height=700)
    plot.showProgressBar = False
    plot.printDebugInfo = False
    hm = kaxe.HeatMap.fromFunction(
        lambda x, y: x + y,
        numSamples=40,
        domain=(-1, 1, -1, 1),
    )
    plot.add(hm)
    plot.__bake__()

    assert hm.img.img.size == (40, 40)
    assert hm.img.display_width > 400
    assert hm.img.display_height > 300

    png = BytesIO()
    plot.save(png, format="png")
    png.seek(0)
    from PIL import Image
    raster = Image.open(png)
    assert raster.size[0] >= 900
    # The raster path still paints the heatmap across the plot window.
    center = raster.getpixel((raster.size[0] // 2, raster.size[1] // 2))
    assert center[:3] != (255, 255, 255)

    if reportlab is None:
        return

    buf = BytesIO()
    plot.save(buf, format="pdf")
    sizes = _inline_image_sizes(buf.getvalue())
    assert (40, 40) in sizes
    # The color scale is a tall strip. The heatmap used to be the plot width.
    assert all(width < 200 for width, _height in sizes)


@unit()
def test_heatmap_clip_keeps_a_small_bitmap():
    plot = kaxe.Plot([-1, 1, -1, 1])
    plot.style(width=600, height=480)
    plot.showProgressBar = False
    plot.printDebugInfo = False
    hm = kaxe.HeatMap.fromFunction(
        lambda x, y: x * y,
        numSamples=50,
        domain=(-2, 2, -2, 2),
    )
    plot.add(hm)
    plot.__bake__()

    assert hm.img.img.size[0] < 50
    assert hm.img.img.size[1] < 50
    assert hm.img.display_width > hm.img.img.size[0]
    assert hm.img.display_height > hm.img.img.size[1]


@smoke()
@sanity()
def test_heatmap_from_function_render():
    """Heatmap from a 2D function (matches tests/test_4.py)."""
    plot = kaxe.Plot()
    plot.add(kaxe.HeatMap.fromFunction(
        lambda x, y: math.sin(x) * math.cos(y),
        numSamples=100,
        domain=(-10, 10, -10, 10),
    ))
    return plot
