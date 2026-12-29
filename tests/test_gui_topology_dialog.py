"""Offscreen topology dialog: named widgets, cancel, i18n, theme, save/open."""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTabWidget,
)

from conftest import isolated_gui_preferences, make_minimal_document
from jointbution.core import FastenerKind, MaterialFamily
from jointbution.gui.main_window import MainWindow
from jointbution.gui.presenter import EditorSession, topology_editor_state_from_document
from jointbution.gui.theme import ThemeMode
from jointbution.gui.topology_editor_dialog import TopologyEditorDialog
from jointbution.i18n import translate
from jointbution.io import SCHEMA_VERSION, dumps_nytx, load_nytx
from jointbution.orchestration import freeze_r0_request, freeze_request
from test_assessment_topology import make_synthetic_snapshot, make_two_layer_assessment
from test_gui_topology_presenter import (
    _complete_three_layer_state,
    _complete_two_layer_state,
)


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


def _combo(parent: QDialog, name: str) -> QComboBox:
    widget = parent.findChild(QComboBox, name)
    assert widget is not None
    return widget


def _set_combo_data(combo: QComboBox, value: object) -> None:
    index = combo.findData(value)
    if index < 0:
        index = combo.findData(getattr(value, "value", value))
    assert index >= 0
    combo.setCurrentIndex(index)


def _fill_member(
    dialog: TopologyEditorDialog,
    row: int,
    *,
    family: MaterialFamily,
    designation: str,
    product_form: str = "sheet",
    condition: str = "synthetic-T",
    direction: str = "L",
) -> None:
    _set_combo_data(_combo(dialog, f"topology_member_family_combo_{row}"), family)
    table = dialog.findChild(QTableWidget, "topology_members_table")
    assert table is not None
    table.item(row, 2).setText(designation)
    table.item(row, 3).setText(product_form)
    table.item(row, 4).setText(condition)
    table.item(row, 5).setText(direction)


def _fill_layer(
    dialog: TopologyEditorDialog,
    row: int,
    member_id: str,
    thickness_mm: float,
) -> None:
    _set_combo_data(_combo(dialog, f"topology_layer_member_combo_{row}"), member_id)
    table = dialog.findChild(QTableWidget, "topology_stack_table")
    assert table is not None
    table.item(row, 2).setText(f"{thickness_mm}")


def _fill_fastener(
    dialog: TopologyEditorDialog,
    row: int,
    *,
    kind: FastenerKind,
    family: MaterialFamily = MaterialFamily.STEEL,
    designation: str = "synthetic-fastener-steel",
    diameter_mm: float = 6.0,
) -> None:
    _set_combo_data(_combo(dialog, f"topology_fastener_kind_combo_{row}"), kind)
    _set_combo_data(_combo(dialog, f"topology_fastener_family_combo_{row}"), family)
    table = dialog.findChild(QTableWidget, "topology_fasteners_table")
    assert table is not None
    table.item(row, 3).setText(designation)
    table.item(row, 4).setText("bar")
    table.item(row, 5).setText("synthetic-HT")
    table.item(row, 6).setText("L")
    table.item(row, 7).setText(f"{diameter_mm}")


def _set_all_threads(dialog: TopologyEditorDialog, token: str) -> None:
    table = dialog.findChild(QTableWidget, "topology_planes_table")
    assert table is not None
    for row in range(table.rowCount()):
        combo = _combo(dialog, f"topology_thread_combo_{row}")
        _set_combo_data(combo, token)


def _author_two_layer(dialog: TopologyEditorDialog, *, kind: FastenerKind) -> None:
    dialog._add_member()
    dialog._add_member()
    _fill_member(
        dialog,
        0,
        family=MaterialFamily.ALUMINIUM_ALLOY,
        designation="synthetic-alloy-A",
    )
    _fill_member(
        dialog,
        1,
        family=MaterialFamily.STEEL,
        designation="synthetic-steel-A",
    )
    dialog._add_layer()
    dialog._add_layer()
    _fill_layer(dialog, 0, "M001", 2.0)
    _fill_layer(dialog, 1, "M002", 3.0)
    fasteners = dialog.findChild(QTableWidget, "topology_fasteners_table")
    assert fasteners is not None
    for row in range(fasteners.rowCount()):
        _fill_fastener(dialog, row, kind=kind)
    dialog._refresh_planes()
    _set_all_threads(dialog, "shank")


