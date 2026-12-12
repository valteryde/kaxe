
from .helper import *
from .shapes import shapes
from .styles import AttrObject, ComputedAttribute
from .text import Text, getTextDimension
from .round import koundTeX
from .marker import Marker
from types import MappingProxyType, FunctionType
from typing import Union
import numpy as np
from PIL import Image
from random import randint


class Axis(AttrObject):
    """
    Axis is a class for creating and managing axes in a plot.
    """

    defaults = MappingProxyType({
        "showArrow": False,
        "width": 4,
        "titleGap": ComputedAttribute(lambda map: map.getAttr('fontSize')*0.5),
        "arrowSize": ComputedAttribute(lambda map: map.getAttr('fontSize')*0.75),
        "drawAxis": True,
        "drawMarkersAtEnd": True,
        "axisColor": ComputedAttribute(lambda map: map.getAttr('color')),
        "ghostMarkers": False,
    })

    name = "Axis"

    def __init__(self, directionVector:tuple, titleNormal:tuple, numberOnAxisGoalReference:str):
        """
        
        Example (horisontal) axis:
        __________ --> DirectionVector
            |
            |  titleNormal
            v
          title
            
        """

        super().__init__()

        self.directionVector = directionVector
        self.titleNormal = np.array(titleNormal) / vlen(titleNormal)
        self.vLen = vlen(directionVector)
        
        # For 3D axis may be in the screen (or out)
        self.__allowOverLappingCheck__ = True
        self.__noMarkers__ = False
        if self.vLen < 0.1:
            self.__allowOverLappingCheck__ = False
            self.__noMarkers__ = True

        self.v = (directionVector[0]/self.vLen, directionVector[1]/self.vLen)
        self.n = (-self.v[1],self.v[0])
        self.finalized = False
        self.markers = []
        
        # only a refernce for the name of attribute on parent object
        self.numberOnAxisGoalReference = numberOnAxisGoalReference
        self.userAddedMarkers = []
        

    def add(self, text:str, pos:Union[int, float], showLine:bool=True):
        """
        Add markers to the axis.

        Parameters
        ----------
        text : str
            The text label for the marker.
        pos : int | float
            The position of the marker on the axis.
        showLine : bool, optional
            Whether to show a line for the marker (default is True).

        """

        self.userAddedMarkers.append({
            "text": text,
            "pos" : pos,
            "style": [('showNumber', True), ('showLine', showLine)]
        })


    def get(self, x):
        """
        returns pixel value between start point and end point
        """

        broken = getattr(self, "_broken_scale", None)
        if broken is not None and broken.has_breaks:
            compressed = broken.compress(x)
            if compressed is None:
                # Place gap queries at the matching gap centre so callers that
                # only need a nearby pixel (e.g. overlap checks) still work.
                compressed = 0.0
                for i, (lo, hi) in enumerate(broken.breaks):
                    if lo <= x <= hi and i < len(broken.gaps):
                        compressed = broken.gaps[i][2]
                        break
            total = broken.total_length if broken.total_length else 1.0
            frac = compressed / total
            v = vdiff(self.startPos, self.endPos)
            v = vectorScalar(v, frac)
            return addVector((self.shapeLine.x0, self.shapeLine.y0), v)

        v = vdiff(self.startPos, self.endPos)
        v = vectorScalar(v, (x-self.startNumber)/self.realLength)
        v = addVector((self.shapeLine.x0, self.shapeLine.y0), v)
        
        return v
    

    def computeMarkersAutomatic(self, parent):
        if self.__noMarkers__:
            return []

        markers = []
        assert self.finalized

        # hvis der ikke er en scale defineret, som fx ved Bar chart så bare brug det akserene kører på
        if not hasattr(parent, 'scale'): 
            scale = vlen(vdiff(self.startPos, self.endPos)) / abs(self.endNumber - self.startNumber)
            parent.scale = [scale, scale]

        pixelLength = vlen(vdiff(self.startPos, self.endPos))
        length = self.endNumber - self.startNumber

        numberOnAxisGoal = self.getAttr(self.numberOnAxisGoalReference)
        explicit_goal = bool(numberOnAxisGoal)
        if not numberOnAxisGoal:
            numberOnAxisGoal = max(
                4, pixelLength // (2 * self.getAttr('fontSize'))
            )

        if explicit_goal and numberOnAxisGoal < 3:
            acceptence = [numberOnAxisGoal - 1, numberOnAxisGoal + 1]
        else:
            acceptence = [max(3, numberOnAxisGoal - 1), numberOnAxisGoal + 1]

        MARKERSTEP = [2, 5, 10]
        
        c = 0
        cameFromDirection = 0
        tries = 0
        while True:
            tries += 1

            if tries > 1000:
                #logging('Trying new stepsize')
                acceptence = [min(acceptence[0]-1, 1), acceptence[1]+1]

            step = MARKERSTEP[c%len(MARKERSTEP)] * 10**(c//len(MARKERSTEP))

            lengthOverStep = length / step

            direction = 0

            if lengthOverStep > acceptence[1]:
                direction = 1
            
            if lengthOverStep < acceptence[0]:
                direction = -1
            
            c += direction

            if cameFromDirection == direction*-1:
                break
            
            cameFromDirection = direction

            if direction != 0:
                continue

            break

        if not explicit_goal or numberOnAxisGoal >= 3:
            min_intervals = 3
            refine_c = c
            while round(length / step) < min_intervals and refine_c > 0:
                refine_c -= 1
                step = MARKERSTEP[refine_c % len(MARKERSTEP)] * 10 ** (
                    refine_c // len(MARKERSTEP)
                )

        lengthOverStep = round(length / step)

        # is null in frame?
        nullX, nullY = self.get(0)
        if self.startNumber <= 0 <= self.endNumber:

            distBeforeNull = vlen(vdiff((nullX, nullY), self.startPos))
            distafterNull = vlen(vdiff((nullX, nullY), self.endPos))

            procentBeforeNull = distBeforeNull/pixelLength
            procentAfterNull = distafterNull/pixelLength

            ticksBeforeNull = math.ceil(lengthOverStep*procentBeforeNull)
            ticksAfterNull = math.ceil(lengthOverStep*procentAfterNull)
            
            for i in range(0, ticksBeforeNull+1):
                p = -step*i
                markers.append({
                    "text": koundTeX(p),
                    "pos" : p,
                    "style": []
                })
            
            for i in range(1, ticksAfterNull+1):
                p = step*i
                markers.append({
                    "text": koundTeX(p),
                    "pos" : p,
                    "style": []
                })

        else:
            
            direction = (-1)**(0 < nullX)
            if direction == -1:
                startPos = self.endNumber
            else:
                startPos = self.startNumber

            startPos = startPos - startPos%step

            for i in range(math.floor(lengthOverStep)+2):
                p = direction*step*i + startPos
                if abs(p) <= 1e-12 * step:
                    p = 0
                markers.append({
                    "text": koundTeX(p),
                    "pos" : p,
                    "style": []
                })
        
        drawMarkersAtEnd = self.getAttr('drawMarkersAtEnd')
        v = self.endPos - self.startPos
        lenAB = np.linalg.norm(v)
        accMarkers = []
        for marker in markers:
            
            v0 = np.array(self.get(marker["pos"])) - self.startPos
            d = np.dot(v, v0)

            lenv0 = np.linalg.norm(v0)
            
            proc = lenv0/lenAB
            
            if d >= 0 and proc <= 1:
                accMarkers.append(marker)

            if (not drawMarkersAtEnd) and (closeToZero(proc, 0.01) or closeToZero(proc-1, 0.01)):
                marker["style"].append(("tickWidth", 0))
                marker["style"].append(("tickLength", self.getAttr('marker.tickLength')//2))

        accMarkers.sort(key=lambda x: x["pos"])
        return accMarkers


    def addMarkerAtPos(self, pos, text, parent):
        marker = Marker(
            text,
            pos,
            shell(self)
        )
        marker.finalize(parent)
        self.markers.append(marker)


    def addMarkersToAxis(self, markers:list, parent):
        """
        Adds markers to axis

        Also does overlap between markers on same axis

        """

        self.setAttrMap(parent.attrmap)

        # Ghost markers
        ghostMarkersNumber = self.getAttr('ghostMarkers')
        if ghostMarkersNumber:
            sortedMarkers = list(sorted(markers, key=lambda m: m["pos"]))
            newcolor = list(self.getAttr('marker.gridlineColor'))
            newcolor[3] = newcolor[3]//4
            
            diff = 0
            for i in [*range(len(sortedMarkers)), None]:
                
                if i != len(sortedMarkers) - 1 and i != None:
                    diff = sortedMarkers[i+1]["pos"] - sortedMarkers[i]["pos"]

                for j in range(ghostMarkersNumber):
                    if i == None:
                        pos = sortedMarkers[0]["pos"] - diff * (j + 1) / (ghostMarkersNumber + 1)
                    
                    else:
                        pos = sortedMarkers[i]["pos"] + diff * (j + 1) / (ghostMarkersNumber + 1)

                    if not parent.inside(*self.get(pos)):
                        continue

                    markers.append({
                        "text": "",
                        "pos": pos,
                        "style": [
                            ('tickWidth', self.getAttr('marker.tickWidth') // 2),
                            ('gridlineColor', newcolor)
                        ],
                    })

        markers += self.userAddedMarkers

        # loop : 1.7 ms
        for marker in markers:
        
            marker_ = Marker(
                marker["text"],
                marker["pos"],
                shell(self)
            )
            
            marker_.setAttrMap(parent.attrmap)

            for style, val in marker["style"]:
                marker_.setAttr(style, val)

            marker_.finalize(parent)
            self.markers.append(marker_)
    
            
        # get largets overlap
        maxOverlays = 1
        for a in self.markers:
            overlays = 0
            for b in self.markers:
                if not hasattr(a, 'textLabel') or not hasattr(b, 'textLabel'):
                    continue

                overlays += self.__boxOverlays__(
                    a.textLabel.getCenterPos(), 
                    (a.textLabel.width, a.textLabel.height),
                    b.textLabel.getCenterPos(), 
                    (b.textLabel.width, b.textLabel.height)
                )

            maxOverlays = max(maxOverlays, overlays)
        
        # Burde ikke tælle sig selv med
        # Dog når der tages modulo skal der plus en
        # maxOverlays -= 1

        # created markers
        # Når der er et nul på aksen startes der ved 0 og så går op og springer over
        # hver n element. Dette gøres så nul altid kommer med.
        # Samme ide bruges andre steder
        sortedMarkers = []

        markerOffset = 1
        if self.hasNull:
            afterNull = [i for i in self.markers if i.x > 0]
            afterNull.sort(key=lambda m: m.x)
            beforeNull = [i for i in self.markers if i.x < 0]
            beforeNull.sort(key=lambda m: -m.x)

            sortedMarkers.append(afterNull)
            sortedMarkers.append(beforeNull)

        else:
            sortedMarkers.append(self.markers)

        for markers in sortedMarkers:

            for i, marker in enumerate(markers):

                if (i + markerOffset) % maxOverlays != 0:

                    marker.textLabel.hide()
                    marker.textLabel.img = Image.new('RGBA', (0,0))
                    if hasattr(marker, 'line'):
                        marker.line.color = (
                            marker.line.color[0],
                            marker.line.color[1],
                            marker.line.color[2],
                            marker.line.color[3]//4,
                        )
                    if hasattr(marker, 'tickLine'):
                        marker.tickLine.color = (
                            marker.tickLine.color[0],
                            marker.tickLine.color[1],
                            marker.tickLine.color[2],
                            marker.tickLine.color[3]//4,
                        )

    def autoAddMarkers(self, parent):
        self.setAttrMap(parent.attrmap)

        markers = self.computeMarkersAutomatic(parent)
        self.addMarkersToAxis(markers, parent)


    def addStartAndEnd(self, start:Union[float, int], end:Union[float, int]):
        self.startNumber = start
        self.endNumber = end
        self.hasNull = self.startNumber < 0 < self.endNumber
        self.realLength = end - start
        

    def setPos(self, startPos:Union[tuple, list], endPos:Union[tuple, list]):
        self.startPos = np.array(startPos)
        self.endPos = np.array(endPos)

        self.pixelLength = vlen(vdiff(self.startPos, self.endPos))


    def finalize(self, parent):
        self.setAttrMap(parent.attrmap)

        parent.addDrawingFunction(self, 2)

        self.shapeLine = shapes.Line(
            self.startPos[0], 
            self.startPos[1], 
            self.endPos[0], 
            self.endPos[1], 
            color=self.getAttr('axisColor'), 
            width=self.getAttr('width')
        )

        self.arrowBatch = shapes.Batch()

        if self.getAttr('showArrow'):
            v = vdiff(self.endPos, self.startPos)
            v = vectorScalar(v, 1/vlen(v))

            n = (-v[1], v[0])

            arrowSize = self.getAttr('arrowSize') / 2
            arrowDownHeight = arrowSize

            p1 = (self.startPos[0] + 2 * arrowSize * v[0], self.startPos[1] + 2 * arrowSize * v[1])
            p2 = (self.startPos[0] + arrowSize * n[0] - arrowDownHeight * v[0], self.startPos[1] + arrowSize * n[1] - arrowDownHeight * v[1])
            p3 = (self.startPos[0] - arrowSize * n[0] - arrowDownHeight * v[0], self.startPos[1] - arrowSize * n[1] - arrowDownHeight * v[1])

            self.startArrows = (
                shapes.Triangle(
                    p1, p2, self.startPos,
                    color=self.getAttr('color'), 
                    batch=self.arrowBatch,
                ),
                shapes.Triangle(
                    p1, p3, self.startPos,
                    color=self.getAttr('color'), 
                    batch=self.arrowBatch,
                )
            )

            minx = min(p1[0],p2[0],p3[0])
            miny = min(p1[1],p2[1],p3[1])
            maxx = max(p1[0],p2[0],p3[0])
            maxy = max(p1[1],p2[1],p3[1])

            halfwidth = (maxx - minx) / 2
            halfheight = (maxy - miny) / 2
            center = (minx + halfwidth, miny + halfheight)

            parent.include(*center, halfwidth*2, halfheight*2)

            p4 = (self.endPos[0] - 2 * arrowSize * v[0], self.endPos[1] - 2 * arrowSize * v[1])
            p5 = (self.endPos[0] + arrowSize * n[0] + arrowDownHeight * v[0], self.endPos[1] + arrowSize * n[1] + arrowDownHeight * v[1])
            p6 = (self.endPos[0] - arrowSize * n[0] + arrowDownHeight * v[0], self.endPos[1] - arrowSize * n[1] + arrowDownHeight * v[1])

            self.endArrows = (
                shapes.Triangle(
                    p4, p5, self.endPos,
                    color=self.getAttr('color'), 
                    batch=self.arrowBatch,
                ),
                shapes.Triangle(
                    p4, p6, self.endPos,
                    color=self.getAttr('color'), 
                    batch=self.arrowBatch,
                )
            )

            minx = min(p4[0],p5[0],p6[0])
            miny = min(p4[1],p5[1],p6[1])
            maxx = max(p4[0],p5[0],p6[0])
            maxy = max(p4[1],p5[1],p6[1])

            halfwidth = (maxx - minx) / 2
            halfheight = (maxy - miny) / 2
            center = (minx + halfwidth, miny + halfheight)

            parent.include(*center, halfwidth*2, halfheight*2)

        self.finalized = True

    def _rebuildArrows(self, parent):
        self.arrowBatch = shapes.Batch()

        if not self.getAttr('showArrow'):
            return

        v = vdiff(self.endPos, self.startPos)
        v = vectorScalar(v, 1 / vlen(v))
        n = (-v[1], v[0])
        arrowSize = self.getAttr('arrowSize') / 2
        arrowDownHeight = arrowSize

        p1 = (self.startPos[0] + 2 * arrowSize * v[0], self.startPos[1] + 2 * arrowSize * v[1])
        p2 = (self.startPos[0] + arrowSize * n[0] - arrowDownHeight * v[0], self.startPos[1] + arrowSize * n[1] - arrowDownHeight * v[1])
        p3 = (self.startPos[0] - arrowSize * n[0] - arrowDownHeight * v[0], self.startPos[1] - arrowSize * n[1] - arrowDownHeight * v[1])

        shapes.Triangle(p1, p2, self.startPos, color=self.getAttr('color'), batch=self.arrowBatch)
        shapes.Triangle(p1, p3, self.startPos, color=self.getAttr('color'), batch=self.arrowBatch)

        p4 = (self.endPos[0] - 2 * arrowSize * v[0], self.endPos[1] - 2 * arrowSize * v[1])
        p5 = (self.endPos[0] + arrowSize * n[0] + arrowDownHeight * v[0], self.endPos[1] + arrowSize * n[1] + arrowDownHeight * v[1])
        p6 = (self.endPos[0] - arrowSize * n[0] + arrowDownHeight * v[0], self.endPos[1] - arrowSize * n[1] + arrowDownHeight * v[1])

        shapes.Triangle(p4, p5, self.endPos, color=self.getAttr('color'), batch=self.arrowBatch)
        shapes.Triangle(p4, p6, self.endPos, color=self.getAttr('color'), batch=self.arrowBatch)

    def reposition(self, parent, startPos, endPos, titleNormal):
        self.startPos = np.array(startPos, dtype=float)
        self.endPos = np.array(endPos, dtype=float)
        self.titleNormal = titleNormal

        diff = vdiff(self.startPos, self.endPos)
        self.vLen = vlen(diff)
        if self.vLen < 0.1:
            self.__allowOverLappingCheck__ = False
            self.__noMarkers__ = True
        else:
            self.__allowOverLappingCheck__ = True
            self.__noMarkers__ = False
            self.v = (diff[0] / self.vLen, diff[1] / self.vLen)
            self.n = (-self.v[1], self.v[0])

        self.shapeLine.setEndpoints(
            self.startPos[0], self.startPos[1],
            self.endPos[0], self.endPos[1],
        )

        if self.getAttr('showArrow'):
            self._rebuildArrows(parent)

        if hasattr(self, 'title') and self.title is not None:
            self.repositionTitle(parent)

        for marker in self.markers:
            marker.reposition(parent)

    def _titleCenterPos(self, parent, title=None):
        diff = vdiff(self.startPos, self.endPos)
        v = vectorScalar(diff, 1 / 2)
        axisPos = addVector(self.startPos, v)

        nscaled = (-diff[1], diff[0])
        nscaledlength = vlen(nscaled)
        nscaled = (nscaled[0] / nscaledlength, nscaled[1] / nscaledlength)

        maxDist = [distPointLine(nscaled, self.startPos, marker.pos()) for marker in self.markers if hasattr(marker, 'textLabel')]
        maxDist = max(maxDist) if maxDist else 0

        if title is None and hasattr(self, 'title'):
            title = self.title.text
        textDimension = getTextDimension(title, self.getAttr('fontSize'))
        v = vectorScalar(self.titleNormal, (textDimension[1] / 2 + maxDist))
        return axisPos[0] + v[0], axisPos[1] + v[1]

    def repositionTitle(self, parent):
        if not hasattr(self, 'title') or self.title is None:
            return

        pos_x, pos_y = self._titleCenterPos(parent)
        nudge = vectorScalar(self.titleNormal, self.getAttr('titleGap'))
        self.title.setCenterPos(pos_x + nudge[0], pos_y + nudge[1])

    
    def __boxOverlays__(self, aCenterPos, aSize, bCenterPos, bSize):
        #https://code.tutsplus.com/collision-detection-using-the-separating-axis-theorem--gamedev-169t
        #https://stackoverflow.com/questions/40795709/checking-whether-two-rectangles-overlap-in-python-using-two-bottom-left-corners
        
        atop_right = (aCenterPos[0] + aSize[0]/2, aCenterPos[1] + aSize[1]/2)
        abottom_left = (aCenterPos[0] - aSize[0]/2, aCenterPos[1] - aSize[1]/2)

        btop_right = (bCenterPos[0] + bSize[0]/2, bCenterPos[1] + bSize[1]/2)
        bbottom_left = (bCenterPos[0] - bSize[0]/2, bCenterPos[1] - bSize[1]/2)
        
        return not (atop_right[0] < bbottom_left[0]
                or abottom_left[0] > btop_right[0]
                or atop_right[1] < bbottom_left[1]
                or abottom_left[1] > btop_right[1])


    def __topLeftBoxOverlays__(self, label:Text, title:Text):
        lx, ly, lwidth, lheight = label.getBoundingBox()
        tx, ty, twidth, theight = title.getBoundingBox()

        return self.__boxOverlays__((lx+lwidth/2, ly+lheight/2), (lwidth, lheight), (tx+twidth/2, ty+theight/2), (twidth, theight))

        
    def __pixelCollision__(self, label:Text, title:Text):
        if label.__hidden__ or label.img.width == 0 or label.img.height == 0:
            return False
        if title.__hidden__ or title.img.width == 0 or title.img.height == 0:
            return False

        lx, ly, lwidth, lheight = label.getBoundingBox()
        tx, ty, twidth, theight = title.getBoundingBox()

        # if the two hitboxes dosent cross -> no collision
        # check is fast
        if not self.__boxOverlays__((lx+lwidth/2, ly+lheight/2), (lwidth, lheight), (tx+twidth/2, ty+theight/2), (twidth, theight)):
            return False
        #print('tjekker', label.text)

        # else check for pixel collision
        ax, ay, aw, ah = tx, ty, twidth, theight
        bx, by, bw, bh = lx, ly, lwidth, lheight

        # givet to firkanter
        #        _______________
        #        |             |
        # _______|_______      |
        # |      |      |      |
        # |      |      |      |
        # |      |      |      |
        # |      |______|______|
        # |             |
        # |_____________|
        # 
        # Firkanterne er givet ved en P1 og P2 hver især
        # Overlapnings området i x starter ved
        # det maksimale af venstres venstre koordinat og højre firkants venstre koordinat

        x_left = max(ax, bx)
        x_right = min(ax + aw, bx + bw)
        
        y_left = max(ay, by)
        y_right = min(ay + ah, by + bh)

        A = np.array(title.img)
        B = np.array(label.img)
        
        # print(ax, ax + aw, bx, bx + bw)

        #A = np.flip(A, 0)
        #B = np.flip(B, 0)

        alphacutoff = 0
        for x in range(x_left+1, x_right):

            for y in range(y_left+1, y_right):

                try:
                    if A[len(A) - y + ay][x - ax][3] > alphacutoff and B[len(B) - y + by][x - bx][3] > alphacutoff:
                        return True
                except IndexError:
                    return True

                # A[len(A) - y + ay][x - ax] = (255,0,0,255)
                # B[len(B) - y + by][x - bx] = (0,0,255,255)

        # title.img = Image.fromarray(A)
        # label.img = Image.fromarray(B)

        return False


    def addTitle(self, title:str, parent) -> None:
        v = (self.v[0]*parent.scale[0], self.v[1]*parent.scale[1])
        angle = angleBetweenVectors(v, (1,0))
        
        # adjust angle to readable text
        if angle > 90:
            angle -= 180
        
        if self.v[1] < 0:
            angle = -angle

        if closeToZero(angle + 90):
            angle = -angle

        p1, p2 = self.startPos, self.endPos
        diff = vdiff(p1, p2)
        v = vectorScalar(diff, 1/2)
        axisPos = addVector(p1, v)

        nscaled = (-diff[1], diff[0])
        nscaledlength = vlen(nscaled)
        nscaled = (nscaled[0] / nscaledlength, nscaled[1] / nscaledlength)

        maxDist = [distPointLine(nscaled, p1, marker.pos()) for marker in self.markers if hasattr(marker, 'textLabel')]
        if len(maxDist) > 0:
            maxDist = max(maxDist)
        else:
            maxDist = 0

        textDimension = getTextDimension(title, self.getAttr('fontSize'))
        v = vectorScalar(self.titleNormal, (textDimension[1]/2 + maxDist))

        # nudge out of marker spots
        # givet to kasser
        # vi tjekker om den to kasser er oveni hindanden (om de overlapper)
        # hvis ja så rykker vi kassen langs normal linjen
        # er måske lige no shit det her men ja
        # ---------------
        # |             |
        # |             |
        # |  --------   |
        # |  |      |   |
        # ---|------|----
        #    |      |
        #    --------
        pos = (axisPos[0]+v[0], axisPos[1]+v[1])
        v = self.titleNormal # hmmm
        
        self.title = Text(title, *pos, self.getAttr('fontSize'), self.getAttr('color'), angle)
        
        for _ in range(1000): # max nudge 1000

            overlap = False
            for _, marker in enumerate(self.markers):
                
                if not hasattr(marker, 'textLabel'):
                    continue

                if self.__pixelCollision__(marker.textLabel, self.title):
                    self.title.push(v[0]*2, v[1]*2) #kører skævt når den skal runde op
                    overlap = True
                    break

            if not overlap:
               break
        
        # add title gap to title label
        self.title.push(
            *vectorScalar(self.titleNormal, self.getAttr('titleGap'))
        )

        parent.addDrawingFunction(self.title, 2)
        parent.includeElement(self.title)


    def __checkMarkersOverlapping__(self, parent, axis):

        if not self.__allowOverLappingCheck__ or not axis.__allowOverLappingCheck__:
            return

        if not(len(self.markers) == 0 or len(axis.markers) == 0):
            
            # def min_(l):
            #     if len(l) == 1:
            #         return l[0]
            #     return min(*l, key=lambda x: x.x)
            # def max_(l):
            #     if len(l) == 1:
            #         return l[0]
            #     return max(*l, key=lambda x: x.x)

            # afirst = min_(self.markers)
            # bfirst = min_(axis.markers)
            
            # alast = max_(self.markers)
            # blast = max_(axis.markers)

            # l = [
            #     (alast, blast),
            #     (alast, bfirst),
            #     (afirst, blast),
            #     (afirst, bfirst)
            # ]

            # check all
            l = [
                (i, j) for j in axis.markers for i in self.markers
            ]

            # textbuble
            # axis fejl

            posSelfCenter = np.array((self.startPos/2 + self.endPos/2))
            posAxisCenter = np.array((axis.startPos/2 + axis.endPos/2))
            
            for a, b in l:
                if not hasattr(a, 'textLabel') or not hasattr(b, 'textLabel'):
                    continue
                if a.textLabel.__hidden__ or b.textLabel.__hidden__:
                    continue
                if a.textLabel.img.width == 0 or b.textLabel.img.width == 0:
                    continue
                
                if not self.__topLeftBoxOverlays__(a.textLabel, b.textLabel):
                    continue
                
                if not hasattr(a, 'tickLine') or not hasattr(b, 'tickLine'):
                    continue

                posMarkerA = np.array((a.tickLine.x0/2 + a.tickLine.x1/2, a.tickLine.y0/2 + a.tickLine.y1/2))
                posMarkerB = np.array((b.tickLine.x0/2 + b.tickLine.x1/2, b.tickLine.y0/2 + b.tickLine.y1/2))

                va = posSelfCenter - posMarkerA
                norm_sq_a = np.dot(va, va)
                if norm_sq_a > 0 and np.isfinite(norm_sq_a):
                    va = va / np.sqrt(norm_sq_a)
                else:
                    va = np.asarray(self.titleNormal, dtype=float)

                vb = posAxisCenter - posMarkerB
                norm_sq_b = np.dot(vb, vb)
                if norm_sq_b > 0 and np.isfinite(norm_sq_b):
                    vb = vb / np.sqrt(norm_sq_b)
                else:
                    vb = np.asarray(axis.titleNormal, dtype=float)


                push_factor = 10
                numTries = parent.width//100
                for i in range(numTries): # maxpixel

                    b.textLabel.push(*vb*push_factor)
                    a.textLabel.push(*va*push_factor)

                    if not self.__topLeftBoxOverlays__(a.textLabel, b.textLabel):
                        b.textLabel.push(*vb*push_factor)
                        a.textLabel.push(*va*push_factor)
                        
                        parent.includeElement(a.textLabel)
                        parent.includeElement(b.textLabel)
                        
                        break
                    
                else:
                    # give up and go back
                    b.textLabel.push(*vb*push_factor*(-numTries))
                    a.textLabel.push(*va*push_factor*(-numTries))
                    continue
                
                break



    def __distancePointInLineSegment__(self, p, p1, p2):
        point = np.array(p, dtype=float)
        a = np.array(p1, dtype=float)
        b = np.array(p2, dtype=float)

        ab = b - a
        ap = point - a

        # Compute projection of ap onto ab
        ab_length_squared = np.dot(ab, ab)
        if ab_length_squared == 0:
            # Line start and end are the same point
            return np.linalg.norm(point - a)

        t = np.dot(ap, ab) / ab_length_squared

        if t < 0.0:
            closest = a
        elif t > 1.0:
            closest = b
        else:
            closest = a + t * ab

        return np.linalg.norm(point - closest)


    def checkCrossOvers(self, parent, axis):

        self.__checkMarkersOverlapping__(parent, axis)

        # check arrow
        if not self.getAttr('showArrow'):
            return
        
        if self.__distancePointInLineSegment__(self.startPos, axis.startPos, axis.endPos) < 5:
            self.startArrows[0].hidden = True
            self.startArrows[1].hidden = True

        if self.__distancePointInLineSegment__(self.endPos, axis.startPos, axis.endPos) < 5:
            self.endArrows[0].hidden = True
            self.endArrows[1].hidden = True


    # *** api ***
    def draw(self, *args, **kwargs):
        if self.getAttr('drawAxis'):
            self.shapeLine.draw(*args, **kwargs)
            self.arrowBatch.draw(*args, **kwargs)


    def push(self, x,y):
        self.shapeLine.push(x,y)
        self.arrowBatch.push(x, y)
        self.startPos = np.array((self.startPos[0]+x, self.startPos[1]+y))
        self.endPos = np.array((self.endPos[0]+x, self.endPos[1]+y))
