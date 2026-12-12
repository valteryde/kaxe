
from typing import Callable, Optional, Sequence, Tuple, Union
from .point import Points2D
from ...core.styles import _apply_function2d_color
from ...core.color import to_rgba
from ...core.helper import *
from ...core.shapes import shapes
from ...core.symbol import symbol
from ...core.helper import isRealNumber
from ...core.bounds import (
    DEFAULT_DOMAIN_1D,
    DEFAULT_MARGIN,
    apply_margin,
    resolve_interval,
    sample_1d,
    sample_polar_1d,
)
from ...plot import identities
from random import randint


def _same_point(a, b, eps: float = 1e-6) -> bool:
    return abs(a[0] - b[0]) <= eps and abs(a[1] - b[1]) <= eps


def _axis_cross_x(p0, p1, axis_y: float) -> float:
    x0, y0 = p0
    x1, y1 = p1
    dy = y1 - y0
    if abs(dy) < 1e-12:
        return x1
    t = (axis_y - y0) / dy
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    return x0 + t * (x1 - x0)


def _clean_ring(points) -> list:
    cleaned = []
    for point in points:
        if not cleaned or not _same_point(point, cleaned[-1]):
            cleaned.append(point)
    if len(cleaned) >= 2 and _same_point(cleaned[0], cleaned[-1]):
        cleaned.pop()
    return cleaned


def _polygon_area(points) -> float:
    area = 0.0
    count = len(points)
    for i in range(count):
        x0, y0 = points[i]
        x1, y1 = points[(i + 1) % count]
        area += x0 * y1 - x1 * y0
    return abs(area) * 0.5


def _polygons_under_curve(segments, axis_y) -> list:
    """Simple polygons for the area between a sampled curve and ``axis_y``.

    Each segment is ``(above, current, previous)`` in sample order. The outline
    follows the curve in that order and closes along the axis. A crossing splits
    the outline at the intersection, so the path does not double back on itself.
    Doubling back leaves hairline gaps under an even-odd fill and, with sparse
    samples, triangular spikes.
    """
    axis = float(axis_y)
    polygons = []
    curve: list = []

    def finish() -> None:
        if len(curve) < 2:
            curve.clear()
            return
        start = curve[0]
        end = curve[-1]
        ring = _clean_ring([*curve, (end[0], axis), (start[0], axis)])
        curve.clear()
        if len(ring) >= 3 and _polygon_area(ring) > 1e-4:
            polygons.append(ring)

    for _above, current, previous in segments:
        current = (float(current[0]), float(current[1]))
        previous = (float(previous[0]), float(previous[1]))
        if not curve:
            curve.append(previous)
        elif not _same_point(curve[-1], previous):
            finish()
            curve.append(previous)
        if (curve[-1][1] > axis) != (current[1] > axis):
            cross = (_axis_cross_x(curve[-1], current, axis), axis)
            if not _same_point(curve[-1], cross):
                curve.append(cross)
            finish()
            curve.append(cross)
        if not curve or not _same_point(curve[-1], current):
            curve.append(current)
    finish()
    return polygons