def _author_three_layer(dialog: TopologyEditorDialog) -> None:
    dialog._add_member()
    dialog._add_member()
    _fill_member(
        dialog,
        0,
        family=MaterialFamily.ALUMINIUM_ALLOY,
        designation="synthetic-alloy-A",
    )
    _fill_member(
        dialog,
        1,
        family=MaterialFamily.STEEL,
        designation="synthetic-steel-A",
    )
    dialog._add_layer()
    dialog._add_layer()
    dialog._add_layer()
    _fill_layer(dialog, 0, "M001", 2.0)
    _fill_layer(dialog, 1, "M002", 4.0)
    _fill_layer(dialog, 2, "M001", 2.5)
    fasteners = dialog.findChild(QTableWidget, "topology_fasteners_table")
    assert fasteners is not None
    for row in range(fasteners.rowCount()):
        _fill_fastener(dialog, row, kind=FastenerKind.STUD)
    dialog._refresh_planes()
    table = dialog.findChild(QTableWidget, "topology_planes_table")
    assert table is not None
    assert table.rowCount() == fasteners.rowCount() * 2
    for row in range(table.rowCount()):
        plane_id = table.item(row, 1).text()
        combo = _combo(dialog, f"topology_thread_combo_{row}")
        _set_combo_data(combo, "thread" if plane_id == "SP002" else "shank")


def test_dialog_exposes_named_tabs_tables_and_blank_thread_combos(
    qapp: QApplication,
) -> None:
    session = EditorSession()
    dialog = TopologyEditorDialog(session, translator=_en)
    assert dialog.objectName() == "topology_editor_dialog"
    assert dialog.isModal() is True
    assert dialog.isSizeGripEnabled() is True
    assert dialog.minimumWidth() <= 1280
    assert dialog.minimumHeight() <= 800
    tabs = dialog.findChild(QTabWidget, "topology_tabs")
    assert tabs is not None
    assert tabs.count() == 6
    assert dialog.findChild(QTableWidget, "topology_members_table") is not None
    assert dialog.findChild(QTableWidget, "topology_stack_table") is not None
    assert dialog.findChild(QTableWidget, "topology_fasteners_table") is not None
    assert dialog.findChild(QTableWidget, "topology_planes_table") is not None
    assert dialog.findChild(QPushButton, "topology_add_member_button") is not None
    assert dialog.findChild(QPushButton, "topology_refresh_planes_button") is not None
    assert dialog.findChild(QPushButton, "topology_ok_button") is not None
    assert dialog.findChild(QPushButton, "topology_cancel_button") is not None
    assert dialog.findChild(QPushButton, "topology_remove_button") is not None
    assert dialog.findChild(QLineEdit, "topology_design_temperature_edit") is not None
    remove = dialog.findChild(QPushButton, "topology_remove_button")
    assert remove is not None
    assert remove.isEnabled() is False
    buttons = dialog.findChild(QDialogButtonBox, "topology_button_box")
    assert buttons is not None
    dialog._add_member()
    dialog._add_member()
    dialog._add_layer()
    dialog._add_layer()
    members = dialog.findChild(QTableWidget, "topology_members_table")
    layers = dialog.findChild(QTableWidget, "topology_stack_table")
    assert members is not None and layers is not None
    members.item(0, 0).setText("M001")
    members.item(1, 0).setText("M002")
    layers.item(0, 0).setText("L001")
    layers.item(1, 0).setText("L002")
    dialog._refresh_planes()
    planes = dialog.findChild(QTableWidget, "topology_planes_table")
    assert planes is not None
    assert planes.rowCount() == 4
    for row in range(planes.rowCount()):
        combo = _combo(dialog, f"topology_thread_combo_{row}")
        assert combo.currentData() == "select"
        assert combo.currentText() == _en("gui.combo.select")
        assert combo.itemText(0) == _en("gui.combo.select")
    dialog.close()


