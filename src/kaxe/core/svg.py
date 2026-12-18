"""SVG document builder for Kaxe vector export."""

from __future__ import annotations

import base64
import copy
import io
import math
import os
import xml.etree.ElementTree as ET
from io import BytesIO
from typing import Any, Optional, Union

from PIL import Image

from .color import to_rgba

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"

ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK_NS)


def flip_y(y: float, height: int) -> float:
    """Convert kaxe y-up coordinate to SVG y-down."""
    return height - y


def format_svg_number(value: float) -> str:
    """Shortest decimal that round-trips to 0.001px. Whole pixels stay integers."""
    rounded = round(float(value), 3)
    nearest = round(rounded)
    if abs(rounded - nearest) < 1e-9:
        return str(int(nearest))
    return f"{rounded:.3f}".rstrip("0").rstrip(".")


def rgba_to_svg(color: tuple) -> tuple[str, Optional[float]]:
    """Return (fill/stroke color string, opacity or None)."""
    r, g, b, a = to_rgba(color)
    alpha = a / 255.0
    opacity = None if alpha >= 1.0 else round(alpha, 4)
    return f"rgb({r},{g},{b})", opacity


def _apply_color(attribs: dict[str, str], color: tuple, *, stroke: bool = False) -> None:
    value, opacity = rgba_to_svg(color)
    key = "stroke" if stroke else "fill"
    attribs[key] = value
    if opacity is not None:
        attribs["opacity"] = str(opacity)


