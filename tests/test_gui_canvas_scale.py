"""Scale numbers, load names and coordinates on the joint canvas."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QAction, QColor, QPainterPath
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsLineItem,
    QGraphicsPathItem,
    QGraphicsSimpleTextItem,
    QTableWidget,
    QToolBar,
)

from conftest import isolated_gui_preferences
from jointbution.gui.canvas import (
    CanvasFastener,
    CanvasForce,
    CanvasMoment,
    CanvasResultArrow,
    JointCanvas,
)
from jointbution.gui.canvas_scale import drawn_size, grid_step, millimetres, tick_values
from jointbution.gui.main_window import MainWindow
from jointbution.gui.theme import GREY_COLORS

CORNERS = (
    CanvasFastener("F1", -25.0, 25.0),
    CanvasFastener("F2", 25.0, 25.0),
    CanvasFastener("F3", -25.0, -25.0),
    CanvasFastener("F4", 25.0, -12.5),
)


def _labels(canvas: JointCanvas) -> dict[str, QRectF]:
    """Text of every label with its place in viewport pixels."""

    view = canvas.viewportTransform()
    return {
        item.text(): item.deviceTransform(view).mapRect(item.boundingRect())
        for item in canvas.scene().items()
        if isinstance(item, QGraphicsSimpleTextItem)
    }


def _shown(qapp: QApplication, *forces: CanvasForce, coordinates: bool = False) -> JointCanvas:
    canvas = JointCanvas()
    canvas.set_scene_data(CORNERS, forces, ())
    canvas.set_show_coordinates(coordinates)
    canvas.resize(500, 450)
    canvas.show()
    qapp.processEvents()
    return canvas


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


def test_scale_follows_the_zoom(qapp: QApplication) -> None:
    canvas = _shown(qapp)
    fitted = grid_step(canvas.transform().m11())
    before = canvas.grab().toImage()
    canvas._user_view = True
    canvas.scale(6.0, 6.0)
    qapp.processEvents()
    assert grid_step(canvas.transform().m11()) < fitted
    assert canvas.grab().toImage() != before
    canvas.close()


def test_loads_have_names_and_a_zero_load_has_none(qapp: QApplication) -> None:
    canvas = _shown(
        qapp, CanvasForce("L1", 0.0, -100.0, 40.0, 0.0), CanvasForce("L2", 0.0, 0.0, 0.0, 0.0)
    )
    labels = _labels(canvas)
    assert set(labels) == {"+X", "+Y", "F1", "F2", "F3", "F4", "L1"}
    # The load points down, so its name stands above the point where it acts.
    start = canvas.view_point(40.0, 0.0)
    assert labels["L1"].bottom() < start.y()
    assert labels["L1"].center().x() == pytest.approx(start.x(), abs=1.0)
    canvas.close()


@pytest.mark.parametrize(
    ("fx", "fy"), [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (1, -1)]
)
@pytest.mark.parametrize("coordinates", [False, True])
def test_load_on_a_fastener_does_not_cover_its_name(
    qapp: QApplication, fx: int, fy: int, coordinates: bool
) -> None:
    canvas = _shown(
        qapp, CanvasForce("L1", 100.0 * fx, 100.0 * fy, 25.0, 25.0), coordinates=coordinates
    )
    labels = _labels(canvas)
    load = next(rect for text, rect in labels.items() if text.startswith("L1"))
    fastener = next(rect for text, rect in labels.items() if text.startswith("F2"))
    assert not load.intersects(fastener)
    canvas.close()


def test_coordinates_are_shown_on_request_and_fit_in_the_view(qapp: QApplication) -> None:
    load = CanvasForce("L1", 100.0, 0.0, -33.333333, 0.0)
    canvas = _shown(qapp, load, coordinates=True)
    labels = _labels(canvas)
    assert set(labels) == {
        "+X",
        "+Y",
        "F1\n[-25; 25]",
        "F2\n[25; 25]",
        "F3\n[-25; -25]",
        "F4\n[25; -12.5]",
        "L1\n[-33.333; 0]",
    }
    inside = QRectF(canvas.viewport().rect()).adjusted(40.0, 0.0, 0.0, -20.0)
    assert all(inside.contains(rect) for rect in labels.values())
    canvas.set_show_coordinates(False)
    assert "L1" in _labels(canvas)
    canvas.close()


def test_coordinates_keep_a_zoomed_view(qapp: QApplication) -> None:
    canvas = _shown(qapp)
    canvas._user_view = True
    canvas.scale(3.0, 3.0)
    zoomed = canvas.transform()
    canvas.set_show_coordinates(True)
    assert canvas.transform() == zoomed
    canvas.close()


def test_toolbar_button_switches_the_coordinates(qapp: QApplication, tmp_path: Path) -> None:
    window = MainWindow(preferences=isolated_gui_preferences(tmp_path))
    action = window.findChild(QAction, "action_coordinates")
    toolbar = window.findChild(QToolBar, "main_toolbar")
    assert action is not None
    assert toolbar is not None
    assert action in toolbar.actions()
    assert action.text() == "Show coordinates"
    assert not action.isChecked()
    window.canvas.set_scene_data(CORNERS, (), ())
    action.trigger()
    assert "F1\n[-25; 25]" in _labels(window.canvas)
    action.trigger()
    assert "F1" in _labels(window.canvas)
    window._confirm_discard = lambda: True
    window.close()


def test_symbol_size_stays_between_its_limits_and_keeps_the_order() -> None:
    sizes = [drawn_size(value, 88000.0, 8.0, 22.0) for value in (36.0, 4400.0, 44000.0, 88000.0)]
    assert sizes[0] == pytest.approx(8.0, abs=0.01)
    assert sizes[2] == pytest.approx(15.0)
    assert sizes[-1] == pytest.approx(22.0)
    assert sizes == sorted(sizes)
    assert drawn_size(0.0, 88000.0, 8.0, 22.0) == 0.0


def _arrow_lengths(canvas: JointCanvas, color: str) -> list[float]:
    """Shaft lengths in model mm, shortest first."""

    return sorted(
        item.line().length()
        for item in canvas.scene().items()
        if isinstance(item, QGraphicsLineItem) and item.pen().color() == QColor(color)
    )


def test_small_force_beside_a_large_one_is_visible(qapp: QApplication) -> None:
    canvas = _shown(
        qapp,
        CanvasForce("L001", 20.0, 30.0, 0.0, 0.0),
        CanvasForce("L002", 1500.0, 88000.0, -50.0, 20.0),
    )
    small, large = _arrow_lengths(canvas, GREY_COLORS.force)
    assert small > 2.0 * canvas.fastener_radius_mm()
    assert 2.0 < large / small < 3.0
    canvas.close()


def test_rounding_noise_of_the_solver_is_not_drawn(qapp: QApplication) -> None:
    canvas = JointCanvas()
    results = (
        CanvasResultArrow("F1", -25.0, 25.0, 1000.0, 0.0),
        CanvasResultArrow("F2", 25.0, 25.0, 1.0e-10, 0.0),
    )
    canvas.set_scene_data(CORNERS, (), results)
    assert len(_arrow_lengths(canvas, GREY_COLORS.result)) == 1
    canvas.close()


def _moment_arcs(canvas: JointCanvas) -> list[QPainterPath]:
    paths = [item.path() for item in canvas.scene().items() if isinstance(item, QGraphicsPathItem)]
    return sorted(paths, key=lambda path: path.boundingRect().height())


@pytest.mark.parametrize("sign", [1.0, -1.0])
def test_positive_moment_turns_counter_clockwise(qapp: QApplication, sign: float) -> None:
    canvas = JointCanvas()
    canvas.set_scene_data(CORNERS, (), (), (CanvasMoment("M1", sign * 5000.0),))
    (arc,) = _moment_arcs(canvas)
    before = arc.pointAtPercent(0.49)
    after = arc.pointAtPercent(0.51)
    # Scene y points down, so the sign of the cross product is reversed.
    turn = -(before.x() * after.y() - before.y() * after.x())
    assert turn * sign > 0.0
    assert "M1" in _labels(canvas)
    canvas.close()


def test_moments_have_limits_and_separate_arcs(qapp: QApplication) -> None:
    canvas = JointCanvas()
    moments = (
        CanvasMoment("M1", 1.0e6),
        CanvasMoment("M2", -1.0),
        CanvasMoment("M3", 1.0e6),
        CanvasMoment("M4", 0.0),
    )
    canvas.set_scene_data(CORNERS, (), (), moments)
    small, middle, large = (arc.boundingRect().height() for arc in _moment_arcs(canvas))
    assert small > 4.0 * canvas.fastener_radius_mm()
    assert small < middle < large < 3.0 * small
    labels = _labels(canvas)
    assert "M4" not in labels
    assert not labels["M1"].intersects(labels["M2"])
    assert not labels["M1"].intersects(labels["M3"])
    canvas.close()


def test_moment_from_the_table_reaches_the_canvas(qapp: QApplication, tmp_path: Path) -> None:
    window = MainWindow(preferences=isolated_gui_preferences(tmp_path))
    table = window.findChild(QTableWidget, "moment_table")
    assert table is not None
    if table.rowCount() == 0:
        window.add_moment()
    name = table.item(0, 0)
    value = table.item(0, 1)
    assert name is not None
    assert value is not None
    load_id = name.text()
    assert load_id not in _labels(window.canvas)
    value.setText("5000")
    assert load_id in _labels(window.canvas)
    assert len(_moment_arcs(window.canvas)) == 1
    window._confirm_discard = lambda: True
    window.close()
