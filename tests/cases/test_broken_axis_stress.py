"""Stress tests for the broken-axis cases the feature is meant to handle.

Covers scale math, baking, markers, grid forwarding, project roundtrip,
vector export, zoom insets, and the drawn gap: a short white cut with the
mark centered on each spine.
"""

import logging
import math
import sys
import tempfile
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
from PIL import Image

import kaxe
from kaxe.plot.breaks import AxisBreak, BrokenScale
from runner import unit

logging.getLogger().setLevel(logging.CRITICAL)


def _roundtrip(scale, n=48):
    d0, d1 = scale.data_min, scale.data_max
    for i in range(n + 1):
        x = d0 + (d1 - d0) * i / n
        if scale.in_gap(x):
            assert scale.compress(x) is None
            continue
        # Window corners eaten by an edge break snap to the nearest kept edge.
        on_kept = any(lo - 1e-12 <= x <= hi + 1e-12 for lo, hi, _c0, _c1 in scale.segments)
        if not on_kept:
            continue
        compressed = scale.compress(x)
        assert compressed is not None
        back = scale.expand(compressed)
        assert back is not None
        assert abs(back - x) <= 1e-6 * max(1.0, abs(x)), (x, back)


def _assert_monotonic_segments(scale):
    prev = -1e300
    for lo, hi, c0, c1 in scale.segments:
        assert c1 >= c0
        assert c0 >= prev - 1e-9
        prev = c1
        assert scale.compress(lo) is not None
        assert scale.compress(hi) is not None
        if hi > lo:
            assert scale.compress((lo + hi) / 2) is not None


def _raises(exc, fn):
    try:
        fn()
    except exc:
        return
    raise AssertionError(f"expected {exc.__name__}")


@unit()
def test_scale_roundtrip_several_breaks():
    one = BrokenScale(0, 10, [AxisBreak(4, 6)])
    _roundtrip(one)
    _assert_monotonic_segments(one)

    two = BrokenScale(
        -5,
        20,
        [AxisBreak(0, 2, mark="wave"), AxisBreak(10, 12, mark="slash")],
    )
    assert len(two.breaks) == 2 and len(two.segments) == 3 and len(two.gaps) == 2
    assert two.gaps[0][3] == "wave" and two.gaps[1][3] == "slash"
    _roundtrip(two)
    _assert_monotonic_segments(two)

    five = BrokenScale(0, 10, [AxisBreak(i + 0.2, i + 0.6) for i in range(0, 10, 2)])
    assert len(five.breaks) == 5
    _roundtrip(five, n=80)
    _assert_monotonic_segments(five)


@unit()
def test_scale_interval_edges_and_rejects():
    merged = BrokenScale(0, 10, [AxisBreak(2, 4, mark="slash"), AxisBreak(3, 6, mark="wave")])
    assert merged.breaks == [(2.0, 6.0)]
    assert merged.gaps[0][3] == "slash"

    touching = BrokenScale(0, 10, [AxisBreak(2, 4), AxisBreak(4, 6)])
    assert touching.breaks == [(2.0, 6.0)]

    reversed_iv = BrokenScale(0, 10, [AxisBreak(6, 4)])
    assert reversed_iv.breaks == [(4.0, 6.0)]
    assert not reversed_iv.in_gap(4) and not reversed_iv.in_gap(6)
    assert reversed_iv.in_gap(4.0001)
    assert reversed_iv.compress(4) is not None

    outside = BrokenScale(0, 10, [AxisBreak(-5, -1)])
    assert not outside.has_breaks
    assert abs(outside.compress(3) - 3) < 1e-9

    clipped = BrokenScale(0, 10, [AxisBreak(-2, 3)])
    assert clipped.breaks == [(0.0, 3.0)]
    assert clipped.compress(1) is None
    # The eaten window corner snaps to the first kept edge.
    assert clipped.compress(0) == clipped.compress(3)
    assert abs(clipped.expand(clipped.compress(0)) - 3) < 1e-9

    both = BrokenScale(0, 10, [AxisBreak(0, 1), AxisBreak(9, 10)])
    assert len(both.segments) == 1 and len(both.gaps) == 2
    assert both.gaps[0][0] < both.segments[0][2]
    assert both.gaps[1][0] > both.segments[0][2]
    _roundtrip(both)

    ratio = BrokenScale(0, 10, [AxisBreak(4, 6, widths=(1, 3))])
    left = ratio.segments[0][3] - ratio.segments[0][2]
    right = ratio.segments[1][3] - ratio.segments[1][2]
    assert abs(right / left - 3) < 1e-6

    narrow = BrokenScale(0, 10, [AxisBreak(4, 6, gap=0.05)])
    wide = BrokenScale(0, 10, [AxisBreak(4, 6, gap=0.2)])
    assert (wide.gaps[0][1] - wide.gaps[0][0]) > 2 * (narrow.gaps[0][1] - narrow.gaps[0][0])

    nan_scale = BrokenScale(0, 1, [AxisBreak(0.2, 0.4)])
    assert nan_scale.compress(float("nan")) is None
    assert nan_scale.compress(float("inf")) is None

    thin = BrokenScale(0, 10, [AxisBreak(1, 2), AxisBreak(2.05, 8)])
    spans = [c1 - c0 for _a, _b, c0, c1 in thin.segments]
    assert spans[1] / sum(spans) >= 0.18

    for call in (
        lambda: AxisBreak(1, 1),
        lambda: AxisBreak(0, 1, mark="nope"),
        lambda: AxisBreak(0, 1, gap=0),
        lambda: AxisBreak(0, 1, gap=0.5),
        lambda: AxisBreak(0, 1, gap=-0.1),
        lambda: AxisBreak(0, 1, widths=(1, 0)),
        lambda: AxisBreak(0, 1, widths=(-1, 1)),
        lambda: BrokenScale(0, 1, [AxisBreak(-1, 2)]),
    ):
        _raises(ValueError, call)


