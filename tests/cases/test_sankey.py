"""
Tests for Sankey chart layout, styling, vector Path rendering, PNG/SVG/PDF export, and Grid integration.
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import kaxe
from kaxe.core import shapes
from kaxe.core.svg import parse_svg_root
from kaxe.core.svg_pdf import _PdfBuilder
from runner import idempotent, sanity, smoke, unit

try:
    import reportlab  # noqa: F401
except ImportError:
    reportlab = None


def _new_sankey(*args, **kwargs) -> kaxe.Sankey:
    chart = kaxe.Sankey(*args, **kwargs)
    chart.showProgressBar = False
    chart.printDebugInfo = False
    return chart


@smoke()
@sanity()
@idempotent()
def test_sankey_chart():
    """Multi-stage Sankey diagram with stage headers and formatted values."""
    chart = _new_sankey()
    chart.add("Coal", "Power", 40)
    chart.add("Gas", "Power", 25)
    chart.add("Gas", "Heating", 15)
    chart.add("Solar", "Power", 20)
    chart.add("Power", "Industry", 50)
    chart.add("Power", "Homes", 30)
    chart.add("Power", "Losses", 5)
    chart.add("Heating", "Homes", 15)
    chart.title("Energy Balance", stages=["Primary", "Conversion", "Sector"])
    chart.style(showValues=True)
    return chart


@smoke()
@sanity()
def test_sankey_inside_labels_and_legends():
    """Sankey with inside labels, node outlines, custom colors, and legend."""
    chart = _new_sankey(
        [
            ("Input A", "Mix", 30, {"legend": "Stream A", "color": "#E69F00"}),
            ("Input B", "Mix", 20, {"legend": "Stream B", "color": "#0072B2"}),
            ("Mix", "Product", 42),
            ("Mix", "Waste", 8),
        ]
    )
    chart.node("Mix", color="#222222", label="Reactor")
    chart.style(
        nodeWidth=320,
        nodeOutlineWidth=3,
        labelPosition="inside",
        showValues=True,
        showLinkValues=True,
    )
    chart.title("Process Flow")
    return chart


@unit()
def test_sankey_top_level_export_and_project_guard():
    assert hasattr(kaxe, "Sankey")
    assert hasattr(kaxe.chart, "Sankey")
    chart = _new_sankey()
    chart.add("A", "B", 10)
    try:
        kaxe.save_project(chart, BytesIO())
        assert False, "expected NotImplementedError"
    except NotImplementedError as exc:
        assert "Sankey" in str(exc)


@unit()
def test_sankey_validation_rejects_cycles_self_loops_and_bad_values():
    chart = _new_sankey()
    for bad in (-1, float("nan"), float("inf"), True, "10"):
        try:
            chart.add("A", "B", bad)
            assert False, f"expected ValueError for {bad!r}"
        except ValueError:
            pass

    try:
        chart.add("A", "A", 5)
        assert False, "expected ValueError for self-loop"
    except ValueError:
        pass

    cyclic = _new_sankey([("A", "B", 10), ("B", "C", 10), ("C", "A", 5)])
    try:
        cyclic.__bake__()
        assert False, "expected ValueError for cyclic graph"
    except ValueError as exc:
        assert "cycle" in str(exc).lower()

    pinned_conflict = _new_sankey([("A", "B", 10)])
    pinned_conflict.node("A", layer=2)
    pinned_conflict.node("B", layer=1)
    try:
        pinned_conflict.__bake__()
        assert False, "expected ValueError for pinned layer conflict"
    except ValueError as exc:
        assert "layer" in str(exc).lower()


@unit()
def test_sankey_layer_alignment_modes():
    # Diamond with a short branch A -> Sink to test justify vs left vs right
    def _build(align):
        c = _new_sankey(align=align)
        c.add("Start", "Mid1", 10)
        c.add("Mid1", "Mid2", 10)
        c.add("Mid2", "End", 10)
        c.add("Start", "ShortSink", 5)
        return c._resolve_layout()

    justify = _build("justify")
    left = _build("left")
    right = _build("right")

    assert justify["max_layer"] == 3
    assert justify["node_boxes"]["ShortSink"]["col"] == 3
    assert left["node_boxes"]["ShortSink"]["col"] == 1
    assert right["node_boxes"]["ShortSink"]["col"] == 3


@unit()
def test_sankey_crossing_reduction_and_explicit_order():
    # In insertion order: col 0 is [A, B], col 1 is [C, D], with A->D and B->C (crosses).
    # Auto sort should reorder col 1 so D aligns with A above C (or B above A).
    auto_chart = _new_sankey(sort="auto")
    auto_chart.add("A", "D", 20)
    auto_chart.add("B", "C", 20)
    layout_auto = auto_chart._resolve_layout()
    a_cy = layout_auto["node_boxes"]["A"]["cy"]
    b_cy = layout_auto["node_boxes"]["B"]["cy"]
    c_cy = layout_auto["node_boxes"]["C"]["cy"]
    d_cy = layout_auto["node_boxes"]["D"]["cy"]
    assert (a_cy - b_cy) * (d_cy - c_cy) > 0, "auto sort should remove 2x2 crossing"

    # Explicit sort="input" preserves insertion order in columns
    input_chart = _new_sankey(sort="input")
    input_chart.add("A", "C", 10)
    input_chart.add("A", "D", 30)
    layout_in = input_chart._resolve_layout()
    assert layout_in["columns"][1] == ["C", "D"]

    # Explicit node(order=...) overrides descending/input
    pinned = _new_sankey(sort="descending")
    pinned.add("A", "Small", 5)
    pinned.add("A", "Large", 50)
    pinned.node("Small", order=0)
    pinned.node("Large", order=1)
    assert pinned._resolve_layout()["columns"][1] == ["Small", "Large"]


@unit()
def test_sankey_non_conserving_and_edge_cases():
    # Empty chart bakes cleanly
    empty = _new_sankey()
    empty.title("Empty Sankey")
    img_empty = empty.__pillowPaint__() if empty.__bake__() or True else None
    assert img_empty.size[0] > 0 and img_empty.size[1] > 0

    # Zero-value link & non-conserving node (inflow != outflow) stay within node bounds
    chart = _new_sankey()
    chart.add("Src", "Hub", 60)
    chart.add("Hub", "Out1", 20)
    chart.add("Hub", "Out2", 10)
    chart.add("Hub", "ZeroOut", 0)
    layout = chart._resolve_layout()
    hub = layout["node_boxes"]["Hub"]
    for idx in (1, 2):
        port = layout["link_ports"][idx]
        assert hub["y0"] - 1e-6 <= port["y0_bot"] <= port["y0_top"] <= hub["y1"] + 1e-6
    chart.__bake__()
    assert chart.__pillowPaint__().size[0] > 0


@unit()
def test_sankey_idempotent_rebake_and_themes():
    chart = _new_sankey([("A", "B", 10), ("B", "C", 6), ("B", "D", 4)])
    chart.theme(kaxe.Themes.A4Mini)
    chart.adjust(0.6)

    buf1 = BytesIO()
    chart.save(buf1, format="png")

    # Simulate Grid reset and re-bake
    chart.padding = [0, 0, 0, 0]
    chart.resetAllPushed()
    chart.shapes = []
    chart.__included__ = []
    chart.__baked__ = False
    chart.__bakedImage__ = False

    buf2 = BytesIO()
    chart.save(buf2, format="png")
    assert buf1.getvalue() == buf2.getvalue()


@unit()
def test_sankey_svg_and_pdf_vectors():
    chart = _new_sankey([("Coal", "Grid", 30), ("Wind", "Grid", 20), ("Grid", "City", 50)])
    chart.title("Vector Sankey", stages=["Supply", "Network", "Use"])
    chart.style(linkColorMode="target", showValues=True, valueFormat="{:.0f} MW")

    svg_buf = BytesIO()
    chart.save(svg_buf, format="svg")
    svg_text = svg_buf.getvalue().decode("utf-8")
    root = parse_svg_root(svg_text)

    paths = [el.attrib.get("d", "") for el in root.iter() if el.tag.endswith("path")]
    rects = [el for el in root.iter() if el.tag.endswith("rect")]
    assert len(paths) == 3
    assert all("C " in d and "Z" in d for d in paths)
    assert len(rects) >= 4  # background + 4 nodes

    if reportlab is not None:
        from reportlab.graphics.shapes import Path as RlPath

        builder = _PdfBuilder(int(root.attrib["width"]), int(root.attrib["height"]))
        drawing = builder.build(list(root))
        rl_paths = [c for c in drawing.contents if isinstance(c, RlPath)]
        assert len(rl_paths) == 3
        assert all(2 in p.operators for p in rl_paths), "expected ReportLab curveTo (2) in Sankey ribbons"

        pdf_buf = BytesIO()
        chart.save(pdf_buf, format="pdf")
        pdf_data = pdf_buf.getvalue()
        assert pdf_data.startswith(b"%PDF")
        assert len(pdf_data) > 1000


@unit()
def test_sankey_grid_integration_png_svg_pdf():
    s1 = _new_sankey([("A", "B", 20), ("B", "C", 20)])
    s1.title("Flow 1")
    s2 = _new_sankey([("X", "Z", 15), ("Y", "Z", 25)])
    s2.title("Flow 2")

    grid = kaxe.Grid()
    grid.style(width=1600, height=700)
    grid.showProgressBar = False
    grid.printDebugInfo = False
    grid.addRow(s1, s2)

    png_buf = BytesIO()
    grid.save(png_buf, format="png")
    assert png_buf.getvalue().startswith(b"\x89PNG")

    svg_buf = BytesIO()
    grid.save(svg_buf, format="svg")
    root = parse_svg_root(svg_buf.getvalue().decode("utf-8"))
    paths = [el for el in root.iter() if el.tag.endswith("path")]
    assert len(paths) == 4

    if reportlab is not None:
        pdf_buf = BytesIO()
        grid.save(pdf_buf, format="pdf")
        assert pdf_buf.getvalue().startswith(b"%PDF")


@unit()
def test_path_shape_pillow_buffer_crop_push_and_svg():
    cmds = [
        ("M", 10.0, 10.0),
        ("C", 25.0, 10.0, 35.0, 40.0, 50.0, 40.0),
        ("L", 50.0, 25.0),
        ("C", 35.0, 25.0, 25.0, 5.0, 10.0, 5.0),
        ("Z",),
    ]
    color = (30, 140, 210, 160)
    p_buf = shapes.Path(cmds, color=color)
    p_crop = shapes.Path(cmds, color=color)

    w, h = 70, 60
    buf = np.empty((h, w, 4), dtype=np.uint8)
    buf[:, :] = (245, 245, 245, 255)
    surf_buf = Image.frombuffer("RGBA", (w, h), buf, "raw", "RGBA", 0, 1)
    surf_buf.readonly = 0
    surf_buf._kaxe_buf = buf

    surf_crop = Image.new("RGBA", (w, h), (245, 245, 245, 255))

    p_buf.drawPillow(surf_buf)
    p_crop.drawPillow(surf_crop)
    assert np.array_equal(np.asarray(surf_buf), np.asarray(surf_crop))
    assert not np.all(np.asarray(surf_buf) == np.array((245, 245, 245, 255), dtype=np.uint8))

    # push() shifts offset in both Pillow and SVG
    p_buf.push(5, 3)
    assert p_buf.offset == [5.0, 3.0]
    from kaxe.core.svg import SvgDocument

    doc = SvgDocument((w, h))
    p_buf.drawSvg(doc)
    xml = doc.serialize()
    assert "M 15.0," in xml and "C " in xml


@unit()
def test_sankey_skip_layer_routing_no_node_overlap():
    # Multi-skip hydraulic flow graph matching real-world energy balance topology
    def _build(sort="auto"):
        s = _new_sankey(sort=sort)
        s.add("Supply", "Hydraulics", 2.46)
        s.add("Potential released", "Actuator work", 4.305)
        s.add("Payload picked up", "Actuator work", 0.238)
        s.add("Kinetic energy", "Actuator work", 0.007)
        s.add("Piston chambers", "Hydraulics", 0.03)
        s.add("Actuator work", "Hydraulics", 3.80)
        s.add("Hydraulics", "Accumulator", 1.94)
        s.add("Hydraulics", "Hydraulic residual", 0.06)
        s.add("Hydraulics", "Other storage", 0.68)
        s.add("Hydraulics", "Valve throttling", 3.32)
        s.add("Hydraulics", "Orifice heat", 0.24)
        s.add("Hydraulics", "Tank", 0.05)
        s.add("Actuator work", "Friction", 0.75)
        return s

    for sort_mode in ("auto", "input"):
        chart = _build(sort=sort_mode)
        layout = chart._resolve_layout()
        node_boxes = layout["node_boxes"]
        ports = layout["link_ports"]

        # Every skip-layer link must have one virtual waypoint per skipped column,
        # and no waypoint may overlap any real node or other waypoint in that column.
        col_bands: dict[int, list[tuple[float, float]]] = {}
        for nid, box in node_boxes.items():
            col_bands.setdefault(box["col"], []).append((box["y0"], box["y1"]))

        for link in chart._links:
            p = ports[link.index]
            span = p["dst_col"] - p["src_col"]
            wps = p["waypoints"]
            assert len(wps) == max(0, span - 1)
            for offset, (wx0, wx1, wy_bot, wy_top) in enumerate(wps):
                col_c = p["src_col"] + 1 + offset
                assert wx1 > wx0
                assert wy_top > wy_bot
                for b0, b1 in col_bands.get(col_c, []):
                    assert wy_bot >= b1 - 1e-6 or wy_top <= b0 + 1e-6, (
                        f"skip-link {link.source}->{link.target} waypoint [{wy_bot}, {wy_top}] "
                        f"overlaps item [{b0}, {b1}] in col {col_c} ({sort_mode})"
                    )
                col_bands.setdefault(col_c, []).append((wy_bot, wy_top))

        # Check SVG export keeps 1 path per link even with multi-segment waypoints
        svg_buf = BytesIO()
        chart.save(svg_buf, format="svg")
        root = parse_svg_root(svg_buf.getvalue().decode("utf-8"))
        paths = [el.attrib.get("d", "") for el in root.iter() if el.tag.endswith("path")]
        assert len(paths) == len(chart._links)
        assert all("C " in d and "Z" in d for d in paths)

    # Under sort="auto", all inter-column spans must have zero crossings
    auto_layout = _build(sort="auto")._resolve_layout()
    auto_ports = auto_layout["link_ports"]
    span_segments: dict[int, list[tuple[float, float]]] = {}
    for link in _build(sort="auto")._links:
        p = auto_ports[link.index]
        pts = [
            ((p["y0_bot"] + p["y0_top"]) / 2.0),
            *[(wy_b + wy_t) / 2.0 for _, _, wy_b, wy_t in p["waypoints"]],
            ((p["y1_bot"] + p["y1_top"]) / 2.0),
        ]
        for idx in range(len(pts) - 1):
            span_segments.setdefault(p["src_col"] + idx, []).append((pts[idx], pts[idx + 1]))
    for span_idx, segs in span_segments.items():
        for i in range(len(segs)):
            for j in range(i + 1, len(segs)):
                a0, a1 = segs[i]
                b0, b1 = segs[j]
                if abs(a0 - b0) > 1e-6 and abs(a1 - b1) > 1e-6:
                    assert (a0 - b0) * (a1 - b1) > 0, f"crossing detected in span {span_idx}"

    # Diamond skip-layer alignment check: Start -> ShortSink clears Mid1 and Mid2
    diamond = _new_sankey(align="justify")
    diamond.add("Start", "Mid1", 10)
    diamond.add("Mid1", "Mid2", 10)
    diamond.add("Mid2", "End", 10)
    diamond.add("Start", "ShortSink", 5)
    dl = diamond._resolve_layout()
    short_wps = dl["link_ports"][3]["waypoints"]
    assert len(short_wps) == 2
    for col_idx, (_, _, wy_bot, wy_top) in zip((1, 2), short_wps):
        mid_box = dl["node_boxes"][f"Mid{col_idx}"]
        assert wy_top <= mid_box["y0"] + 1e-6 or wy_bot >= mid_box["y1"] - 1e-6


@unit()
def test_sankey_deterministic_barycenter_with_ties():
    # Single-parent fan-out children with different weights must preserve insertion order
    # without IEEE-754 ULP tie-breaking jitter before/after bake.
    chart = _new_sankey(sort="auto")
    for name, val in [
        ("Accumulator", 1.94),
        ("Hydraulic residual", 0.06),
        ("Other storage", 0.68),
        ("Valve throttling", 3.32),
        ("Orifice heat", 0.24),
        ("Tank", 0.05),
    ]:
        chart.add("Hydraulics", name, val)
    before_cols = chart._resolve_layout()["columns"]
    chart.__bake__()
    after_cols = chart._resolve_layout()["columns"]
    expected = ["Accumulator", "Hydraulic residual", "Other storage", "Valve throttling", "Orifice heat", "Tank"]
    assert before_cols[1] == expected
    assert after_cols[1] == expected


@unit()
def test_sankey_dense_labels_and_many_columns_no_overlap():
    from kaxe.core.text import Text

    # 1. Dense small nodes + interior node label + link values
    dense = _new_sankey()
    for i in range(10):
        dense.add(f"Tiny {i}", "Long Intermediate Subsystem", 0.5 + 0.1 * (i % 3))
    dense.add("Main Feed", "Long Intermediate Subsystem", 40)
    dense.add("Long Intermediate Subsystem", "Final Output", 45)
    dense.style(width=1800, height=900, fontSize=36, showValues=True, showLinkValues=True)
    dense.title("Dense", stages=["In", "Mid", "Out"])
    dense.__bake__()

    # Collect all Text shapes rendered inside label batches (excluding title/stage headers above y_top)
    y_top_bound = dense._resolve_layout()["y_top"]
    text_boxes = []
    for shape in dense.shapes:
        if hasattr(shape, "objects"):
            for obj in shape.objects:
                if isinstance(obj, Text):
                    cx, cy = obj.getCenterPos()
                    if cy <= y_top_bound + 1e-3:
                        text_boxes.append((cx, cy, obj.width, obj.height, obj.text))

    for i in range(len(text_boxes)):
        cx1, cy1, w1, h1, t1 = text_boxes[i]
        for j in range(i + 1, len(text_boxes)):
            cx2, cy2, w2, h2, t2 = text_boxes[j]
            x_overlap = abs(cx1 - cx2) < (w1 + w2) / 2.0
            y_overlap = abs(cy1 - cy2) < (h1 + h2) / 2.0
            assert not (x_overlap and y_overlap), f"label overlap between {t1!r} and {t2!r}"

    # 2. Many columns with oversized nodeWidth must never overlap horizontally
    chain = _new_sankey()
    for idx in range(12):
        chain.add(f"N{idx}", f"N{idx + 1}", 10)
    chain.style(width=1200, nodeWidth=300)
    cl = chain._resolve_layout()
    for idx in range(12):
        assert cl["node_boxes"][f"N{idx}"]["x1"] < cl["node_boxes"][f"N{idx + 1}"]["x0"]


@unit()
def test_sankey_large_font_labels_stay_on_nodes():
    """Document-sized type must stay on its node instead of being shoved down the column."""
    from kaxe.core.shapes import Rectangle
    from kaxe.core.text import Text

    chart = _new_sankey(align="justify", sort="auto")
    links = [
        ("Potential released", "Actuator work", 4.25),
        ("Piston chambers", "Hydraulics", 0.24),
        ("Other storage", "Hydraulics", 0.04),
        ("Actuator work", "Hydraulics", 3.73),
        ("Actuator work", "Kinetic energy", 0.01),
        ("Actuator work", "Friction", 0.51),
        ("Hydraulics", "Hydraulic residual", 0.58),
        ("Hydraulics", "Valve throttling", 3.18),
        ("Hydraulics", "Piston orifice heat", 0.20),
        ("Hydraulics", "Tank", 0.05),
        ("Hydraulics", "Supply return", 0.01),
    ]
    for source, target, _value in links:
        chart.node(source)
        chart.node(target)
    for source, target, value in links:
        chart.add(source, target, value)
    # adjust(1) on a full page lands near this size; taller than the cases above.
    chart.style(width=3400, height=1700, fontSize=113, showValues=True, valueFormat="{:.2f} MJ")
    chart.__bake__()

    rects = []
    labels = []
    for shape in chart.shapes:
        if not hasattr(shape, "objects"):
            continue
        for obj in shape.objects:
            if isinstance(obj, Text):
                cx, cy = obj.getCenterPos()
                labels.append((obj.text, cx, cy, float(obj.width), float(obj.height)))
            elif isinstance(obj, Rectangle) and obj.width < 400:
                rects.append((obj.x, obj.y, obj.width, obj.height))

    def _box(cx, cy, w, h):
        return (cx - w / 2.0, cy - h / 2.0, cx + w / 2.0, cy + h / 2.0)

    def _overlaps(a, b, slop=1.0):
        return a[2] > b[0] + slop and a[0] < b[2] - slop and a[3] > b[1] + slop and a[1] < b[3] - slop

    assert labels and rects
    for i, (text, cx, cy, w, h) in enumerate(labels):
        box = _box(cx, cy, w, h)
        gaps = []
        for rx, ry, rw, rh in rects:
            dy = abs(cy - (ry + rh / 2.0))
            if cx < rx:
                gap = rx - (cx + w / 2.0)
            else:
                gap = (cx - w / 2.0) - (rx + rw)
            if dy <= 2.0 and gap > 0:
                gaps.append(gap)
            if _overlaps(box, (rx, ry, rx + rw, ry + rh)):
                raise AssertionError(f"{text!r} overlaps a node")
        assert gaps, f"{text!r} is not centered on a node"
        assert min(gaps) < 80, f"{text!r} sits {min(gaps):.1f}px from its node"
        for j in range(i + 1, len(labels)):
            other = labels[j]
            if _overlaps(box, _box(other[1], other[2], other[3], other[4])):
                raise AssertionError(f"{text!r} overlaps {other[0]!r}")

    # Flow thickness still follows the values: the 4.25 MJ bar stays much taller than 0.24 MJ.
    heights = {}
    for text, cx, cy, w, h in labels:
        name = text.split(" (")[0]
        best = None
        for rx, ry, rw, rh in rects:
            dy = abs((ry + rh / 2.0) - cy)
            if cx < rx:
                gap = rx - (cx + w / 2.0)
            else:
                gap = (cx - w / 2.0) - (rx + rw)
            if dy <= 2.0 and gap > 0 and (best is None or gap < best[0]):
                best = (gap, rh)
        assert best is not None, name
        heights[name] = best[1]
    assert heights["Potential released"] > heights["Piston chambers"] * 8
