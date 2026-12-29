"""Offscreen GUI preferences, themes, title, File/Exit, and force headers."""

from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QActionGroup, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QTableWidget,
    QToolBar,
)

from conftest import isolated_gui_preferences
from jointbution import __version__
from jointbution.gui.canvas import CanvasFastener, CanvasForce, CanvasResultArrow, JointCanvas
from jointbution.gui.main_window import MainWindow
from jointbution.gui.settings import (
    DEFAULT_LANGUAGE,
    DEFAULT_THEME,
    LANGUAGE_KEY,
    SETTINGS_APPLICATION,
    SETTINGS_ORGANIZATION,
    THEME_KEY,
    GuiPreferences,
)
from jointbution.gui.theme import (
    DARK_COLORS,
    GREY_COLORS,
    LIGHT_COLORS,
    ThemeAppearance,
    ThemeMode,
    application_stylesheet,
    apply_application_theme,
    build_palette,
    colors_for_mode,
    resolve_appearance,
    stylesheet_for,
)
from jointbution.io import dumps_nytx
from jointbution.io.result_json import dumps_result_json
from jointbution.orchestration import freeze_request


def _ini_settings(path: Path) -> QSettings:
    settings = QSettings(str(path), QSettings.Format.IniFormat)
    settings.setFallbacksEnabled(False)
    return settings


def _settle(qapp: QApplication, predicate: Callable[[], bool], timeout_ms: int = 8000) -> None:
    """Wait for the worker thread. One event pass is a race."""

    deadline = time.monotonic() + timeout_ms / 1000.0
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("Timed out waiting for GUI events.")
        qapp.processEvents()


def _window(qapp: QApplication, tmp_path: Path, ini_name: str = "ui-preferences.ini") -> MainWindow:
    qapp.setStyle("Fusion")
    return MainWindow(preferences=isolated_gui_preferences(tmp_path, ini_name))


def _header_texts(table: QTableWidget) -> list[str]:
    texts: list[str] = []
    for index in range(table.columnCount()):
        item = table.horizontalHeaderItem(index)
        texts.append(item.text() if item is not None else "")
    return texts


def _result_numbers(table: QTableWidget) -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = []
    for row in range(table.rowCount()):
        first = table.item(row, 1)
        second = table.item(row, 2)
        third = table.item(row, 3)
        rows.append(
            (
                first.text() if first is not None else "",
                second.text() if second is not None else "",
                third.text() if third is not None else "",
            )
        )
    return rows


def _scene_pen_and_brush_names(canvas: JointCanvas) -> set[str]:
    scene = canvas.scene()
    assert scene is not None
    names: set[str] = set()
    for item in scene.items():
        pen = getattr(item, "pen", None)
        if callable(pen):
            color = pen().color()
            if color.alpha() > 0:
                names.add(color.name().lower())
        brush = getattr(item, "brush", None)
        if callable(brush):
            color = brush().color()
            if color.alpha() > 0:
                names.add(color.name().lower())
    return names


def test_gui_tests_remain_offscreen() -> None:
    assert os.environ.get("QT_QPA_PLATFORM") == "offscreen"


def test_preferences_default_persist_and_replace_invalid(tmp_path: Path) -> None:
    assert SETTINGS_ORGANIZATION == "JOINTBUTION"
    assert SETTINGS_APPLICATION == "JOINTBUTION"
    assert LANGUAGE_KEY == "ui/language"
    assert THEME_KEY == "ui/theme"
    ini = tmp_path / "prefs.ini"
    first = GuiPreferences(_ini_settings(ini))
    assert first.language == DEFAULT_LANGUAGE == "en"
    assert first.theme == DEFAULT_THEME == "grey"

    first.set_language("cs")
    first.set_theme("dark")
    reloaded = GuiPreferences(_ini_settings(ini))
    assert reloaded.language == "cs"
    assert reloaded.theme == "dark"

    reloaded.set_language("en")
    reloaded.set_theme("light")
    again = GuiPreferences(_ini_settings(ini))
    assert again.language == "en"
    assert again.theme == "light"

    again.set_theme("system")
    settings = _ini_settings(ini)
    settings.setValue(LANGUAGE_KEY, "de")
    settings.setValue(THEME_KEY, "neon")
    settings.sync()
    fallback = GuiPreferences(settings)
    assert fallback.language == "en"
    assert fallback.theme == "grey"

    settings.setValue(LANGUAGE_KEY, 123)
    settings.setValue(THEME_KEY, "")
    settings.sync()
    typed = GuiPreferences(_ini_settings(ini))
    assert typed.language == "en"
    assert typed.theme == "grey"