def _save_png(plot):
    buf = BytesIO()
    plot.save(buf, format="png")
    buf.seek(0)
    return Image.open(buf).convert("RGB")


def _quick(plot):
    plot.style(width=640, height=420, fontSize=22, xNumbers=4, yNumbers=4)
    return plot


def _assert_maps(plot):
    xs = plot._x_break_scale
    ys = plot._y_break_scale
    y_probe = plot.windowAxis[2]
    if ys is not None and ys.has_breaks and ys.in_gap(y_probe):
        y_probe = ys.segments[0][0]
    x_probe = plot.windowAxis[0]
    if xs is not None and xs.has_breaks and xs.in_gap(x_probe):
        x_probe = xs.segments[0][0]

    if xs is not None and xs.has_breaks:
        for lo, hi in xs.breaks:
            assert plot.pixel((lo + hi) / 2, y_probe) == (None, None)
        for lo, hi, _c0, _c1 in xs.segments:
            samples = [lo, lo + 0.37 * (hi - lo), hi]
            px = []
            for x in samples:
                point = plot.pixel(x, y_probe)
                assert point[0] is not None, x
                px.append(point[0])
            assert px == sorted(px)
            back_x, back_y = plot.inversepixel(*plot.pixel((lo + hi) / 2, y_probe))
            assert abs(back_x - (lo + hi) / 2) <= 1e-5 * max(1.0, abs(lo))
            assert abs(back_y - y_probe) <= 1e-5 * max(1.0, abs(y_probe))
        labels = [m.x for m in plot.firstAxis.markers]
        for lo, hi, _c0, _c1 in xs.segments:
            for edge in (lo, hi):
                assert any(abs(h - edge) <= 1e-5 * max(1.0, abs(edge)) for h in labels), (edge, labels)
        for marker in plot.firstAxis.markers:
            assert not xs.in_gap(marker.x)
    if ys is not None and ys.has_breaks:
        for lo, hi in ys.breaks:
            assert plot.pixel(x_probe, (lo + hi) / 2) == (None, None)
        for marker in plot.secondAxis.markers:
            assert not ys.in_gap(marker.x)


def _bands(indices, gap):
    if len(indices) == 0:
        return []
    groups = [[int(indices[0])]]
    for raw in indices[1:]:
        value = int(raw)
        if value - groups[-1][-1] <= gap:
            groups[-1].append(value)
        else:
            groups.append([value])
    return groups


