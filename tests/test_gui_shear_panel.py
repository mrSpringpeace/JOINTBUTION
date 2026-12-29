"""Offscreen fastener-shear panel. The window displays the view; it does not solve it."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QGroupBox, QLabel, QTableWidget, QTabWidget

from conftest import isolated_gui_preferences
from jointbution.core import (
    AssessmentApplicability,
    AssessmentCompleteness,
    AssessmentEvaluation,
    AssessmentVerdict,
    JointConfiguration,
)
from jointbution.gui.main_window import MainWindow
from jointbution.gui.presenter import FastenerShearRow
from jointbution.i18n import load_catalogs
from jointbution.io.project_json import save_nytx
from test_gui_shear_view import synthetic_shear_document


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
    """Accept the closeEvent discard guard so a dirty editor cannot hang the test."""

    window._confirm_discard = lambda: True
    window.close()


def _cell(table: QTableWidget, row: int, column: int) -> str:
    item = table.item(row, column)
    assert item is not None
    return item.text()


def test_catalogs_cover_every_panel_enum_and_known_shear_code() -> None:
    catalogs = load_catalogs()
    groups = (
        (AssessmentEvaluation, "gui.shear.evaluation."),
        (AssessmentApplicability, "gui.shear.applicability."),
        (AssessmentCompleteness, "gui.shear.completeness."),
        (AssessmentVerdict, "gui.shear.verdict."),
    )
    for enum_type, prefix in groups:
        members = tuple(enum_type)
        assert members
        for member in members:
            key = f"{prefix}{member.value}"
            english = catalogs["en"][key]
            czech = catalogs["cs"][key]
            assert english != ""
            assert czech != ""
            assert english != czech
    for code in ("ZERO_SHEAR_LOAD", "RIVET_OWNER_CLASSIC_METHOD"):
        key = f"gui.shear.warning.{code}"
        assert catalogs["en"][key] != ""
        assert catalogs["cs"][key] != ""
        assert catalogs["en"][key] != catalogs["cs"][key]
    for code in ("no_match", "ambiguous", "missing_project_input", "thread_minor_area"):
        key = f"gui.shear.missing.{code}"
        assert catalogs["en"][key] != ""
        assert catalogs["cs"][key] != ""
        assert catalogs["en"][key] != catalogs["cs"][key]
    assert catalogs["en"]["gui.shear.summary.assessed"] == "{completeness} — {verdict}"
    assert catalogs["cs"]["gui.shear.summary.assessed"] == "{completeness} — {verdict}"
    assert catalogs["cs"]["gui.shear.group.title"] == "Střih spojovacího prvku (NASA-STD-5020B)"
    assert catalogs["cs"]["gui.shear.column.plane"] == "Rovina"
    assert catalogs["cs"]["gui.shear.column.reserve_factor_tooltip"] == "Rezervní faktor RF"
    assert catalogs["cs"]["gui.shear.verdict.pass"] == "vyhovuje"
    assert catalogs["cs"]["gui.shear.verdict.fail"] == "nevyhovuje"
    assert catalogs["cs"]["gui.shear.evaluation.pass"] == "vyhovuje"
    assert catalogs["cs"]["gui.shear.evaluation.fail"] == "nevyhovuje"
    assert catalogs["cs"]["gui.shear.completeness.incomplete"] == "Neúplný"
    assert catalogs["cs"]["gui.shear.applicability.out_of_scope"] == "mimo rozsah"
    english_no_result = catalogs["en"]["gui.shear.summary.no_result"]
    czech_no_result = catalogs["cs"]["gui.shear.summary.no_result"]
    assert english_no_result != czech_no_result


def test_tooltip_localizes_known_codes_and_shows_unknown_codes_raw(
    qapp: QApplication,
    tmp_path: Path,
) -> None:
    window = _window(qapp, tmp_path)
    row = FastenerShearRow(
        fastener_id="F1",
        shear_plane_id="P1",
        configuration=JointConfiguration.SINGLE_SHEAR,
        thread_in_shear_plane=True,
        plane_load_n=1000.0,
        shear_area_mm2=None,
        fsu_mpa=None,
        allowable_load_n=None,
        reserve_factor=None,
        governing=False,
        applicability=AssessmentApplicability.APPLICABLE,
        evaluation=AssessmentEvaluation.NOT_EVALUATED,
        missing_inputs=(
            "fsu_allowable:no_match",
            "fsu_allowable:not_a_status",
            "thread_minor_area",
            "mystery_input",
        ),
        warnings=("ZERO_SHEAR_LOAD", "RIVET_OWNER_CLASSIC_METHOD", "NOT_A_CODE"),
    )
    english = window._shear_tooltip(row)
    assert "No matching Fsu allowable" in english
    assert "fsu_allowable:not_a_status" in english
    assert "Thread minor area" in english
    assert "mystery_input" in english
    assert "Zero shear load" in english
    assert "Rivet capacity uses the owner classic method" in english
    assert "NOT_A_CODE" in english
    assert "Thread in plane: yes" in english
    assert "Area [mm²]: \n" in english
    assert "Fsu [MPa]: \n" in english
    assert "Area [mm²]: 0" not in english

    window.set_locale("cs")
    czech = window._shear_tooltip(row)
    assert czech != english
    assert "Žádná shodná dovolená Fsu" in czech
    assert "Plocha malého průměru závitu" in czech
    assert "Nulové střihové zatížení" in czech
    assert "Únosnost nýtu zůstává klasickou metodou vlastníka" in czech
    assert "NOT_A_CODE" in czech
    assert "fsu_allowable:not_a_status" in czech
    assert "mystery_input" in czech
    _close(window)


def test_accepted_double_shear_then_edit_never_shows_a_stale_panel(
    qapp: QApplication,
    tmp_path: Path,
) -> None:
    window = _window(qapp, tmp_path)
    path = tmp_path / "double-shear.nytx"
    save_nytx(synthetic_shear_document(assessment="double"), path)
    window.open_path(path)
    shear = window.findChild(QTableWidget, "shear_check_table")
    summary = window.findChild(QLabel, "shear_check_summary")
    result_group = window.findChild(QGroupBox, "result_group")
    shear_group = window.findChild(QGroupBox, "shear_check_group")
    summary_group = window.findChild(QGroupBox, "summary_group")
    force_table = window.findChild(QTableWidget, "force_table")
    cs_action = window.findChild(QAction, "action_language_cs")
    en_action = window.findChild(QAction, "action_language_en")
    assert shear is not None
    assert summary is not None
    assert result_group is not None
    assert shear_group is not None
    assert summary_group is not None
    assert force_table is not None
    assert cs_action is not None
    assert en_action is not None
    # Forces and their identity share the first tab; the assessment is the second.
    tabs = window.findChild(QTabWidget, "right_tabs")
    assert tabs is not None
    assert tabs.widget(1) is shear_group.parentWidget()
    assert tabs.widget(0) is result_group.parentWidget()
    assert result_group.parentWidget() is summary_group.parentWidget()
    assert [tabs.tabText(index) for index in range(2)] == ["Forces", "Assessment (RF)"]
    assert tabs.currentIndex() == 0
    assert shear.rowCount() == 0
    assert summary.text() == "No accepted result"
    assert shear.editTriggers() == QTableWidget.EditTrigger.NoEditTriggers

    window.run_analysis()
    _settle(qapp, lambda: window.action_run.isEnabled() and shear.rowCount() == 11)
    assert summary.text() == (
        "Public: NASA shear + MIL/ECSS bearing: Incomplete — NOT EVALUATED"
    )
    assert shear_group.title() == "Joint checks"
    english_status = _cell(shear, 0, 5)
    english_load = _cell(shear, 0, 2)
    assert english_load == _cell(shear, 1, 2)
    assert english_load != ""
    first_rf = shear.item(0, 4)
    second_rf = shear.item(1, 4)
    assert first_rf is not None
    assert second_rf is not None
    assert first_rf.font().bold() is True
    assert second_rf.font().bold() is False
    assert len(first_rf.text().split(".")[1]) == 3
    assert len(second_rf.text().split(".")[1]) == 3
    assert "symmetric double shear" in first_rf.toolTip()
    assert "Thread in plane: no" in first_rf.toolTip()

    cs_action.trigger()
    _settle(qapp)
    assert shear.rowCount() == 11
    assert summary.text() == (
        "Veřejná: střih NASA + otlačení MIL/ECSS: Neúplný — nevyhodnoceno"
    )
    assert summary.text() != (
        "Public: NASA shear + MIL/ECSS bearing: Incomplete — NOT EVALUATED"
    )
    assert _cell(shear, 0, 5) != english_status
    assert _cell(shear, 0, 2) == english_load
    assert _cell(shear, 1, 2) == english_load
    assert shear_group.title() == "Posudek spoje"
    en_action.trigger()
    _settle(qapp)
    assert summary.text() == (
        "Public: NASA shear + MIL/ECSS bearing: Incomplete — NOT EVALUATED"
    )
    assert shear.rowCount() == 11

    gate = threading.Event()
    window.solve_gate = gate
    window.run_analysis()
    force = force_table.item(0, 1)
    assert force is not None
    force.setText("11000")
    _settle(qapp)
    assert window.session.result is None
    assert shear.rowCount() == 0
    assert summary.text() == "No accepted result"
    gate.set()
    _settle(qapp, lambda: window.action_run.isEnabled())
    assert window.session.result is None
    assert shear.rowCount() == 0
    assert summary.text() == "No accepted result"
    assert "PASS" not in summary.text()
    _close(window)


def test_missing_allowable_leaves_the_reserve_factor_cell_empty(
    qapp: QApplication,
    tmp_path: Path,
) -> None:
    window = _window(qapp, tmp_path)
    path = tmp_path / "missing-fsu.nytx"
    save_nytx(synthetic_shear_document(with_fsu=False), path)
    window.open_path(path)
    shear = window.findChild(QTableWidget, "shear_check_table")
    summary = window.findChild(QLabel, "shear_check_summary")
    assert shear is not None
    assert summary is not None
    window.run_analysis()
    _settle(qapp, lambda: window.action_run.isEnabled() and shear.rowCount() == 7)
    assert summary.text() == (
        "Public: NASA shear + MIL/ECSS bearing: Incomplete — NOT EVALUATED"
    )
    reserve_factor = _cell(shear, 0, 4)
    allowable = _cell(shear, 0, 3)
    assert reserve_factor == ""
    assert allowable == ""
    for forbidden in ("0", "0.000", "inf", "∞"):
        assert reserve_factor != forbidden
        assert allowable != forbidden
    assert _cell(shear, 0, 2) != ""
    assert _cell(shear, 0, 5) == "Not evaluated"
    _close(window)
