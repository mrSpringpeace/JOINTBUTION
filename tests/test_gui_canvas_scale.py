"""Scale numbers, load names and coordinates on the joint canvas."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QGraphicsSimpleTextItem, QToolBar

from conftest import isolated_gui_preferences
from jointbution.gui.canvas import CanvasFastener, CanvasForce, JointCanvas
from jointbution.gui.canvas_scale import grid_step, millimetres, tick_values
from jointbution.gui.main_window import MainWindow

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
