"""Shared frame of the table dialogs: tables, buttons, error line, OK/Cancel."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from PySide6.QtCore import QLocale, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from jointbution.core import ProjectDocument
from jointbution.gui.presenter import EditorSession, GuiError, format_gui_number
from jointbution.i18n import MissingMessageKeyError

Translator = Callable[..., str]


class EditDialog(QDialog):
    """Collects one edited document. A rejected edit keeps the dialog open."""

    def __init__(
        self,
        session: EditorSession,
        translator: Translator,
        *,
        name: str,
        title_key: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._session = session
        self._tr = translator
        self.setObjectName(name)
        self.setModal(True)
        self.setSizeGripEnabled(True)
        self.setWindowTitle(translator(title_key))
        self.body = QVBoxLayout()
        self._error_label = QLabel()
        self._error_label.setObjectName("dialog_error_label")
        self._error_label.setWordWrap(True)
        self._error_label.setVisible(False)
        buttons = QDialogButtonBox()
        self.ok_button = QPushButton(translator("gui.button.ok"))
        self.ok_button.setObjectName("dialog_ok_button")
        self.ok_button.setDefault(True)
        cancel = QPushButton(translator("gui.button.cancel"))
        buttons.addButton(self.ok_button, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(cancel, QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self._on_ok)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.addLayout(self.body, 1)
        layout.addWidget(self._error_label)
        layout.addWidget(buttons)

    def edited_document(self) -> ProjectDocument:
        """Build the edited document from the cells. May raise ``GuiError``."""

        raise NotImplementedError

    def _on_ok(self) -> None:
        try:
            self._session.apply_document(self.edited_document())
        except GuiError as exc:
            self._show_error(exc)
            return
        self.accept()

    def _show_error(self, exc: GuiError) -> None:
        try:
            text = self._tr(f"gui.error.{exc.code.lower()}")
        except MissingMessageKeyError:
            text = f"{exc.code}: {exc}"
        self._error_label.setText(text)
        self._error_label.setVisible(True)

    def make_table(self, name: str, headers: Sequence[str]) -> QTableWidget:
        table = QTableWidget(0, len(headers))
        table.setObjectName(name)
        table.setLocale(QLocale(QLocale.Language.C))
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.verticalHeader().setVisible(False)
        table.setHorizontalHeaderLabels(list(headers))
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        table.horizontalHeader().setMinimumSectionSize(90)
        # Wide enough for the header words; the user may still drag a column.
        table.resizeColumnsToContents()
        return table

    def button_row(self, *buttons: tuple[str, str, Callable[[], None]]) -> QHBoxLayout:
        """Row of (object name, message key, handler) buttons, left aligned."""

        row = QHBoxLayout()
        for name, key, handler in buttons:
            button = QPushButton(self._tr(key))
            button.setObjectName(name)
            button.setAutoDefault(False)
            button.clicked.connect(handler)
            row.addWidget(button)
        row.addStretch(1)
        return row

    def hint(self, key: str) -> QLabel:
        label = QLabel(self._tr(key))
        label.setObjectName("hint_label")
        label.setWordWrap(True)
        return label


def set_cell(
    table: QTableWidget,
    row: int,
    column: int,
    value: str | float | None,
    *,
    editable: bool = True,
) -> None:
    """Write one cell. Numbers align right; None is blank."""

    text = value if isinstance(value, str) else "" if value is None else format_gui_number(value)
    item = QTableWidgetItem(text)
    side = Qt.AlignmentFlag.AlignLeft if isinstance(value, str) else Qt.AlignmentFlag.AlignRight
    item.setTextAlignment(side | Qt.AlignmentFlag.AlignVCenter)
    if not editable:
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
    table.setItem(row, column, item)


def cell_text(table: QTableWidget, row: int, column: int) -> str:
    item = table.item(row, column)
    return "" if item is None else item.text().strip()


def selected_rows(table: QTableWidget) -> list[int]:
    """Selected row indexes from the last to the first, ready for removal."""

    return sorted({index.row() for index in table.selectedIndexes()}, reverse=True)
