
# a simple xy plot
# faster than the true plot

from io import BytesIO
from ..core.helper import *
from ..core.shapes import shapes
from ..core.window import Window
from PIL import Image
import logging
from ..core.axis import *
from .zoom import ZoomInset
from .zoom_connector import connector_placement, compute_render_scale
from ..core.round import koundTeX
from .breaks import (
    AxisBreak,
    BrokenScale,
    draw_break_mark,
    draw_gap_mask,
    mark_extents,
)

XYPLOT = 'xy'

class Plot(Window):
    """
    A simple plotting window for cartesian coordinates
    
    Attributes
    ----------
    firstAxis : Kaxe.Axis
        The first axis of the plot.
    secondAxis : Kaxe.Axis
        The second axis of the plot.

    Parameters
    ----------
    window : list
        A list representing the axis window [x0, x1, y0, y1].
    
    Examples
    --------
    >>> import kaxe
    >>> plt = kaxe.Plot()
    >>> plt.add( ... )
    >>> plt.show( )

    """
    
    # en måde at gøre den nemmer at ændre på er at dele tingene op i flere
    # delfunktioner. fx __setAxisPos__ ændres af BoxPlot til altid at have 
    # akserne i nederste hjørne

    def __init__(self,  window:list=None): # |
        super().__init__()
        self.identity = XYPLOT

        """
        window:tuple [x0, x1, y0, y1] axis
        """
        
        # NOTE: Does not really fit into the whole idea of styles
        # but does serve a quality of life function
        self.attrmap.default(attr='xNumbers', value=None)
        self.attrmap.default(attr='yNumbers', value=None)

        self.firstAxis = Axis((1,0), (0,-1), 'xNumbers')
        self.secondAxis = Axis((0,1), (-1,0), 'yNumbers')

        # options
        self.windowAxis = window
        if self.windowAxis is None: self.windowAxis = [None, None, None, None]

        self.firstTitle = None
        self.secondTitle = None

        self.zoom_insets = []

        self.attrmap.submit(Axis)
        self.attrmap.submit(Marker)

        self._axis_pad_x = 0.0
        self._axis_pad_y = 0.0
        self._last_applied_pad_x = 0.0
        self._last_applied_pad_y = 0.0

        self._axis_pad_rel_x = 0.0
        self._axis_pad_rel_y = 0.0
        self._last_rel_x = 0.0
        self._last_rel_ya = 0.0
        self._last_rel_yb = 0.0

        self._breaks_x = []
        self._breaks_y = []
        self._x_break_scale = None
        self._y_break_scale = None

    def pad(self, x=0, y=None, *, relative=False, percent=False):
        """
        Expand the data window symmetrically on each axis (after bounds are resolved).

        Default is **absolute** padding in the same units as the axes. With ``relative=True``,
        ``x`` and ``y`` are fractions of each axis span: the amount added on the low and high
        side is ``fraction * (max - min)``, so ``pad(0.1, relative=True)`` widens x by 20% of
        the original x span (10% on each side). With ``percent=True``, the same rule applies
        but ``x``/``y`` are percents (``pad(10, percent=True)`` equals ``pad(0.1, relative=True)``).

        Relative padding is applied first, then absolute, if you set both.

        For :class:`~kaxe.DoubleAxisPlot`, ``y`` uses each y scale's own span when ``relative``.

        Parameters
        ----------
        x : float, optional
            Padding for x (absolute units, span fraction, or percent). Default 0.
        y : float, optional
            Padding for y (and both y scales on a double-axis plot). If omitted, uses ``x``.
        relative : bool, optional
            If True, ``x``/``y`` are fractions of the axis span(s). Default False.
        percent : bool, optional
            If True, ``x``/``y`` are percents of the span (implies ``relative``). Default False.

        Examples
        --------
        >>> plt.pad(0.05)
        >>> plt.pad(0.1, relative=True)
        >>> plt.pad(5, percent=True)
        """
        if y is None:
            y = x
        if percent:
            relative = True
            x, y = x / 100.0, y / 100.0
        if relative:
            self._axis_pad_rel_x = float(x)
            self._axis_pad_rel_y = float(y)
        else:
            self._axis_pad_x = float(x)
            self._axis_pad_y = float(y)

    def breakx(self, lo, hi, *, mark="slash", widths=None, gap=None):
        """
        Omit an interval on the x-axis and mark the gap.

        The plot window stays continuous in data space; only the drawn scale
        skips ``(lo, hi)``. Use ``mark="slash"`` for the classic spine cuts or
        ``mark="wave"`` for a sine stroke on the spines.

        Parameters
        ----------
        lo, hi : float
            Data-space ends of the omitted interval.
        mark : str, optional
            ``"slash"`` (default) or ``"wave"``.
        widths : sequence of float, optional
            Relative widths of the visible segments around the breaks. Length
            must equal one more than the number of x-breaks after this call.
        gap : float, optional
            Fraction of the axis reserved for each break (default 0.055).
            Omitted ``widths`` still follow the data, but a short piece is
            given enough width for its labels.

        Logarithmic plots and double-axis plots do not use this scale and
        raise ``NotImplementedError``.

        Examples
        --------
        >>> plot = kaxe.BoxedPlot([0, 2])
        >>> plot.breakx(1.2, 1.8, mark="wave")
        """
        self._breaks_x.append(
            AxisBreak(lo, hi, mark=mark, widths=widths, gap=gap)
        )
        return self

    def breaky(self, lo, hi, *, mark="slash", widths=None, gap=None):
        """
        Omit an interval on the y-axis and mark the gap.

        See :meth:`breakx`.
        """
        self._breaks_y.append(
            AxisBreak(lo, hi, mark=mark, widths=widths, gap=gap)
        )
        return self

    def _build_break_scales(self):
        wa = self.windowAxis
        self._x_break_scale = BrokenScale(wa[0], wa[1], self._breaks_x)
        self._y_break_scale = BrokenScale(wa[2], wa[3], self._breaks_y)
        return self._x_break_scale, self._y_break_scale

    def _has_axis_breaks(self):
        return bool(self._breaks_x or self._breaks_y)

    def _compress_xy(self, x, y):
        xs = self._x_break_scale
        ys = self._y_break_scale
        if xs is None or ys is None:
            return x, y
        return xs.compress(x), ys.compress(y)

    def _expand_xy(self, cx, cy):
        xs = self._x_break_scale
        ys = self._y_break_scale
        if xs is None or ys is None:
            return cx, cy
        return xs.expand(cx), ys.expand(cy)

    def axis_crosses_break(self, axis: str, a: float, b: float) -> bool:
        """Return True when samples ``a`` and ``b`` straddle an omitted interval."""
        scale = self._x_break_scale if axis == "x" else self._y_break_scale
        if scale is None or not scale.has_breaks:
            return False
        return scale.crosses_break(a, b)

    def _reverse_relative_padding(self):
        lrx, lrya, lryb = self._last_rel_x, self._last_rel_ya, self._last_rel_yb
        if lrx == 0 and lrya == 0 and lryb == 0:
            return
        wa = self.windowAxis
        wa[0] += lrx
        wa[1] -= lrx
        wa[2] += lrya
        wa[3] -= lrya
        if len(wa) >= 6:
            wa[4] += lryb
            wa[5] -= lryb

    def _reverse_absolute_padding(self):
        lax, lay = self._last_applied_pad_x, self._last_applied_pad_y
        if lax == 0 and lay == 0:
            return
        wa = self.windowAxis
        wa[0] += lax
        wa[1] -= lax
        wa[2] += lay
        wa[3] -= lay
        if len(wa) >= 6:
            wa[4] += lay
            wa[5] -= lay

    def _reverse_axis_padding(self):
        self._reverse_absolute_padding()
        self._reverse_relative_padding()

    def _apply_relative_padding(self):
        wa = self.windowAxis
        rx_f, ry_f = self._axis_pad_rel_x, self._axis_pad_rel_y

        rx = rx_f * (wa[1] - wa[0]) if rx_f else 0.0
        rya = ry_f * (wa[3] - wa[2]) if ry_f else 0.0
        ryb = ry_f * (wa[5] - wa[4]) if ry_f and len(wa) >= 6 else 0.0

        if rx:
            wa[0] -= rx
            wa[1] += rx
        if rya:
            wa[2] -= rya
            wa[3] += rya
        if ryb:
            wa[4] -= ryb
            wa[5] += ryb

        self._last_rel_x = rx
        self._last_rel_ya = rya
        self._last_rel_yb = ryb

    def _apply_absolute_padding(self):
        px, py = self._axis_pad_x, self._axis_pad_y
        if px == 0 and py == 0:
            self._last_applied_pad_x = 0.0
            self._last_applied_pad_y = 0.0
            return
        wa = self.windowAxis
        wa[0] -= px
        wa[1] += px
        wa[2] -= py
        wa[3] += py
        if len(wa) >= 6:
            wa[4] -= py
            wa[5] += py
        self._last_applied_pad_x = px
        self._last_applied_pad_y = py

    def _apply_axis_padding(self):
        self._apply_relative_padding()
        self._apply_absolute_padding()

    def __calculateWindowBorders__(self):
        self._reverse_axis_padding()
        super().__calculateWindowBorders__()
        self._apply_axis_padding()

    def __setAxisPos__(self):
        self.firstAxis.addStartAndEnd(self.windowAxis[0], self.windowAxis[1])
        self.secondAxis.addStartAndEnd(self.windowAxis[2], self.windowAxis[3])
        if self._has_axis_breaks():
            # BrokenScale maps data_min -> 0, so translate needs no data offset.
            self.offset[0] = 0
            self.offset[1] = 0
        else:
            self.offset[0] += self.windowAxis[0] * self.scale[0]
            self.offset[1] += self.windowAxis[2] * self.scale[1]

        y_spine = self._first_mappable_spine_value(
            preferred=(
                [0] if self.secondAxis.hasNull else
                [self.windowAxis[3] if self.secondAxis.endNumber < 0 else self.windowAxis[2]]
            ),
            fallbacks=[self.windowAxis[2], self.windowAxis[3]],
            axis="y",
        )
        self.firstAxis.setPos(
            self.pixel(self.windowAxis[0], y_spine),
            self.pixel(self.windowAxis[1], y_spine),
        )
        self.firstAxis.finalize(self)

        x_spine = self._first_mappable_spine_value(
            preferred=(
                [0] if self.firstAxis.hasNull else
                [self.windowAxis[1] if self.firstAxis.endNumber < 0 else self.windowAxis[0]]
            ),
            fallbacks=[self.windowAxis[0], self.windowAxis[1]],
            axis="x",
        )
        self.secondAxis.setPos(
            self.pixel(x_spine, self.windowAxis[2]),
            self.pixel(x_spine, self.windowAxis[3]),
        )
        self.secondAxis.finalize(self)

    def _first_mappable_spine_value(self, preferred, fallbacks, axis: str):
        """Pick a data value for the spine that ``pixel`` can map."""
        seen = []
        for value in list(preferred) + list(fallbacks):
            if value in seen:
                continue
            seen.append(value)
            if axis == "y":
                px, py = self.pixel(self.windowAxis[0], value)
            else:
                px, py = self.pixel(value, self.windowAxis[2])
            if px is not None and py is not None:
                return value
        return fallbacks[0]

    def __prepare__(self):
        # finish making plot
        # fit "plot" into window

        x_map, y_map = self._build_break_scales()
        self.firstAxis._broken_scale = x_map if x_map.has_breaks else None
        self.secondAxis._broken_scale = y_map if y_map.has_breaks else None

        if x_map.has_breaks or y_map.has_breaks:
            self.scale = [self.width / x_map.total_length, self.height / y_map.total_length]
            self.__setAxisPos__()
            if x_map.has_breaks:
                self._addMarkersBroken_(self.firstAxis, x_map)
            else:
                self.firstAxis.autoAddMarkers(self)
            if y_map.has_breaks:
                self._addMarkersBroken_(self.secondAxis, y_map)
            else:
                self.secondAxis.autoAddMarkers(self)
        else:
            xLength = self.windowAxis[1] - self.windowAxis[0]
            yLength = self.windowAxis[3] - self.windowAxis[2]
            self.scale = [self.width/xLength,self.height/yLength]
            self.__setAxisPos__()
            self.firstAxis.autoAddMarkers(self)
            self.secondAxis.autoAddMarkers(self)

        self.firstAxis.checkCrossOvers(self,self.secondAxis)
        self.secondAxis.checkCrossOvers(self, self.firstAxis)

        if self.firstTitle: self.firstAxis.addTitle(self.firstTitle, self)
        if self.secondTitle: self.secondAxis.addTitle(self.secondTitle, self)

    def _segment_tick_markers(self, part, lo, hi, pixel_len, font):
        """Keep automatic ticks, always label the segment edges, drop crowded ones."""
        markers = list(part)
        for edge in (float(lo), float(hi)):
            if any(abs(m["pos"] - edge) <= 1e-7 * max(1.0, abs(edge)) for m in markers):
                continue
            markers.append({"text": koundTeX(edge), "pos": edge, "style": []})
        markers.sort(key=lambda m: m["pos"])
        if len(markers) <= 2 or pixel_len <= 0 or pixel_len < float(font) * 5.2:
            edges = []
            for edge in (markers[0], markers[-1]):
                if not edges or abs(edges[-1]["pos"] - edge["pos"]) > 1e-9:
                    edges.append(edge)
            return edges
        span = abs(float(hi) - float(lo)) or 1.0
        min_px = max(float(font) * 2.15, 1.0)

        def px(a, b):
            return abs(a - b) / span * pixel_len

        kept = [markers[0]]
        for marker in markers[1:-1]:
            if px(marker["pos"], kept[-1]["pos"]) >= min_px and px(marker["pos"], hi) >= min_px:
                kept.append(marker)
        end = markers[-1]
        if px(end["pos"], kept[-1]["pos"]) < min_px and len(kept) > 1:
            kept.pop()
        kept.append(end)
        return kept

    def _addMarkersBroken_(self, axis, scale_map: BrokenScale):
        """Add automatic markers on each visible segment; skip omitted intervals."""
        axis.setAttrMap(self.attrmap)
        markers = []
        full_start, full_end = axis.startNumber, axis.endNumber
        full_start_pos = tuple(axis.startPos)
        full_end_pos = tuple(axis.endPos)

        def spine_point(value):
            compressed = scale_map.compress(value)
            if compressed is None:
                return full_start_pos
            total = scale_map.total_length or 1.0
            frac = compressed / total
            return (
                full_start_pos[0] + (full_end_pos[0] - full_start_pos[0]) * frac,
                full_start_pos[1] + (full_end_pos[1] - full_start_pos[1]) * frac,
            )

        # Marker step logic is linear in data space per segment; disable the
        # piecewise getter while computing each piece.
        axis._broken_scale = None
        count_key = axis.numberOnAxisGoalReference
        font = float(self.getAttr("fontSize") or 50)
        explicit = self.getAttr(count_key)
        for lo, hi, _c0, _c1 in scale_map.segments:
            axis.addStartAndEnd(lo, hi)
            p0 = spine_point(lo)
            p1 = spine_point(hi)
            axis.setPos(p0, p1)
            axis.shapeLine.x0, axis.shapeLine.y0 = p0[0], p0[1]
            axis.shapeLine.x1, axis.shapeLine.y1 = p1[0], p1[1]
            pixel_len = vlen(vdiff(p0, p1))
            fit = max(2, int(pixel_len // max(font * 2.4, 1.0)))
            goal = max(2, min(int(explicit), fit)) if explicit else fit
            axis.setAttr(count_key, goal)
            try:
                part = axis.computeMarkersAutomatic(self)
            finally:
                axis.__attrs__.pop(count_key, None)
            for marker in self._segment_tick_markers(part, lo, hi, pixel_len, font):
                if scale_map.in_gap(marker["pos"]):
                    continue
                markers.append(marker)

        axis.addStartAndEnd(full_start, full_end)
        axis.setPos(full_start_pos, full_end_pos)
        axis.shapeLine.x0, axis.shapeLine.y0 = full_start_pos[0], full_start_pos[1]
        axis.shapeLine.x1, axis.shapeLine.y1 = full_end_pos[0], full_end_pos[1]
        axis._broken_scale = scale_map if scale_map.has_breaks else None

        unique = []
        seen = []
        for marker in markers:
            pos = marker["pos"]
            if any(abs(pos - s) <= 1e-9 * max(1.0, abs(s)) for s in seen):
                continue
            seen.append(pos)
            unique.append(marker)
        axis.addMarkersToAxis(unique, self)
        self._nudge_break_labels(axis, scale_map)

    def _nudge_break_labels(self, axis, scale_map: BrokenScale):
        """Slide numbers at a cut onto their segment so they stay out of the gap."""
        if not scale_map.has_breaks:
            return
        horizontal = axis.numberOnAxisGoalReference == "xNumbers"
        tol = 1e-6 * max(1.0, abs(scale_map.data_max - scale_map.data_min))
        for marker in axis.markers:
            label = getattr(marker, "textLabel", None)
            if label is None or label.width <= 0 or label.height <= 0:
                continue
            sign = 0
            if abs(marker.x - scale_map.data_max) > tol:
                for _lo, hi, _c0, _c1 in scale_map.segments:
                    if abs(marker.x - hi) <= tol:
                        sign = -1
                        break
            if sign == 0 and abs(marker.x - scale_map.data_min) > tol:
                for lo, _hi, _c0, _c1 in scale_map.segments:
                    if abs(marker.x - lo) <= tol:
                        sign = 1
                        break
            if sign == 0:
                continue
            if horizontal:
                label.push(sign * 0.46 * label.width, 0)
            else:
                label.push(0, sign * 0.46 * label.height)
        self._clear_labels_from_break_marks(axis, scale_map)

    def _clear_labels_from_break_marks(self, axis, scale_map: BrokenScale):
        """Move numbers off a break symbol when the symbol still meets them."""
        horizontal = axis.numberOnAxisGoalReference == "xNumbers"
        font = float(self.getAttr("fontSize") or 50)
        tick = float(self.getAttr("marker.tickLength") or 15)
        pad = max(6.0, font * 0.12)
        axis_scale = self.scale[0] if horizontal else self.scale[1]
        boxes = []
        for (lo, hi), (gap_start, gap_end, _gap_mid, mark) in zip(scale_map.breaks, scale_map.gaps):
            gap_px = abs(gap_end - gap_start) * axis_scale
            width, height = mark_extents(
                gap_px, tick, font, along_is_height=not horizontal, mark=mark,
            )
            cx, cy = axis.get((float(lo) + float(hi)) / 2.0)
            boxes.append((float(cx), float(cy), float(width), float(height)))

        for marker in axis.markers:
            label = getattr(marker, "textLabel", None)
            if label is None or label.width <= 0 or label.height <= 0:
                continue
            for _ in range(6):
                lx, ly, lw, lh = label.getBoundingBox()
                hit = None
                for cx, cy, width, height in boxes:
                    mx = cx - width / 2.0 - pad
                    my = cy - height / 2.0 - pad
                    mw = width + 2.0 * pad
                    mh = height + 2.0 * pad
                    if lx + lw <= mx or lx >= mx + mw or ly + lh <= my or ly >= my + mh:
                        continue
                    hit = (cx, mx, my, mw, mh)
                    break
                if hit is None:
                    break
                cx, mx, my, mw, mh = hit
                if horizontal:
                    if lx + lw / 2.0 <= cx:
                        label.push(-int((lx + lw) - mx) - 1, 0)
                    else:
                        label.push(int((mx + mw) - lx) + 1, 0)
                elif ly + lh / 2.0 <= cy:
                    label.push(0, -int((ly + lh) - my) - 1)
                else:
                    label.push(0, int((my + mh) - ly) + 1)

    def __addInnerContent__(self):
        """Bake zoom insets first (with main content when includeMain), then main content."""
        self.__zoom_surfaces__ = []
        for zoom in self.zoom_insets:
            surface = self.__bakeZoomInset__(zoom)
            self.__zoom_surfaces__.append((zoom, surface))
        # Clear batches of main objects before re-finalizing (zoom finalization polluted them)
        if self.zoom_insets and any(z.includeMain for z in self.zoom_insets):
            self.__clearObjectBatches__(self.objects)
        super().__addInnerContent__()

    def __clearObjectBatches__(self, objects):
        """Clear batch.objects and object state so they can be re-finalized cleanly."""
        for obj in objects:
            if hasattr(obj, 'batch') and hasattr(obj.batch, 'objects'):
                obj.batch.objects = []
            if hasattr(obj, 'fillbatch') and hasattr(obj.fillbatch, 'objects'):
                obj.fillbatch.objects = []
            if hasattr(obj, 'points'):
                obj.points = []
            if hasattr(obj, 'lines'):
                obj.lines = []
            if hasattr(obj, 'lineSegments'):
                obj.lineSegments = [[]]

    def __after__(self):
        """Add break marks, then zoom overlay shapes."""
        self.__addBreakOverlays__()
        for zoom, surface in getattr(self, '__zoom_surfaces__', []):
            self.__addZoomOverlay__(zoom, surface)

    def __addBreakOverlays__(self):
        """Mask omitted intervals and draw slash/wave marks on the spines."""
        x_map = self._x_break_scale
        y_map = self._y_break_scale
        if (x_map is None or not x_map.has_breaks) and (y_map is None or not y_map.has_breaks):
            return

        bg = self.getAttr("backgroundColor")
        axis_color = self.firstAxis.getAttr("axisColor")
        axis_width = max(1, int(self.firstAxis.getAttr("width") or 2))
        tick_length = float(self.getAttr("marker.tickLength") or 15)
        font_size = float(self.getAttr("fontSize") or 50)
        left, bottom, right, top = self.windowBox
        # Cover the spine stroke, which is centered on the frame and sticks out of it.
        bleed = axis_width + 2

        def compressed_to_pixel_x(compressed):
            return compressed * self.scale[0] - self.offset[0] + self.padding[0]

        def compressed_to_pixel_y(compressed):
            return compressed * self.scale[1] - self.offset[1] + self.padding[1]

        def hseg(x_a, x_b, y):
            if abs(x_b - x_a) < 0.5:
                return
            self.addDrawingFunction(
                shapes.Line(x_a, y, x_b, y, color=axis_color, width=axis_width),
                4,
            )

        def vseg(x, y_a, y_b):
            if abs(y_b - y_a) < 0.5:
                return
            self.addDrawingFunction(
                shapes.Line(x, y_a, x, y_b, color=axis_color, width=axis_width),
                4,
            )

        def open_spine(cx, cy, span, horizontal):
            """Cover the spine beside the symbol so the line does not run into it."""
            margin = max(font_size * 0.22, axis_width * 4.0, 14.0)
            cover = axis_width + 8.0
            half = span / 2.0
            for side in (-1.0, 1.0):
                edge = (cx if horizontal else cy) + side * half
                if horizontal:
                    x0 = edge - margin if side < 0 else edge
                    self.addDrawingFunction(
                        shapes.Rectangle(x0, cy - cover / 2.0, margin, cover, color=bg),
                        4,
                    )
                else:
                    y0 = edge - margin if side < 0 else edge
                    self.addDrawingFunction(
                        shapes.Rectangle(cx - cover / 2.0, y0, cover, margin, color=bg),
                        4,
                    )

        # Real spines, plus the opposite frame edge so the cut is a pair.
        x_axis_y = float(self.firstAxis.startPos[1])
        y_axis_x = float(self.secondAxis.startPos[0])
        x_far = top if abs(x_axis_y - bottom) <= abs(x_axis_y - top) else bottom
        y_far = right if abs(y_axis_x - left) <= abs(y_axis_x - right) else left

        if x_map is not None and x_map.has_breaks:
            # Spine pieces stop at each gap. A segment that ran out to the frame
            # would paint over every other cut.
            pieces = []
            for gap_start, gap_end, gap_mid, mark in x_map.gaps:
                x0 = compressed_to_pixel_x(gap_start)
                x1 = compressed_to_pixel_x(gap_end)
                lo, hi = sorted((x0, x1))
                pieces.append((lo, hi, compressed_to_pixel_x(gap_mid), mark))
            pieces.sort(key=lambda item: item[0])
            for lo, hi, _cx, _mark in pieces:
                draw_gap_mask(self, lo, bottom - bleed, hi, top + bleed, bg, z=3, pad=bleed)
            for spine_y in (x_axis_y, x_far):
                cursor = left
                placed = []
                for lo, hi, cx, mark in pieces:
                    hseg(cursor, lo, spine_y)
                    along, across = mark_extents(
                        hi - lo, tick_length, font_size, along_is_height=False, mark=mark,
                    )
                    placed.append((cx, mark, along, across))
                    cursor = hi
                hseg(cursor, right, spine_y)
                for cx, mark, along, across in placed:
                    draw_break_mark(
                        self, mark, cx, spine_y,
                        color=axis_color, width=axis_width,
                        along=along, across=across, z=5,
                    )
                    open_spine(cx, spine_y, along, True)
                    self.include(cx, spine_y, along, across)

        if y_map is not None and y_map.has_breaks:
            pieces = []
            for gap_start, gap_end, gap_mid, mark in y_map.gaps:
                y0 = compressed_to_pixel_y(gap_start)
                y1 = compressed_to_pixel_y(gap_end)
                lo, hi = sorted((y0, y1))
                pieces.append((lo, hi, compressed_to_pixel_y(gap_mid), mark))
            pieces.sort(key=lambda item: item[0])
            for lo, hi, _cy, _mark in pieces:
                draw_gap_mask(self, left - bleed, lo, right + bleed, hi, bg, z=3, pad=bleed)
            for spine_x in (y_axis_x, y_far):
                cursor = bottom
                placed = []
                for lo, hi, cy, mark in pieces:
                    vseg(spine_x, cursor, lo)
                    screen_w, screen_h = mark_extents(
                        hi - lo, tick_length, font_size, along_is_height=True, mark=mark,
                    )
                    placed.append((cy, mark, screen_w, screen_h))
                    cursor = hi
                vseg(spine_x, cursor, top)
                for cy, mark, screen_w, screen_h in placed:
                    draw_break_mark(
                        self, mark, spine_x, cy,
                        color=axis_color, width=axis_width,
                        along=screen_h, across=screen_w, z=5, vertical=True,
                    )
                    open_spine(spine_x, cy, screen_h, False)
                    self.include(spine_x, cy, screen_w, screen_h)

    def __bakeZoomInset__(self, zoom):
        """Bake zoom plot and return rendered surface. Finalizes main objects with zoom view when includeMain."""
        from .empty import EmptyWindow, EmptyPlot

        inset_w, inset_h = zoom.size
        x0, x1, y0, y1 = zoom.windowAxis
        zoom_x_range = x1 - x0
        zoom_y_range = y1 - y0
        main_x_range = self.windowAxis[1] - self.windowAxis[0]
        main_y_range = self.windowAxis[3] - self.windowAxis[2]

        zoom_plot_render_scale = compute_render_scale(
            self.width, self.height, main_x_range, main_y_range,
            inset_w, inset_h, zoom_x_range, zoom_y_range,
        )

        zoom_plot = EmptyPlot(zoom.windowAxis) if zoom.showAxes else EmptyWindow(zoom.windowAxis)
        zoom_plot.renderScale = zoom_plot_render_scale
        zoom_plot.showProgressBar = False
        zoom_plot.printDebugInfo = False
        zoom_plot.showLegend = False
        zoom_plot.style({
            'axis.showArrow': False,
            'marker.showLine': True,
            'xNumbers': 5,
            'yNumbers': 5,
        })
        zoom_plot.attrmap.setAttr('width', inset_w)
        zoom_plot.attrmap.setAttr('height', inset_h)
        zoom_plot.attrmap.setAttr('outerPadding', (0, 0, 0, 0))
        zoom_plot.attrmap.setAttr('fontSize', max(1, int(self.getAttr('fontSize') * 0.6)))
        zoom_plot.attrmap.setAttr('backgroundColor', self.getAttr('backgroundColor'))
        zoom_plot.attrmap.setAttr('color', self.getAttr('color'))

        if zoom.includeMain:
            for obj in self.objects:
                zoom_plot.add(obj)
        for obj in zoom.objects:
            zoom_plot.add(obj)

        zoom_plot.__bake__()
        return zoom_plot.__paint__(BytesIO())

    def __addZoomOverlay__(self, zoom, zoom_surface):
        """Add overlay shapes for a zoom inset."""
        inset_w, inset_h = zoom.size
        surf_w = zoom_surface.width
        surf_h = zoom_surface.height
        margin = zoom.margin
        x0, x1, y0, y1 = zoom.windowAxis[:4]
        pos = zoom.position

        # Inset position (bottom-left corner in plot coords; ImageShape uses y as bottom)
        use_preset = not (isinstance(pos, (tuple, list)) and len(pos) >= 2)
        if not use_preset:
            placed = self.pixel(pos[0], pos[1])
            if placed[0] is None or placed[1] is None:
                # The requested corner sits in an omitted interval.
                use_preset = True
                pos = "top-left"
            else:
                inset_x, inset_y = placed
        if use_preset:
            if pos == 'top-left':
                inset_x = self.padding[0] + margin
                inset_y = self.padding[1] + self.height - surf_h - margin
            elif pos == 'top-right':
                inset_x = self.padding[0] + self.width - surf_w - margin
                inset_y = self.padding[1] + self.height - surf_h - margin
            elif pos == 'bottom-left':
                inset_x = self.padding[0] + margin
                inset_y = self.padding[1] + margin
            else:
                inset_x = self.padding[0] + self.width - surf_w - margin
                inset_y = self.padding[1] + margin

        # A selection rectangle only exists when every corner maps and the
        # zoom window does not cross an omitted interval.
        mapped = [self.pixel(xv, yv) for xv, yv in ((x0, y0), (x1, y0), (x0, y1), (x1, y1))]
        crosses = self.axis_crosses_break("x", x0, x1) or self.axis_crosses_break("y", y0, y1)
        selection_ok = (
            not crosses
            and all(px is not None and py is not None for px, py in mapped)
        )
        if selection_ok:
            sel_left = min(px for px, _py in mapped)
            sel_right = max(px for px, _py in mapped)
            sel_bottom = min(py for _px, py in mapped)
            sel_top = max(py for _px, py in mapped)

        # Zoom overlay: draw on top of everything (z=1000)
        Z_ZOOM = 1000
        # Zoom image (y is bottom in plot coords)
        self.addDrawingFunction(shapes.Image(zoom_surface, int(inset_x), int(inset_y)), z=Z_ZOOM)

        # Inset border (frame)
        border = zoom.selectionBoxColor
        self.addDrawingFunction(shapes.Line(inset_x, inset_y, inset_x + surf_w, inset_y, color=border, width=2), z=Z_ZOOM + 1)
        self.addDrawingFunction(shapes.Line(inset_x + surf_w, inset_y, inset_x + surf_w, inset_y + surf_h, color=border, width=2), z=Z_ZOOM + 1)
        self.addDrawingFunction(shapes.Line(inset_x + surf_w, inset_y + surf_h, inset_x, inset_y + surf_h, color=border, width=2), z=Z_ZOOM + 1)
        self.addDrawingFunction(shapes.Line(inset_x, inset_y + surf_h, inset_x, inset_y, color=border, width=2), z=Z_ZOOM + 1)

        # Selection box and connectors need a single on-screen rectangle.
        if selection_ok:
            w = zoom.selectionBoxWidth
            c = zoom.selectionBoxColor
            self.addDrawingFunction(shapes.Line(sel_left, sel_bottom, sel_right, sel_bottom, color=c, width=w), z=Z_ZOOM + 1)
            self.addDrawingFunction(shapes.Line(sel_right, sel_bottom, sel_right, sel_top, color=c, width=w), z=Z_ZOOM + 1)
            self.addDrawingFunction(shapes.Line(sel_right, sel_top, sel_left, sel_top, color=c, width=w), z=Z_ZOOM + 1)
            self.addDrawingFunction(shapes.Line(sel_left, sel_top, sel_left, sel_bottom, color=c, width=w), z=Z_ZOOM + 1)

        # Connector lines: 2 lines - connect the edge of selection that faces the inset
        # to the corresponding edge of the inset. Use connectorCorners to override: "left-right",
        # "right-left", "left-left", "right-right", or "auto" for automatic.
        if selection_ok and zoom.connectorLines:
            lc = zoom.connectorColor
            lw = zoom.connectorWidth
            sel_bl = (sel_left, sel_bottom)
            sel_br = (sel_right, sel_bottom)
            sel_tr = (sel_right, sel_top)
            sel_tl = (sel_left, sel_top)
            ins_bl = (inset_x, inset_y)
            ins_br = (inset_x + surf_w, inset_y)
            ins_tr = (inset_x + surf_w, inset_y + surf_h)
            ins_tl = (inset_x, inset_y + surf_h)
            corners = zoom.connectorCorners
            if corners == "auto":
                mode = connector_placement(
                    inset_x, inset_y, surf_w, surf_h,
                    sel_left, sel_right, sel_bottom, sel_top, pos
                )
                if mode == "right":
                    # Inset to the right: top right-right, bottom left-left (avoids crossing)
                    self.addDrawingFunction(shapes.Line(sel_tr[0], sel_tr[1], ins_tr[0], ins_tr[1], color=lc, width=lw), z=Z_ZOOM + 1)
                    self.addDrawingFunction(shapes.Line(sel_bl[0], sel_bl[1], ins_bl[0], ins_bl[1], color=lc, width=lw), z=Z_ZOOM + 1)
                    corners = None  # already drawn
                elif mode == "left":
                    # Inset to the left: top right-left, bottom right-left (avoids crossing)
                    self.addDrawingFunction(shapes.Line(sel_tr[0], sel_tr[1], ins_tl[0], ins_tl[1], color=lc, width=lw), z=Z_ZOOM + 1)
                    self.addDrawingFunction(shapes.Line(sel_br[0], sel_br[1], ins_bl[0], ins_bl[1], color=lc, width=lw), z=Z_ZOOM + 1)
                    corners = None  # already drawn
                elif mode == "vertical":
                    # Inset above or below: connect corresponding corners (top-to-top, bottom-to-bottom)
                    self.addDrawingFunction(shapes.Line(sel_tl[0], sel_tl[1], ins_tl[0], ins_tl[1], color=lc, width=lw), z=Z_ZOOM + 1)
                    self.addDrawingFunction(shapes.Line(sel_tr[0], sel_tr[1], ins_tr[0], ins_tr[1], color=lc, width=lw), z=Z_ZOOM + 1)
                    self.addDrawingFunction(shapes.Line(sel_bl[0], sel_bl[1], ins_bl[0], ins_bl[1], color=lc, width=lw), z=Z_ZOOM + 1)
                    self.addDrawingFunction(shapes.Line(sel_br[0], sel_br[1], ins_br[0], ins_br[1], color=lc, width=lw), z=Z_ZOOM + 1)
                    corners = None  # already drawn
                else:
                    corners = "left-right"  # mode == "left-right"
            if corners == "right-left":
                self.addDrawingFunction(shapes.Line(sel_tr[0], sel_tr[1], ins_tl[0], ins_tl[1], color=lc, width=lw), z=Z_ZOOM + 1)
                self.addDrawingFunction(shapes.Line(sel_br[0], sel_br[1], ins_bl[0], ins_bl[1], color=lc, width=lw), z=Z_ZOOM + 1)
            elif corners == "left-right":
                self.addDrawingFunction(shapes.Line(sel_tl[0], sel_tl[1], ins_tr[0], ins_tr[1], color=lc, width=lw), z=Z_ZOOM + 1)
                self.addDrawingFunction(shapes.Line(sel_bl[0], sel_bl[1], ins_br[0], ins_br[1], color=lc, width=lw), z=Z_ZOOM + 1)
            elif corners == "left-left":
                self.addDrawingFunction(shapes.Line(sel_tl[0], sel_tl[1], ins_tl[0], ins_tl[1], color=lc, width=lw), z=Z_ZOOM + 1)
                self.addDrawingFunction(shapes.Line(sel_bl[0], sel_bl[1], ins_bl[0], ins_bl[1], color=lc, width=lw), z=Z_ZOOM + 1)
            elif corners == "right-right":
                self.addDrawingFunction(shapes.Line(sel_tr[0], sel_tr[1], ins_tr[0], ins_tr[1], color=lc, width=lw), z=Z_ZOOM + 1)
                self.addDrawingFunction(shapes.Line(sel_br[0], sel_br[1], ins_br[0], ins_br[1], color=lc, width=lw), z=Z_ZOOM + 1)

    def zoom(
        self,
        x0: float = None,
        x1: float = None,
        y0: float = None,
        y1: float = None,
        position: str = "top-left",
        size: tuple = (400, 300),
        showAxes: bool = True,
        connectorLines: bool = True,
        connectorCorners: str = "auto",
        includeMain: bool = True,
        margin: int = 20,
        selectionBoxWidth: int = 3,
        selectionBoxColor: tuple = (0, 0, 0, 255),
        connectorWidth: int = 2,
        connectorColor: tuple = (0, 0, 0, 255),
    ):
        """
        Create a zoom inset (magnifying glass) showing a magnified view of a region.
        Returns a linked subplot where objects added via zoom.add() appear only in the inset.

        Parameters
        ----------
        x0, x1, y0, y1 : float
            Data coordinates of the zoom region. Can also pass as zoom([x0, x1, y0, y1]).
        position : str or tuple, optional
            Preset: 'top-left', 'top-right', 'bottom-left', 'bottom-right'.
            Or (x, y) in data coordinates for the bottom-left corner of the inset.
            Default 'top-left'.
        size : tuple, optional
            (width, height) of inset in pixels. Default (400, 300).
        showAxes : bool, optional
            Whether to show axes in the inset. Default True.
        connectorLines : bool, optional
            Whether to draw connector lines. Default True.

        Returns
        -------
        ZoomInset
            Plot-like object with .add() for inset-only content.

        Examples
        --------
        >>> zoom = plt.zoom(620, 740, 4.4, 5.2)
        >>> zoom.add(kaxe.Points2D([680], [4.8]))
        """
        if x1 is None and y0 is None and y1 is None and isinstance(x0, (list, tuple)):
            region = x0
            x0, x1, y0, y1 = region[0], region[1], region[2], region[3]
        inset = ZoomInset(
            self, x0, x1, y0, y1,
            position=position,
            size=size,
            showAxes=showAxes,
            connectorLines=connectorLines,
            connectorCorners=connectorCorners,
            includeMain=includeMain,
            margin=margin,
            selectionBoxWidth=selectionBoxWidth,
            selectionBoxColor=selectionBoxColor,
            connectorWidth=connectorWidth,
            connectorColor=connectorColor,
        )
        self.zoom_insets.append(inset)
        return inset

    # special api
    def title(self, first=None, second=None):
        """
        Adds title to the plot.
        
        Parameters
        ----------
        first : str, optional
            Title for the first axis.
        second : str, optional
            Title for the second axis.

        Returns
        -------
        Kaxe.Plot
            The active plotting window
        
        """

        self.firstTitle = first
        self.secondTitle = second
        return self


    # more translations
    def pixel(self, x:int, y:int) -> tuple:
        """
        para: abstract value
        return: pixel values according to axis
        """

        if self._has_axis_breaks():
            cx, cy = self._compress_xy(x, y)
            if cx is None or cy is None:
                return None, None
            return self.translate(cx, cy)

        return self.translate(x,y)


    def inversepixel(self, x:int, y:int):
        """
        para: pixel values according to axis
        return abstract value
        """
        cx, cy = self.inversetranslate(x, y)
        if self._has_axis_breaks():
            return self._expand_xy(cx, cy)
        return cx, cy
