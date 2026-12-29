"""The main window shows every required check row from the joint view."""

from __future__ import annotations

import os
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QGroupBox, QLabel, QTableWidget

from conftest import isolated_gui_preferences
from jointbution.core import AssessmentCheckKind
from jointbution.gui.main_window import MainWindow
from jointbution.gui.presenter import joint_assessment_view
from jointbution.i18n import translate
from jointbution.io.project_json import save_nytx
from test_gui_shear_view import synthetic_shear_document

_EMPTY_RF = ("",)
_FORBIDDEN_RF = ("0", "0.000", "inf", "∞")


def _settle(qapp: QApplication, predicate: object | None = None, timeout_ms: int = 8000) -> None:
    deadline = time.monotonic() + timeout_ms / 1000.0
    while True:
        qapp.processEvents()
        if predicate is None or (callable(predicate) and predicate()):
            return
        if time.monotonic() > deadline:
            raise AssertionError("Timed out waiting for GUI events.")


def _window(qapp: QApplication, tmp_path: Path) -> MainWindow:
    qapp.setStyle("Fusion")
    return MainWindow(preferences=isolated_gui_preferences(tmp_path))


def _close(window: MainWindow) -> None:
    window._confirm_discard = lambda: True
    window.close()


def _cell(table: QTableWidget, row: int, column: int) -> str:
    item = table.item(row, column)
    assert item is not None
    return item.text()


def test_accepted_run_matches_the_view_and_an_edit_clears_it(
    qapp: QApplication,
    tmp_path: Path,
) -> None:
    window = _window(qapp, tmp_path)
    path = tmp_path / "public-joint.nytx"
    save_nytx(synthetic_shear_document(), path)
    window.open_path(path)
    table = window.findChild(QTableWidget, "shear_check_table")
    summary = window.findChild(QLabel, "shear_check_summary")
    group = window.findChild(QGroupBox, "shear_check_group")
    force_table = window.findChild(QTableWidget, "force_table")
    assert table is not None and summary is not None and group is not None
    assert force_table is not None
    assert table.rowCount() == 0
    assert summary.text() == "No accepted result"

    window.run_analysis()
    _settle(qapp, lambda: window.action_run.isEnabled() and window.session.result is not None)
    view = joint_assessment_view(window.session.document, window.session.result)
    assert table.rowCount() == len(view.rows)
    assert any(row.kind is AssessmentCheckKind.MEMBER_BEARING for row in view.rows)
    assert group.title() == "Joint checks"
    bearing_text = translate("en", "gui.joint.kind.member_bearing")
    bearing_rows = [
        index for index in range(table.rowCount()) if _cell(table, index, 0) == bearing_text
    ]
    assert bearing_rows
    for index in bearing_rows:
        reserve_factor = _cell(table, index, 4)
        assert reserve_factor in _EMPTY_RF
        for forbidden in _FORBIDDEN_RF:
            assert reserve_factor != forbidden
        tooltip = table.item(index, 4)
        assert tooltip is not None
        assert "Edge distance is not stated" in tooltip.toolTip()
        assert "inf" not in tooltip.toolTip()
        assert "∞" not in reserve_factor

    english_summary = summary.text()
    english_status = _cell(table, 0, 5)
    english_rows = table.rowCount()
    window.set_locale("cs")
    _settle(qapp)
    assert table.rowCount() == english_rows
    assert summary.text() != english_summary
    assert _cell(table, 0, 5) != english_status
    assert group.title() == "Posudek spoje"
    czech_bearing = translate("cs", "gui.joint.kind.member_bearing")
    czech_rows = [
        index for index in range(table.rowCount()) if _cell(table, index, 0) == czech_bearing
    ]
    assert czech_rows == bearing_rows
    czech_item = table.item(bearing_rows[0], 4)
    assert czech_item is not None
    czech_tooltip = czech_item.toolTip()
    assert "Vzdálenost od okraje není zadána" in czech_tooltip
    window.set_locale("en")
    _settle(qapp)
    english_item = table.item(bearing_rows[0], 4)
    assert english_item is not None
    assert english_item.toolTip() != czech_tooltip
    assert "Edge distance is not stated" in english_item.toolTip()

    force = force_table.item(0, 1)
    assert force is not None
    force.setText("11000")
    _settle(qapp)
    assert window.session.result is None
    assert table.rowCount() == 0
    assert summary.text() == "No accepted result"
    assert "PASS" not in summary.text()
    _close(window)
