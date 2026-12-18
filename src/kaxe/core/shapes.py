
# https://github.com/treeform/pixie-python
# https://pypi.org/project/drawsvg/

from random import randint
import math
from PIL import Image, ImageDraw
from .styles import *
from .helper import *
from .color import to_rgba
from .line import blendAlphaMask, drawLineOnPillowImage
from .stroke import clip_polyline_to_rect, dotted_centers, draw_polyline, split_dashes
from .svg import SvgDocument
import os
import numpy as np
import logging
from typing import Union

# ENGINE
class engine:
    PILLOW = 'PILLOW'

# SET ENGINE
currentEngine = engine.PILLOW #spaghetti
def setEngine(engine):
    global currentEngine
    currentEngine = engine

def getEngine():
    return currentEngine


# HELPER
def blitImageToSurface(surface:Image, image:Image, pos:Union[tuple, list]):
    return surface.paste(image, (int(pos[0]), int(pos[1])), image)


def blit_image_clipped(surface, image, dest_left, dest_top, clip_ltrb):
    """Paste ``image`` at (dest_left, dest_top), clipped to clip_ltrb [l,t,r,b]."""
    from .helper import intersect_bbox_with_box

    dest_bbox = (int(dest_left), int(dest_top), image.width, image.height)
    intersection = intersect_bbox_with_box(dest_bbox, clip_ltrb)
    if intersection is None:
        return

    ix, iy, iw, ih = intersection
    src_x = ix - int(dest_left)
    src_y = iy - int(dest_top)
    cropped = image.crop((src_x, src_y, src_x + iw, src_y + ih))
    blitImageToSurface(surface, cropped, (ix, iy))


def newImage(width, height, color):
    img = Image.new('RGBA', (int(width), int(height)), color=color)
    return img


def flipHorizontal(surface, *flips):
    # flips y's according to surface height
    flips = list(flips)
    for i in range(len(flips)):
        flips[i] = surface.height - flips[i]
    return flips


def findMinMax(*pairs):
    #also makes int 
    l = []
    for pair in pairs:
        l.append((int(min(*pair)), int(max(*pair))))
    return l


def prepColor(color):
    return to_rgba(color)



# BATCH
class Batch:
    def __init__(self):
        self.objects = []
        self.engine = getEngine()

    def add(self, o):
        self.objects.append(o)

    def push(self, x,y):
        for i in self.objects: i.push(x,y)

    def draw(self, *args, **kwargs):
        for i in self.objects: i.draw(*args, **kwargs)


# BASESHAPE
class Shape:
    def __init__(self):
        self.engine = getEngine()
        self.__hidden__ = False


    def draw(self, *args, **kwargs):
        if self.__hidden__:
            return
        if args and isinstance(args[0], SvgDocument):
            self.drawSvg(args[0])
            return
        try:
            if self.engine == engine.PILLOW:
                self.drawPillow(*args, **kwargs)
        except ZeroDivisionError:
            logging.critical('No man')

    def drawSvg(self, doc: SvgDocument):
        pass

    
    def hide(self):
        self.__hidden__ = True

    def show(self):
        self.__hidden__ = False


    def push(self, x, y):
        self.x += x
        self.y += y


# SHAPES
# Man kan også bare tegne direkte på istedet for at paste?
class Rectangle(Shape):
    
    def __init__(self, x, y, width, height, color:tuple=BLACK, batch:Batch=None, outlineWidth=0, outlineColor:tuple=BLACK, *args, **kwargs):
        self.x = int(x)
        self.y = int(y)
        self.width = int(width)
        self.height = int(height)
        self.color = prepColor(color)
        self.batch = batch
        super().__init__()
        if batch: batch.add(self)

        self.outlineWidth = outlineWidth
        self.outlineColor = prepColor(outlineColor)


    def centerAlign(self):
        self.x -= self.width/2
        self.y -= self.height/2


    def drawPillow(self, surface:Image):
        [y] = flipHorizontal(surface, self.y)
        if self.outlineWidth:
            img = newImage(self.width, self.height, self.outlineColor)
            if 2*self.outlineWidth < self.width and 2*self.outlineWidth < self.height:
                innerimg = newImage(self.width-self.outlineWidth*2, self.height-self.outlineWidth*2, self.color)
                blitImageToSurface(img, innerimg, (self.outlineWidth, self.outlineWidth))
        else:
            img = newImage(self.width, self.height, self.color)
        blitImageToSurface(surface, img, (self.x, y - self.height))

    
    def getBoundingBox(self):
        return [self.width, self.height]

    def drawSvg(self, doc: SvgDocument):
        doc.add_rect(
            self.x,
            self.y,
            self.width,
            self.height,
            self.color,
            outline_width=self.outlineWidth,
            outline_color=self.outlineColor,
        )


