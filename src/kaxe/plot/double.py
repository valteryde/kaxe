

# special cases of base plot
from .standard import Plot, XYPLOT
from ..core.axis import Axis
from typing import Union

class MiddleManPlot(Plot):
    """Proxy plot that finalizes objects against a transformed data space.

    Used by :class:`DoubleAxisPlot` so objects added with ``add1``/``add2``
    see the same plot API while their y coordinates are mapped to the axis
    they belong to.
    """

    def __init__(self, parent:Plot, y_:callable, iy_:callable, yScale:float=None, axis:int=1):
        self.parent = parent
        self.y_ = y_
        self.iy_ = iy_
        self._axisIndex = axis
        self._ySlope = (y_(1) - y_(0)) if yScale is None else yScale
        self._yOffset = y_(0)

        windowAxis = parent.windowAxis
        if windowAxis is not None and len(windowAxis) >= 4 and windowAxis[2] is not None and windowAxis[3] is not None:
            self._windowAxis = [
                windowAxis[0],
                windowAxis[1],
                self.iy_(windowAxis[2]),
                self.iy_(windowAxis[3]),
            ]
        else:
            self._windowAxis = windowAxis

        # Bind shared/live state directly to the parent plot instead of copying
        # its dict, so padding/window updates stay visible through the proxy.
        self.getAttr = parent.getAttr
        self.setAttr = parent.setAttr
        self.setAttrMap = parent.setAttrMap
        self.getVisualScale = parent.getVisualScale
        self.addDrawingFunction = parent.addDrawingFunction
        self.include = parent.include
        self.includeElement = parent.includeElement
        self.addPaddingCondition = parent.addPaddingCondition
        self.axis_crosses_break = parent.axis_crosses_break
        self.nextSeriesColor = parent.nextSeriesColor
        self.resetSeriesColors = parent.resetSeriesColors
        self._assignSeriesColor = parent._assignSeriesColor

        # Coordinate transforms for this axis.
        self.pixel = lambda x,y: self.parent.pixel(x,self.y_(y))
        self.translate = lambda x,y: self.parent.translate(x,self.y_(y))
        self.inside = lambda x,y: self.parent.inside(x,y)
        self.clamp = lambda x,y: self.parent.clamp(x,y)
        self.scaled = lambda x,y: (self.parent.scale[0]*x, self.parent.scale[1]*self._ySlope*y)
        self.pointOnWindowBorderFromLine = lambda pos, n: self.parent.pointOnWindowBorderFromLine(
            (pos[0], self.y_(pos[1])),
            (n[0], self._ySlope*n[1]),
        )

    def __getattr__(self, name):
        parent = self.__dict__.get('parent')
        if parent is None:
            raise AttributeError(name)
        if name == 'scale':
            parentScale = parent.scale
            return [parentScale[0], parentScale[1] * self._ySlope]
        if name == 'offset':
            parentOffset = parent.offset
            parentScale = parent.scale
            return [
                parentOffset[0],
                parentOffset[1] - self._yOffset * parentScale[1],
            ]
        if name == 'windowAxis':
            return self._windowAxis
        return getattr(parent, name)

    def add(self, obj):
        setattr(obj, '_DoubleAxisPlot__usedAxis', self._axisIndex)
        return self.parent.add(obj)

    def inversepixel(self, x, y):
        x, y = self.parent.inversepixel(x,y)
        return x, self.iy_(y)
    
    def inversetranslate(self, x, y):
        x, y = self.parent.inversetranslate(x,y)
        return x, self.iy_(y)


