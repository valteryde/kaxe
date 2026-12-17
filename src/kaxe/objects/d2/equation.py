
from ...core.shapes import shapes
from ...core.svg import SvgDocument
from ...core.color import to_rgba
from ...core.symbol import symbol
from ...plot import identities
from ...core.helper import vdiff, vlen
import math


_CONTOUR_NEIGHBORS = (
    (0, 1), (0, -1), (1, 0), (-1, 0),
    (-1, -1), (1, 1), (-1, 1), (1, -1),
)


def _contour_adjacency(dotsPosAbstract):
    connections = {}
    for x, y in dotsPosAbstract:
        neighbors = []
        for dx, dy in _CONTOUR_NEIGHBORS:
            other = (x + dx, y + dy)
            if other in dotsPosAbstract:
                neighbors.append(other)
        if neighbors:
            connections[(x, y)] = neighbors
    return connections


def _contour_edge_key(a, b):
    return (a, b) if a <= b else (b, a)


def _abstract_to_pixel(abstract_pos, parent):
    px, py = abstract_pos
    if parent == identities.XYPLOT:
        return (px, py)
    x, y = parent.inversetranslate(px, py)
    pixel = parent.pixel(x, y)
    if pixel[0] is None or pixel[1] is None:
        return None
    return pixel


def trace_contour_polylines(dotsPosAbstract, parent):
    """Return ordered pixel-space polylines traced from contour grid hits."""
    polylines = []
    for chain in trace_contour_chains(dotsPosAbstract):
        pixel_chain = []
        for pos in chain:
            pixel = _abstract_to_pixel(pos, parent)
            if pixel is not None:
                pixel_chain.append(pixel)
        if len(pixel_chain) >= 2:
            polylines.append(pixel_chain)
    return polylines


# Pixel tolerance for the stroked contour. Half a pixel stays inside the stroke;
# the cap is only used when a level would otherwise exceed the vertex budget.
_VECTOR_TOLERANCE = 0.5
_VECTOR_TOLERANCE_CAP = 1.0
_VECTOR_VERTEX_BUDGET = 4000


def _grid_key(pos):
    x, y = pos
    gx = int(round(float(x)))
    gy = int(round(float(y)))
    if abs(float(x) - gx) > 1e-3 or abs(float(y) - gy) > 1e-3:
        return None
    return (gx, gy)


def _visible_circle(circles):
    for circle in circles:
        if not circle.__hidden__:
            return circle
    return None


def _douglas_peucker(points, epsilon):
    """Keep every vertex that leaves the chord by more than ``epsilon``."""
    count = len(points)
    if count < 3 or epsilon <= 0:
        return list(points)

    keep = [False] * count
    keep[0] = True
    keep[-1] = True
    stack = [(0, count - 1)]

    while stack:
        start, end = stack.pop()
        if end <= start + 1:
            continue
        ax, ay = points[start]
        bx, by = points[end]
        dx = bx - ax
        dy = by - ay
        length = math.hypot(dx, dy)
        max_dist = -1.0
        index = -1
        for i in range(start + 1, end):
            px, py = points[i]
            if length == 0:
                dist = math.hypot(px - ax, py - ay)
            else:
                dist = abs(dy * px - dx * py + bx * ay - by * ax) / length
            if dist > max_dist:
                max_dist = dist
                index = i
        if index != -1 and max_dist > epsilon:
            keep[index] = True
            stack.append((start, index))
            stack.append((index, end))

    return [points[i] for i in range(count) if keep[i]]


def _dedupe_contour_run(points):
    if not points:
        return []
    closed = len(points) > 2 and points[0] == points[-1]
    body = points[:-1] if closed else points
    deduped = [body[0]]
    for point in body[1:]:
        if point != deduped[-1]:
            deduped.append(point)
    if closed and len(deduped) >= 3:
        deduped.append(deduped[0])
    return deduped