def test_preferences_do_not_write_on_read(tmp_path: Path) -> None:
    ini = tmp_path / "empty.ini"
    prefs = GuiPreferences(_ini_settings(ini))
    assert prefs.language == "en"
    assert prefs.theme == "grey"
    prefs._settings.sync()
    if ini.exists():
        text = ini.read_text(encoding="utf-8")
        assert "cs" not in text
        assert "dark" not in text
        assert "light" not in text


def test_invalid_stored_values_do_not_raise_on_window(
    qapp: QApplication, tmp_path: Path
) -> None:
    ini = tmp_path / "bad.ini"
    settings = _ini_settings(ini)
    settings.setValue(LANGUAGE_KEY, "fr")
    settings.setValue(THEME_KEY, "solarized")
    settings.sync()
    window = MainWindow(preferences=GuiPreferences(settings))
    assert window.action_language_en.isChecked()
    assert window.action_theme_grey.isChecked()
    window.close()


def test_settings_menu_exclusive_actions_and_no_toolbar_language(
    qapp: QApplication, tmp_path: Path
) -> None:
    window = _window(qapp, tmp_path)
    toolbar = window.findChild(QToolBar, "main_toolbar")
    settings_menu = window.findChild(QMenu, "menu_settings")
    language_menu = window.findChild(QMenu, "menu_language")
    theme_menu = window.findChild(QMenu, "menu_theme")
    assert toolbar is not None
    assert settings_menu is not None
    assert language_menu is not None
    assert theme_menu is not None
    assert window.findChild(QComboBox, "language_combo") is None
    assert window.findChild(QLabel, "language_label") is None
    assert settings_menu.title() == "Settings"
    assert language_menu.title() == "Language"
    assert theme_menu.title() == "Theme"
    assert window.action_language_en.isChecked()
    assert window.action_language_cs.isChecked() is False
    assert window.action_theme_grey.isChecked()
    assert window._language_group.isExclusive()
    assert window._theme_group.isExclusive()
    assert isinstance(window._language_group, QActionGroup)
    assert isinstance(window._theme_group, QActionGroup)

    english_file = window._menu_file.title()
    window.action_language_cs.trigger()
    qapp.processEvents()
    assert window.action_language_cs.isChecked()
    assert window.action_language_en.isChecked() is False
    assert settings_menu.title() == "Nastavení"
    assert window._menu_file.title() != english_file
    assert window.action_exit.text() == "Konec"
    window.close()

    restored = _window(qapp, tmp_path)
    restored_settings = restored.findChild(QMenu, "menu_settings")
    assert restored.action_language_cs.isChecked()
    assert restored.action_new.text() == "Nový"
    assert restored_settings is not None
    assert restored_settings.title() == "Nastavení"
    restored.close()