def pil_to_data_uri(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


class SvgDocument:
    """Collects SVG elements and serializes to XML."""

    def __init__(self, size: tuple[int, int]):
        self._width, self._height = int(size[0]), int(size[1])
        self._elements: list[ET.Element] = []
        self._fondi_font_css: Optional[str] = None
        self._clip_defs: dict[tuple[int, int, int, int], str] = {}
        self._clip_counter = 0

    @property
    def height(self) -> int:
        return self._height

    @property
    def width(self) -> int:
        return self._width

    def flip_y(self, y: float) -> float:
        return flip_y(y, self._height)

    def add_element(self, tag: str, attribs: dict[str, Any]) -> ET.Element:
        el = self._make_element(tag, attribs)
        self._elements.append(el)
        return el

    def _make_element(self, tag: str, attribs: dict[str, Any]) -> ET.Element:
        return ET.Element(
            f"{{{SVG_NS}}}{tag}",
            {k: str(v) for k, v in attribs.items() if v is not None},
        )

    def _place(self, element: ET.Element, clip_box=None) -> None:
        if clip_box is not None:
            self.append_clipped(element, clip_box)
        else:
            self._elements.append(element)

    def get_clip_id(self, box_ltrb) -> str:
        """Return a stable clip-path id for a kaxe [left, top, right, bottom] box."""
        key = tuple(int(v) for v in box_ltrb)
        if key in self._clip_defs:
            return self._clip_defs[key]

        clip_id = f"kaxe-clip-{self._clip_counter}"
        self._clip_counter += 1
        self._clip_defs[key] = clip_id
        return clip_id

    def _clip_rect_element(self, box_ltrb) -> ET.Element:
        left, top, right, bottom = (int(v) for v in box_ltrb)
        svg_y = self.flip_y(bottom)
        height = bottom - top
        width = right - left
        return ET.Element(
            f"{{{SVG_NS}}}rect",
            {
                "x": str(left),
                "y": str(svg_y),
                "width": str(width),
                "height": str(height),
            },
        )

    def append_clipped(self, element: ET.Element, box_ltrb) -> None:
        """Append ``element`` inside a group clipped to ``box_ltrb``."""
        clip_id = self.get_clip_id(box_ltrb)
        group = ET.Element(
            f"{{{SVG_NS}}}g",
            {"clip-path": f"url(#{clip_id})"},
        )
        group.append(element)
        self._elements.append(group)

    def add_rect(
        self,
        x: float,
        y: float,
        width: float,
        height: float,
        color: tuple,
        *,
        outline_width: int = 0,
        outline_color: tuple = (0, 0, 0, 255),
    ) -> None:
        svg_y = self.flip_y(y) - height
        if outline_width:
            outer = {
                "x": str(x),
                "y": str(svg_y),
                "width": str(width),
                "height": str(height),
            }
            _apply_color(outer, outline_color)
            self.add_element("rect", outer)
            inset = outline_width
            if 2 * inset < width and 2 * inset < height:
                inner = {
                    "x": str(x + inset),
                    "y": str(svg_y + inset),
                    "width": str(width - 2 * inset),
                    "height": str(height - 2 * inset),
                }
                _apply_color(inner, color)
                self.add_element("rect", inner)
        else:
            attribs = {
                "x": str(x),
                "y": str(svg_y),
                "width": str(width),
                "height": str(height),
            }
            _apply_color(attribs, color)
            self.add_element("rect", attribs)

    def add_line(
        self,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        color: tuple,
        width: float = 1,
    ) -> None:
        if width <= 0:
            return
        attribs = {
            "x1": str(x0),
            "y1": str(self.flip_y(y0)),
            "x2": str(x1),
            "y2": str(self.flip_y(y1)),
            "stroke-width": str(width),
            "stroke-linecap": "round",
        }
        _apply_color(attribs, color, stroke=True)
        attribs["fill"] = "none"
        self.add_element("line", attribs)

    def add_circle(
        self,
        cx: float,
        cy: float,
        radius: float,
        color: tuple,
        *,
        fill: bool = True,
        stroke_width: float = 5,
        clip_box=None,
    ) -> None:
        attribs = {
            "cx": str(cx),
            "cy": str(self.flip_y(cy)),
            "r": str(radius),
        }
        if fill:
            _apply_color(attribs, color)
        else:
            attribs["fill"] = "none"
            _apply_color(attribs, color, stroke=True)
            attribs["stroke-width"] = str(stroke_width)
        self._place(self._make_element("circle", attribs), clip_box)

    def add_polygon(self, points: list[tuple[float, float]], color: tuple) -> None:
        if len(points) < 3:
            return
        parts = []
        for x, y in points:
            parts.append(f"{x},{self.flip_y(y)}")
        attribs = {"points": " ".join(parts)}
        _apply_color(attribs, color)
        self.add_element("polygon", attribs)

    def add_polyline(
        self,
        points: list[tuple[float, float]],
        color: tuple,
        width: float = 1,
        *,
        dotted: bool = False,
        dotted_dist: float = 30,
        dashed: bool = False,
        dashed_dist: float = 30,
        clip_box=None,
    ) -> None:
        if len(points) < 2:
            return

        if dotted:
            self._add_dotted_polyline(points, color, width, dotted_dist, clip_box=clip_box)
            return

        svg_points = [(x, self.flip_y(y)) for x, y in points]

        if dashed:
            self._add_dashed_polyline(points, color, width, dashed_dist, clip_box=clip_box)
            return

        parts = [f"{x},{y}" for x, y in svg_points]
        attribs = {
            "points": " ".join(parts),
            "fill": "none",
            "stroke-width": str(width),
            "stroke-linecap": "round",
            "stroke-linejoin": "round",
        }
        _apply_color(attribs, color, stroke=True)
        self._place(self._make_element("polyline", attribs), clip_box)

    def _add_dotted_polyline(
        self,
        points: list[tuple[float, float]],
        color: tuple,
        width: float,
        dot_dist: float,
        clip_box=None,
    ) -> None:
        last = points[0]
        for point in points[1:]:
            dist = math.hypot(point[0] - last[0], point[1] - last[1])
            if dist > dot_dist:
                last = point
                self.add_circle(last[0], last[1], width, color, fill=True, clip_box=clip_box)

    def _add_dashed_polyline(
        self,
        points: list[tuple[float, float]],
        color: tuple,
        width: float,
        dash_dist: float,
        clip_box=None,
    ) -> None:
        drew = False
        last = points[0]
        for point in points[1:]:
            dist = math.hypot(point[0] - last[0], point[1] - last[1])
            if dist > dash_dist:
                if not drew:
                    self.add_polyline(
                        [last, point],
                        color,
                        width,
                        clip_box=clip_box,
                    )
                    drew = True
                else:
                    drew = False
                last = point

    def add_arc_wedge(
        self,
        cx: float,
        cy: float,
        radius: float,
        start_deg: float,
        end_deg: float,
        color: tuple,
    ) -> None:
        """Filled pie wedge. Angles match Pillow pieslice: 0 at 3 o'clock, clockwise in y-down."""
        svg_cy = self.flip_y(cy)

        # +sin, not -sin. Pillow measures clockwise on a y-down canvas. A minus
        # mirrors the wedge, and sweep 1 then walks the other circle (a star).
        def _at(deg: float) -> tuple[float, float]:
            rad = math.radians(deg)
            return cx + radius * math.cos(rad), svg_cy + radius * math.sin(rad)

        span = end_deg - start_deg
        fill, opacity = rgba_to_svg(color)
        # A full turn starts and ends on the same point. One SVG arc of that
        # span is empty, so the wedge becomes a hairline. Two semicircles cover it.
        turns = span / 360.0
        if span > 0 and round(turns) >= 1 and math.isclose(turns, round(turns), abs_tol=1e-6):
            x0, y0 = _at(start_deg)
            xm, ym = _at(start_deg + 180)
            x1, y1 = _at(start_deg + 360)
            d = (
                f"M {cx},{svg_cy} L {x0},{y0} "
                f"A {radius},{radius} 0 0,1 {xm},{ym} "
                f"A {radius},{radius} 0 0,1 {x1},{y1} Z"
            )
        else:
            x0, y0 = _at(start_deg)
            x1, y1 = _at(end_deg)
            delta = span % 360
            large_arc = 1 if delta > 180 else 0
            sweep = 1 if delta > 0 else 0
            d = (
                f"M {cx},{svg_cy} L {x0},{y0} "
                f"A {radius},{radius} 0 {large_arc},{sweep} {x1},{y1} Z"
            )
        attribs: dict[str, str] = {"d": d, "fill": fill}
        if opacity is not None:
            attribs["opacity"] = str(opacity)
        self.add_element("path", attribs)

    def add_path(
        self,
        commands: list[tuple],
        color: Optional[tuple],
        *,
        stroke_color: Optional[tuple] = None,
        stroke_width: float = 0,
        stroke_linecap: Optional[str] = None,
        stroke_linejoin: Optional[str] = None,
    ) -> None:
        """Add an arbitrary vector ``<path>`` with ``M``, ``L``, ``C``, ``Z`` commands in kaxe y-up coords."""
        if not commands:
            return
        parts: list[str] = []
        for cmd in commands:
            op = cmd[0].upper()
            if op in ("M", "L"):
                parts.append(
                    f"{op} {format_svg_number(cmd[1])},{format_svg_number(self.flip_y(cmd[2]))}"
                )
            elif op == "C":
                parts.append(
                    f"C {format_svg_number(cmd[1])},{format_svg_number(self.flip_y(cmd[2]))} "
                    f"{format_svg_number(cmd[3])},{format_svg_number(self.flip_y(cmd[4]))} "
                    f"{format_svg_number(cmd[5])},{format_svg_number(self.flip_y(cmd[6]))}"
                )
            elif op == "Z":
                parts.append("Z")
        if not parts:
            return

        attribs: dict[str, str] = {"d": " ".join(parts)}
        has_stroke = stroke_color is not None and stroke_width > 0
        if color is not None:
            fill, fill_opacity = rgba_to_svg(color)
            attribs["fill"] = fill
            if fill_opacity is not None:
                if has_stroke:
                    attribs["fill-opacity"] = str(fill_opacity)
                else:
                    attribs["opacity"] = str(fill_opacity)
        else:
            attribs["fill"] = "none"

        if has_stroke:
            stroke, stroke_opacity = rgba_to_svg(stroke_color)
            attribs["stroke"] = stroke
            attribs["stroke-width"] = format_svg_number(stroke_width)
            if stroke_linecap:
                attribs["stroke-linecap"] = stroke_linecap
            if stroke_linejoin:
                attribs["stroke-linejoin"] = stroke_linejoin
            if stroke_opacity is not None:
                attribs["stroke-opacity"] = str(stroke_opacity)

        self.add_element("path", attribs)

    def add_image(
        self,
        img: Image.Image,
        x: float,
        y: float,
        *,
        width: Optional[float] = None,
        height: Optional[float] = None,
        y_coord: str = "bottom",
        rotate: float = 0,
        rotate_center: Optional[tuple[float, float]] = None,
        clip_box: Optional[list] = None,
    ) -> None:
        """Place an image; y is in kaxe coords (y-up). y_coord='bottom' or 'top'.

        ``width`` and ``height`` are the size on the page. They can be larger
        than the bitmap, which is how a heatmap stays a small image.
        """
        href = pil_to_data_uri(img)
        width = img.width if width is None else width
        height = img.height if height is None else height
        if y_coord == "top":
            svg_top = self.flip_y(y)
        else:
            svg_top = self.flip_y(y) - height
        attribs = {
            "x": str(x),
            "y": str(svg_top),
            "width": format_svg_number(width),
            "height": format_svg_number(height),
            "href": href,
            f"{{{XLINK_NS}}}href": href,
        }
        if rotate:
            cx, cy = rotate_center or (x + width / 2, svg_top + height / 2)
            attribs["transform"] = f"rotate({-rotate},{cx},{cy})"
        # A bitmap smaller than its page box must stay blocky, matching the
        # nearest-neighbor upsample the raster path still does.
        if width != img.width or height != img.height:
            attribs["image-rendering"] = "pixelated"
        el = ET.Element(
            f"{{{SVG_NS}}}image",
            {k: str(v) for k, v in attribs.items() if v is not None},
        )
        if clip_box is not None:
            self.append_clipped(el, clip_box)
        else:
            self._elements.append(el)

    def _ensure_fondi_fonts(self) -> None:
        if self._fondi_font_css is not None:
            return
        from fondi.backends.svg import _font_face_css

        self._fondi_font_css = _font_face_css(embed_fonts=True, font_url_prefix="")

    def add_fondi_scene(
        self,
        scene,
        svg_left: float,
        svg_top: float,
        *,
        rotate: float = 0,
        rotate_center: Optional[tuple[float, float]] = None,
        clip_box: Optional[list] = None,
    ) -> None:
        """Embed a fondi scene (vector math text) at SVG top-left coordinates."""
        from fondi.backends import render_svg

        self._ensure_fondi_fonts()
        h = max(scene.height, 0)

        mini = render_svg(scene, embed_fonts=False)
        if mini.startswith("<?"):
            mini = mini.split("\n", 1)[1]
        root = ET.fromstring(mini)
        inner = root.find(f"{{{SVG_NS}}}g") or root.find("g")
        if inner is None:
            return

        transform = f"translate({round(svg_left, 3)},{round(svg_top, 3)})"
        if rotate:
            cx, cy = rotate_center or (svg_left + scene.width / 2, svg_top + h / 2)
            transform = (
                f"translate({round(cx, 3)},{round(cy, 3)}) "
                f"rotate({-rotate}) "
                f"translate({round(-cx, 3)},{round(-cy, 3)}) "
                f"{transform}"
            )

        group = ET.Element(f"{{{SVG_NS}}}g", {"transform": transform})
        for child in list(inner):
            group.append(copy.deepcopy(child))
        if clip_box is not None:
            self.append_clipped(group, clip_box)
        else:
            self._elements.append(group)

    def serialize(self) -> str:
        root = ET.Element(
            f"{{{SVG_NS}}}svg",
            {
                "version": "1.1",
                "width": str(self._width),
                "height": str(self._height),
                "viewBox": f"0 0 {self._width} {self._height}",
            },
        )
        if self._fondi_font_css is not None or self._clip_defs:
            defs = ET.SubElement(root, f"{{{SVG_NS}}}defs")
            if self._fondi_font_css is not None:
                style = ET.SubElement(defs, f"{{{SVG_NS}}}style")
                style.text = self._fondi_font_css
            for box_ltrb, clip_id in self._clip_defs.items():
                clip_path = ET.SubElement(
                    defs,
                    f"{{{SVG_NS}}}clipPath",
                    {"id": clip_id},
                )
                clip_path.append(self._clip_rect_element(box_ltrb))
        for el in self._elements:
            root.append(el)
        body = ET.tostring(root, encoding="unicode")
        from fondi.backends.svg import _ascii_safe_svg_markup
        body = _ascii_safe_svg_markup(body)
        return '<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n' + body

    def to_pdf(self, fname: Optional[Union[str, BytesIO]] = None) -> bytes:
        """Render this document to PDF bytes via ReportLab."""
        from .svg_pdf import write_pdf

        return write_pdf(self, fname)


def parse_svg_root(xml: str) -> ET.Element:
    """Parse SVG XML and return the root element."""
    if xml.startswith("<?"):
        xml = xml.split("\n", 1)[1]
    root = ET.fromstring(xml)
    if not (root.tag.endswith("svg") or root.tag == "svg"):
        raise ValueError("Expected SVG root element")
    return root


def extract_svg_children(root: ET.Element) -> tuple[list[ET.Element], Optional[str]]:
    """Return drawable children (excluding defs) and optional fondi style text."""
    fondi_css: Optional[str] = None
    children: list[ET.Element] = []
    for child in root:
        local = child.tag.split("}")[-1] if "}" in child.tag else child.tag
        if local == "defs":
            for sub in child:
                sub_local = sub.tag.split("}")[-1] if "}" in sub.tag else sub.tag
                if sub_local == "style" and sub.text:
                    fondi_css = sub.text
            continue
        children.append(child)
    return children, fondi_css


def embed_svg_children(
    doc: SvgDocument,
    children: list[ET.Element],
    tx: float,
    ty: float,
) -> None:
    """Embed copied SVG children at top-left offset (SVG y-down coordinates)."""
    if not children:
        return
    group = ET.Element(
        f"{{{SVG_NS}}}g",
        {"transform": f"translate({round(tx, 3)},{round(ty, 3)})"},
    )
    for child in children:
        group.append(copy.deepcopy(child))
    doc._elements.append(group)


def merge_fondi_css(doc: SvgDocument, *style_texts: Optional[str]) -> None:
    """Set fondi font CSS on doc once (skip duplicates and empty)."""
    if doc._fondi_font_css is not None:
        return
    for text in style_texts:
        if text:
            doc._fondi_font_css = text
            return


def is_file_path(fname: Any) -> bool:
    """Return True when fname is a filesystem path (str or os.PathLike)."""
    return isinstance(fname, (str, os.PathLike))


def infer_format(fname: Union[str, os.PathLike, Any], format: Optional[str] = None) -> str:
    """Infer save format from explicit format, file extension, or default to png."""
    if format is not None:
        fmt = format.lower().lstrip(".")
        if fmt in ("svg", "png", "pdf"):
            return fmt
        raise ValueError(f"Unsupported format: {format}")

    if is_file_path(fname):
        lower = os.fspath(fname).lower()
        if lower.endswith(".svg"):
            return "svg"
        if lower.endswith(".png"):
            return "png"
        if lower.endswith(".pdf"):
            return "pdf"

    return "png"
