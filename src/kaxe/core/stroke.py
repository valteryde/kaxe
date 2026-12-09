"""Polyline clipping and round-join strokes.

A connected series is clipped to the axes rectangle, then drawn as one
antialiased stroke. Round caps on each segment overlap at corners, which is
a round join: the outline bends on a circle of radius half the line width
instead of piling up into a thicker corner. Coverage is accumulated with a
maximum and blended once, and an optional clip rectangle drops any part of
that stroke that would spill past the axes.
"""

from __future__ import annotations

import math

import numpy as np

from .color import to_rgba
from .line import blendAlphaMask

_DEDUPE_EPS = 1e-6
_JOIN_EPS = 1e-4


def _finite_xy(point) -> tuple[float, float] | None:
    if point is None or len(point) < 2:
        return None
    x = float(point[0])
    y = float(point[1])
    if not (math.isfinite(x) and math.isfinite(y)):
        return None
    return x, y


def _near(a, b, eps: float) -> bool:
    return abs(a[0] - b[0]) <= eps and abs(a[1] - b[1]) <= eps


def _as_box(box) -> tuple[float, float, float, float] | None:
    if box is None:
        return None
    xmin, ymin, xmax, ymax = box
    return float(xmin), float(ymin), float(xmax), float(ymax)


def _runs(points) -> list[list[tuple[float, float]]]:
    """Split on missing or non-finite samples and drop consecutive duplicates."""
    runs: list[list[tuple[float, float]]] = []
    run: list[tuple[float, float]] = []
    for point in points:
        xy = _finite_xy(point)
        if xy is None:
            if run:
                runs.append(run)
                run = []
            continue
        if run and _near(run[-1], xy, _DEDUPE_EPS):
            continue
        run.append(xy)
    if run:
        runs.append(run)
    return runs


def clip_segment_to_rect(p0, p1, box) -> tuple[tuple[float, float], tuple[float, float]] | None:
    """Liang–Barsky clip of one segment to an inclusive ``(xmin, ymin, xmax, ymax)`` box."""
    rect = _as_box(box)
    if rect is None:
        a = _finite_xy(p0)
        b = _finite_xy(p1)
        if a is None or b is None:
            return None
        return a, b

    a = _finite_xy(p0)
    b = _finite_xy(p1)
    if a is None or b is None:
        return None

    xmin, ymin, xmax, ymax = rect
    x0, y0 = a
    x1, y1 = b
    dx = x1 - x0
    dy = y1 - y0
    # p/q correspond to left, right, bottom, top.
    p = (-dx, dx, -dy, dy)
    q = (x0 - xmin, xmax - x0, y0 - ymin, ymax - y0)
    u0 = 0.0
    u1 = 1.0
    for pi, qi in zip(p, q):
        if abs(pi) < 1e-12:
            if qi < 0.0:
                return None
            continue
        t = qi / pi
        if pi < 0.0:
            if t > u1:
                return None
            if t > u0:
                u0 = t
        else:
            if t < u0:
                return None
            if t < u1:
                u1 = t
    if u0 > u1:
        return None
    return (x0 + u0 * dx, y0 + u0 * dy), (x0 + u1 * dx, y0 + u1 * dy)


def clip_polyline_to_rect(points, box) -> list[list[tuple[float, float]]]:
    """Clip a polyline to ``box``.

    Segments that cross an edge are trimmed to the intersection. A run that
    leaves the rectangle and comes back becomes two subpaths, so the outside
    excursion is omitted instead of being pinned to a corner of the box.
    ``box`` is ``(xmin, ymin, xmax, ymax)`` in the same space as ``points``.
    ``None`` only drops duplicates and non-finite samples.
    """
    rect = _as_box(box)
    subpaths: list[list[tuple[float, float]]] = []
    for run in _runs(points):
        if rect is None:
            if len(run) >= 2:
                subpaths.append(run)
            continue
        current: list[tuple[float, float]] = []
        for i in range(len(run) - 1):
            clipped = clip_segment_to_rect(run[i], run[i + 1], rect)
            if clipped is None:
                if len(current) >= 2:
                    subpaths.append(current)
                current = []
                continue
            a, b = clipped
            if _near(a, b, _JOIN_EPS):
                continue
            if not current:
                current = [a, b]
                continue
            if _near(current[-1], a, _JOIN_EPS):
                if not _near(current[-1], b, _JOIN_EPS):
                    current.append(b)
            else:
                if len(current) >= 2:
                    subpaths.append(current)
                current = [a, b]
        if len(current) >= 2:
            subpaths.append(current)
    return subpaths


