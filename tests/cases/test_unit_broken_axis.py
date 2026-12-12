"""Unit tests for broken-axis scales and Plot.breakx / breaky."""

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import kaxe
from kaxe.plot.breaks import BrokenScale, AxisBreak, mark_extents, normalize_mark, merge_intervals
from runner import unit


@unit()
def test_normalize_mark_aliases():
    assert normalize_mark("slash") == "slash"
    assert normalize_mark("WAVE") == "wave"
    assert normalize_mark("//") == "slash"
    try:
        normalize_mark("zigzag")
        assert False, "expected ValueError"
    except ValueError:
        pass


@unit()
def test_merge_intervals():
    assert merge_intervals([(1, 2), (1.5, 3), (5, 6)]) == [(1, 3), (5, 6)]


@unit()
def test_broken_scale_compress_skips_gap():
    scale = BrokenScale(0, 10, [AxisBreak(4, 6, mark="slash")])
    assert scale.has_breaks
    assert scale.in_gap(5)
    assert scale.compress(5) is None
    assert scale.compress(0) == 0
    left = scale.compress(4)
    right = scale.compress(6)
    assert left is not None and right is not None
    assert right > left
    assert scale.expand((left + right) / 2) is None


@unit()
def test_broken_scale_proportional_without_widths():
    scale = BrokenScale(0, 2, [AxisBreak(1.2, 1.8, mark="wave")])
    # Kept spans are 1.2 and 0.2. The short piece is lifted so it stays readable.
    left_span = scale.segments[0][3] - scale.segments[0][2]
    right_span = scale.segments[1][3] - scale.segments[1][2]
    assert left_span > right_span
    assert right_span / (left_span + right_span) >= 0.18


@unit()
def test_broken_scale_custom_widths():
    scale = BrokenScale(
        0,
        2,
        [AxisBreak(1.2, 1.8, mark="slash", widths=(1, 1))],
    )
    left_span = scale.segments[0][3] - scale.segments[0][2]
    right_span = scale.segments[1][3] - scale.segments[1][2]
    assert abs(left_span - right_span) < 1e-9


@unit()
def test_broken_scale_crosses_break():
    scale = BrokenScale(0, 10, [AxisBreak(4, 6)])
    assert scale.crosses_break(3, 7)
    assert not scale.crosses_break(1, 3)
    assert scale.crosses_break(5, 7)


def _prime_plot(plot, width=1000, height=600):
    plot.style(width=width, height=height, outerPadding=[0, 0, 0, 0])
    plot.width = width
    plot.height = height
    plot.padding = [0, 0, 0, 0]
    plot.windowBox = [0, 0, width, height]
    plot.__calculateWindowBorders__()
    plot.__prepare__()
    return plot


@unit()
def test_breakx_pixel_mapping_monotonic():
    plot = kaxe.BoxedPlot([0, 2, 0, 10])
    plot.breakx(1.2, 1.8, mark="wave")
    _prime_plot(plot)

    p0 = plot.pixel(0, 0)
    p_left = plot.pixel(1.2, 0)
    p_gap = plot.pixel(1.5, 0)
    p_right = plot.pixel(1.8, 0)
    p_end = plot.pixel(2, 0)

    assert p_gap == (None, None)
    assert p0[0] < p_left[0] < p_right[0] < p_end[0]
    # Gap opens a pixel hole between the kept edges.
    assert p_right[0] - p_left[0] > 1
    labels = [m.x for m in plot.firstAxis.markers]
    for edge in (0, 1.2, 1.8, 2):
        assert any(abs(x - edge) <= 1e-6 for x in labels)


@unit()
def test_breaky_pixel_mapping():
    plot = kaxe.Plot([0, 1, -10, 10])
    plot.breaky(-2, 2, mark="slash")
    _prime_plot(plot, width=800, height=800)

    assert plot.pixel(0, 0) == (None, None)
    lo = plot.pixel(0, -2)[1]
    hi = plot.pixel(0, 2)[1]
    assert hi > lo


@unit()
def test_points_break_across_gap():
    plot = kaxe.BoxedPlot([0, 10, 0, 5])
    plot.breakx(3, 7, mark="slash")
    pts = kaxe.Points2D([1, 2, 4, 8, 9], [1, 2, 3, 4, 5], connect=True, show_points=False)
    plot.add(pts)
    _prime_plot(plot, width=900, height=500)
    runs = pts._pixel_runs(plot)
    # Samples at x=4 sit in the gap; 1-2 and 8-9 remain as separate runs.
    assert len(runs) >= 2


@unit()
def test_break_rejects_full_window():
    try:
        BrokenScale(0, 1, [AxisBreak(-1, 2)])
        assert False, "expected ValueError"
    except ValueError:
        pass


@unit()
def test_edge_break_maps_window_corner():
    scale = BrokenScale(0, 10, [AxisBreak(0, 2, mark="slash")])
    assert scale.compress(0) is not None
    assert scale.compress(1) is None
    assert scale.gaps[0][2] < scale.segments[0][2] or scale.gaps[0][0] < scale.segments[0][2]
    # Gap is placed before the remaining segment.
    assert scale.gaps[0][0] < scale.segments[0][2]


@unit()
def test_widths_ignored_when_segment_count_changes():
    scale = BrokenScale(
        0,
        10,
        [
            AxisBreak(2, 3, mark="slash", widths=(1, 1)),
            AxisBreak(6, 7, mark="wave"),
        ],
    )
    assert len(scale.segments) == 3
    # Falls back to proportional spans instead of raising.
    spans = [c1 - c0 for _a, _b, c0, c1 in scale.segments]
    assert spans[0] > 0 and spans[1] > 0 and spans[2] > 0


@unit()
def test_break_mark_size_follows_the_font():
    # A short gap must not be an input. The same type produces the same symbol.
    large = mark_extents(15, 114, along_is_height=False, mark="wave")
    again = mark_extents(15, 114, along_is_height=False, mark="wave")
    small = mark_extents(15, 20, along_is_height=False, mark="wave")
    assert large == again
    along, across = large
    assert along > 100 and across > 50
    assert along > small[0] * 2 and across > small[1] * 2
    # Taller than the default tick, because the type is the larger of the two.
    assert across > 15 * 1.15
