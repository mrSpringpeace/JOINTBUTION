"""Offscreen desktop import of synthetic legacy ``.nyt`` sources."""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QTableWidget,
    QToolBar,
)

from conftest import isolated_gui_preferences
from jointbution import __version__
from jointbution.core import LEGACY_R0_METHOD_ID, LEGACY_R0_METHOD_REVISION, Provenance
from jointbution.gui.legacy_import import (
    IDENTICAL_SOURCE_TARGET,
    LegacyImportRequest,
    LegacyImportWorkflowError,
    format_legacy_import_report,
)
from jointbution.gui.legacy_import_dialog import LegacyImportDialog
from jointbution.gui.main_window import MainWindow
from jointbution.i18n import translate
from jointbution.io import SCHEMA_VERSION, dumps_nytx, load_nytx
from jointbution.io.errors import LegacyNytParseError
from jointbution.orchestration import freeze_request
from test_legacy_import_workflow import (
    EXPECTED_MESSAGE_COUNTS,
    PROJECT_ID,
    SENTINEL_TITLE,
    SENTINEL_TOKEN,
)
from test_legacy_nyt import SENTINEL_NAME, _collect_strings, _sanity_bytes, _with_title


def _settle(qapp: QApplication, predicate: object | None = None, timeout_ms: int = 8000) -> None:
    deadline = time.monotonic() + timeout_ms / 1000.0
    while True:
        qapp.processEvents()
        if predicate is None or (callable(predicate) and predicate()):
            return
        if time.monotonic() > deadline:
            raise AssertionError("Timed out waiting for GUI events.")


def _window(qapp: QApplication, tmp_path: Path, ini_name: str = "ui-preferences.ini") -> MainWindow:
    qapp.setStyle("Fusion")
    return MainWindow(preferences=isolated_gui_preferences(tmp_path, ini_name))


def _close(window: MainWindow) -> None:
    window._confirm_discard = lambda: True
    window.close()


def _en(key: str, **values: object) -> str:
    return translate("en", key, **values)


def _write_source(path: Path, *, title: str | None = None) -> bytes:
    payload = _sanity_bytes("utf-8") if title is None else _with_title(title, "utf-8")
    path.write_bytes(payload)
    return payload


def _snapshot(window: MainWindow) -> tuple[str, Path | None, bool, bool, str, object]:
    return (
        dumps_nytx(window.session.document),
        window.session.path,
        window.session.dirty,
        window.session.result is not None,
        window.windowTitle(),
        window.last_legacy_import_summary,
    )


def _patch_open(monkeypatch: pytest.MonkeyPatch, result: str, calls: list[tuple[str, str]]) -> None:
    def fake_open(
        _parent: object, title: str, _directory: str, file_filter: str
    ) -> tuple[str, str]:
        calls.append((title, file_filter))
        return result, file_filter

    monkeypatch.setattr(QFileDialog, "getOpenFileName", fake_open)


def _patch_save(
    monkeypatch: pytest.MonkeyPatch,
    result: str,
    calls: list[tuple[str, str, str]],
) -> None:
    def fake_save(
        _parent: object, title: str, directory: str, file_filter: str
    ) -> tuple[str, str]:
        calls.append((title, directory, file_filter))
        return result, file_filter

    monkeypatch.setattr(QFileDialog, "getSaveFileName", fake_save)


def _patch_options(
    monkeypatch: pytest.MonkeyPatch,
    *,
    accepted: bool,
    project_id: str = PROJECT_ID,
    encoding: str = "utf-8",
    name: str = "",
    calls: list[str],
) -> None:
    def fake_exec(self: LegacyImportDialog) -> int:
        calls.append("options")
        if not accepted:
            return int(QDialog.DialogCode.Rejected)
        combo = self.findChild(QComboBox, "legacy_encoding_combo")
        id_edit = self.findChild(QLineEdit, "legacy_project_id_edit")
        name_edit = self.findChild(QLineEdit, "legacy_project_name_edit")
        assert combo is not None
        assert id_edit is not None
        assert name_edit is not None
        combo.setCurrentText(encoding)
        id_edit.setText(project_id)
        name_edit.setText(name)
        return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(LegacyImportDialog, "exec", fake_exec)


def _patch_report(monkeypatch: pytest.MonkeyPatch, captured: list[str]) -> None:
    def fake_exec(self: QMessageBox) -> int:
        captured.append(self.text())
        return int(QMessageBox.StandardButton.Ok)

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)


