"""Net-section topology rows author one record per stack layer."""

from __future__ import annotations

import os
from dataclasses import replace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QLabel,
    QPushButton,
    QTableWidget,
    QTabWidget,
    QWidget,
)

from jointbution.core import (
    NetSectionDefinition,
    NetSectionGeometry,
    NetSectionReductionSource,
    NetSectionTensionSource,
    Provenance,
    Quantity,
)
from jointbution.gui.presenter import (
    build_assessment_input_from_topology_state,
    reconcile_topology_planes,
    topology_editor_state_from_document,
)
from jointbution.gui.topology_editor_dialog import TopologyEditorDialog
from jointbution.i18n import translate
from test_gui_edge_distances import _one_fastener_session
from test_gui_topology_dialog import _set_combo_data

_LAYER = 0
_GEOMETRY = 1
_WIDTH = 2
_HOLES = 3
_AREA = 4
_DIRECTION = 5
_TENSION = 6
_FORCE = 7
_REDUCTION = 8
_FACTOR = 9


def _en(key: str, **values: object) -> str:
    return translate("en", key, **values)


def _dialog(qapp: QApplication, layer_count: int) -> tuple[object, TopologyEditorDialog]:
    session = _one_fastener_session(layer_count)
    dialog = TopologyEditorDialog(session, translator=_en)
    dialog.show()
    qapp.processEvents()
    return session, dialog


def _tabs(dialog: TopologyEditorDialog) -> QTabWidget:
    tabs = dialog.findChild(QTabWidget, "topology_tabs")
    assert isinstance(tabs, QTabWidget)
    return tabs


def _net_table(dialog: TopologyEditorDialog) -> QTableWidget:
    table = dialog.findChild(QTableWidget, "topology_net_section_table")
    assert isinstance(table, QTableWidget)
    return table


def _combo(dialog: TopologyEditorDialog, name: str) -> QComboBox:
    combo = dialog.findChild(QComboBox, name)
    assert isinstance(combo, QComboBox)
    return combo


def _enabled(table: QTableWidget, row: int, column: int) -> bool:
    item = table.item(row, column)
    assert item is not None
    return bool(item.flags() & Qt.ItemFlag.ItemIsEnabled)


def _text(table: QTableWidget, row: int, column: int) -> str:
    item = table.item(row, column)
    assert item is not None
    return item.text()


def _set_text(table: QTableWidget, row: int, column: int, text: str) -> None:
    item = table.item(row, column)
    assert item is not None
    item.setText(text)


def _show_net_section(dialog: TopologyEditorDialog, qapp: QApplication) -> QTableWidget:
    tabs = _tabs(dialog)
    tab = dialog.findChild(QWidget, "topology_net_section_tab")
    assert isinstance(tab, QWidget)
    tabs.setCurrentWidget(tab)
    qapp.processEvents()
    return _net_table(dialog)


def test_two_layers_show_two_rows_and_straight_row_stores_definition(
    qapp: QApplication,
) -> None:
    session, dialog = _dialog(qapp, 2)
    tabs = _tabs(dialog)
    assert tabs.count() == 6
    assert tabs.tabText(5) == _en("gui.topology.tab.net_section")
    table = _show_net_section(dialog, qapp)
    assert table.rowCount() == 2
    assert _text(table, 0, _LAYER) == "L001"
    assert _text(table, 1, _LAYER) == "L002"
    geometry = _combo(dialog, "topology_net_section_geometry_combo_0")
    tension = _combo(dialog, "topology_net_section_tension_source_combo_0")
    reduction = _combo(dialog, "topology_net_section_reduction_source_combo_0")
    assert geometry.currentIndex() == 0
    assert geometry.currentText() == "—"
    assert tension.currentData() == NetSectionTensionSource.FASTENER_LOAD_SUM
    assert reduction.currentData() == NetSectionReductionSource.ECSS_CURVE_1
    for column in (_WIDTH, _HOLES, _AREA, _DIRECTION, _FORCE, _FACTOR):
        assert _enabled(table, 0, column) is False
    assert tension.isEnabled() is True
    assert reduction.isEnabled() is True

    _set_combo_data(geometry, NetSectionGeometry.STRAIGHT_ROW)
    qapp.processEvents()
    assert _enabled(table, 0, _WIDTH) is True
    assert _enabled(table, 0, _HOLES) is True
    assert _enabled(table, 0, _AREA) is False
    assert _enabled(table, 0, _DIRECTION) is False
    assert _enabled(table, 0, _FORCE) is False
    _set_text(table, 0, _WIDTH, "30")
    _set_text(table, 0, _HOLES, "2")
    _set_combo_data(reduction, NetSectionReductionSource.AUTHORED)
    qapp.processEvents()
    assert _enabled(table, 0, _FACTOR) is True
    _set_text(table, 0, _FACTOR, "0.9")
    dialog._on_ok()
    qapp.processEvents()

    assessment = session.document.assessment_input
    assert assessment is not None
    assert len(assessment.net_sections) == 1
    record = assessment.net_sections[0]
    assert record.layer_id == "L001"
    assert record.geometry is NetSectionGeometry.STRAIGHT_ROW
    assert record.tension_source is NetSectionTensionSource.FASTENER_LOAD_SUM
    assert record.tension_load is None
    assert record.reduction_source is NetSectionReductionSource.AUTHORED
    assert record.reduction_factor == 0.9
    assert isinstance(record.reduction_factor, float)
    assert record.holes_in_row == 2
    assert isinstance(record.holes_in_row, int)
    assert not isinstance(record.holes_in_row, bool)
    assert record.net_area is None
    assert record.tension_direction_angle is None
    assert record.gross_width is not None
    assert record.gross_width.value == 30.0
    assert record.gross_width.unit == "mm"
    assert record.gross_width.provenance is Provenance.USER_PROVIDED
    dialog.close()


