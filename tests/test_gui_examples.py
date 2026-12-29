"""Examples in the File menu: opened as a new project without a path."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QFileDialog, QLabel, QMenu

from conftest import isolated_gui_preferences
from jointbution.examples import EXAMPLE_NAMES
from jointbution.gui.main_window import MainWindow


@pytest.fixture
def window(qapp: QApplication, tmp_path: Path) -> MainWindow:
    return MainWindow(preferences=isolated_gui_preferences(tmp_path))


def _action(window: MainWindow, name: str) -> QAction:
    action = window.findChild(QAction, f"action_example_{name}")
    assert action is not None
    return action


def test_menu_lists_every_example_in_both_languages(window: MainWindow) -> None:
    menu = window.findChild(QMenu, "menu_examples")
    assert menu is not None
    assert [action.data() for action in menu.actions()] == list(EXAMPLE_NAMES)
    window.action_language_en.trigger()
    english = [action.text() for action in menu.actions()]
    window.action_language_cs.trigger()
    czech = [action.text() for action in menu.actions()]
    assert all(english) and all(czech)
    assert not set(english) & set(czech)


@pytest.mark.parametrize("name", EXAMPLE_NAMES)
def test_example_opens_as_a_new_project(window: MainWindow, name: str) -> None:
    _action(window, name).trigger()
    session = window.session
    assert session.document.project.name != ""
    assert session.path is None
    assert not session.dirty
    notes = window.findChild(QLabel, "project_notes")
    assert notes is not None
    assert notes.text() == session.document.project.notes
    window.new_document()
    assert notes.isHidden()


def test_unsaved_work_is_kept_when_the_user_declines(window: MainWindow) -> None:
    before = window.session.document
    window._confirm_discard = lambda: False  # type: ignore[method-assign]
    _action(window, "overloaded_joint").trigger()
    assert window.session.document is before


def test_save_as_offers_the_joint_suffix_and_open_accepts_the_former_one(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str, str]] = []

    def answer(*args: object) -> tuple[str, str]:
        calls.append((str(args[2]), str(args[3])))
        return "", ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", answer)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", answer)
    window.action_language_en.trigger()
    window.action_save_as.trigger()
    former = tmp_path / "bracket.nytx"
    window.save_path(former)
    window.action_save_as.trigger()
    window.action_open.trigger()
    assert calls == [
        ("", "JOINTBUTION project (*.joint)"),
        (str(tmp_path / "bracket.joint"), "JOINTBUTION project (*.joint)"),
        ("", "JOINTBUTION project (*.joint *.nytx)"),
    ]