class DoubleAxisPlot(Plot):
    """
    A plotting window with two y-axis placed on each end of axis

    Attributes
    ----------
    firstAxis : Kaxe.Axis
        The first axis of the plot.
    secondAxis : Kaxe.Axis
        The second axis of the plot.
    thirdAxis : Kaxe.Axis
        The right-hand second y-axis of the plot.

    Parameters
    ----------
    window: list|tuple|None
        [x0, x1, ya0, ya1, yb0, yb1],
        A list or tuple defining the window for the plot
        The first two values are the x-axis window, the next two are the first y-axis window, and the last two are the second y-axis window.

    """

    def __init__(self, window:Union[list, tuple, None]=None):
        if window is None:
            window = [None] * 6
        else:
            window = list(window)
            while len(window) < 6:
                window.append(None)
        super().__init__(window)
        
        self.thirdAxis = Axis((0,1), (1,0), 'yNumbers')
        self.thirdTitle = None
        self.offset.append(0)

    def __calculateWindowBorders__(self):
        """Resolve automatic bounds separately for each y-axis."""
        self._reverse_axis_padding()
        wa = self.windowAxis
        if wa is None:
            wa = [None, None, None, None]
            self.windowAxis = wa
        while len(wa) < 6:
            wa.append(None)

        if any(v is None for v in wa):
            xs, ys_left, ys_right = [], [], []
            for obj in self.objects:
                side = 2 if getattr(obj, '_DoubleAxisPlot__usedAxis', 1) == 2 else 1
                bounds_fn = getattr(obj, 'bounds', None)
                if callable(bounds_fn):
                    if side == 2:
                        bounds_window = [wa[0], wa[1], wa[4], wa[5]]
                    else:
                        bounds_window = [wa[0], wa[1], wa[2], wa[3]]
                    bounds = bounds_fn(plot_window=bounds_window, plot=self)
                    if bounds:
                        if bounds[0] is not None:
                            xs.append(bounds[0])
                        if len(bounds) > 1 and bounds[1] is not None:
                            xs.append(bounds[1])
                        y_values = ys_right if side == 2 else ys_left
                        if len(bounds) > 2 and bounds[2] is not None:
                            y_values.append(bounds[2])
                        if len(bounds) > 3 and bounds[3] is not None:
                            y_values.append(bounds[3])
                    continue

                try:
                    xs.append(obj.farLeft)
                    xs.append(obj.farRight)
                    y_values = ys_right if side == 2 else ys_left
                    y_values.append(obj.farTop)
                    y_values.append(obj.farBottom)
                except AttributeError:
                    continue

            if wa[0] is None:
                wa[0] = min(xs) if xs else -10
            if wa[1] is None:
                wa[1] = max(xs) if xs else 10
            if wa[2] is None:
                wa[2] = min(ys_left) if ys_left else -10
            if wa[3] is None:
                wa[3] = max(ys_left) if ys_left else 10
            if wa[4] is None:
                wa[4] = min(ys_right) if ys_right else -10
            if wa[5] is None:
                wa[5] = max(ys_right) if ys_right else 10

        if wa[0] == wa[1]:
            wa[0] -= 1
            wa[1] += 1
        if wa[2] == wa[3]:
            wa[2] -= 1
            wa[3] += 1
        if wa[4] == wa[5]:
            wa[4] -= 1
            wa[5] += 1

        self._apply_axis_padding()

    def breakx(self, lo, hi, *, mark="slash", widths=None, gap=None):
        raise NotImplementedError("breakx is not supported on double-axis plots")

    def breaky(self, lo, hi, *, mark="slash", widths=None, gap=None):
        raise NotImplementedError("breaky is not supported on double-axis plots")

    def __prepare__(self):
        # finish making plot
        # fit "plot" into window

        xLength = self.windowAxis[1] - self.windowAxis[0]
        yaLength = self.windowAxis[3] - self.windowAxis[2]
        ybLength = self.windowAxis[5] - self.windowAxis[4]
        self.scale = [self.width/xLength,self.height/yaLength, self.height/ybLength]

        # position axis
        self.firstAxis.addStartAndEnd(self.windowAxis[0], self.windowAxis[1])
        self.secondAxis.addStartAndEnd(self.windowAxis[2], self.windowAxis[3])
        self.thirdAxis.addStartAndEnd(self.windowAxis[4], self.windowAxis[5])
        self.offset[0] += self.windowAxis[0] * self.scale[0]
        self.offset[1] += self.windowAxis[2] * self.scale[1]
        self.offset[2] += self.windowAxis[4] * self.scale[2]

        self.firstAxis.setPos(self.pixel(self.windowAxis[0],self.windowAxis[2]), self.pixel(self.windowAxis[1],self.windowAxis[2]))
        self.firstAxis.finalize(self)

        self.secondAxis.setPos(self.pixel(self.windowAxis[0],self.windowAxis[2]), self.pixel(self.windowAxis[0],self.windowAxis[3]))
        self.secondAxis.finalize(self)

        self.thirdAxis.setPos(self.pixel(self.windowAxis[1],self.windowAxis[2]), self.pixel(self.windowAxis[1],self.windowAxis[3]))
        self.thirdAxis.finalize(self)

        self.firstAxis.autoAddMarkers(self)
        self.secondAxis.autoAddMarkers(self)
        self.thirdAxis.autoAddMarkers(self)

        self.firstAxis.checkCrossOvers(self,self.secondAxis)
        self.secondAxis.checkCrossOvers(self, self.firstAxis)
        self.thirdAxis.checkCrossOvers(self, self.firstAxis)

        if self.firstTitle: self.firstAxis.addTitle(self.firstTitle, self)
        if self.secondTitle: self.secondAxis.addTitle(self.secondTitle, self)
        if self.thirdTitle: self.thirdAxis.addTitle(self.thirdTitle, self)

        secondLength = self.windowAxis[3] - self.windowAxis[2]
        thirdLength = self.windowAxis[5] - self.windowAxis[4]
        secondMin = self.windowAxis[2]
        thirdMin = self.windowAxis[4]
        ratio = secondLength / thirdLength

        # Map values on the right axis into left-axis data coordinates so both
        # scales share the same pixel positions (thirdMin -> secondMin and
        # thirdMax -> secondMax).
        y_ = lambda y: secondMin + (y - thirdMin) * ratio
        iy_ = lambda y: thirdMin + (y - secondMin) / ratio
        self.secondAxisPlot = MiddleManPlot(self, lambda y: y, lambda y: y, yScale=1.0, axis=1)
        self.thirdAxisPlot = MiddleManPlot(self, y_, iy_, yScale=ratio, axis=2)


    def __callFinalizeObject__(self, obj):
        self._assignSeriesColor(obj)
        usedAxis = getattr(obj, '_DoubleAxisPlot__usedAxis', 1)
        if usedAxis == 2:
            return obj.finalize(self.thirdAxisPlot)

        elif usedAxis == 1:
            return obj.finalize(self.secondAxisPlot)

        else:
            return obj.finalize(self)


    def add1(self, obj):
        """
        Adds to the first Axis

        Parameters
        ----------
        object : Object
            The object to add to the left axis

        Returns
        -------
        Object
            The added object

        """

        obj.__usedAxis = 1
        return self.add(obj)


    def add2(self, obj):
        """
        Adds to the second Axis

        Parameters
        ----------
        object : Object
            The object to add to the right axis

        Returns
        -------
        Object
            The added object

        """

        obj.__usedAxis = 2
        return self.add(obj)


    def title(self, first=None, second=None, third=None):
        """
        Adds title to the plot.
        
        Parameters
        ----------
        first : str, optional
            Title for the first axis.
        second : str, optional
            Title for the second axis.
        third : str, optional
            Title for the second second axis. Called the third axis

        Returns
        -------
        Kaxe.Plot
            The active plotting window
        
        """

        self.firstTitle = first
        self.secondTitle = second
        self.thirdTitle = third
        return self