def _split_contour_pixels(pixels, closed):
    """Split ``None`` gaps. A closed ring is joined back across its start."""
    runs = []
    current = []
    for point in pixels:
        if point is None:
            if current:
                runs.append(current)
                current = []
            continue
        current.append(point)
    if current:
        runs.append(current)

    if (
        closed
        and len(runs) >= 2
        and pixels
        and pixels[0] is not None
        and runs[0][0] == pixels[0]
        and runs[-1][-1] == pixels[0]
    ):
        merged = runs[-1] + runs[0][1:]
        runs = [merged, *runs[1:-1]]

    long_runs = []
    isolated = []
    for run in runs:
        cleaned = _dedupe_contour_run(run)
        if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and len(cleaned) < 4:
            cleaned = cleaned[:-1]
        if len(cleaned) >= 2:
            long_runs.append(cleaned)
        elif len(cleaned) == 1:
            isolated.append(cleaned[0])
    return long_runs, isolated


def _simplify_contour_runs(runs):
    def apply(tolerance):
        simplified = []
        dots = []
        for run in runs:
            reduced = _dedupe_contour_run(_douglas_peucker(run, tolerance))
            if len(reduced) >= 2 and reduced[0] == reduced[-1] and len(reduced) < 4:
                reduced = reduced[:-1]
            if len(reduced) >= 2:
                simplified.append(reduced)
            elif len(reduced) == 1:
                dots.append(reduced[0])
        return simplified, dots

    simplified, dots = apply(_VECTOR_TOLERANCE)
    if sum(len(run) for run in simplified) <= _VECTOR_VERTEX_BUDGET:
        return simplified, dots

    best, best_dots = apply(_VECTOR_TOLERANCE_CAP)
    if sum(len(run) for run in best) > _VECTOR_VERTEX_BUDGET:
        return best, best_dots

    low = _VECTOR_TOLERANCE
    high = _VECTOR_TOLERANCE_CAP
    for _ in range(6):
        mid = (low + high) / 2
        trial, trial_dots = apply(mid)
        if sum(len(run) for run in trial) <= _VECTOR_VERTEX_BUDGET:
            best, best_dots = trial, trial_dots
            high = mid
        else:
            low = mid
    return best, best_dots


def _contour_path_commands(runs):
    commands = []
    for run in runs:
        closed = len(run) >= 4 and run[0] == run[-1]
        coords = run[:-1] if closed else run
        if len(coords) < 2:
            continue
        commands.append(("M", coords[0][0], coords[0][1]))
        for px, py in coords[1:]:
            commands.append(("L", px, py))
        if closed:
            commands.append(("Z",))
    return commands


def _thin_grid(points):
    """Zhang-Suen thinning. ``points`` are integer grid keys."""
    pixels = set(points)
    if len(pixels) < 3:
        return pixels

    def neighbors(x, y):
        return (
            (x, y + 1),
            (x + 1, y + 1),
            (x + 1, y),
            (x + 1, y - 1),
            (x, y - 1),
            (x - 1, y - 1),
            (x - 1, y),
            (x - 1, y + 1),
        )

    changed = True
    while changed:
        changed = False
        for step in (0, 1):
            remove = []
            for x, y in pixels:
                vals = [1 if point in pixels else 0 for point in neighbors(x, y)]
                count = sum(vals)
                if count < 2 or count > 6:
                    continue
                transitions = sum(
                    1 for i in range(8) if vals[i] == 0 and vals[(i + 1) % 8] == 1
                )
                if transitions != 1:
                    continue
                if step == 0:
                    if vals[0] * vals[2] * vals[4] or vals[2] * vals[4] * vals[6]:
                        continue
                elif vals[0] * vals[2] * vals[6] or vals[0] * vals[4] * vals[6]:
                    continue
                remove.append((x, y))
            if remove:
                changed = True
                for point in remove:
                    pixels.discard(point)
    return pixels