class Line(Shape):
    
    def __init__(self, x0, y0, x1, y1, color:tuple=BLACK, width=1, batch:Batch=None, center:bool=False, *args, **kwargs):
        self.x0 = x0
        self.x1 = x1
        self.y0 = y0
        self.y1 = y1
        self.thickness = width
        self.color = to_rgba(color)
        self.batch = batch
        self.width = int(self.x1)
        self.height = int(max(self.y0, self.y1) - min(self.y0, self.y1))
        self.centerAlign = center
        super().__init__()
        if batch: batch.add(self)

    def setEndpoints(self, x0, y0, x1, y1):
        self.x0 = x0
        self.y0 = y0
        self.x1 = x1
        self.y1 = y1
        self.width = int(self.x1)
        self.height = int(max(self.y0, self.y1) - min(self.y0, self.y1))

    # overwrites push
    def push(self, x, y):
        self.x0 += x
        self.x1 += x
        self.y0 += y
        self.y1 += y


    def drawPillowSimple(self, surface:Image):
        # does not support alpha channel

        [y0, y1] = flipHorizontal(surface, self.y0, self.y1)

        draw = ImageDraw.Draw(surface)

        if self.thickness > 0:
            draw.line((self.x0, y0, self.x1, y1), fill=self.color, width=self.thickness)


    def drawPillowNew(self, surface:Image):

        [y0, y1] = flipHorizontal(surface, self.y0, self.y1)

        # Make an overlay image the same size as the specified image, initialized to
        # a fully transparent (0% opaque) version of the line color, then draw a
        # semi-transparent line on it.
        overlay = Image.new('RGBA', surface.size, (0,0,0,0))
        draw = ImageDraw.Draw(overlay)  # Create a context for drawing things on it.
        draw.line((self.x0, y0, self.x1, y1), fill=self.color, width=self.thickness)
        # Alpha composite the overlay image onto the original.
        surface.alpha_composite(overlay)

    def drawFromNumpyArray(self, surface:Image):

        if self.thickness == 0:
            return

        h = surface.height
        drawLineOnPillowImage(
            surface,
            self.x0,
            h - self.y0,
            self.x1,
            h - self.y1,
            self.color,
            self.thickness
        )



    def drawPillow(self, surface:Image):
        # return self.drawPillowAlpha(surface)
        return self.drawFromNumpyArray(surface)
        return self.drawPillowNew(surface)
        return self.drawPillowSimple(surface)

    def drawSvg(self, doc: SvgDocument):
        doc.add_line(self.x0, self.y0, self.x1, self.y1, self.color, self.thickness)


_CIRCLE_SPRITE_CACHE = {}
_MAX_CIRCLE_SPRITE_CACHE = 512


class Circle(Shape):

    def __init__(self, x:int, y:int, radius:int=5, color:tuple=BLACK, batch:Batch=None, cornerAlign:bool=False, fill:bool=True, width:int=5):
        self.x = x
        self.y = y
        self.radius = radius
        self.color = to_rgba(color)
        self.cornerAlign = cornerAlign
        self.fill = fill
        self.width = width
        super().__init__()
        if batch: batch.add(self)


    def centerAlign(self):
        self.cornerAlign = False

    @staticmethod
    def _get_sprite(radius, color: tuple, fill: bool, width: int):
        """Return a cached RGBA circle sprite for the given geometry and style."""
        doubleradius = int(2 * radius)
        if doubleradius <= 0:
            return None
        key = (doubleradius, radius, color, fill, width if not fill else 0)
        sprite = _CIRCLE_SPRITE_CACHE.get(key)
        if sprite is not None:
            return sprite

        sprite = Image.new("RGBA", (doubleradius, doubleradius), (0, 0, 0, 0))
        draw = ImageDraw.Draw(sprite)
        # PIL treats the bbox as inclusive on both ends; shrink by half a pixel so
        # the rendered circle is symmetric and not clipped at the bottom edge.
        pos = (-0.5, -0.5, 2 * radius - 0.5, 2 * radius - 0.5)
        if fill:
            draw.ellipse(pos, fill=color)
        else:
            draw.ellipse(pos, outline=color, width=width)

        if len(_CIRCLE_SPRITE_CACHE) >= _MAX_CIRCLE_SPRITE_CACHE:
            _CIRCLE_SPRITE_CACHE.pop(next(iter(_CIRCLE_SPRITE_CACHE)))
        _CIRCLE_SPRITE_CACHE[key] = sprite
        return sprite

    def drawPillow(self, surface):
        sprite = self._get_sprite(self.radius, self.color, self.fill, self.width)
        if sprite is None:
            return

        y = surface.height - self.y
        if not self.cornerAlign:
            x = self.x - self.radius
            y -= self.radius
        else:
            x = self.x
            y -= 2 * self.radius

        # Paste the circle onto the main image using itself as the mask
        surface.paste(sprite, (int(x), int(y)), mask=sprite)



    def getBoundingBox(self): # returns 
        return [self.radius*2, self.radius*2]

    def drawSvg(self, doc: SvgDocument):
        cx, cy = self.x, self.y
        if self.cornerAlign:
            cx = self.x + self.radius
            cy = self.y - self.radius
        doc.add_circle(
            cx,
            cy,
            self.radius,
            self.color,
            fill=self.fill,
            stroke_width=self.width,
        )


