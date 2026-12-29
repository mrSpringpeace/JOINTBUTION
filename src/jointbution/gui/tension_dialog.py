"""Holes, preload, axial loads and heel lines. One OK is one edit."""

from __future__ import annotations

from PySide6.QtWidgets import QTableWidget, QTabWidget, QVBoxLayout, QWidget

from jointbution.core import FastenerKind, ProjectDocument
from jointbution.gui.edit_dialog import (
    EditDialog,
    Translator,
    cell_text,
    selected_rows,
    set_cell,
)
from jointbution.gui.load_set_rows import (
    AxialLoadRow,
    FastenerInputRow,
    HeelAxisRow,
    authored_section_layers,
    axial_load_rows,
    document_with_tension_inputs,
    fastener_input_rows,
    heel_axis_rows,
    next_short_id,
)
from jointbution.gui.presenter import (
    EditorSession,
    parse_gui_number,
    parse_gui_optional_number,
)


class TensionDialog(EditDialog):
    def __init__(
        self,
        session: EditorSession,
        translator: Translator,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(
            session,
            translator,
            name="tension_dialog",
            title_key="gui.dialog.tension_title",
            parent=parent,
        )
        document = session.document
        self._fastener_ids = [item.fastener_id for item in document.analysis_input.fasteners]
        self._layer_ids = authored_section_layers(document)
        self.fastener_table = self.make_table(
            "tension_fastener_table",
            [
                self._tr(f"gui.column.{key}")
                for key in ("id", "hole_mm", "tensile_area", "preload_max", "load_fraction")
            ],
        )
        self.axial_table = self.make_table(
            "axial_load_table",
            [self._tr(f"gui.column.{key}") for key in ("load_case", "fz_n", "mx_nmm", "my_nmm")]
            + [self._tr("gui.column.tension_of", id=item) for item in self._fastener_ids]
            + [self._tr("gui.column.section_tension_of", id=item) for item in self._layer_ids],
        )
        self.axis_table = self.make_table(
            "heel_axis_table",
            [self._tr(f"gui.column.{key}") for key in ("id", "x_mm", "y_mm", "direction_deg")],
        )
        self._fill(document)
        self._tabs = QTabWidget()
        self._tabs.setObjectName("tension_tabs")
        self._add_tab(self.fastener_table, "gui.tab.tension_fasteners", "gui.hint.tension_inputs")
        self._add_tab(self.axial_table, "gui.tab.axial_loads", "gui.hint.axial_loads")
        page = self._add_tab(self.axis_table, "gui.tab.heel_axes", "gui.hint.heel_axes")
        page.insertLayout(
            1,
            self.button_row(
                ("heel_axis_add_button", "gui.button.add", self.add_axis),
                ("heel_axis_remove_button", "gui.button.remove", self.remove_axes),
            ),
        )
        self.body.addWidget(self._tabs, 1)
        if document.assessment_input is None:
            # Holes and heel lines belong to the assessed joint, not to the loads.
            self._tabs.setTabEnabled(0, False)
            self._tabs.setTabEnabled(2, False)
            self._tabs.setCurrentIndex(1)
            self.body.addWidget(self.hint("gui.hint.tension_needs_topology"))
        self.resize(860, 460)

    def _add_tab(self, table: QTableWidget, title_key: str, hint_key: str) -> QVBoxLayout:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.addWidget(self.hint(hint_key))
        layout.addWidget(table, 1)
        self._tabs.addTab(page, self._tr(title_key))
        return layout

    def _fill(self, document: ProjectDocument) -> None:
        rivets = set()
        if document.assessment_input is not None:
            rivets = {
                item.fastener_id
                for item in document.assessment_input.fasteners
                if item.kind is FastenerKind.RIVET
            }
        for index, row in enumerate(fastener_input_rows(document)):
            self.fastener_table.insertRow(index)
            set_cell(self.fastener_table, index, 0, row.fastener_id, editable=False)
            set_cell(self.fastener_table, index, 1, row.hole_diameter_mm)
            for column, value in enumerate(
                (row.tensile_area_mm2, row.preload_max_n, row.joint_load_fraction), start=2
            ):
                set_cell(
                    self.fastener_table,
                    index,
                    column,
                    value,
                    editable=row.fastener_id not in rivets,
                )
        for index, load in enumerate(axial_load_rows(document)):
            self.axial_table.insertRow(index)
            set_cell(self.axial_table, index, 0, load.case_id, editable=False)
            out_of_plane = (load.fz_n, load.mx_nmm, load.my_nmm)
            values = (*out_of_plane, *load.tensions_n, *load.section_tensions_n)
            for column, value in enumerate(values, start=1):
                set_cell(self.axial_table, index, column, value)
        for axis in heel_axis_rows(document):
            self._append_axis(axis)

    def _append_axis(self, axis: HeelAxisRow) -> None:
        index = self.axis_table.rowCount()
        self.axis_table.insertRow(index)
        set_cell(self.axis_table, index, 0, axis.axis_id)
        for column, value in enumerate((axis.x_mm, axis.y_mm, axis.direction_deg), start=1):
            set_cell(self.axis_table, index, column, value)

    def add_axis(self) -> None:
        used = [cell_text(self.axis_table, row, 0) for row in range(self.axis_table.rowCount())]
        self._append_axis(HeelAxisRow(next_short_id("H", used), 0.0, 0.0, 0.0))

    def remove_axes(self) -> None:
        for index in selected_rows(self.axis_table):
            self.axis_table.removeRow(index)

    def _optional(self, table: QTableWidget, row: int, column: int, field: str) -> float | None:
        return parse_gui_optional_number(cell_text(table, row, column), field)

    def edited_document(self) -> ProjectDocument:
        inputs = self.fastener_table
        fasteners = [
            FastenerInputRow(
                cell_text(inputs, row, 0),
                self._optional(inputs, row, 1, "hole_diameter"),
                self._optional(inputs, row, 2, "thread_tensile_area"),
                self._optional(inputs, row, 3, "preload_max"),
                self._optional(inputs, row, 4, "joint_load_fraction"),
            )
            for row in range(inputs.rowCount())
        ]
        loads = self.axial_table
        first_layer = 4 + len(self._fastener_ids)
        axial = [
            AxialLoadRow(
                cell_text(loads, row, 0),
                self._optional(loads, row, 1, "fz"),
                self._optional(loads, row, 2, "mx"),
                self._optional(loads, row, 3, "my"),
                tuple(
                    self._optional(loads, row, 4 + offset, "tension")
                    for offset in range(len(self._fastener_ids))
                ),
                tuple(
                    self._optional(loads, row, first_layer + offset, "tension")
                    for offset in range(len(self._layer_ids))
                ),
            )
            for row in range(loads.rowCount())
        ]
        axes = [
            HeelAxisRow(
                cell_text(self.axis_table, row, 0),
                parse_gui_number(cell_text(self.axis_table, row, 1), "x"),
                parse_gui_number(cell_text(self.axis_table, row, 2), "y"),
                parse_gui_number(cell_text(self.axis_table, row, 3), "direction"),
            )
            for row in range(self.axis_table.rowCount())
        ]
        return document_with_tension_inputs(self._session.document, axial, fasteners, axes)
