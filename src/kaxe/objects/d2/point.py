import math
from ...core.styles import *
from ...core.color import to_rgba
from ...core.shapes import shapes
from ...core.symbol import makeSymbolShapes
from ...core.symbol import symbol as symbols
from ...core.helper import *
from ...plot import identities

class Points2D:
    """
    Create points on 2D plane
        
    Parameters
    ----------
    x : list or array-like
        The x-coordinates of the points.
    y : list or array-like
        The y-coordinates of the points.
    color : tuple, optional
        The color of the points in RGB format. If None, a random color is assigned.
    size : int, optional
        The size of the points. Default is None.
    symbol : str, optional
        The symbol used to represent the points. Default is None.
    connect : bool, optional
        If True, the points will be connected by lines. Default is False.
    lollipop : bool, optional
        If True, the points will be represented as lollipops. Default is False.
    show_points : bool, optional
        If False, point markers are not drawn. With ``connect=True``, only the
        connector polyline is drawn. Default is True.
    dashed : int, optional
        If greater than 0, connected lines are dashed. Each dash and each gap
        is this many pixels along the clipped path, and a corner that falls
        inside a dash is kept. Default is 0.
    dotted : int, optional
        If greater than 0, connected lines are drawn as dots placed this many
        pixels apart along the clipped path. Default is 0.
    """

    def __init__(self, x, y, color:tuple=None, size:int=None, symbol:str=None, connect:bool=False, lollipop=False, show_points:bool=True, dashed:int=0, dotted:int=0):        
        self.batch = shapes.Batch()
        self.points = []
        self.lines = []
        
        # clean lists
        cx, cy = [], []
        for i in range(len(x)):

            if isRealNumber(x[i]) and isRealNumber(y[i]):
                cx.append(x[i])
                cy.append(y[i])

        x, y = list(zip(*sorted(zip(cx, cy), key=lambda x: x[0])))

        self.x = x
        self.y = y
    
        # color
        if color is None:
            self.color = None
            self._autoSeriesColor = True
        else:
            self._autoSeriesColor = False
            self.color = to_rgba(color)

        self.size = size
        self.symbol = symbol
        self.legendSymbol = self.symbol
        if not symbol:
            self.legendSymbol = symbols.CIRCLE
        self.lollipop = lollipop
        if not symbol and self.lollipop:
            self.legendSymbol = symbols.LOLLIPOP

        self.legendColor = self.color
        self.connect = connect
        self.show_points = show_points
        self.dashed = dashed
        self.dotted = dotted
        if not show_points and connect and not symbol:
            self.legendSymbol = symbols.LINE
        
        if len(self.x) > 0:
            self.farLeft = min(self.x)
            self.farRight = max(self.x)
            self.farTop = max(self.y)
            self.farBottom = min(self.y)

        self.supports = [identities.XYPLOT, identities.POLAR, identities.LOGPLOT]

    
    def _pixel_runs(self, parent):
        """Pixel polylines, including samples outside the axes. None breaks a run."""
        runs = []
        run = []
        prev = None
        crosses_x = getattr(parent, "axis_crosses_break", None)
        for x_val, y_val in zip(self.x, self.y):
            if prev is not None and callable(crosses_x):
                if parent.axis_crosses_break("x", prev[0], x_val) or parent.axis_crosses_break(
                    "y", prev[1], y_val
                ):
                    if len(run) >= 2:
                        runs.append(run)
                    run = []
            px, py = parent.pixel(x_val, y_val)
            if px is None or py is None or not (math.isfinite(px) and math.isfinite(py)):
                if len(run) >= 2:
                    runs.append(run)
                run = []
                prev = (x_val, y_val)
                continue
            run.append((px, py))
            prev = (x_val, y_val)
        if len(run) >= 2:
            runs.append(run)
        return runs


    def finalize(self, parent):
        
        # set style 
        if self.size is None: self.size = round(parent.getAttr('fontSize') / 3)
        scale = parent.getVisualScale()
        size = max(1, round(self.size * scale))
        line_width = max(1, int(size * 0.5))

        if self.connect:
            clip_box = list(parent.windowBox)
            for run in self._pixel_runs(parent):
                shapes.LineSegment(
                    run,
                    color=self.color,
                    width=line_width,
                    batch=self.batch,
                    dotted=self.dotted > 0,
                    dashed=self.dashed > 0,
                    dashedDist=self.dashed,
                    dottedDist=self.dotted,
                    clip_box=clip_box,
                )

        default_radius = line_width / 2 if self.connect else size / 2
        for x_val, y_val in zip(self.x, self.y):
            x, y = parent.pixel(x_val, y_val)
            if x is None or y is None or not parent.inside(x, y):
                continue

            if self.show_points:
                if self.symbol:
                    symbol = makeSymbolShapes(self.symbol, size, self.color, batch=self.batch)
                    symbol.x = x
                    symbol.y = y
                    if hasattr(symbol, 'centerAlign'): symbol.centerAlign()
                    self.points.append(symbol)
                else:
                    shapes.Circle(x, y, default_radius, self.color, batch=self.batch)

            if self.lollipop:
                _, y0 = parent.pixel(x, min(max(0, parent.windowAxis[2]), parent.windowAxis[3]))
                line = shapes.Line(x, y, x, y0, color=self.color, width=line_width, batch=self.batch, center=True)
                self.lines.append(line)
        
    
    def draw(self, *args, **kwargs):
        self.batch.draw(*args, **kwargs)

    def push(self, x, y):
        self.batch.push(x, y)


    def legend(self, text:str, symbol=None, color=None):
        """
        Adds a legend
        
        Parameters
        ----------
        text : str
            The text to be displayed in the legend.
        symbol : symbols, optional
            The symbol to be used in the legend. If not provided, the symbol used to display the points will be used.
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