def test_options_dialog_object_names_encoding_order_and_enablement(
    qapp: QApplication,
) -> None:
    dialog = LegacyImportDialog(translator=_en)
    assert dialog.objectName() == "legacy_import_dialog"
    combo = dialog.findChild(QComboBox, "legacy_encoding_combo")
    id_edit = dialog.findChild(QLineEdit, "legacy_project_id_edit")
    name_edit = dialog.findChild(QLineEdit, "legacy_project_name_edit")
    buttons = dialog.findChild(QDialogButtonBox, "legacy_import_buttons")
    assert combo is not None
    assert id_edit is not None
    assert name_edit is not None
    assert buttons is not None
    import_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
    assert import_button is not None
    assert [combo.itemText(index) for index in range(combo.count())] == [
        "cp1250",
        "cp852",
        "utf-8",
    ]
    assert combo.currentText() == "cp1250"
    assert id_edit.text() == ""
    assert name_edit.text() == ""
    assert import_button.isEnabled() is False

    id_edit.setText("joint-1")
    assert import_button.isEnabled() is True
    id_edit.setText("")
    assert import_button.isEnabled() is False
    id_edit.setText(" joint-1")
    assert import_button.isEnabled() is False
    id_edit.setText("joint-1 ")
    assert import_button.isEnabled() is False
    id_edit.setText("joint-1")
    name_edit.setText("")
    assert import_button.isEnabled() is True
    name_edit.setText(" Name")
    assert import_button.isEnabled() is False
    name_edit.setText("Name ")
    assert import_button.isEnabled() is False
    name_edit.setText("   ")
    assert import_button.isEnabled() is False
    name_edit.setText("Named joint")
    assert import_button.isEnabled() is True
    assert dialog.selected_encoding() == "cp1250"
    assert dialog.project_id() == "joint-1"
    assert dialog.project_name() == "Named joint"
    name_edit.setText("")
    assert dialog.project_name() is None
    dialog.close()


def test_file_menu_has_translated_import_action_not_on_toolbar(
    qapp: QApplication, tmp_path: Path
) -> None:
    window = _window(qapp, tmp_path)
    file_menu = window.findChild(QMenu, "menu_file")
    toolbar = window.findChild(QToolBar, "main_toolbar")
    action = window.findChild(QAction, "action_import_nyt")
    assert file_menu is not None
    assert toolbar is not None
    assert action is window.action_import_nyt
    assert window.action_import_nyt.text() == "Import .nyt…"
    file_names = [
        item.objectName() for item in file_menu.actions() if not item.isSeparator()
    ]
    assert file_names == [
        "action_new",
        "action_open",
        "action_examples",
        "action_import_nyt",
        "action_save",
        "action_save_as",
        "action_export",
        "action_exit",
    ]
    toolbar_names = [item.objectName() for item in toolbar.actions() if not item.isSeparator()]
    assert "action_import_nyt" not in toolbar_names
    window.set_locale("cs")
    qapp.processEvents()
    assert window.action_import_nyt.text() == "Importovat .nyt…"
    assert window.action_import_nyt not in toolbar.actions()
    _close(window)


