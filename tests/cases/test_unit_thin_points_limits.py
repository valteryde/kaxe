"""Small point limits and endpoint selection in kaxe.thin_points."""

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "src"))

import kaxe
from runner import unit


@unit()
def test_thin_points_one_keeps_first_in_input_order():
    assert kaxe.thin_points([9, 2, 5], [90, 20, 50], max_points=1) == ([9], [90])


@unit()
def test_thin_points_small_limits_after_filtering():
    x = [0, 9, 2, 5, 4]
    y = [0, 90, 20, 50, None]
    z = [math.nan, 900, 200, 500, 400]

    assert kaxe.thin_points(x, y, z, max_points=2) == ([9, 5], [90, 50], [900, 500])
    assert kaxe.thin_points(x, y, z, max_points=1) == ([9], [90], [900])


@unit()
def test_thin_points_one_with_at_most_one_valid_point():
    assert kaxe.thin_points([], [], max_points=1) == ([], [])
    assert kaxe.thin_points([1], [2], [math.nan], max_points=1) == ([], [], [])
    assert kaxe.thin_points([None, 1], [0, 2], max_points=1) == ([1], [2])


@unit()
def test_thin_points_uniform_indices_with_interior_samples():
    x = list(range(9))
    y = [10 * i for i in x]
    assert kaxe.thin_points(x, y, max_points=4) == ([0, 2, 5, 8], [0, 20, 50, 80])
