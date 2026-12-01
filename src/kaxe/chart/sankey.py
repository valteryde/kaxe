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


def _column_heights_and_gap(
    col: Sequence[Any],
    node_values: dict[Any, float],
    px_per_unit: float,
    plot_height: float,
    node_gap: float,
    min_node_height: float,
) -> tuple[list[float], float, float]:
    heights = [
        node_values[nid] * px_per_unit if px_per_unit > 0 and node_values[nid] > 0 else min_node_height
        for nid in col
    ]
    eff_gap = _effective_column_gap(len(col), plot_height, node_gap)
    total_h = sum(heights) + eff_gap * max(0, len(col) - 1)
    return heights, eff_gap, total_h


def _column_y_centers(
    columns: Sequence[Sequence[Any]],
    node_values: dict[Any, float],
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
            col, node_values, px_per_unit, plot_height, node_gap, min_node_height
        )
        y_cursor = plot_y_bot + (plot_height + total_h) / 2.0
        for nid, h in zip(col, heights):
            centers[nid] = y_cursor - h / 2.0
            y_cursor -= h + eff_gap
    return centers


def _effective_column_gap(count: int, plot_height: float, desired_gap: float) -> float:
    if count <= 1 or plot_height <= 0:
        return 0.0
    max_total_gap = plot_height * 0.55
    if desired_gap * (count - 1) > max_total_gap:
        return max_total_gap / (count - 1)
    return desired_gap


def _compute_px_scale(
    columns: Sequence[Sequence[Any]],
    node_values: dict[Any, float],
    plot_height: float,
    node_gap: float,
) -> float:
    scale = math.inf
    for col in columns:
        col_sum = sum(node_values[nid] for nid in col)
        if col_sum <= 0:
            continue
        eff_gap = _effective_column_gap(len(col), plot_height, node_gap)
        avail = max(1.0, plot_height - eff_gap * max(0, len(col) - 1))
        scale = min(scale, avail / col_sum)
    return 0.0 if math.isinf(scale) else scale


def _barycenter_sort_column(
    col: list[Any],
    centers: dict[Any, float],
    node_specs: dict[Any, _NodeSpec],
    edges_fn,
    neighbor_fn,
) -> list[Any]:
    pos_map = {nid: idx for idx, nid in enumerate(col)}
    scored: list[tuple] = []
    for nid in col:
        spec = node_specs[nid]
        weighted_sum = 0.0
        total_w = 0.0
        for link in edges_fn(nid):
            w = link.value if link.value > 0 else 1e-6
            weighted_sum += w * centers[neighbor_fn(link)]
            total_w += w
        cy = weighted_sum / total_w if total_w > 0 else centers[nid]
        scored.append(
            (
                0 if spec.order is not None else 1,
                spec.order if spec.order is not None else 0,
                -cy,
                pos_map[nid],
                nid,
            )
        )
    scored.sort(key=lambda item: item[:4])
    return [item[4] for item in scored]


def _order_columns(
    columns: list[list[Any]],
    node_specs: dict[Any, _NodeSpec],
    node_values: dict[Any, float],
    in_edges: dict[Any, list[_LinkSpec]],
    out_edges: dict[Any, list[_LinkSpec]],
    sort_mode: str,
    plot_y_bot: float,
    plot_height: float,
    node_gap: float,
    px_per_unit: float,
) -> list[list[Any]]:
    ordered: list[list[Any]] = []
    for col in columns:
        if sort_mode == "descending":
            ordered.append(
                sorted(
                    col,
                    key=lambda nid: (
                        0 if node_specs[nid].order is not None else 1,
                        node_specs[nid].order if node_specs[nid].order is not None else 0,
                        -node_values[nid],
                        node_specs[nid].index,
                    ),
                )
            )
        else:
            ordered.append(
                sorted(
                    col,
                    key=lambda nid: (
                        0 if node_specs[nid].order is not None else 1,
                        node_specs[nid].order if node_specs[nid].order is not None else 0,
                        node_specs[nid].index,
                    ),
                )
            )

    if sort_mode != "auto" or len(ordered) <= 1:
        return ordered

    min_h = max(4.0, plot_height * 0.01)
    for _ in range(12):
        prev_snapshot = [list(c) for c in ordered]
        centers = _column_y_centers(ordered, node_values, px_per_unit, plot_y_bot, plot_height, node_gap, min_h)
        for col_idx in range(1, len(ordered)):
            ordered[col_idx] = _barycenter_sort_column(
                ordered[col_idx],
                centers,
                node_specs,
                lambda nid: in_edges[nid],
                lambda link: link.source,
            )
            centers = _column_y_centers(ordered, node_values, px_per_unit, plot_y_bot, plot_height, node_gap, min_h)

        for col_idx in range(len(ordered) - 2, -1, -1):
            ordered[col_idx] = _barycenter_sort_column(
                ordered[col_idx],
                centers,
                node_specs,
                lambda nid: out_edges[nid],
                lambda link: link.target,
            )
            centers = _column_y_centers(ordered, node_values, px_per_unit, plot_y_bot, plot_height, node_gap, min_h)

        if ordered == prev_snapshot:
            break

    return ordered


