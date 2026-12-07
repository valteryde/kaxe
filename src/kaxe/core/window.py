
from io import BytesIO
import time
from typing import Union, Optional
import numpy as np
from .helper import *
import logging
from .styles import *
from .color import to_rgba
from .legend import LegendBox
from .shapes import shapes
from .svg import SvgDocument, infer_format, is_file_path
from .progress import default_show_progress, make_progress_bar
from .ipython_display import display_png_bytes, is_notebook, to_png_bytes
from .styles import assign_series_color, _palette_color_at
from ..viewer.client import try_show_in_viewer
from PIL import Image


"""
Alle translationer fra pixel til inverse pixel skal ske i Plot og ikke i vinduet
Vinduet er bare til at lægge ting til og ved ikke hvor og hvodan den skal lægge ting til
Den hjælper lidt med legender og ensarte api til nye plots
Vinduet er altså det midterste af skærmen og holder også styr på padding og forskellige stil 
Det gør at bruger skal arbejde med de samme funktioner hver gang der arbejdes med et plot 
Ligeledes hvilkte plot der arbejdes på
"""

terminaltype = 'terminal'
try:
    ipy_str = str(type(get_ipython())) # pyright: ignore[reportUndefinedVariable]
    if 'zmqshell' in ipy_str:
        terminaltype = 'jupyter'
    if 'terminal' in ipy_str:
        terminaltype = 'ipython'
except:
    pass


settings = {
    "removeInfo": False,
    "jupyterLoadingThreshold": 1.0,
    "jupyterDisplayWidth": 800,
}

def compute_adjust_styles(
    procentWidth,
    documentFontSize=0.25,
    documentMarginProcent=1.5,
    documentWidth=11.8,
    imageSlimRatio=1,
):
    """Compute width, height, and fontSize for LaTeX page-fraction sizing."""
    width = 4000 * procentWidth
    height = width / (1 + procentWidth) * imageSlimRatio
    fontSize = documentFontSize / (
        procentWidth * (documentWidth - 2 * documentMarginProcent)
    ) * width
    return {
        "width": int(width),
        "height": int(height),
        "fontSize": int(fontSize),
        "outerPadding": (10, 10, 10, 10),
    }