def split_dashes(points, dash_length: float) -> list[list[tuple[float, float]]]:
    """Alternate dash and gap of ``dash_length`` along arc length.

    A corner that lands inside a dash stays in that dash, so the stroke can
    bend instead of cutting across the corner.
    """
    pts = [_finite_xy(p) for p in points]
    clean = [p for p in pts if p is not None]
    if len(clean) < 2:
        return []
    if dash_length is None or dash_length <= 0:
        return [clean]

    dashes: list[list[tuple[float, float]]] = []
    drawing = True
    remain = float(dash_length)
    current: list[tuple[float, float]] = [clean[0]]

    for i in range(len(clean) - 1):
        x0, y0 = clean[i]
        x1, y1 = clean[i + 1]
        dx = x1 - x0
        dy = y1 - y0
        seg_len = math.hypot(dx, dy)
        if seg_len <= 1e-9:
            continue
        traveled = 0.0
        while seg_len - traveled > 1e-8:
            step = remain if remain < seg_len - traveled else seg_len - traveled
            traveled += step
            if seg_len - traveled <= 1e-8:
                pt = (x1, y1)
            else:
                t = traveled / seg_len
                pt = (x0 + t * dx, y0 + t * dy)
            remain -= step
            if drawing and not _near(current[-1], pt, _DEDUPE_EPS):
                current.append(pt)
            if remain <= 1e-8:
                if drawing and len(current) >= 2:
                    dashes.append(current)
                drawing = not drawing
                remain = float(dash_length)
                current = [pt] if drawing else []
    if drawing and len(current) >= 2:
        dashes.append(current)
    return dashes


def dotted_centers(points, spacing: float) -> list[tuple[float, float]]:
    """Dot centers spaced along the polyline, including the first vertex."""
    pts = [p for p in (_finite_xy(point) for point in points) if p is not None]
    if not pts:
        return []
    if spacing is None or spacing <= 0 or len(pts) == 1:
        return pts

    centers = [pts[0]]
    carry = 0.0
    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        dx = x1 - x0
        dy = y1 - y0
        seg_len = math.hypot(dx, dy)
        if seg_len <= 1e-9:
            continue
        pos = 0.0
        while carry + (seg_len - pos) >= spacing - 1e-9:
            need = spacing - carry
            pos += need
            if seg_len - pos <= 1e-8:
                pt = (x1, y1)
            else:
                t = pos / seg_len
                pt = (x0 + t * dx, y0 + t * dy)
            centers.append(pt)
            carry = 0.0
        carry += seg_len - pos
    return centers


def _pixel_limits(surface_size, clip_box):
    """Inclusive-exclusive pixel window whose centers lie inside the clip."""
    surf_w, surf_h = surface_size
    if clip_box is None:
        return 0, 0, surf_w, surf_h
    xmin, ymin, xmax, ymax = clip_box
    x_lo = max(0, math.ceil(xmin - 0.5))
    y_lo = max(0, math.ceil(ymin - 0.5))
    x_hi = min(surf_w, math.floor(xmax - 0.5) + 1)
    y_hi = min(surf_h, math.floor(ymax - 0.5) + 1)
    return int(x_lo), int(y_lo), int(x_hi), int(y_hi)


def _capsule_bounds(x0, y0, x1, y1, radius, xlim, ylim):
    pad = radius + 1.0
    x_lo = max(xlim[0], math.floor(min(x0, x1) - pad))
    y_lo = max(ylim[0], math.floor(min(y0, y1) - pad))
    x_hi = min(xlim[1], math.ceil(max(x0, x1) + pad))
    y_hi = min(ylim[1], math.ceil(max(y0, y1) + pad))
    if x_lo >= x_hi or y_lo >= y_hi:
        return None
    return int(x_lo), int(y_lo), int(x_hi), int(y_hi)


