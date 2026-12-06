"""Sankey flow diagram chart for Kaxe."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import math
import numbers
from typing import Any, Iterable, Optional, Sequence, Union

from ..core.color import to_rgba
from ..core.legend import LegendBox
from ..core.round import koundTeX
from ..core.shapes import shapes
from ..core.styles import ComputedAttribute, isLightOrDark
from ..core.symbol import symbol as symbols
from ..core.text import Text
from ..core.window import Window


_VALID_ALIGNS = frozenset({"justify", "left", "right"})
_VALID_SORTS = frozenset({"auto", "input", "descending"})
_VALID_LINK_COLOR_MODES = frozenset({"source", "target", "fixed"})
_VALID_LABEL_POSITIONS = frozenset({"auto", "outside", "inside", "left", "right"})


@dataclass
class _NodeSpec:
    id: Any
    index: int
    label: Optional[str] = None
    color: Optional[tuple] = None
    layer: Optional[int] = None
    order: Optional[int] = None


@dataclass
class _LinkSpec:
    source: Any
    target: Any
    value: float
    index: int
    color: Optional[tuple] = None
    label: Optional[str] = None
    legend: Optional[str] = None


@dataclass(frozen=True)
class _VirtualNode:
    """Intermediate pass-through waypoint for links spanning multiple layers."""

    link_index: int
    layer: int


@dataclass(frozen=True)
class _SegEdge:
    """Single-span edge connecting adjacent layers in the augmented graph."""

    source: Any
    target: Any
    value: float
    link_index: int


def _validate_flow_value(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError(f"Sankey link value must be a real number, got {type(value).__name__}")
    val = float(value)
    if not math.isfinite(val) or val < 0:
        raise ValueError(f"Sankey link value must be finite and >= 0, got {value!r}")
    return val


def _format_flow_value(value: float, value_format: Any) -> str:
    if callable(value_format):
        return str(value_format(value))
    if isinstance(value_format, str):
        return value_format.format(value)
    return koundTeX(value)


def _topological_sort(
    node_ids: Sequence[Any],
    out_edges: dict[Any, list[_LinkSpec]],
    in_edges: dict[Any, list[_LinkSpec]],
) -> list[Any]:
    indegree = {nid: len(in_edges[nid]) for nid in node_ids}
    queue = deque([nid for nid in node_ids if indegree[nid] == 0])
    order: list[Any] = []

    while queue:
        u = queue.popleft()
        order.append(u)
        for link in out_edges[u]:
            v = link.target
            indegree[v] -= 1
            if indegree[v] == 0:
                queue.append(v)

    if len(order) != len(node_ids):
        cycled = [repr(nid) for nid in node_ids if indegree[nid] > 0]
        raise ValueError(
            "Sankey graph contains a cycle; cyclic flows are not supported "
            f"(nodes in or downstream of cycle: {', '.join(cycled[:6])})"
        )
    return order


def _assign_layers(
    topo_order: Sequence[Any],
    node_specs: dict[Any, _NodeSpec],
    out_edges: dict[Any, list[_LinkSpec]],
    in_edges: dict[Any, list[_LinkSpec]],
    align: str,
) -> dict[Any, int]:
    if not topo_order:
        return {}

    layers: dict[Any, int] = {}
    for u in topo_order:
        required = 0
        for link in in_edges[u]:
            required = max(required, layers[link.source] + 1)
        pinned = node_specs[u].layer
        if pinned is not None:
            if pinned < required:
                raise ValueError(
                    f"Pinned layer {pinned} for node {u!r} conflicts with incoming edges "
                    f"(requires layer >= {required})"
                )
            layers[u] = pinned
        else:
            layers[u] = required

    max_layer = max(layers.values(), default=0)

    if align == "justify":
        for u in topo_order:
            if not out_edges[u] and node_specs[u].layer is None:
                layers[u] = max_layer
    elif align == "right":
        for u in reversed(topo_order):
            if node_specs[u].layer is not None:
                continue
            if not out_edges[u]:
                layers[u] = max_layer
            else:
                layers[u] = min(layers[link.target] - 1 for link in out_edges[u])

    return layers


def _compute_node_flows(
    node_ids: Sequence[Any],
    in_edges: dict[Any, list[_LinkSpec]],
    out_edges: dict[Any, list[_LinkSpec]],
) -> tuple[dict[Any, float], dict[Any, float], dict[Any, float]]:
    in_flows: dict[Any, float] = {}
    out_flows: dict[Any, float] = {}
    node_values: dict[Any, float] = {}
    for nid in node_ids:
        inf = sum(link.value for link in in_edges[nid])
        outf = sum(link.value for link in out_edges[nid])
        in_flows[nid] = inf
        out_flows[nid] = outf
        node_values[nid] = max(inf, outf)
    return in_flows, out_flows, node_values


def _effective_column_gap(count: int, plot_height: float, desired_gap: float) -> float:
    if count <= 1 or plot_height <= 0:
        return 0.0
    max_total_gap = plot_height * 0.55
    if desired_gap * (count - 1) > max_total_gap:
        return max_total_gap / (count - 1)
    return desired_gap


def _column_heights_and_gap(
    col: Sequence[Any],
    item_values: dict[Any, float],
    px_per_unit: float,
    plot_height: float,
    node_gap: float,
    min_node_height: float,
) -> tuple[list[float], float, float]:
    pos_count = sum(1 for item in col if item_values[item] > 0)
    zero_count = len(col) - pos_count
    eff_gap = _effective_column_gap(len(col), plot_height, node_gap)
    eff_min_h = min_node_height
    if zero_count > 0 and plot_height > 0:
        avail_after_gaps = max(1.0, plot_height - eff_gap * max(0, len(col) - 1))
        zero_budget = avail_after_gaps if pos_count == 0 else avail_after_gaps * 0.5
        if zero_count * eff_min_h > zero_budget:
            eff_min_h = max(1.0, zero_budget / zero_count)
    heights = [
        item_values[item] * px_per_unit if px_per_unit > 0 and item_values[item] > 0 else eff_min_h
        for item in col
    ]
    total_h = sum(heights) + eff_gap * max(0, len(col) - 1)
    return heights, eff_gap, total_h


def _column_y_centers(
    columns: Sequence[Sequence[Any]],
    item_values: dict[Any, float],
    px_per_unit: float,
    plot_y_bot: float,
    plot_height: float,
    node_gap: float,
    min_node_height: float,
) -> dict[Any, float]:
    centers: dict[Any, float] = {}
    for col in columns:
        if not col:
            continue
        heights, eff_gap, total_h = _column_heights_and_gap(
            col, item_values, px_per_unit, plot_height, node_gap, min_node_height
        )
        y_cursor = plot_y_bot + (plot_height + total_h) / 2.0
        for item, h in zip(col, heights):
            centers[item] = y_cursor - h / 2.0
            y_cursor -= h + eff_gap
    return centers


def _compute_px_scale(
    columns: Sequence[Sequence[Any]],
    item_values: dict[Any, float],
    plot_height: float,
    node_gap: float,
    min_node_height: float = 0.0,
) -> float:
    scale = math.inf
    for col in columns:
        col_sum = sum(item_values[item] for item in col if item_values[item] > 0)
        if col_sum <= 0:
            continue
        zero_count = sum(1 for item in col if item_values[item] <= 0)
        eff_gap = _effective_column_gap(len(col), plot_height, node_gap)
        avail_after_gaps = max(1.0, plot_height - eff_gap * max(0, len(col) - 1))
        zero_reserved = min(zero_count * min_node_height, avail_after_gaps * 0.5)
        avail = max(1.0, avail_after_gaps - zero_reserved)
        scale = min(scale, avail / col_sum)
    return 0.0 if math.isinf(scale) else scale


def _label_side(mode: str, col_idx: int, max_layer: int) -> str:
    """Which side of its node a label occupies.

    Outer columns label outward. Inner columns label toward the nearer edge so
    two fat labels are not forced into the same gap.
    """
    if mode not in _VALID_LABEL_POSITIONS:
        raise ValueError(
            f"labelPosition must be one of {sorted(_VALID_LABEL_POSITIONS)}, got {mode!r}"
        )
    if mode == "inside":
        return "inside"
    if mode == "left":
        return "left"
    if mode == "right":
        return "right"
    if mode == "outside":
        return "left" if (col_idx == 0 and max_layer > 0) else "right"
    if max_layer <= 0:
        return "right"
    if col_idx <= max_layer / 2.0:
        return "left"
    return "right"


def _inner_label_gaps(
    columns: Sequence[Sequence[Any]],
    sides: dict[Any, str],
    label_widths: dict[Any, float],
    label_gap: float,
    min_link: float,
) -> list[float]:
    """Minimum width of each gap between columns so side labels clear the nodes."""
    gaps: list[float] = []
    for i in range(len(columns) - 1):
        right_w = 0.0
        left_w = 0.0
        for nid in columns[i]:
            if sides.get(nid) == "right":
                right_w = max(right_w, label_widths.get(nid, 0.0))
        for nid in columns[i + 1]:
            if sides.get(nid) == "left":
                left_w = max(left_w, label_widths.get(nid, 0.0))
        gap = 0.0
        if right_w:
            gap += label_gap + right_w
        if left_w:
            gap += label_gap + left_w
        if right_w and left_w:
            gap += label_gap
        gaps.append(max(gap, min_link))
    return gaps


def _column_slot_metrics(
    col: Sequence[Any],
    item_values: dict[Any, float],
    px_per_unit: float,
    gap_plot_height: float,
    node_gap: float,
    min_node_height: float,
    label_heights: dict[Any, float],
    label_gap_floor: float,
) -> tuple[list[float], list[float], float, float]:
    """Flow heights plus the vertical slot each item needs so its label fits.

    Flow thickness stays ``value * px_per_unit``. A short node gets a taller
    slot so the label centered on it does not cover the next label.
    """
    if not col:
        return [], [], 0.0, 0.0
    flow, eff_gap, _total = _column_heights_and_gap(
        col, item_values, px_per_unit, gap_plot_height, node_gap, min_node_height
    )
    if label_gap_floor > 0 and any(label_heights.get(item, 0.0) > 0 for item in col):
        eff_gap = max(eff_gap, label_gap_floor)
    slots = [max(h, float(label_heights.get(item, 0.0))) for item, h in zip(col, flow)]
    total = sum(slots) + eff_gap * max(0, len(col) - 1)
    return flow, slots, eff_gap, total


def _resolve_1d_overlaps(
    targets: Sequence[float],
    heights: Sequence[float],
    weights: Sequence[float],
    min_gap: float,
    y_min: Optional[float] = None,
    y_max: Optional[float] = None,
) -> list[float]:
    """
    Resolve 1D vertical overlaps for items ordered top-to-bottom using weighted
    Pool-Adjacent-Violators (minimum weighted squared displacement) plus bounds clamping.
    """
    n = len(targets)
    if n == 0:
        return []
    if n == 1:
        cy = float(targets[0])
        hh = heights[0] / 2.0
        if y_min is not None and cy - hh < y_min:
            cy = y_min + hh
        if y_max is not None and cy + hh > y_max:
            cy = y_max - hh
        return [cy]

    req_dist = [0.0] * n
    offsets = [0.0] * n
    for i in range(1, n):
        req_dist[i] = (heights[i - 1] + heights[i]) / 2.0 + min_gap
        offsets[i] = offsets[i - 1] + req_dist[i]

    blocks: list[list[float]] = []
    for target, off, w in zip(targets, offsets, weights):
        w_eff = w if w > 0 else 1.0
        blocks.append([w_eff * (target + off), w_eff, 1])
        while len(blocks) >= 2:
            if (blocks[-2][0] / blocks[-2][1]) < (blocks[-1][0] / blocks[-1][1]):
                b = blocks.pop()
                blocks[-1][0] += b[0]
                blocks[-1][1] += b[1]
                blocks[-1][2] += b[2]
            else:
                break

    cys: list[float] = []
    idx = 0
    for sum_wu, sum_w, count in blocks:
        u_val = sum_wu / sum_w
        for _ in range(int(count)):
            cys.append(u_val - offsets[idx])
            idx += 1

    def _clamp_top() -> None:
        if y_max is None:
            return
        if cys[0] + heights[0] / 2.0 > y_max:
            cys[0] = y_max - heights[0] / 2.0
            for i in range(1, n):
                cys[i] = min(cys[i], cys[i - 1] - req_dist[i])

    def _clamp_bottom() -> None:
        if y_min is None:
            return
        if cys[-1] - heights[-1] / 2.0 < y_min:
            cys[-1] = y_min + heights[-1] / 2.0
            for i in range(n - 2, -1, -1):
                cys[i] = max(cys[i], cys[i + 1] + req_dist[i + 1])

    total_span = sum(heights) + min_gap * (n - 1)
    if y_min is not None and y_max is not None and total_span > (y_max - y_min):
        _clamp_bottom()
        _clamp_top()
    else:
        _clamp_top()
        _clamp_bottom()
    return cys


def _edge_barycenter(
    edges: Sequence[Any],
    neighbor_fn,
    centers: dict[Any, float],
) -> Optional[float]:
    if not edges:
        return None
    first_c = centers[neighbor_fn(edges[0])]
    if len(edges) == 1 or all(centers[neighbor_fn(e)] == first_c for e in edges[1:]):
        return first_c
    weighted_sum = 0.0
    total_w = 0.0
    for edge in edges:
        w = edge.value if edge.value > 0 else 1e-6
        weighted_sum += w * centers[neighbor_fn(edge)]
        total_w += w
    return weighted_sum / total_w if total_w > 0 else first_c


def _barycenter_sort_column(
    col: list[Any],
    centers: dict[Any, float],
    node_specs: dict[Any, _NodeSpec],
    edges_fn,
    neighbor_fn,
    *,
    real_locked: bool = False,
) -> list[Any]:
    pos_map = {item: idx for idx, item in enumerate(col)}
    if real_locked:
        # Real nodes keep their fixed relative order; virtual nodes slot by neighbor barycenter.
        scored = []
        for item in col:
            if isinstance(item, _VirtualNode):
                cy = _edge_barycenter(edges_fn(item), neighbor_fn, centers)
                score = cy if cy is not None else centers[item]
            else:
                score = centers[item]
            scored.append((-round(score, 6), 0 if isinstance(item, _VirtualNode) else 1, pos_map[item], item))
        scored.sort(key=lambda t: t[:3])
        return [t[3] for t in scored]

    has_pinned = any((not isinstance(item, _VirtualNode)) and node_specs[item].order is not None for item in col)
    if not has_pinned:
        scored = []
        for item in col:
            cy = _edge_barycenter(edges_fn(item), neighbor_fn, centers)
            score = cy if cy is not None else centers[item]
            scored.append((-round(score, 6), pos_map[item], item))
        scored.sort(key=lambda t: t[:2])
        return [t[2] for t in scored]

    # Column has pinned real nodes: sort real nodes respecting pinned order,
    # then interleave virtual nodes by their barycenter without displacing pinned order.
    real_items = [item for item in col if not isinstance(item, _VirtualNode)]
    real_scored = []
    for nid in real_items:
        spec = node_specs[nid]
        cy = _edge_barycenter(edges_fn(nid), neighbor_fn, centers)
        score = cy if cy is not None else centers[nid]
        real_scored.append(
            (
                0 if spec.order is not None else 1,
                spec.order if spec.order is not None else 0,
                -round(score, 6),
                pos_map[nid],
                nid,
            )
        )
    real_scored.sort(key=lambda t: t[:4])
    sorted_reals = [t[4] for t in real_scored]

    virtuals = [item for item in col if isinstance(item, _VirtualNode)]
    if not virtuals:
        return sorted_reals

    # Re-use real nodes' monotonic slot centers so virtuals interleave freely
    real_slot_cys = sorted((centers[nid] for nid in sorted_reals), reverse=True)
    combined = [
        (-round(slot_cy, 6), 1, pos_map[nid], nid)
        for nid, slot_cy in zip(sorted_reals, real_slot_cys)
    ]
    for vn in virtuals:
        cy = _edge_barycenter(edges_fn(vn), neighbor_fn, centers)
        score = cy if cy is not None else centers[vn]
        combined.append((-round(score, 6), 0, pos_map[vn], vn))
    combined.sort(key=lambda t: t[:3])
    return [t[3] for t in combined]


def _count_span_crossings(
    pos_left: dict[Any, int],
    pos_right: dict[Any, int],
    edges: Sequence[_SegEdge],
) -> int:
    m = len(edges)
    if m <= 1:
        return 0
    crossings = 0
    for i in range(m):
        e1 = edges[i]
        u1 = pos_left[e1.source]
        v1 = pos_right[e1.target]
        for j in range(i + 1, m):
            e2 = edges[j]
            u2 = pos_left[e2.source]
            v2 = pos_right[e2.target]
            if u1 != u2 and v1 != v2 and (u1 - u2) * (v1 - v2) < 0:
                crossings += 1
    return crossings


def _can_swap_items(a: Any, b: Any, node_specs: dict[Any, _NodeSpec], sort_mode: str) -> bool:
    a_virt = isinstance(a, _VirtualNode)
    b_virt = isinstance(b, _VirtualNode)
    if sort_mode != "auto":
        return a_virt or b_virt
    if not a_virt and not b_virt:
        if node_specs[a].order is not None or node_specs[b].order is not None:
            return False
    return True


def _transpose_columns(
    ordered: list[list[Any]],
    span_edges: list[list[_SegEdge]],
    node_specs: dict[Any, _NodeSpec],
    sort_mode: str,
) -> None:
    """Greedily swap adjacent unconstrained items within columns when crossings strictly decrease."""
    num_cols = len(ordered)
    if num_cols <= 1:
        return
    pos_maps = [{item: idx for idx, item in enumerate(col)} for col in ordered]

    def _local_crossings(col_idx: int) -> int:
        total = 0
        if col_idx > 0:
            total += _count_span_crossings(pos_maps[col_idx - 1], pos_maps[col_idx], span_edges[col_idx - 1])
        if col_idx < num_cols - 1:
            total += _count_span_crossings(pos_maps[col_idx], pos_maps[col_idx + 1], span_edges[col_idx])
        return total

    for _ in range(6):
        improved = False
        for col_idx in range(num_cols):
            col = ordered[col_idx]
            if len(col) <= 1:
                continue
            pm = pos_maps[col_idx]
            for i in range(len(col) - 1):
                a, b = col[i], col[i + 1]
                if not _can_swap_items(a, b, node_specs, sort_mode):
                    continue
                before = _local_crossings(col_idx)
                if before == 0:
                    break
                col[i], col[i + 1] = b, a
                pm[a], pm[b] = i + 1, i
                after = _local_crossings(col_idx)
                if after < before:
                    improved = True
                else:
                    col[i], col[i + 1] = a, b
                    pm[a], pm[b] = i, i + 1
        if not improved:
            break


def _order_columns(
    columns: list[list[Any]],
    node_specs: dict[Any, _NodeSpec],
    item_values: dict[Any, float],
    aug_in_edges: dict[Any, list[_SegEdge]],
    aug_out_edges: dict[Any, list[_SegEdge]],
    span_edges: list[list[_SegEdge]],
    link_by_index: dict[int, _LinkSpec],
    layers: dict[Any, int],
    sort_mode: str,
    plot_y_bot: float,
    plot_height: float,
    node_gap: float,
    px_per_unit: float,
) -> list[list[Any]]:
    ordered_reals: list[list[Any]] = []
    for col in columns:
        reals = [item for item in col if not isinstance(item, _VirtualNode)]
        if sort_mode == "descending":
            reals.sort(
                key=lambda nid: (
                    0 if node_specs[nid].order is not None else 1,
                    node_specs[nid].order if node_specs[nid].order is not None else 0,
                    -item_values[nid],
                    node_specs[nid].index,
                )
            )
        else:
            reals.sort(
                key=lambda nid: (
                    0 if node_specs[nid].order is not None else 1,
                    node_specs[nid].order if node_specs[nid].order is not None else 0,
                    node_specs[nid].index,
                )
            )
        ordered_reals.append(reals)

    min_h = max(4.0, plot_height * 0.01)
    real_centers = _column_y_centers(
        ordered_reals, item_values, px_per_unit, plot_y_bot, plot_height, node_gap, min_h
    )

    # Interleave virtual nodes initially at linearly interpolated height between endpoints
    ordered: list[list[Any]] = []
    for col_idx, col in enumerate(columns):
        reals = ordered_reals[col_idx]
        virtuals = [item for item in col if isinstance(item, _VirtualNode)]
        if not virtuals:
            ordered.append(list(reals))
            continue
        items_scored = [( -real_centers[nid], 1, idx, nid) for idx, nid in enumerate(reals)]
        for vn in virtuals:
            lnk = link_by_index[vn.link_index]
            c_src = layers[lnk.source]
            c_dst = layers[lnk.target]
            t = (col_idx - c_src) / max(1, c_dst - c_src)
            ideal_y = (1.0 - t) * real_centers[lnk.source] + t * real_centers[lnk.target]
            items_scored.append((-round(ideal_y, 6), 0, vn.link_index, vn))
        items_scored.sort(key=lambda entry: entry[:3])
        ordered.append([entry[3] for entry in items_scored])

    if len(ordered) <= 1:
        return ordered

    real_locked = sort_mode != "auto"
    for _ in range(12):
        prev_snapshot = [list(c) for c in ordered]
        centers = _column_y_centers(ordered, item_values, px_per_unit, plot_y_bot, plot_height, node_gap, min_h)
        for col_idx in range(1, len(ordered)):
            if not real_locked or any(isinstance(it, _VirtualNode) for it in ordered[col_idx]):
                ordered[col_idx] = _barycenter_sort_column(
                    ordered[col_idx],
                    centers,
                    node_specs,
                    lambda item: aug_in_edges[item],
                    lambda edge: edge.source,
                    real_locked=real_locked,
                )
                centers = _column_y_centers(
                    ordered, item_values, px_per_unit, plot_y_bot, plot_height, node_gap, min_h
                )

        for col_idx in range(len(ordered) - 2, -1, -1):
            if not real_locked or any(isinstance(it, _VirtualNode) for it in ordered[col_idx]):
                ordered[col_idx] = _barycenter_sort_column(
                    ordered[col_idx],
                    centers,
                    node_specs,
                    lambda item: aug_out_edges[item],
                    lambda edge: edge.target,
                    real_locked=real_locked,
                )
                centers = _column_y_centers(
                    ordered, item_values, px_per_unit, plot_y_bot, plot_height, node_gap, min_h
                )

        if ordered == prev_snapshot:
            break

    _transpose_columns(ordered, span_edges, node_specs, sort_mode)
    return ordered


def _nudge_label_positions(
    entries: list[dict],
    min_gap: float = 6.0,
    *,
    y_min: Optional[float] = None,
    y_max: Optional[float] = None,
) -> None:
    """Resolve vertical overlaps among labels sharing one side of a column."""
    if len(entries) <= 1:
        if len(entries) == 1:
            resolved = _resolve_1d_overlaps(
                [entries[0]["cy"]],
                [entries[0]["h"]],
                [1.0],
                min_gap,
                y_min=y_min,
                y_max=y_max,
            )
            entries[0]["cy"] = resolved[0]
        return
    entries.sort(key=lambda e: -e["cy"])
    resolved = _resolve_1d_overlaps(
        [e["cy"] for e in entries],
        [e["h"] for e in entries],
        [1.0] * len(entries),
        min_gap,
        y_min=y_min,
        y_max=y_max,
    )
    for entry, cy in zip(entries, resolved):
        entry["cy"] = cy


def _ribbon_commands(
    x0: float,
    y0_bot: float,
    y0_top: float,
    x1: float,
    y1_bot: float,
    y1_top: float,
    curvature: float,
    waypoints: Sequence[tuple[float, float, float, float]] = (),
) -> list[tuple]:
    if not waypoints:
        dx = (x1 - x0) * curvature
        cx0 = x0 + dx
        cx1 = x1 - dx
        return [
            ("M", x0, y0_top),
            ("C", cx0, y0_top, cx1, y1_top, x1, y1_top),
            ("L", x1, y1_bot),
            ("C", cx1, y1_bot, cx0, y0_bot, x0, y0_bot),
            ("Z",),
        ]

    cmds: list[tuple] = [("M", x0, y0_top)]
    cur_x, cur_y = x0, y0_top
    for wx0, wx1, _, wy_top in waypoints:
        dx = (wx0 - cur_x) * curvature
        cmds.append(("C", cur_x + dx, cur_y, wx0 - dx, wy_top, wx0, wy_top))
        if wx1 > wx0:
            cmds.append(("L", wx1, wy_top))
        cur_x, cur_y = wx1, wy_top

    dx = (x1 - cur_x) * curvature
    cmds.append(("C", cur_x + dx, cur_y, x1 - dx, y1_top, x1, y1_top))
    cmds.append(("L", x1, y1_bot))

    cur_x, cur_y = x1, y1_bot
    for wx0, wx1, wy_bot, _ in reversed(waypoints):
        dx = (cur_x - wx1) * curvature
        cmds.append(("C", cur_x - dx, cur_y, wx1 + dx, wy_bot, wx1, wy_bot))
        if wx1 > wx0:
            cmds.append(("L", wx0, wy_bot))
        cur_x, cur_y = wx0, wy_bot

    dx = (cur_x - x0) * curvature
    cmds.append(("C", cur_x - dx, cur_y, x0 + dx, y0_bot, x0, y0_bot))
    cmds.append(("Z",))
    return cmds


class Sankey(Window):
    """
    Sankey flow diagram chart.

    Inherits from :class:`kaxe.Window`, supporting ``style()``, ``theme()``,
    ``adjust()``, ``save()`` (PNG, SVG, PDF), and ``show()``.

    Parameters
    ----------
    links : iterable, optional
        Optional initial links, each as ``(source, target, value)``,
        ``(source, target, value, options_dict)``, or a dict with
        ``"source"``, ``"target"``, and ``"value"`` keys.
    align : {"justify", "left", "right"}, optional
        Column alignment strategy for unpinned nodes. Default is ``"justify"``.
    sort : {"auto", "input", "descending"}, optional
        Node vertical ordering within columns. Default is ``"auto"``.

    Examples
    --------
    >>> import kaxe
    >>> chart = kaxe.Sankey()
    >>> chart.add("Coal", "Electricity", 40)
    >>> chart.add("Gas", "Electricity", 30)
    >>> chart.add("Electricity", "Industry", 45)
    >>> chart.add("Electricity", "Homes", 25)
    >>> chart.title("Energy Flow")
    >>> chart.show()
    """

    def __init__(
        self,
        links: Optional[Iterable] = None,
        *,
        align: str = "justify",
        sort: str = "auto",
    ):
        super().__init__()
        if align not in _VALID_ALIGNS:
            raise ValueError(f"align must be one of {sorted(_VALID_ALIGNS)}, got {align!r}")
        if sort not in _VALID_SORTS:
            raise ValueError(f"sort must be one of {sorted(_VALID_SORTS)}, got {sort!r}")

        self.identity = "sankeychart"
        self.align = align
        self.sort = sort

        self.attrmap.default("width", 3000)
        self.attrmap.default("height", 1800)
        self.attrmap.default("titleFontSize", 100)
        self.attrmap.default("stageFontSize", ComputedAttribute(lambda m: int(m.getAttr("fontSize") * 1.1)))
        self.attrmap.default("nodeWidth", ComputedAttribute(lambda m: max(16, int(m.getAttr("width") * 0.018))))
        self.attrmap.default("nodeGap", ComputedAttribute(lambda m: max(10, int(m.getAttr("height") * 0.03))))
        self.attrmap.default("nodeOutlineWidth", 0)
        self.attrmap.default("nodeOutlineColor", (0, 0, 0, 255))
        self.attrmap.default("linkAlpha", 145)
        self.attrmap.default("linkColorMode", "source")
        self.attrmap.default("linkColor", (160, 160, 160, 145))
        self.attrmap.default("curvature", 0.5)
        self.attrmap.default("labelGap", ComputedAttribute(lambda m: max(8, int(m.getAttr("fontSize") * 0.35))))
        self.attrmap.default("labelPosition", "auto")
        self.attrmap.default("showValues", False)
        self.attrmap.default("showLinkValues", False)
        self.attrmap.default("valueFormat", None)
        self.attrmap.default("nodeAlign", None)
        self.attrmap.default("nodeSort", None)

        self._nodes: dict[Any, _NodeSpec] = {}
        self._node_order: list[Any] = []
        self._links: list[_LinkSpec] = []
        self._stage_titles: Optional[list[Optional[str]]] = None
        self._manual_legends: list[tuple] = []
        self.titleText: Optional[str] = None

        if links is not None:
            self.addLinks(links)

    def _ensure_node(self, node_id: Any) -> _NodeSpec:
        spec = self._nodes.get(node_id)
        if spec is None:
            spec = _NodeSpec(id=node_id, index=len(self._node_order))
            self._nodes[node_id] = spec
            self._node_order.append(node_id)
        return spec

    def node(
        self,
        node_id: Any,
        *,
        label: Optional[str] = None,
        color: Optional[Union[str, Sequence[int], tuple]] = None,
        layer: Optional[int] = None,
        order: Optional[int] = None,
    ) -> "Sankey":
        """
        Register or customize a Sankey node.

        Parameters
        ----------
        node_id : hashable
            Unique identifier referenced by :meth:`add`.
        label : str, optional
            Display text (supports ``$math$`` LaTeX). Defaults to ``str(node_id)``.
        color : str | sequence, optional
            Node bar color (hex string, named color, or RGB/RGBA tuple).
        layer : int, optional
            Pin node to a specific 0-based column index.
        order : int, optional
            Explicit top-to-bottom sort priority within its column.
        """
        if layer is not None and (isinstance(layer, bool) or not isinstance(layer, int) or layer < 0):
            raise ValueError(f"node layer must be a non-negative integer, got {layer!r}")

        spec = self._ensure_node(node_id)
        if label is not None:
            spec.label = str(label)
        if color is not None:
            spec.color = to_rgba(color)
        if layer is not None:
            spec.layer = layer
        if order is not None:
            spec.order = order
        return self

    def add(
        self,
        source: Any,
        target: Any,
        value: Union[int, float],
        *,
        color: Optional[Union[str, Sequence[int], tuple]] = None,
        label: Optional[str] = None,
        legend: Optional[str] = None,
    ) -> "Sankey":
        """
        Add a directed flow link between ``source`` and ``target``.

        Parameters
        ----------
        source : hashable
            Source node identifier.
        target : hashable
            Target node identifier.
        value : int | float
            Flow magnitude (must be finite and ``>= 0``).
        color : str | sequence, optional
            Explicit ribbon color override.
        label : str, optional
            Optional link value label override shown when ``showLinkValues=True``.
        legend : str, optional
            Optional legend entry label for this flow.
        """
        if source == target:
            raise ValueError(f"Self-loop links are not supported in Sankey charts ({source!r} -> {target!r})")
        val = _validate_flow_value(value)

        self._ensure_node(source)
        self._ensure_node(target)

        resolved_color = to_rgba(color) if color is not None else None
        self._links.append(
            _LinkSpec(
                source=source,
                target=target,
                value=val,
                index=len(self._links),
                color=resolved_color,
                label=str(label) if label is not None else None,
                legend=str(legend) if legend is not None else None,
            )
        )
        return self

    def addLinks(self, links: Iterable) -> "Sankey":
        """Add multiple links from tuples ``(source, target, value[, opts])`` or dicts."""
        for item in links:
            if isinstance(item, dict):
                self.add(
                    item["source"],
                    item["target"],
                    item["value"],
                    color=item.get("color"),
                    label=item.get("label"),
                    legend=item.get("legend"),
                )
            elif len(item) == 3:
                src, dst, val = item
                self.add(src, dst, val)
            elif len(item) == 4 and isinstance(item[3], dict):
                src, dst, val, opts = item
                self.add(src, dst, val, **opts)
            else:
                raise ValueError(
                    "Each link must be (source, target, value), (source, target, value, dict), or dict"
                )
        return self

    def legends(self, *legends) -> "Sankey":
        """
        Set explicit legend entries for the Sankey chart.

        Each argument may be ``(label, color)`` or ``(label, symbol, color)``.
        """
        self._manual_legends = list(legends)
        return self

    def title(
        self,
        title: Optional[str] = None,
        *,
        stages: Optional[Sequence[Optional[str]]] = None,
    ) -> "Sankey":
        """Set the main chart title and optional column stage headers."""
        self.titleText = title
        if stages is not None:
            self._stage_titles = list(stages)
        return self

    def _node_label_text(self, nid: Any, node_values: dict[Any, float]) -> str:
        spec = self._nodes[nid]
        base = spec.label if spec.label is not None else str(nid)
        if bool(self.getAttr("showValues")):
            return f"{base} ({_format_flow_value(node_values[nid], self.getAttr('valueFormat'))})"
        return base

    def _measure_label_sizes(
        self,
        node_values: dict[Any, float],
        font_size: float,
    ) -> dict[Any, tuple[float, float]]:
        fs = max(1, int(font_size))
        sizes: dict[Any, tuple[float, float]] = {}
        for nid in self._node_order:
            probe = Text(self._node_label_text(nid, node_values), 0, 0, fontSize=fs, color=(0, 0, 0, 255))
            sizes[nid] = (float(probe.width), float(probe.height))
        return sizes

    def _relax_column_ys(
        self,
        ordered: list[list[Any]],
        item_values: dict[Any, float],
        aug_in_edges: dict[Any, list[_SegEdge]],
        aug_out_edges: dict[Any, list[_SegEdge]],
        px_per_unit: float,
        y_bot: float,
        y_top: float,
        plot_h: float,
        node_gap: float,
        min_h: float,
        gap_plot_h: Optional[float] = None,
        label_heights: Optional[dict[Any, float]] = None,
        label_gap_floor: float = 0.0,
    ) -> tuple[dict[Any, float], dict[Any, float]]:
        item_cy: dict[Any, float] = {}
        item_h: dict[Any, float] = {}
        col_eff_gaps: list[float] = []
        col_slots: list[list[float]] = []
        col_flow: list[list[float]] = []
        if gap_plot_h is None:
            gap_plot_h = plot_h
        if label_heights is None:
            label_heights = {}

        for col in ordered:
            if not col:
                col_eff_gaps.append(0.0)
                col_slots.append([])
                col_flow.append([])
                continue
            flow, slots, eff_gap, total_h = _column_slot_metrics(
                col,
                item_values,
                px_per_unit,
                gap_plot_h,
                node_gap,
                min_h,
                label_heights,
                label_gap_floor,
            )
            col_eff_gaps.append(eff_gap)
            col_slots.append(slots)
            col_flow.append(flow)
            y_cursor = y_bot + (plot_h + total_h) / 2.0
            for item, h, slot_h in zip(col, flow, slots):
                item_h[item] = h
                item_cy[item] = y_cursor - slot_h / 2.0
                y_cursor -= slot_h + eff_gap

        if len(ordered) <= 1:
            return item_cy, item_h

        item_pos = {item: idx for col in ordered for idx, item in enumerate(col)}
        out_offset: dict[_SegEdge, float] = {}
        in_offset: dict[_SegEdge, float] = {}

        for col in ordered:
            for item in col:
                h_u = item_h[item]
                val_u = item_values[item]
                outs = sorted(aug_out_edges[item], key=lambda e: (item_pos[e.target], e.link_index))
                cursor = h_u / 2.0
                for edge in outs:
                    lh = h_u * (edge.value / val_u) if val_u > 0 else 0.0
                    out_offset[edge] = cursor - lh / 2.0
                    cursor -= lh

                ins = sorted(aug_in_edges[item], key=lambda e: (item_pos[e.source], e.link_index))
                cursor = h_u / 2.0
                for edge in ins:
                    lh = h_u * (edge.value / val_u) if val_u > 0 else 0.0
                    in_offset[edge] = cursor - lh / 2.0
                    cursor -= lh

        def _relax_col(col_idx: int, alpha: float, use_in: bool, use_out: bool) -> None:
            col = ordered[col_idx]
            if not col:
                return
            targets: list[float] = []
            heights = col_slots[col_idx]
            weights = [max(1.0, h) for h in col_flow[col_idx]]
            for item in col:
                w_sum = 0.0
                y_sum = 0.0
                if use_in:
                    for edge in aug_in_edges[item]:
                        w = edge.value if edge.value > 0 else 1e-6
                        implied = item_cy[edge.source] + out_offset[edge] - in_offset[edge]
                        y_sum += w * implied
                        w_sum += w
                if use_out:
                    for edge in aug_out_edges[item]:
                        w = edge.value if edge.value > 0 else 1e-6
                        implied = item_cy[edge.target] + in_offset[edge] - out_offset[edge]
                        y_sum += w * implied
                        w_sum += w
                if w_sum > 0:
                    target = y_sum / w_sum
                    targets.append(item_cy[item] + alpha * (target - item_cy[item]))
                else:
                    targets.append(item_cy[item])

            resolved = _resolve_1d_overlaps(
                targets,
                heights,
                weights,
                col_eff_gaps[col_idx],
                y_min=y_bot,
                y_max=y_top,
            )
            for item, cy in zip(col, resolved):
                item_cy[item] = cy

        alpha = 0.9
        num_cols = len(ordered)
        for _ in range(14):
            for col_idx in range(num_cols - 1, -1, -1):
                _relax_col(col_idx, alpha, use_in=True, use_out=True)
            for col_idx in range(num_cols):
                _relax_col(col_idx, alpha, use_in=True, use_out=True)
            alpha *= 0.85

        return item_cy, item_h

    def _resolve_layout(self) -> dict[str, Any]:
        align = self.getAttr("nodeAlign") or self.align
        sort_mode = self.getAttr("nodeSort") or self.sort
        if align not in _VALID_ALIGNS:
            raise ValueError(f"nodeAlign must be one of {sorted(_VALID_ALIGNS)}, got {align!r}")
        if sort_mode not in _VALID_SORTS:
            raise ValueError(f"nodeSort must be one of {sorted(_VALID_SORTS)}, got {sort_mode!r}")

        out_edges: dict[Any, list[_LinkSpec]] = {nid: [] for nid in self._node_order}
        in_edges: dict[Any, list[_LinkSpec]] = {nid: [] for nid in self._node_order}
        for link in self._links:
            out_edges[link.source].append(link)
            in_edges[link.target].append(link)

        topo_order = _topological_sort(self._node_order, out_edges, in_edges)
        layers = _assign_layers(topo_order, self._nodes, out_edges, in_edges, align)
        max_layer = max(layers.values(), default=0)

        in_flows, out_flows, node_values = _compute_node_flows(self._node_order, in_edges, out_edges)

        # Build augmented layered graph with virtual pass-through nodes for skip-layer links
        aug_columns: list[list[Any]] = [[] for _ in range(max_layer + 1)]
        for nid in self._node_order:
            aug_columns[layers[nid]].append(nid)

        item_values: dict[Any, float] = dict(node_values)
        aug_in_edges: dict[Any, list[_SegEdge]] = {nid: [] for nid in self._node_order}
        aug_out_edges: dict[Any, list[_SegEdge]] = {nid: [] for nid in self._node_order}
        span_edges: list[list[_SegEdge]] = [[] for _ in range(max_layer)]
        link_virtuals: dict[int, list[_VirtualNode]] = {}
        link_by_index: dict[int, _LinkSpec] = {lnk.index: lnk for lnk in self._links}

        for link in self._links:
            c_src = layers[link.source]
            c_dst = layers[link.target]
            if c_dst - c_src > 1 and link.value > 0:
                v_chain = [_VirtualNode(link.index, c) for c in range(c_src + 1, c_dst)]
                link_virtuals[link.index] = v_chain
                for vn in v_chain:
                    aug_columns[vn.layer].append(vn)
                    item_values[vn] = link.value
                    aug_in_edges[vn] = []
                    aug_out_edges[vn] = []
                chain = [link.source, *v_chain, link.target]
                for c_off, (u, v) in enumerate(zip(chain[:-1], chain[1:])):
                    seg = _SegEdge(u, v, link.value, link.index)
                    aug_out_edges[u].append(seg)
                    aug_in_edges[v].append(seg)
                    span_edges[c_src + c_off].append(seg)
            else:
                link_virtuals[link.index] = []
                seg = _SegEdge(link.source, link.target, link.value, link.index)
                aug_out_edges[link.source].append(seg)
                aug_in_edges[link.target].append(seg)
                if c_dst - c_src == 1:
                    span_edges[c_src].append(seg)

        window_box = getattr(self, "windowBox", None)
        if window_box is None:
            window_box = [0, 0, self.getAttr("width"), self.getAttr("height")]
        x_left, y_bot, x_right, y_top = window_box
        plot_w = max(1.0, float(x_right - x_left))
        plot_h = max(1.0, float(y_top - y_bot))

        node_gap = float(self.getAttr("nodeGap"))
        min_h = max(4.0, plot_h * 0.01)
        # Scale from the requested window. Label clearance may grow the canvas
        # afterwards; it must not stretch the flows.
        flow_plot_h = plot_h
        flow_plot_w = plot_w
        px_per_unit = _compute_px_scale(aug_columns, item_values, flow_plot_h, node_gap, min_h)

        font_size = float(self.getAttr("fontSize") or 0)
        label_sizes = self._measure_label_sizes(node_values, font_size)
        label_heights = {nid: size[1] for nid, size in label_sizes.items()}
        label_widths = {nid: size[0] for nid, size in label_sizes.items()}
        label_v_gap = max(4.0, font_size * 0.15)

        need_h = 0.0
        for col in aug_columns:
            _flow, _slots, _gap, total = _column_slot_metrics(
                col,
                item_values,
                px_per_unit,
                flow_plot_h,
                node_gap,
                min_h,
                label_heights,
                label_v_gap,
            )
            need_h = max(need_h, total)
        pad_top = 0.0
        if need_h > flow_plot_h + 1.0:
            pad_top = float(math.ceil(need_h - flow_plot_h))
            plot_h = flow_plot_h + pad_top
            y_top = y_bot + plot_h

        aug_columns = _order_columns(
            aug_columns,
            self._nodes,
            item_values,
            aug_in_edges,
            aug_out_edges,
            span_edges,
            link_by_index,
            layers,
            sort_mode,
            y_bot,
            flow_plot_h,
            node_gap,
            px_per_unit,
        )

        columns = [[item for item in col if not isinstance(item, _VirtualNode)] for col in aug_columns]

        item_cy, item_h = self._relax_column_ys(
            aug_columns,
            item_values,
            aug_in_edges,
            aug_out_edges,
            px_per_unit,
            y_bot,
            y_top,
            plot_h,
            node_gap,
            min_h,
            gap_plot_h=flow_plot_h,
            label_heights=label_heights,
            label_gap_floor=label_v_gap,
        )

        label_mode = self.getAttr("labelPosition")
        label_sides = {
            nid: _label_side(label_mode, col_idx, max_layer)
            for col_idx, col in enumerate(columns)
            for nid in col
        }
        label_gap = float(self.getAttr("labelGap"))
        min_link = max(24.0, min(96.0, flow_plot_w * 0.02))
        gaps = (
            _inner_label_gaps(columns, label_sides, label_widths, label_gap, min_link)
            if max_layer > 0
            else []
        )
        n_cols = max_layer + 1
        styled_w = min(float(self.getAttr("nodeWidth")), flow_plot_w * 0.25)
        if n_cols > 1:
            styled_w = min(styled_w, flow_plot_w * 0.45 / n_cols)
        gap_sum = sum(gaps)
        room = plot_w - gap_sum
        pad_right = 0.0
        if n_cols > 1 and room < n_cols * 4.0:
            node_w = min(styled_w, max(4.0, flow_plot_w * 0.02))
            need_w = gap_sum + node_w * n_cols
            pad_right = float(math.ceil(max(0.0, need_w - plot_w)))
            plot_w += pad_right
            room = plot_w - gap_sum
        node_w = min(styled_w, room / n_cols) if n_cols else styled_w

        # Resolve column x-coordinates and node rectangles / virtual waypoints
        node_boxes: dict[Any, dict[str, float]] = {}
        item_boxes: dict[Any, dict[str, float]] = {}
        col_x_centers: dict[int, float] = {}
        col_x_bounds: dict[int, tuple[float, float]] = {}

        if n_cols <= 1:
            x_starts = [x_left + (plot_w - node_w) / 2.0]
        else:
            extra = max(0.0, plot_w - (node_w * n_cols + gap_sum))
            share = extra / len(gaps)
            x_cursor = x_left
            x_starts = []
            for gap in gaps:
                x_starts.append(x_cursor)
                x_cursor += node_w + gap + share
            x_starts.append(x_cursor)

        for col_idx, col in enumerate(aug_columns):
            x0 = x_starts[col_idx]
            x0_n = round(x0)
            x1_n = max(x0_n + 1, round(x0 + node_w))
            col_x_centers[col_idx] = (x0_n + x1_n) / 2.0
            col_x_bounds[col_idx] = (float(x0_n), float(x1_n))

            for item in col:
                cy = item_cy[item]
                h = item_h[item]
                if isinstance(item, _VirtualNode):
                    y0_f = cy - h / 2.0
                    y1_f = cy + h / 2.0
                    item_boxes[item] = {
                        "x0": float(x0_n),
                        "y0": y0_f,
                        "x1": float(x1_n),
                        "y1": y1_f,
                        "cy": cy,
                        "h": h,
                        "col": col_idx,
                    }
                else:
                    y1_n = round(cy + h / 2.0)
                    y0_n = min(y1_n - 1, round(cy - h / 2.0))
                    box = {
                        "x0": float(x0_n),
                        "y0": float(y0_n),
                        "x1": float(x1_n),
                        "y1": float(y1_n),
                        "cy": (y0_n + y1_n) / 2.0,
                        "h": float(y1_n - y0_n),
                        "col": col_idx,
                    }
                    node_boxes[item] = box
                    item_boxes[item] = box

        # Resolve link ports along node edges (ordered top-to-bottom by adjacent-column hop cy)
        link_ports: dict[int, dict[str, Any]] = {}
        for lnk in self._links:
            v_chain = link_virtuals[lnk.index]
            link_ports[lnk.index] = {
                "waypoints": [
                    (item_boxes[vn]["x0"], item_boxes[vn]["x1"], item_boxes[vn]["y0"], item_boxes[vn]["y1"])
                    for vn in v_chain
                ],
                "src_col": layers[lnk.source],
                "dst_col": layers[lnk.target],
            }

        for nid in self._node_order:
            if nid not in node_boxes:
                continue
            box = node_boxes[nid]
            node_val = node_values[nid]

            def _next_hop_cy(lnk: _LinkSpec) -> float:
                v_chain = link_virtuals[lnk.index]
                hop = v_chain[0] if v_chain else lnk.target
                return item_boxes[hop]["cy"]

            def _prev_hop_cy(lnk: _LinkSpec) -> float:
                v_chain = link_virtuals[lnk.index]
                hop = v_chain[-1] if v_chain else lnk.source
                return item_boxes[hop]["cy"]

            outs = sorted(out_edges[nid], key=lambda lnk: (-_next_hop_cy(lnk), lnk.index))
            cursor = box["y1"]
            for lnk in outs:
                lh = box["h"] * (lnk.value / node_val) if node_val > 0 else 0.0
                port = link_ports[lnk.index]
                port["x0"] = box["x1"]
                port["y0_top"] = cursor
                port["y0_bot"] = cursor - lh
                cursor -= lh

            ins = sorted(in_edges[nid], key=lambda lnk: (-_prev_hop_cy(lnk), lnk.index))
            cursor = box["y1"]
            for lnk in ins:
                lh = box["h"] * (lnk.value / node_val) if node_val > 0 else 0.0
                port = link_ports[lnk.index]
                port["x1"] = box["x0"]
                port["y1_top"] = cursor
                port["y1_bot"] = cursor - lh
                cursor -= lh

        return {
            "columns": columns,
            "max_layer": max_layer,
            "node_boxes": node_boxes,
            "node_values": node_values,
            "in_edges": in_edges,
            "out_edges": out_edges,
            "col_x_centers": col_x_centers,
            "col_x_bounds": col_x_bounds,
            "link_ports": link_ports,
            "y_bot": y_bot,
            "y_top": y_top,
            "x_left": x_left,
            "plot_w": plot_w,
            "label_sides": label_sides,
            "pad_top": pad_top,
            "pad_right": pad_right,
        }

    def _resolve_colors(self) -> tuple[dict[Any, tuple], list[tuple]]:
        self.resetSeriesColors()
        node_colors: dict[Any, tuple] = {}
        for nid in self._node_order:
            spec = self._nodes[nid]
            node_colors[nid] = spec.color if spec.color is not None else self.nextSeriesColor()

        link_mode = self.getAttr("linkColorMode")
        if link_mode not in _VALID_LINK_COLOR_MODES:
            raise ValueError(
                f"linkColorMode must be one of {sorted(_VALID_LINK_COLOR_MODES)}, got {link_mode!r}"
            )
        link_alpha = max(0, min(255, int(self.getAttr("linkAlpha"))))
        fixed_color = to_rgba(self.getAttr("linkColor"))

        link_colors: list[tuple] = []
        for link in self._links:
            if link.color is not None:
                link_colors.append(link.color)
            elif link_mode == "target":
                c = node_colors[link.target]
                link_colors.append((c[0], c[1], c[2], link_alpha))
            elif link_mode == "fixed":
                link_colors.append(fixed_color)
            else:
                c = node_colors[link.source]
                link_colors.append((c[0], c[1], c[2], link_alpha))

        return node_colors, link_colors

    def _populate_legends(self, link_colors: Sequence[tuple]) -> None:
        self.legendbox = LegendBox()
        seen: set[tuple[str, tuple]] = set()
        for link, color in zip(self._links, link_colors):
            if link.legend:
                key = (link.legend, color)
                if key not in seen:
                    seen.add(key)
                    self.legendbox.add(link.legend, symbol=symbols.RECTANGLE, color=color)

        for entry in self._manual_legends:
            if len(entry) == 2:
                text, color = entry
                self.legendbox.add(text, symbol=symbols.RECTANGLE, color=to_rgba(color))
            elif len(entry) == 3:
                text, symb, color = entry
                self.legendbox.add(text, symbol=symb, color=to_rgba(color))
            else:
                raise ValueError("Sankey legends entries must be (text, color) or (text, symbol, color)")

    def _render_ribbons(
        self,
        layout: dict[str, Any],
        link_colors: Sequence[tuple],
        ribbon_batch: shapes.Batch,
        link_label_batch: shapes.Batch,
        text_color: tuple,
        font_size: int,
        avoid_boxes: Sequence[tuple[float, float, float, float]] = (),
    ) -> None:
        curvature = max(0.0, min(1.0, float(self.getAttr("curvature"))))
        show_link_values = bool(self.getAttr("showLinkValues"))
        value_format = self.getAttr("valueFormat")
        link_font_size = max(10, int(font_size * 0.8))
        span_label_groups: dict[int, list[dict]] = {}

        for link, color in zip(self._links, link_colors):
            if link.value <= 0:
                continue
            p = layout["link_ports"][link.index]
            waypoints = p.get("waypoints", ())
            cmds = _ribbon_commands(
                p["x0"],
                p["y0_bot"],
                p["y0_top"],
                p["x1"],
                p["y1_bot"],
                p["y1_top"],
                curvature,
                waypoints=waypoints,
            )
            shapes.Path(cmds, color=color, batch=ribbon_batch)

            if show_link_values or link.label is not None:
                lbl_text = link.label if link.label is not None else _format_flow_value(link.value, value_format)
                if waypoints:
                    # Place link label inside the middle inter-column span rather than over a node column
                    seg_points = [
                        (p["x0"], p["y0_bot"], p["y0_top"]),
                        *[
                            edge_pt
                            for wx0, wx1, wy_bot, wy_top in waypoints
                            for edge_pt in ((wx0, wy_bot, wy_top), (wx1, wy_bot, wy_top))
                        ],
                        (p["x1"], p["y1_bot"], p["y1_top"]),
                    ]
                    num_spans = len(waypoints) + 1
                    mid_span = num_spans // 2
                    sx0, sy0_b, sy0_t = seg_points[2 * mid_span]
                    sx1, sy1_b, sy1_t = seg_points[2 * mid_span + 1]
                    mx = (sx0 + sx1) / 2.0
                    my = ((sy0_b + sy0_t) / 2.0 + (sy1_b + sy1_t) / 2.0) / 2.0
                    span_key = p["src_col"] + mid_span
                else:
                    mx = (p["x0"] + p["x1"]) / 2.0
                    my = ((p["y0_bot"] + p["y0_top"]) / 2.0 + (p["y1_bot"] + p["y1_top"]) / 2.0) / 2.0
                    span_key = p["src_col"]

                probe = Text(lbl_text, 0, 0, fontSize=link_font_size, color=text_color)
                span_label_groups.setdefault(span_key, []).append(
                    {"text": lbl_text, "cx": mx, "cy": my, "w": probe.width, "h": probe.height}
                )

        min_lbl_gap = max(4.0, link_font_size * 0.15)
        h_gap = max(4.0, link_font_size * 0.2)
        y_bot, y_top = layout["y_bot"], layout["y_top"]
        for entries in span_label_groups.values():
            # Nudge link labels away from horizontally overlapping node labels before resolving group spacing
            for idx, entry in enumerate(entries):
                for ox, oy, ow, oh in avoid_boxes:
                    if abs(entry["cx"] - ox) < (entry["w"] + ow) / 2.0 + h_gap:
                        if abs(entry["cy"] - oy) < (entry["h"] + oh) / 2.0 + min_lbl_gap:
                            up_y = oy + (oh + entry["h"]) / 2.0 + min_lbl_gap
                            dn_y = oy - (oh + entry["h"]) / 2.0 - min_lbl_gap
                            up_clear = up_y + entry["h"] / 2.0 <= y_top and not any(
                                j != idx
                                and abs(other["cx"] - entry["cx"]) < (other["w"] + entry["w"]) / 2.0 + h_gap
                                and abs(other["cy"] - up_y) < (other["h"] + entry["h"]) / 2.0 + min_lbl_gap
                                for j, other in enumerate(entries)
                            )
                            dn_clear = dn_y - entry["h"] / 2.0 >= y_bot and not any(
                                j != idx
                                and abs(other["cx"] - entry["cx"]) < (other["w"] + entry["w"]) / 2.0 + h_gap
                                and abs(other["cy"] - dn_y) < (other["h"] + entry["h"]) / 2.0 + min_lbl_gap
                                for j, other in enumerate(entries)
                            )
                            if up_clear:
                                entry["cy"] = up_y
                            elif dn_clear:
                                entry["cy"] = dn_y
                            elif up_y + entry["h"] / 2.0 <= y_top:
                                entry["cy"] = up_y
                            else:
                                entry["cy"] = dn_y

            _nudge_label_positions(
                entries,
                min_gap=min_lbl_gap,
                y_min=y_bot,
                y_max=y_top,
            )
            for entry in entries:
                Text(
                    entry["text"],
                    entry["cx"],
                    entry["cy"],
                    fontSize=link_font_size,
                    color=text_color,
                    batch=link_label_batch,
                )

    def _render_nodes(
        self,
        layout: dict[str, Any],
        node_colors: dict[Any, tuple],
        node_batch: shapes.Batch,
    ) -> None:
        outline_w = int(self.getAttr("nodeOutlineWidth") or 0)
        outline_color = to_rgba(self.getAttr("nodeOutlineColor"))
        node_boxes = layout["node_boxes"]
        for nid in self._node_order:
            box = node_boxes[nid]
            shapes.Rectangle(
                box["x0"],
                box["y0"],
                max(1.0, box["x1"] - box["x0"]),
                max(1.0, box["y1"] - box["y0"]),
                color=node_colors[nid],
                batch=node_batch,
                outlineWidth=outline_w,
                outlineColor=outline_color,
            )

    def _render_labels(
        self,
        layout: dict[str, Any],
        node_colors: dict[Any, tuple],
        label_batch: shapes.Batch,
        text_color: tuple,
        font_size: int,
    ) -> list[Text]:
        label_pos_mode = self.getAttr("labelPosition")
        label_gap = float(self.getAttr("labelGap"))
        max_layer = layout["max_layer"]
        node_values = layout["node_values"]
        node_boxes = layout["node_boxes"]
        columns = layout["columns"]
        stored_sides = layout.get("label_sides") or {}

        label_groups: dict[tuple[int, str], list[dict]] = {}
        for col_idx, col in enumerate(columns):
            for nid in col:
                label_str = self._node_label_text(nid, node_values)
                box = node_boxes[nid]
                probe = Text(label_str, 0, 0, fontSize=font_size, color=text_color)
                lw, lh = probe.width, probe.height
                side = stored_sides.get(nid)
                if side is None:
                    side = _label_side(label_pos_mode, col_idx, max_layer)

                if side == "left":
                    cx = box["x0"] - label_gap - lw / 2.0
                    ink = text_color
                elif side == "inside":
                    cx = (box["x0"] + box["x1"]) / 2.0
                    ink = (0, 0, 0, 255) if isLightOrDark(node_colors[nid]) else (255, 255, 255, 255)
                else:
                    cx = box["x1"] + label_gap + lw / 2.0
                    ink = text_color

                label_groups.setdefault((col_idx, side), []).append(
                    {
                        "text": label_str,
                        "cx": cx,
                        "cy": box["cy"],
                        "w": lw,
                        "h": lh,
                        "color": ink,
                        "col": col_idx,
                        "side": side,
                    }
                )

        # Labels stay on their node centers. Sliding them down to dodge a neighbor
        # detaches the name from its bar once the type is larger than the gap.
        min_v_gap = max(4.0, font_size * 0.15)
        placed: list[dict] = []
        for (_, side), entries in label_groups.items():
            if side != "inside":
                _nudge_label_positions(
                    entries,
                    min_gap=min_v_gap,
                    y_min=layout["y_bot"],
                    y_max=layout["y_top"],
                )
            placed.extend(entries)

        label_elements: list[Text] = []
        for entry in placed:
            label_elements.append(
                Text(
                    entry["text"],
                    entry["cx"],
                    entry["cy"],
                    fontSize=font_size,
                    color=entry["color"],
                    batch=label_batch,
                )
            )
        return label_elements

    def _render_headers(
        self,
        layout: dict[str, Any],
        label_batch: shapes.Batch,
        text_color: tuple,
    ) -> list[Text]:
        top_edge = float(layout["y_top"])
        header_elements: list[Text] = []
        if self._stage_titles:
            stage_fs = self.getAttr("stageFontSize")
            stage_gap = max(18.0, stage_fs * 0.65)
            max_stage_top = top_edge
            for col_idx, stage_title in enumerate(self._stage_titles):
                if not stage_title or col_idx not in layout["col_x_centers"]:
                    continue
                st = Text(
                    str(stage_title),
                    layout["col_x_centers"][col_idx],
                    top_edge,
                    fontSize=stage_fs,
                    color=text_color,
                    batch=label_batch,
                )
                st.push(0, stage_gap + st.height / 2.0)
                max_stage_top = max(max_stage_top, st.getCenterPos()[1] + st.height / 2.0)
                header_elements.append(st)
            top_edge = max_stage_top

        if self.titleText:
            title_fs = self.getAttr("titleFontSize")
            title_gap = max(20.0, title_fs * 0.4)
            title = Text(
                self.titleText,
                layout["x_left"] + layout["plot_w"] / 2.0,
                top_edge,
                fontSize=title_fs,
                color=text_color,
                batch=label_batch,
            )
            title.push(0, title_gap + title.height / 2.0)
            header_elements.append(title)

        return header_elements

    def __prepare__(self):
        self.legendbox = LegendBox()
        text_color = to_rgba(self.getAttr("color"))
        font_size = self.getAttr("fontSize")

        if not self._node_order:
            if self.titleText:
                title_batch = shapes.Batch()
                self.addDrawingFunction(title_batch, 3)
                title = Text(
                    self.titleText,
                    self.windowBox[0] + (self.windowBox[2] - self.windowBox[0]) / 2.0,
                    self.windowBox[3],
                    fontSize=self.getAttr("titleFontSize"),
                    color=text_color,
                    batch=title_batch,
                )
                title.push(0, title.height * 1.2)
                self.includeElement(title)
            return

        layout = self._resolve_layout()
        pad_top = int(layout.get("pad_top") or 0)
        pad_right = int(layout.get("pad_right") or 0)
        if pad_top or pad_right:
            # Grow the canvas around the flows. Top and right padding do not
            # shift coordinates, so nodes and labels stay where they were placed.
            self.addPaddingCondition(top=pad_top, right=pad_right)
        node_colors, link_colors = self._resolve_colors()
        self._populate_legends(link_colors)

        ribbon_batch = shapes.Batch()
        node_batch = shapes.Batch()
        link_label_batch = shapes.Batch()
        label_batch = shapes.Batch()

        self.addDrawingFunction(ribbon_batch, 0)
        self.addDrawingFunction(node_batch, 1)
        self.addDrawingFunction(link_label_batch, 2)
        self.addDrawingFunction(label_batch, 3)

        label_elements = self._render_labels(layout, node_colors, label_batch, text_color, font_size)
        avoid_boxes = [
            (*el.getCenterPos(), float(el.width), float(el.height))
            for el in label_elements
        ]
        self._render_ribbons(
            layout,
            link_colors,
            ribbon_batch,
            link_label_batch,
            text_color,
            font_size,
            avoid_boxes=avoid_boxes,
        )
        self._render_nodes(layout, node_colors, node_batch)
        header_elements = self._render_headers(layout, label_batch, text_color)

        # Register protruding bounds after all drawing batches exist in self.shapes
        for el in label_elements:
            self.includeElement(el)
        for el in header_elements:
            self.includeElement(el)