class ImageShape(Shape):
    def __init__(self, file:Union[str, Image.Image], x:int, y:int, batch:Batch=None):
        self.file = file
        self.x = x
        self.y = y
        if batch: batch.add(self)
        super().__init__()

        if type(file) is str:
            pass#self.img = pg.shapes

        elif type(file) is Image.Image:
            self.img = self.file

        else: #file is something else?
            pass
    

    def centerAlign(self): #rimlig sikker på det her kun virker for pillow
        self.y -= self.img.height/2
        self.x -= self.img.width/2

    
    def getBoundingBox(self):
        return [self.img.width, self.img.height]


    def drawPillow(self, surface):
        return blitImageToSurface(surface, self.img, (self.x, flipHorizontal(surface, self.y)[0] - self.img.height))

    def drawSvg(self, doc: SvgDocument):
        doc.add_image(self.img, self.x, self.y)


class ImageArrayShape(Shape):
    def __init__(self, imarr:np.ndarray, x:int, y:int, batch:Batch=None, width=None, height=None):
        self.file = imarr
        self.x = x
        self.y = y
        if batch: batch.add(self)
        super().__init__()
        self.img = Image.fromarray(imarr)
        # Display size can be larger than the bitmap. PDF then scales the
        # sample grid instead of storing one pixel per screen pixel.
        self.display_width = self.img.width if width is None else width
        self.display_height = self.img.height if height is None else height


    def centerAlign(self): #rimlig sikker på det her kun virker for pillow
        self.y -= self.display_height/2
        self.x -= self.display_width/2

    
    def getBoundingBox(self):
        return [self.display_width, self.display_height]


    def drawPillow(self, surface):
        img = self.img
        width = max(int(round(self.display_width)), 1)
        height = max(int(round(self.display_height)), 1)
        if img.size != (width, height):
            img = img.resize((width, height), Image.NEAREST)
        return blitImageToSurface(surface, img, (self.x, flipHorizontal(surface, self.y)[0] - height))

    def drawSvg(self, doc: SvgDocument):
        doc.add_image(
            self.img,
            self.x,
            self.y,
            width=self.display_width,
            height=self.display_height,
        )


class Triangle(Shape):

    def __init__(self, p1, p2, p3, color:tuple=BLACK, batch:Batch=None, *args, **kwargs):
        self.p1 = p1
        self.p2 = p2
        self.p3 = p3
        self.color = to_rgba(color)
        self.batch = batch
        super().__init__()
        if batch: batch.add(self)

        p1, p2, p3 = map(lambda p: (int(p[0]), int(p[1])), [self.p1, self.p2, self.p3])
        
        maxcorner = (max(p1[0], p2[0], p3[0]), max(p1[1], p2[1], p3[1]))
        mincorner = (min(p1[0], p2[0], p3[0]), min(p1[1], p2[1], p3[1]))
        
        self.x = mincorner[0]
        self.y = mincorner[1]
        self.width = maxcorner[0] - mincorner[0]
        self.height = maxcorner[1] - mincorner[1]

        self.img = Image.new('RGBA', size=(maxcorner[0]-mincorner[0], maxcorner[1]-mincorner[1]), color=(0,0,0,0))
        imgdraw = ImageDraw.ImageDraw(self.img)
        
        p1, p2, p3 = map(lambda p: (p[0]-mincorner[0], p[1]-mincorner[1]), [self.p1, self.p2, self.p3])

        imgdraw.polygon([p1, p2, p3], fill = self.color)

    
    def drawPillow(self, surface:Image):
        [y] = flipHorizontal(surface, self.y)
        img = self.img.transpose(Image.FLIP_TOP_BOTTOM)
        blitImageToSurface(surface, img, (self.x, y - self.height))

    
    def getBoundingBox(self):
        return [self.width, self.height]

    def drawSvg(self, doc: SvgDocument):
        doc.add_polygon([self.p1, self.p2, self.p3], self.color)


    def push(self, x, y):
        self.x += x
        self.y += y
        self.p1 = (self.p1[0]+x, self.p1[1]+y)
        self.p2 = (self.p2[0]+x, self.p2[1]+y)
        self.p3 = (self.p3[0]+x, self.p3[1]+y)