def _break_gaps(arr, min_side=40):
    """White cuts in long black spines, with a mark centered on the stroke."""
    dark = (arr[:, :, 0] < 60) & (arr[:, :, 1] < 60) & (arr[:, :, 2] < 60)
    white = (arr[:, :, 0] > 230) & (arr[:, :, 1] > 230) & (arr[:, :, 2] > 230)
    height, width = dark.shape
    rows = np.where(dark.sum(axis=1) > 0.28 * width)[0]
    found = []
    for band in _bands(rows, 3):
        row = band[len(band) // 2]
        ink = np.where(dark[band].any(axis=0))[0]
        if len(ink) < 10:
            continue
        left, right = int(ink[0]), int(ink[-1])
        whites = [x for x in range(left, right + 1) if white[row, x]]
        spans = []
        for run in _bands(whites, 1):
            if spans and run[0] - spans[-1][1] <= 18:
                spans[-1][1] = run[-1]
            else:
                spans.append([run[0], run[-1]])
        for start, end in spans:
            if end - start + 1 < 24:
                continue
            if int(dark[row, left:start].sum()) < min_side:
                continue
            if int(dark[row, end + 1:right + 1].sum()) < min_side:
                continue
            cx = (start + end) // 2
            y0 = max(0, band[0] - 55)
            y1 = min(height, band[-1] + 56)
            x0 = max(0, cx - 36)
            x1 = min(width, cx + 37)
            ys, xs = np.where(dark[y0:y1, x0:x1])
            abs_y = ys + y0
            above = int((abs_y < band[0]).sum())
            below = int((abs_y > band[-1]).sum())
            assert above > 8 and below > 8, (row, start, end, above, below)
            spine = (band[0] + band[-1]) / 2.0
            assert abs(float(abs_y.mean()) - spine) < 12, (row, float(abs_y.mean()), spine)
            assert abs(float((xs + x0).mean()) - cx) < 18
            found.append((band, start, end))
    return found


def _assert_gap_blank(arr, gaps):
    if len(gaps) < 2:
        return
    bands = [gap[0] for gap in gaps]
    top = bands[0][-1] + 40
    bottom = bands[-1][0] - 40
    if bottom <= top:
        return
    for _band, start, end in gaps:
        region = arr[top:bottom, start + 6:end - 5]
        assert region.size > 0
        assert int(region.min()) > 220, int(region.min())
        assert float(region.mean()) > 245


def _assert_x_break_drawing(image, gaps):
    arr = np.asarray(image)
    found = _break_gaps(arr)
    assert len(found) >= 2 * gaps, len(found)
    _assert_gap_blank(arr, found)


def _assert_y_break_drawing(image, gaps):
    arr = np.transpose(np.asarray(image), (1, 0, 2))
    found = _break_gaps(arr)
    assert len(found) >= 2 * gaps, len(found)
    _assert_gap_blank(arr, found)


def _pressure():
    xs = [i / 20 for i in range(25)] + [1.85, 1.9, 1.95, 2.0]
    ys = []
    for x in xs:
        if x <= 1.2:
            ys.append(10 + 40 * (x / 1.2) + 5 * math.sin(18 * x))
        elif x < 1.8:
            ys.append(50)
        else:
            ys.append(52)
    return xs, ys


@unit()
def test_breakx_drawing_labels_and_resave():
    xs, ys = _pressure()
    plot = kaxe.BoxedPlot([0, 2, 0, 60])
    assert plot.breakx(1.2, 1.8, mark="//") is plot
    plot.add(kaxe.Points2D(xs, ys, connect=True, show_points=False, color="#0072B2"))
    plot.title("Time [s]", "Pressure [bar]")
    plot.theme(kaxe.Themes.A4Mini)
    first = _save_png(plot)
    second = _save_png(plot)
    assert np.array_equal(np.asarray(first), np.asarray(second))
    _assert_maps(plot)
    _assert_x_break_drawing(first, gaps=1)
    labels = [m.x for m in plot.firstAxis.markers]
    assert 1.9 not in [round(v, 5) for v in labels]
    assert any(abs(v - 1.8) < 1e-6 for v in labels)
    assert any(abs(v - 2) < 1e-6 for v in labels)
    assert not any(1.2 < v < 1.8 for v in labels)
    assert plot._x_break_scale.gaps[0][3] == "slash"


@unit()
def test_breakx_wave_and_breaky_drawings():
    xs, ys = _pressure()
    wave = kaxe.BoxedPlot([0, 2, 0, 60])
    wave.breakx(1.2, 1.8, mark="~")
    wave.add(kaxe.Points2D(xs, ys, connect=True, show_points=False, color="#D55E00"))
    wave.title("Time [s]", "Pressure [bar]")
    wave.theme(kaxe.Themes.A4Mini)
    wave_image = _save_png(wave)
    _assert_x_break_drawing(wave_image, gaps=1)
    assert wave._x_break_scale.gaps[0][3] == "wave"

    for mark in ("slash", "wave"):
        yplot = kaxe.BoxedPlot([0, 5, -20, 20])
        yplot.breaky(-5, 5, mark=mark)
        yplot.add(kaxe.Function2D(lambda x: 15 if x < 2.5 else -15, color="#0072B2"))
        yplot.theme(kaxe.Themes.A4Mini)
        _assert_y_break_drawing(_save_png(yplot), gaps=1)
        _assert_maps(yplot)


@unit()
def test_both_axes_and_two_x_breaks_draw():
    both = kaxe.BoxedPlot([-2, 8, -10, 30])
    assert both.breakx(1, 3, mark="slash").breaky(5, 15, mark="wave") is both
    both.add(kaxe.Points2D(
        [-2, -1, 0, 0.5, 4, 5, 8],
        [-10, -5, 0, 2, 16, 20, 25],
        connect=True,
        show_points=False,
        color="#0072B2",
    ))
    both.theme(kaxe.Themes.A4Mini)
    image = _save_png(both)
    _assert_maps(both)
    _assert_x_break_drawing(image, gaps=1)
    _assert_y_break_drawing(image, gaps=1)
    assert both.pixel(2, 0) == (None, None)
    assert both.pixel(0, 10) == (None, None)
    assert both.pixel(0, 0)[0] is not None

    multi = kaxe.BoxedPlot([0, 12, 0, 5])
    multi.breakx(2, 3, mark="slash").breakx(7, 9, mark="wave")
    multi.add(kaxe.Function2D(lambda x: 1 + 0.2 * x, color="#0072B2"))
    multi.theme(kaxe.Themes.A4Mini)
    _assert_x_break_drawing(_save_png(multi), gaps=2)
    assert multi.pixel(2.5, 1) == (None, None)
    assert multi.pixel(8, 1) == (None, None)
    assert multi.pixel(5, 1)[0] is not None
    _assert_maps(multi)

    ymulti = kaxe.BoxedPlot([0, 4, 0, 20])
    ymulti.breaky(3, 5, mark="slash").breaky(12, 15, mark="wave")
    ymulti.add(kaxe.Function2D(lambda x: 1 + 4 * x, color="#0072B2"))
    ymulti.theme(kaxe.Themes.A4Mini)
    _assert_y_break_drawing(_save_png(ymulti), gaps=2)
    assert ymulti.pixel(1, 4) == (None, None)
    assert ymulti.pixel(1, 13) == (None, None)
    assert ymulti.pixel(1, 8)[1] is not None
    _assert_maps(ymulti)


@unit()
def test_bake_edge_negative_large_and_plain_plot():
    edges = _quick(kaxe.BoxedPlot([0, 10, 0, 4]))
    edges.breakx(0, 1.5, mark="slash").breakx(8.5, 10, mark="wave")
    edges.add(kaxe.Function2D(lambda x: x / 10))
    _save_png(edges)
    assert edges.pixel(0.5, 1) == (None, None)
    assert edges.pixel(9, 1) == (None, None)
    assert edges.pixel(5, 1)[0] is not None
    _assert_maps(edges)

    negative = _quick(kaxe.BoxedPlot([-100, -10, -5, 5]))
    negative.breakx(-80, -40, mark="slash").breaky(-1, 1, mark="slash")
    negative.add(kaxe.Points2D([-100, -90, -30, -10], [4, 3, -3, -4], connect=True, show_points=False))
    _save_png(negative)
    assert negative.pixel(-60, 0) == (None, None)
    _assert_maps(negative)

    large = _quick(kaxe.BoxedPlot([0, 1e6, 0, 1e6]))
    large.breakx(2e5, 8e5, mark="wave", widths=(2, 1), gap=0.08)
    large.add(kaxe.Points2D([0, 1e5, 9e5, 1e6], [0, 1e5, 2e5, 1e6], connect=True, show_points=False))
    _save_png(large)
    assert large.pixel(5e5, 1) == (None, None)
    _assert_maps(large)

    tiny = _quick(kaxe.BoxedPlot([0, 1e-4, 0, 1]))
    tiny.breakx(2e-5, 8e-5, gap=0.04)
    tiny.add(kaxe.Function2D(lambda x: x * 1e4))
    _save_png(tiny)
    assert tiny.pixel(5e-5, 0.2) == (None, None)

    plain = _quick(kaxe.Plot([0, 5, -10, 10]))
    plain.breaky(-2, 2, mark="slash")
    plain.add(kaxe.Function2D(lambda x: 6 if x < 2.5 else -6))
    _save_png(plain)
    assert plain.pixel(1, 0) == (None, None)
    _assert_maps(plain)

    empty = _quick(kaxe.EmptyPlot([0, 4, 0, 4]))
    empty.breakx(1.5, 2.5, mark="wave")
    _save_png(empty)
    assert empty.pixel(2, 1) == (None, None)

    duration = _quick(kaxe.BoxedPlot([0, 2]))
    duration.breakx(1.2, 1.8, mark="wave")
    duration.add(kaxe.Points2D([0, 0.6, 1.2, 1.8, 2], [1, 2, 3, 4, 5], connect=True, show_points=False))
    _save_png(duration)
    assert duration.pixel(1.5, 3) == (None, None)
    assert duration.pixel(1.2, 3)[0] is not None

    padded = _quick(kaxe.BoxedPlot([0, 2, 0, 10]))
    padded.pad(0.05)
    padded.breakx(1.2, 1.8)
    padded.add(kaxe.Function2D(lambda x: 1 + x))
    _save_png(padded)
    assert padded.pixel(1.5, 2) == (None, None)
    assert padded.windowAxis[0] < 0
    _assert_maps(padded)

    three = _quick(kaxe.BoxedPlot([0, 9, 0, 3]))
    three.breakx(1, 2).breakx(4, 5).breakx(7, 8)
    three.add(kaxe.Function2D(lambda x: 1))
    _save_png(three)
    assert len(three._x_break_scale.breaks) == 3
    _assert_maps(three)

    repeated = _quick(kaxe.BoxedPlot([0, 5, 0, 2]))
    repeated.breakx(1, 2).breakx(1, 2, mark="wave")
    repeated.add(kaxe.Function2D(lambda x: 1))
    _save_png(repeated)
    assert len(repeated._x_break_scale.breaks) == 1

    outside = _quick(kaxe.BoxedPlot([0, 5, 0, 5]))
    assert outside.breakx(-10, -1) is outside
    outside.add(kaxe.Function2D(lambda x: x))
    _save_png(outside)
    assert not outside._x_break_scale.has_breaks

    _raises(
        ValueError,
        lambda: _save_png(_quick(kaxe.BoxedPlot([0, 1, 0, 1])).breakx(-1, 2)),
    )


@unit()
def test_series_split_on_points_function_and_parametric():
    points = _quick(kaxe.BoxedPlot([0, 10, 0, 5]))
    points.breakx(3, 7)
    pts = kaxe.Points2D([1, 2, 3, 5, 7, 8, 9], [1, 2, 3, 3, 4, 4, 5], connect=True, show_points=False)
    points.add(pts)
    _save_png(points)
    runs = pts._pixel_runs(points)
    assert len(runs) >= 2
    assert points.pixel(3, 3)[0] is not None
    assert points.pixel(7, 4)[0] is not None
    assert points.pixel(5, 3) == (None, None)

    curve = _quick(kaxe.BoxedPlot([0, 10, 0, 10]))
    curve.breakx(4, 6).breaky(4, 6)
    para = kaxe.ParametricEquation(lambda t: (t * 10, t * 10), (0, 1), color="#0072B2")
    curve.add(para)
    _save_png(curve)
    # Outer padding shifts pixel coordinates after finalize, so judge the
    # parameter samples themselves: a stroke must not straddle a cut.
    samples = para.__half__(*para.interval, curve, 1)
    runs = []
    current = []
    for sample in samples:
        if not sample:
            if len(current) >= 2:
                runs.append(current)
            current = []
        else:
            current.append(sample[2])
    if len(current) >= 2:
        runs.append(current)
    assert len(runs) >= 2
    for run in runs:
        xs = [para.function(t)[0] for t in run]
        ys = [para.function(t)[1] for t in run]
        assert not curve.axis_crosses_break("x", min(xs), max(xs))
        assert not curve.axis_crosses_break("y", min(ys), max(ys))


@unit()
def test_grid_break_before_and_after_cells():
    early = kaxe.Grid()
    early.breakx(0.4, 1.1, mark="wave", gap=0.07)
    early.breaky(2, 6, mark="slash")
    top = kaxe.BoxedPlot([0, 2, 0, 10])
    bot = kaxe.BoxedPlot([0, 2, -3, 3])
    top.add(kaxe.Function2D(lambda x: x))
    bot.add(kaxe.Function2D(lambda x: math.sin(x)))
    early.addColumn(top, bot)
    assert len(top._breaks_x) == 1 and len(bot._breaks_x) == 1
    assert top._breaks_x[0].mark == "wave" and top._breaks_x[0].gap == 0.07
    assert top._breaks_y[0].mark == "slash" and bot._breaks_y[0].lo == 2
    early.style(width=900, height=700)
    _save_png(early)

    late = kaxe.Grid()
    left = kaxe.BoxedPlot([0, 4, 0, 4])
    late.addColumn(left)
    late.breakx(1, 2, mark="slash")
    right = kaxe.BoxedPlot([0, 4, 0, 4])
    late.addColumn(right)
    assert len(left._breaks_x) == 1
    assert len(right._breaks_x) == 1
    assert left._breaks_x[0].lo == 1 and right._breaks_x[0].hi == 2


@unit()
def test_project_roundtrip_then_bake():
    plot = kaxe.BoxedPlot([0, 10, -2, 8])
    plot.breakx(2, 4, mark="wave", widths=(3, 1), gap=0.08)
    plot.breakx(7, 8, mark="slash")
    plot.breaky(-0.5, 0.5, mark="slash")
    with tempfile.TemporaryDirectory() as tmp:
        path = str(Path(tmp) / "breaks.kaxe")
        kaxe.save_project(plot, path)
        loaded = kaxe.load_project(path)
    assert len(loaded._breaks_x) == 2
    assert loaded._breaks_x[0].mark == "wave"
    assert loaded._breaks_x[0].widths == (3.0, 1.0)
    assert loaded._breaks_x[0].gap == 0.08
    assert loaded._breaks_x[1].mark == "slash"
    assert loaded._breaks_y[0].lo == -0.5
    loaded.add(kaxe.Function2D(lambda x: 1))
    _quick(loaded)
    _save_png(loaded)
    _assert_maps(loaded)


@unit()
def test_svg_export_and_zoom_across_a_break():
    plot = _quick(kaxe.BoxedPlot([0, 4, 0, 4]))
    plot.breakx(1.5, 2.5, mark="wave")
    plot.add(kaxe.Function2D(lambda x: x))
    with tempfile.TemporaryDirectory() as tmp:
        svg_path = str(Path(tmp) / "break.svg")
        plot.save(svg_path)
        svg = Path(svg_path).read_text(encoding="utf-8")
    assert svg.lstrip().startswith("<")
    assert len(svg) > 200

    safe = _quick(kaxe.BoxedPlot([0, 10, 0, 10]))
    safe.breakx(4, 6, mark="slash")
    safe.add(kaxe.Function2D(lambda x: 0.5 * x, color="#0072B2"))
    safe.zoom(0.4, 2.2, 0.2, 2.0, position="top-right", size=(150, 110))
    _save_png(safe)
    assert safe.pixel(5, 2) == (None, None)

    crossing = _quick(kaxe.BoxedPlot([0, 10, 0, 10]))
    crossing.breakx(4, 6, mark="wave")
    crossing.add(kaxe.Function2D(lambda x: x))
    crossing.zoom(3, 7, 1, 8, position=(5, 5), size=(140, 100))
    _save_png(crossing)


@unit()
def test_log_and_double_axis_refuse_breaks():
    log = kaxe.LogPlot([1, 100, 1, 100])
    _raises(NotImplementedError, lambda: log.breakx(10, 40))
    _raises(NotImplementedError, lambda: log.breaky(10, 40))
    boxed = kaxe.BoxedLogPlot([1, 100, 1, 100])
    _raises(NotImplementedError, lambda: boxed.breakx(10, 40, mark="wave"))
    double = kaxe.DoubleAxisPlot([0, 10, 0, 5, 0, 100])
    _raises(NotImplementedError, lambda: double.breakx(2, 4))
    _raises(NotImplementedError, lambda: double.breaky(1, 2))
