"""Scale numbers and fastener dimensions on the joint canvas."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from jointbution.gui.canvas import CanvasFastener, CanvasForce, JointCanvas
from jointbution.gui.canvas_scale import (
    dimension_rows,
    grid_step,
    millimetres,
    rows,
    tick_values,
)


def _width(text: str) -> float:
    return 7.0 * len(text)


@pytest.mark.parametrize(
    ("pixels_per_mm", "step"),
    [(56.0, 1.0), (55.0, 2.0), (20.0, 5.0), (8.0, 10.0), (0.5, 200.0), (600.0, 0.1)],
)
def test_grid_step_is_round_and_leaves_room(pixels_per_mm: float, step: float) -> None:
    assert grid_step(pixels_per_mm) == pytest.approx(step)
    assert grid_step(pixels_per_mm) * pixels_per_mm >= 56.0 - 1e-9


def test_ticks_are_multiples_of_the_step_inside_the_range() -> None:
    assert tick_values(-12.0, 21.0, 10.0) == [-10.0, 0.0, 10.0, 20.0]
    assert tick_values(-0.1, 0.35, 0.1) == [-0.1, 0.0, 0.1, 0.2, 0.3]


def test_numbers_have_no_trailing_zeros() -> None:
    assert [millimetres(value) for value in (25.0, 12.5, 6.35, 100.0, -0.0, 1 / 3)] == [
        "25",
        "12.5",
        "6.35",
        "100",
        "0",
        "0.333",
    ]


def test_equal_coordinates_are_one_row() -> None:
    assert rows([10.0, -10.0, 10.0 + 1e-9, -10.0]) == [-10.0, 10.0]


def test_uneven_pitch_gives_the_chain_and_the_total() -> None:
    assert dimension_rows([0.0, 20.0, 50.0, 0.0], 10.0, _width) == [
        [(0.0, 20.0, "20"), (20.0, 50.0, "30")],
        [(0.0, 50.0, "50")],
    ]


def test_two_rows_need_only_one_dimension() -> None:
    assert dimension_rows([-25.0, 25.0, 25.0], 4.0, _width) == [[(-25.0, 25.0, "50")]]


def test_one_row_has_no_dimension() -> None:
    assert dimension_rows([5.0, 5.0], 4.0, _width) == []


def test_crowded_chain_leaves_only_the_total() -> None:
    crowded = dimension_rows([0.0, 1.0, 50.0], 10.0, _width)
    assert crowded == [[(0.0, 50.0, "50")]]
    assert len(dimension_rows([0.0, 1.0, 50.0], 40.0, _width)) == 2


def test_fitted_view_keeps_the_dimensions_beside_the_scale(qapp: QApplication) -> None:
    canvas = JointCanvas()
    fasteners = tuple(
        CanvasFastener(f"F{index}", x, y)
        for index, (x, y) in enumerate(((-25.0, 25.0), (25.0, 25.0), (25.0, 0.0), (-25.0, -25.0)))
    )
    canvas.set_scene_data(fasteners, (CanvasForce("L1", 0.0, -100.0, 60.0, 0.0),), ())
    canvas.resize(700, 600)
    canvas.show()
    qapp.processEvents()
    corner = canvas.view_point(-25.0, -25.0)
    radius_px = canvas.fastener_radius_mm() * canvas.transform().m11()
    # Two rows of dimensions, 30 px and 50 px outside the fastener circle.
    assert corner.x() - radius_px - 50.0 > 40.0
    assert corner.y() + radius_px + 50.0 < canvas.viewport().height() - 20.0
    right = canvas.view_point(60.0, 25.0)
    assert right.x() < canvas.viewport().width()
    assert right.y() > 0.0
    canvas.close()


def test_scale_follows_the_zoom(qapp: QApplication) -> None:
    canvas = JointCanvas()
    canvas.set_scene_data(
        (CanvasFastener("F1", 0.0, 0.0), CanvasFastener("F2", 50.0, 40.0)), (), ()
    )
    canvas.resize(700, 600)
    canvas.show()
    qapp.processEvents()
    fitted = grid_step(canvas.transform().m11())
    before = canvas.grab().toImage()
    canvas._user_view = True
    canvas.scale(6.0, 6.0)
    qapp.processEvents()
    assert grid_step(canvas.transform().m11()) < fitted
    assert canvas.grab().toImage() != before
    canvas.close()
