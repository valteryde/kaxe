"""Unit tests for terminal and notebook progress lines."""

import io
import re
import sys
from io import BytesIO
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "src"))

from runner import unit

_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def _plain(text):
    return _ANSI.sub("", text)


class _RecordingBar:
    def __init__(self):
        self.descriptions = []
        self.updates = 0
        self.closed = False

    def set_description(self, desc):
        self.descriptions.append(desc)

    def update(self, n=1):
        self.updates += n

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


def _small_plot():
    import kaxe

    plt = kaxe.Plot([-5, 5, -5, 5])
    plt.style(width=200, height=200, fontSize=20)
    plt.add(kaxe.Function2D(lambda x: x))
    return plt


@unit()
def test_progress_line_shows_bar_for_a_known_total():
    from rich.console import Console

    from kaxe.core.progress import _make_progress

    buf = io.StringIO()
    console = Console(file=buf, force_terminal=True, width=80, highlight=False)
    progress = _make_progress(False, console)
    progress.add_task("LogPlot", total=9, completed=4)
    console.print(progress.get_renderable())

    text = _plain(buf.getvalue())
    assert "kaxe" in text
    assert "4/9" in text
    assert "LogPlot" in text


@unit()
def test_progress_line_spins_without_a_fraction_while_baking():
    from rich.console import Console

    from kaxe.core.progress import _make_progress

    buf = io.StringIO()
    console = Console(file=buf, force_terminal=True, width=80, highlight=False)
    progress = _make_progress(True, console)
    progress.add_task("Baking Function2D", total=None)
    console.print(progress.get_renderable())

    text = _plain(buf.getvalue())
    assert "kaxe" in text
    assert "Baking Function2D" in text
    assert "/" not in text


@unit()
def test_deferred_rich_waits_for_the_timer():
    from kaxe.core.progress import _DeferredRich

    created = []

    class Live:
        def __init__(self, total, desc, indeterminate):
            self.total = total
            self.desc = desc
            self.indeterminate = indeterminate
            self.advances = []
            self.closed = False
            created.append(self)

        def update(self, n=1):
            self.advances.append(n)

        def set_description(self, desc):
            self.desc = desc

        def close(self):
            self.closed = True

    timer = {}

    def schedule(delay, callback):
        timer["delay"] = delay
        timer["callback"] = callback
        timer["cancelled"] = False

        def cancel():
            timer["cancelled"] = True

        return cancel

    bar = _DeferredRich(4, "Grid", 0.4, False, schedule=schedule, opener=Live)
    try:
        assert timer["delay"] == 0.4
        assert created == []
        bar.set_description("LogPlot")
        bar.update(1)
        assert created == []
        timer["callback"]()
        assert created[0].desc == "LogPlot"
        assert created[0].total == 4
        assert created[0].indeterminate is False
        assert created[0].advances == [1]
        bar.update(1)
        bar.set_description("Plot")
        assert created[0].advances == [1, 1]
        assert created[0].desc == "Plot"
    finally:
        bar.close()

    assert timer["cancelled"] is True
    assert created[0].closed is True
    timer["callback"]()
    assert len(created) == 1


@unit()
def test_deferred_rich_close_before_timer_skips_the_line():
    from kaxe.core.progress import _DeferredRich

    created = []
    timer = {}

    def schedule(delay, callback):
        timer["callback"] = callback
        timer["cancelled"] = False

        def cancel():
            timer["cancelled"] = True

        return cancel

    bar = _DeferredRich(2, "Baking", 0.4, True, schedule=schedule, opener=lambda *args: created.append(args))
    bar.close()
    timer["callback"]()
    assert timer["cancelled"] is True
    assert created == []


@unit()
def test_deferred_rich_skips_a_finished_job():
    from kaxe.core.progress import _DeferredRich

    created = []
    timer = {}

    def schedule(delay, callback):
        timer["callback"] = callback
        return lambda: None

    bar = _DeferredRich(2, "Decorating", 0.4, False, schedule=schedule, opener=lambda *args: created.append(args))
    bar.update(2)
    timer["callback"]()
    bar.close()
    assert created == []


@unit()
def test_make_progress_bar_uses_rich_on_a_tty():
    from kaxe.core import window as win
    from kaxe.core.progress import _DeferredRich, _NoProgress, make_progress_bar

    with mock.patch.object(win, "terminaltype", "terminal"), mock.patch(
        "kaxe.core.progress._stderr_is_terminal", return_value=False
    ):
        assert isinstance(make_progress_bar(True, 4, "Grid"), _NoProgress)

    with mock.patch.object(win, "terminaltype", "terminal"), mock.patch(
        "kaxe.core.progress._stderr_is_terminal", return_value=True
    ):
        bar = make_progress_bar(True, 4, "Grid")
        try:
            assert isinstance(bar, _DeferredRich)
        finally:
            bar.close()


@unit()
def test_make_progress_bar_skips_empty_work():
    from kaxe.core.progress import _NoProgress, make_progress_bar

    assert isinstance(make_progress_bar(True, 0, "Decorating"), _NoProgress)


@unit()
def test_default_show_progress_follows_the_terminal():
    from kaxe.core import window as win
    from kaxe.core.progress import default_show_progress

    with mock.patch.dict(win.settings, {"removeInfo": False}):
        with mock.patch.object(win, "terminaltype", "terminal"), mock.patch(
            "kaxe.core.progress._stderr_is_terminal", return_value=False
        ):
            assert default_show_progress() is False
        with mock.patch.object(win, "terminaltype", "terminal"), mock.patch(
            "kaxe.core.progress._stderr_is_terminal", return_value=True
        ):
            assert default_show_progress() is True
        with mock.patch.object(win, "terminaltype", "jupyter"), mock.patch(
            "kaxe.core.progress._stderr_is_terminal", return_value=False
        ):
            assert default_show_progress() is True

    with mock.patch.dict(win.settings, {"removeInfo": True}), mock.patch.object(
        win, "terminaltype", "terminal"
    ), mock.patch("kaxe.core.progress._stderr_is_terminal", return_value=True):
        assert default_show_progress() is False


@unit()
def test_bake_names_the_object_and_decorate_is_a_bar():
    plt = _small_plot()
    plt.showProgressBar = True
    bars = []

    def factory(*args, **kwargs):
        bar = _RecordingBar()
        bar.args = args
        bar.kwargs = kwargs
        bars.append(bar)
        return bar

    with mock.patch("kaxe.core.window.make_progress_bar", side_effect=factory):
        plt.save(BytesIO())

    assert bars[0].kwargs["indeterminate"] is True
    assert any("Function2D" in desc for desc in bars[0].descriptions)
    assert bars[0].closed is True
    assert bars[1].args[2] == "Decorating"
    assert bars[1].kwargs.get("indeterminate", False) is False
    assert bars[1].updates > 0
    assert bars[1].closed is True


@unit()
def test_grid_progress_counts_cells_and_names_them():
    import kaxe

    grid = kaxe.Grid()
    grid.style(width=240, height=160, fontSize=16)
    grid.showProgressBar = True
    left = _small_plot()
    right = _small_plot()
    grid.addRow(left, right)
    bar = _RecordingBar()

    with mock.patch("kaxe.plot.grid.make_progress_bar", return_value=bar) as factory:
        grid.save(BytesIO(), format="png")

    assert factory.call_args.args[1] == 2
    assert factory.call_args.args[2] == "Grid"
    assert bar.updates == 2
    assert bar.closed is True
    assert bar.descriptions == ["Plot", "Plot"]
    assert left.showProgressBar is False
    assert right.showProgressBar is False