def test_system_light_dark_route_and_contrast(qapp: QApplication, tmp_path: Path) -> None:
    assert resolve_appearance(ThemeMode.LIGHT, Qt.ColorScheme.Dark) is ThemeAppearance.LIGHT
    assert resolve_appearance(ThemeMode.DARK, Qt.ColorScheme.Light) is ThemeAppearance.DARK
    assert resolve_appearance(ThemeMode.SYSTEM, Qt.ColorScheme.Light) is ThemeAppearance.LIGHT
    assert resolve_appearance(ThemeMode.SYSTEM, Qt.ColorScheme.Dark) is ThemeAppearance.DARK
    assert resolve_appearance(ThemeMode.SYSTEM, Qt.ColorScheme.Unknown) is ThemeAppearance.LIGHT
    assert colors_for_mode(ThemeMode.SYSTEM, Qt.ColorScheme.Unknown) is LIGHT_COLORS
    assert colors_for_mode(ThemeMode.SYSTEM, Qt.ColorScheme.Dark) is DARK_COLORS

    light_palette = build_palette(LIGHT_COLORS)
    dark_palette = build_palette(DARK_COLORS)
    light_bg = light_palette.color(QPalette.ColorRole.Window)
    light_fg = light_palette.color(QPalette.ColorRole.WindowText)
    dark_bg = dark_palette.color(QPalette.ColorRole.Window)
    dark_fg = dark_palette.color(QPalette.ColorRole.WindowText)
    assert light_bg.lightness() > 180
    assert light_fg.lightness() < 80
    assert dark_bg.lightness() < 50
    assert dark_fg.lightness() > 180
    assert abs(light_bg.lightness() - light_fg.lightness()) > 100
    assert abs(dark_bg.lightness() - dark_fg.lightness()) > 100
    assert light_bg.name().lower() != dark_bg.name().lower()
    assert LIGHT_COLORS.window_background in stylesheet_for(LIGHT_COLORS)
    assert DARK_COLORS.window_background in stylesheet_for(DARK_COLORS)
    assert LIGHT_COLORS.text in stylesheet_for(LIGHT_COLORS)
    assert DARK_COLORS.text in stylesheet_for(DARK_COLORS)
    assert application_stylesheet() == stylesheet_for(GREY_COLORS)
    for scheme in Qt.ColorScheme:
        assert resolve_appearance(ThemeMode.GREY, scheme) is ThemeAppearance.GREY

    window = _window(qapp, tmp_path)
    window.set_theme_mode(ThemeMode.LIGHT)
    qapp.processEvents()
    assert window.theme_mode is ThemeMode.LIGHT
    assert window.resolved_appearance is ThemeAppearance.LIGHT
    assert qapp.palette().color(QPalette.ColorRole.Window).lightness() > 180
    assert LIGHT_COLORS.window_background.lower() in qapp.styleSheet().lower()

    window.set_theme_mode(ThemeMode.DARK)
    qapp.processEvents()
    assert window.resolved_appearance is ThemeAppearance.DARK
    assert qapp.palette().color(QPalette.ColorRole.Window).lightness() < 50
    assert DARK_COLORS.window_background.lower() in qapp.styleSheet().lower()

    window.set_theme_mode(ThemeMode.SYSTEM)
    window._on_system_color_scheme_changed(Qt.ColorScheme.Dark)
    assert window.resolved_appearance is ThemeAppearance.DARK
    window._on_system_color_scheme_changed(Qt.ColorScheme.Light)
    assert window.resolved_appearance is ThemeAppearance.LIGHT
    window._on_system_color_scheme_changed(Qt.ColorScheme.Unknown)
    assert window.resolved_appearance is ThemeAppearance.LIGHT
    window.close()


def test_theme_switch_preserves_document_and_result(
    qapp: QApplication, tmp_path: Path
) -> None:
    window = _window(qapp, tmp_path)
    window.run_analysis()
    result_table = window.findChild(QTableWidget, "result_table")
    assert result_table is not None
    _settle(qapp, lambda: result_table.rowCount() == 4)
    serialized = dumps_nytx(window.session.document)
    request = freeze_request(window.session.document)
    bundle = window.session.result
    assert bundle is not None
    numbers = _result_numbers(result_table)
    dirty = window.session.dirty
    revision = window.session.document.input_revision
    identity = (
        bundle.run.project_id,
        bundle.run.input_revision,
        bundle.run.input_hash,
        bundle.run.method_id,
        bundle.run.method_revision,
    )

    window.set_theme_mode(ThemeMode.LIGHT)
    qapp.processEvents()
    window.set_theme_mode(ThemeMode.DARK)
    qapp.processEvents()
    window.set_theme_mode(ThemeMode.SYSTEM)
    qapp.processEvents()
    assert dumps_nytx(window.session.document) == serialized
    assert freeze_request(window.session.document).input_hash == request.input_hash
    assert window.session.document.input_revision == revision
    assert window.session.dirty is dirty
    assert window.session.result is bundle
    assert (
        bundle.run.project_id,
        bundle.run.input_revision,
        bundle.run.input_hash,
        bundle.run.method_id,
        bundle.run.method_revision,
    ) == identity
    assert _result_numbers(result_table) == numbers

    window.set_theme_mode(ThemeMode.LIGHT)
    window._on_system_color_scheme_changed(Qt.ColorScheme.Dark)
    assert window.resolved_appearance is ThemeAppearance.LIGHT
    assert window.session.result is bundle
    assert window.session.dirty is dirty

    window.set_theme_mode(ThemeMode.SYSTEM)
    window._on_system_color_scheme_changed(Qt.ColorScheme.Dark)
    assert window.resolved_appearance is ThemeAppearance.DARK
    assert window.session.result is bundle
    window.close()