def test_dialog_cancellations_and_dirty_guard_are_noops(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = _window(qapp, tmp_path, "cancel.ini")
    window.session.set_project_name("Changed editor")
    window._update_title()
    source = tmp_path / "leave-source.nyt"
    original = _write_source(source)
    target = tmp_path / "leave-target.nytx"
    before = _snapshot(window)
    files_before = {path.name: path.read_bytes() for path in tmp_path.iterdir() if path.is_file()}

    open_calls: list[tuple[str, str]] = []
    save_calls: list[tuple[str, str, str]] = []
    option_calls: list[str] = []
    reports: list[str] = []
    _patch_report(monkeypatch, reports)

    window._confirm_discard = lambda: False
    _patch_open(monkeypatch, str(source), open_calls)
    _patch_options(monkeypatch, accepted=True, calls=option_calls)
    _patch_save(monkeypatch, str(target), save_calls)
    window.action_import_nyt.trigger()
    qapp.processEvents()
    assert open_calls == []
    assert option_calls == []
    assert save_calls == []
    assert _snapshot(window) == before
    assert source.read_bytes() == original
    assert not target.exists()

    window._confirm_discard = lambda: True
    _patch_open(monkeypatch, "", open_calls)
    window.action_import_nyt.trigger()
    qapp.processEvents()
    assert open_calls == [("Open legacy .nyt", "Legacy NYT (*.nyt)")]
    assert option_calls == []
    assert save_calls == []
    assert _snapshot(window) == before
    assert source.read_bytes() == original
    assert not target.exists()

    open_calls.clear()
    _patch_open(monkeypatch, str(source), open_calls)
    _patch_options(monkeypatch, accepted=False, calls=option_calls)
    window.action_import_nyt.trigger()
    qapp.processEvents()
    assert option_calls == ["options"]
    assert save_calls == []
    assert _snapshot(window) == before
    assert source.read_bytes() == original
    assert not target.exists()

    option_calls.clear()
    _patch_options(monkeypatch, accepted=True, calls=option_calls)
    _patch_save(monkeypatch, "", save_calls)
    window.action_import_nyt.trigger()
    qapp.processEvents()
    assert option_calls == ["options"]
    assert len(save_calls) == 1
    assert save_calls[0][1] == str(source.with_suffix(".joint"))
    assert save_calls[0][2] == "JOINTBUTION project (*.joint)"
    assert _snapshot(window) == before
    assert source.read_bytes() == original
    assert not target.exists()
    assert reports == []
    files_after = {path.name: path.read_bytes() for path in tmp_path.iterdir() if path.is_file()}
    assert files_after == files_before
    _close(window)


def test_direct_and_action_import_adopt_clean_legacy_document(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "direct.nyt"
    original = _write_source(source)
    target = tmp_path / "direct.nytx"
    window = _window(qapp, tmp_path, "direct.ini")
    window.run_analysis()
    result_table = window.findChild(QTableWidget, "result_table")
    status = window.findChild(QLabel, "status_label")
    assert result_table is not None
    assert status is not None
    _settle(qapp, lambda: result_table.rowCount() == 4)
    assert window.session.result is not None
    earlier_title = window.windowTitle()
    assert earlier_title.startswith("untitled")

    window.import_legacy_path(
        LegacyImportRequest(
            source=source,
            target=target,
            project_id=PROJECT_ID,
            encoding="utf-8",
            project_name=None,
        )
    )
    assert source.read_bytes() == original
    assert window.session.path == target
    assert window.session.dirty is False
    assert window.session.result is None
    fastener_table = window.findChild(QTableWidget, "fastener_table")
    assert fastener_table is not None
    assert fastener_table.rowCount() == 2
    assert result_table.rowCount() == 0
    assert window.windowTitle() == f"direct.nytx — JOINTBUTION v{__version__}"
    assert status.text() == "Imported"
    assert window.last_legacy_import_summary is not None
    assert window.last_legacy_import_summary.message_counts == EXPECTED_MESSAGE_COUNTS
    document = window.session.document
    assert document.analysis_settings.method_id == LEGACY_R0_METHOD_ID
    assert document.analysis_settings.method_revision == LEGACY_R0_METHOD_REVISION
    assert document.legacy_import is not None
    assert document.project.project_id == PROJECT_ID
    assert document.project.name == "Synthetic legacy joint"
    for fastener in document.analysis_input.fasteners:
        assert fastener.x.provenance is Provenance.IMPORTED_LEGACY
    loaded = load_nytx(target)
    assert loaded == document
    assert json.loads(target.read_text(encoding="utf-8"))["schema_version"] == SCHEMA_VERSION
    window.new_document()
    assert window.last_legacy_import_summary is None

    action_source = tmp_path / SENTINEL_NAME
    action_payload = _write_source(action_source, title=SENTINEL_TITLE)
    action_target = tmp_path / "action.nytx"
    opened = tmp_path / "already-open.nytx"
    window.save_path(opened)
    window.open_path(opened)
    window.run_analysis()
    _settle(qapp, lambda: result_table.rowCount() == 4)
    assert window.session.result is not None
    assert window.last_legacy_import_summary is None

    open_calls: list[tuple[str, str]] = []
    save_calls: list[tuple[str, str, str]] = []
    option_calls: list[str] = []
    reports: list[str] = []
    _patch_open(monkeypatch, str(action_source), open_calls)
    _patch_options(monkeypatch, accepted=True, calls=option_calls, encoding="utf-8")
    _patch_save(monkeypatch, str(action_target), save_calls)
    _patch_report(monkeypatch, reports)
    window.action_import_nyt.trigger()
    qapp.processEvents()
    assert action_source.read_bytes() == action_payload
    assert window.session.path == action_target
    assert window.session.dirty is False
    assert window.session.result is None
    assert window.windowTitle() == f"action.nytx — JOINTBUTION v{__version__}"
    assert status.text() == "Imported"
    assert window.last_legacy_import_summary is not None
    assert window.last_legacy_import_summary.encoding == "utf-8"
    assert window.last_legacy_import_summary.fastener_count == 2
    assert reports == [
        format_legacy_import_report(window.last_legacy_import_summary, window._tr)
    ]
    report_text = reports[0]
    digest = hashlib.sha256(action_payload).hexdigest()
    leaked = "\n".join([*_collect_strings(window.last_legacy_import_summary), report_text])
    assert SENTINEL_NAME not in leaked
    assert SENTINEL_TITLE not in leaked
    assert str(action_source) not in leaked
    assert str(action_target) not in leaked
    assert digest not in leaked
    assert "raw_flag" not in leaked
    assert "F001" not in leaked
    assert "UNINTERPRETED_LEGACY_FLAG (2)" in report_text
    window.set_locale("cs")
    qapp.processEvents()
    assert status.text() == "Importováno"

    window.run_analysis()
    _settle(qapp, lambda: result_table.rowCount() == 2)
    assert result_table.rowCount() == 2
    assert window.last_worker_thread_ident != threading.get_ident()
    assert freeze_request(window.session.document).method_id == LEGACY_R0_METHOD_ID
    _close(window)


def test_import_failure_leaves_session_and_hides_paths(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = _window(qapp, tmp_path, "fail.ini")
    existing = tmp_path / "existing.nytx"
    window.session.set_project_name("Keep this editor")
    window.save_path(existing)
    window.run_analysis()
    result_table = window.findChild(QTableWidget, "result_table")
    status = window.findChild(QLabel, "status_label")
    assert result_table is not None
    assert status is not None
    _settle(qapp, lambda: result_table.rowCount() == 4)
    before = _snapshot(window)
    assert window.session.result is not None

    bad_source = tmp_path / SENTINEL_NAME
    bad_payload = f"{SENTINEL_TOKEN}\nnot-a-count\n".encode()
    bad_source.write_bytes(bad_payload)
    bad_target = tmp_path / "should-not-write.nytx"
    with pytest.raises(LegacyNytParseError) as parse_info:
        window.import_legacy_path(
            LegacyImportRequest(
                source=bad_source,
                target=bad_target,
                project_id=PROJECT_ID,
                encoding="utf-8",
            )
        )
    assert _snapshot(window)[:5] == before[:5]
    assert window.last_legacy_import_summary is None
    assert window.windowTitle() == before[4]
    assert bad_source.read_bytes() == bad_payload
    assert not bad_target.exists()
    raw_detail = str(parse_info.value)

    reports: list[str] = []
    open_calls: list[tuple[str, str]] = []
    save_calls: list[tuple[str, str, str]] = []
    option_calls: list[str] = []
    _patch_open(monkeypatch, str(bad_source), open_calls)
    _patch_options(monkeypatch, accepted=True, calls=option_calls)
    _patch_save(monkeypatch, str(bad_target), save_calls)
    _patch_report(monkeypatch, reports)
    window.action_import_nyt.trigger()
    qapp.processEvents()
    assert _snapshot(window)[:5] == before[:5]
    assert window.last_legacy_import_summary is None
    assert not bad_target.exists()
    assert reports == []
    error_text = status.text()
    assert parse_info.value.code in error_text
    assert "The legacy .nyt file could not be imported." in error_text
    assert SENTINEL_NAME not in error_text
    assert SENTINEL_TOKEN not in error_text
    assert str(bad_source) not in error_text
    assert raw_detail not in error_text
    assert "fastener_count" not in error_text

    same_source = tmp_path / "same.nyt"
    same_payload = _write_source(same_source)
    with pytest.raises(LegacyImportWorkflowError) as same_info:
        window.import_legacy_path(
            LegacyImportRequest(
                source=same_source,
                target=same_source,
                project_id=PROJECT_ID,
                encoding="utf-8",
            )
        )
    assert same_info.value.code == IDENTICAL_SOURCE_TARGET
    assert same_source.read_bytes() == same_payload
    assert _snapshot(window)[:5] == before[:5]
    _close(window)