class Function2D:
    """
    A class to represent a 2D function for plotting

    Supports classical plots, polar plots and logarithmic plot

    Parameters
    ----------
    f : callable
        The function to be plotted. It should take a single argument and return a value y.
        The function is not contained to a domain.
    color : tuple, optional
        The color of the function plot. If not provided, a random color will be used.
    width : int, optional
        The thickness of the function plot line. Default is 10.
    dotted : int, optional
        If greater than 0, the function plot line will be dotted with the specified distance between dots. Default is 0.
    dashed : int, optional
        If greater than 0, the function plot line will be dashed with the specified distance between dashes. Default is 0.
    domain : tuple, optional
        Sampling interval ``(x0, x1)`` for auto-scaled x when the plot window
        does not fix x. Default is ``(-10, 10)``.
    range : tuple, optional
        Fixed output interval ``(y0, y1)`` for the y axis when auto-scaling.
    args : tuple, optional
        Additional positional arguments to be passed to the function f.
    kwargs : dict, optional
        Additional keyword arguments to be passed to the function f.

    Methods
    -------
    __call__(x)
        Evaluates the function at a given x value.
    
    Examples
    --------
    >>> def f(x):
    ...     return 2*x
    >>> func = kaxe.Function2D(f(x))
    >>> func(2)
    4
    >>> plt.add(func)
    """

    def __init__(self, 
                 f:Callable, 
                 color:tuple=None, 
                 width:int=10,
                 dotted:int=0,
                 dashed:int=0,
                 domain:Optional[Sequence[float]]=None,
                 range:Optional[Sequence[float]]=None,
                 *args, 
                 **kwargs
                ):

        self.function = f
        self.batch = shapes.Batch()
        self.fillbatch = shapes.Batch()
        self.tangentFunctions = []
        self.fillAreasBorders = []
        self.fillAreas = []
        self.fills = []

        self.dotted = dotted
        self.dashed = dashed

        if color is None:
            self.color = None
            self._autoSeriesColor = True
        else:
            self._autoSeriesColor = False
            _apply_function2d_color(self, to_rgba(color))

        self.legendSymbol = symbol.LINE
        if self.dotted:
            self.legendSymbol = symbol.CIRCLE

        self.thickness = width

        self.otherArgs = args
        self.otherKwargs = kwargs

        self.domain = tuple(domain) if domain is not None else None
        self.range = tuple(range) if range is not None else None

        self.supports = [identities.XYPLOT, identities.POLAR, identities.LOGPLOT]


    def _call(self, x):
        return self.function(x, *self.otherArgs, **self.otherKwargs)

    def bounds(self, plot_window=None, plot=None):
        """
        Estimate data bounds for auto-scaling.

        Returns up to six values ``[x0, x1, y0, y1, z0, z1]``. Entries are
        ``None`` when that axis is fixed by the plot window or not applicable.
        """
        if plot_window is None and plot is not None:
            plot_window = getattr(plot, 'windowAxis', None)

        plot_identity = getattr(plot, 'identity', None) if plot is not None else None
        first_axis_log = getattr(plot, 'firstAxisLog', False) if plot is not None else False
        second_axis_log = getattr(plot, 'secondAxisLog', False) if plot is not None else False

        if plot_identity == identities.POLAR:
            wa = plot_window or [None, None]
            if wa[0] is not None and wa[1] is not None:
                return [wa[0], wa[1], None, None]
            r0, r1 = sample_polar_1d(self._call)
            if r0 is None:
                return [None, None, None, None]
            return [r0, r1, None, None]

        wa = list(plot_window or [None, None, None, None])
        while len(wa) < 4:
            wa.append(None)

        default_x = (0.01, 10.0) if first_axis_log else DEFAULT_DOMAIN_1D
        x0, x1 = resolve_interval(self.domain, wa[0], wa[1], default_x)
        if first_axis_log and x0 <= 0:
            x0 = 0.01

        auto_x = wa[0] is None or wa[1] is None
        auto_y = wa[2] is None or wa[3] is None

        if self.range is not None:
            y0, y1 = float(self.range[0]), float(self.range[1])
        elif auto_y:
            _, _, y0, y1 = sample_1d(self._call, x0, x1)
            if y0 is None:
                return [None, None, None, None]
            if second_axis_log:
                if y0 <= 0:
                    y0 = 0.01
                if y1 <= 0:
                    y1 = 0.01
            y0, y1 = apply_margin(y0, y1)
        else:
            y0, y1 = None, None

        if auto_x:
            x0, x1 = apply_margin(x0, x1)
            if first_axis_log and x0 <= 0:
                x0 = 0.01
        else:
            x0, x1 = None, None

        return [x0, x1, y0, y1]


    def __call__(self, x):
        return self.function(x, *self.otherArgs, **self.otherKwargs)


    def __breakLine__(self):
        self.__lastPoint__ = []
        if self.lineSegments[-1]:
            self.lineSegments.append([])


    def __setPoint__(self, x, parent, firstaxisy:Union[int, None]=None, fills:Union[list, None]=None):
        try:
            y = self.function(x, *self.otherArgs, **self.otherKwargs)
        except Exception:
            self.__breakLine__()
            return

        if not (isRealNumber(x) and isRealNumber(y) and math.isfinite(x) and math.isfinite(y)):
            self.__breakLine__()
            return

        px, py = parent.pixel(x, y)

        if px is None or py is None or not (math.isfinite(px) and math.isfinite(py)):
            self.__breakLine__()
            return

        if self.__lastPoint__ and fills is not None:
            # add fill areas under curve
            for x0, x1 in self.fillAreasBorders:
                if x0 <= x <= x1:
                    fills.append(
                        (
                            firstaxisy < py, 
                            (px, parent.clamp(y=py)[1]), 
                            (self.__lastPoint__[0], parent.clamp(y=self.__lastPoint__[1])[1])
                        )
                    )

        # Keep the real pixel, including samples outside the axes. LineSegment
        # clips the stroke to the window instead of pinning the point to a corner.
        self.lineSegments[-1].append((px, py))
        self.__lastPoint__ = [px, py]


    def finalize(self, parent):

        from ..._require_3d import require_3d
        from ...core.d3.translator import translate2DTo3DObjects, getEquivalent2DPlot, has3DReference

        self.lineSegments = [[]]
        fills = []
        self.__lastPoint__ = []

        # translate xyz
        if parent == identities.XYZPLOT:
            require_3d()
            parent = getEquivalent2DPlot(parent)


        if parent == identities.XYPLOT:
        
            origin = parent.pixel(0, 0)
            if origin[1] is None and hasattr(parent, "windowAxis"):
                # Origin may sit inside a y-break; fall back to the window floor.
                origin = parent.pixel(parent.windowAxis[0], parent.windowAxis[2])
            firstaxisy = origin[1]
            for n in range(0, parent.windowBox[2]):
                x, _ = parent.inversepixel(n,0)
                self.__setPoint__(x, parent, firstaxisy, fills)
        
        
        elif parent == identities.LOGPLOT:
            # avoid clustering

            for n in range(0, parent.windowBox[2]):
                try:
                    x, _ = parent.inversepixel(n,1)
                except Exception as e:
                    continue
                self.__setPoint__(x, parent, fills)
        

        elif parent == identities.POLAR:
        
            fidelity = 100 # burde kunne vælges som værdi
            for angle in range(0, 360*fidelity, 5):
                angle = math.radians(angle / fidelity)
                self.__setPoint__(angle, parent)

        # piece together linesegments
        scale = getattr(parent, 'getVisualScale', lambda: 1.0)()
        width = max(1, int(self.thickness * scale))
        clip_box = list(parent.windowBox)
        for segment in self.lineSegments:
            if len(segment) < 2:
                continue
            shapes.LineSegment(
                segment, 
                color=self.color, 
                width=width, 
                batch=self.batch, 
                dotted=self.dotted > 0,
                dashed=self.dashed > 0,
                dashedDist=self.dashed,
                dottedDist=self.dotted,
                clip_box=clip_box,
            )

        # add tangent
        for tf in self.tangentFunctions:
            parent.add(tf)

        if fills:
            for polygon in _polygons_under_curve(fills, firstaxisy):
                shapes.Polygon(*polygon, color=self.fillcolor, batch=self.fillbatch)


        # translate fully to xyz
        if has3DReference(parent):
            require_3d()
            translate2DTo3DObjects(parent, self.batch)
            # translate2DTo3DObjects(parent, self.fillbatch)


    def tangent(self, x, dx=10**(-5)):
        """
        Creates an tangent using central diffrence quotient

        Parameters
        ----------
        x : int|float
            x-value where tangent will be placed
        dx : int|float, optional
            Step size for CFDM
        """


        # central diff quo
        dy = self.function(x+dx/2) - self.function(x-dx/2)
        
        a = dy/dx
 
        self.tangentFunctions.append(Function2D(
            lambda x, a, x0, y0: a*(x - x0) + y0, a=a, x0=x, y0=self.function(x),
            width=self.thickness,
            color=self.color,
        ))

    
    def fill(self, x0, x1): 
        """
        Fills the area in the graph between x0 and x1

        Parameters
        ----------
        x0 : int|float
            Left first axis value to start the fill
        x1 : int|float
            Right first axis value to end the fill
        """
        
        self.fillAreasBorders.append((x0,x1))
        

    def draw(self, *args, **kwargs):
        self.fillbatch.draw(*args, **kwargs)
        self.batch.draw(*args, **kwargs)


    def push(self, *args, **kwargs):
        self.fillbatch.push(*args, **kwargs)
        self.batch.push(*args, **kwargs)
    

    def legend(self, text:str, symbol=None, color=None):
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
        
        Returns
        -------
        self : object
            Returns the instance of the arrow object with the updated legend.        
        """
        
        self.legendText = text
        if symbol:
            self.legendSymbol = symbol
        if color:
            self.legendColor = to_rgba(color)
        return self