"""Localized modal editor for the basis policy and embedded allowable snapshots.

Widgets call the Qt-free session. They do not match claims, read allowable
magnitudes or compute strength. Each successful button is one session
transaction. Closing the dialog does not edit the document.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QLocale, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from jointbution.core import (
    AllowableBasisMode,
    ShearOutLengthRule,
    StatisticalBasis,
)
from jointbution.gui.presenter import (
    AllowableMatchRow,
    AllowableOverview,
    AllowableSnapshotRow,
    EditorSession,
    GuiError,
    allowable_overview,
    next_snapshot_id,
)

Translator = Callable[..., str]

_ERROR_DETAIL_KEYS = {
    "MISSING_REQUIRED_STATISTICAL_BASIS": (
        "gui.allowables.error.MISSING_REQUIRED_STATISTICAL_BASIS"
    ),
    "UNEXPECTED_REQUIRED_STATISTICAL_BASIS": (
        "gui.allowables.error.UNEXPECTED_REQUIRED_STATISTICAL_BASIS"
    ),
    "LIBRARY_HASH_MISMATCH": "gui.allowables.error.LIBRARY_HASH_MISMATCH",
    "DUPLICATE_LIBRARY_ID": "gui.allowables.error.DUPLICATE_LIBRARY_ID",
    "INVALID_LIBRARY_SUFFIX": "gui.allowables.error.INVALID_LIBRARY_SUFFIX",
    "UNKNOWN_SNAPSHOT_ID": "gui.allowables.error.UNKNOWN_SNAPSHOT_ID",
    "DUPLICATE_SNAPSHOT_ID": "gui.allowables.error.DUPLICATE_SNAPSHOT_ID",
    "DUPLICATE_ALLOWABLE_ID": "gui.allowables.error.DUPLICATE_ALLOWABLE_ID",
    "INVALID_JSON": "gui.allowables.error.INVALID_JSON",
    "UNSUPPORTED_SCHEMA_VERSION": "gui.allowables.error.UNSUPPORTED_SCHEMA_VERSION",
}

_SNAPSHOT_COLUMNS = (
    "gui.allowables.column.snapshot",
    "gui.allowables.column.library",
    "gui.allowables.column.revision",
    "gui.allowables.column.count",
)
_MATCH_COLUMNS = (
    "gui.allowables.column.subject_kind",
    "gui.allowables.column.subject",
    "gui.allowables.column.property",
    "gui.allowables.column.status",
    "gui.allowables.column.matched_ids",
    "gui.allowables.column.reasons",
)


class AllowablesDialog(QDialog):
    """Policy, snapshot import/remove, and read-only match rows."""

    def __init__(
        self,
        session: EditorSession,
        translator: Translator,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._session = session
        self._tr = translator
        self._locale = QLocale(QLocale.Language.C)

        self.setObjectName("allowables_dialog")
        self.setModal(True)
        self.setSizeGripEnabled(True)
        self.setMinimumSize(880, 640)
        self.resize(1040, 760)

        self._policy_group = QGroupBox(self)
        self._policy_group.setObjectName("allowables_policy_group")
        self._policy_hint = QLabel(self)
        self._policy_hint.setObjectName("allowables_policy_hint")
        self._policy_hint.setWordWrap(True)
        self._mode_single = QRadioButton(self)
        self._mode_single.setObjectName("allowables_mode_single_value")
        self._mode_statistical = QRadioButton(self)
        self._mode_statistical.setObjectName("allowables_mode_statistical_basis")
        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        self._mode_group.addButton(self._mode_single)
        self._mode_group.addButton(self._mode_statistical)
        self._shear_out_edge = QRadioButton(self)
        self._shear_out_edge.setObjectName("allowables_shear_out_edge_minus_radius")
        self._shear_out_forty = QRadioButton(self)
        self._shear_out_forty.setObjectName("allowables_shear_out_forty_degree")
        self._shear_out_group = QButtonGroup(self)
        self._shear_out_group.setExclusive(True)
        self._shear_out_group.addButton(self._shear_out_edge)
        self._shear_out_group.addButton(self._shear_out_forty)
        self._basis_label = QLabel(self)
        self._basis_label.setObjectName("allowables_required_basis_label")
        self._basis_combo = QComboBox(self)
        self._basis_combo.setObjectName("allowables_required_basis")
        self._basis_combo.addItem("", None)
        for basis in StatisticalBasis:
            self._basis_combo.addItem("", basis.value)
        self._apply_button = self._make_button("allowables_apply_policy", self._on_apply_policy)

        self._snapshot_group = QGroupBox(self)
        self._snapshot_group.setObjectName("allowables_snapshot_group")
        self._snapshot_table = self._make_table("allowables_snapshot_table", len(_SNAPSHOT_COLUMNS))
        self._snapshot_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._import_button = self._make_button("allowables_import", self._on_import)
        self._remove_button = self._make_button("allowables_remove", self._on_remove)

        self._match_group = QGroupBox(self)
        self._match_group.setObjectName("allowables_match_group")
        self._match_empty = QLabel(self)
        self._match_empty.setObjectName("allowables_match_empty")
        self._match_empty.setWordWrap(True)
        self._match_table = self._make_table("allowables_match_table", len(_MATCH_COLUMNS))

        self._error_label = QLabel(self)
        self._error_label.setObjectName("allowables_error_label")
        self._error_label.setWordWrap(True)
        self._error_label.setVisible(False)
        self._close_button = self._make_button("allowables_close_button", self.reject)

        self._build_layout()
        self._mode_single.toggled.connect(self._on_mode_toggled)
        self._mode_statistical.toggled.connect(self._on_mode_toggled)
        self._retranslate()
        self._refresh_from_document()

    def _make_table(self, object_name: str, columns: int) -> QTableWidget:
        table = QTableWidget(0, columns, self)
        table.setObjectName(object_name)
        table.setLocale(self._locale)
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setStretchLastSection(True)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        return table

    def _make_button(self, object_name: str, handler: Callable[[], None]) -> QPushButton:
        button = QPushButton(self)
        button.setObjectName(object_name)
        button.clicked.connect(handler)
        return button

    def _build_layout(self) -> None:
        policy_layout = QVBoxLayout(self._policy_group)
        policy_layout.addWidget(self._policy_hint)
        policy_layout.addWidget(self._mode_single)
        policy_layout.addWidget(self._mode_statistical)
        policy_layout.addWidget(self._shear_out_edge)
        policy_layout.addWidget(self._shear_out_forty)
        basis_form = QFormLayout()
        basis_form.addRow(self._basis_label, self._basis_combo)
        policy_layout.addLayout(basis_form)
        policy_buttons = QHBoxLayout()
        policy_buttons.addWidget(self._apply_button)
        policy_buttons.addStretch(1)
        policy_layout.addLayout(policy_buttons)

        snapshot_layout = QVBoxLayout(self._snapshot_group)
        snapshot_buttons = QHBoxLayout()
        snapshot_buttons.addWidget(self._import_button)
        snapshot_buttons.addWidget(self._remove_button)
        snapshot_buttons.addStretch(1)
        snapshot_layout.addLayout(snapshot_buttons)
        snapshot_layout.addWidget(self._snapshot_table)

        match_layout = QVBoxLayout(self._match_group)
        match_layout.addWidget(self._match_empty)
        match_layout.addWidget(self._match_table)

        close_row = QHBoxLayout()
        close_row.addStretch(1)
        close_row.addWidget(self._close_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        layout.addWidget(self._policy_group)
        layout.addWidget(self._snapshot_group, 1)
        layout.addWidget(self._match_group, 2)
        layout.addWidget(self._error_label)
        layout.addLayout(close_row)

    def _retranslate(self) -> None:
        self.setWindowTitle(self._tr("gui.allowables.dialog_title"))
        self._policy_group.setTitle(self._tr("gui.allowables.group.policy"))
        self._policy_hint.setText(self._tr("gui.allowables.policy_hint"))
        self._mode_single.setText(self._tr("gui.allowables.radio.single_value"))
        self._mode_statistical.setText(self._tr("gui.allowables.radio.statistical_basis"))
        self._shear_out_edge.setText(
            self._tr("gui.allowables.radio.shear_out_edge_minus_radius")
        )
        self._shear_out_forty.setText(
            self._tr("gui.allowables.radio.shear_out_forty_degree")
        )
        self._basis_label.setText(self._tr("gui.allowables.label.required_basis"))
        self._apply_button.setText(self._tr("gui.allowables.button.apply"))
        self._snapshot_group.setTitle(self._tr("gui.allowables.group.snapshots"))
        self._import_button.setText(self._tr("gui.allowables.button.import"))
        self._remove_button.setText(self._tr("gui.allowables.button.remove"))
        self._match_group.setTitle(self._tr("gui.allowables.group.matches"))
        self._close_button.setText(self._tr("gui.allowables.button.close"))
        self._retranslate_basis_combo()
        self._set_headers(self._snapshot_table, _SNAPSHOT_COLUMNS)
        self._set_headers(self._match_table, _MATCH_COLUMNS)

    def _retranslate_basis_combo(self) -> None:
        blocked = self._basis_combo.blockSignals(True)
        current = self._basis_combo.currentIndex()
        self._basis_combo.setItemText(0, self._tr("gui.allowables.placeholder.basis"))
        for index, basis in enumerate(StatisticalBasis, start=1):
            self._basis_combo.setItemText(
                index,
                self._tr(f"gui.allowables.basis.{basis.value}"),
            )
        if current >= 0:
            self._basis_combo.setCurrentIndex(current)
        self._basis_combo.blockSignals(blocked)

    def _set_headers(self, table: QTableWidget, keys: tuple[str, ...]) -> None:
        for index, key in enumerate(keys):
            table.setHorizontalHeaderItem(index, QTableWidgetItem(self._tr(key)))

    def _on_mode_toggled(self, _checked: bool) -> None:
        self._basis_combo.setEnabled(self._mode_statistical.isChecked())

    def _selected_basis(self) -> StatisticalBasis | None:
        data = self._basis_combo.currentData()
        if data is None:
            return None
        if isinstance(data, StatisticalBasis):
            return data
        if isinstance(data, str):
            return StatisticalBasis(data)
        return None

    def _select_basis(self, basis: StatisticalBasis | None) -> None:
        if basis is None:
            self._basis_combo.setCurrentIndex(0)
            return
        index = self._basis_combo.findData(basis.value)
        if index < 0:
            index = self._basis_combo.findData(basis)
        self._basis_combo.setCurrentIndex(0 if index < 0 else index)

    def _show_policy(self, overview: AllowableOverview) -> None:
        settings = overview.settings
        blocked_single = self._mode_single.blockSignals(True)
        blocked_statistical = self._mode_statistical.blockSignals(True)
        blocked_combo = self._basis_combo.blockSignals(True)
        if settings.allowable_basis_mode is AllowableBasisMode.STATISTICAL_BASIS:
            self._mode_statistical.setChecked(True)
            self._select_basis(settings.required_statistical_basis)
            self._basis_combo.setEnabled(True)
        else:
            self._mode_single.setChecked(True)
            self._select_basis(None)
            self._basis_combo.setEnabled(False)
        self._mode_single.blockSignals(blocked_single)
        self._mode_statistical.blockSignals(blocked_statistical)
        self._basis_combo.blockSignals(blocked_combo)
        self._show_shear_out_rule(settings.shear_out_length_rule)

    def _show_shear_out_rule(self, rule: ShearOutLengthRule) -> None:
        blocked_edge = self._shear_out_edge.blockSignals(True)
        blocked_forty = self._shear_out_forty.blockSignals(True)
        if rule is ShearOutLengthRule.FORTY_DEGREE:
            self._shear_out_forty.setChecked(True)
        else:
            self._shear_out_edge.setChecked(True)
        self._shear_out_edge.blockSignals(blocked_edge)
        self._shear_out_forty.blockSignals(blocked_forty)

    def _selected_shear_out_rule(self) -> ShearOutLengthRule:
        if self._shear_out_forty.isChecked():
            return ShearOutLengthRule.FORTY_DEGREE
        return ShearOutLengthRule.EDGE_MINUS_RADIUS

    def _on_apply_policy(self) -> None:
        if self._mode_single.isChecked():
            mode = AllowableBasisMode.SINGLE_VALUE
            basis = None
        else:
            mode = AllowableBasisMode.STATISTICAL_BASIS
            basis = self._selected_basis()
        try:
            self._session.set_assessment_policy(
                mode,
                basis,
                self._session.document.assessment_settings.check_set,
                shear_out_length_rule=self._selected_shear_out_rule(),
            )
        except GuiError as exc:
            self._show_error(exc)
            return
        self._clear_error()
        self._refresh_from_document()

    def _on_import(self) -> None:
        selected, _chosen_filter = QFileDialog.getOpenFileName(
            self,
            self._tr("gui.allowables.import_title"),
            "",
            self._tr("gui.allowables.filter.json"),
        )
        if selected == "":
            return
        snapshot_id = next_snapshot_id(self._session.document)
        try:
            self._session.embed_allowable_library(Path(selected), snapshot_id)
        except GuiError as exc:
            self._show_error(exc)
            return
        self._clear_error()
        self._refresh_from_document()

    def _on_remove(self) -> None:
        snapshot_id = self._selected_snapshot_id()
        if snapshot_id is None:
            return
        if not self._confirm_remove(snapshot_id):
            return
        try:
            self._session.remove_embedded_snapshot(snapshot_id)
        except GuiError as exc:
            self._show_error(exc)
            return
        self._clear_error()
        self._refresh_from_document()

    def _selected_snapshot_id(self) -> str | None:
        selection = self._snapshot_table.selectionModel()
        if selection is None:
            return None
        selected = selection.selectedRows()
        if len(selected) != 1:
            return None
        item = self._snapshot_table.item(selected[0].row(), 0)
        if item is None or item.text() == "":
            return None
        return item.text()

    def _confirm_remove(self, snapshot_id: str) -> bool:
        box = QMessageBox(self)
        box.setObjectName("allowables_remove_confirm")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(self._tr("gui.allowables.remove_title"))
        box.setText(self._tr("gui.allowables.remove_message", snapshot_id=snapshot_id))
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == int(QMessageBox.StandardButton.Yes)

    def _refresh_from_document(self) -> None:
        overview = allowable_overview(self._session.document)
        self._show_policy(overview)
        self._fill_snapshot_table(overview.snapshots)
        self._fill_match_table(overview.matches)
        self._show_match_empty(not overview.matches)

    def _show_match_empty(self, empty: bool) -> None:
        if not empty:
            self._match_empty.setVisible(False)
            self._match_empty.setText("")
            return
        self._match_empty.setText(self._tr(self._empty_match_key()))
        self._match_empty.setVisible(True)

    def _empty_match_key(self) -> str:
        document = self._session.document
        has_topology = document.assessment_input is not None
        has_snapshots = bool(document.embedded_library_snapshots)
        if not has_topology and not has_snapshots:
            return "gui.allowables.match.empty_none"
        if not has_topology:
            return "gui.allowables.match.empty_no_topology"
        return "gui.allowables.match.empty_no_snapshot"

    def _fill_snapshot_table(self, rows: tuple[AllowableSnapshotRow, ...]) -> None:
        self._snapshot_table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            self._set_read_only_row(
                self._snapshot_table,
                index,
                (
                    row.snapshot_id,
                    row.library_id,
                    row.library_revision,
                    str(row.allowable_count),
                ),
            )

    def _fill_match_table(self, rows: tuple[AllowableMatchRow, ...]) -> None:
        self._match_table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            self._set_read_only_row(
                self._match_table,
                index,
                (
                    self._tr(f"gui.allowables.subject.{row.subject_kind.value}"),
                    row.subject_id,
                    self._tr(f"gui.allowables.property.{row.property.value}"),
                    self._tr(f"gui.allowables.status.{row.status.value}"),
                    ", ".join(row.matched_ids),
                    "; ".join(
                        self._tr(f"gui.allowables.reason.{reason.value}") for reason in row.reasons
                    ),
                ),
            )

    def _set_read_only_row(
        self,
        table: QTableWidget,
        row_index: int,
        values: tuple[str, ...],
    ) -> None:
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            # Narrow columns elide long reason lists; the tooltip keeps the full text.
            item.setToolTip(value)
            table.setItem(row_index, column, item)

    def _show_error(self, exc: GuiError) -> None:
        key = _ERROR_DETAIL_KEYS.get(exc.code)
        if key is None:
            text = self._tr("gui.allowables.error.unknown", code=exc.code)
        else:
            text = self._tr(key)
        self._error_label.setText(text)
        self._error_label.setVisible(True)

    def _clear_error(self) -> None:
        self._error_label.setText("")
        self._error_label.setVisible(False)