def test_cancel_escape_and_close_do_not_change_session(qapp: QApplication) -> None:
    session = EditorSession()
    prior = session.document
    dialog = TopologyEditorDialog(session, translator=_en)
    dialog.show()
    qapp.processEvents()
    dialog.reject()
    assert session.document is prior

    dialog = TopologyEditorDialog(session, translator=_en)
    dialog.show()
    qapp.processEvents()
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    qapp.processEvents()
    assert session.document is prior

    dialog = TopologyEditorDialog(session, translator=_en)
    dialog.show()
    qapp.processEvents()
    dialog.close()
    qapp.processEvents()
    assert session.document is prior
    assert session.document.assessment_input is None


def test_unmatched_warning_and_cancel_preserves_stale_topology(
    qapp: QApplication,
) -> None:
    document = replace(
        make_minimal_document(),
        assessment_input=make_two_layer_assessment(),
    )
    session = EditorSession(document)
    original = session.document.assessment_input
    dialog = TopologyEditorDialog(session, translator=_en)
    dialog.show()
    qapp.processEvents()
    warning = dialog.findChild(QLabel, "topology_unmatched_warning")
    assert warning is not None
    assert warning.isVisible() is True
    assert "AF1" in warning.text()
    fasteners = dialog.findChild(QTableWidget, "topology_fasteners_table")
    assert fasteners is not None
    ids = [fasteners.item(row, 0).text() for row in range(fasteners.rowCount())]
    assert ids == ["F1", "F2", "F3", "F4"]
    kind_combo = _combo(dialog, "topology_fastener_kind_combo_0")
    assert kind_combo.currentData() is None
    dialog.reject()
    assert session.document.assessment_input is original
    dialog.close()


def test_ok_validation_error_keeps_dialog_open(qapp: QApplication) -> None:
    session = EditorSession()
    dialog = TopologyEditorDialog(session, translator=_en)
    dialog.show()
    qapp.processEvents()
    dialog._on_ok()
    qapp.processEvents()
    assert dialog.result() != int(QDialog.DialogCode.Accepted)
    error = dialog.findChild(QLabel, "topology_error_label")
    assert error is not None
    assert error.isVisible() is True
    assert error.text() != ""
    assert session.document.assessment_input is None
    dialog.close()


def test_remove_topology_requires_confirmation(qapp: QApplication) -> None:
    session = EditorSession()
    session.replace_assessment_topology(_complete_two_layer_state(session))
    assert session.document.assessment_input is not None
    dialog = TopologyEditorDialog(session, translator=_en)
    remove = dialog.findChild(QPushButton, "topology_remove_button")
    assert remove is not None
    assert remove.isEnabled() is True
    answers = iter((False, True))
    dialog._confirm_remove = lambda: next(answers)
    dialog._on_remove_topology()
    assert session.document.assessment_input is not None
    dialog._on_remove_topology()
    assert session.document.assessment_input is None
    dialog.close()


def test_en_and_cs_dialog_and_status_retranslate(
    qapp: QApplication, tmp_path: Path
) -> None:
    en_dialog = TopologyEditorDialog(EditorSession(), translator=_en)
    cs_dialog = TopologyEditorDialog(EditorSession(), translator=_cs)
    assert en_dialog.windowTitle() == _en("gui.dialog.topology_title")
    assert cs_dialog.windowTitle() == _cs("gui.dialog.topology_title")
    assert en_dialog.windowTitle() != cs_dialog.windowTitle()
    en_tabs = en_dialog.findChild(QTabWidget, "topology_tabs")
    cs_tabs = cs_dialog.findChild(QTabWidget, "topology_tabs")
    assert en_tabs is not None and cs_tabs is not None
    assert en_tabs.tabText(0) == _en("gui.topology.tab.members")
    assert cs_tabs.tabText(0) == _cs("gui.topology.tab.members")
    assert en_tabs.tabText(0) != cs_tabs.tabText(0)
    en_refresh = en_dialog.findChild(QPushButton, "topology_refresh_planes_button")
    cs_refresh = cs_dialog.findChild(QPushButton, "topology_refresh_planes_button")
    assert en_refresh is not None and cs_refresh is not None
    assert en_refresh.text() != cs_refresh.text()
    en_dialog.close()
    cs_dialog.close()

    window = _window(qapp, tmp_path)
    status = window.findChild(QLabel, "topology_status_label")
    action = window.findChild(QAction, "action_edit_topology")
    edit = window.findChild(QPushButton, "topology_edit_button")
    assert status is not None and action is not None and edit is not None
    assert status.text() == _en("gui.topology.status.not_defined")
    assert action.text() == _en("gui.action.edit_topology")
    window.set_locale("cs")
    qapp.processEvents()
    assert status.text() == _cs("gui.topology.status.not_defined")
    assert action.text() == _cs("gui.action.edit_topology")
    assert edit.text() == _cs("gui.button.edit")
    _close(window)