def _splat_capsule(mask, origin_x, origin_y, x0, y0, x1, y1, radius):
    pad = radius + 1.0
    x_lo = max(origin_x, math.floor(min(x0, x1) - pad))
    y_lo = max(origin_y, math.floor(min(y0, y1) - pad))
    x_hi = min(origin_x + mask.shape[1], math.ceil(max(x0, x1) + pad))
    y_hi = min(origin_y + mask.shape[0], math.ceil(max(y0, y1) + pad))
    x_lo, y_lo, x_hi, y_hi = int(x_lo), int(y_lo), int(x_hi), int(y_hi)
    if x_lo >= x_hi or y_lo >= y_hi:
        return

    xs = np.arange(x_lo, x_hi, dtype=np.float64) + 0.5
    ys = np.arange(y_lo, y_hi, dtype=np.float64) + 0.5
    px = xs[None, :]
    py = ys[:, None]
    dx = x1 - x0
    dy = y1 - y0
    len2 = dx * dx + dy * dy
    if len2 <= 1e-12:
        dist = np.hypot(px - x0, py - y0)
    else:
        t = ((px - x0) * dx + (py - y0) * dy) / len2
        np.clip(t, 0.0, 1.0, out=t)
        dist = np.hypot(px - (x0 + t * dx), py - (y0 + t * dy))
    cov = np.clip(radius + 0.5 - dist, 0.0, 1.0)
    sl_y = slice(y_lo - origin_y, y_hi - origin_y)
    sl_x = slice(x_lo - origin_x, x_hi - origin_x)
    mask[sl_y, sl_x] = np.maximum(mask[sl_y, sl_x], cov)


def _raster_stroke(surface, segments, circles, stroke_radius, circle_radius, color, clip_box):
    if stroke_radius <= 0 and circle_radius <= 0:
        return
    x_lim0, y_lim0, x_lim1, y_lim1 = _pixel_limits(surface.size, clip_box)
    if x_lim0 >= x_lim1 or y_lim0 >= y_lim1:
        return
    xlim = (x_lim0, x_lim1)
    ylim = (y_lim0, y_lim1)

    bounds = []
    for x0, y0, x1, y1 in segments:
        if not all(math.isfinite(v) for v in (x0, y0, x1, y1)):
            continue
        box = _capsule_bounds(x0, y0, x1, y1, stroke_radius, xlim, ylim)
        if box is not None:
            bounds.append(box)
    for cx, cy in circles:
        if not (math.isfinite(cx) and math.isfinite(cy)):
            continue
        box = _capsule_bounds(cx, cy, cx, cy, circle_radius, xlim, ylim)
        if box is not None:
            bounds.append(box)
    if not bounds:
        return

    origin_x = min(b[0] for b in bounds)
    origin_y = min(b[1] for b in bounds)
    x_hi = max(b[2] for b in bounds)
    y_hi = max(b[3] for b in bounds)
    mask = np.zeros((y_hi - origin_y, x_hi - origin_x), dtype=np.float32)

    if stroke_radius > 0:
        for x0, y0, x1, y1 in segments:
            if not all(math.isfinite(v) for v in (x0, y0, x1, y1)):
                continue
            _splat_capsule(mask, origin_x, origin_y, x0, y0, x1, y1, stroke_radius)
    if circle_radius > 0:
        for cx, cy in circles:
            if not (math.isfinite(cx) and math.isfinite(cy)):
                continue
            _splat_capsule(mask, origin_x, origin_y, cx, cy, cx, cy, circle_radius)

    r, g, b, alpha = color
    aa = np.rint(mask * alpha).astype(np.uint16)
    if not np.any(aa):
        return
    blendAlphaMask(surface, origin_x, origin_y, x_hi, y_hi, r, g, b, aa)


def draw_polyline(
    surface,
    points,
    color,
    width: float,
    clip_box=None,
    *,
    dashed: bool = False,
    dashed_dist: float = 30,
    dotted: bool = False,
    dotted_dist: float = 30,
) -> None:
    """Draw ``points`` with a constant-width round-join stroke.

    ``points`` and ``clip_box`` share a coordinate space whose y grows downward,
    matching the Pillow surface. ``clip_box`` is ``(xmin, ymin, xmax, ymax)``.
    """
    if width is None or width <= 0 or surface is None:
        return
    surf_w, surf_h = surface.size
    if surf_w <= 0 or surf_h <= 0:
        return

    rgba = to_rgba(color)
    if rgba[3] <= 0:
        return

    rect = _as_box(clip_box)
    subpaths = clip_polyline_to_rect(points, rect)
    if not subpaths:
        return

    if dotted:
        centers = []
        for sub in subpaths:
            centers.extend(dotted_centers(sub, dotted_dist))
        _raster_stroke(surface, [], centers, 0.0, float(width), rgba, rect)
        return

    pieces = []
    if dashed:
        for sub in subpaths:
            pieces.extend(split_dashes(sub, dashed_dist))
    else:
        pieces = subpaths

    segments = []
    for piece in pieces:
        for i in range(len(piece) - 1):
            x0, y0 = piece[i]
            x1, y1 = piece[i + 1]
            segments.append((x0, y0, x1, y1))
    _raster_stroke(surface, segments, [], float(width) * 0.5, 0.0, rgba, rect)
