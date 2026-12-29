"""Persistent display preferences for the desktop window.

Language and theme are GUI-only. They are never written into the project
document, input hash, or accepted result. QSettings is injectable so tests
can use a temporary INI file instead of the host's native store.
"""

from __future__ import annotations

from PySide6.QtCore import QSettings

SETTINGS_ORGANIZATION = "JOINTBUTION"
SETTINGS_APPLICATION = "JOINTBUTION"
LANGUAGE_KEY = "ui/language"
THEME_KEY = "ui/theme"
DEFAULT_LANGUAGE = "en"
DEFAULT_THEME = "grey"
SUPPORTED_LANGUAGES = frozenset({"en", "cs"})
SUPPORTED_THEMES = frozenset({"grey", "light", "dark", "system"})


def _native_settings() -> QSettings:
    settings = QSettings(SETTINGS_ORGANIZATION, SETTINGS_APPLICATION)
    settings.setFallbacksEnabled(False)
    return settings


def _as_supported(value: object, allowed: frozenset[str], default: str) -> str:
    if isinstance(value, str) and value in allowed:
        return value
    return default


class GuiPreferences:
    """Read/write adapter around one QSettings object.

    Missing or invalid stored values fall back to English and Grey without
    raising and without rewriting the store. ``sync()`` runs only after a
    language or theme change.
    """

    def __init__(self, settings: QSettings | None = None) -> None:
        self._settings = settings if settings is not None else _native_settings()
        self._settings.setFallbacksEnabled(False)

    @property
    def language(self) -> str:
        return _as_supported(
            self._settings.value(LANGUAGE_KEY),
            SUPPORTED_LANGUAGES,
            DEFAULT_LANGUAGE,
        )

    @property
    def theme(self) -> str:
        return _as_supported(
            self._settings.value(THEME_KEY),
            SUPPORTED_THEMES,
            DEFAULT_THEME,
        )

    def set_language(self, language: str) -> None:
        if language not in SUPPORTED_LANGUAGES:
            raise ValueError(f"Unsupported language {language!r}.")
        self._settings.setValue(LANGUAGE_KEY, language)
        self._settings.sync()

    def set_theme(self, theme: str) -> None:
        if theme not in SUPPORTED_THEMES:
            raise ValueError(f"Unsupported theme {theme!r}.")
        self._settings.setValue(THEME_KEY, theme)
        self._settings.sync()
