"""Load cases and combinations. Combination factors form a case matrix."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QTableWidgetItem, QWidget

from jointbution.core import ProjectDocument
from jointbution.gui.edit_dialog import (
    EditDialog,
    Translator,
    cell_text,
    selected_rows,
    set_cell,
)
from jointbution.gui.load_set_rows import (
    CombinationRow,
    LoadCaseRow,
    combination_rows,
    document_with_load_sets,
    load_case_rows,
    next_short_id,
)
from jointbution.gui.presenter import (
    EditorSession,
    parse_gui_number,
    parse_gui_optional_number,
)

_FIRST_FACTOR = 3
_ORIGINAL_ID = Qt.ItemDataRole.UserRole


class LoadSetsDialog(EditDialog):
    def __init__(
        self,
        session: EditorSession,
        translator: Translator,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(
            session,
            translator,
            name="load_sets_dialog",
            title_key="gui.dialog.load_sets_title",
            parent=parent,
        )
        headers = [
            self._tr("gui.column.id"),
            self._tr("gui.column.title"),
            self._tr("gui.column.temperature_c"),
        ]
        self.case_table = self.make_table("load_case_table", headers)
        self.combination_table = self.make_table("combination_table", headers)
        for row in load_case_rows(session.document):
            self._append_case(row)
        for item in combination_rows(session.document):
            self._append_combination(item)
        self.case_table.itemChanged.connect(self._on_case_changed)
        self.body.addLayout(
            self.button_row(
                ("load_case_add_button", "gui.button.add_case", self.add_case),
                ("load_case_remove_button", "gui.button.remove", self.remove_cases),
            )
        )
        self.body.addWidget(self.case_table, 1)
        self.body.addLayout(
            self.button_row(
                ("combination_add_button", "gui.button.add_combination", self.add_combination),
                ("combination_remove_button", "gui.button.remove", self.remove_combinations),
            )
        )
        self.body.addWidget(self.combination_table, 1)
        self.body.addWidget(self.hint("gui.hint.load_sets"))
        self.resize(760, 560)

    def _append_case(self, row: LoadCaseRow) -> None:
        table = self.case_table
        index = table.rowCount()
        blocked = table.blockSignals(True)
        table.insertRow(index)
        set_cell(table, index, 0, row.case_id)
        self._remember(self.case_table.item(index, 0), row.original_id)
        set_cell(table, index, 1, row.title)
        set_cell(table, index, 2, row.temperature_c)
        table.blockSignals(blocked)
        column = _FIRST_FACTOR + index
        self.combination_table.insertColumn(column)
        self.combination_table.setHorizontalHeaderItem(column, QTableWidgetItem(row.case_id))
        for line in range(self.combination_table.rowCount()):
            set_cell(self.combination_table, line, column, None)

    def _append_combination(self, row: CombinationRow) -> None:
        table = self.combination_table
        index = table.rowCount()
        table.insertRow(index)
        set_cell(table, index, 0, row.combination_id)
        self._remember(table.item(index, 0), row.original_id)
        set_cell(table, index, 1, row.title)
        set_cell(table, index, 2, row.temperature_c)
        for offset, factor in enumerate(row.factors):
            set_cell(table, index, _FIRST_FACTOR + offset, factor)

    @staticmethod
    def _remember(item: QTableWidgetItem | None, original_id: str | None) -> None:
        if item is not None:
            item.setData(_ORIGINAL_ID, original_id)

    @staticmethod
    def _original_id(item: QTableWidgetItem | None) -> str | None:
        value = None if item is None else item.data(_ORIGINAL_ID)
        return value if isinstance(value, str) else None

    def _all_ids(self) -> list[str]:
        return [
            cell_text(table, row, 0)
            for table in (self.case_table, self.combination_table)
            for row in range(table.rowCount())
        ]

    def add_case(self) -> None:
        name = next_short_id("LC", self._all_ids())
        self._append_case(LoadCaseRow(None, name, "", None))

    def remove_cases(self) -> None:
        for index in selected_rows(self.case_table):
            self.case_table.removeRow(index)
            self.combination_table.removeColumn(_FIRST_FACTOR + index)

    def add_combination(self) -> None:
        name = next_short_id("C", self._all_ids())
        factors = (1.0,) * self.case_table.rowCount()
        self._append_combination(CombinationRow(None, name, "", None, factors))

    def remove_combinations(self) -> None:
        for index in selected_rows(self.combination_table):
            self.combination_table.removeRow(index)

    def _on_case_changed(self, item: QTableWidgetItem) -> None:
        if item.column() == 0:
            header = QTableWidgetItem(item.text().strip())
            self.combination_table.setHorizontalHeaderItem(_FIRST_FACTOR + item.row(), header)

    def edited_document(self) -> ProjectDocument:
        cases = [
            LoadCaseRow(
                self._original_id(self.case_table.item(row, 0)),
                cell_text(self.case_table, row, 0),
                cell_text(self.case_table, row, 1),
                parse_gui_optional_number(cell_text(self.case_table, row, 2), "temperature"),
            )
            for row in range(self.case_table.rowCount())
        ]
        table = self.combination_table
        combinations = [
            CombinationRow(
                self._original_id(table.item(row, 0)),
                cell_text(table, row, 0),
                cell_text(table, row, 1),
                parse_gui_optional_number(cell_text(table, row, 2), "temperature"),
                tuple(
                    None
                    if cell_text(table, row, _FIRST_FACTOR + offset) == ""
                    else parse_gui_number(cell_text(table, row, _FIRST_FACTOR + offset), "factor")
                    for offset in range(len(cases))
                ),
            )
            for row in range(table.rowCount())
        ]
        return document_with_load_sets(self._session.document, cases, combinations)
