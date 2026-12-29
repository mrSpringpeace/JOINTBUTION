"""Offscreen allowables dialog: policy, import, remove, i18n and main window."""

from __future__ import annotations

import os
import threading
import time
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QTableWidget,
)

from conftest import isolated_gui_preferences
from jointbution.core import (
    AllowableBasisMode,
    AllowableMatchStatus,
    AllowableProperty,
    AllowableRejectionReason,
    AllowableSubjectKind,
    AssessmentCheckSet,
    AssessmentSettings,
    StatisticalBasis,
)
from jointbution.gui.allowables_dialog import AllowablesDialog
from jointbution.gui.main_window import MainWindow
from jointbution.gui.presenter import EditorSession, GuiError
from jointbution.i18n import load_catalogs, translate
from jointbution.io import dumps_allowable_library
from test_allowable_matching import _member_fbru, _two_layer


def _en(key: str, **values: object) -> str:
    return translate("en", key, **values)


def _cs(key: str, **values: object) -> str:
    return translate("cs", key, **values)


def _window(qapp: QApplication, tmp_path: Path, ini_name: str = "ui-preferences.ini") -> MainWindow:
    qapp.setStyle("Fusion")
    return MainWindow(preferences=isolated_gui_preferences(tmp_path, ini_name))


def _close(window: MainWindow) -> None:
    window._confirm_discard = lambda: True
    window.close()


def _settle(qapp: QApplication, predicate: object, timeout_ms: int = 8000) -> None:
    deadline = time.monotonic() + timeout_ms / 1000.0
    while True:
        qapp.processEvents()
        if callable(predicate) and predicate():
            return
        if time.monotonic() > deadline:
            raise AssertionError("Timed out waiting for GUI events.")


def _write_library(path: Path, allowable_id: str = "fbru-1") -> None:
    path.write_text(
        dumps_allowable_library(
            "synthetic-lib-dialog",
            "r1",
            (_member_fbru(allowable_id),),
        ),
        encoding="utf-8",
        newline="\n",
    )


def _child(parent: object, kind: type, name: str) -> object:
    widget = parent.findChild(kind, name)  # type: ignore[attr-defined]
    assert widget is not None
    return widget


def _column_text(table: QTableWidget, column: int) -> list[str]:
    values: list[str] = []
    for row in range(table.rowCount()):
        item = table.item(row, column)
        assert item is not None
        values.append(item.text())
    return values


def test_placeholder_basis_apply_is_localized_and_changes_nothing(qapp: QApplication) -> None:
    session = EditorSession()
    revision = session.document.input_revision
    original = session.document
    dialog = AllowablesDialog(session, translator=_en)
    dialog.show()
    qapp.processEvents()
    single = _child(dialog, QRadioButton, "allowables_mode_single_value")
    statistical = _child(dialog, QRadioButton, "allowables_mode_statistical_basis")
    combo = _child(dialog, QComboBox, "allowables_required_basis")
    error = _child(dialog, QLabel, "allowables_error_label")
    assert isinstance(single, QRadioButton)
    assert isinstance(statistical, QRadioButton)
    assert isinstance(combo, QComboBox)
    assert isinstance(error, QLabel)
    assert single.isChecked() is True
    assert statistical.isChecked() is False
    assert combo.isEnabled() is False
    assert error.isVisible() is False
    assert combo.itemText(0) == _en("gui.allowables.placeholder.basis")
    assert combo.itemData(0) is None

    statistical.setChecked(True)
    qapp.processEvents()
    assert combo.isEnabled() is True
    assert combo.currentIndex() == 0
    assert combo.currentData() is None

    apply_button = _child(dialog, QPushButton, "allowables_apply_policy")
    assert isinstance(apply_button, QPushButton)
    apply_button.click()
    qapp.processEvents()
    assert error.isVisible() is True
    assert error.text() == _en("gui.allowables.error.MISSING_REQUIRED_STATISTICAL_BASIS")
    assert session.document is original
    assert session.document.input_revision == revision
    assert session.dirty is False
    assert session.document.assessment_settings == AssessmentSettings(
        AllowableBasisMode.SINGLE_VALUE,
        None,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
    )

    dialog._show_error(GuiError("NOT_A_REAL_CODE", "hidden detail"))
    assert error.text() == _en("gui.allowables.error.unknown", code="NOT_A_REAL_CODE")
    assert "hidden detail" not in error.text()
    dialog.close()
    qapp.processEvents()
    assert session.document is original
    dialog.reject()