def _trace_centerlines(pixels):
    """Walk each grid pixel once, preferring the straightest continuation.

    Closed chains repeat the start pixel. The sampler's hit band is several
    pixels thick and 8-connected, so tracing every edge would stroke a mesh.
    """
    pixels = set(pixels)
    if not pixels:
        return []

    adjacency = {}
    for x, y in pixels:
        adjacency[(x, y)] = [
            (x + dx, y + dy)
            for dx, dy in _CONTOUR_NEIGHBORS
            if (x + dx, y + dy) in pixels
        ]

    unused = set(pixels)
    chains = []

    def best_next(prev, current):
        dx = current[0] - prev[0]
        dy = current[1] - prev[1]
        best = None
        best_score = None
        for nxt in adjacency[current]:
            if nxt not in unused:
                continue
            score = dx * (nxt[0] - current[0]) + dy * (nxt[1] - current[1])
            if best is None or score > best_score or (score == best_score and nxt < best):
                best = nxt
                best_score = score
        return best

    def consume(start, first):
        chain = [start]
        unused.discard(start)
        prev = start
        current = first
        while current is not None and current in unused:
            unused.discard(current)
            chain.append(current)
            prev, current = current, best_next(prev, current)
        if len(chain) > 2 and chain[-1] != start and start in adjacency[chain[-1]]:
            chain.append(start)
        return chain

    endpoints = sorted(point for point in pixels if len(adjacency[point]) <= 1)
    for start in endpoints:
        if start not in unused:
            continue
        nxt = next((point for point in adjacency[start] if point in unused), None)
        if nxt is None:
            unused.discard(start)
            chains.append([start])
            continue
        chains.append(consume(start, nxt))

    while unused:
        start = min(unused)
        nxt = next((point for point in adjacency[start] if point in unused), None)
        if nxt is None:
            unused.discard(start)
            chains.append([start])
            continue
        chains.append(consume(start, nxt))

    return chains


def _extend_open_chains(chains, grid, skeleton):
    """Push open ends back through the band Zhang-Suen peeled off.

    Cells at a tapered end, including where a curve leaves the window, have two
    neighbors, so thinning deletes them and the stroke stops short of the dots.
    Peeled cells are grid hits that are not on the skeleton. An end may step on
    a peeled cell only when that cell does not touch a skeleton pixel farther
    along the curve, which fills the tip without following the side of the band.
    """
    skeleton = set(skeleton)
    peeled = set(grid) - skeleton
    used = set()

    def allowed(pixel, endpoint):
        if pixel in used or pixel not in peeled:
            return False
        x, y = pixel
        ex, ey = endpoint
        for dx, dy in _CONTOUR_NEIGHBORS:
            other = (x + dx, y + dy)
            if other in skeleton and max(abs(other[0] - ex), abs(other[1] - ey)) > 2:
                return False
        return True

    def grow(chain, at_start):
        if at_start:
            origin = chain[0]
            anchor = chain[min(4, len(chain) - 1)]
        else:
            origin = chain[-1]
            anchor = chain[max(0, len(chain) - 5)]
        direction_x = origin[0] - anchor[0]
        direction_y = origin[1] - anchor[1]
        if direction_x == 0 and direction_y == 0:
            return
        parent = {origin: None}
        queue = [origin]
        best = None
        best_key = (0, 0)
        head = 0
        while head < len(queue):
            current = queue[head]
            head += 1
            x, y = current
            for dx, dy in _CONTOUR_NEIGHBORS:
                nxt = (x + dx, y + dy)
                if nxt in parent or not allowed(nxt, origin):
                    continue
                parent[nxt] = current
                queue.append(nxt)
                score = (nxt[0] - origin[0]) * direction_x + (nxt[1] - origin[1]) * direction_y
                reach = abs(nxt[0] - origin[0]) + abs(nxt[1] - origin[1])
                key = (score, reach)
                if score > 0 and key > best_key:
                    best_key = key
                    best = nxt
        if best is None:
            return
        # A side pocket sits on the centerline. A real tip is peeled clear of it.
        bx, by = best
        if any((bx + dx, by + dy) in skeleton for dx, dy in _CONTOUR_NEIGHBORS):
            return
        path = []
        current = best
        while current != origin:
            path.append(current)
            current = parent[current]
        path.reverse()
        if len(path) < 2:
            return
        used.update(path)
        if at_start:
            chain[:0] = reversed(path)
        else:
            chain.extend(path)

    extended = []
    for chain in sorted((list(chain) for chain in chains), key=len, reverse=True):
        if len(chain) >= 2 and chain[0] != chain[-1]:
            grow(chain, True)
            grow(chain, False)
        extended.append(chain)
    return extended


