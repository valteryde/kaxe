"""
PDF export tests for 2D plots and grids.
"""

import sys
import tempfile
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import kaxe
from runner import unit

try:
    import reportlab  # noqa: F401
except ImportError:
    reportlab = None


def _skip_without_reportlab():
    if reportlab is None:
        return True
    return False


def _is_pdf(data: bytes) -> bool:
    return data.startswith(b"%PDF")


@unit()
def test_pdf_smoke():
    if _skip_without_reportlab():
        return

    plot = kaxe.Plot([-5, 5, -5, 5])
    plot.add(kaxe.Function2D(lambda x: x**2 - 4))
    plot.showProgressBar = False
    plot.printDebugInfo = False

    buf = BytesIO()
    plot.save(buf, format="pdf")
    data = buf.getvalue()
    assert _is_pdf(data)
    assert len(data) > 1000


@unit()
def test_pdf_with_math_title():
    if _skip_without_reportlab():
        return

    plot = kaxe.Plot([-5, 5, -5, 5])
    plot.add(kaxe.Function2D(lambda x: x**2))
    plot.style(title="Parabola $y=x^2$")
    plot.showProgressBar = False
    plot.printDebugInfo = False

    buf = BytesIO()
    plot.save(buf, format="pdf")
    data = buf.getvalue()
    assert _is_pdf(data)
    assert len(data) > 1000


@unit()
def test_pdf_infer_format_extension():
    if _skip_without_reportlab():
        return

    plot = kaxe.Plot([-3, 3, -3, 3])
    plot.add(kaxe.Function2D(lambda x: x))
    plot.showProgressBar = False
    plot.printDebugInfo = False

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        path = tmp.name

    try:
        plot.save(path)
        data = Path(path).read_bytes()
        assert _is_pdf(data)
    finally:
        Path(path).unlink(missing_ok=True)


@unit()
def test_pdf_infer_format_explicit():
    if _skip_without_reportlab():
        return

    plot = kaxe.Plot([-3, 3, -3, 3])
    plot.add(kaxe.Function2D(lambda x: x))
    plot.showProgressBar = False
    plot.printDebugInfo = False

    buf = BytesIO()
    plot.save(buf, format="pdf")
    assert _is_pdf(buf.getvalue())


def _make_plot():
    plot = kaxe.Plot([-3, 3, -3, 3])
    plot.add(kaxe.Function2D(lambda x: x**2 - 2))
    plot.showProgressBar = False
    plot.printDebugInfo = False
    return plot


def _make_grid_2x2():
    grid = kaxe.Grid()
    grid.style(width=1200, height=1200)
    grid.showProgressBar = False
    grid.printDebugInfo = False
    p1, p2, p3, p4 = _make_plot(), _make_plot(), _make_plot(), _make_plot()
    grid.addRow(p1, p2)
    grid.addRow(p3, p4)
    return grid


@unit()
def test_pdf_grid_2x2():
    if _skip_without_reportlab():
        return

    grid = _make_grid_2x2()
    buf = BytesIO()
    grid.save(buf, format="pdf")
    data = buf.getvalue()
    assert _is_pdf(data)
    assert len(data) > 1000


def _plot_with_colorscale():
    plot = kaxe.BoxedPlot([0, 10, 0, 10])
    plot.add(kaxe.Function2D(lambda x: x))
    plot.add(kaxe.ColorScale(1, 8, title="Boosters"))
    plot.showProgressBar = False
    plot.printDebugInfo = False
    return plot


def _pdf_has_inline_image(data: bytes) -> bool:
    """True when a decoded page stream contains a ReportLab inline image."""
    if b"BI /W" in data:
        return True
    import re
    import zlib

    from reportlab.lib.rl_accel import asciiBase85Decode

    pattern = rb"/Filter \[ /ASCII85Decode /FlateDecode \] /Length (\d+)\s*>>\s*stream\s*"
    for match in re.finditer(pattern, data):
        start = match.end()
        raw = data[start:start + int(match.group(1))]
        try:
            decoded = zlib.decompress(asciiBase85Decode(raw))
        except Exception:
            continue
        if b"BI /W" in decoded:
            return True
    return False


@unit()
def test_pdf_colorscale():
    if _skip_without_reportlab():
        return

    buf = BytesIO()
    _plot_with_colorscale().save(buf, format="pdf")
    data = buf.getvalue()
    assert _is_pdf(data)
    assert _pdf_has_inline_image(data)


@unit()
def test_pdf_grid_colorscale():
    if _skip_without_reportlab():
        return

    grid = kaxe.Grid()
    grid.style(width=800, height=400)
    grid.showProgressBar = False
    grid.printDebugInfo = False
    grid.addRow(_plot_with_colorscale())

    buf = BytesIO()
    grid.save(buf, format="pdf")
    data = buf.getvalue()
    assert _is_pdf(data)
    assert _pdf_has_inline_image(data)