class Polygon(Shape):

    def __init__(self, *points, color:tuple=BLACK, batch:Batch=None):
        self.color = to_rgba(color)
        self.batch = batch
        super().__init__()
        if batch: batch.add(self)

        # Raster uses integer pixels. Vector export keeps the original
        # coordinates so a PDF fill meets the stroke instead of stepping
        # off it by a pixel and opening a crack.
        vector_points = [(float(p[0]), float(p[1])) for p in points]
        points = [(int(p[0]), int(p[1])) for p in vector_points]

        xs = [p[0] for p in points]
        ys = [p[1] for p in points]

        maxcorner = (max(*xs), max(*ys))
        mincorner = (min(*xs), min(*ys))
        
        self.x = mincorner[0]
        self.y = mincorner[1]
        self.width = maxcorner[0] - mincorner[0]
        self.height = maxcorner[1] - mincorner[1]

        self.img = Image.new('RGBA', size=(maxcorner[0]-mincorner[0], maxcorner[1]-mincorner[1]), color=(0,0,0,0))
        imgdraw = ImageDraw.ImageDraw(self.img)
        
        self.points = list(map(lambda p: (p[0]-mincorner[0], p[1]-mincorner[1]), points))
        self._vector_points = [(px - self.x, py - self.y) for px, py in vector_points]

        imgdraw.polygon(self.points, fill = self.color)

    
    def drawPillow(self, surface:Image):
        [y] = flipHorizontal(surface, self.y)
        img = self.img.transpose(Image.FLIP_TOP_BOTTOM)
        blitImageToSurface(surface, img, (self.x, y - self.height))

    
    def getBoundingBox(self):
        return [self.width, self.height]

    def drawSvg(self, doc: SvgDocument):
        absolute = [(px + self.x, py + self.y) for px, py in self._vector_points]
        doc.add_polygon(absolute, self.color)



class LineSegment(Shape):
    
    def __init__(self, points, color:tuple=BLACK, width=1, batch:Batch=None, center:bool=False, dotted=False, dottedDist=30, dashed=False, dashedDist=30, *args, clip_box=None, **kwargs):
        self.points = list(points)
        self.x = [x for x,y in self.points]
        self.y = [y for x,y in self.points]
        self.dotted = dotted
        self.dottedDist = dottedDist
        self.dashed = dashed
        self.dashedDist = dashedDist
        self.thickness = width
        self.color = to_rgba(color)
        self.batch = batch
        self.centerAlign = center
        self.offset = [0,0]
        # Same coordinate space as ``points`` (y-up). ``push`` shifts it via offset.
        self.clip_box = None if clip_box is None else [float(v) for v in clip_box]
        super().__init__()
        if batch: batch.add(self)


    # overwrites push
    def push(self, x, y):
        self.offset[0] += x
        self.offset[1] += y


    def _placed_points(self):
        ox, oy = self.offset
        return [(x + ox, y + oy) for x, y in self.points]


    def _placed_clip_box(self):
        if self.clip_box is None:
            return None
        ox, oy = self.offset
        left, bottom, right, top = self.clip_box
        return (left + ox, bottom + oy, right + ox, top + oy)


    def drawPillow(self, surface:Image):
        if self.thickness <= 0 or len(self.points) < 2:
            return

        h = surface.height
        placed = self._placed_points()
        # Pillow is y-down. windowBox is y-up [left, bottom, right, top].
        image_points = [(x, h - y) for x, y in placed]
        clip = self._placed_clip_box()
        image_clip = None
        if clip is not None:
            left, bottom, right, top = clip
            image_clip = (left, h - top, right, h - bottom)

        draw_polyline(
            surface,
            image_points,
            self.color,
            self.thickness,
            image_clip,
            dashed=self.dashed,
            dashed_dist=self.dashedDist,
            dotted=self.dotted,
            dotted_dist=self.dottedDist,
        )

    def drawSvg(self, doc: SvgDocument):
        if self.thickness <= 0 or len(self.points) < 2:
            return
        placed = self._placed_points()
        clip = self._placed_clip_box()
        subpaths = clip_polyline_to_rect(placed, clip)
        clip_arg = None if clip is None else list(clip)
        if self.dotted:
            for sub in subpaths:
                for cx, cy in dotted_centers(sub, self.dottedDist):
                    doc.add_circle(cx, cy, self.thickness, self.color, fill=True, clip_box=clip_arg)
            return
        pieces = []
        if self.dashed:
            for sub in subpaths:
                pieces.extend(split_dashes(sub, self.dashedDist))
        else:
            pieces = subpaths
        for piece in pieces:
            doc.add_polyline(
                piece,
                self.color,
                self.thickness,
                clip_box=clip_arg,
            )