def test_import_adds_one_snapshot_row_and_cancel_changes_nothing(
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    library = tmp_path / "synthetic-import.json"
    _write_library(library)
    session = EditorSession()
    dialog = AllowablesDialog(session, translator=_en)
    table = _child(dialog, QTableWidget, "allowables_snapshot_table")
    assert isinstance(table, QTableWidget)
    import_button = _child(dialog, QPushButton, "allowables_import")
    assert isinstance(import_button, QPushButton)
    filters: list[str] = []

    def fake_open(*args: object, **_kwargs: object) -> tuple[str, str]:
        file_filter = str(args[3])
        filters.append(file_filter)
        return str(library), file_filter

    monkeypatch.setattr(QFileDialog, "getOpenFileName", fake_open)
    import_button.click()
    qapp.processEvents()
    assert filters
    assert "*.json" in filters[0]
    assert table.rowCount() == 1
    assert _column_text(table, 0) == ["SNAP001"]
    assert session.document.input_revision == 1
    assert len(session.document.embedded_library_snapshots) == 1

    revision = session.document.input_revision
    kept = session.document
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_args, **_kwargs: ("", ""))
    import_button.click()
    qapp.processEvents()
    assert table.rowCount() == 1
    assert session.document is kept
    assert session.document.input_revision == revision
    dialog.close()


