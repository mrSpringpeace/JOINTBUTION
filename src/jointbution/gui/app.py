"""Desktop application entry point and public window factory."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QWidget

from jointbution.gui.main_window import MainWindow
from jointbution.gui.settings import GuiPreferences
from jointbution.gui.theme import application_stylesheet

ICON_PATH = Path(__file__).with_name("assets") / "jointbution.ico"


def create_application(argv: list[str] | None = None) -> QApplication:
    """Create the Fusion application before the window applies saved preferences."""

    app = QApplication.instance()
    if isinstance(app, QApplication):
        app.setStyle("Fusion")
        app.setStyleSheet(application_stylesheet())
        return app
    created = QApplication(sys.argv if argv is None else argv)
    created.setOrganizationName("JOINTBUTION")
    created.setApplicationName("JOINTBUTION")
    created.setWindowIcon(QIcon(str(ICON_PATH)))
    created.setStyle("Fusion")
    created.setStyleSheet(application_stylesheet())
    return created


def create_main_window(
    parent: QWidget | None = None,
    *,
    preferences: GuiPreferences | None = None,
) -> MainWindow:
    """Return a new editor window bound to a deterministic untitled document."""

    return MainWindow(parent, preferences=preferences)


def main(argv: list[str] | None = None) -> int:
    app = create_application(argv)
    window = create_main_window()
    window.show()
    return app.exec()
