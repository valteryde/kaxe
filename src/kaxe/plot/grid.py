
from io import BytesIO
from typing import Optional, Union
from ..core.styles import AttrObject, AttrMap
from ..core.window import *
from ..core.ipython_display import display_png_bytes, is_notebook, to_png_bytes
from ..viewer.client import try_show_in_viewer
from ..core.legend import LegendBox
from ..core.progress import default_show_progress, make_progress_bar
from ..core.svg import (
    SvgDocument,
    infer_format,
    is_file_path,
    parse_svg_root,
    extract_svg_children,
    embed_svg_children,
    merge_fondi_css,
)
from PIL import Image
from .constants import XYZPLOT


def _cell_supports_svg(plot) -> bool:
    if plot == XYZPLOT or isinstance(plot, str):
        return False
    return getattr(plot, "supports_vector_export", False)


def _cell_label(plot) -> str:
    if isinstance(plot, str):
        return plot or "cell"
    return type(plot).__name__


def _grid_has_3d_cells(grid) -> bool:
    for row in grid:
        for plot in row:
            if plot == XYZPLOT or getattr(plot, "identity", None) == XYZPLOT:
                return True
    return False


class Grid(AttrObject):
    """
    Assemble multiple plots in one image.
    
    Examples
    --------
    >>> grid = kaxe.Grid()
    >>> grid.style(width=500, height=500)
    >>> grid.addRow(plt1, plt2)
    >>> grid.addColumn(plt3, plt4)
    >>> grid.show()
    >>> grid.save('fname.png')
    >>> grid.save('fname.svg')  # 2D vector; 3D cells embed as raster
    >>> grid.save('fname.pdf')  # 2D vector PDF; requires kaxe[pdf]

    """

    name = "Grid"

    def __init__(self):
        super().__init__()

        self.grid = []
        self.gridGap = [20, 20]
        # Breaks requested before cells exist, replayed onto cells added later.
        self._pending_axis_breaks = []

        # styles
        self.attrmap = AttrMap()
        self.attrmap.default(attr='width', value=2500)
        self.attrmap.default(attr='height', value=2000)
        self.attrmap.default(attr='backgroundColor', value=(255,255,255,255))
        self.attrmap.default(attr='outerPadding', value=[10,10,10,10])
        self.attrmap.default(attr='fontSize', value=50)
        self.attrmap.default(attr='color', value=(0,0,0,255))
        self.setAttrMap(self.attrmap)
        self.attrmap.submit(LegendBox)

        self.style = self.attrmap.style # for backwards compatibility

        self.__legends = []
        self.padding = [0,0,0,0]

        self.__bakedImage__ = False
        self.__bakedSvg__ = None
        self.__bakedPdf__ = None
        self.laterDraws = []
        self.showProgressBar = default_show_progress()


    def help(self):
        print('Please also see the style docstring or style for each plotting window')
        print(self.style.__doc__)


    def legends(self, *legends):
        """
        Set the legends for the grid. All information must be provided for a legend.
        
        Parameters
        ----------
        *legends : list[tuple]
            Diffrent legends consisting of a label, color and symboltype
        
        Examples
        --------
        >>> grid.legends(
            ("A legend", kaxe.Symbol.CROSS, color1),
            ...
            ("N legend", kaxe.Symbol.CIRCLE, colorn),
        )
        """
        
        self.__legends = legends


    def theme(self, theme):
        """Apply a theme dict (e.g. :data:`kaxe.Themes.A4Medium`) to the grid."""
        self.style(**theme)


    def adjust(self, procentWidth, documentFontSize=0.25, documentMarginProcent=1.5, documentWidth=11.8, imageSlimRatio=1):
        """
        Adjust grid size and typography for LaTeX page fractions (same API as :meth:`kaxe.Plot.adjust`).

        Sets width, height, fontSize, outerPadding, and per-cell xNumbers / yNumbers from cell size.
        zNumbers is set when the grid contains 3D plots.

        See :meth:`kaxe.core.window.Window.adjust` for parameter details.
        """
        styles = compute_adjust_styles(
            procentWidth,
            documentFontSize=documentFontSize,
            documentMarginProcent=documentMarginProcent,
            documentWidth=documentWidth,
            imageSlimRatio=imageSlimRatio,
        )
        cols = max((len(row) for row in self.grid), default=1) or 1
        rows = len(self.grid) or 1
        cell_w = styles["width"] // cols
        cell_h = styles["height"] // rows
        x_numbers, y_numbers = compute_axis_numbers(
            cell_w, cell_h, styles["fontSize"]
        )
        axis_kwargs = {
            "xNumbers": x_numbers,
            "yNumbers": y_numbers,
        }
        if _grid_has_3d_cells(self.grid):
            z_extent = min(cell_w, cell_h)
            axis_kwargs["zNumbers"] = compute_axis_numbers(
                z_extent, z_extent, styles["fontSize"]
            )[0]
        self.style(**styles, **axis_kwargs)


    def _axis_style_kwargs(self):
        kwargs = {}
        for attr in ("xNumbers", "yNumbers", "zNumbers"):
            value = self.getAttr(attr)
            if value is not None:
                kwargs[attr] = value
        return kwargs


    def _reset_cell_bake_state(self, plot):
        if plot == XYZPLOT or isinstance(plot, str):
            return
        plot.padding = [0, 0, 0, 0]
        plot.resetAllPushed()
        plot.shapes = []
        plot.__included__ = []
        plot.__baked__ = False
        plot.__bakedImage__ = False


    def _apply_cell_styles(self, plot, cellWidth, cellHeight):
        self._reset_cell_bake_state(plot)
        plot.style(
            width=cellWidth,
            height=cellHeight,
            outerPadding=self.outerPadding,
            fontSize=self.getAttr('fontSize'),
            color=self.getAttr('color'),
            **self._axis_style_kwargs(),
        )


    def _prepare_cells(self, vector: bool = False):
        """Style cells, export to memory, and compute composite layout."""
        grid = self.grid
        gridSize = ((max([len(i) for i in grid])), len(grid))
        self.width, self.height = self.getAttr('width'), self.getAttr('height')
        self.outerPadding = self.getAttr('outerPadding')

        cellWidth, cellHeight = self.width // gridSize[0], self.height // gridSize[1]

        gapcol = 0
        n_cells = sum(len(row) for row in grid)

        with make_progress_bar(self.showProgressBar, n_cells, "Grid") as pbar:
            for row in grid:
                for colNum, plot in enumerate(row):
                    pbar.set_description(_cell_label(plot))
                    self._apply_cell_styles(plot, cellWidth, cellHeight)

                    memfile = BytesIO()
                    plot.showProgressBar = False
                    plot.printDebugInfo = False

                    if plot == XYZPLOT:
                        plot.forceWidthHeight = True

                    if vector and _cell_supports_svg(plot):
                        plot.save(memfile, format="svg")
                    else:
                        plot.save(memfile)

                    plot.__ioBytes = memfile
                    memfile.seek(0)

                    if colNum > 0:
                        gapcol = max(gapcol, plot.padding[0] + row[colNum - 1].padding[2])

                    pbar.update()

        gapcol = max(gapcol, self.gridGap[0])

        gaprows = []
        for row_idx in range(len(grid) - 1):
            boundary_gap = 0
            row_above = grid[row_idx]
            row_below = grid[row_idx + 1]
            for col_idx in range(min(len(row_above), len(row_below))):
                above = row_above[col_idx]
                below = row_below[col_idx]
                boundary_gap = max(
                    boundary_gap,
                    above.padding[1] + below.padding[3],
                )
            gaprows.append(max(boundary_gap, self.gridGap[1]))

        num_rows = len(grid)
        largetsRowNumber = max(len(i) for i in grid)
        core_width = gapcol * (largetsRowNumber - 1) + largetsRowNumber * cellWidth
        core_height = num_rows * cellHeight + sum(gaprows)

        y_rel = [0]
        for gap in gaprows:
            y_rel.append(y_rel[-1] + cellHeight + gap)

        leftpadding = 0
        rightpadding = 0
        toppadding = 0
        bottompadding = 0
        for row_idx, row in enumerate(grid):
            for col_idx, plot in enumerate(row):
                x_rel = col_idx * (cellWidth + gapcol)
                leftpadding = max(leftpadding, plot.padding[0] - x_rel)
                rightpadding = max(rightpadding, x_rel + cellWidth + plot.padding[2] - core_width)
                toppadding = max(toppadding, plot.padding[3] - y_rel[row_idx])
                bottompadding = max(bottompadding, y_rel[row_idx] + cellHeight + plot.padding[1] - core_height)

        width = core_width + leftpadding + rightpadding
        height = core_height + toppadding + bottompadding

        size = (
            width + self.outerPadding[0] + self.outerPadding[2],
            height + self.outerPadding[1] + self.outerPadding[3],
        )

        legend_image = None
        legend_doc = None
        legend_top_margin = 0

        if self.__legends:
            self.legendbox = LegendBox()
            for d in self.__legends:
                self.legendbox.add(*d)

            if vector:
                legend_doc = self.legendbox.finalize_svg_sneaky(self)
                legend_h = legend_doc.height
                legend_top_margin = self.legendbox.getAttr('topMargin')
            else:
                legend_image = self.legendbox.finalize(self, sneaky=True)
                legend_h = legend_image.height
                legend_top_margin = self.legendbox.getAttr('topMargin')

            size = (size[0], size[1] + legend_h + legend_top_margin)

        return {
            "grid": grid,
            "cellWidth": cellWidth,
            "cellHeight": cellHeight,
            "gapcol": gapcol,
            "gaprows": gaprows,
            "size": size,
            "leftpadding": leftpadding,
            "toppadding": toppadding,
            "bottompadding": bottompadding,
            "legend_image": legend_image,
            "legend_doc": legend_doc,
            "legend_top_margin": legend_top_margin,
        }


    def _composite_png(self, layout: dict) -> Image.Image:
        grid = layout["grid"]
        size = layout["size"]
        cellWidth = layout["cellWidth"]
        cellHeight = layout["cellHeight"]
        gapcol = layout["gapcol"]
        gaprows = layout["gaprows"]
        leftpadding = layout["leftpadding"]
        toppadding = layout["toppadding"]

        image = Image.new('RGBA', size, self.getAttr('backgroundColor'))

        legend_image = layout["legend_image"]
        if legend_image is not None:
            image.alpha_composite(
                legend_image,
                (
                    image.width // 2 - legend_image.width // 2,
                    image.height - legend_image.height - self.outerPadding[1],
                ),
            )

        y = toppadding + self.outerPadding[3]

        for row_idx, row in enumerate(grid):
            x = leftpadding + self.outerPadding[0]

            for plot in row:
                img = Image.open(plot.__ioBytes)
                plot.__ioBytes.seek(0)
                image.paste(img, (x - plot.padding[0], y - plot.padding[3]))
                x += cellWidth + gapcol

            if row_idx < len(grid) - 1:
                y += cellHeight + gaprows[row_idx]

        return image


    def _composite_doc(self, layout: dict) -> SvgDocument:
        size = layout["size"]
        grid = layout["grid"]
        cellWidth = layout["cellWidth"]
        cellHeight = layout["cellHeight"]
        gapcol = layout["gapcol"]
        gaprows = layout["gaprows"]
        leftpadding = layout["leftpadding"]
        toppadding = layout["toppadding"]

        doc = SvgDocument(size)
        bg = self.getAttr('backgroundColor')
        if bg[3] != 0:
            doc.add_rect(0, 0, size[0], size[1], bg)

        legend_doc = layout["legend_doc"]
        if legend_doc is not None:
            lx = size[0] // 2 - legend_doc.width // 2
            ly = size[1] - legend_doc.height - self.outerPadding[1]
            embed_svg_children(doc, list(legend_doc._elements), lx, ly)
            merge_fondi_css(doc, legend_doc._fondi_font_css)

        y = toppadding + self.outerPadding[3]

        for row_idx, row in enumerate(grid):
            x = leftpadding + self.outerPadding[0]

            for plot in row:
                px = x - plot.padding[0]
                py = y - plot.padding[3]

                if _cell_supports_svg(plot):
                    plot.__ioBytes.seek(0)
                    xml = plot.__ioBytes.read().decode("utf-8")
                    root = parse_svg_root(xml)
                    children, fondi_css = extract_svg_children(root)
                    embed_svg_children(doc, children, px, py)
                    merge_fondi_css(doc, fondi_css)
                else:
                    plot.__ioBytes.seek(0)
                    img = Image.open(plot.__ioBytes)
                    doc.add_image(img, px, py, y_coord="top")

                x += cellWidth + gapcol

            if row_idx < len(grid) - 1:
                y += cellHeight + gaprows[row_idx]

        return doc

    def _composite_svg(self, layout: dict) -> str:
        return self._composite_doc(layout).serialize()


    def __bake__(self):
        layout = self._prepare_cells(vector=False)
        image = self._composite_png(layout)
        self.__bakedImage__ = image
        return image


    def __bake_svg__(self) -> str:
        layout = self._prepare_cells(vector=True)
        xml = self._composite_svg(layout)
        self.__bakedSvg__ = xml
        return xml

    def __bake_pdf__(self) -> bytes:
        layout = self._prepare_cells(vector=True)
        pdf_bytes = self._composite_doc(layout).to_pdf()
        self.__bakedPdf__ = pdf_bytes
        return pdf_bytes

    
    def breakx(self, lo, hi, *, mark="slash", widths=None, gap=None):
        """Forward :meth:`kaxe.Plot.breakx` to every cell, including cells added later."""
        spec = ("breakx", lo, hi, mark, widths, gap)
        self._pending_axis_breaks.append(spec)
        self._forward_break(spec)
        return self

    def breaky(self, lo, hi, *, mark="slash", widths=None, gap=None):
        """Forward :meth:`kaxe.Plot.breaky` to every cell, including cells added later."""
        spec = ("breaky", lo, hi, mark, widths, gap)
        self._pending_axis_breaks.append(spec)
        self._forward_break(spec)
        return self

    def _forward_break(self, spec, plots=None):
        name, lo, hi, mark, widths, gap = spec
        if plots is None:
            plots = [plot for row in self.grid for plot in row]
        for plot in plots:
            fn = getattr(plot, name, None)
            if callable(fn):
                fn(lo, hi, mark=mark, widths=widths, gap=gap)

    def _forward_pending_breaks(self, plots):
        for spec in self._pending_axis_breaks:
            self._forward_break(spec, plots)

    def addRow(self, *row:list):
        """
        Adds a row of plots to the grid.

        Parameters
        ----------
        row : list
            A list of plots to be added as a row in the grid.

        """

        self.grid.append(row)
        self._forward_pending_breaks(row)


    def addColumn(self, *column:list):
        """
        Adds a column of plots to the grid.

        Parameters
        ----------
        column : list
            A list of plots to be added as a column in the grid.
        """

        for i, plot in enumerate(column):
            
            if i >= len(self.grid):
                self.grid.append([])

            self.grid[i].append(plot)
        self._forward_pending_breaks(column)

    
    def save(self, fname: Union[str, BytesIO], format: Optional[str] = None, *, project: Optional[str] = None):
        if project is not None:
            raise NotImplementedError(
                "Grid project files are not supported in .kaxe v1 (planned for a future release)"
            )
        fmt = infer_format(fname, format)

        if fmt == "svg":
            if self.__bakedSvg__ is not None:
                xml = self.__bakedSvg__
            else:
                xml = self.__bake_svg__()

            if fname is not None:
                if is_file_path(fname):
                    with open(fname, 'w', encoding='utf-8') as f:
                        f.write(xml)
                else:
                    fname.write(xml.encode('utf-8'))
            return

        if fmt == "pdf":
            if self.__bakedPdf__ is not None:
                pdf_bytes = self.__bakedPdf__
            else:
                pdf_bytes = self.__bake_pdf__()

            if fname is not None:
                if is_file_path(fname):
                    with open(fname, 'wb') as f:
                        f.write(pdf_bytes)
                else:
                    fname.write(pdf_bytes)
            return

        if self.__bakedImage__:
            if is_file_path(fname):
                self.__bakedImage__.save(fname)
            else:
                self.__bakedImage__.save(fname, format="png")
            return

        img = self.__bake__()

        if isinstance(fname, str):
            img.save(fname)
        else:
            img.save(fname, format="png")


    def id(self, plot_id: str):
        """Assign a persistent identifier to this grid for the Kaxe Viewer."""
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
            Identifier for this grid when sent to the Kaxe Viewer canvas.

        Examples
        --------
        >>> grid.show()
        >>> grid.show(id="my_grid_1")
        """
        if id is not None:
            self.plot_id = str(id)

        data = to_png_bytes(self)
        if is_notebook():
            display_png_bytes(data)
        elif try_show_in_viewer(
            data,
            title="Grid",
            plot_id=getattr(self, "plot_id", None),
        ):
            return
        else:
            Image.open(BytesIO(data)).show()

    def open(self, id: Optional[str] = None):
        """
        Show the current grid or stream to viewer (alias for show()).

        Examples
        --------
        >>> grid.open()
        >>> grid.open(id="my_grid_1")
        """
        return self.show(id=id)

    def _repr_png_(self):
        if not is_notebook():
            return None
        return to_png_bytes(self)

    def __repr__(self):
        cells = sum(len(row) for row in self.grid)
        return f"<Grid with {cells} cell(s)>"


    def getSize(self):
        if self.__bakedImage__:
            return self.__bakedImage__.size
        layout = self._prepare_cells(vector=False)
        return layout["size"]
