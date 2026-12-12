"""Broken-axis scales and break marks for Cartesian plots."""

from __future__ import annotations

import math
from typing import Iterable, List, Optional, Sequence, Tuple, Union

from ..core.shapes import shapes

BreakMark = str  # "slash" | "wave"
BreakInterval = Tuple[float, float]


def normalize_mark(mark: str) -> str:
    key = str(mark).strip().lower()
    if key in ("slash", "slashes", "//"):
        return "slash"
    if key in ("wave", "sine", "~", "wavy"):
        return "wave"
    raise ValueError(f"Unknown break mark {mark!r}; expected 'slash' or 'wave'")


def _clip_interval(lo: float, hi: float, d0: float, d1: float) -> Optional[BreakInterval]:
    a = max(min(lo, hi), min(d0, d1))
    b = min(max(lo, hi), max(d0, d1))
    if b <= a:
        return None
    return (float(a), float(b))


def readable_shares(weights: Sequence[float], floor: float = 0.28) -> List[float]:
    """Lift very short segments so a plateau is not drawn as a sliver."""
    fracs = [max(float(w), 1e-12) for w in weights]
    total = sum(fracs) or 1.0
    fracs = [w / total for w in fracs]
    n = len(fracs)
    if n <= 1:
        return fracs
    floor = min(floor, 0.9 / n)
    for _ in range(n):
        small = [i for i, frac in enumerate(fracs) if frac < floor - 1e-12]
        if not small:
            break
        large = [i for i in range(n) if i not in small]
        large_mass = sum(fracs[i] for i in large)
        deficit = sum(floor - fracs[i] for i in small)
        if large_mass <= deficit + 1e-9:
            return [1.0 / n] * n
        for i in small:
            fracs[i] = floor
        scale = (1.0 - floor * len(small)) / large_mass
        for i in large:
            fracs[i] *= scale
    return fracs


def merge_intervals(intervals: Iterable[BreakInterval]) -> List[BreakInterval]:
    items = sorted((float(a), float(b)) for a, b in intervals if b > a)
    if not items:
        return []
    merged = [list(items[0])]
    for a, b in items[1:]:
        if a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [(a, b) for a, b in merged]


class AxisBreak:
    """One omitted interval on an axis."""

    __slots__ = ("lo", "hi", "mark", "widths", "gap")

    def __init__(
        self,
        lo: float,
        hi: float,
        *,
        mark: str = "slash",
        widths: Optional[Sequence[float]] = None,
        gap: Optional[float] = None,
    ):
        if hi == lo:
            raise ValueError("break interval must have nonzero length")
        self.lo = float(min(lo, hi))
        self.hi = float(max(lo, hi))
        self.mark = normalize_mark(mark)
        self.widths = None if widths is None else tuple(float(w) for w in widths)
        self.gap = None if gap is None else float(gap)
        if self.gap is not None and not (0.0 < self.gap < 0.5):
            raise ValueError("break gap must be in (0, 0.5)")
        if self.widths is not None:
            if any(w <= 0 for w in self.widths):
                raise ValueError("break widths must be positive")


