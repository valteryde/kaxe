"""Vector contours are stroked polylines, not a circle per grid hit."""

import re
import sys
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "src"))

import kaxe
from kaxe.core.svg import SvgDocument
from kaxe.objects.d2.equation import (
    _douglas_peucker,
    _point_near_runs,
    _split_contour_pixels,
    _thin_grid,
    _trace_centerlines,
)
from runner import unit

try:
    import reportlab  # noqa: F401
except ImportError:
    reportlab = None


def _local(tag):
    return tag.split("}")[-1] if "}" in tag else tag


def _paint_size(plot):
    return (
        plot.width + plot.padding[0] + plot.padding[2],
        plot.height + plot.padding[1] + plot.padding[3],
    )


def _path_runs(d, height):
    runs = []
    current = []
    for match in re.finditer(r"([MLZ])\s*([^MLZ]*)", d):
        kind = match.group(1)
        if kind == "Z":
            if current:
                current.append(current[0])
            continue
        nums = [float(n) for n in re.split(r"[\s,]+", match.group(2).strip()) if n]
        points = [
            (nums[i], height - nums[i + 1])
            for i in range(0, len(nums) - 1, 2)
        ]
        if kind == "M":
            if current:
                runs.append(current)
            current = points
        else:
            current.extend(points)
    if current:
        runs.append(current)
    return runs


def _path_vertices(d, height):
    return [point for run in _path_runs(d, height) for point in run]


def _bake_circle(width=700, height=520):
    plot = kaxe.Plot([-3, 3, -3, 3])
    plot.style(width=width, height=height)
    plot.showProgressBar = False
    plot.printDebugInfo = False
    eq = kaxe.Equation(
        lambda x, y: x * x + y * y,
        lambda x, y: 4,
        color=(20, 40, 200, 255),
        width=2,
    )
    plot.add(eq)
    plot.__bake__()
    return plot, eq


@unit()
def test_douglas_peucker_drops_collinear_points_and_keeps_corners():
    line = [(i, 0) for i in range(20)]
    assert _douglas_peucker(line, 0.5) == [(0, 0), (19, 0)]

    corner = [(0, 0), (5, 0), (5, 5)]
    assert _douglas_peucker(corner, 0.5) == corner


@unit()
def test_split_contour_pixels_cuts_gaps_and_rejoins_a_ring():
    open_chain = [(0, 0), (1, 0), None, (3, 0), (4, 0)]
    runs, isolated = _split_contour_pixels(open_chain, False)
    assert isolated == []
    assert runs == [[(0, 0), (1, 0)], [(3, 0), (4, 0)]]

    ring = [(0, 0), (1, 0), None, (3, 1), (0, 0)]
    runs, isolated = _split_contour_pixels(ring, True)
    assert isolated == []
    assert runs == [[(3, 1), (0, 0), (1, 0)]]


@unit()
def test_thin_grid_collapses_a_band_to_one_centerline():
    band = {(x, y) for x in range(40) for y in range(3)}
    skeleton = _thin_grid(band)
    assert skeleton
    assert all(y == 1 for _x, y in skeleton)
    assert len(skeleton) < len(band) / 2

    chains = [chain for chain in _trace_centerlines(skeleton) if len(chain) > 4]
    assert len(chains) == 1
    assert chains[0][0] != chains[0][-1]


@unit()
def test_equation_svg_is_one_round_stroked_path():
    plot, eq = _bake_circle()
    doc = SvgDocument(_paint_size(plot))
    eq.draw(doc)

    paths = [el for el in doc._elements if _local(el.tag) == "path"]
    circles = [el for el in doc._elements if _local(el.tag) == "circle"]
    assert len(paths) == 1
    assert len(circles) < 30
    assert len(eq.dots) > 1000

    path = paths[0]
    assert path.get("fill") == "none"
    assert path.get("stroke-linecap") == "round"
    assert path.get("stroke-linejoin") == "round"
    assert float(path.get("stroke-width")) >= 2 * eq.dots[0].radius
    d = path.get("d")
    assert d.count("M") == 1
    assert d.count("Z") == 1
    assert "." not in d
    vertices = _path_vertices(d, doc.height)
    assert len(vertices) < len(eq.dots) / 4
    positions = {(float(c.x), float(c.y)) for c in eq.dots}
    assert vertices
    assert all(vertex in positions for vertex in vertices)