@unit()
def test_pdf_rotated_axis_title():
    if _skip_without_reportlab():
        return

    plot = kaxe.Plot([0, 8, 0, 60])
    plot.add(kaxe.Function2D(lambda x: 40 if x > 0.7 else 0))
    plot.title(None, "$\\omega_{mech}$ [rad/s]")
    plot.style(fontSize=40)
    plot.showProgressBar = False
    plot.printDebugInfo = False

    buf = BytesIO()
    plot.save(buf, format="pdf")
    data = buf.getvalue()
    assert _is_pdf(data)
    assert len(data) > 1000


@unit()
def test_pdf_group_transform_keeps_tick_labels_on_page():
    if _skip_without_reportlab():
        return

    from kaxe.core import svg_pdf

    height = 2312
    matrix = svg_pdf._parse_transform("translate(263.84,2091.0)")
    transform = svg_pdf._matrix_to_reportlab_transform(matrix, height, nested=False)
    local_x, local_y = 16.0, -52.0
    rl_x = transform[0] * local_x + transform[2] * local_y + transform[4]
    rl_y = transform[1] * local_x + transform[3] * local_y + transform[5]
    assert 0 <= rl_x <= 3000
    assert 0 <= rl_y <= height


@unit()
def test_pdf_missing_reportlab_raises():
    from kaxe.core import svg_pdf

    original = svg_pdf._require_reportlab

    def _fail():
        raise ImportError(svg_pdf._PDF_INSTALL_HINT)

    svg_pdf._require_reportlab = _fail
    try:
        plot = kaxe.Plot([-3, 3, -3, 3])
        plot.add(kaxe.Function2D(lambda x: x))
        plot.showProgressBar = False
        plot.printDebugInfo = False

        try:
            plot.save(BytesIO(), format="pdf")
            assert False, "expected ImportError"
        except ImportError as exc:
            assert "kaxe[pdf]" in str(exc)
    finally:
        svg_pdf._require_reportlab = original


def _walk_shapes(shapes):
    for shape in shapes:
        yield shape
        contents = getattr(shape, "contents", None)
        if contents:
            yield from _walk_shapes(contents)


def _decoded_pdf_streams(data: bytes) -> bytes:
    import re
    import zlib

    from reportlab.lib.rl_accel import asciiBase85Decode

    chunks = [data]
    pattern = rb"/Filter \[ /ASCII85Decode /FlateDecode \] /Length (\d+)\s*>>\s*stream\s*"
    for match in re.finditer(pattern, data):
        start = match.end()
        raw = data[start:start + int(match.group(1))]
        try:
            chunks.append(zlib.decompress(asciiBase85Decode(raw)))
        except Exception:
            continue
    return b"\n".join(chunks)


@unit()
def test_pdf_polyline_uses_round_caps_and_joins():
    if _skip_without_reportlab():
        return

    from reportlab.graphics.shapes import PolyLine

    from kaxe.core.svg import SvgDocument
    from kaxe.core.svg_pdf import _PdfBuilder

    doc = SvgDocument((80, 40))
    doc.add_polyline(
        [(2, 4), (20, 30), (40, 6), (70, 28)],
        (20, 40, 180, 255),
        6,
    )
    drawing = _PdfBuilder(doc.width, doc.height).build(doc._elements)
    polylines = [s for s in _walk_shapes(drawing.contents) if isinstance(s, PolyLine)]
    assert len(polylines) == 1
    assert polylines[0].strokeLineJoin == 1
    assert polylines[0].strokeLineCap == 1


@unit()
def test_pdf_clip_path_uses_the_svg_rect():
    if _skip_without_reportlab():
        return

    from reportlab.graphics.shapes import Group, Path

    from kaxe.core.svg import SvgDocument
    from kaxe.core.svg_pdf import _PdfBuilder, _svg_clip_rects

    doc = SvgDocument((100, 100))
    doc.add_polyline([(-10, 15), (50, 15)], (0, 0, 0, 255), 4, clip_box=[0, 0, 40, 30])
    drawing = _PdfBuilder(doc.width, doc.height, _svg_clip_rects(doc)).build(doc._elements)
    groups = [s for s in drawing.contents if isinstance(s, Group)]
    assert len(groups) == 1
    clip = groups[0].contents[0]
    assert isinstance(clip, Path)
    assert clip.isClipPath == 1
    ys = clip.points[1::2]
    assert -70 in ys or any(abs(y - -70) < 1e-6 for y in ys)
    assert any(abs(y - -100) < 1e-6 for y in ys)