def _cover_band(grid, skeleton):
    """Screen distance from hit pixels to the centerline.

    The 95th percentile sets the stroke. The farthest warped cell does not
    fatten the whole curve, and on a uniform plot it matches the maximum.
    """
    if not grid or not skeleton:
        return 0.0
    skel = {key: grid[key] for key in skeleton if key in grid}
    if not skel:
        return 0.0
    skel_circles = list(skel.values())
    distances = []
    for key, circle in grid.items():
        x, y = key
        best = None
        for dx in range(-4, 5):
            for dy in range(-4, 5):
                other = skel.get((x + dx, y + dy))
                if other is None:
                    continue
                dist = math.hypot(circle.x - other.x, circle.y - other.y)
                if best is None or dist < best:
                    best = dist
        if best is None:
            best = min(
                math.hypot(circle.x - other.x, circle.y - other.y) for other in skel_circles
            )
        distances.append(best)
    if not distances:
        return 0.0
    distances.sort()
    index = min(len(distances) - 1, int(round(0.95 * (len(distances) - 1))))
    return distances[index]


def _runs_from_screen_chains(chains):
    runs = []
    isolated = []
    for chain in chains:
        if len(chain) < 2:
            if chain:
                isolated.append(chain[0])
            continue
        closed = chain[0] == chain[-1]
        long_runs, singles = _split_contour_pixels(chain, closed)
        runs.extend(long_runs)
        isolated.extend(singles)
    return runs, isolated


def _visible_grid(circles_at):
    grid = {}
    for key, circles in circles_at.items():
        circle = _visible_circle(circles)
        if circle is None:
            continue
        gkey = _grid_key(key)
        if gkey is None:
            return None
        grid.setdefault(gkey, circle)
    return grid


def _distance_to_segment(point, start, end):
    px, py = point
    ax, ay = start
    bx, by = end
    dx = bx - ax
    dy = by - ay
    length_sq = dx * dx + dy * dy
    if length_sq == 0:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / length_sq
    if t < 0:
        t = 0.0
    elif t > 1:
        t = 1.0
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _point_near_runs(point, runs, reach):
    for run in runs:
        closed = len(run) >= 4 and run[0] == run[-1]
        coords = run[:-1] if closed else run
        count = len(coords)
        limit = count if closed else count - 1
        for index in range(max(limit, 0)):
            if _distance_to_segment(point, coords[index], coords[(index + 1) % count]) <= reach:
                return True
    return False


def _drop_redundant_runs(runs, reach):
    """Drop fragments that already lie inside a longer stroke."""
    if len(runs) < 2 or reach <= 0:
        return runs
    ordered = sorted(runs, key=len, reverse=True)
    kept = []
    for run in ordered:
        closed = len(run) >= 4 and run[0] == run[-1]
        coords = run[:-1] if closed else run
        if kept and coords and all(_point_near_runs(point, kept, reach) for point in coords):
            continue
        kept.append(run)
    return kept


def _drop_points_on_strokes(points, runs, reach):
    """Skip dots the round stroke already covers."""
    if reach <= 0 or not runs or not points:
        return list(points)
    return [point for point in points if not _point_near_runs(point, runs, reach)]


def _unique_points(points):
    seen = set()
    unique = []
    for point in points:
        if point in seen:
            continue
        seen.add(point)
        unique.append(point)
    return unique


