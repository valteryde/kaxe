"""Coordinate formats accepted by kaxe.Points."""

import kaxe
from runner import unit


@unit()
def test_points_accepts_xy_pairs():
    points = kaxe.Points([(2, 4), (1, 1)], connect=True, show_points=False)

    assert isinstance(points, kaxe.Points2D)
    assert list(zip(points.x, points.y)) == [(1, 1), (2, 4)]
    assert points.connect and not points.show_points


@unit()
def test_points_accepts_xyz_triples():
    rows = [(2, 4, 0), (1, 1, 5)]
    points = kaxe.Points(rows, size=7)

    assert isinstance(points, kaxe.Points3D)
    assert list(zip(points.x, points.y, points.z)) == rows
    assert points.size == 7


@unit()
def test_points_rejects_invalid_rows():
    for rows in ([], [1, 2, 3], [(1,)], [(1, 2, 3, 4)], [(1, 2), (3, 4, 5)]):
        try:
            kaxe.Points(rows)
        except ValueError as exc:
            assert "(x, y)" in str(exc) and "(x, y, z)" in str(exc)
            continue
        raise AssertionError(f"Expected invalid point rows to be rejected: {rows}")