def test_remove_requires_yes_and_selection(
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    library = tmp_path / "synthetic-remove.json"
    _write_library(library)
    session = EditorSession()
    session.embed_allowable_library(library, "SNAP001")
    dialog = AllowablesDialog(session, translator=_en)
    table = _child(dialog, QTableWidget, "allowables_snapshot_table")
    remove = _child(dialog, QPushButton, "allowables_remove")
    assert isinstance(table, QTableWidget)
    assert isinstance(remove, QPushButton)
    assert table.rowCount() == 1
    answers = iter(
        (
            int(QMessageBox.StandardButton.No),
            int(QMessageBox.StandardButton.Yes),
        )
    )
    calls: list[QMessageBox] = []

    def fake_exec(box: QMessageBox) -> int:
        calls.append(box)
        no_button = box.button(QMessageBox.StandardButton.No)
        assert no_button is not None
        assert box.defaultButton() is no_button
        return next(answers)

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    remove.click()
    qapp.processEvents()
    assert calls == []
    assert table.rowCount() == 1
    assert session.document.input_revision == 1

    table.selectRow(0)
    remove.click()
    qapp.processEvents()
    assert len(calls) == 1
    assert table.rowCount() == 1
    assert session.document.embedded_library_snapshots[0].snapshot_id == "SNAP001"
    assert session.document.input_revision == 1

    table.selectRow(0)
    remove.click()
    qapp.processEvents()
    assert len(calls) == 2
    assert table.rowCount() == 0
    assert session.document.embedded_library_snapshots == ()
    assert session.document.input_revision == 2
    dialog.close()


def test_match_table_localizes_status_and_empty_state_without_topology(
    qapp: QApplication,
    tmp_path: Path,
) -> None:
    en_session = EditorSession()
    cs_session = EditorSession()
    en_session._document = replace(en_session.document, assessment_input=_two_layer())
    cs_session._document = replace(cs_session.document, assessment_input=_two_layer())
    en_library = tmp_path / "en-fbru.json"
    cs_library = tmp_path / "cs-fbru.json"
    _write_library(en_library)
    _write_library(cs_library, "fbru-cs")
    en_session.embed_allowable_library(en_library, "SNAP001")
    cs_session.embed_allowable_library(cs_library, "SNAP001")
    en_dialog = AllowablesDialog(en_session, translator=_en)
    cs_dialog = AllowablesDialog(cs_session, translator=_cs)
    en_dialog.show()
    cs_dialog.show()
    qapp.processEvents()
    en_table = _child(en_dialog, QTableWidget, "allowables_match_table")
    cs_table = _child(cs_dialog, QTableWidget, "allowables_match_table")
    assert isinstance(en_table, QTableWidget)
    assert isinstance(cs_table, QTableWidget)
    assert en_table.rowCount() == cs_table.rowCount()
    assert en_table.rowCount() > 0
    assert _column_text(en_table, 1) == _column_text(cs_table, 1)
    assert _column_text(en_table, 3) != _column_text(cs_table, 3)
    assert _en("gui.allowables.status.matched") in _column_text(en_table, 3)
    assert _cs("gui.allowables.status.matched") in _column_text(cs_table, 3)
    en_empty = _child(en_dialog, QLabel, "allowables_match_empty")
    assert isinstance(en_empty, QLabel)
    assert en_empty.isVisible() is False

    bare = EditorSession()
    bare_library = tmp_path / "bare.json"
    _write_library(bare_library, "fbru-bare")
    bare.embed_allowable_library(bare_library, "SNAP001")
    bare_dialog = AllowablesDialog(bare, translator=_en)
    bare_dialog.show()
    qapp.processEvents()
    empty = _child(bare_dialog, QLabel, "allowables_match_empty")
    bare_table = _child(bare_dialog, QTableWidget, "allowables_match_table")
    assert isinstance(empty, QLabel)
    assert isinstance(bare_table, QTableWidget)
    assert empty.isVisible() is True
    assert empty.text() == _en("gui.allowables.match.empty_no_topology")
    assert bare_table.rowCount() == 0
    en_dialog.close()
    cs_dialog.close()
    bare_dialog.close()


def test_main_window_allowables_menu_status_dirty_title_and_stale_result(
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window = _window(qapp, tmp_path)
    menu = _child(window, QMenu, "menu_analysis")
    assert isinstance(menu, QMenu)
    names = [action.objectName() for action in menu.actions()]
    assert names.index("action_edit_allowables") == names.index("action_edit_topology") + 1
    action = _child(window, QAction, "action_edit_allowables")
    label = _child(window, QLabel, "allowables_status_label")
    status = _child(window, QLabel, "status_label")
    result_table = _child(window, QTableWidget, "result_table")
    assert isinstance(action, QAction)
    assert isinstance(label, QLabel)
    assert isinstance(status, QLabel)
    assert isinstance(result_table, QTableWidget)
    assert action.text() == "Allowables…"
    assert label.text() == _en(
        "gui.allowables.status.none",
        mode=_en("gui.allowables.mode.single_value"),
        check_set=_en("gui.joint.check_set.public_nasa_mil"),
        rule=_en("gui.allowables.radio.shear_out_edge_minus_radius"),
    )

    library = tmp_path / "window-import.json"
    _write_library(library)

    def fake_exec_import(dialog: AllowablesDialog) -> int:
        file_dialog = dialog.findChild(QPushButton, "allowables_import")
        assert file_dialog is not None
        file_dialog.click()
        dialog.reject()
        return int(dialog.DialogCode.Rejected)

    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda *_args, **_kwargs: (str(library), "*.json"),
    )
    monkeypatch.setattr(AllowablesDialog, "exec", fake_exec_import)
    action.trigger()
    qapp.processEvents()
    assert label.text() == _en(
        "gui.allowables.status.summary",
        snapshot_count="1",
        allowable_count="1",
        mode=_en("gui.allowables.mode.single_value"),
        check_set=_en("gui.joint.check_set.public_nasa_mil"),
        rule=_en("gui.allowables.radio.shear_out_edge_minus_radius"),
    )
    assert window.windowTitle().startswith("● ")
    window.set_locale("cs")
    qapp.processEvents()
    assert action.text() == "Dovolené hodnoty…"
    assert label.text() == _cs(
        "gui.allowables.status.summary",
        snapshot_count="1",
        allowable_count="1",
        mode=_cs("gui.allowables.mode.single_value"),
        check_set=_cs("gui.joint.check_set.public_nasa_mil"),
        rule=_cs("gui.allowables.radio.shear_out_edge_minus_radius"),
    )
    window.set_locale("en")

    window.run_analysis()
    _settle(qapp, lambda: status.text() == "Accepted" and window.session.result is not None)
    assert result_table.rowCount() > 0

    def fake_exec_basis(dialog: AllowablesDialog) -> int:
        statistical = dialog.findChild(QRadioButton, "allowables_mode_statistical_basis")
        combo = dialog.findChild(QComboBox, "allowables_required_basis")
        apply_button = dialog.findChild(QPushButton, "allowables_apply_policy")
        assert statistical is not None and combo is not None and apply_button is not None
        statistical.setChecked(True)
        index = combo.findData(StatisticalBasis.B_BASIS.value)
        assert index >= 0
        combo.setCurrentIndex(index)
        apply_button.click()
        dialog.reject()
        return int(dialog.DialogCode.Rejected)

    monkeypatch.setattr(AllowablesDialog, "exec", fake_exec_basis)
    action.trigger()
    qapp.processEvents()
    assert window.session.result is None
    assert result_table.rowCount() == 0
    assert window.windowTitle().startswith("● ")
    assert status.text() == "Modified"
    assert window.session.document.assessment_settings == AssessmentSettings(
        AllowableBasisMode.STATISTICAL_BASIS,
        StatisticalBasis.B_BASIS,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
    )

    fresh = _window(qapp, tmp_path, "running-ui.ini")
    gate = threading.Event()
    fresh.solve_gate = gate
    running_status = _child(fresh, QLabel, "status_label")
    running_action = _child(fresh, QAction, "action_edit_allowables")
    assert isinstance(running_status, QLabel)
    assert isinstance(running_action, QAction)
    try:
        fresh.run_analysis()
        _settle(qapp, lambda: running_status.text() == "Running")
        running_action.trigger()
        qapp.processEvents()
        assert running_status.text() == "Stale"
        assert fresh.session.result is None
        gate.set()
        _settle(qapp, lambda: fresh.action_run.isEnabled())
        assert running_status.text() == "Ignored stale result"
        assert fresh.session.result is None
    finally:
        gate.set()
        _close(fresh)
    _close(window)


def test_every_match_enum_value_has_en_and_cs_catalog_key() -> None:
    catalogs = load_catalogs()
    groups = (
        ("status", AllowableMatchStatus),
        ("reason", AllowableRejectionReason),
        ("subject", AllowableSubjectKind),
    )
    for kind, enum in groups:
        for item in enum:
            key = f"gui.allowables.{kind}.{item.value}"
            assert catalogs["en"][key] != ""
            assert catalogs["cs"][key] != ""
            assert catalogs["en"][key] != catalogs["cs"][key]
    for property_name in AllowableProperty:
        key = f"gui.allowables.property.{property_name.value}"
        assert catalogs["en"][key] != ""
        assert catalogs["cs"][key] != ""
    assert _en(
        "gui.allowables.status.summary",
        snapshot_count="2",
        allowable_count="14",
        mode=_en("gui.allowables.mode.single_value"),
        check_set=_en("gui.joint.check_set.public_nasa_mil"),
        rule=_en("gui.allowables.radio.shear_out_edge_minus_radius"),
    ) == (
        "Allowables: 2 snapshots, 14 claims, single value, "
        "Public: NASA shear + MIL/ECSS bearing, "
        "Shear-out length a = e \u2212 D/2"
    )
    assert _cs(
        "gui.allowables.status.summary",
        snapshot_count="2",
        allowable_count="14",
        mode=_cs("gui.allowables.mode.single_value"),
        check_set=_cs("gui.joint.check_set.public_nasa_mil"),
        rule=_cs("gui.allowables.radio.shear_out_edge_minus_radius"),
    ) == (
        "Dovolené hodnoty: 2 snímky, 14 hodnot, jedna hodnota, "
        "Veřejná: střih NASA + otlačení MIL/ECSS, "
        "Délka vytržení a = e \u2212 D/2"
    )
    assert _en(
        "gui.allowables.status.none",
        mode=_en("gui.allowables.mode.single_value"),
        check_set=_en("gui.joint.check_set.public_nasa_mil"),
        rule=_en("gui.allowables.radio.shear_out_edge_minus_radius"),
    ) == (
        "Allowables: no snapshots, single value, "
        "Public: NASA shear + MIL/ECSS bearing, "
        "Shear-out length a = e \u2212 D/2"
    )
    assert catalogs["en"]["gui.action.edit_allowables"] == "Allowables…"
    assert catalogs["cs"]["gui.action.edit_allowables"] == "Dovolené hodnoty…"
