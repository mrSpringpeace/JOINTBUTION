"""Edge-normal angle is authored with the edge distance and keeps Quantity identity."""

from __future__ import annotations

import math
import os
from dataclasses import replace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QTableWidget

from jointbution.core import FastenerEdgeDistance, Provenance, Quantity
from jointbution.gui.presenter import (
    GuiError,
    build_assessment_input_from_topology_state,
    topology_editor_state_from_document,
)
from jointbution.gui.topology_editor_dialog import TopologyEditorDialog
from jointbution.i18n import translate
from test_gui_edge_distances import _one_fastener_session


def _en(key: str, **values: object) -> str:
    return translate("en", key, **values)


def _quantity(value: float, unit: str) -> Quantity:
    return Quantity(
        value=value,
        unit=unit,
        provenance=Provenance.USER_PROVIDED,
        confidence=1.0,
        source="synthetic edge normal",
    )


def _table(dialog: TopologyEditorDialog) -> QTableWidget:
    table = dialog.findChild(QTableWidget, "topology_edge_table")
    assert isinstance(table, QTableWidget)
    return table


def test_entering_90_stores_a_user_degree_quantity(qapp: QApplication) -> None:
    session = _one_fastener_session(2)
    dialog = TopologyEditorDialog(session, translator=_en)
    dialog.show()
    qapp.processEvents()
    table = _table(dialog)
    distance = table.item(0, 2)
    angle = table.item(0, 3)
    assert distance is not None and angle is not None
    assert table.horizontalHeaderItem(3) is not None
    header = table.horizontalHeaderItem(3)
    assert header is not None
    assert header.text() == _en("gui.topology.column.edge_normal_deg")
    assert header.toolTip() == _en("gui.topology.column.edge_normal_tooltip")
    distance.setText("8.4")
    angle.setText("90")
    dialog._on_ok()
    qapp.processEvents()
    assessment = session.document.assessment_input
    assert assessment is not None
    record = assessment.fasteners[0].edge_distances[0]
    assert record.layer_id == "L001"
    assert record.edge_normal_angle is not None
    assert record.edge_normal_angle.value == 90.0
    assert record.edge_normal_angle.unit == "deg"
    assert record.edge_normal_angle.provenance is Provenance.USER_PROVIDED
    dialog.close()


def test_unchanged_inch_distance_and_radian_angle_keep_their_quantities() -> None:
    session = _one_fastener_session(2)
    assessment = session.document.assessment_input
    assert assessment is not None
    inch = _quantity(0.25, "in")
    radian = _quantity(math.pi / 2.0, "rad")
    edge = FastenerEdgeDistance("L001", inch, radian)
    other = FastenerEdgeDistance("L002", _quantity(6.0, "mm"))
    session._document = replace(
        session.document,
        assessment_input=replace(
            assessment,
            fasteners=tuple(
                replace(item, edge_distances=(edge, other))
                for item in assessment.fasteners
            ),
        ),
    )
    current = session.document.assessment_input
    assert current is not None
    state = topology_editor_state_from_document(session.document)
    built = build_assessment_input_from_topology_state(state, current)
    kept = built.fasteners[0].edge_distances[0]
    assert kept is edge
    assert kept.edge_distance is inch
    assert kept.edge_normal_angle is radian
    assert built.fasteners[0].edge_distances[1] is other


def test_angle_without_distance_does_not_revise(qapp: QApplication) -> None:
    session = _one_fastener_session(2)
    frozen = session.document
    revision = frozen.input_revision
    dialog = TopologyEditorDialog(session, translator=_en)
    dialog.show()
    qapp.processEvents()
    table = _table(dialog)
    angle = table.item(0, 3)
    assert angle is not None
    assert table.item(0, 2) is not None
    assert table.item(0, 2).text() == ""
    angle.setText("90")
    dialog._on_ok()
    qapp.processEvents()
    label = dialog.findChild(QLabel, "topology_error_label")
    assert isinstance(label, QLabel)
    assert label.isVisible() is True
    assert "EDGE_NORMAL_WITHOUT_DISTANCE" in label.text()
    assert _en("gui.error.edge_normal_without_distance") in label.text()
    assert session.document is frozen
    assert session.document.input_revision == revision
    state = topology_editor_state_from_document(frozen)
    edited = tuple(
        replace(row, edge_distance_mm=None, edge_normal_deg=90.0)
        if row.layer_id == "L001"
        else row
        for row in state.edges
    )
    with pytest.raises(GuiError) as caught:
        build_assessment_input_from_topology_state(
            replace(state, edges=edited),
            frozen.assessment_input,
        )
    assert caught.value.code == "EDGE_NORMAL_WITHOUT_DISTANCE"
    assert session.document is frozen
    assert session.document.input_revision == revision
    dialog.close()
