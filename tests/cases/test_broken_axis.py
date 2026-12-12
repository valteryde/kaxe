"""Visual and smoke tests for broken axes."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import kaxe
from runner import sanity, smoke, unit

OUTPUT = Path(__file__).resolve().parent.parent / "output"
OUTPUT.mkdir(parents=True, exist_ok=True)


def _series():
    # Left lobe and a short right plateau, with a quiet mid stretch to cut.
    xs = [i / 20 for i in range(0, 25)] + [1.85, 1.9, 1.95, 2.0]
    ys = [math_sin_boost(x) for x in xs]
    return xs, ys


def math_sin_boost(x):
    if x <= 1.2:
        return 10 + 40 * (x / 1.2) + 5 * __import__("math").sin(18 * x)
    if x < 1.8:
        return 50
    return 52


@smoke()
@sanity()
def test_broken_axis_slash():
    xs, ys = _series()
    plot = kaxe.BoxedPlot([0, 2, 0, 60])
    plot.breakx(1.2, 1.8, mark="slash")
    plot.add(kaxe.Points2D(xs, ys, connect=True, show_points=False, color="#0072B2"))
    plot.title("Time [s]", "Pressure [bar]")
    plot.theme(kaxe.Themes.A4Mini)
    return plot


@smoke()
@sanity()
def test_broken_axis_wave():
    xs, ys = _series()
    plot = kaxe.BoxedPlot([0, 2, 0, 60])
    plot.breakx(1.2, 1.8, mark="wave")
    plot.add(kaxe.Points2D(xs, ys, connect=True, show_points=False, color="#D55E00"))
    plot.title("Time [s]", "Pressure [bar]")
    plot.theme(kaxe.Themes.A4Mini)
    return plot


@smoke()
@sanity()
def test_broken_axis_y_slash():
    plot = kaxe.BoxedPlot([0, 5, -20, 20])
    plot.breaky(-5, 5, mark="slash")
    plot.add(kaxe.Function2D(lambda x: 15 if x < 2.5 else -15))
    plot.theme(kaxe.Themes.A4Mini)
    return plot


@smoke()
@sanity()
def test_broken_axis_grid_forward():
    top = kaxe.BoxedPlot([0, 2, 100, 250])
    bot = kaxe.BoxedPlot([0, 2, -50, 50])
    xs = [0, 0.5, 1.0, 1.2, 1.9, 2.0]
    top.add(kaxe.Points2D(xs, [160, 180, 210, 230, 247, 247], connect=True, show_points=False))
    bot.add(kaxe.Points2D(xs, [0, 20, -30, 10, 0, 0], connect=True, show_points=False))
    grid = kaxe.Grid()
    grid.addColumn(top, bot)
    grid.breakx(1.2, 1.8, mark="wave")
    grid.style(width=2000, height=1600)
    return grid


@unit()
def test_broken_axis_project_roundtrip():
    plot = kaxe.BoxedPlot([0, 2, 0, 10])
    plot.breakx(1.2, 1.8, mark="wave", widths=(3, 1), gap=0.06)
    plot.breaky(3, 5, mark="slash")
    path = OUTPUT / "broken_axis_roundtrip.kaxe"
    kaxe.save_project(plot, path)
    loaded = kaxe.load_project(path)
    assert len(loaded._breaks_x) == 1
    assert loaded._breaks_x[0].mark == "wave"
    assert loaded._breaks_x[0].lo == 1.2
    assert loaded._breaks_x[0].hi == 1.8
    assert loaded._breaks_x[0].widths == (3.0, 1.0)
    assert loaded._breaks_y[0].mark == "slash"
