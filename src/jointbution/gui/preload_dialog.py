"""Preload of every threaded fastener and the factors of the joint."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGridLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QTableWidgetItem,
    QWidget,
)

from jointbution.core import (
    DEFAULT_PRELOADED_JOINT_SETTINGS,
    FayingSurface,
    PreloadMethod,
    ProjectDocument,
    ScatterBasis,
)
from jointbution.gui.edit_dialog import EditDialog, Translator, cell_text, set_cell
from jointbution.gui.preload_rows import (
    PreloadColumn,
    document_with_preload,
    preload_columns,
    unused_fields,
)
from jointbution.gui.presenter import (
    EditorSession,
    format_gui_number,
    parse_gui_optional_number,
)
from jointbution.reporting.preload_fields import (
    FACTOR_FIELDS,
    PRELOAD_FIELDS,
    REQUIREMENT_FIELDS,
)

_METHOD_ROW = 0
_BASIS_ROW = len(PRELOAD_FIELDS) + 1
_SURFACE_ROW = _BASIS_ROW + 1
# A row the chosen method does not read. A blank cell means a missing input.
_NOT_USED = "—"


class PreloadDialog(EditDialog):
    """Inputs run down the rows, fasteners across the columns."""

    def __init__(
        self,
        session: EditorSession,
        translator: Translator,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(
            session,
            translator,
            name="preload_dialog",
            title_key="gui.dialog.preload_title",
            parent=parent,
        )
        document = session.document
        self._columns = preload_columns(document)
        self._methods: list[QComboBox] = []
        self._surfaces: list[QComboBox] = []
        self._bases: list[QComboBox] = []
        self.table = self.make_table(
            "preload_table",
            [self._tr("gui.column.preload_input"), *(item.fastener_id for item in self._columns)],
        )
        self.factor_edits: dict[str, QLineEdit] = {}
        self.requirement_boxes: dict[str, QCheckBox] = {}
        self.body.addWidget(self.hint("gui.hint.preload"))
        if self._columns:
            self.body.addLayout(self._joint_form(document))
            self._fill_table()
            self.body.addWidget(self.table, 1)
        else:
            self.table.hide()
            self.body.addWidget(self.hint("gui.hint.preload_needs_bolt"))
        self.resize(820, 720)

    def _joint_form(self, document: ProjectDocument) -> QGridLayout:
        assessment = document.assessment_input
        joint = (
            DEFAULT_PRELOADED_JOINT_SETTINGS
            if assessment is None
            else assessment.preloaded_joint
        )
        form = QGridLayout()
        for row, name in enumerate(FACTOR_FIELDS):
            value = getattr(joint, name)
            edit = QLineEdit("" if value is None else format_gui_number(value))
            edit.setObjectName(f"preload_{name}")
            edit.setMaximumWidth(90)
            edit.setAlignment(Qt.AlignmentFlag.AlignRight)
            label = QLabel(self._tr(f"gui.preload.factor.{name}"))
            label.setBuddy(edit)
            form.addWidget(label, row, 0)
            form.addWidget(edit, row, 1)
            self.factor_edits[name] = edit
        for row, name in enumerate(REQUIREMENT_FIELDS):
            box = QCheckBox(self._tr(f"gui.preload.require.{name}"))
            box.setObjectName(f"preload_{name}")
            box.setChecked(getattr(joint, name))
            form.addWidget(box, row, 3)
            self.requirement_boxes[name] = box
        form.setColumnMinimumWidth(2, 24)
        form.setColumnStretch(3, 1)
        return form

    def _fill_table(self) -> None:
        self.table.setRowCount(_SURFACE_ROW + 1)
        names = ["method", *(name for name, _ in PRELOAD_FIELDS), "scatter_basis", "faying_surface"]
        for row, name in enumerate(names):
            set_cell(self.table, row, 0, self._tr(f"gui.preload.field.{name}"), editable=False)
        for index, column in enumerate(self._columns):
            for row, (name, _) in enumerate(PRELOAD_FIELDS, start=1):
                set_cell(self.table, row, index + 1, column.values[name])
            method = QComboBox()
            method.setObjectName(f"preload_method_{index}")
            method.addItem(self._tr("gui.enum.preload_method.none"), None)
            for item in PreloadMethod:
                method.addItem(self._tr(f"gui.enum.preload_method.{item.value}"), item.value)
            method.setCurrentIndex(
                0 if column.method is None else method.findData(column.method.value)
            )
            surface = QComboBox()
            surface.setObjectName(f"preload_surface_{index}")
            for kind in FayingSurface:
                surface.addItem(self._tr(f"gui.enum.faying_surface.{kind.value}"), kind.value)
            surface.setCurrentIndex(surface.findData(column.faying_surface.value))
            basis = QComboBox()
            basis.setObjectName(f"preload_basis_{index}")
            basis.addItem(self._tr("gui.enum.scatter_basis.none"), None)
            for support in ScatterBasis:
                basis.addItem(self._tr(f"gui.enum.scatter_basis.{support.value}"), support.value)
            basis.setCurrentIndex(
                0 if column.scatter_basis is None else basis.findData(column.scatter_basis.value)
            )
            self.table.setCellWidget(_BASIS_ROW, index + 1, basis)
            self._bases.append(basis)
            self.table.setCellWidget(_METHOD_ROW, index + 1, method)
            self.table.setCellWidget(_SURFACE_ROW, index + 1, surface)
            self._methods.append(method)
            self._surfaces.append(surface)
            method.currentIndexChanged.connect(
                lambda _changed, column_index=index: self._show_used_rows(column_index)
            )
            self._show_used_rows(index)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for index in range(len(self._columns)):
            self.table.setColumnWidth(index + 1, 190)

    def _method(self, index: int) -> PreloadMethod | None:
        value = self._methods[index].currentData()
        return None if value is None else PreloadMethod(value)

    def _show_used_rows(self, index: int) -> None:
        """Lock and mark the rows that the chosen method does not read."""

        method = self._method(index)
        unused = unused_fields(method)
        for row, (name, _) in enumerate(PRELOAD_FIELDS, start=1):
            item = self.table.item(row, index + 1)
            if item is None:
                item = QTableWidgetItem("")
                self.table.setItem(row, index + 1, item)
            used = name not in unused
            # The typed text survives a change of the method and back.
            if not used and item.text() != _NOT_USED:
                item.setData(Qt.ItemDataRole.UserRole, item.text())
                item.setText(_NOT_USED)
            elif used and item.text() == _NOT_USED:
                item.setText(item.data(Qt.ItemDataRole.UserRole) or "")
            flags = Qt.ItemFlag.ItemIsSelectable
            if used:
                flags |= Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsEditable
            item.setFlags(flags)
        self._surfaces[index].setEnabled(method is not None)
        self._bases[index].setEnabled("scatter_basis" not in unused and method is not None)

    def edited_document(self) -> ProjectDocument:
        if not self._columns:
            return self._session.document
        columns: list[PreloadColumn] = []
        for index, column in enumerate(self._columns):
            method = self._method(index)
            unused = unused_fields(method)
            values = {
                name: None
                if name in unused
                else parse_gui_optional_number(cell_text(self.table, row, index + 1), name)
                for row, (name, _) in enumerate(PRELOAD_FIELDS, start=1)
            }
            surface = (
                FayingSurface.OTHER
                if method is None
                else FayingSurface(self._surfaces[index].currentData())
            )
            support = self._bases[index].currentData()
            basis = None if support is None else ScatterBasis(support)
            columns.append(PreloadColumn(column.fastener_id, method, surface, values, basis))
        return document_with_preload(
            self._session.document,
            columns,
            {
                name: parse_gui_optional_number(edit.text().strip(), name)
                for name, edit in self.factor_edits.items()
            },
            {name: box.isChecked() for name, box in self.requirement_boxes.items()},
        )
