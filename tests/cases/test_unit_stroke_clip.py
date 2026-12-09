"""Unit tests for polyline clipping and round-join strokes."""

import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "src"))

from kaxe.core.shapes import LineSegment
from kaxe.core.stroke import clip_polyline_to_rect, draw_polyline, split_dashes
from kaxe.core.svg import SvgDocument
from runner import unit


def _close(a, b, eps=1e-6):
    return abs(a[0] - b[0]) <= eps and abs(a[1] - b[1]) <= eps


@unit()
def test_clip_segment_ends_on_the_crossed_edge():
    """A segment that leaves through the right edge is trimmed to that edge."""
    box = (0, 0, 40, 30)
    subpaths = clip_polyline_to_rect([(-10, 15), (50, 15)], box)

    assert len(subpaths) == 1
    assert len(subpaths[0]) == 2
    assert _close(subpaths[0][0], (0, 15))
    assert _close(subpaths[0][1], (40, 15))


@unit()
def test_clip_spike_splits_and_does_not_snap_to_a_corner():
    """An excursion above the box becomes two subpaths that meet the top edge."""
    box = (0, 0, 80, 40)
    points = [(10, 10), (10, 100), (30, 100), (30, 10)]
    subpaths = clip_polyline_to_rect(points, box)

    assert len(subpaths) == 2
    assert _close(subpaths[0][0], (10, 10))
    assert _close(subpaths[0][-1], (10, 40))
    assert _close(subpaths[1][0], (30, 40))
    assert _close(subpaths[1][-1], (30, 10))
    for sub in subpaths:
        for x, y in sub:
            assert 0 <= x <= 80
            assert 0 <= y <= 40
            assert not (x == 0 and y == 40)
            assert not (x == 80 and y == 40)


@unit()
def test_clip_diagonal_follows_the_segment_not_the_corner():
    """A diagonal crossing the box is the true chord, not a clamp to the corner."""
    box = (0, 0, 40, 40)
    subpaths = clip_polyline_to_rect([(-10, 20), (20, -10)], box)

    assert len(subpaths) == 1
    assert _close(subpaths[0][0], (0, 10))
    assert _close(subpaths[0][1], (10, 0))
    assert not _close(subpaths[0][0], (0, 0))
    assert not _close(subpaths[0][1], (0, 0))


@unit()
def test_split_dashes_keeps_a_corner_inside_a_dash():
    """A vertex that falls inside a dash stays on that dash."""
    dashes = split_dashes([(0, 0), (0, 100), (100, 100)], 150)

    assert len(dashes) == 1
    assert _close(dashes[0][0], (0, 0))
    assert any(_close(p, (0, 100)) for p in dashes[0])
    assert dashes[0][-1][0] == 50
    assert dashes[0][-1][1] == 100


@unit()
def test_round_join_bends_without_bulging():
    """A 90 degree corner fills the round bend and stays within half the width."""
    img = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
    # Vertical up the image (y grows downward), then right.
    draw_polyline(img, [(40, 10), (40, 40), (70, 40)], (200, 80, 20, 255), 10)

    # Exterior of the corner, inside the round join (closer than width/2).
    bend = img.getpixel((37, 42))
    assert bend[3] > 200, bend

    # Farther than width/2 from the centerline: the corner must not bulge.
    bulge = img.getpixel((32, 48))
    assert bulge[3] == 0, bulge

    # Straight run stays the requested width.
    on_line = img.getpixel((55, 40))
    assert on_line[3] > 200, on_line
    beside = img.getpixel((55, 48))
    assert beside[3] == 0, beside


@unit()
def test_stroke_clip_box_keeps_outside_pixels():
    """Stroke coverage past the clip rectangle is not painted."""
    img = Image.new("RGBA", (120, 100), (0, 0, 0, 0))
    # width 20 would reach y=80 without the mask; the box stops at y=75.
    draw_polyline(
        img,
        [(10, 70), (110, 70)],
        (200, 80, 20, 255),
        20,
        clip_box=(0, 0, 80, 75),
    )

    inside = img.getpixel((40, 72))
    assert inside[3] > 200, inside

    spilled_vertically = img.getpixel((40, 78))
    assert spilled_vertically[3] == 0, spilled_vertically

    spilled_horizontally = img.getpixel((95, 70))
    assert spilled_horizontally[3] == 0, spilled_horizontally


@unit()
def test_linesegment_draws_two_points_and_svg_clips():
    """A two-point polyline is drawn, and SVG uses the same edge clip."""
    img = Image.new("RGBA", (40, 20), (0, 0, 0, 0))
    segment = LineSegment([(2, 5), (30, 5)], color=(255, 0, 0, 255), width=4)
    segment.drawPillow(img)
    # y-up 5 on a height-20 surface lands on image row 15.
    assert img.getpixel((15, 15))[3] > 200

    clipped = LineSegment(
        [(-10, 10), (50, 10)],
        color=(0, 0, 0, 255),
        width=4,
        clip_box=[0, 0, 40, 30],
    )
    doc = SvgDocument((80, 40))
    clipped.drawSvg(doc)
    xml = doc.serialize()
    assert "clip-path" in xml
    assert "stroke-linejoin" in xml
    assert "-10" not in xml
    assert "0.0,30.0" in xml or "0,30" in xml