class BrokenScale:
    """Piecewise map from data values to a continuous compressed coordinate."""

    def __init__(
        self,
        data_min: float,
        data_max: float,
        breaks: Sequence[AxisBreak],
        *,
        default_gap: float = 0.12,
    ):
        d0 = float(min(data_min, data_max))
        d1 = float(max(data_min, data_max))
        if not math.isfinite(d0) or not math.isfinite(d1):
            d0, d1 = 0.0, 1.0
        if d1 == d0:
            d1 = d0 + 1.0

        clipped = []
        marks = []
        width_sets = []
        gap_values = []
        for br in breaks:
            iv = _clip_interval(br.lo, br.hi, d0, d1)
            if iv is None:
                continue
            if iv[0] <= d0 and iv[1] >= d1:
                raise ValueError("break removes the entire axis window")
            clipped.append(iv)
            marks.append(br.mark)
            width_sets.append(br.widths)
            gap_values.append(br.gap)

        merged = merge_intervals(clipped)
        merged_marks = []
        for a, b in merged:
            mark = "slash"
            for (ca, cb), m in zip(clipped, marks):
                if not (cb <= a or ca >= b):
                    mark = m
                    break
            merged_marks.append(mark)

        visible: List[BreakInterval] = []
        cursor = d0
        for a, b in merged:
            if a > cursor:
                visible.append((cursor, a))
            cursor = max(cursor, b)
        if cursor < d1:
            visible.append((cursor, d1))
        if not visible:
            raise ValueError("break removes the entire axis window")

        # No breaks: identity shift into [0, span] so a single broken axis can
        # still share pixel() with an unbroken partner.
        if not merged:
            span = d1 - d0
            self.data_min = d0
            self.data_max = d1
            self.breaks = []
            self.marks = []
            self.segments = [(d0, d1, 0.0, span)]
            self.gaps = []
            self.total_length = span
            return

        n_gaps = len(merged)
        gap_fraction = default_gap
        for g in gap_values:
            if g is not None:
                gap_fraction = g
                break
        gap_fraction = min(max(gap_fraction, 0.01), 0.45)
        max_gap = 0.45 / n_gaps
        gap_fraction = min(gap_fraction, max_gap)

        widths = None
        for w in width_sets:
            if w is not None:
                widths = w
                break
        # Stale widths from an earlier breakx call are ignored once more
        # breaks change the visible-segment count.
        if widths is not None and len(widths) != len(visible):
            widths = None
        if widths is None:
            weights = readable_shares([max(hi - lo, 1e-12) for lo, hi in visible])
        else:
            weights = [float(w) for w in widths]
        weight_sum = sum(weights) or 1.0
        weight_by_segment = {
            (lo, hi): w for (lo, hi), w in zip(visible, weights)
        }

        # Keep compressed length in data units so unbroken partner axes stay
        # comparable: content equals the kept data span.
        kept = sum(hi - lo for lo, hi in visible)
        gap_each = (gap_fraction / max(1e-9, (1.0 - n_gaps * gap_fraction))) * kept
        content = kept

        segments: List[Tuple[float, float, float, float]] = []
        gaps: List[Tuple[float, float, float, str]] = []
        c = 0.0
        cursor = d0
        for (a, b), mark in zip(merged, merged_marks):
            if a > cursor:
                lo, hi = cursor, a
                span = content * (weight_by_segment[(lo, hi)] / weight_sum)
                segments.append((lo, hi, c, c + span))
                c += span
            gap_start = c
            gap_end = c + gap_each
            gaps.append((gap_start, gap_end, (gap_start + gap_end) / 2.0, mark))
            c = gap_end
            cursor = max(cursor, b)
        if cursor < d1:
            lo, hi = cursor, d1
            span = content * (weight_by_segment[(lo, hi)] / weight_sum)
            segments.append((lo, hi, c, c + span))
            c += span

        self.data_min = d0
        self.data_max = d1
        self.breaks = merged
        self.marks = merged_marks
        self.segments = segments
        self.gaps = gaps
        self.total_length = c if c > 0 else kept

    @property
    def has_breaks(self) -> bool:
        return bool(self.breaks)

    def in_gap(self, value: float) -> bool:
        if not math.isfinite(value):
            return False
        for lo, hi in self.breaks:
            if lo < value < hi:
                return True
        return False

    def crosses_break(self, a: float, b: float) -> bool:
        if not self.breaks:
            return False
        if a == b:
            return self.in_gap(a)
        for a0, a1 in self.breaks:
            if (a <= a0 and b >= a1) or (b <= a0 and a >= a1):
                return True
            if self.in_gap(a) or self.in_gap(b):
                return True
        return False

    def compress(self, value: float) -> Optional[float]:
        if not math.isfinite(value):
            return None
        if self.in_gap(value):
            return None
        for lo, hi, c0, c1 in self.segments:
            if lo <= value <= hi:
                if hi == lo:
                    return c0
                t = (value - lo) / (hi - lo)
                return c0 + t * (c1 - c0)
        # Window corners eaten by an edge break, or slight pad overshoot:
        # snap to the nearest visible segment edge instead of returning None.
        nearest = None
        best = float("inf")
        for lo, hi, c0, c1 in self.segments:
            for edge, comp in ((lo, c0), (hi, c1)):
                dist = abs(value - edge)
                if dist < best:
                    best = dist
                    nearest = comp
        return nearest

    def expand(self, compressed: float) -> Optional[float]:
        if not math.isfinite(compressed):
            return None
        for gap_start, gap_end, _, _ in self.gaps:
            if gap_start < compressed < gap_end:
                return None
        for lo, hi, c0, c1 in self.segments:
            if c0 <= compressed <= c1 or math.isclose(compressed, c0) or math.isclose(compressed, c1):
                if c1 == c0:
                    return lo
                t = (compressed - c0) / (c1 - c0)
                return lo + t * (hi - lo)
        if compressed <= self.segments[0][2]:
            return self.segments[0][0]
        if compressed >= self.segments[-1][3]:
            return self.segments[-1][1]
        return None

    def to_dict_list(self, source_breaks: Sequence[AxisBreak]) -> List[dict]:
        return [
            {
                "lo": br.lo,
                "hi": br.hi,
                "mark": br.mark,
                "widths": None if br.widths is None else list(br.widths),
                "gap": br.gap,
            }
            for br in source_breaks
        ]