def test_canvas_theme_recolors_without_changing_scene_data(qapp: QApplication) -> None:
    canvas = JointCanvas()
    canvas.apply_theme(DARK_COLORS)
    fasteners = (CanvasFastener("F001", 20.0, 8.0), CanvasFastener("F002", -12.0, -6.0))
    forces = (CanvasForce("L001", 100.0, 40.0, 4.0, 2.0),)
    results = (CanvasResultArrow("F001", 20.0, 8.0, 60.0, 25.0),)
    canvas.set_scene_data(fasteners, forces, results)
    bounds = canvas.bounding_rect_mm()
    canvas.scale(1.25, 1.25)
    transform = canvas.transform()
    dark_bg = canvas.backgroundBrush().color().name().lower()
    dark_names = _scene_pen_and_brush_names(canvas)
    assert dark_bg == DARK_COLORS.canvas_background.lower()
    assert DARK_COLORS.axis.lower() in dark_names
    assert DARK_COLORS.fastener.lower() in dark_names
    assert DARK_COLORS.force.lower() in dark_names
    assert DARK_COLORS.result.lower() in dark_names

    canvas.apply_theme(LIGHT_COLORS)
    light_bg = canvas.backgroundBrush().color().name().lower()
    light_names = _scene_pen_and_brush_names(canvas)
    assert light_bg == LIGHT_COLORS.canvas_background.lower()
    assert light_bg != dark_bg
    assert LIGHT_COLORS.axis.lower() in light_names
    assert LIGHT_COLORS.fastener.lower() in light_names
    assert LIGHT_COLORS.force.lower() in light_names
    assert LIGHT_COLORS.result.lower() in light_names
    assert LIGHT_COLORS.canvas_background.lower() != DARK_COLORS.canvas_background.lower()
    assert canvas._fasteners == fasteners
    assert canvas._forces == forces
    assert canvas._results == results
    assert canvas.bounding_rect_mm() == bounds
    assert canvas.transform() == transform
    canvas.close()


def test_window_title_beamer_shape_and_dirty_bullet(
    qapp: QApplication, tmp_path: Path
) -> None:
    assert __version__ == "2.42"
    window = _window(qapp, tmp_path)
    assert window.windowTitle() == "untitled — JOINTBUTION v2.42"
    window.set_locale("cs")
    assert window.windowTitle() == "bez názvu — JOINTBUTION v2.42"
    window.set_locale("en")

    target = tmp_path / "example.nytx"
    window.save_path(target)
    assert window.session.dirty is False
    assert window.windowTitle() == "example.nytx — JOINTBUTION v2.42"

    name_edit = window.findChild(QLineEdit, "project_name_edit")
    assert name_edit is not None
    name_edit.setText("Changed")
    name_edit.editingFinished.emit()
    qapp.processEvents()
    assert window.session.dirty is True
    assert window.windowTitle() == "● example.nytx — JOINTBUTION v2.42"
    assert "Changed" not in window.windowTitle()

    window.save_path(target)
    assert window.session.dirty is False
    assert window.windowTitle() == "example.nytx — JOINTBUTION v2.42"
    window.close()


