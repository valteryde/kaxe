"""
Unit tests for DoubleAxisPlot dual y-axis alignment and auto bounds.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "src"))

import kaxe
from runner import unit


def _bake(plot):
    plot.showProgressBar = False
    plot.printDebugInfo = False
    plot.__bake__()
    return plot


def _close(a, b, tol=1e-9):
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


@unit()
def test_double_axis_right_axis_maps_to_matching_left_pixels():
    """Right-axis values share pixels with the equivalent left-axis values."""
    plot = _bake(kaxe.DoubleAxisPlot([0, 20, 10, 30, -100, 100]))

    assert plot.pixel(0, 10) == plot.thirdAxisPlot.pixel(0, -100)
    assert plot.pixel(20, 30) == plot.thirdAxisPlot.pixel(20, 100)
    assert plot.pixel(10, 20) == plot.thirdAxisPlot.pixel(10, 0)
    assert plot.secondAxisPlot.pixel(10, 20) == plot.pixel(10, 20)

    # A right-axis tick at 0 must line up with right-axis data value 0.
    tick_x, tick_y = plot.thirdAxis.get(0)
    pixel_x, pixel_y = plot.thirdAxisPlot.pixel(20, 0)
    assert _close(tick_x, pixel_x, 1e-6)
    assert _close(tick_y, pixel_y, 1e-6)


@unit()
def test_double_axis_proxy_scales_offsets_and_scaled():
    """Each proxy exposes the effective scale/offset of its own y-axis."""
    plot = _bake(kaxe.DoubleAxisPlot([0, 20, 10, 30, -100, 100]))

    assert plot.secondAxisPlot.windowAxis == [0, 20, 10, 30]
    assert plot.thirdAxisPlot.windowAxis == [0, 20, -100, 100]

    assert _close(plot.secondAxisPlot.scale[0], plot.scale[0])
    assert _close(plot.secondAxisPlot.scale[1], plot.scale[1])
    assert _close(plot.secondAxisPlot.offset[0], plot.offset[0])
    assert _close(plot.secondAxisPlot.offset[1], plot.offset[1])

    assert _close(plot.thirdAxisPlot.scale[0], plot.scale[0])
    assert _close(plot.thirdAxisPlot.scale[1], plot.scale[2])
    assert _close(plot.thirdAxisPlot.offset[0], plot.offset[0])
    assert _close(plot.thirdAxisPlot.offset[1], plot.offset[2])

    left_x, left_y = plot.secondAxisPlot.scaled(2, 5)
    assert _close(left_x, plot.scale[0] * 2)
    assert _close(left_y, plot.scale[1] * 5)

    right_x, right_y = plot.thirdAxisPlot.scaled(2, 5)
    assert _close(right_x, plot.scale[0] * 2)
    assert _close(right_y, plot.scale[2] * 5)


@unit()
def test_double_axis_proxy_inverse_transforms_roundtrip():
    """Pixel/data mappings invert correctly on both axes."""
    plot = _bake(kaxe.DoubleAxisPlot([0, 20, 10, 30, -100, 100]))

    for proxy, x, y in (
        (plot.secondAxisPlot, 7, 22),
        (plot.thirdAxisPlot, 7, 42),
    ):
        ix, iy = proxy.inversepixel(*proxy.pixel(x, y))
        assert _close(ix, x)
        assert _close(iy, y)

        tx, ty = proxy.inversetranslate(*proxy.translate(x, y))
        assert _close(tx, x)
        assert _close(ty, y)


@unit()
def test_double_axis_proxy_border_normals_follow_axis_scale():
    """Border intersections transform both position and direction normal."""
    plot = _bake(kaxe.DoubleAxisPlot([0, 20, 10, 30, -100, 100]))

    (x1, y1), (x2, y2) = plot.thirdAxisPlot.pointOnWindowBorderFromLine(
        (10, 0), (0, 1)
    )
    expected_y = plot.thirdAxisPlot.pixel(10, 0)[1]
    assert _close(x1, plot.windowBox[0])
    assert _close(x2, plot.windowBox[2])
    assert _close(y1, expected_y)
    assert _close(y2, expected_y)

    pos = (5, 25)
    normal = (1, 1)
    got = plot.thirdAxisPlot.pointOnWindowBorderFromLine(pos, normal)
    # Right 25 maps to left 22.5, and unit right-y is 0.1 left-y units.
    expected = plot.pointOnWindowBorderFromLine((5, 22.5), (1, 0.1))
    for (gx, gy), (ex, ey) in zip(got, expected):
        assert _close(gx, ex)
        assert _close(gy, ey)


@unit()
def test_double_axis_auto_bounds_resolved_per_axis():
    """Automatic bounds from add1 and add2 stay on their own y-axes."""
    plot = kaxe.DoubleAxisPlot([0, 10, None, None, None, None])
    plot.add1(kaxe.Points2D([0, 10], [100, 200]))
    plot.add2(kaxe.Points2D([0, 10], [-50, 50]))
    plot.__calculateWindowBorders__()
    assert plot.windowAxis[:6] == [0, 10, 100, 200, -50, 50]

    plot = kaxe.DoubleAxisPlot()
    plot.add1(kaxe.Function2D(lambda x: x))
    plot.add2(kaxe.Function2D(lambda x: 10 * x))
    plot.__calculateWindowBorders__()
    wa = plot.windowAxis
    assert wa[0] == -11
    assert wa[1] == 11
    assert _close(wa[2], -11)
    assert _close(wa[3], 11)
    assert _close(wa[4], -110)
    assert _close(wa[5], 110)


@unit()
def test_double_axis_plain_add_defaults_to_left_axis():
    """Plot.add() without add1/add2 finalizes on the left axis."""
    plot = kaxe.DoubleAxisPlot([0, 10, 0, 10, 0, 100])
    obj = kaxe.Points2D([0, 10], [0, 10])
    assert plot.add(obj) is obj
    _bake(plot)

    assert plot.pixel(5, 5) == plot.secondAxisPlot.pixel(5, 5)
    assert plot.pixel(5, 5) != plot.thirdAxisPlot.pixel(5, 5)


@unit()
def test_double_axis_add_methods_return_added_objects():
    """add1/add2 return the added object for chaining and keep side tags."""
    plot = kaxe.DoubleAxisPlot([0, 10, 0, 10, 0, 100])
    left = kaxe.Points2D([0, 10], [0, 10])
    right = kaxe.Points2D([0, 10], [0, 100])

    assert plot.add1(left) is left
    assert plot.add2(right) is right
    assert plot.objects == [left, right]


@unit()
def test_double_axis_right_lollipop_uses_right_baseline():
    """Right-axis lollipops use the right y-window for their baseline."""
    plot = kaxe.DoubleAxisPlot([0, 10, 10, 30, -100, 100])
    plot.add2(kaxe.Points2D([0, 10], [-100, 100], lollipop=True, color="blue"))
    _bake(plot)

    points = plot.objects[0]
    assert len(points.lines) == 2

    baseline = plot.thirdAxisPlot.pixel(0, 0)[1]
    assert _close(points.lines[0].y1, baseline)
    assert _close(points.lines[1].y1, baseline)
    assert _close(points.lines[0].y0, plot.thirdAxisPlot.pixel(0, -100)[1])
    assert _close(points.lines[1].y0, plot.thirdAxisPlot.pixel(10, 100)[1])