@unit()
def test_pdf_rebuild_registers_clip_paths_from_defs():
    if _skip_without_reportlab():
        return

    import xml.etree.ElementTree as ET

    from reportlab.graphics.shapes import Group, Path

    from kaxe.core.svg_pdf import _PdfBuilder

    svg = """<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100">
      <defs><clipPath id="c"><rect x="0" y="70" width="40" height="30"/></clipPath></defs>
      <g clip-path="url(#c)">
        <polyline points="-10,85 50,85" fill="none" stroke="rgb(0,0,0)" stroke-width="4"
                  stroke-linecap="round" stroke-linejoin="round"/>
      </g>
    </svg>"""
    root = ET.fromstring(svg)
    drawing = _PdfBuilder(100, 100).build(list(root))
    groups = [s for s in drawing.contents if isinstance(s, Group)]
    assert len(groups) == 1
    assert isinstance(groups[0].contents[0], Path)
    assert groups[0].contents[0].isClipPath == 1


@unit()
def test_pdf_opaque_fill_uses_nonzero_rule_and_seals_the_edge():
    if _skip_without_reportlab():
        return

    from reportlab.graphics.shapes import Polygon, Rect
    from reportlab.pdfgen.canvas import FILL_NON_ZERO

    from kaxe.core.svg import SvgDocument
    from kaxe.core.svg_pdf import _PdfBuilder, document_to_pdf

    doc = SvgDocument((100, 100))
    doc.add_polygon(
        [(0, 0), (10, 0), (12, 4), (10, 8), (0, 8), (2, 4)],
        (200, 30, 40, 255),
    )
    doc.add_polygon([(0, 20), (6, 20), (3, 28)], (200, 30, 40, 255))
    doc.add_polygon(
        [(20, 20), (28, 20), (30, 24), (28, 28), (20, 28), (22, 24)],
        (200, 30, 40, 120),
    )
    doc.add_rect(0, 100, 100, 100, (255, 255, 255, 255))
    doc.add_rect(40, 40, 20, 16, (10, 80, 40, 255))
    doc.add_rect(70, 20, 4, 4, (10, 80, 40, 255))

    drawing = _PdfBuilder(doc.width, doc.height).build(doc._elements)
    polygons = [s for s in _walk_shapes(drawing.contents) if isinstance(s, Polygon)]
    rects = [s for s in _walk_shapes(drawing.contents) if isinstance(s, Rect)]
    assert len(polygons) == 3
    assert all(poly.fillMode == FILL_NON_ZERO for poly in polygons)

    sealed, marker, faded = polygons
    assert sealed.strokeWidth == 1.0
    assert sealed.strokeLineJoin == 1
    assert sealed.strokeLineCap == 1
    assert sealed.strokeColor == sealed.fillColor
    assert marker.strokeColor is None
    assert faded.strokeColor is None

    background, block, tiny = rects
    assert background.strokeColor is None
    assert block.strokeWidth == 1.0
    assert block.strokeLineJoin == 1
    assert tiny.strokeColor is None

    streams = _decoded_pdf_streams(document_to_pdf(doc))
    assert b"1 j" in streams
    assert b"1 J" in streams
    assert b" B\n" in streams or streams.rstrip().endswith(b" B") or b" B" in streams
    assert b"f*" not in streams


@unit()
def test_pdf_closed_path_does_not_retrace_the_closing_edge():
    if _skip_without_reportlab():
        return

    from reportlab.graphics.shapes import Path

    from kaxe.core.svg import SvgDocument
    from kaxe.core.svg_pdf import _PdfBuilder

    doc = SvgDocument((80, 80))
    doc.add_element(
        "path",
        {"d": "M 10,10 L 40,10 L 25,40 Z", "fill": "rgb(10,20,30)"},
    )
    drawing = _PdfBuilder(doc.width, doc.height).build(doc._elements)
    paths = [s for s in _walk_shapes(drawing.contents) if isinstance(s, Path)]
    assert len(paths) == 1
    # move, line, line, close. A line back to the start is a second edge.
    assert paths[0].operators == [0, 1, 1, 3]