def _geometry_from_grid(grid):
    skeleton = _thin_grid(grid)
    chains = _extend_open_chains(_trace_centerlines(skeleton), grid, skeleton)
    screen_chains = []
    covered = set()
    for chain in chains:
        if len(chain) >= 2:
            covered.update(chain[:-1] if chain[0] == chain[-1] else chain)
        screen = []
        for key in chain:
            circle = grid.get(key)
            if circle is not None:
                screen.append((circle.x, circle.y))
        if screen:
            screen_chains.append(screen)

    runs, isolated = _runs_from_screen_chains(screen_chains)
    for key, circle in grid.items():
        if key in skeleton and key not in covered:
            isolated.append((circle.x, circle.y))
    runs, extra = _simplify_contour_runs(runs)
    isolated.extend(extra)
    used = {point for run in runs for point in run}
    isolated = _unique_points(point for point in isolated if point not in used)
    return runs, isolated, _cover_band(grid, skeleton)


def _geometry_from_abstract(circles_at):
    """Polyline fallback when hit positions are not an integer grid."""
    visible = {}
    for key, circles in circles_at.items():
        circle = _visible_circle(circles)
        if circle is not None:
            visible[key] = circle
    if not visible:
        return [], [], 0.0

    screen_chains = []
    covered = set()
    for chain in trace_contour_chains(visible):
        if len(chain) >= 2:
            covered.update(chain[:-1] if chain[0] == chain[-1] else chain)
        screen = [(visible[key].x, visible[key].y) for key in chain if key in visible]
        if screen:
            screen_chains.append(screen)
    runs, isolated = _runs_from_screen_chains(screen_chains)
    for key, circle in visible.items():
        if key not in covered:
            isolated.append((circle.x, circle.y))
    runs, extra = _simplify_contour_runs(runs)
    isolated.extend(extra)
    used = {point for run in runs for point in run}
    isolated = _unique_points(point for point in isolated if point not in used)
    return runs, isolated, 0.0


def trace_contour_chains(dotsPosAbstract):
    """Return abstract-grid chains. A closed chain repeats its start point."""
    if not dotsPosAbstract:
        return []

    connections = _contour_adjacency(dotsPosAbstract)
    visited_edges = set()
    chains = []

    def trace_from(start, first_neighbor):
        chain = [start]
        prev = start
        current = first_neighbor
        visited_edges.add(_contour_edge_key(start, first_neighbor))
        chain.append(current)

        while True:
            if current == start and len(chain) > 2:
                break

            next_node = None
            for neighbor in connections.get(current, []):
                if neighbor == prev:
                    continue
                edge = _contour_edge_key(current, neighbor)
                if edge not in visited_edges:
                    next_node = neighbor
                    break

            if next_node is None:
                break

            visited_edges.add(_contour_edge_key(current, next_node))
            prev = current
            current = next_node
            chain.append(current)
            if current == start:
                break
        return chain

    all_edges = set()
    for node, neighbors in connections.items():
        for neighbor in neighbors:
            all_edges.add(_contour_edge_key(node, neighbor))

    for edge in sorted(all_edges):
        if edge in visited_edges:
            continue
        chain = trace_from(edge[0], edge[1])
        if len(chain) >= 2:
            chains.append(chain)

    return chains


def _vector_geometry(circles_at):
    grid = _visible_grid(circles_at)
    if grid is None:
        return _geometry_from_abstract(circles_at)
    if not grid:
        return [], [], 0.0
    return _geometry_from_grid(grid)