def test_theme_change_does_not_modify_document_or_topology_status(
    qapp: QApplication, tmp_path: Path
) -> None:
    window = _window(qapp, tmp_path)
    window.session.replace_assessment_topology(_complete_two_layer_state(window.session))
    revision = window.session.document.input_revision
    hashed = freeze_request(window.session.document).input_hash
    serialized = dumps_nytx(window.session.document)
    window._sync_topology_status()
    status = window.findChild(QLabel, "topology_status_label")
    assert status is not None
    defined = status.text()
    window.set_theme_mode(ThemeMode.LIGHT)
    qapp.processEvents()
    window.set_theme_mode(ThemeMode.DARK)
    qapp.processEvents()
    assert window.session.document.input_revision == revision
    assert freeze_request(window.session.document).input_hash == hashed
    assert dumps_nytx(window.session.document) == serialized
    assert status.text() == defined
    _close(window)


def test_gui_authored_two_and_three_layer_round_trip_schema3(
    qapp: QApplication, tmp_path: Path
) -> None:
    snapshots = (make_synthetic_snapshot(),)
    two_session = EditorSession()
    two_session._document = replace(
        two_session.document, embedded_library_snapshots=snapshots
    )
    two_dialog = TopologyEditorDialog(two_session, translator=_en)
    _author_two_layer(two_dialog, kind=FastenerKind.RIVET)
    two_dialog._on_ok()
    assert two_dialog.result() == int(QDialog.DialogCode.Accepted)
    two = two_session.document.assessment_input
    assert two is not None
    assert len(two.stack_layers) == 2
    assert len(two.shear_planes) == 1
    assert two.fasteners[0].kind is FastenerKind.RIVET
    assert two_session.document.embedded_library_snapshots is snapshots
    two_path = tmp_path / "two-layer.nytx"
    two_session.save_path(two_path)
    payload = two_path.read_text(encoding="utf-8")
    assert '"schema_version": 12' in payload
    restored_two = load_nytx(two_path)
    assert restored_two.assessment_input == two
    assert restored_two.embedded_library_snapshots == snapshots
    reopen = EditorSession()
    reopen.open_path(two_path)
    draft = topology_editor_state_from_document(reopen.document)
    assert draft.stack_layers[0].thickness_mm == 2.0
    assert draft.stack_layers[1].thickness_mm == 3.0
    assert [row.kind for row in draft.fasteners] == [FastenerKind.RIVET] * 4

    three_session = EditorSession()
    three_session._document = replace(
        three_session.document, embedded_library_snapshots=snapshots
    )
    three_dialog = TopologyEditorDialog(three_session, translator=_en)
    _author_three_layer(three_dialog)
    three_dialog._on_ok()
    three = three_session.document.assessment_input
    assert three is not None
    assert len(three.stack_layers) == 3
    assert len(three.shear_planes) == 2
    assert three.fasteners[0].kind is FastenerKind.STUD
    assert three.fasteners[0].shear_planes[0].thread_in_shear_plane is False
    assert three.fasteners[0].shear_planes[1].thread_in_shear_plane is True
    three_session.clear_assessment_topology()
    assert three_session.document.assessment_input is None
    assert three_session.document.embedded_library_snapshots is snapshots
    three_session.replace_assessment_topology(_complete_three_layer_state(three_session))
    three_path = tmp_path / "three-layer.nytx"
    three_session.save_path(three_path)
    restored_three = load_nytx(three_path)
    assert restored_three.assessment_input == three_session.document.assessment_input
    assert restored_three.embedded_library_snapshots == snapshots
    assert SCHEMA_VERSION == 12
    two_dialog.close()
    three_dialog.close()


def test_main_window_action_apply_keeps_r0_hash_and_clears_result(
    qapp: QApplication, tmp_path: Path
) -> None:
    window = _window(qapp, tmp_path)
    window.run_analysis()
    qapp.processEvents()
    physical_hash = freeze_r0_request(window.session.document).input_hash
    window.session.replace_assessment_topology(_complete_two_layer_state(window.session))
    window._after_user_edit()
    status = window.findChild(QLabel, "topology_status_label")
    assert status is not None
    assert "2" in status.text()
    assert freeze_r0_request(window.session.document).input_hash == physical_hash
    assert window.session.result is None
    assert window.session.dirty is True
    _close(window)


