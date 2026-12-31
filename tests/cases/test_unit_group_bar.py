"""Regression tests for missing series in grouped bar charts."""

from io import BytesIO

import kaxe
from kaxe.core.palette import DEFAULT_SERIES_COLORS
from kaxe.core.shapes import Rectangle
from kaxe.core.text import Text
from runner import unit


def _render_colors(chart):
    chart.style(width=480, height=320, fontSize=16)
    chart.save(BytesIO())
    return [obj.color for obj in chart.barbatch.objects if isinstance(obj, Rectangle)]


@unit()
def test_group_bar_skips_missing_bar_but_keeps_series_color():
    first, _, third = DEFAULT_SERIES_COLORS[:3]
    for rotate in (False, True):
        chart = kaxe.GroupBar(rotate=rotate)
        chart.add("A", [6.4, None, 1])
        assert _render_colors(chart) == [first, third]


@unit()
def test_group_bar_sparse_groups_match_legend_colors():
    first, second, third = DEFAULT_SERIES_COLORS[:3]
    for rotate in (False, True):
        chart = kaxe.GroupBar(rotate=rotate)
        chart.add("A", [6.4, None, 1])
        chart.add("B", [None, 2, 3])
        chart.legends("First", "Second", "Third")
        assert _render_colors(chart) == [first, third, second, third]
        assert [item.legendColor for item in chart.legendbox.others] == [first, second, third]


@unit()
def test_group_bar_push_markers_uses_only_present_values():
    def label_positions(rotate, positive, negative):
        chart = kaxe.GroupBar(rotate=rotate, pushMarkers=True)
        chart.add("Full", [5.5, 2, 1])
        chart.add("A", positive)
        chart.add("B", negative)
        _render_colors(chart)
        axis = 0 if rotate else 1
        return [obj.getCenterPos()[axis] for obj in chart.barbatch.objects if isinstance(obj, Text)]

    for rotate in (False, True):
        expected = label_positions(rotate, [6.4, 1], [-2, -4])
        assert expected[1] > expected[2]
        assert label_positions(rotate, [6.4, None, 1], [None, -2, -4]) == expected
        assert label_positions(rotate, [None, 6.4, 1], [-2, None, -4]) == expected


@unit()
def test_stacked_bar_keeps_zero_and_sums_values():
    for rotate in (False, True):
        chart = kaxe.Bar(rotate=rotate, pushMarkers=True)
        chart.add("A", [3, 0, 2])
        assert _render_colors(chart) == DEFAULT_SERIES_COLORS[:3]
        assert (chart.axis.startNumber, chart.axis.endNumber) == (0, 5)