def test_switching_geometry_clears_and_disables_forbidden_cells(
    qapp: QApplication,
) -> None:
    _session, dialog = _dialog(qapp, 2)
    table = _show_net_section(dialog, qapp)
    geometry = _combo(dialog, "topology_net_section_geometry_combo_0")
    _set_combo_data(geometry, NetSectionGeometry.STRAIGHT_ROW)
    qapp.processEvents()
    _set_text(table, 0, _WIDTH, "30")
    _set_text(table, 0, _HOLES, "2")

    _set_combo_data(geometry, NetSectionGeometry.STAGGERED_PATHS)
    qapp.processEvents()
    assert _enabled(table, 0, _WIDTH) is True
    assert _text(table, 0, _WIDTH) == "30"
    assert _enabled(table, 0, _HOLES) is False
    assert _text(table, 0, _HOLES) == ""
    assert _enabled(table, 0, _AREA) is False
    assert _text(table, 0, _AREA) == ""
    assert _enabled(table, 0, _DIRECTION) is True
    assert _enabled(table, 0, _FORCE) is False
    _set_text(table, 0, _DIRECTION, "15")

    _set_combo_data(geometry, NetSectionGeometry.AUTHORED_NET_AREA)
    qapp.processEvents()
    assert _enabled(table, 0, _WIDTH) is True
    assert _enabled(table, 0, _HOLES) is False
    assert _text(table, 0, _HOLES) == ""
    assert _enabled(table, 0, _DIRECTION) is False
    assert _text(table, 0, _DIRECTION) == ""
    assert _enabled(table, 0, _AREA) is True
    assert _text(table, 0, _AREA) == ""

    _set_combo_data(geometry, None)
    qapp.processEvents()
    for column in (_WIDTH, _HOLES, _AREA, _DIRECTION, _FORCE, _FACTOR):
        assert _enabled(table, 0, column) is False
        assert _text(table, 0, column) == ""
    tension = _combo(dialog, "topology_net_section_tension_source_combo_0")
    reduction = _combo(dialog, "topology_net_section_reduction_source_combo_0")
    assert tension.isEnabled() is True
    assert reduction.isEnabled() is True
    dialog.close()


def test_holes_not_narrower_than_width_does_not_revise(qapp: QApplication) -> None:
    session, dialog = _dialog(qapp, 2)
    frozen = session.document
    revision = frozen.input_revision
    table = _show_net_section(dialog, qapp)
    geometry = _combo(dialog, "topology_net_section_geometry_combo_0")
    _set_combo_data(geometry, NetSectionGeometry.STRAIGHT_ROW)
    qapp.processEvents()
    # Two 4.8 mm holes need 9.6 mm. W = 9 mm is not strictly wider.
    _set_text(table, 0, _WIDTH, "9")
    _set_text(table, 0, _HOLES, "2")
    dialog._on_ok()
    qapp.processEvents()
    label = dialog.findChild(QLabel, "topology_error_label")
    assert isinstance(label, QLabel)
    assert label.isVisible() is True
    assert "NET_SECTION_HOLES_EXCEED_WIDTH" in label.text()
    assert _en("gui.error.net_section_holes_exceed_width") in label.text()
    assert session.document is frozen
    assert session.document.input_revision == revision
    dialog.close()


def test_removing_a_layer_removes_its_net_section_row(qapp: QApplication) -> None:
    _session, dialog = _dialog(qapp, 3)
    table = _net_table(dialog)
    assert table.rowCount() == 3
    assert _text(table, 2, _LAYER) == "L003"
    stack = dialog.findChild(QTableWidget, "topology_stack_table")
    assert isinstance(stack, QTableWidget)
    stack.selectRow(2)
    remove = dialog.findChild(QPushButton, "topology_remove_layer_button")
    assert isinstance(remove, QPushButton)
    remove.click()
    qapp.processEvents()
    assert table.rowCount() == 2
    assert _text(table, 0, _LAYER) == "L001"
    assert _text(table, 1, _LAYER) == "L002"
    dialog.close()


def test_unchanged_row_keeps_the_stored_record() -> None:
    session = _one_fastener_session(3)
    assessment = session.document.assessment_input
    assert assessment is not None
    width = Quantity(
        value=30.0,
        unit="mm",
        provenance=Provenance.USER_PROVIDED,
        confidence=1.0,
        source="synthetic net section",
    )
    definition = NetSectionDefinition(
        layer_id="L001",
        geometry=NetSectionGeometry.STRAIGHT_ROW,
        tension_source=NetSectionTensionSource.FASTENER_LOAD_SUM,
        reduction_source=NetSectionReductionSource.AUTHORED,
        gross_width=width,
        holes_in_row=2,
        reduction_factor=0.9,
    )
    session._document = replace(
        session.document,
        assessment_input=replace(assessment, net_sections=(definition,)),
    )
    current = session.document.assessment_input
    assert current is not None
    state = topology_editor_state_from_document(session.document)
    drafted = next(row for row in state.net_sections if row.layer_id == "L001")
    assert drafted.geometry is NetSectionGeometry.STRAIGHT_ROW
    assert drafted.gross_width_mm == 30.0
    assert drafted.holes_in_row == 2
    assert drafted.reduction_factor == 0.9
    kept_layers = tuple(
        layer for layer in state.stack_layers if layer.layer_id != "L003"
    )
    reconciled = reconcile_topology_planes(replace(state, stack_layers=kept_layers))
    built = build_assessment_input_from_topology_state(reconciled, current)
    assert len(built.net_sections) == 1
    assert built.net_sections[0] is definition
    assert all(item.layer_id != "L003" for item in built.stack_layers)