class Arc(Shape):
    
    def __init__(self, phaseshift:int, angle:int, center:tuple, radius:int, color:tuple=BLACK, batch:Batch=None, *args, **kwargs):
        """
        phaseshift and angle is in degrees
        """

        self.phaseshift = phaseshift
        self.angle = angle
        self.radius = int(radius)
        self.center = [center[0], center[1]]
        
        self.color = to_rgba(color)
        self.batch = batch
        
        super().__init__()
        if batch: batch.add(self)


    # overwrites push
    def push(self, x, y):
        self.center[0] += x
        self.center[1] += y


    def drawPillow(self, surface:Image):
        [self.center[1]] = flipHorizontal(surface, self.center[1])

        doubleRadius = self.radius*2
        img = newImage(doubleRadius, doubleRadius, (0,0,0,0))
        draw = ImageDraw.Draw(img)
        
        draw.pieslice((0,0, doubleRadius, doubleRadius), -self.angle-self.phaseshift, -self.phaseshift, fill=self.color)

        blitImageToSurface(surface, img, (self.center[0]-self.radius, self.center[1]-self.radius))

    def drawSvg(self, doc: SvgDocument):
        start = -self.angle - self.phaseshift
        end = -self.phaseshift
        doc.add_arc_wedge(
            self.center[0],
            self.center[1],
            self.radius,
            start,
            end,
            self.color,
        )


