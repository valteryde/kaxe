

from .d2.point import Points2D
from typing import Union, Callable
from inspect import signature
from ..core.symbol import symbol as symbols
from ..core.color import Colormap

# 2d
# self, x, y, color:tuple=None, size:int=None, symbol:str=symbols.CIRCLE, connect:bool=False
# 3d har ikke symbol

class Points:
    """
    Create points from separate coordinate arrays or a single sequence of points.

    For example, ``Points([(1, 2), (3, 4)])`` is equivalent to
    ``Points([1, 3], [2, 4])``. Use triples for 3D points.

    Parameters
    ----------
    x : array-like
        X coordinates, or a non-empty sequence of ``(x, y)`` pairs or
        ``(x, y, z)`` triples when passing a single argument.
    y : array-like, optional
        Y coordinates when passing separate coordinate arrays.
    z : array-like, optional
        Z coordinates when passing separate arrays for 3D points.
    **kwargs
        Additional arguments passed to Points2D or Points3D.
        ``show_points``, ``dashed``, and ``dotted`` are supported by Points2D only
        (``dashed``/``dotted`` require ``connect=True``).

    Returns
    -------
    Object : Points2D|Points3D
        Correct points class based on the parameters
    
    See also
    --------
    kaxe.Points2D
    kaxe.Points3D
    """

    def __new__(self, x, y=None, z=None, **kwargs) -> Union[Points2D, "Points3D"]:
        if y is None:
            if z is not None:
                raise TypeError("Provide y with z, or pass (x, y, z) triples")
            message = "Expected a non-empty sequence of (x, y) pairs or (x, y, z) triples"
            try:
                rows = [tuple(point) for point in x]
            except TypeError as exc:
                raise ValueError(message) from exc

            # Check every row before zip can truncate mixed pairs and triples.
            widths = {len(row) for row in rows}
            if widths == {2}:
                x, y = zip(*rows)
            elif widths == {3}:
                x, y, z = zip(*rows)
            else:
                raise ValueError(message)

        if z:
            from .._require_3d import require_3d
            require_3d()
            from .d3.point import Points3D
            return Points3D(x, y, z, **kwargs)
        return Points2D(x, y, **kwargs)