def test_catalogs_include_topology_placeholders() -> None:
    from jointbution.i18n import load_catalogs

    catalogs = load_catalogs()
    assert "{member_count}" in catalogs["en"]["gui.topology.status.defined"]
    assert "{layer_count}" in catalogs["cs"]["gui.topology.status.defined"]
    assert "{plane_count}" in catalogs["en"]["gui.topology.status.defined"]
    assert "{ids}" in catalogs["en"]["gui.topology.unmatched_warning"]
    assert "{first}" in catalogs["cs"]["gui.topology.interface_pair"]
    assert "{second}" in catalogs["en"]["gui.topology.interface_pair"]
    assert _en("gui.combo.select") != _cs("gui.combo.select")
    assert _en("gui.enum.fastener_kind.rivet") != _cs("gui.enum.fastener_kind.rivet")


def test_thread_minor_area_column_has_en_and_cs_header_and_tooltip(
    qapp: QApplication,
) -> None:
    en_dialog = TopologyEditorDialog(EditorSession(), translator=_en)
    cs_dialog = TopologyEditorDialog(EditorSession(), translator=_cs)
    en_table = en_dialog.findChild(QTableWidget, "topology_fasteners_table")
    cs_table = cs_dialog.findChild(QTableWidget, "topology_fasteners_table")
    assert en_table is not None and cs_table is not None
    assert en_table.columnCount() == 9
    assert cs_table.columnCount() == 9
    en_header = en_table.horizontalHeaderItem(8)
    cs_header = cs_table.horizontalHeaderItem(8)
    assert en_header is not None and cs_header is not None
    assert en_header.text() == "A_m [mm²]"
    assert cs_header.text() == "A_m [mm²]"
    assert en_header.text() == _en("gui.topology.column.thread_minor_area_mm2")
    assert cs_header.text() == _cs("gui.topology.column.thread_minor_area_mm2")
    assert en_table.horizontalHeaderItem(7).text() == _en("gui.topology.column.diameter_mm")
    assert en_header.toolTip() != ""
    assert cs_header.toolTip() != ""
    assert en_header.toolTip() == _en("gui.topology.column.thread_minor_area_tooltip")
    assert cs_header.toolTip() == _cs("gui.topology.column.thread_minor_area_tooltip")
    assert en_header.toolTip() != cs_header.toolTip()
    en_dialog.close()
    cs_dialog.close()


def test_rivet_with_area_shows_localized_dialog_error(qapp: QApplication) -> None:
    session = EditorSession()
    dialog = TopologyEditorDialog(session, translator=_en)
    dialog.show()
    qapp.processEvents()
    _author_two_layer(dialog, kind=FastenerKind.RIVET)
    table = dialog.findChild(QTableWidget, "topology_fasteners_table")
    assert table is not None
    assert table.item(0, 8).text() == ""
    table.item(0, 8).setText("14.2")
    dialog._on_ok()
    qapp.processEvents()
    error = dialog.findChild(QLabel, "topology_error_label")
    assert error is not None
    assert error.isVisible() is True
    assert "THREAD_AREA_ON_RIVET" in error.text()
    assert _en("gui.error.thread_area_on_rivet") in error.text()
    assert session.document.assessment_input is None
    dialog.close()

    cs_session = EditorSession()
    cs_dialog = TopologyEditorDialog(cs_session, translator=_cs)
    cs_dialog.show()
    qapp.processEvents()
    _author_two_layer(cs_dialog, kind=FastenerKind.RIVET)
    cs_table = cs_dialog.findChild(QTableWidget, "topology_fasteners_table")
    assert cs_table is not None
    cs_table.item(0, 8).setText("14.2")
    cs_dialog._on_ok()
    qapp.processEvents()
    cs_error = cs_dialog.findChild(QLabel, "topology_error_label")
    assert cs_error is not None
    assert _cs("gui.error.thread_area_on_rivet") in cs_error.text()
    assert cs_session.document.assessment_input is None
    cs_dialog.close()