@unit()
def test_circular_arc_is_cubic_and_stays_on_the_circle():
    import math

    from kaxe.core.svg_pdf import _circular_arc_cubics

    # sweep=0 is the quarter circle around (100, 100). sweep=1 is the other
    # circle through the same endpoints; both must stay on a radius-50 arc.
    curves = _circular_arc_cubics(150, 100, 100, 50, 50, False, False)
    assert len(curves) == 1
    c1x, c1y, c2x, c2y, ex, ey = curves[0]
    assert abs(ex - 100) < 1e-6
    assert abs(ey - 50) < 1e-6

    def bezier(t, p0, p1, p2, p3):
        u = 1 - t
        return u ** 3 * p0 + 3 * u ** 2 * t * p1 + 3 * u * t ** 2 * p2 + t ** 3 * p3

    mid_x = bezier(0.5, 150, c1x, c2x, ex)
    mid_y = bezier(0.5, 100, c1y, c2y, ey)
    assert abs(math.hypot(mid_x - 100, mid_y - 100) - 50) < 0.2

    if _skip_without_reportlab():
        return

    from reportlab.graphics.shapes import Path

    from kaxe.core.svg import SvgDocument
    from kaxe.core.svg_pdf import _PdfBuilder

    doc = SvgDocument((200, 200))
    doc.add_element(
        "path",
        {
            "d": "M 100,100 L 150,100 A 50,50 0 0,1 100,50 Z",
            "fill": "rgb(180,40,40)",
        },
    )
    drawing = _PdfBuilder(doc.width, doc.height).build(doc._elements)
    paths = [s for s in _walk_shapes(drawing.contents) if isinstance(s, Path)]
    assert len(paths) == 1
    assert 2 in paths[0].operators
    assert paths[0].operators[-1] == 3


@unit()
def test_pie_wedge_arc_follows_the_circle():
    """Pillow wedges stay on their circle, including slices past 180 degrees."""
    import math
    import re

    from kaxe.core.svg import SvgDocument
    from kaxe.core.svg_pdf import _circular_arc_cubics

    def bezier(t, p0, p1, p2, p3):
        u = 1 - t
        return u ** 3 * p0 + 3 * u ** 2 * t * p1 + 3 * u * t ** 2 * p2 + t ** 3 * p3

    def pillow_point(deg):
        rad = math.radians(deg)
        return 100 + 50 * math.cos(rad), 100 + 50 * math.sin(rad)

    # Arc.drawSvg passes these angles for a quarter turn and a three-quarter turn.
    for start, end in ((-90, 0), (-270, 0)):
        doc = SvgDocument((200, 200))
        doc.add_arc_wedge(100, 100, 50, start, end, (180, 40, 40, 255))
        path = doc._elements[-1].attrib["d"]
        numbers = [float(n) for n in re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", path)]
        x0, y0 = numbers[2], numbers[3]
        large, sweep = int(numbers[7]), int(numbers[8])
        x1, y1 = numbers[9], numbers[10]
        delta = (end - start) % 360
        assert (large, sweep) == ((1 if delta > 180 else 0), 1)
        curves = _circular_arc_cubics(x0, y0, x1, y1, 50, bool(large), bool(sweep))
        expect = pillow_point(start + delta / 2)
        start_pt = (x0, y0)
        closest = 1e9
        for c1x, c1y, c2x, c2y, ex, ey in curves:
            mid_x = bezier(0.5, start_pt[0], c1x, c2x, ex)
            mid_y = bezier(0.5, start_pt[1], c1y, c2y, ey)
            assert abs(math.hypot(mid_x - 100, mid_y - 100) - 50) < 0.3, (start, end)
            closest = min(closest, math.hypot(mid_x - expect[0], mid_y - expect[1]))
            start_pt = (ex, ey)
        assert closest < 1.0, (start, end, closest)

    doc = SvgDocument((200, 200))
    doc.add_arc_wedge(100, 100, 50, -360, 0, (180, 40, 40, 255))
    path = doc._elements[-1].attrib["d"]
    assert path.count("A ") == 2
    arcs = [
        [float(n) for n in re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", part)]
        for part in path.split("A ")[1:]
    ]
    # Each semicircle is rx, ry, phi, large, sweep, x, y.
    covered = []
    start_pt = pillow_point(-360)
    for nums in arcs:
        assert nums[3] == 0 and nums[4] == 1
        end = (nums[5], nums[6])
        curves = _circular_arc_cubics(start_pt[0], start_pt[1], end[0], end[1], 50, False, True)
        point = start_pt
        for c1x, c1y, c2x, c2y, ex, ey in curves:
            mid = (bezier(0.5, point[0], c1x, c2x, ex), bezier(0.5, point[1], c1y, c2y, ey))
            covered.append(mid)
            covered.append((ex, ey))
            assert abs(math.hypot(mid[0] - 100, mid[1] - 100) - 50) < 0.3
            point = (ex, ey)
        start_pt = end
    # The two halves together pass the top, bottom, left, and right of the circle.
    for deg in (0, 90, 180, 270):
        expect = pillow_point(deg)
        assert min(math.hypot(p[0] - expect[0], p[1] - expect[1]) for p in covered) < 2
