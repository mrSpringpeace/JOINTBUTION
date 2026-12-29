"""Design tokens, palettes and Fusion QSS for the desktop window.

The look is shared with the sibling tools: flat surfaces, one blue accent, a
grey shell around white drawing paper. Only containers paint a background;
``QLabel`` stays transparent, so text never sits on a patch of another shade.

ThemeMode is a display preference. Applying a palette or stylesheet must not
edit the authored document.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication


class ThemeMode(StrEnum):
    """Stored theme preference. ``system`` follows the OS color scheme."""

    GREY = "grey"
    LIGHT = "light"
    DARK = "dark"
    SYSTEM = "system"


class ThemeAppearance(StrEnum):
    """Resolved painting. System is never a resolved appearance."""

    GREY = "grey"
    LIGHT = "light"
    DARK = "dark"


@dataclass(frozen=True, slots=True)
class ThemeColors:
    """Named color set for QPalette, QSS and the joint canvas.

    ``shell`` is the menu and status bar, ``window_background`` the working
    surface, ``panel`` navigation and headers, ``raised`` input fields.
    ``ok`` and ``danger`` are verdicts. ``attention`` is an incomplete state
    and never a verdict.
    """

    shell: str
    window_background: str
    panel: str
    raised: str
    border: str
    border_strong: str
    text: str
    secondary_text: str
    muted_text: str
    accent: str
    accent_background: str
    accent_text: str
    on_accent: str
    ok_text: str
    ok_background: str
    danger_text: str
    danger_background: str
    attention_text: str
    attention_background: str
    canvas_background: str
    axis: str
    grid: str
    fastener: str
    force: str
    result: str


GREY_COLORS = ThemeColors(
    shell="#c6cad0",
    window_background="#e9ebee",
    panel="#d4d7dc",
    raised="#f8f9fa",
    border="#bfc4cb",
    border_strong="#a4abb4",
    text="#181d23",
    secondary_text="#3d4650",
    muted_text="#48525c",
    accent="#1b5da6",
    accent_background="#cddff1",
    accent_text="#0f4680",
    on_accent="#ffffff",
    ok_text="#14532f",
    ok_background="#cfe3d6",
    danger_text="#8f1a13",
    danger_background="#f0d4d0",
    attention_text="#6e3a00",
    attention_background="#f2dfc2",
    canvas_background="#ffffff",
    axis="#6b7683",
    grid="#e7eaee",
    fastener="#181d23",
    force="#c45508",
    result="#1b5da6",
)

LIGHT_COLORS = ThemeColors(
    shell="#e6e9ed",
    window_background="#ffffff",
    panel="#f1f3f5",
    raised="#ffffff",
    border="#d2d7dd",
    border_strong="#b4bcc5",
    text="#181d23",
    secondary_text="#414b56",
    muted_text="#59636e",
    accent="#1b5da6",
    accent_background="#dceafa",
    accent_text="#0f4680",
    on_accent="#ffffff",
    ok_text="#1a683b",
    ok_background="#e2f0e7",
    danger_text="#a8241b",
    danger_background="#fbe3e0",
    attention_text="#7d4300",
    attention_background="#fdecd2",
    canvas_background="#ffffff",
    axis="#6b7683",
    grid="#eceff2",
    fastener="#181d23",
    force="#c45508",
    result="#1b5da6",
)

DARK_COLORS = ThemeColors(
    shell="#111316",
    window_background="#1d2126",
    panel="#171a1e",
    raised="#282d34",
    border="#343a43",
    border_strong="#4a525d",
    text="#e2e6eb",
    secondary_text="#b4bcc6",
    muted_text="#949eaa",
    accent="#6aaae8",
    accent_background="#1c3652",
    accent_text="#b9d8f7",
    on_accent="#0c1a28",
    ok_text="#7fcf9a",
    ok_background="#20382a",
    danger_text="#f0998c",
    danger_background="#442420",
    attention_text="#edb768",
    attention_background="#3e301a",
    canvas_background="#14171b",
    axis="#7d8894",
    grid="#23282f",
    fastener="#e2e6eb",
    force="#f0a05a",
    result="#6aaae8",
)

_COLORS_BY_APPEARANCE = {
    ThemeAppearance.GREY: GREY_COLORS,
    ThemeAppearance.LIGHT: LIGHT_COLORS,
    ThemeAppearance.DARK: DARK_COLORS,
}


def resolve_appearance(mode: ThemeMode, system_scheme: Qt.ColorScheme) -> ThemeAppearance:
    """Resolve the stored preference to a paintable appearance.

    Unknown or unsupported system schemes become light so a Windows default
    desktop is readable. Only System follows the system scheme.
    """

    if mode is not ThemeMode.SYSTEM:
        return ThemeAppearance(mode.value)
    if system_scheme == Qt.ColorScheme.Dark:
        return ThemeAppearance.DARK
    return ThemeAppearance.LIGHT


def colors_for_appearance(appearance: ThemeAppearance) -> ThemeColors:
    return _COLORS_BY_APPEARANCE[appearance]


def colors_for_mode(mode: ThemeMode, system_scheme: Qt.ColorScheme) -> ThemeColors:
    return colors_for_appearance(resolve_appearance(mode, system_scheme))


def stylesheet_for(colors: ThemeColors) -> str:
    """Fusion QSS for one resolved color set."""

    c = colors
    return f"""
    QWidget {{ color: {c.text}; font-family: "Segoe UI", "Noto Sans", sans-serif;
        font-size: 9pt; }}
    QMainWindow, QDialog, QMessageBox {{ background: {c.window_background}; }}
    QLabel {{ background: transparent; }}
    QToolTip {{ background: {c.raised}; color: {c.text}; border: 1px solid {c.border}; }}

    QMenuBar {{ background: {c.shell}; border-bottom: 1px solid {c.border}; }}
    QMenuBar::item {{ background: transparent; padding: 5px 10px; }}
    QMenuBar::item:selected {{ background: {c.accent_background}; color: {c.accent_text}; }}
    QMenu {{ background: {c.raised}; border: 1px solid {c.border}; }}
    QMenu::item {{ padding: 5px 22px; }}
    QMenu::item:selected {{ background: {c.accent_background}; color: {c.accent_text}; }}
    QMenu::item:disabled {{ color: {c.muted_text}; }}
    QStatusBar {{ background: {c.shell}; border-top: 1px solid {c.border}; }}
    QStatusBar QLabel {{ color: {c.secondary_text}; }}

    QToolBar {{ background: {c.window_background}; border: none;
        border-bottom: 1px solid {c.border}; spacing: 6px; padding: 5px 6px; }}
    QToolBar::separator {{ background: {c.border}; width: 1px; margin: 4px 4px; }}
    QToolButton {{ background: transparent; border: none; border-radius: 4px; padding: 5px; }}
    QToolButton:hover {{ background: {c.raised}; }}
    QToolButton:checked {{ background: {c.accent_background}; color: {c.accent_text}; }}

    QWidget#navigation_rail {{ background: {c.panel}; border-right: 1px solid {c.border}; }}
    QWidget#navigation_rail QToolButton {{ padding: 8px; }}
    QLabel#page_title {{ font-size: 13pt; font-weight: 600; padding: 2px 0 6px 0; }}
    QLabel#section_title {{ color: {c.secondary_text}; font-weight: 600; }}
    QLabel#analysis_method_hint, QLabel#identity_summary, QLabel#hint_label {{
        color: {c.muted_text}; }}
    QScrollArea, QStackedWidget, QWidget#left_page, QWidget#right_pane {{
        background: {c.window_background}; border: none; }}

    QLineEdit, QComboBox, QPlainTextEdit {{ background: {c.raised};
        border: 1px solid {c.border_strong}; border-radius: 3px; padding: 3px 7px;
        selection-background-color: {c.accent}; selection-color: {c.on_accent}; }}
    QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {{ border-color: {c.accent}; }}
    QLineEdit:disabled, QComboBox:disabled {{ color: {c.muted_text}; background: {c.panel}; }}
    QComboBox::drop-down {{ border: none; width: 20px; }}
    QComboBox QAbstractItemView {{ background: {c.raised}; border: 1px solid {c.border};
        selection-background-color: {c.accent_background};
        selection-color: {c.accent_text}; }}

    QPushButton {{ background: {c.raised}; border: 1px solid {c.border_strong};
        border-radius: 4px; padding: 4px 12px; }}
    QPushButton:hover {{ background: {c.panel}; border-color: {c.accent}; }}
    QPushButton:pressed, QPushButton:checked {{ background: {c.accent_background};
        color: {c.accent_text}; border-color: {c.accent}; }}
    QPushButton:disabled {{ color: {c.muted_text}; border-color: {c.border}; }}
    QPushButton#run_button {{ background: {c.accent}; color: {c.on_accent}; border: none;
        font-weight: 600; padding: 6px 18px; }}
    QPushButton#run_button:hover {{ background: {c.accent_text}; color: {c.canvas_background}; }}
    QPushButton#run_button:disabled {{ background: {c.border}; color: {c.muted_text}; }}

    QLabel#verdict_badge {{ border-radius: 4px; padding: 5px 14px; font-weight: 600;
        background: {c.panel}; color: {c.secondary_text}; }}
    QLabel#verdict_badge[state="pass"] {{ background: {c.ok_background}; color: {c.ok_text}; }}
    QLabel#verdict_badge[state="fail"] {{ background: {c.danger_background};
        color: {c.danger_text}; }}
    QLabel#verdict_badge[state="incomplete"] {{ background: {c.attention_background};
        color: {c.attention_text}; }}
    QLabel[role="notice"] {{ background: {c.attention_background}; color: {c.attention_text};
        border-radius: 3px; padding: 5px 8px; }}
    QLabel#topology_error_label, QLabel#topology_unmatched_warning,
    QLabel#dialog_error_label {{ color: {c.danger_text}; }}

    QTabWidget::pane {{ border: none; border-top: 1px solid {c.border}; }}
    QTabBar {{ qproperty-drawBase: 0; }}
    QTabBar::tab {{ background: transparent; color: {c.secondary_text}; padding: 6px 12px;
        border: none; border-bottom: 2px solid transparent; }}
    QTabBar::tab:selected {{ color: {c.accent_text}; border-bottom-color: {c.accent}; }}
    QTabBar::tab:hover:!selected {{ border-bottom-color: {c.border_strong}; }}

    QTableWidget {{ background: {c.raised}; alternate-background-color: {c.raised};
        border: 1px solid {c.border}; gridline-color: {c.border};
        selection-background-color: {c.accent_background};
        selection-color: {c.accent_text}; }}
    QTableWidget::item:disabled {{ color: {c.muted_text}; }}
    QHeaderView {{ background: {c.panel}; }}
    QHeaderView::section {{ background: {c.panel}; color: {c.secondary_text};
        padding: 4px 6px; border: none; border-right: 1px solid {c.border};
        border-bottom: 1px solid {c.border}; font-weight: 600; }}
    QTableCornerButton::section {{ background: {c.panel}; border: none; }}

    QGroupBox {{ border: none; border-top: 1px solid {c.border}; margin-top: 12px;
        padding: 8px 0 0 0; }}
    QGroupBox::title {{ subcontrol-origin: margin; left: 0; padding: 0 6px 0 0;
        font-weight: 600; }}
    QSplitter::handle {{ background: {c.border}; }}
    QGraphicsView {{ background: {c.canvas_background}; border: none; }}
    QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
    QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 0; }}
    QScrollBar::handle {{ background: {c.border_strong}; border-radius: 4px;
        min-height: 24px; min-width: 24px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    """


def application_stylesheet() -> str:
    """Stylesheet of the default grey theme, used before preferences load."""

    return stylesheet_for(GREY_COLORS)


def build_palette(colors: ThemeColors) -> QPalette:
    """Fusion palette matching one resolved color set."""

    palette = QPalette()
    window = QColor(colors.window_background)
    panel = QColor(colors.panel)
    raised = QColor(colors.raised)
    alternate = QColor(colors.raised)
    text = QColor(colors.text)
    muted = QColor(colors.muted_text)
    disabled = QColor(colors.muted_text)
    accent = QColor(colors.accent)
    selection_text = QColor(colors.on_accent)
    border = QColor(colors.border)

    palette.setColor(QPalette.ColorRole.Window, window)
    palette.setColor(QPalette.ColorRole.WindowText, text)
    palette.setColor(QPalette.ColorRole.Base, raised)
    palette.setColor(QPalette.ColorRole.AlternateBase, alternate)
    palette.setColor(QPalette.ColorRole.Text, text)
    palette.setColor(QPalette.ColorRole.Button, panel)
    palette.setColor(QPalette.ColorRole.ButtonText, text)
    palette.setColor(QPalette.ColorRole.Highlight, accent)
    palette.setColor(QPalette.ColorRole.HighlightedText, selection_text)
    palette.setColor(QPalette.ColorRole.ToolTipBase, panel)
    palette.setColor(QPalette.ColorRole.ToolTipText, text)
    palette.setColor(QPalette.ColorRole.PlaceholderText, muted)
    palette.setColor(QPalette.ColorRole.BrightText, selection_text)
    palette.setColor(QPalette.ColorRole.Link, accent)
    palette.setColor(QPalette.ColorRole.LinkVisited, accent)
    palette.setColor(QPalette.ColorRole.Light, raised)
    palette.setColor(QPalette.ColorRole.Midlight, alternate)
    palette.setColor(QPalette.ColorRole.Mid, border)
    palette.setColor(QPalette.ColorRole.Dark, border)
    palette.setColor(QPalette.ColorRole.Shadow, border)
    palette.setColor(QPalette.ColorRole.Accent, accent)

    disabled_group = QPalette.ColorGroup.Disabled
    palette.setColor(disabled_group, QPalette.ColorRole.WindowText, disabled)
    palette.setColor(disabled_group, QPalette.ColorRole.Text, disabled)
    palette.setColor(disabled_group, QPalette.ColorRole.ButtonText, disabled)
    palette.setColor(disabled_group, QPalette.ColorRole.Highlight, border)
    palette.setColor(disabled_group, QPalette.ColorRole.HighlightedText, muted)
    return palette


def apply_application_theme(app: QApplication, colors: ThemeColors) -> None:
    """Set Fusion, the matching QPalette and QSS on the application."""

    app.setStyle("Fusion")
    app.setPalette(build_palette(colors))
    app.setStyleSheet(stylesheet_for(colors))
