"""Topology dialog authors one edge distance per fastener and stack layer."""

from __future__ import annotations

import os
from dataclasses import replace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from jointbution.core import FastenerEdgeDistance, MaterialFamily, Provenance, Quantity
from jointbution.gui.presenter import (
    EditorSession,
    FastenerRow,
    TopologyEditorState,
    TopologyPlaneRow,
    build_assessment_input_from_topology_state,
    topology_editor_state_from_document,
)
from jointbution.gui.topology_editor_dialog import TopologyEditorDialog
from jointbution.i18n import translate
from test_gui_topology_presenter import _fastener, _layer, _member, _threads


def _en(key: str, **values: object) -> str:
    return translate("en", key, **values)


def _one_fastener_session(layer_count: int) -> EditorSession:
    session = EditorSession()
    first = session.document.analysis_input.fasteners[0]
    session.replace_fasteners(
        (
            FastenerRow(
                fastener_id=first.fastener_id,
                x_mm=first.x.convert_to("mm").value,
                y_mm=first.y.convert_to("mm").value,
                weight=first.relative_weight.convert_to("dimensionless").value,
                scalar_stiffness_n_per_mm=None,
            ),
        )
    )
    fastener_id = first.fastener_id
    if layer_count == 2:
        layers = (_layer("L001", "M001", 2.0), _layer("L002", "M002", 3.0))
        planes = (TopologyPlaneRow("SP001", "L001", "L002"),)
        plane_ids = ("SP001",)
    else:
        layers = (
            _layer("L001", "M001", 2.0),
            _layer("L002", "M002", 4.0),
            _layer("L003", "M001", 2.5),
        )
        planes = (
            TopologyPlaneRow("SP001", "L001", "L002"),
            TopologyPlaneRow("SP002", "L002", "L003"),
        )
        plane_ids = ("SP001", "SP002")
    session.replace_assessment_topology(
        TopologyEditorState(
            members=(
                _member("M001", MaterialFamily.ALUMINIUM_ALLOY),
                _member("M002", MaterialFamily.STEEL, "synthetic-steel-A"),
            ),
            stack_layers=layers,
            shear_planes=planes,
            fasteners=(_fastener(fastener_id, diameter_mm=4.8),),
            thread_locations=_threads((fastener_id,), plane_ids, False),
            design_temperature_c=20.0,
        )
    )
    return session


def _edge_table(dialog: TopologyEditorDialog) -> object:
    table = dialog.findChild(type(dialog._edge_table), "topology_edge_table")
    assert table is not None
    return table


def test_two_layer_fastener_shows_two_empty_edge_rows(qapp: QApplication) -> None:
    session = _one_fastener_session(2)
    state = topology_editor_state_from_document(session.document)
    assert [(row.fastener_id, row.layer_id) for row in state.edges] == [
        ("F001", "L001"),
        ("F001", "L002"),
    ]
    assert all(row.edge_distance_mm is None for row in state.edges)
    dialog = TopologyEditorDialog(session, translator=_en)
    dialog.show()
    qapp.processEvents()
    table = dialog.findChild(type(dialog._edge_table), "topology_edge_table")
    tab = dialog.findChild(type(dialog._edges_tab), "topology_edges_tab")
    assert table is not None and tab is not None
    assert table.rowCount() == 2
    assert table.item(0, 0) is not None and table.item(0, 0).text() == "F001"
    assert table.item(0, 1) is not None and table.item(0, 1).text() == "L001"
    assert table.item(1, 1) is not None and table.item(1, 1).text() == "L002"
    assert table.item(0, 2) is not None and table.item(0, 2).text() == ""
    assert table.item(1, 2) is not None and table.item(1, 2).text() == ""
    header = table.horizontalHeaderItem(2)
    assert header is not None
    assert header.toolTip() == _en("gui.topology.column.edge_distance_tooltip")
    dialog.close()


def test_entered_millimetres_become_a_user_quantity_on_that_layer(qapp: QApplication) -> None:
    session = _one_fastener_session(2)
    dialog = TopologyEditorDialog(session, translator=_en)
    dialog.show()
    qapp.processEvents()
    table = dialog.findChild(type(dialog._edge_table), "topology_edge_table")
    assert table is not None
    cell = table.item(0, 2)
    assert cell is not None
    cell.setText("8.4")
    dialog._on_ok()
    qapp.processEvents()
    assessment = session.document.assessment_input
    assert assessment is not None
    edges = assessment.fasteners[0].edge_distances
    assert [item.layer_id for item in edges] == ["L001"]
    stored = edges[0].edge_distance
    assert stored.value == 8.4
    assert stored.unit == "mm"
    assert stored.provenance is Provenance.USER_PROVIDED
    dialog.close()


