"""Area fills follow the curve instead of doubling back through each sample."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "src"))

from kaxe.objects.d2.function import _polygons_under_curve
from runner import unit


def _segments(samples):
    segments = []
    for i in range(1, len(samples)):
        current = samples[i]
        previous = samples[i - 1]
        segments.append((current[1] > 0, current, previous))
    return segments


def _curve_part(ring, axis=0.0):
    """Points along the curve, before the edge that walks back on the axis."""
    curve = []
    for point in ring:
        if (
            curve
            and abs(point[1] - axis) <= 1e-6
            and abs(curve[-1][1] - axis) <= 1e-6
        ):
            break
        curve.append(point)
    return curve


def _xs_do_not_reverse(points):
    for i in range(1, len(points)):
        assert points[i][0] + 1e-6 >= points[i - 1][0], points


@unit()
def test_area_polygon_follows_the_curve_forward():
    samples = [(0, 4), (1, 6), (2, 3), (3, 5)]
    polygons = _polygons_under_curve(_segments(samples), 0)
    assert len(polygons) == 1, polygons
    curve = _curve_part(polygons[0])
    above = [p for p in curve if abs(p[1]) > 1e-6]
    assert above == samples, curve
    _xs_do_not_reverse(curve)
    assert all(p[1] >= -1e-6 for p in polygons[0])


@unit()
def test_area_polygon_splits_where_the_curve_crosses_the_axis():
    """A crossing becomes two simple polygons that meet on the axis.

    Doubling back through the previous sample (the old outline) makes an
    even-odd fill open a crack, and a sparse series turns into spikes.
    """
    samples = [(0, 2), (1, 2), (2, -2), (3, -2)]
    polygons = _polygons_under_curve(_segments(samples), 0)
    assert len(polygons) == 2

    above, below = polygons
    assert all(p[1] >= -1e-6 for p in above)
    assert all(p[1] <= 1e-6 for p in below)
    _xs_do_not_reverse(_curve_part(above))
    _xs_do_not_reverse(_curve_part(below))

    shared = [p for p in above if any(abs(p[0] - q[0]) < 1e-6 and abs(p[1] - q[1]) < 1e-6 for q in below)]
    assert any(abs(p[0] - 1.5) < 1e-6 and abs(p[1]) < 1e-6 for p in shared)


@unit()
def test_area_polygon_touching_the_axis_does_not_spike_through_it():
    samples = [(0, 2), (1, 0), (2, 3)]
    polygons = _polygons_under_curve(_segments(samples), 0)
    assert len(polygons) == 2
    assert all(p[1] >= -1e-6 for ring in polygons for p in ring)
    assert any(abs(p[0] - 1) < 1e-6 and abs(p[1]) < 1e-6 for ring in polygons for p in ring)