class Path(Shape):
    """Filled vector path supporting ``M``, ``L``, ``C``, and ``Z`` commands in kaxe y-up coordinates."""

    def __init__(
        self,
        commands: list,
        color: tuple = BLACK,
        batch: Batch = None,
        *,
        strokeColor: tuple = None,
        strokeWidth: float = 0,
    ):
        self.commands = [tuple(cmd) for cmd in commands]
        self.color = to_rgba(color) if color is not None else None
        self.strokeColor = to_rgba(strokeColor) if strokeColor is not None else None
        self.strokeWidth = float(strokeWidth or 0)
        self.batch = batch
        self.offset = [0.0, 0.0]
        super().__init__()
        if batch:
            batch.add(self)

    def push(self, x, y):
        self.offset[0] += x
        self.offset[1] += y

    def _shifted_commands(self):
        ox, oy = self.offset
        if ox == 0 and oy == 0:
            return self.commands
        shifted = []
        for cmd in self.commands:
            op = cmd[0].upper()
            if op in ("M", "L"):
                shifted.append((op, cmd[1] + ox, cmd[2] + oy))
            elif op == "C":
                shifted.append(
                    (
                        "C",
                        cmd[1] + ox,
                        cmd[2] + oy,
                        cmd[3] + ox,
                        cmd[4] + oy,
                        cmd[5] + ox,
                        cmd[6] + oy,
                    )
                )
            elif op == "Z":
                shifted.append(("Z",))
        return shifted

    @staticmethod
    def _flatten_cubic(p0, p1, p2, p3):
        x0, y0 = p0
        x1, y1 = p1
        x2, y2 = p2
        x3, y3 = p3
        poly_len = (
            math.hypot(x1 - x0, y1 - y0)
            + math.hypot(x2 - x1, y2 - y1)
            + math.hypot(x3 - x2, y3 - y2)
        )
        steps = max(12, min(160, int(math.ceil(poly_len / 4.0))))
        pts = []
        for i in range(1, steps + 1):
            t = i / steps
            u = 1.0 - t
            u2 = u * u
            t2 = t * t
            w0 = u2 * u
            w1 = 3.0 * u2 * t
            w2 = 3.0 * u * t2
            w3 = t2 * t
            pts.append(
                (
                    w0 * x0 + w1 * x1 + w2 * x2 + w3 * x3,
                    w0 * y0 + w1 * y1 + w2 * y2 + w3 * y3,
                )
            )
        return pts

    def _flatten_subpaths(self, surface_height: int) -> list[list[tuple[float, float]]]:
        ox, oy = self.offset
        subpaths: list[list[tuple[float, float]]] = []
        current: list[tuple[float, float]] = []
        cur = (0.0, 0.0)
        for cmd in self.commands:
            op = cmd[0].upper()
            if op == "M":
                if current:
                    subpaths.append(current)
                pt = (cmd[1] + ox, surface_height - (cmd[2] + oy))
                current = [pt]
                cur = pt
            elif op == "L":
                pt = (cmd[1] + ox, surface_height - (cmd[2] + oy))
                current.append(pt)
                cur = pt
            elif op == "C":
                p1 = (cmd[1] + ox, surface_height - (cmd[2] + oy))
                p2 = (cmd[3] + ox, surface_height - (cmd[4] + oy))
                p3 = (cmd[5] + ox, surface_height - (cmd[6] + oy))
                current.extend(self._flatten_cubic(cur, p1, p2, p3))
                cur = p3
            elif op == "Z":
                if current:
                    subpaths.append(current)
                    current = []
        if current:
            subpaths.append(current)
        return subpaths

    def drawPillow(self, surface: Image.Image):
        w, h = surface.size
        if w <= 0 or h <= 0:
            return

        subpaths = self._flatten_subpaths(h)
        if not subpaths:
            return

        if self.color is not None and self.color[3] > 0:
            all_pts = [pt for poly in subpaths if len(poly) >= 3 for pt in poly]
            if all_pts:
                xs = [p[0] for p in all_pts]
                ys = [p[1] for p in all_pts]
                x_lo = max(0, int(math.floor(min(xs))) - 1)
                y_lo = max(0, int(math.floor(min(ys))) - 1)
                x_hi = min(w, int(math.ceil(max(xs))) + 1)
                y_hi = min(h, int(math.ceil(max(ys))) + 1)
                bw = x_hi - x_lo
                bh = y_hi - y_lo
                if bw > 0 and bh > 0:
                    ss = 4 if (bw * bh) <= 1_500_000 else 2
                    mask_hi = Image.new("L", (bw * ss, bh * ss), 0)
                    draw = ImageDraw.Draw(mask_hi)
                    for poly in subpaths:
                        if len(poly) < 3:
                            continue
                        scaled = [((px - x_lo) * ss, (py - y_lo) * ss) for px, py in poly]
                        draw.polygon(scaled, fill=255)
                    mask = mask_hi.resize((bw, bh), resample=Image.Resampling.BOX)
                    cov = np.asarray(mask, dtype=np.uint16)
                    r, g, b, alpha = self.color
                    aa = (alpha * cov) // 255
                    if np.any(aa):
                        blendAlphaMask(surface, x_lo, y_lo, x_hi, y_hi, r, g, b, aa)

        if self.strokeColor is not None and self.strokeWidth > 0 and self.strokeColor[3] > 0:
            for poly in subpaths:
                if len(poly) < 2:
                    continue
                for i in range(len(poly) - 1):
                    drawLineOnPillowImage(
                        surface,
                        poly[i][0],
                        poly[i][1],
                        poly[i + 1][0],
                        poly[i + 1][1],
                        self.strokeColor,
                        self.strokeWidth,
                    )
                drawLineOnPillowImage(
                    surface,
                    poly[-1][0],
                    poly[-1][1],
                    poly[0][0],
                    poly[0][1],
                    self.strokeColor,
                    self.strokeWidth,
                )

    def drawSvg(self, doc: SvgDocument):
        doc.add_path(
            self._shifted_commands(),
            self.color,
            stroke_color=self.strokeColor,
            stroke_width=self.strokeWidth,
        )


# NAMESPACE
class shapes:
    Rectangle = Rectangle
    Line = Line # to points
    Circle = Circle
    Triangle=Triangle
    Polygon=Polygon
    Image = ImageShape
    ImageArray = ImageArrayShape
    Batch = Batch
    LineSegment = LineSegment # multiple points
    Arc = Arc
    Path = Path