def test_unchanged_inch_edge_distance_keeps_the_quantity_object(
    qapp: QApplication,
) -> None:
    session = _one_fastener_session(2)
    assessment = session.document.assessment_input
    assert assessment is not None
    inch = Quantity(
        value=0.25,
        unit="in",
        provenance=Provenance.LIBRARY,
        confidence=0.5,
        source="synthetic inch edge",
    )
    edged = replace(
        assessment.fasteners[0],
        edge_distances=(FastenerEdgeDistance("L001", inch),),
    )
    session._document = replace(
        session.document,
        assessment_input=replace(assessment, fasteners=(edged,)),
    )
    current = session.document
    state = topology_editor_state_from_document(current)
    rebuilt = build_assessment_input_from_topology_state(state, current.assessment_input)
    assert rebuilt.fasteners[0].edge_distances[0].edge_distance is inch

    revision = current.input_revision
    dialog = TopologyEditorDialog(session, translator=_en)
    dialog._on_ok()
    assert session.document is current
    assert session.document.input_revision == revision
    preserved = session.document.assessment_input
    assert preserved is not None
    assert preserved.fasteners[0].edge_distances[0].edge_distance is inch
    dialog.close()


def test_edge_distance_inside_the_hole_is_a_localized_error_without_revision(
    qapp: QApplication,
) -> None:
    session = _one_fastener_session(2)
    current = session.document
    revision = current.input_revision
    dialog = TopologyEditorDialog(session, translator=_en)
    dialog.show()
    qapp.processEvents()
    table = dialog.findChild(type(dialog._edge_table), "topology_edge_table")
    assert table is not None
    cell = table.item(0, 2)
    assert cell is not None
    cell.setText("2.4")
    dialog._on_ok()
    qapp.processEvents()
    assert session.document is current
    assert session.document.input_revision == revision
    assert dialog._error_label.isVisible() is True
    text = dialog._error_label.text()
    assert "EDGE_DISTANCE_NOT_BEYOND_HOLE" in text
    assert _en("gui.error.edge_distance_not_beyond_hole") in text
    dialog.close()


def test_removing_a_layer_removes_its_edge_rows(qapp: QApplication) -> None:
    session = _one_fastener_session(3)
    dialog = TopologyEditorDialog(session, translator=_en)
    dialog.show()
    qapp.processEvents()
    table = dialog.findChild(type(dialog._edge_table), "topology_edge_table")
    assert table is not None
    assert table.rowCount() == 3
    for index, text in enumerate(("8.4", "9.0", "9.6")):
        cell = table.item(index, 2)
        assert cell is not None
        cell.setText(text)
    dialog._on_ok()
    qapp.processEvents()
    stored = session.document.assessment_input
    assert stored is not None
    authored = stored.fasteners[0].edge_distances
    assert [item.layer_id for item in authored] == ["L001", "L002", "L003"]
    dialog.close()

    again = TopologyEditorDialog(session, translator=_en)
    again.show()
    qapp.processEvents()
    again._stack_table.selectRow(2)
    again._remove_layer()
    again._refresh_planes()
    qapp.processEvents()
    assert again._error_label.isVisible() is False
    assert again._edge_table.rowCount() == 2
    assert again._edge_table.item(0, 1) is not None
    assert again._edge_table.item(0, 1).text() == "L001"
    assert again._edge_table.item(1, 1) is not None
    assert again._edge_table.item(1, 1).text() == "L002"
    again._on_ok()
    qapp.processEvents()
    updated = session.document.assessment_input
    assert updated is not None
    assert [layer.layer_id for layer in updated.stack_layers] == ["L001", "L002"]
    surviving = updated.fasteners[0].edge_distances
    assert [item.layer_id for item in surviving] == ["L001", "L002"]
    assert surviving[0].edge_distance is authored[0].edge_distance
    assert surviving[1].edge_distance is authored[1].edge_distance
    again.close()
