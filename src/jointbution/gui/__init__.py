"""Desktop GUI package. Physics stays in core; this package presents and adapts.

Importing ``jointbution.gui.presenter`` must not load Qt. Window construction
is a lazy factory so headless presenter tests stay Qt-free.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from jointbution.gui.main_window import MainWindow


def create_main_window(parent: Any = None) -> MainWindow:
    from jointbution.gui.app import create_main_window as _create_main_window

    return _create_main_window(parent)


def main(argv: list[str] | None = None) -> int:
    from jointbution.gui.app import main as _main

    return _main(argv)


__all__ = ["create_main_window", "main"]