@unit()
def test_equation_vector_hides_dots_and_follows_push():
    plot, eq = _bake_circle()
    doc = SvgDocument(_paint_size(plot))
    eq.draw(doc)
    d = next(el.get("d") for el in doc._elements if _local(el.tag) == "path")
    before = _path_vertices(d, doc.height)
    moved = (before[0][0] + 12, before[0][1] - 4)

    eq.push(12, -4)
    doc = SvgDocument(_paint_size(plot))
    eq.draw(doc)
    d = next(el.get("d") for el in doc._elements if _local(el.tag) == "path")
    after = _path_vertices(d, doc.height)
    assert moved in after

    target = after[len(after) // 2]
    for circles in eq._circles_at.values():
        for circle in circles:
            if abs(circle.x - target[0]) < 0.1 and abs(circle.y - target[1]) < 0.1:
                circle.hide()

    doc = SvgDocument(_paint_size(plot))
    eq.draw(doc)
    d = next(el.get("d") for el in doc._elements if _local(el.tag) == "path")
    hidden_draw = _path_vertices(d, doc.height)
    assert target not in hidden_draw


@unit()
def test_hyperbola_stroke_reaches_dots_at_the_window():
    """A branch cut by the frame keeps its tapered end in the stroke."""
    plot = kaxe.Plot([-3, 3, -3, 3])
    plot.style(width=360, height=360)
    plot.showProgressBar = False
    plot.printDebugInfo = False
    eq = kaxe.Equation(
        lambda x, y: x * x - y * y,
        lambda x, y: 1,
        color=(0, 0, 0, 255),
        width=2,
    )
    plot.add(eq)
    plot.__bake__()

    doc = SvgDocument(_paint_size(plot))
    eq.draw(doc)
    paths = [el for el in doc._elements if _local(el.tag) == "path"]
    circles = [el for el in doc._elements if _local(el.tag) == "circle"]
    assert len(paths) == 1
    assert len(circles) < 5
    path = paths[0]
    runs = _path_runs(path.get("d"), doc.height)
    assert len(runs) == 2
    radius = float(path.get("stroke-width")) / 2
    outside = [
        dot
        for dot in eq.dots
        if not dot.__hidden__ and not _point_near_runs((dot.x, dot.y), runs, radius)
    ]
    assert not outside
    left = min(dot.x for dot in eq.dots)
    assert min(x for run in runs for x, _y in run) <= left + 1


@unit()
def test_contour_pdf_stays_a_small_vector_file():
    if reportlab is None:
        return

    from reportlab.graphics.shapes import Circle, Path

    from kaxe.core.svg_pdf import _PdfBuilder

    plot = kaxe.Plot([-4, 4, -3, 3])
    plot.style(width=1200, height=900)
    plot.showProgressBar = False
    plot.printDebugInfo = False
    contour = kaxe.Contour(
        lambda x, y: x * x + y * y,
        a=1,
        b=12,
        steps=8,
        label=False,
        lineThickness=2,
    )
    plot.add(contour)
    plot.__bake__()

    doc = SvgDocument(_paint_size(plot))
    contour.draw(doc)
    dots = sum(len(eq.dots) for _z, eq in contour._Contour__equations)
    paths = [el for el in doc._elements if _local(el.tag) == "path"]
    assert dots > 8000
    assert len(paths) == 8

    drawing = _PdfBuilder(doc.width, doc.height).build(doc._elements)
    pdf_paths = [shape for shape in drawing.contents if isinstance(shape, Path)]
    pdf_circles = [shape for shape in drawing.contents if isinstance(shape, Circle)]
    assert len(pdf_paths) == 8
    assert len(pdf_circles) < 50
    assert all(shape.strokeLineCap == 1 and shape.strokeLineJoin == 1 for shape in pdf_paths)
    assert all(shape.fillColor is None for shape in pdf_paths)
    assert sum(len(shape.points) for shape in pdf_paths) < dots / 2

    pdf = doc.to_pdf(BytesIO())
    assert pdf.startswith(b"%PDF")
    assert len(pdf) < 200_000