# Geometry in units of ``scale``. Slash is taller than it is wide.
_SLASH_DX = 2.4
_SLASH_DY = 7.2
_SLASH_OX = 1.8
_WAVE_WIDTH = 13.0
_WAVE_AMP = 6.4


def _along_units(mark: str, vertical: bool) -> float:
    kind = normalize_mark(mark)
    if kind == "wave":
        return _WAVE_WIDTH
    if vertical:
        return 2.0 * _SLASH_DY
    return 2.0 * (_SLASH_DX + _SLASH_OX)


def mark_perp_extent(mark: str, scale: float, *, vertical: bool = False) -> float:
    """How far the mark sticks out from the spine, perpendicular to the axis."""
    kind = normalize_mark(mark)
    if kind == "wave":
        return _WAVE_AMP * scale
    if vertical:
        return (_SLASH_DX + _SLASH_OX) * scale
    return _SLASH_DY * scale


def mark_scale(
    mark: str,
    gap_px: float,
    tick_length: float,
    *,
    vertical: bool = False,
    font_size: float = 0.0,
) -> float:
    """Fit the mark in the gap, about the size of an axis tick.

    ``font_size`` reserves room so the numbers at the break edges stay clear
    of the glyph.
    """
    along = _along_units(mark, vertical)
    from_tick = max(float(tick_length), 12.0) / 7.0
    reserve = 1.35 * float(font_size or 0.0)
    usable = max(float(gap_px) - reserve, float(gap_px) * 0.36, 1.0)
    from_gap = usable * 0.8 / along
    return max(1.0, min(from_tick, from_gap))


def slash_segments(cx: float, cy: float, scale: float = 1.0) -> List[Tuple[float, float, float, float]]:
    dx = _SLASH_DX * scale
    dy = _SLASH_DY * scale
    ox = _SLASH_OX * scale
    return [
        (cx - dx - ox, cy + dy, cx + dx - ox, cy - dy),
        (cx - dx + ox, cy + dy, cx + dx + ox, cy - dy),
    ]


def wave_path_points(
    cx: float,
    cy: float,
    scale: float = 1.0,
    steps: int = 28,
    *,
    vertical: bool = False,
) -> List[Tuple[float, float]]:
    width = _WAVE_WIDTH * scale
    amp = _WAVE_AMP * scale
    pts = []
    for i in range(steps + 1):
        t = i / steps
        along = (t - 0.5) * width
        across = math.sin(t * math.pi * 4.0) * amp
        if vertical:
            pts.append((cx + across, cy + along))
        else:
            pts.append((cx + along, cy + across))
    return pts


def draw_break_mark(
    parent,
    mark: str,
    cx: float,
    cy: float,
    *,
    color,
    width: float,
    scale: float = 1.0,
    z: int = 4,
    vertical: bool = False,
) -> None:
    mark = normalize_mark(mark)
    if mark == "wave":
        pts = wave_path_points(cx, cy, scale=scale, vertical=vertical)
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            parent.addDrawingFunction(
                shapes.Line(x0, y0, x1, y1, color=color, width=width),
                z,
            )
        return
    for x0, y0, x1, y1 in slash_segments(cx, cy, scale=scale):
        parent.addDrawingFunction(
            shapes.Line(x0, y0, x1, y1, color=color, width=width),
            z,
        )


def draw_gap_mask(parent, x0: float, y0: float, x1: float, y1: float, color, z: int = 3) -> None:
    left, right = sorted((x0, x1))
    bottom, top = sorted((y0, y1))
    # Slightly enlarge so hairlines under the gap disappear.
    pad = 1.0
    parent.addDrawingFunction(
        shapes.Rectangle(
            left - pad,
            bottom - pad,
            max(right - left + 2 * pad, 1.0),
            max(top - bottom + 2 * pad, 1.0),
            color=color,
        ),
        z,
    )