def compute_axis_numbers(width_px, height_px, font_size, min_ticks=4):
    """Target tick counts from pixel extent and font size (~2*fontSize per tick)."""
    divisor = 2 * font_size
    if divisor <= 0:
        divisor = 1
    x_numbers = max(min_ticks, int(width_px // divisor))
    y_numbers = max(min_ticks, int(height_px // divisor))
    return x_numbers, y_numbers


def setSetting(**kwargs):
    """Set global Kaxe runtime settings.

    Parameters
    ----------
    **kwargs
        Supported keys:

        removeInfo : bool
            When ``True``, suppress progress bars and bake timing logs.
            Useful in notebooks and batch scripts.
        jupyterLoadingThreshold : float
            Seconds before a progress bar appears in Jupyter (default 1.0).
            Fast plots stay quiet. Terminals use a live bar after a shorter delay.
        jupyterDisplayWidth : int
            Width in pixels for inline notebook display (default 800).

    Examples
    --------
    >>> setSetting(removeInfo=True)
    """
    for key in kwargs:
        settings[key] = kwargs[key]

class Window(AttrObject):
    """
    The main window class that handles the rendering and layout of graphical elements.
    
    It manages padding, styles, and the inclusion of various elements such as shapes and legends.
    The window can be rendered and saved as an image, and it supports 
    different terminal types including Jupyter and IPython.
    """

    name = "Window"
    supports_vector_export = True

    def __init__(self): # |
        """
        left to right is always positive
        bottom to top is always positive
        """
        super().__init__()
        self._seriesColorNum = -1
        self.identity = None
        
        self.attrmap = AttrMap()
        self.attrmap.default(attr='width', value=2500)
        self.attrmap.default(attr='height', value=2000)
        self.attrmap.default(attr='backgroundColor', value=(255,255,255,255))
        self.attrmap.default(attr='outerPadding', value=[50,50,50,50])
        self.attrmap.default(attr='fontSize', value=50)
        self.attrmap.default(attr='color', value=(0,0,0,255))
        
        self.setAttrMap(self.attrmap)

        self.attrmap.submit(LegendBox)

        # options
        self.shapes = []
        self.objects = []
        self.legendObjects = []
        self.legendBatch = shapes.Batch()
        self.legendBoxShape = shapes.Batch()

        self.padding = [0,0,0,0] #computed padding

        self.style = self.attrmap.style # for backwards compatibility
        self.help = self.attrmap.help
        
        self.__included__ = []
        self.__bakedImage__ = False
        self.__baked__ = False

        self.legendbox = LegendBox()
        self.offset = [0,0]
        self.showProgressBar = default_show_progress()
        self.printDebugInfo = True

        if settings["removeInfo"]:
            self.showProgressBar = False
            self.printDebugInfo = False

        #self.scale = [1,1], if not set axis will help set it
        self.__allPushedTranslations__ = [0,0]

    def resetAllPushed(self):
        
        self.pushAll(-self.__allPushedTranslations__[0], -self.__allPushedTranslations__[1])

        self.__allPushedTranslations__ = [0,0]


    def __eq__(self, s):
        if not self.identity: return False
        return self.identity == s


    def __ne__(self, s):
        if not self.identity: return True
        return self.identity != s


    # styles
    # """
    # padding: left, bottom, top, right
    # """


    def theme(self, theme):
        """
        Applies a theme to the window by updating its style attributes.

        Parameters
        ----------
        theme : dict
            A dictionary containing style attributes and their values.
        

        Examples
        --------
        >>> plt.theme(kaxe.Themes.A4Medium)

        See also
        --------
        Kaxe.Plot.style

        """
        
        self.style(**theme)

    
    def adjust(self, procentWidth, documentFontSize=0.25, documentMarginProcent=1.5, documentWidth=11.8, imageSlimRatio=1):
        """
        Adjust the following styles based on document size and document font size. i. e. match document font size with plot font size

        Directly changed styles; fontSize, width, height, outerPadding, xNumbers, yNumbers

        A lot of styles indirecitly relies on fontSize, width and height.
        
        Resources
        ---------
        https://paper-size.com/c/a-paper-sizes.html
        https://www.overleaf.com/learn/latex/Page_size_and_margins#Paper_size,_orientation_and_margins
        https://tex.stackexchange.com/questions/272607/what-is-the-name-of-latexs-default-style-and-why-was-it-chosen-for-latex
        https://tex.stackexchange.com/questions/155896/what-is-the-default-font-size-of-a-latex-document
        https://tex.stackexchange.com/questions/8260/what-are-the-various-units-ex-em-in-pt-bp-dd-pc-expressed-in-mm

        """

        styles = compute_adjust_styles(
            procentWidth,
            documentFontSize=documentFontSize,
            documentMarginProcent=documentMarginProcent,
            documentWidth=documentWidth,
            imageSlimRatio=imageSlimRatio,
        )
        x_numbers, y_numbers = compute_axis_numbers(
            styles["width"], styles["height"], styles["fontSize"]
        )
        self.style(
            **styles,
            xNumbers=x_numbers,
            yNumbers=y_numbers,
        )


    # paddings
    def includeElement(self, element):
        self.include(*element.getIncludeArguments())
        self.__included__.append(element)


    def include(self, cx, cy, width=0, height=0):
        """
        includes cx, cy in frame by adding padding
        """

        dx = min(cx - width/2 , 0)
        dy = min(cy - height/2, 0)
        
        dxm = min(self.width - (cx + width/2) + self.padding[0] + self.padding[2], 0)
        dym = min(self.height - (cy + height/2) + self.padding[1] + self.padding[3], 0)

        if dx < 0 or dy < 0 or dxm < 0 or dym < 0:
            self.addPaddingCondition(left=-(dx), bottom=-(dy), right=-(dxm), top=-(dym))

            return -dx, -dy, -dxm, -dym
        
        return 0, 0, 0, 0


    def addPaddingCondition(self, left:int=0, bottom:int=0, top:int=0, right:int=0):
        # could be a problem depending on where padding is calcualted
        left = int(left)
        right = int(right)
        bottom = int(bottom)
        top = int(top)

        self.padding = (
            self.padding[0] + left,
            self.padding[1] + bottom,
            self.padding[2] + right,
            self.padding[3] + top,
        )

        # opdater ikke disse. Forskellen er indlejret i padding

        self.windowBox = [self.padding[0], self.padding[1], self.width+self.padding[0], self.height+self.padding[1]]

        self.pushAll(left, bottom)
        
        # for i in self.objects:
        #     i.push(left, bottom)
        self.setAttrMap(self.attrmap)


    def pushAll(self, x, y):
        for i in self.shapes:
            if type(i) is tuple: # list is still unsorted
                i[0].push(x, y)
                continue
            i.push(x, y)
            self.__allPushedTranslations__[0] += x
            self.__allPushedTranslations__[1] += y


    # calculate windowAxis
    def __calculateWindowBorders__(self):
        """
        where all objects is in
        unless windowAxis is already specefied
        """
        
        if not hasattr(self, 'windowAxis'):
            return

        if len(self.windowAxis) != 6:
            [self.windowAxis.append(None) for _ in range(6 - len(self.windowAxis))]

        if sorted(self.windowAxis, key=lambda x: x==None)[-1] == None:
            x = []
            y = []
            z = []
            for i in self.objects:
                bounds_fn = getattr(i, 'bounds', None)
                if callable(bounds_fn):
                    bounds = bounds_fn(plot_window=self.windowAxis, plot=self)
                    if bounds:
                        if bounds[0] is not None:
                            x.append(bounds[0])
                        if len(bounds) > 1 and bounds[1] is not None:
                            x.append(bounds[1])
                        if len(bounds) > 2 and bounds[2] is not None:
                            y.append(bounds[2])
                        if len(bounds) > 3 and bounds[3] is not None:
                            y.append(bounds[3])
                        if len(bounds) > 4 and bounds[4] is not None:
                            z.append(bounds[4])
                        if len(bounds) > 5 and bounds[5] is not None:
                            z.append(bounds[5])
                    continue

                try:
                    x.append(i.farLeft)
                    x.append(i.farRight)
                    y.append(i.farTop)
                    y.append(i.farBottom)
                except AttributeError:
                    continue
            
            try:
                if self.windowAxis[0] is None: 
                    self.windowAxis[0] = min(x)
            
            except Exception as e:
                self.windowAxis[0] = -10
            
            try:
                if self.windowAxis[1] is None: 
                    self.windowAxis[1] = max(x)
            except Exception as e:
                self.windowAxis[1] = 10
            
            try:
                if self.windowAxis[2] is None: 
                    self.windowAxis[2] = min(y)
            except Exception as e:
                self.windowAxis[2] = -10
            
            try:
                if self.windowAxis[3] is None: 
                    self.windowAxis[3] = max(y)
            except Exception as e:
                self.windowAxis[3] = 10
            
            # If there is an z values
            # Should give an error
            try:
                if self.windowAxis[4] is None: 
                    self.windowAxis[4] = min(z)
            except Exception as e:
                self.windowAxis[4] = -10
            
            try:
                if self.windowAxis[5] is None: 
                    self.windowAxis[5] = max(z)
            except Exception as e:
                self.windowAxis[5] = 10
        
        
        # if found is one dimensionel
        if self.windowAxis[0] == self.windowAxis[1]:
            self.windowAxis[0] -= 1
            self.windowAxis[1] += 1
        
        if self.windowAxis[2] == self.windowAxis[3]:
            self.windowAxis[2] -= 1
            self.windowAxis[3] += 1
        
        try:
            if self.windowAxis[4] == self.windowAxis[5]:
                self.windowAxis[4] -= 1
                self.windowAxis[5] += 1
        except IndexError:
            pass
            
    
    # before objects added to window
    def __before__(self):
        return self.__prepare__()

    
    # after objects added to window
    def __after__(self):
        pass

    
    def __setSize__(self, width, height):
        self.width = width
        self.height = height
        
        self.padding = (0,0,0,0)

        self.windowBox = [
            self.padding[0], 
            self.padding[1], 
            self.width+self.padding[0], 
            self.height+self.padding[1]
        ]

        self.attrmap.setAttr('width', self.width)
        self.attrmap.setAttr('height', self.height)
    
    def __pre__(self):
        pass


    def __includeAllAgain__(self):
        for element in self.__included__:
            self.include(*element.getIncludeArguments())

    # baking
    def __bake__(self):
        if getattr(self, '__baked__', False):
            return

        # finish making plot
        # fit "plot" into window 
        startTime = time.time()        

        self.__pre__()

        # get styles
        self.width = self.getAttr('width')
        self.height = self.getAttr('height')

        self.windowBox = [
            self.padding[0], 
            self.padding[1], 
            self.width+self.padding[0], 
            self.height+self.padding[1]
        ]
        self.__calculateWindowBorders__()

        self.__before__()
        self.__addInnerContent__()
        self.__after__()
        self.__addOuterContent__()

        # include all elements
        self.__includeAllAgain__()
        

        self.shapes = [i[0] for i in sorted(self.shapes, key=lambda x: x[1])]

        # add style padding
        self.addPaddingCondition(*self.getAttr('outerPadding'))

        if self.printDebugInfo:
            logging.info('Compiled in {}s'.format(str(round(time.time() - startTime, 4))))
        self.__baked__ = True


    def getVisualScale(self):
        """Scale factor for visual elements (points, line widths). 1.0 for normal plots; >1 when zoomed in."""
        return getattr(self, 'renderScale', 1.0)

    def __addOuterContent__(self):
        
        # legend (skip when showLegend is False, e.g. for zoom insets)
        if getattr(self, 'showLegend', True):
            self.legendbox.setObjects(self.objects)
            self.legendbox.finalize(self)


    # enables this code to be manipulated with in other subclasses
    def __callFinalizeObject__(self, obj):
        self._assignSeriesColor(obj)
        obj.finalize(self)

    def __addInnerContent__(self):
        # One object can be almost the whole wait, so this is a spinner.
        with make_progress_bar(
            self.showProgressBar,
            len(self.objects),
            'Baking',
            indeterminate=True,
        ) as pbar:
            for obj in self.objects:
                pbar.set_description('Baking ' + type(obj).__name__)
                self.__callFinalizeObject__(obj)
                pbar.update()
                self.addDrawingFunction(obj)


    def __pillowPaint__(self, fname=None):
        startTime = time.time()
        with make_progress_bar(self.showProgressBar, len(self.shapes), 'Decorating') as pbar:
            winSize = self.width+self.padding[0]+self.padding[2], self.height+self.padding[1]+self.padding[3]
            bg = to_rgba(self.getAttr('backgroundColor'))
            if winSize[0] > 0 and winSize[1] > 0:
                buf = np.empty((winSize[1], winSize[0], 4), dtype=np.uint8)
                if bg[3] == 255:
                    buf[:, :] = bg
                else:
                    buf.fill(0)
                surface = Image.frombuffer('RGBA', winSize, buf, 'raw', 'RGBA', 0, 1)
                surface.readonly = 0
                surface._kaxe_buf = buf
                if 0 < bg[3] < 255:
                    background = shapes.Rectangle(0, 0, winSize[0], winSize[1], color=bg)
                    background.draw(surface)
            else:
                surface = Image.new('RGBA', winSize)
                if bg[3] != 0:
                    background = shapes.Rectangle(0, 0, winSize[0], winSize[1], color=bg) # 10 ms
                    background.draw(surface) # ? ms

            for shape in self.shapes:
                shape.draw(surface)
                pbar.update()

            if fname is not None:
                pbar.set_description('Saving')
                if is_file_path(fname):
                    surface.save(fname)
                else:
                    surface.save(fname, format="png")

        if self.printDebugInfo: logging.info('Painted in {}s'.format(str(round(time.time() - startTime, 4))))
        
        return surface


    def __svgPaint__(self, fname=None) -> str:
        startTime = time.time()
        with make_progress_bar(self.showProgressBar, len(self.shapes), 'Decorating SVG') as pbar:
            winSize = self.width+self.padding[0]+self.padding[2], self.height+self.padding[1]+self.padding[3]
            doc = SvgDocument(winSize)

            if self.getAttr('backgroundColor')[3] != 0:
                background = shapes.Rectangle(0, 0, winSize[0], winSize[1], color=self.getAttr('backgroundColor'))
                background.draw(doc)

            for shape in self.shapes:
                shape.draw(doc)
                pbar.update()

            xml = doc.serialize()

            if fname is not None:
                pbar.set_description('Saving')
                if is_file_path(fname):
                    with open(fname, 'w', encoding='utf-8') as f:
                        f.write(xml)
                else:
                    fname.write(xml.encode('utf-8'))

        if self.printDebugInfo: logging.info('Painted SVG in {}s'.format(str(round(time.time() - startTime, 4))))

        return xml


    def __pdfPaint__(self, fname=None) -> bytes:
        startTime = time.time()
        with make_progress_bar(self.showProgressBar, len(self.shapes), 'Decorating PDF') as pbar:
            winSize = self.width+self.padding[0]+self.padding[2], self.height+self.padding[1]+self.padding[3]
            doc = SvgDocument(winSize)

            if self.getAttr('backgroundColor')[3] != 0:
                background = shapes.Rectangle(0, 0, winSize[0], winSize[1], color=self.getAttr('backgroundColor'))
                background.draw(doc)

            for shape in self.shapes:
                shape.draw(doc)
                pbar.update()

            pbar.set_description('Saving')
            pdf_bytes = doc.to_pdf(fname)

        if self.printDebugInfo: logging.info('Painted PDF in {}s'.format(str(round(time.time() - startTime, 4))))

        return pdf_bytes


    def __paint__(self, fname=None, format: str = "png"):
        if format == "svg":
            return self.__svgPaint__(fname)
        if format == "pdf":
            return self.__pdfPaint__(fname)
        return self.__pillowPaint__(fname)


    # save and show    
    def save(self, fname:Union[str, BytesIO], format:Optional[str]=None, *, project:Optional[str]=None):
        """
        Save the current window image to a file.
        
        If a cached image is available, it will be used to save the file.
        Otherwise, the image will be generated and then saved.
        
        Parameters
        ----------
        fname : str | BytesIO
            The filename where the image will be saved or a BytesIO object to save the image in memory.
        format : str, optional
            Output format: ``"png"``, ``"svg"``, or ``"pdf"``. Inferred from ``fname`` extension when omitted.
        project : str, optional
            If given, also write a ``.kaxe`` JSON project file to this path (editable figure source).
        
        Examples
        --------
        >>> plt.save( path/where/image/saved.png )
        >>> plt.save( path/where/image/saved.svg )
        >>> plt.save( path/where/image/saved.pdf )

        """

        if project is not None:
            from ..project import save_project
            save_project(self, project)

        fmt = infer_format(fname, format)

        if fmt == "png" and self.__bakedImage__:
            logging.log(0, 'Using cached plot window')
            if is_file_path(fname):
                self.__bakedImage__.save(fname)
            else:
                self.__bakedImage__.save(fname, format="png")
            return

        totStartTime = time.time()

        self.__bake__()
        result = self.__paint__(fname if fmt in ("svg", "pdf") else None, format=fmt)

        if fmt == "png":
            if fname is not None:
                if is_file_path(fname):
                    result.save(fname)
                else:
                    result.save(fname, format="png")
            self.__bakedImage__ = result
        
        if self.printDebugInfo:
            logging.info('Total time to save {}s'.format(str(round(time.time() - totStartTime, 4))))
    
    
    def id(self, plot_id: str):
        """Assign a persistent identifier to this plot for the Kaxe Viewer."""
        self.plot_id = str(plot_id)
        return self

    def show(self, id: Optional[str] = None):
        """
        Show the current image using `Pillow.Image.Show` or the Kaxe Viewer.
        
        If a cached image is available, it will be used to save the file.
        Otherwise, the image will be generated and then saved.

        Parameters
        ----------
        id : str, optional
            Identifier for this plot when sent to the Kaxe Viewer canvas.

        Examples
        --------
        >>> plt.show()
        >>> plt.show(id="my_graph_1")
        """
        if id is not None:
            self.plot_id = str(id)

        data = to_png_bytes(self)
        if is_notebook():
            display_png_bytes(data)
        elif try_show_in_viewer(
            data,
            title=getattr(self, "titleText", ""),
            plot_id=getattr(self, "plot_id", None),
        ):
            return
        else:
            Image.open(BytesIO(data)).show()

    def open(self, id: Optional[str] = None):
        """
        Show the current image or stream to viewer (alias for show()).

        Examples
        --------
        >>> plt.open()
        >>> plt.open(id="my_graph_1")
        """
        return self.show(id=id)

    def _repr_png_(self):
        if not is_notebook():
            return None
        return to_png_bytes(self)

    def __repr__(self):
        n = len(getattr(self, "objects", []))
        return f"<{type(self).__name__} with {n} object(s)>"

    # shape
    # for at kunne overskrive den nederste funktion indføres denne
    def addDrawingFunction(self, shape, z=0):
        self.shapes.append((shape, z))

    def nextSeriesColor(self) -> tuple:
        self._seriesColorNum += 1
        return _palette_color_at(self._seriesColorNum)

    def resetSeriesColors(self) -> None:
        self._seriesColorNum = -1

    def _assignSeriesColor(self, obj) -> None:
        assign_series_color(self, obj)

    # api
    def add(self, obj):
        """
        Adds object to plotting window

        Paramaters
        ----------
        obj
            Object to be added to the plot

        Examples
        --------
        >>> plt.add(kaxe.Function( ... ))
        >>> plt.add(kaxe.Points( ... ))
        """

        if self.identity in obj.supports:
            self._assignSeriesColor(obj)
            self.objects.append(obj)
        else:
            logging.error(f'{obj}, is not supported in {self}')
        
        return obj


    # defaults, may lead to problems
    def pointOnWindowBorderFromLine(self, pos, n): # -> former def line(...)
        """
        para: x,y position according to basis (1,0), (0,1) in abstract space
        return: two translated values on border of plot
        """
        return boxIntersectWithLine(self.windowBox, [n[0]*self.scale[0], n[1]*self.scale[1]], self.translate(*pos))


    def inside(self, x, y):
        """
        para: translated
        (pixels)
        """
        return insideBox(self.windowBox, (x,y))

    
    def clamp(self, x:int=0, y:int=0):
        """
        clamps value to window max and min
        para: pixels
        """
        return (
            min(max(self.windowBox[0], x), self.windowBox[2]),
            min(max(self.windowBox[1], y), self.windowBox[3])
        )


    # translations
    def scaled(self, x, y):
        return self.scale[0]*x, self.scale[1]*y


    def translate(self, x:int, y:int) -> tuple:
        """
        para: x,y position according to basis (1,0), (0,1) in abstract space
        return: translated value
        """

        return (
            x * self.scale[0] - self.offset[0] + self.padding[0],
            y * self.scale[1] - self.offset[1] + self.padding[1]
        )

    
    def inversetranslate(self, x:int=None, y:int=None):
        """
        para: translated value
        return: x,y position according to basis (1,0), (0,1) in abstract space
        """

        p = [None, None]
        if not x is None: p[0] = (x+self.offset[0]-self.padding[0])/self.scale[0]
        if not y is None: p[1] = (y+self.offset[1]-self.padding[1])/self.scale[1]

        return p


    def getSize(self):
        return self.width+self.padding[0]+self.padding[2], self.height+self.padding[1]+self.padding[3]