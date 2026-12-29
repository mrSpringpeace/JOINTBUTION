"""Localized options dialog for desktop legacy ``.nyt`` import.

Encoding is chosen explicitly. Project identity is not derived from the
source filename, and the dialog does not preview legacy title or raw bytes.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from jointbution.gui.legacy_import import LEGACY_IMPORT_ENCODINGS

Translator = Callable[..., str]


class LegacyImportDialog(QDialog):
    """Modal encoding and project-identity form shown after source selection."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        translator: Translator,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("legacy_import_dialog")
        self.setModal(True)
        self.setWindowTitle(translator("gui.dialog.import_nyt_options_title"))

        self._encoding_combo = QComboBox(self)
        self._encoding_combo.setObjectName("legacy_encoding_combo")
        self._encoding_combo.setEditable(False)
        self._encoding_combo.addItems(list(LEGACY_IMPORT_ENCODINGS))
        self._encoding_combo.setCurrentIndex(0)

        self._project_id_edit = QLineEdit(self)
        self._project_id_edit.setObjectName("legacy_project_id_edit")
        self._project_name_edit = QLineEdit(self)
        self._project_name_edit.setObjectName("legacy_project_name_edit")

        form = QFormLayout()
        form.addRow(translator("gui.label.encoding"), self._encoding_combo)
        form.addRow(translator("gui.label.project_id"), self._project_id_edit)
        form.addRow(translator("gui.label.project_name"), self._project_name_edit)

        name_hint = QLabel(translator("gui.import.name_hint"), self)
        name_hint.setObjectName("legacy_import_name_hint")
        name_hint.setWordWrap(True)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        buttons.setObjectName("legacy_import_buttons")
        import_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        cancel_button = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if import_button is None or cancel_button is None:
            raise RuntimeError("QDialogButtonBox did not create Import/Cancel buttons.")
        self._import_button = import_button
        self._import_button.setText(translator("gui.button.import"))
        self._import_button.setDefault(True)
        cancel_button.setText(translator("gui.button.cancel"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        self._project_id_edit.textChanged.connect(self._update_import_enabled)
        self._project_name_edit.textChanged.connect(self._update_import_enabled)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        layout.addLayout(form)
        layout.addWidget(name_hint)
        layout.addWidget(buttons)
        self._update_import_enabled()
        self.resize(440, 0)

    def selected_encoding(self) -> str:
        return self._encoding_combo.currentText()

    def project_id(self) -> str:
        return self._project_id_edit.text()

    def project_name(self) -> str | None:
        text = self._project_name_edit.text()
        if text == "":
            return None
        return text

    def _update_import_enabled(self) -> None:
        project_id = self._project_id_edit.text()
        project_name = self._project_name_edit.text()
        valid_id = project_id != "" and project_id == project_id.strip()
        valid_name = project_name == project_name.strip()
        self._import_button.setEnabled(valid_id and valid_name)