class Equation:
    """
    A class to represent a mathematical equation from left and right side of equation.
    
    Supported in classical plots, polar plot and 3D plots as a 2D object with `z=0`

    Parameters
    ----------
    left : callable
        Left side of the equation
    right : callable
        Right side of the equation
    color : tuple|list, optional
        Color to display the equation , if default is None a random color will be assigned
    width : int
        Line thickness, default is 2
    
    Examples
    --------
    >>> def left(x, y):
    ...     return x**2 + y**2
    >>> def right(x, y):
    ...     return 1
    >>> eq = Equation(left, right)
    >>> eq.legend("Circle", color=(255, 0, 0, 255))
    >>> plt.add(eq)
    """
    

    def __init__(self, left, right, color:tuple=None, width:int=2, computePadding=50):
        self.batch = shapes.Batch()

        self.left = left
        self.right = right
        self.computePadding = computePadding
        
        self.width = width
        if color is None:
            self.color = None
            self._autoSeriesColor = True
        else:
            self._autoSeriesColor = False
            self.color = to_rgba(color)
        self.legendColor = self.color
        
        self.dots = []
        self.dotsPosAbstract = set()
        self._circles_at = {}

        self.steps = [1, 10, 100]

        self.supports = [identities.XYPLOT, identities.POLAR, identities.XYZPLOT]


    def __getPointsInBox__(self, box, step, parent):
        if step == -1:
            return
        
        delta = self.steps[step]

        xtot = int((box[1] - box[0]) / delta)
        ytot = int((box[3] - box[2]) / delta)
        
        grid = set()

        for i in range(xtot):
            px = (i * delta) + box[0]
            
            for j in range(ytot):
                py = (j * delta) + box[2]

                if parent == identities.XYPLOT:
                    x0, y0 = parent.inversepixel(px, py)
                    x1, y1 = parent.inversepixel(px, py+delta)
                    x2, y2 = parent.inversepixel(px+delta, py)
                    x3, y3 = parent.inversepixel(px+delta, py+delta)
                elif parent == identities.POLAR:
                    x0, y0 = parent.inversetranslate(px, py)
                    x1, y1 = parent.inversetranslate(px, py+delta)
                    x2, y2 = parent.inversetranslate(px+delta, py)
                    x3, y3 = parent.inversetranslate(px+delta, py+delta)
                    
                d1 = self.left(x0, y0) - self.right(x0, y0)
                d2 = self.left(x1,y1) - self.right(x1, y1)
                d3 = self.left(x2,y2) - self.right(x2, y2)
                d4 = self.left(x3,y3) - self.right(x3, y3)

                #shapes.Rectangle(px, py, delta, delta, (0,0,255,100), batch=self.batch, radius=2)
                
                # er nul imellem?
                if max(d1, d2, d3, d4) >= 0 and min(d1, d2, d3, d4) <= 0:

                    grid.add((i,j))
                    grid.add((i-1,j))
                    grid.add((i-1,j-1))
                    grid.add((i+1,j))
                    grid.add((i+1,j+1))
        
        
        for i,j in grid:
            px = (i * delta) + box[0]
            py = (j * delta) + box[2]
            
            if step == 0:
                
                if parent == identities.XYPLOT:
                    dpx, dpy = px, py
                elif parent == identities.POLAR:
                    x, y = parent.inversetranslate(px, py)
                    dpx, dpy = parent.pixel(x,y)

                if dpx is None or dpy is None:
                    continue
                
                if not parent.inside(dpx, dpy):
                    continue

                self.dotsPosAbstract.add((px,py))

                circle = shapes.Circle(
                    dpx, 
                    dpy, 
                    color=self.color, 
                    batch=self.batch,
                    radius=self._effectiveWidth)
                self.dots.append(circle)
                self._circles_at.setdefault((px, py), []).append(circle)

            # shapes.Rectangle(px, py, delta, delta, (255,0,0,100), batch=self.batch)

            self.__getPointsInBox__([
                px,
                px+delta,
                py,
                py+delta
            ], step-1, parent)


    def __connectToClosestNeighbour__(self, parent):

        connections = dict()
        for x,y in self.dotsPosAbstract:
            
            for otherPos in [
                    (x,y+1),
                    (x,y-1),
                    (x+1,y),
                    (x-1,y),
                    (x-1,y-1),
                    (x+1,y+1)
                ]:
                if otherPos in self.dotsPosAbstract:
                    
                    if (x,y) in connections:
                        connections[(x,y)].append(otherPos)
                    else:
                        connections[(x,y)] = [otherPos]

        
        for key in connections:
            # a -> b

            a = parent.inversetranslate(*key)
            a = parent.pixel(*a)

            # a og b skal inverses translate eller noget i den stil <3
            for b in connections[key]:
                
                b = parent.inversetranslate(*b)
                b = parent.pixel(*b)

                shapes.Line(
                    *a,
                    *b,
                    batch=self.batch,
                    width=self._effectiveWidth*2,
                    color=self.color
                )


    def finalize(self, parent):
        from ..._require_3d import require_3d
        from ...core.d3.translator import translate2DTo3DObjects, getEquivalent2DPlot, has3DReference

        # Translate to 3D plot
        if parent == identities.XYZPLOT:
            require_3d()
            parent = getEquivalent2DPlot(parent)
        scale = getattr(parent, 'getVisualScale', lambda: 1.0)()
        self._effectiveWidth = max(1, int(self.width * scale))
        box = parent.windowBox
        box = [
            box[0] - self.computePadding, box[2] + self.computePadding, 
            box[1] - self.computePadding , box[3] + self.computePadding
        ]
        self.__getPointsInBox__(box, len(self.steps)-1, parent)

        # Translate to 3D plot
        if has3DReference(parent):
            require_3d()
            translate2DTo3DObjects(parent, self.batch)

        # algoritmen burde findes alle pixels hvor ligningen går op
        # for plots der ikke er standard XY skal pixelesne warpes rundt
        # der kan komme "huller" i plots hvor warpen ikke er ens med standard XY
        if parent != identities.XYPLOT:
            self.__connectToClosestNeighbour__(parent)


    def push(self, x, y):
        self.batch.push(x,y)


    def _draw_vector(self, doc: SvgDocument) -> bool:
        """Stroke one path per equation instead of a filled circle per grid hit."""
        circles_at = getattr(self, "_circles_at", None)
        if not circles_at:
            return False

        runs, isolated, cover = _vector_geometry(circles_at)
        sample = next(iter(circles_at.values()))[0]
        radius = sample.radius + cover
        # A second trace within 2.5px is the same stroke. Drop it when the
        # stroke is at least that wide. A separate branch lies farther out.
        runs = _drop_redundant_runs(runs, min(radius, 2.5))
        isolated = _drop_points_on_strokes(isolated, runs, radius)
        width = 2 * radius
        commands = _contour_path_commands(runs)
        if commands and width > 0:
            doc.add_path(
                commands,
                None,
                stroke_color=sample.color,
                stroke_width=width,
                stroke_linecap="round",
                stroke_linejoin="round",
            )
        if width > 0:
            for x, y in isolated:
                doc.add_circle(x, y, radius, sample.color, fill=True)
        return True


    def draw(self, *args, **kwargs):
        if args and isinstance(args[0], SvgDocument):
            if self._draw_vector(args[0]):
                return
            self.batch.draw(*args, **kwargs)
            return

        if (
            self.dots
            and args
            and len(self.dots) == len(self.batch.objects)
        ):
            surface = args[0]
            first = self.dots[0]
            sprite = shapes.Circle._get_sprite(first.radius, first.color, first.fill, first.width)
            if sprite is None:
                return
            h = surface.height
            r = first.radius
            paste = surface.paste
            for dot in self.dots:
                if not dot.__hidden__:
                    paste(sprite, (int(dot.x - r), int(h - dot.y - r)), mask=sprite)
            return
        self.batch.draw(*args, **kwargs)


    def legend(self, text:str, symbol=symbol.LINE, color=None):
        """
        Adds a legend
        
        Parameters
        ----------
        text : str
            The text to be displayed in the legend.
        symbol : symbols, optional
            The symbol to be used in the legend.
        color : optional
            The color to be used for the legend text. If not provided, the default color will be used.
        computePadding: int, optional
            When generating the equation some padding can be needed to include the edges properly (default is 50).
            
        Returns
        -------
        self : object
            Returns the instance of the arrow object with the updated legend.        
        """
        
        self.legendText = text
        self.legendSymbol = symbol
        if color:
            self.legendColor = to_rgba(color)
        return self