def test_file_exit_and_close_share_dirty_guard(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = _window(qapp, tmp_path)
    window.show()
    qapp.processEvents()
    assert window.isVisible()
    assert window.action_exit.text() == "Exit"
    assert window.action_exit.objectName() == "action_exit"

    def fail_exec(self: QMessageBox) -> int:
        raise AssertionError("discard dialog should not appear for a clean document")

    monkeypatch.setattr(QMessageBox, "exec", fail_exec)
    window.close()
    qapp.processEvents()
    assert window.isVisible() is False

    dirty = _window(qapp, tmp_path, "dirty.ini")
    dirty.show()
    qapp.processEvents()
    dirty.session.set_project_name("Changed")
    dirty._update_title()
    assert dirty.session.dirty is True
    dirty._confirm_discard = lambda: False
    dirty.close()
    qapp.processEvents()
    assert dirty.isVisible() is True
    dirty.action_exit.trigger()
    qapp.processEvents()
    assert dirty.isVisible() is True
    dirty._confirm_discard = lambda: True
    dirty.close()
    qapp.processEvents()
    assert dirty.isVisible() is False

    czech = _window(qapp, tmp_path, "cs-exit.ini")
    czech.set_locale("cs")
    assert czech.action_exit.text() == "Konec"
    czech.close()


def test_cancel_close_does_not_join_running_worker(
    qapp: QApplication, tmp_path: Path
) -> None:
    window = _window(qapp, tmp_path)
    window.show()
    qapp.processEvents()
    window.session.set_project_name("Changed")
    gate = threading.Event()
    window.solve_gate = gate
    window.run_analysis()
    thread = window.worker_thread
    assert thread is not None
    assert thread.isRunning()
    window._confirm_discard = lambda: False
    window.close()
    qapp.processEvents()
    assert window.isVisible() is True
    assert thread.isRunning()
    gate.set()
    window._confirm_discard = lambda: True
    window.close()
    qapp.processEvents()
    assert thread.isFinished()


def test_result_headers_use_f_and_internal_q_keys_remain(
    qapp: QApplication, tmp_path: Path
) -> None:
    window = _window(qapp, tmp_path)
    result_table = window.findChild(QTableWidget, "result_table")
    force_table = window.findChild(QTableWidget, "force_table")
    assert result_table is not None
    assert force_table is not None
    assert _header_texts(result_table) == ["ID", "Fx [N]", "Fy [N]", "|F| [N]"]
    assert _header_texts(force_table)[1:3] == ["Fx [N]", "Fy [N]"]
    window.run_analysis()
    _settle(qapp, lambda: result_table.rowCount() == 4)
    numbers = _result_numbers(result_table)
    bundle = window.session.result
    assert bundle is not None
    first = bundle.run.result.fasteners[0]
    assert hasattr(first, "qx_n")
    assert hasattr(first, "qy_n")
    payload = dumps_result_json(bundle)
    envelope = json.loads(payload)
    fastener = envelope["result"]["fasteners"][0]
    assert "qx_n" in fastener
    assert "qy_n" in fastener
    assert "Fx [N]" not in payload
    window.set_locale("cs")
    qapp.processEvents()
    assert _header_texts(result_table) == ["ID", "Fx [N]", "Fy [N]", "|F| [N]"]
    assert _result_numbers(result_table) == numbers
    window.close()


def test_theme_apply_uses_application_palette(qapp: QApplication) -> None:
    apply_application_theme(qapp, LIGHT_COLORS)
    light_window = qapp.palette().color(QPalette.ColorRole.Window)
    light_text = qapp.palette().color(QPalette.ColorRole.WindowText)
    apply_application_theme(qapp, DARK_COLORS)
    dark_window = qapp.palette().color(QPalette.ColorRole.Window)
    dark_text = qapp.palette().color(QPalette.ColorRole.WindowText)
    assert light_window.name().lower() == LIGHT_COLORS.window_background.lower()
    assert light_text.name().lower() == LIGHT_COLORS.text.lower()
    assert dark_window.name().lower() == DARK_COLORS.window_background.lower()
    assert dark_text.name().lower() == DARK_COLORS.text.lower()
    disabled = qapp.palette().color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text)
    assert disabled.lightness() > 40