def _nudge_label_positions(entries: list[dict], min_gap: float = 6.0) -> None:
    """Resolve vertical overlaps among labels sharing one side of a column."""
    if len(entries) <= 1:
        return
    entries.sort(key=lambda e: -e["cy"])
    for idx in range(1, len(entries)):
        prev = entries[idx - 1]
        cur = entries[idx]
        prev_bottom = prev["cy"] - prev["h"] / 2.0
        cur_top = cur["cy"] + cur["h"] / 2.0
        overlap = cur_top - (prev_bottom - min_gap)
        if overlap > 0:
            cur["cy"] -= overlap


def _ribbon_commands(
    x0: float,
    y0_bot: float,
    y0_top: float,
    x1: float,
    y1_bot: float,
    y1_top: float,
    curvature: float,
) -> list[tuple]:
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

        columns: list[list[Any]] = [[] for _ in range(max_layer + 1)]
        for nid in self._node_order:
            columns[layers[nid]].append(nid)

        in_flows, out_flows, node_values = _compute_node_flows(self._node_order, in_edges, out_edges)

        window_box = getattr(self, "windowBox", None)
        if window_box is None:
            window_box = [0, 0, self.getAttr("width"), self.getAttr("height")]
        x_left, y_bot, x_right, y_top = window_box
        plot_w = max(1.0, float(x_right - x_left))
        plot_h = max(1.0, float(y_top - y_bot))

        node_w = min(float(self.getAttr("nodeWidth")), plot_w * 0.25)
        node_gap = float(self.getAttr("nodeGap"))
        px_per_unit = _compute_px_scale(columns, node_values, plot_h, node_gap)

        columns = _order_columns(
            columns,
            self._nodes,
            node_values,
            in_edges,
            out_edges,
            sort_mode,
            y_bot,
            plot_h,
            node_gap,
            px_per_unit,
        )

        # Resolve node rectangles
        node_boxes: dict[Any, dict[str, float]] = {}
        col_x_centers: dict[int, float] = {}
        min_h = max(4.0, plot_h * 0.01)

        for col_idx, col in enumerate(columns):
            if max_layer == 0:
                x0 = x_left + (plot_w - node_w) / 2.0
            else:
                x0 = x_left + col_idx * (plot_w - node_w) / max_layer
            x0_n = round(x0)
            x1_n = max(x0_n + 1, round(x0 + node_w))
            col_x_centers[col_idx] = (x0_n + x1_n) / 2.0

            if not col:
                continue

            heights, eff_gap, total_h = _column_heights_and_gap(
                col, node_values, px_per_unit, plot_h, node_gap, min_h
            )
            y_cursor = y_bot + (plot_h + total_h) / 2.0

            for nid, h in zip(col, heights):
                y1_n = round(y_cursor)
                y0_n = min(y1_n - 1, round(y_cursor - h))
                node_boxes[nid] = {
                    "x0": float(x0_n),
                    "y0": float(y0_n),
                    "x1": float(x1_n),
                    "y1": float(y1_n),
                    "cy": (y0_n + y1_n) / 2.0,
                    "h": float(y1_n - y0_n),
                    "col": col_idx,
                }
                y_cursor -= h + eff_gap

        # Resolve link ports along node edges (ordered top-to-bottom by neighbor cy)
        link_ports: dict[int, dict[str, float]] = {}
        for nid in self._node_order:
            if nid not in node_boxes:
                continue
            box = node_boxes[nid]
            node_val = node_values[nid]

            outs = sorted(
                out_edges[nid],
                key=lambda lnk: (-node_boxes[lnk.target]["cy"], lnk.index),
            )
            cursor = box["y1"]
            for lnk in outs:
                lh = box["h"] * (lnk.value / node_val) if node_val > 0 else 0.0
                port = link_ports.setdefault(lnk.index, {})
                port["x0"] = box["x1"]
                port["y0_top"] = cursor
                port["y0_bot"] = cursor - lh
                cursor -= lh

            ins = sorted(
                in_edges[nid],
                key=lambda lnk: (-node_boxes[lnk.source]["cy"], lnk.index),
            )
            cursor = box["y1"]
            for lnk in ins:
                lh = box["h"] * (lnk.value / node_val) if node_val > 0 else 0.0
                port = link_ports.setdefault(lnk.index, {})
                port["x1"] = box["x0"]
                port["y1_top"] = cursor
                port["y1_bot"] = cursor - lh
                cursor -= lh

        return {
            "columns": columns,
            "max_layer": max_layer,
            "node_boxes": node_boxes,
            "node_values": node_values,
            "col_x_centers": col_x_centers,
            "link_ports": link_ports,
            "y_top": y_top,
            "x_left": x_left,
            "plot_w": plot_w,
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
    ) -> None:
        curvature = max(0.0, min(1.0, float(self.getAttr("curvature"))))
        show_link_values = bool(self.getAttr("showLinkValues"))
        value_format = self.getAttr("valueFormat")

        for link, color in zip(self._links, link_colors):
            if link.value <= 0:
                continue
            p = layout["link_ports"][link.index]
            cmds = _ribbon_commands(
                p["x0"],
                p["y0_bot"],
                p["y0_top"],
                p["x1"],
                p["y1_bot"],
                p["y1_top"],
                curvature,
            )
            shapes.Path(cmds, color=color, batch=ribbon_batch)

            if show_link_values or link.label is not None:
                lbl_text = link.label if link.label is not None else _format_flow_value(link.value, value_format)
                mx = (p["x0"] + p["x1"]) / 2.0
                my = ((p["y0_bot"] + p["y0_top"]) / 2.0 + (p["y1_bot"] + p["y1_top"]) / 2.0) / 2.0
                Text(
                    lbl_text,
                    mx,
                    my,
                    fontSize=max(10, int(font_size * 0.8)),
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
        if label_pos_mode not in _VALID_LABEL_POSITIONS:
            raise ValueError(
                f"labelPosition must be one of {sorted(_VALID_LABEL_POSITIONS)}, got {label_pos_mode!r}"
            )
        label_gap = float(self.getAttr("labelGap"))
        show_values = bool(self.getAttr("showValues"))
        value_format = self.getAttr("valueFormat")
        max_layer = layout["max_layer"]
        node_values = layout["node_values"]
        node_boxes = layout["node_boxes"]

        label_groups: dict[tuple[int, str], list[dict]] = {}
        for col_idx, col in enumerate(layout["columns"]):
            for nid in col:
                spec = self._nodes[nid]
                base = spec.label if spec.label is not None else str(nid)
                label_str = (
                    f"{base} ({_format_flow_value(node_values[nid], value_format)})"
                    if show_values
                    else base
                )
                side = ("left" if (col_idx == 0 and max_layer > 0) else "right") if label_pos_mode in ("auto", "outside") else label_pos_mode
                box = node_boxes[nid]
                probe = Text(label_str, 0, 0, fontSize=font_size, color=text_color)
                lw, lh = probe.width, probe.height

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
                    {"text": label_str, "cx": cx, "cy": box["cy"], "w": lw, "h": lh, "color": ink}
                )

        label_elements: list[Text] = []
        for (_, side), entries in label_groups.items():
            if side != "inside":
                _nudge_label_positions(entries, min_gap=max(4.0, font_size * 0.15))
            for entry in entries:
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

        self._render_ribbons(layout, link_colors, ribbon_batch, link_label_batch, text_color, font_size)
        self._render_nodes(layout, node_colors, node_batch)
        label_elements = self._render_labels(layout, node_colors, label_batch, text_color, font_size)
        header_elements = self._render_headers(layout, label_batch, text_color)

        # Register protruding bounds after all drawing batches exist in self.shapes
        for el in label_elements:
            self.includeElement(el)
        for el in header_elements:
            self.includeElement(el)
