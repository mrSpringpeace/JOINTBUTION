"""Main window: tables, canvas bindings, dialogs, and worker lifecycle.

Layout: a rail on the left chooses one input page, the drawing is in the
middle, the assessment and the forces are tabs on the right. The top bar
always shows the verdict over every load set. The load-set selector changes
only what is displayed.

Widgets do not compute fastener forces. Numeric cells are parsed with a
decimal point; Qt locale does not rewrite stored values. The joint panel
reads ``joint_assessment_view`` and does not recompute an allowable.
``fastener_shear_view`` remains available for the shear-only projection.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QLocale, QSize, Qt, QThread
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QCloseEvent,
    QColor,
    QFont,
    QKeySequence,
    QResizeEvent,
    QStandardItemModel,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from jointbution import __version__
from jointbution.core import (
    R1_METHOD_ID,
    R1_METHOD_REVISION,
    AllowableBasisMode,
    AssessmentApplicability,
    AssessmentEvaluation,
    ShearOutLengthRule,
)
from jointbution.core.errors import DomainError
from jointbution.examples import EXAMPLE_NAMES
from jointbution.gui.allowables_dialog import AllowablesDialog
from jointbution.gui.canvas import (
    CanvasFastener,
    CanvasForce,
    CanvasMoment,
    CanvasResultArrow,
    JointCanvas,
)
from jointbution.gui.icons import line_icon
from jointbution.gui.legacy_import import (
    LegacyImportRequest,
    LegacyImportSummary,
    LegacyImportWorkflowError,
    format_legacy_import_report,
    run_legacy_import,
)
from jointbution.gui.legacy_import_dialog import LegacyImportDialog
from jointbution.gui.load_sets_dialog import LoadSetsDialog
from jointbution.gui.preload_dialog import PreloadDialog
from jointbution.gui.presenter import (
    BLANK_ID,
    COMBINATION_LOADS_READ_ONLY,
    DUPLICATE_ID,
    EMPTY_FASTENER_GROUP,
    JOINT_VIEW_ASSESSED,
    JOINT_VIEW_ERROR,
    JOINT_VIEW_NO_RESULT,
    JOINT_VIEW_NO_TOPOLOGY,
    METHOD_COMBO_LEGACY,
    METHOD_COMBO_R0,
    METHOD_COMBO_R1,
    METHOD_REVISION_BY_ID,
    MISSING_STIFFNESS,
    NON_FINITE_VALUE,
    NON_POSITIVE_STIFFNESS,
    NON_POSITIVE_WEIGHT,
    STALE_GUI_RESULT,
    TOPOLOGY_STATUS_DEFINED,
    TOPOLOGY_STATUS_NEEDS_RECONCILIATION,
    TOPOLOGY_STATUS_NOT_DEFINED,
    UNSUPPORTED_METHOD,
    EditorSession,
    FastenerRow,
    FastenerShearRow,
    ForceRow,
    GuiAnalysisJob,
    GuiError,
    JointAssessmentView,
    MomentRow,
    StaleGuiResultError,
    allowable_status_summary,
    assessment_topology_status,
    format_gui_number,
    joint_assessment_view,
    next_numbered_id,
    parse_gui_number,
    parse_gui_optional_stiffness,
)
from jointbution.gui.report_export import report_payload
from jointbution.gui.settings import GuiPreferences
from jointbution.gui.tension_dialog import TensionDialog
from jointbution.gui.theme import (
    ThemeAppearance,
    ThemeMode,
    apply_application_theme,
    colors_for_mode,
    resolve_appearance,
)
from jointbution.gui.topology_editor_dialog import TopologyEditorDialog
from jointbution.gui.worker import R0SolveWorker
from jointbution.i18n import SUPPORTED_LOCALES, MissingMessageKeyError, translate
from jointbution.io import PROJECT_SUFFIX
from jointbution.io.atomic import write_bytes_atomically
from jointbution.io.errors import LegacyNytError, NytxError
from jointbution.orchestration import LoadSetRun, load_set_ids
from jointbution.reporting.envelope_view import (
    STATE_FAIL,
    STATE_INCOMPLETE,
    STATE_NOT_APPLICABLE,
    STATE_NOT_ASSESSED,
    STATE_PASS,
    envelope_view,
)
from jointbution.reporting.model import build_report
from jointbution.reporting.rows import JointCheckRow, connector_force_views
from jointbution.reporting.text import (
    check_detail_lines,
    check_status_text,
    number_text,
    reserve_factor_text,
    shear_missing_label,
)

_DIRTY_TITLE_PREFIX = "● "

_ERROR_DETAIL_KEYS = {
    BLANK_ID: "gui.error.blank_id",
    COMBINATION_LOADS_READ_ONLY: "gui.error.combination_loads_read_only",
    DUPLICATE_ID: "gui.error.duplicate_id",
    EMPTY_FASTENER_GROUP: "gui.error.empty_fastener_group",
    MISSING_STIFFNESS: "gui.error.missing_stiffness",
    NON_FINITE_VALUE: "gui.error.non_finite_value",
    NON_POSITIVE_STIFFNESS: "gui.error.non_positive_stiffness",
    NON_POSITIVE_WEIGHT: "gui.error.non_positive_weight",
    STALE_GUI_RESULT: "gui.error.stale_result",
    UNSUPPORTED_METHOD: "gui.error.unsupported_method",
}

_FASTENER_STIFFNESS_COLUMN = 4
_SHEAR_COLUMN_FASTENER = 0
_SHEAR_COLUMN_PLANE = 1
_SHEAR_COLUMN_PLANE_LOAD = 2
_SHEAR_COLUMN_ALLOWABLE = 3
_SHEAR_COLUMN_RESERVE_FACTOR = 4
_SHEAR_COLUMN_STATUS = 5
_JOINT_HEADERS = (
    "gui.joint.column.check",
    "gui.joint.column.subject",
    "gui.joint.column.demand",
    "gui.joint.column.capacity",
    "gui.joint.column.reserve_factor",
    "gui.joint.column.status",
)
_ENVELOPE_HEADERS = (
    "gui.joint.column.check",
    "gui.joint.column.subject",
    "gui.joint.column.reserve_factor",
    "gui.joint.column.governing_load_set",
    "gui.joint.column.status",
)
_METHOD_COMBO_IDS = (METHOD_COMBO_R0, METHOD_COMBO_R1, METHOD_COMBO_LEGACY)
_METHOD_LABEL_KEYS = {
    METHOD_COMBO_R0: "gui.method.r0",
    METHOD_COMBO_R1: "gui.method.r1",
    METHOD_COMBO_LEGACY: "gui.method.legacy",
}


def _row_state_name(row: JointCheckRow) -> str:
    if row.evaluation is AssessmentEvaluation.PASS:
        return STATE_PASS
    if row.evaluation is AssessmentEvaluation.FAIL:
        return STATE_FAIL
    if row.applicability is AssessmentApplicability.NOT_APPLICABLE:
        return STATE_NOT_APPLICABLE
    return STATE_INCOMPLETE


class MainWindow(QMainWindow):
    """R0/R1 joint editor. Direct open/save methods skip native dialogs."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        preferences: GuiPreferences | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("main_window")
        self.session = EditorSession()
        self._preferences = preferences if preferences is not None else GuiPreferences()
        self._locale = self._preferences.language
        self._theme_mode = ThemeMode(self._preferences.theme)
        self._resolved_appearance = ThemeAppearance.DARK
        self._loading = False
        self._status_kind = "ready"
        self._status_code = ""
        self._status_detail = ""
        self.solve_gate: threading.Event | None = None
        self._worker: R0SolveWorker | None = None
        self._worker_thread: QThread | None = None
        self._run_in_progress = False
        self.last_worker_thread_ident: int | None = None
        self.last_finished_job: GuiAnalysisJob | None = None
        self.last_worker_error: tuple[str, str] | None = None
        self.last_legacy_import_summary: LegacyImportSummary | None = None
        self._build_actions()
        self._build_widgets()
        self._build_menus()
        self._build_toolbar()
        self._sync_language_actions()
        self._sync_theme_actions()
        self._sync_all()
        self._retranslate()
        self._apply_resolved_theme()
        self._connect_system_scheme()
        self.resize(1500, 900)

    @property
    def theme_mode(self) -> ThemeMode:
        return self._theme_mode

    @property
    def resolved_appearance(self) -> ThemeAppearance:
        return self._resolved_appearance

    @property
    def worker_thread(self) -> QThread | None:
        return self._worker_thread

    def open_path(self, path: Path | str) -> None:
        self.session.open_path(path)
        self.last_legacy_import_summary = None
        self._sync_all()
        self._set_status_kind("ready")

    def open_example(self, name: str) -> None:
        self.session.open_example(name)
        self.last_legacy_import_summary = None
        self._sync_all()
        self._set_status_kind("ready")

    def save_path(self, path: Path | str) -> None:
        self.session.save_path(path)
        self._update_title()
        if self.session.result is not None:
            self._set_status_kind("accepted")
        else:
            self._set_status_kind("ready")

    def new_document(self) -> None:
        self.session.new_document()
        self.last_legacy_import_summary = None
        self._sync_all()
        self._set_status_kind("ready")

    def import_legacy_path(self, request: LegacyImportRequest) -> None:
        """Import, save and adopt a project target. Skips dirty confirmation."""

        self.last_legacy_import_summary = None
        outcome = run_legacy_import(request)
        self.session.open_path(request.target)
        self.last_legacy_import_summary = outcome.summary
        self._sync_all()
        self._set_status_kind("imported")

    def set_locale(self, locale: str) -> None:
        if locale not in SUPPORTED_LOCALES:
            raise ValueError(f"Unsupported locale {locale!r}.")
        self._locale = locale
        self._preferences.set_language(locale)
        self._sync_language_actions()
        self._retranslate()

    def set_theme_mode(self, mode: ThemeMode | str) -> None:
        if isinstance(mode, str):
            if mode not in {item.value for item in ThemeMode}:
                raise ValueError(f"Unsupported theme {mode!r}.")
            mode = ThemeMode(mode)
        self._theme_mode = mode
        self._preferences.set_theme(mode.value)
        self._sync_theme_actions()
        self._apply_resolved_theme()

    def run_analysis(self) -> None:
        if self._run_in_progress:
            return
        if self._worker_thread is not None:
            # The result arrives before the thread has left its event loop.
            # Dropping a QThread that still runs aborts the process.
            self._worker_thread.quit()
            self._worker_thread.wait()
            self._worker_thread.deleteLater()
            if self._worker is not None:
                self._worker.deleteLater()
            self._worker = None
            self._worker_thread = None
        try:
            job = self.session.prepare_run()
        except DomainError as exc:
            self._show_error(exc)
            return
        self._run_in_progress = True
        self.action_run.setEnabled(False)
        self._set_status_kind("running")
        thread = QThread()
        worker = R0SolveWorker(job, gate=self.solve_gate)
        worker.moveToThread(thread)
        thread.started.connect(worker.execute)
        worker.finished.connect(self._on_worker_finished, Qt.ConnectionType.QueuedConnection)
        worker.failed.connect(self._on_worker_failed, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(thread.quit, Qt.ConnectionType.DirectConnection)
        worker.failed.connect(thread.quit, Qt.ConnectionType.DirectConnection)
        self._worker = worker
        self._worker_thread = thread
        thread.start()

    def closeEvent(self, event: QCloseEvent) -> None:
        # File/Exit, title-bar close, Alt+F4, New and Open share this discard
        # policy. Cancel must not join a running worker or destroy the window.
        if not self._confirm_discard():
            event.ignore()
            return
        self._join_worker()
        event.accept()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit_allowables_status()

    def _join_worker(self) -> None:
        worker = self._worker
        thread = self._worker_thread
        if worker is not None:
            try:
                worker.finished.disconnect(self._on_worker_finished)
            except RuntimeError:
                pass
            try:
                worker.failed.disconnect(self._on_worker_failed)
            except RuntimeError:
                pass
        if thread is not None and thread.isRunning():
            thread.quit()
            thread.wait()
        self._run_in_progress = False
        self.action_run.setEnabled(True)

    def _build_actions(self) -> None:
        self.action_new = QAction(self)
        self.action_new.setObjectName("action_new")
        self.action_new.setShortcut(QKeySequence.StandardKey.New)
        self.action_new.triggered.connect(self._on_new_triggered)
        self.action_open = QAction(self)
        self.action_open.setObjectName("action_open")
        self.action_open.setShortcut(QKeySequence.StandardKey.Open)
        self.action_open.triggered.connect(self._on_open_triggered)
        self.action_import_nyt = QAction(self)
        self.action_import_nyt.setObjectName("action_import_nyt")
        self.action_import_nyt.triggered.connect(self._on_import_nyt_triggered)
        self.action_save = QAction(self)
        self.action_save.setObjectName("action_save")
        self.action_save.setShortcut(QKeySequence.StandardKey.Save)
        self.action_save.triggered.connect(self._on_save_triggered)
        self.action_save_as = QAction(self)
        self.action_save_as.setObjectName("action_save_as")
        self.action_save_as.setShortcut(QKeySequence.StandardKey.SaveAs)
        self.action_save_as.triggered.connect(self._on_save_as_triggered)
        self.action_exit = QAction(self)
        self.action_exit.setObjectName("action_exit")
        self.action_exit.setShortcut(QKeySequence.StandardKey.Quit)
        self.action_exit.triggered.connect(self.close)
        self.action_edit_topology = QAction(self)
        self.action_edit_topology.setObjectName("action_edit_topology")
        self.action_edit_topology.triggered.connect(self._on_edit_topology)
        self.action_edit_load_sets = QAction(self)
        self.action_edit_load_sets.setObjectName("action_edit_load_sets")
        self.action_edit_load_sets.triggered.connect(self._on_edit_load_sets)
        self.action_edit_tension = QAction(self)
        self.action_edit_tension.setObjectName("action_edit_tension")
        self.action_edit_tension.triggered.connect(self._on_edit_tension)
        self.action_edit_preload = QAction(self)
        self.action_edit_preload.setObjectName("action_edit_preload")
        self.action_edit_preload.triggered.connect(self._on_edit_preload)
        self.action_undo = QAction(self)
        self.action_undo.setObjectName("action_undo")
        self.action_undo.setShortcut(QKeySequence.StandardKey.Undo)
        self.action_undo.triggered.connect(self._on_undo)
        self.action_redo = QAction(self)
        self.action_redo.setObjectName("action_redo")
        self.action_redo.setShortcut(QKeySequence.StandardKey.Redo)
        self.action_redo.triggered.connect(self._on_redo)
        self.action_export_html = QAction(self)
        self.action_export_html.setObjectName("action_export_html")
        self.action_export_html.triggered.connect(lambda: self._on_export(".html"))
        self.action_export_pdf = QAction(self)
        self.action_export_pdf.setObjectName("action_export_pdf")
        self.action_export_pdf.triggered.connect(lambda: self._on_export(".pdf"))
        self.action_export_csv = QAction(self)
        self.action_export_csv.setObjectName("action_export_csv")
        self.action_export_csv.triggered.connect(lambda: self._on_export(".csv"))
        self.action_fit = QAction(self)
        self.action_fit.setObjectName("action_fit")
        self.action_fit.triggered.connect(self._on_fit)
        self.action_coordinates = QAction(self)
        self.action_coordinates.setObjectName("action_coordinates")
        self.action_coordinates.setCheckable(True)
        self.action_coordinates.toggled.connect(self._on_coordinates)
        self.action_edit_allowables = QAction(self)
        self.action_edit_allowables.setObjectName("action_edit_allowables")
        self.action_edit_allowables.triggered.connect(self._on_edit_allowables)
        self.action_run = QAction(self)
        self.action_run.setObjectName("action_run")
        self.action_run.setShortcut(QKeySequence(Qt.Key.Key_F5))
        self.action_run.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.action_run.triggered.connect(self.run_analysis)
        self._language_group = QActionGroup(self)
        self._language_group.setExclusive(True)
        self.action_language_en = QAction(self)
        self.action_language_en.setObjectName("action_language_en")
        self.action_language_en.setCheckable(True)
        self.action_language_cs = QAction(self)
        self.action_language_cs.setObjectName("action_language_cs")
        self.action_language_cs.setCheckable(True)
        self._language_group.addAction(self.action_language_en)
        self._language_group.addAction(self.action_language_cs)
        self._language_group.triggered.connect(self._on_language_group_triggered)
        self._theme_group = QActionGroup(self)
        self._theme_group.setExclusive(True)
        self.action_theme_grey = QAction(self)
        self.action_theme_grey.setObjectName("action_theme_grey")
        self.action_theme_grey.setCheckable(True)
        self.action_theme_system = QAction(self)
        self.action_theme_system.setObjectName("action_theme_system")
        self.action_theme_system.setCheckable(True)
        self.action_theme_light = QAction(self)
        self.action_theme_light.setObjectName("action_theme_light")
        self.action_theme_light.setCheckable(True)
        self.action_theme_dark = QAction(self)
        self.action_theme_dark.setObjectName("action_theme_dark")
        self.action_theme_dark.setCheckable(True)
        self._theme_group.addAction(self.action_theme_grey)
        self._theme_group.addAction(self.action_theme_system)
        self._theme_group.addAction(self.action_theme_light)
        self._theme_group.addAction(self.action_theme_dark)
        self._theme_group.triggered.connect(self._on_theme_group_triggered)
        for action in (
            self.action_new,
            self.action_open,
            self.action_save,
            self.action_save_as,
            self.action_exit,
            self.action_undo,
            self.action_redo,
            self.action_run,
        ):
            self.addAction(action)

    def _build_menus(self) -> None:
        self._menu_file = self.menuBar().addMenu("")
        self._menu_file.setObjectName("menu_file")
        self._menu_file.addAction(self.action_new)
        self._menu_file.addAction(self.action_open)
        self._menu_examples = self._menu_file.addMenu("")
        self._menu_examples.setObjectName("menu_examples")
        self._menu_examples.menuAction().setObjectName("action_examples")
        for name in EXAMPLE_NAMES:
            action = self._menu_examples.addAction("")
            action.setObjectName(f"action_example_{name}")
            action.setData(name)
        self._menu_examples.triggered.connect(self._on_example_triggered)
        self._menu_file.addAction(self.action_import_nyt)
        self._menu_file.addAction(self.action_save)
        self._menu_file.addAction(self.action_save_as)
        self._menu_file.addSeparator()
        self._menu_export = self._menu_file.addMenu("")
        self._menu_export.setObjectName("menu_export")
        self._menu_export.menuAction().setObjectName("action_export")
        for action in (self.action_export_html, self.action_export_pdf, self.action_export_csv):
            self._menu_export.addAction(action)
        self._menu_file.addSeparator()
        self._menu_file.addAction(self.action_exit)
        self._menu_edit = self.menuBar().addMenu("")
        self._menu_edit.setObjectName("menu_edit")
        self._menu_edit.addAction(self.action_undo)
        self._menu_edit.addAction(self.action_redo)
        self._menu_edit.addSeparator()
        self._menu_edit.addAction(self.action_fit)
        self._menu_edit.addAction(self.action_coordinates)
        self._menu_analysis = self.menuBar().addMenu("")
        self._menu_analysis.setObjectName("menu_analysis")
        self._menu_analysis.addAction(self.action_edit_load_sets)
        self._menu_analysis.addAction(self.action_edit_tension)
        self._menu_analysis.addAction(self.action_edit_preload)
        self._menu_analysis.addAction(self.action_edit_topology)
        self._menu_analysis.addAction(self.action_edit_allowables)
        self._menu_analysis.addAction(self.action_run)
        self._menu_settings = self.menuBar().addMenu("")
        self._menu_settings.setObjectName("menu_settings")
        self._menu_language = self._menu_settings.addMenu("")
        self._menu_language.setObjectName("menu_language")
        self._menu_language.addAction(self.action_language_en)
        self._menu_language.addAction(self.action_language_cs)
        self._menu_theme = self._menu_settings.addMenu("")
        self._menu_theme.setObjectName("menu_theme")
        self._menu_theme.addAction(self.action_theme_grey)
        self._menu_theme.addAction(self.action_theme_light)
        self._menu_theme.addAction(self.action_theme_dark)
        self._menu_theme.addAction(self.action_theme_system)

    def _build_toolbar(self) -> None:
        toolbar = QToolBar()
        toolbar.setObjectName("main_toolbar")
        toolbar.setMovable(False)
        self._run_button = QPushButton()
        self._run_button.setObjectName("run_button")
        self._run_button.clicked.connect(self.action_run.trigger)
        self.action_run.enabledChanged.connect(self._run_button.setEnabled)
        toolbar.addWidget(self._run_button)
        toolbar.addSeparator()
        for action in (self.action_new, self.action_open, self.action_save):
            toolbar.addAction(action)
        toolbar.addSeparator()
        for action in (
            self.action_undo,
            self.action_redo,
            self.action_fit,
            self.action_coordinates,
        ):
            toolbar.addAction(action)
        toolbar.addSeparator()
        self._load_set_label = QLabel()
        self._load_set_combo = QComboBox()
        self._load_set_combo.setObjectName("load_set_combo")
        self._load_set_combo.setMinimumWidth(170)
        self._load_set_combo.currentIndexChanged.connect(self._on_load_set_selected)
        self._load_sets_button = QPushButton()
        self._load_sets_button.setObjectName("load_sets_button")
        self._load_sets_button.clicked.connect(self._on_edit_load_sets)
        toolbar.addWidget(self._load_set_label)
        toolbar.addWidget(self._load_set_combo)
        toolbar.addWidget(self._load_sets_button)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        toolbar.addWidget(spacer)
        self._minimum_label = QLabel()
        self._minimum_label.setObjectName("minimum_label")
        self._verdict_badge = QLabel()
        self._verdict_badge.setObjectName("verdict_badge")
        toolbar.addWidget(self._minimum_label)
        toolbar.addWidget(self._verdict_badge)
        self.addToolBar(toolbar)

    def _build_widgets(self) -> None:
        c_locale = QLocale(QLocale.Language.C)
        self._project_id_edit = QLineEdit()
        self._project_id_edit.setObjectName("project_id_edit")
        self._project_id_edit.editingFinished.connect(self._on_project_id_finished)
        self._project_name_edit = QLineEdit()
        self._project_name_edit.setObjectName("project_name_edit")
        self._project_name_edit.editingFinished.connect(self._on_project_name_finished)

        self._project_group = QGroupBox()
        self._project_group.setObjectName("project_group")
        project_form = QFormLayout(self._project_group)
        self._project_id_label = QLabel()
        self._project_name_label = QLabel()
        self._analysis_method_label = QLabel()
        self._analysis_method_label.setObjectName("analysis_method_label")
        self._analysis_method_combo = QComboBox()
        self._analysis_method_combo.setObjectName("analysis_method_combo")
        self._analysis_method_combo.setEditable(False)
        self._populate_analysis_method_combo()
        self._analysis_method_combo.currentIndexChanged.connect(
            self._on_analysis_method_changed
        )
        self._analysis_method_hint = QLabel()
        self._analysis_method_hint.setObjectName("analysis_method_hint")
        self._analysis_method_hint.setWordWrap(True)
        self._topology_status_label = QLabel()
        self._topology_status_label.setObjectName("topology_status_label")
        self._topology_status_label.setWordWrap(True)
        self._topology_edit_button = QPushButton()
        self._topology_edit_button.setObjectName("topology_edit_button")
        self._topology_edit_button.clicked.connect(self._on_edit_topology)
        self._allowables_status_label = QLabel()
        self._allowables_status_label.setObjectName("allowables_status_label")
        self._allowables_status_label.setWordWrap(True)
        self._allowables_edit_button = QPushButton()
        self._allowables_edit_button.setObjectName("allowables_edit_button")
        self._allowables_edit_button.clicked.connect(self._on_edit_allowables)
        project_form.addRow(self._project_id_label, self._project_id_edit)
        project_form.addRow(self._project_name_label, self._project_name_edit)
        project_form.addRow(self._analysis_method_label, self._analysis_method_combo)
        project_form.addRow(self._analysis_method_hint)
        self._project_notes = QLabel()
        self._project_notes.setObjectName("project_notes")
        self._project_notes.setWordWrap(True)
        self._project_notes.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        project_form.addRow(self._project_notes)

        self._fastener_table = self._make_table("fastener_table", 5, c_locale)
        self._fastener_table.itemChanged.connect(self._on_fastener_table_changed)
        self._fastener_add = self._make_button("fastener_add_button", self._add_fastener)
        self._fastener_remove = self._make_button("fastener_remove_button", self._remove_fastener)
        self._fastener_group = self._wrap_table_group(
            "fastener_group",
            self._fastener_table,
            self._fastener_add,
            self._fastener_remove,
        )

        self._force_table = self._make_table("force_table", 5, c_locale)
        self._force_table.itemChanged.connect(self._on_force_table_changed)
        self._force_add = self._make_button("force_add_button", self._add_force)
        self._force_remove = self._make_button("force_remove_button", self._remove_force)
        self._force_group = self._wrap_table_group(
            "force_group",
            self._force_table,
            self._force_add,
            self._force_remove,
        )

        self._moment_table = self._make_table("moment_table", 2, c_locale)
        self._moment_table.itemChanged.connect(self._on_moment_table_changed)
        self._moment_add = self._make_button("moment_add_button", self._add_moment)
        self._moment_remove = self._make_button("moment_remove_button", self._remove_moment)
        self._moment_group = self._wrap_table_group(
            "moment_group",
            self._moment_table,
            self._moment_add,
            self._moment_remove,
        )

        self._combination_notice = QLabel()
        self._combination_notice.setObjectName("combination_notice")
        self._combination_notice.setProperty("role", "notice")
        self._combination_notice.setWordWrap(True)
        self._tension_button = self._make_button("tension_edit_button", self._on_edit_tension)
        self._preload_button = self._make_button("preload_edit_button", self._on_edit_preload)
        self._tension_hint = QLabel()
        self._tension_hint.setObjectName("hint_label")
        self._tension_hint.setWordWrap(True)
        left = self._build_left_pane()

        self.canvas = JointCanvas(self)
        self.canvas.setObjectName("canvas")

        right = self._build_right_pane(c_locale)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName("main_splitter")
        splitter.addWidget(left)
        splitter.addWidget(self.canvas)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        splitter.setSizes([400, 560, 540])
        splitter.setChildrenCollapsible(False)
        self.setCentralWidget(splitter)

        status = QStatusBar()
        status.setObjectName("status_bar")
        self._status_label = QLabel()
        self._status_label.setObjectName("status_label")
        self._load_case_status_label = QLabel()
        self._load_case_status_label.setObjectName("load_case_status_label")
        status.addWidget(self._status_label, 1)
        status.addWidget(self._load_case_status_label, 0)
        self.setStatusBar(status)

    def _build_left_pane(self) -> QWidget:
        """Icon rail and one input page at a time."""

        pages: tuple[tuple[str, tuple[QWidget, ...], int | None], ...] = (
            ("project", (self._project_group,), None),
            ("fasteners", (self._fastener_group,), 0),
            (
                "loads",
                (
                    self._combination_notice,
                    self._force_group,
                    self._moment_group,
                    self._tension_hint,
                    self._tension_button,
                    self._preload_button,
                ),
                1,
            ),
            ("members", (self._topology_status_label, self._topology_edit_button), None),
            ("allowables", (self._allowables_status_label, self._allowables_edit_button), None),
        )
        rail = QWidget()
        rail.setObjectName("navigation_rail")
        rail_layout = QVBoxLayout(rail)
        rail_layout.setContentsMargins(4, 8, 4, 8)
        self._page_stack = QStackedWidget()
        self._page_stack.setObjectName("page_stack")
        self._page_group = QButtonGroup(self)
        self._page_group.setExclusive(True)
        self._page_group.idClicked.connect(self._page_stack.setCurrentIndex)
        self._page_buttons: dict[str, QToolButton] = {}
        self._page_titles: dict[str, QLabel] = {}
        for index, (name, widgets, stretched) in enumerate(pages):
            button = QToolButton()
            button.setObjectName(f"page_button_{name}")
            button.setCheckable(True)
            button.setIconSize(QSize(24, 24))
            self._page_group.addButton(button, index)
            rail_layout.addWidget(button)
            self._page_buttons[name] = button
            title = QLabel()
            title.setObjectName("page_title")
            self._page_titles[name] = title
            page = QWidget()
            page.setObjectName("left_page")
            layout = QVBoxLayout(page)
            layout.setContentsMargins(10, 8, 10, 8)
            layout.setSpacing(8)
            layout.addWidget(title)
            for position, widget in enumerate(widgets):
                layout.addWidget(widget, 1 if stretched is not None and position >= stretched
                                 and isinstance(widget, QGroupBox) else 0)
            if stretched is None:
                layout.addStretch(1)
            self._page_stack.addWidget(page)
        rail_layout.addStretch(1)
        self.show_page("fasteners")
        pane = QWidget()
        pane.setObjectName("left_pane")
        pane_layout = QHBoxLayout(pane)
        pane_layout.setContentsMargins(0, 0, 0, 0)
        pane_layout.setSpacing(0)
        pane_layout.addWidget(rail)
        pane_layout.addWidget(self._page_stack, 1)
        return pane

    def show_page(self, name: str) -> None:
        """Open one input page. The rail button follows."""

        button = self._page_buttons[name]
        button.setChecked(True)
        self._page_stack.setCurrentIndex(self._page_group.id(button))

    def _build_right_pane(self, c_locale: QLocale) -> QWidget:
        self._result_table = self._make_table("result_table", 4, c_locale)
        self._result_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._result_group = QGroupBox()
        self._result_group.setObjectName("result_group")
        QVBoxLayout(self._result_group).addWidget(self._result_table)
        self._summary_group = QGroupBox()
        self._summary_group.setObjectName("summary_group")
        self._identity_summary = self._make_text("identity_summary")
        QVBoxLayout(self._summary_group).addWidget(self._identity_summary)
        forces_page = QWidget()
        forces_page.setObjectName("left_page")
        forces_layout = QVBoxLayout(forces_page)
        forces_layout.addWidget(self._result_group, 1)
        forces_layout.addWidget(self._summary_group)

        self._shear_check_summary = self._make_text("shear_check_summary")
        self._assessment_notice = self._make_text("assessment_notice")
        self._assessment_notice.setProperty("role", "notice")
        self._envelope_button = QPushButton()
        self._envelope_button.setObjectName("envelope_button")
        self._selected_button = QPushButton()
        self._selected_button.setObjectName("selected_button")
        self._assessment_view_group = QButtonGroup(self)
        view_row = QHBoxLayout()
        for index, button in enumerate((self._envelope_button, self._selected_button)):
            button.setCheckable(True)
            self._assessment_view_group.addButton(button, index)
            view_row.addWidget(button)
        view_row.addStretch(1)
        self._envelope_table = self._make_table("envelope_table", 5, c_locale)
        self._shear_check_table = self._make_table("shear_check_table", 6, c_locale)
        for table in (self._envelope_table, self._shear_check_table):
            table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            # Check names and states are words; they must not be cut off.
            header = table.horizontalHeader()
            header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(
                table.columnCount() - 1, QHeaderView.ResizeMode.Stretch
            )
        self._envelope_table.itemDoubleClicked.connect(self._on_envelope_row_opened)
        self._shear_check_table.itemSelectionChanged.connect(self._show_selected_check)
        self._assessment_stack = QStackedWidget()
        self._assessment_stack.addWidget(self._envelope_table)
        self._assessment_stack.addWidget(self._shear_check_table)
        self._assessment_view_group.idClicked.connect(self._show_assessment_view)
        self._check_detail = self._make_text("check_detail")
        self._shear_check_group = QGroupBox()
        self._shear_check_group.setObjectName("shear_check_group")
        shear_layout = QVBoxLayout(self._shear_check_group)
        shear_layout.addWidget(self._shear_check_summary)
        shear_layout.addWidget(self._assessment_notice)
        shear_layout.addLayout(view_row)
        shear_layout.addWidget(self._assessment_stack, 1)
        shear_layout.addWidget(self._check_detail)
        assessment_page = QWidget()
        assessment_page.setObjectName("left_page")
        QVBoxLayout(assessment_page).addWidget(self._shear_check_group)

        self._right_tabs = QTabWidget()
        self._right_tabs.setObjectName("right_tabs")
        self._right_tabs.addTab(forces_page, "")
        self._right_tabs.addTab(assessment_page, "")
        self._show_assessment_view(1)
        right = QWidget()
        right.setObjectName("right_pane")
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.addWidget(self._right_tabs)
        return right

    def _make_text(self, object_name: str) -> QLabel:
        label = QLabel()
        label.setObjectName(object_name)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        return label

    def _make_table(self, object_name: str, columns: int, locale: QLocale) -> QTableWidget:
        table = QTableWidget(0, columns)
        table.setObjectName(object_name)
        table.setLocale(locale)
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        return table

    def _make_button(self, object_name: str, handler: Callable[[], None]) -> QPushButton:
        button = QPushButton()
        button.setObjectName(object_name)
        button.clicked.connect(handler)
        return button

    def _wrap_table_group(
        self,
        object_name: str,
        table: QTableWidget,
        add_button: QPushButton,
        remove_button: QPushButton,
    ) -> QGroupBox:
        group = QGroupBox()
        group.setObjectName(object_name)
        layout = QVBoxLayout(group)
        buttons = QHBoxLayout()
        buttons.addWidget(add_button)
        buttons.addWidget(remove_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        layout.addWidget(table)
        return group

    def _tr(self, key: str, **values: object) -> str:
        return translate(self._locale, key, **values)

    def _retranslate(self) -> None:
        self._menu_file.setTitle(self._tr("gui.menu.file"))
        self._menu_edit.setTitle(self._tr("gui.menu.edit"))
        self._menu_analysis.setTitle(self._tr("gui.menu.analysis"))
        self._menu_settings.setTitle(self._tr("gui.menu.settings"))
        self._menu_language.setTitle(self._tr("gui.menu.language"))
        self._menu_theme.setTitle(self._tr("gui.menu.theme"))
        self.action_new.setText(self._tr("gui.action.new"))
        self.action_open.setText(self._tr("gui.action.open"))
        self.action_import_nyt.setText(self._tr("gui.action.import_nyt"))
        self.action_save.setText(self._tr("gui.action.save"))
        self.action_save_as.setText(self._tr("gui.action.save_as"))
        self.action_exit.setText(self._tr("gui.action.exit"))
        self.action_edit_topology.setText(self._tr("gui.action.edit_topology"))
        self.action_edit_allowables.setText(self._tr("gui.action.edit_allowables"))
        self.action_edit_load_sets.setText(self._tr("gui.action.edit_load_sets"))
        self.action_edit_tension.setText(self._tr("gui.action.edit_tension"))
        self.action_edit_preload.setText(self._tr("gui.action.edit_preload"))
        self._menu_examples.setTitle(self._tr("gui.menu.examples"))
        for action in self._menu_examples.actions():
            action.setText(self._tr(f"gui.example.{action.data()}"))
        self._menu_export.setTitle(self._tr("gui.menu.export"))
        self.action_export_html.setText(self._tr("gui.action.export_html"))
        self.action_export_pdf.setText(self._tr("gui.action.export_pdf"))
        self.action_export_csv.setText(self._tr("gui.action.export_csv"))
        self.action_undo.setText(self._tr("gui.action.undo"))
        self.action_redo.setText(self._tr("gui.action.redo"))
        self.action_fit.setText(self._tr("gui.action.fit"))
        self.action_coordinates.setText(self._tr("gui.action.coordinates"))
        self.action_run.setText(self._tr("gui.action.run"))
        self._run_button.setText(self._tr("gui.button.run"))
        self._load_set_label.setText(self._tr("gui.label.load_set"))
        self._load_sets_button.setText(self._tr("gui.button.edit"))
        self._load_sets_button.setToolTip(self._tr("gui.action.edit_load_sets"))
        self._tension_button.setText(self._tr("gui.action.edit_tension"))
        self._preload_button.setText(self._tr("gui.action.edit_preload"))
        self._tension_hint.setText(self._tr("gui.hint.tension_button"))
        self._combination_notice.setText(self._tr("gui.hint.combination_read_only"))
        self._envelope_button.setText(self._tr("gui.button.view_envelope"))
        self._selected_button.setText(self._tr("gui.button.view_selected"))
        self._right_tabs.setTabText(0, self._tr("gui.tab.forces"))
        self._right_tabs.setTabText(1, self._tr("gui.tab.assessment"))
        for name, button in self._page_buttons.items():
            button.setToolTip(self._tr(f"gui.page.{name}"))
            self._page_titles[name].setText(self._tr(f"gui.page.{name}"))
        self._topology_edit_button.setText(self._tr("gui.button.edit"))
        self._allowables_edit_button.setText(self._tr("gui.button.edit"))
        self._sync_topology_status()
        self.action_language_en.setText(self._tr("gui.action.language_en"))
        self.action_language_cs.setText(self._tr("gui.action.language_cs"))
        self.action_theme_grey.setText(self._tr("gui.action.theme_grey"))
        self.action_theme_system.setText(self._tr("gui.action.theme_system"))
        self.action_theme_light.setText(self._tr("gui.action.theme_light"))
        self.action_theme_dark.setText(self._tr("gui.action.theme_dark"))
        self._project_group.setTitle(self._tr("gui.group.project"))
        self._project_id_label.setText(self._tr("gui.label.project_id"))
        self._project_name_label.setText(self._tr("gui.label.project_name"))
        self._analysis_method_label.setText(self._tr("gui.label.analysis_method"))
        self._analysis_method_hint.setText(self._tr("gui.hint.stiffness"))
        self._retranslate_analysis_method_combo()
        self._fastener_group.setTitle(self._tr("gui.group.fasteners"))
        self._force_group.setTitle(self._tr("gui.group.forces"))
        self._moment_group.setTitle(self._tr("gui.group.free_moments"))
        self._result_group.setTitle(self._tr("gui.group.results"))
        self._shear_check_group.setTitle(self._tr("gui.joint.group.title"))
        self._summary_group.setTitle(self._tr("gui.group.summary"))
        self._fastener_add.setText(self._tr("gui.button.add"))
        self._fastener_remove.setText(self._tr("gui.button.remove"))
        self._force_add.setText(self._tr("gui.button.add"))
        self._force_remove.setText(self._tr("gui.button.remove"))
        self._moment_add.setText(self._tr("gui.button.add"))
        self._moment_remove.setText(self._tr("gui.button.remove"))
        self._set_headers(
            self._fastener_table,
            (
                "gui.column.id",
                "gui.column.x_mm",
                "gui.column.y_mm",
                "gui.column.weight",
                "gui.column.stiffness",
            ),
        )
        self._set_headers(
            self._force_table,
            (
                "gui.column.id",
                "gui.column.fx_n",
                "gui.column.fy_n",
                "gui.column.x_mm",
                "gui.column.y_mm",
            ),
        )
        self._set_headers(self._moment_table, ("gui.column.id", "gui.column.mz"))
        self._set_headers(
            self._result_table,
            ("gui.column.id", "gui.column.qx_n", "gui.column.qy_n", "gui.column.q_mag"),
        )
        self._set_headers(self._shear_check_table, _JOINT_HEADERS)
        self._set_headers(self._envelope_table, _ENVELOPE_HEADERS)
        self._update_title()
        self._update_summary()
        self._load_shear_check()
        self._refresh_status_text()

    def _set_headers(self, table: QTableWidget, keys: tuple[str, ...]) -> None:
        for index, key in enumerate(keys):
            item = QTableWidgetItem(self._tr(key))
            if key == "gui.column.stiffness":
                item.setToolTip(self._tr("gui.column.stiffness_tooltip"))
            elif key == "gui.joint.column.reserve_factor":
                item.setToolTip(self._tr("gui.joint.column.reserve_factor_tooltip"))
            table.setHorizontalHeaderItem(index, item)

    def _disable_legacy_method_item(self) -> None:
        model = self._analysis_method_combo.model()
        if not isinstance(model, QStandardItemModel):
            return
        legacy_item = model.item(_METHOD_COMBO_IDS.index(METHOD_COMBO_LEGACY))
        if legacy_item is not None:
            legacy_item.setEnabled(False)

    def _populate_analysis_method_combo(self) -> None:
        blocked = self._analysis_method_combo.blockSignals(True)
        self._analysis_method_combo.clear()
        for method_id in _METHOD_COMBO_IDS:
            self._analysis_method_combo.addItem("", method_id)
        self._disable_legacy_method_item()
        self._analysis_method_combo.blockSignals(blocked)

    def _retranslate_analysis_method_combo(self) -> None:
        blocked = self._analysis_method_combo.blockSignals(True)
        current = self._analysis_method_combo.currentData()
        for index in range(self._analysis_method_combo.count()):
            method_id = self._analysis_method_combo.itemData(index)
            key = _METHOD_LABEL_KEYS.get(method_id) if isinstance(method_id, str) else None
            self._analysis_method_combo.setItemText(
                index,
                self._tr(key) if key is not None else "",
            )
        found = self._analysis_method_combo.findData(current)
        if found >= 0:
            self._analysis_method_combo.setCurrentIndex(found)
        self._disable_legacy_method_item()
        self._analysis_method_combo.blockSignals(blocked)

    def _sync_method_combo(self) -> None:
        method_id = self.session.document.analysis_settings.method_id
        blocked = self._analysis_method_combo.blockSignals(True)
        index = self._analysis_method_combo.findData(method_id)
        if index >= 0:
            self._analysis_method_combo.setCurrentIndex(index)
        self._analysis_method_combo.blockSignals(blocked)

    def _sync_all(self) -> None:
        self._loading = True
        self._project_id_edit.setText(self.session.document.project.project_id)
        self._project_name_edit.setText(self.session.document.project.name)
        self._project_name_edit.setCursorPosition(0)
        notes = self.session.document.project.notes or ""
        self._project_notes.setText(notes)
        self._project_notes.setVisible(notes != "")
        self._sync_method_combo()
        self._load_fastener_table()
        self._load_active_loads()
        self._loading = False
        self._refresh_outputs()
        self._update_title()
        self._refresh_status_text()
        self._sync_topology_status()

    def _load_active_loads(self) -> None:
        """Selector and load tables of the active set. A combination is read-only."""

        blocked = self._load_set_combo.blockSignals(True)
        self._load_set_combo.clear()
        document = self.session.document
        titles = {case.case_id: case.title for case in document.load_cases}
        titles.update({item.combination_id: item.title for item in document.load_combinations})
        for load_set_id, title in titles.items():
            self._load_set_combo.addItem(
                f"{load_set_id} — {title}" if title else load_set_id, load_set_id
            )
        self._load_set_combo.setCurrentIndex(
            self._load_set_combo.findData(self.session.active_load_set_id)
        )
        self._load_set_combo.setEnabled(len(titles) > 1)
        self._load_set_combo.blockSignals(blocked)
        self._load_force_table()
        self._load_moment_table()
        editable = self.session.loads_editable
        triggers = (
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
            | QAbstractItemView.EditTrigger.AnyKeyPressed
            if editable
            else QAbstractItemView.EditTrigger.NoEditTriggers
        )
        for table in (self._force_table, self._moment_table):
            table.setEditTriggers(triggers)
        for button in (
            self._force_add,
            self._force_remove,
            self._moment_add,
            self._moment_remove,
        ):
            button.setEnabled(editable)
        self._combination_notice.setVisible(not editable)

    def _on_load_set_selected(self, index: int) -> None:
        load_set_id = self._load_set_combo.itemData(index)
        if not isinstance(load_set_id, str):
            return
        self.session.set_active_load_set(load_set_id)
        self._load_active_loads()
        self._refresh_outputs()
        self._refresh_load_case_status()

    def _on_edit_load_sets(self) -> None:
        self._run_edit_dialog(LoadSetsDialog(self.session, self._tr, self))

    def _on_edit_tension(self) -> None:
        self._run_edit_dialog(TensionDialog(self.session, self._tr, self))

    def _on_edit_preload(self) -> None:
        self._run_edit_dialog(PreloadDialog(self.session, self._tr, self))

    def _run_edit_dialog(self, dialog: QDialog) -> None:
        revision = self.session.document.input_revision
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()
        if self.session.document.input_revision != revision:
            self._sync_all()
            self._after_user_edit()

    def _on_undo(self) -> None:
        self.session.undo()
        self._sync_all()
        self._after_user_edit()

    def _on_redo(self) -> None:
        self.session.redo()
        self._sync_all()
        self._after_user_edit()

    def _on_export(self, suffix: str) -> None:
        stem = self.session.path.stem if self.session.path is not None else "report"
        folder = self.session.path.parent if self.session.path is not None else Path()
        chosen, _filter = QFileDialog.getSaveFileName(
            self,
            self._tr("gui.dialog.export_title"),
            str(folder / f"{stem}{suffix}"),
            f"{suffix[1:].upper()} (*{suffix})",
        )
        if chosen:
            target = Path(chosen)
            self.export_report(
                target if target.suffix.lower() == suffix else Path(f"{target}{suffix}")
            )

    def export_report(self, path: Path) -> None:
        """Write the report of the accepted run. The suffix chooses the format."""

        run = self.session.run
        if run is None:
            return
        report = build_report(self.session.document, run, self.session.envelope)
        payload = report_payload(report, path.suffix, self._tr, self._locale)
        try:
            write_bytes_atomically(path, payload)
        except OSError:
            self._set_status_kind(
                "error", code="EXPORT_FAILED", detail=self._tr("gui.error.export_failed")
            )
            return
        self._set_status_kind("exported")

    def _on_fit(self) -> None:
        self.canvas.fit_to_view()

    def _on_coordinates(self, shown: bool) -> None:
        self.canvas.set_show_coordinates(shown)

    def _show_assessment_view(self, index: int) -> None:
        """0 is the envelope over all load sets, 1 the selected load set."""

        self._assessment_stack.setCurrentIndex(index)
        button = self._assessment_view_group.button(index)
        if button is not None:
            button.setChecked(True)
        self._show_selected_check()

    def _show_selected_check(self) -> None:
        """Explain the chosen check under the table, not only in a tooltip."""

        text = ""
        if self._assessment_stack.currentIndex() == 1:
            selected = self._shear_check_table.selectedItems()
            text = selected[0].toolTip() if selected else ""
        self._check_detail.setText(text)
        self._check_detail.setVisible(text != "")

    def _on_envelope_row_opened(self, item: QTableWidgetItem) -> None:
        first = self._envelope_table.item(item.row(), 0)
        load_set_id = None if first is None else first.data(Qt.ItemDataRole.UserRole)
        index = self._load_set_combo.findData(load_set_id)
        if index >= 0:
            self._load_set_combo.setCurrentIndex(index)
        self._show_assessment_view(1)
        self._shear_check_table.selectRow(item.row())

    def _load_envelope(self) -> None:
        """Top bar, notices and the envelope table. All of it covers every set."""

        view = envelope_view(self.session.envelope, self.session.run)
        not_assessed = view.state == STATE_NOT_ASSESSED
        hint = self._tr("gui.notice.strength_not_assessed") if not_assessed else ""
        self._verdict_badge.setText(self._tr(f"gui.verdict.{view.state}"))
        self._verdict_badge.setToolTip(hint)
        self._verdict_badge.setProperty("state", view.state)
        self._verdict_badge.style().unpolish(self._verdict_badge)
        self._verdict_badge.style().polish(self._verdict_badge)
        minimum = view.minimum
        if minimum is None:
            self._minimum_label.setText("")
        else:
            self._minimum_label.setText(
                self._tr(
                    "gui.label.minimum",
                    value=reserve_factor_text(minimum.reserve_factor),
                    check=self._tr(f"gui.joint.kind.{minimum.kind.value}"),
                    subject=minimum.subject,
                    load_set=minimum.governing_load_set_id or "",
                )
            )
        notices = [
            self._tr("gui.notice.load_set_failed", id=load_set_id, code=code)
            for load_set_id, code in view.failed_load_sets
        ]
        if hint:
            notices.append(hint)
        if view.rows and not view.tension_assessed:
            notices.append(self._tr("gui.notice.tension_not_assessed"))
        self._assessment_notice.setText("\n".join(notices))
        self._assessment_notice.setVisible(bool(notices))
        table = self._envelope_table
        table.setRowCount(len(view.rows))
        for index, row in enumerate(view.rows):
            status = self._tr(f"gui.envelope.state.{row.state}")
            if row.load_set_ids:
                status = f"{status}: {', '.join(row.load_set_ids)}"
            cells = (
                self._tr(f"gui.joint.kind.{row.kind.value}"),
                row.subject,
                reserve_factor_text(row.reserve_factor),
                row.governing_load_set_id or "",
                status,
            )
            for column, text in enumerate(cells):
                self._set_text_item(table, index, column, text)
                item = table.item(index, column)
                if item is None:
                    continue
                item.setToolTip(text)
                if column == 0:
                    # A failed check opens where it fails, not at the lowest RF only.
                    target = row.governing_load_set_id or next(iter(row.load_set_ids), None)
                    item.setData(Qt.ItemDataRole.UserRole, target)
                if column == 2:
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                if column == 4:
                    item.setForeground(self._state_color(row.state))

    def _state_color(self, state: str) -> QColor:
        colors = colors_for_mode(self._theme_mode, self._system_color_scheme())
        return QColor(
            {
                STATE_PASS: colors.ok_text,
                STATE_FAIL: colors.danger_text,
                STATE_INCOMPLETE: colors.attention_text,
            }.get(state, colors.muted_text)
        )

    def _refresh_outputs(self) -> None:
        results: tuple[CanvasResultArrow, ...] = ()
        if self.session.result is not None:
            results = tuple(
                CanvasResultArrow(
                    fastener_id=item.fastener_id,
                    x_mm=item.x_mm,
                    y_mm=item.y_mm,
                    qx_n=item.qx_n,
                    qy_n=item.qy_n,
                )
                for item in connector_force_views(self.session.result)
            )
        self.canvas.set_scene_data(
            fasteners=tuple(
                CanvasFastener(
                    fastener_id=item.fastener_id,
                    x_mm=item.x.convert_to("mm").value,
                    y_mm=item.y.convert_to("mm").value,
                )
                for item in self.session.document.analysis_input.fasteners
            ),
            forces=tuple(
                CanvasForce(
                    load_id=item.load_id,
                    fx_n=item.fx.convert_to("N").value,
                    fy_n=item.fy.convert_to("N").value,
                    x_mm=item.x.convert_to("mm").value,
                    y_mm=item.y.convert_to("mm").value,
                )
                for item in self.session.authored_forces()
            ),
            results=results,
            moments=tuple(
                CanvasMoment(
                    load_id=item.load_id,
                    mz_n_mm=item.mz.convert_to("N*mm").value,
                )
                for item in self.session.authored_moments()
            ),
        )
        self._load_result_table()
        self._load_shear_check()
        self._update_summary()
        self._update_title()
        # Only a result of the shown document can be exported.
        self._menu_export.setEnabled(self.session.run is not None)
        self.action_undo.setEnabled(self.session.can_undo)
        self.action_redo.setEnabled(self.session.can_redo)

    def _after_user_edit(self) -> None:
        self._refresh_outputs()
        self._sync_topology_status()
        if self._run_in_progress:
            self._set_status_kind("stale")
        elif self.session.dirty:
            self._set_status_kind("modified")

    def _sync_topology_status(self) -> None:
        status = assessment_topology_status(self.session.document)
        if status.kind == TOPOLOGY_STATUS_NOT_DEFINED:
            text = self._tr("gui.topology.status.not_defined")
        elif status.kind == TOPOLOGY_STATUS_NEEDS_RECONCILIATION:
            text = self._tr("gui.topology.status.needs_reconciliation")
        elif status.kind == TOPOLOGY_STATUS_DEFINED:
            text = self._tr(
                "gui.topology.status.defined",
                member_count=str(status.member_count),
                layer_count=str(status.layer_count),
                plane_count=str(status.plane_count),
            )
        else:
            text = self._tr("gui.topology.status.not_defined")
        self._topology_status_label.setText(text)
        self._sync_allowables_status()

    def _allowables_mode_text(self, mode: AllowableBasisMode) -> str:
        if mode is AllowableBasisMode.STATISTICAL_BASIS:
            basis = self.session.document.assessment_settings.required_statistical_basis
            letter = "" if basis is None else self._tr(f"gui.allowables.basis.{basis.value}")
            return self._tr("gui.allowables.mode.statistical_basis", basis=letter)
        return self._tr("gui.allowables.mode.single_value")

    def _check_set_text(self) -> str:
        check_set = self.session.document.assessment_settings.check_set
        return self._tr(f"gui.joint.check_set.{check_set.value}")

    def _shear_out_rule_text(self) -> str:
        rule = self.session.document.assessment_settings.shear_out_length_rule
        if rule is ShearOutLengthRule.FORTY_DEGREE:
            key = "gui.allowables.radio.shear_out_forty_degree"
        else:
            key = "gui.allowables.radio.shear_out_edge_minus_radius"
        return self._tr(key)

    def _sync_allowables_status(self) -> None:
        snapshot_count, allowable_count, mode = allowable_status_summary(self.session.document)
        mode_text = self._allowables_mode_text(mode)
        check_set_text = self._check_set_text()
        rule_text = self._shear_out_rule_text()
        if snapshot_count == 0:
            text = self._tr(
                "gui.allowables.status.none",
                mode=mode_text,
                check_set=check_set_text,
                rule=rule_text,
            )
        else:
            text = self._tr(
                "gui.allowables.status.summary",
                snapshot_count=str(snapshot_count),
                allowable_count=str(allowable_count),
                mode=mode_text,
                check_set=check_set_text,
                rule=rule_text,
            )
        self._allowables_status_label.setText(text)
        self._fit_allowables_status()

    def _fit_allowables_status(self) -> None:
        """Give the wrapped check-set status its height-for-width.

        A form row otherwise keeps the one-line label height and clips the
        check-set name. The minimum is set only when it changes, so a resize
        does not recurse.
        """

        label = self._allowables_status_label
        width = label.width()
        if width < 40:
            return
        needed = label.heightForWidth(width)
        if needed > 0 and label.minimumHeight() != needed:
            label.setMinimumHeight(needed)
            label.updateGeometry()

    def _on_edit_allowables(self) -> None:
        revision = self.session.document.input_revision
        dialog = AllowablesDialog(self.session, translator=self._tr, parent=self)
        try:
            dialog.exec()
        finally:
            # A parented dialog otherwise lives as long as the window.
            dialog.deleteLater()
        if self.session.document.input_revision != revision:
            self._after_user_edit()

    def _on_edit_topology(self) -> None:
        dialog = TopologyEditorDialog(self.session, translator=self._tr, parent=self)
        try:
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
        finally:
            dialog.deleteLater()
        if not accepted:
            return
        self._after_user_edit()

    def _load_fastener_table(self) -> None:
        blocked = self._fastener_table.blockSignals(True)
        rows = self.session.document.analysis_input.fasteners
        self._fastener_table.setRowCount(len(rows))
        for index, item in enumerate(rows):
            self._set_text_item(self._fastener_table, index, 0, item.fastener_id)
            self._set_number_item(self._fastener_table, index, 1, item.x.convert_to("mm").value)
            self._set_number_item(self._fastener_table, index, 2, item.y.convert_to("mm").value)
            self._set_number_item(
                self._fastener_table,
                index,
                3,
                item.relative_weight.convert_to("dimensionless").value,
            )
            stiffness = item.scalar_stiffness
            self._set_optional_number_item(
                self._fastener_table,
                index,
                _FASTENER_STIFFNESS_COLUMN,
                None if stiffness is None else stiffness.convert_to("N/mm").value,
            )
        self._fastener_table.blockSignals(blocked)

    def _load_force_table(self) -> None:
        blocked = self._force_table.blockSignals(True)
        rows = self.session.authored_forces()
        self._force_table.setRowCount(len(rows))
        for index, item in enumerate(rows):
            self._set_text_item(self._force_table, index, 0, item.load_id)
            self._set_number_item(self._force_table, index, 1, item.fx.convert_to("N").value)
            self._set_number_item(self._force_table, index, 2, item.fy.convert_to("N").value)
            self._set_number_item(self._force_table, index, 3, item.x.convert_to("mm").value)
            self._set_number_item(self._force_table, index, 4, item.y.convert_to("mm").value)
        self._force_table.blockSignals(blocked)

    def _load_moment_table(self) -> None:
        blocked = self._moment_table.blockSignals(True)
        rows = self.session.authored_moments()
        self._moment_table.setRowCount(len(rows))
        for index, item in enumerate(rows):
            self._set_text_item(self._moment_table, index, 0, item.load_id)
            self._set_number_item(self._moment_table, index, 1, item.mz.convert_to("N*mm").value)
        self._moment_table.blockSignals(blocked)

    def _load_result_table(self) -> None:
        blocked = self._result_table.blockSignals(True)
        if self.session.result is None:
            self._result_table.setRowCount(0)
            self._result_table.blockSignals(blocked)
            return
        rows = connector_force_views(self.session.result)
        self._result_table.setRowCount(len(rows))
        for index, item in enumerate(rows):
            self._set_text_item(self._result_table, index, 0, item.fastener_id)
            self._set_number_item(self._result_table, index, 1, item.qx_n)
            self._set_number_item(self._result_table, index, 2, item.qy_n)
            self._set_number_item(self._result_table, index, 3, item.magnitude_n)
        self._result_table.blockSignals(blocked)

    def _load_shear_check(self) -> None:
        self._load_envelope()
        view = joint_assessment_view(
            self.session.document,
            self.session.result,
            self.session.active_load_set_id,
        )
        self._shear_check_summary.setText(self._assessment_summary_text(view))
        blocked = self._shear_check_table.blockSignals(True)
        self._shear_check_table.setRowCount(len(view.rows))
        for index, row in enumerate(view.rows):
            tooltip = "\n".join(check_detail_lines(self._tr, row))
            self._set_shear_cell(
                index,
                _SHEAR_COLUMN_FASTENER,
                self._tr(f"gui.joint.kind.{row.kind.value}"),
                tooltip,
                numeric=False,
            )
            self._set_shear_cell(
                index,
                _SHEAR_COLUMN_PLANE,
                row.subject,
                tooltip,
                numeric=False,
            )
            self._set_shear_cell(
                index,
                _SHEAR_COLUMN_PLANE_LOAD,
                number_text(row.demand_n),
                tooltip,
                numeric=True,
            )
            self._set_shear_cell(
                index,
                _SHEAR_COLUMN_ALLOWABLE,
                number_text(row.capacity_n),
                tooltip,
                numeric=True,
            )
            self._set_shear_cell(
                index,
                _SHEAR_COLUMN_RESERVE_FACTOR,
                reserve_factor_text(row.reserve_factor),
                tooltip,
                numeric=True,
                bold=row.governing,
            )
            self._set_shear_cell(
                index,
                _SHEAR_COLUMN_STATUS,
                check_status_text(self._tr, row),
                tooltip,
                numeric=False,
            )
            status_item = self._shear_check_table.item(index, _SHEAR_COLUMN_STATUS)
            if status_item is not None:
                status_item.setForeground(self._state_color(_row_state_name(row)))
        self._shear_check_table.blockSignals(blocked)

    def _assessment_summary_text(self, view: JointAssessmentView) -> str:
        """Verdict over all load sets first. The selected set is a second line."""

        envelope = self.session.envelope
        selected = self._joint_summary_text(view)
        if envelope is None or len(envelope.cases) < 2:
            return selected
        check_set = envelope.check_set or view.check_set
        assert check_set is not None
        overall = self._tr(
            "gui.joint.summary.assessed",
            check_set=self._tr(f"gui.joint.check_set.{check_set.value}"),
            completeness=self._tr(f"gui.shear.completeness.{envelope.completeness.value}"),
            verdict=self._tr(f"gui.shear.verdict.{envelope.verdict.value}"),
        )
        return "\n".join(
            (
                self._tr("gui.joint.summary.all_sets", summary=overall),
                self._tr(
                    "gui.joint.summary.selected_set",
                    id=self.session.active_load_set_id or "",
                    summary=selected,
                ),
            )
        )

    def _joint_summary_text(self, view: JointAssessmentView) -> str:
        if view.kind == JOINT_VIEW_NO_RESULT:
            return self._tr("gui.shear.summary.no_result")
        if view.kind == JOINT_VIEW_NO_TOPOLOGY:
            return self._tr("gui.shear.summary.no_topology")
        if view.kind == JOINT_VIEW_ASSESSED:
            # Presenter publishes completeness, verdict and check set together.
            assert view.completeness is not None
            assert view.verdict is not None
            assert view.check_set is not None
            return self._tr(
                "gui.joint.summary.assessed",
                check_set=self._tr(f"gui.joint.check_set.{view.check_set.value}"),
                completeness=self._tr(f"gui.shear.completeness.{view.completeness.value}"),
                verdict=self._tr(f"gui.shear.verdict.{view.verdict.value}"),
            )
        if view.kind == JOINT_VIEW_ERROR:
            assert view.error_code is not None
            return self._tr("gui.shear.summary.error", code=view.error_code)
        return self._tr("gui.shear.summary.error", code=view.error_code or view.kind)

    def _localized_or_raw(self, key: str, raw: str) -> str:
        try:
            return self._tr(key)
        except MissingMessageKeyError:
            return raw

    def _shear_configuration_label(self, row: FastenerShearRow) -> str:
        if row.configuration is None:
            return self._tr("gui.shear.configuration.none")
        return self._localized_or_raw(
            f"gui.shear.configuration.{row.configuration.value}",
            row.configuration.value,
        )

    def _shear_tooltip(self, row: FastenerShearRow) -> str:
        lines = [
            self._tr(
                "gui.shear.tooltip.configuration",
                configuration=self._shear_configuration_label(row),
            ),
            self._tr(
                "gui.shear.tooltip.thread_yes"
                if row.thread_in_shear_plane
                else "gui.shear.tooltip.thread_no"
            ),
            self._tr(
                "gui.shear.tooltip.area",
                area=number_text(row.shear_area_mm2),
            ),
            self._tr("gui.shear.tooltip.fsu", fsu=number_text(row.fsu_mpa)),
        ]
        if row.missing_inputs:
            lines.append(
                self._tr(
                    "gui.shear.tooltip.missing",
                    items=", ".join(
                        shear_missing_label(self._tr, code) for code in row.missing_inputs
                    ),
                )
            )
        if row.warnings:
            lines.append(
                self._tr(
                    "gui.shear.tooltip.warnings",
                    items=", ".join(
                        self._localized_or_raw(f"gui.shear.warning.{code}", code)
                        for code in row.warnings
                    ),
                )
            )
        return "\n".join(lines)

    def _set_shear_cell(
        self,
        row: int,
        column: int,
        text: str,
        tooltip: str,
        *,
        numeric: bool,
        bold: bool = False,
    ) -> None:
        item = QTableWidgetItem(text)
        horizontal = Qt.AlignmentFlag.AlignRight if numeric else Qt.AlignmentFlag.AlignLeft
        item.setTextAlignment(horizontal | Qt.AlignmentFlag.AlignVCenter)
        item.setToolTip(tooltip)
        if bold:
            font = QFont(item.font())
            font.setBold(True)
            item.setFont(font)
        self._shear_check_table.setItem(row, column, item)

    def _set_text_item(self, table: QTableWidget, row: int, column: int, text: str) -> None:
        item = QTableWidgetItem(text)
        item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        table.setItem(row, column, item)

    def _set_number_item(self, table: QTableWidget, row: int, column: int, value: float) -> None:
        item = QTableWidgetItem(format_gui_number(value))
        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        table.setItem(row, column, item)

    def _set_optional_number_item(
        self,
        table: QTableWidget,
        row: int,
        column: int,
        value: float | None,
    ) -> None:
        if value is None:
            item = QTableWidgetItem("")
            item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            table.setItem(row, column, item)
            return
        self._set_number_item(table, row, column, value)

    def _cell_text(self, table: QTableWidget, row: int, column: int) -> str:
        item = table.item(row, column)
        if item is None:
            return ""
        return item.text()

    def _collect_fastener_rows(self) -> tuple[FastenerRow, ...]:
        rows: list[FastenerRow] = []
        for index in range(self._fastener_table.rowCount()):
            rows.append(
                FastenerRow(
                    fastener_id=self._cell_text(self._fastener_table, index, 0),
                    x_mm=parse_gui_number(self._cell_text(self._fastener_table, index, 1), "x"),
                    y_mm=parse_gui_number(self._cell_text(self._fastener_table, index, 2), "y"),
                    weight=parse_gui_number(
                        self._cell_text(self._fastener_table, index, 3), "weight"
                    ),
                    scalar_stiffness_n_per_mm=parse_gui_optional_stiffness(
                        self._cell_text(
                            self._fastener_table,
                            index,
                            _FASTENER_STIFFNESS_COLUMN,
                        )
                    ),
                )
            )
        return tuple(rows)

    def _collect_force_rows(self) -> tuple[ForceRow, ...]:
        rows: list[ForceRow] = []
        for index in range(self._force_table.rowCount()):
            rows.append(
                ForceRow(
                    load_id=self._cell_text(self._force_table, index, 0),
                    fx_n=parse_gui_number(self._cell_text(self._force_table, index, 1), "fx"),
                    fy_n=parse_gui_number(self._cell_text(self._force_table, index, 2), "fy"),
                    x_mm=parse_gui_number(self._cell_text(self._force_table, index, 3), "x"),
                    y_mm=parse_gui_number(self._cell_text(self._force_table, index, 4), "y"),
                )
            )
        return tuple(rows)

    def _collect_moment_rows(self) -> tuple[MomentRow, ...]:
        rows: list[MomentRow] = []
        for index in range(self._moment_table.rowCount()):
            rows.append(
                MomentRow(
                    load_id=self._cell_text(self._moment_table, index, 0),
                    mz_n_mm=parse_gui_number(self._cell_text(self._moment_table, index, 1), "mz"),
                )
            )
        return tuple(rows)

    def _fastener_rows_from_document(self) -> tuple[FastenerRow, ...]:
        return tuple(
            FastenerRow(
                fastener_id=item.fastener_id,
                x_mm=item.x.convert_to("mm").value,
                y_mm=item.y.convert_to("mm").value,
                weight=item.relative_weight.convert_to("dimensionless").value,
                scalar_stiffness_n_per_mm=(
                    None
                    if item.scalar_stiffness is None
                    else item.scalar_stiffness.convert_to("N/mm").value
                ),
            )
            for item in self.session.document.analysis_input.fasteners
        )

    def _force_rows_from_document(self) -> tuple[ForceRow, ...]:
        return tuple(
            ForceRow(
                load_id=item.load_id,
                fx_n=item.fx.convert_to("N").value,
                fy_n=item.fy.convert_to("N").value,
                x_mm=item.x.convert_to("mm").value,
                y_mm=item.y.convert_to("mm").value,
            )
            for item in self.session.authored_forces()
        )

    def _moment_rows_from_document(self) -> tuple[MomentRow, ...]:
        return tuple(
            MomentRow(
                load_id=item.load_id,
                mz_n_mm=item.mz.convert_to("N*mm").value,
            )
            for item in self.session.authored_moments()
        )

    def _on_fastener_table_changed(self) -> None:
        if self._loading:
            return
        try:
            self.session.replace_fasteners(self._collect_fastener_rows())
        except GuiError as exc:
            self._show_error(exc)
            self._load_fastener_table()
            return
        self._after_user_edit()

    def _on_force_table_changed(self) -> None:
        if self._loading:
            return
        try:
            self.session.replace_forces(self._collect_force_rows())
        except GuiError as exc:
            self._show_error(exc)
            self._load_force_table()
            return
        self._after_user_edit()

    def _on_moment_table_changed(self) -> None:
        if self._loading:
            return
        try:
            self.session.replace_moments(self._collect_moment_rows())
        except GuiError as exc:
            self._show_error(exc)
            self._load_moment_table()
            return
        self._after_user_edit()

    def _on_project_id_finished(self) -> None:
        if self._loading:
            return
        try:
            self.session.set_project_id(self._project_id_edit.text())
        except GuiError as exc:
            self._show_error(exc)
            self._project_id_edit.setText(self.session.document.project.project_id)
            return
        self._after_user_edit()

    def _on_project_name_finished(self) -> None:
        if self._loading:
            return
        try:
            self.session.set_project_name(self._project_name_edit.text())
        except GuiError as exc:
            self._show_error(exc)
            self._project_name_edit.setText(self.session.document.project.name)
            return
        self._after_user_edit()

    def _on_analysis_method_changed(self, _index: int) -> None:
        if self._loading:
            return
        method_id = self._analysis_method_combo.currentData()
        if not isinstance(method_id, str):
            self._show_error(
                GuiError(UNSUPPORTED_METHOD, "The selected analysis method is not authorable.")
            )
            self._sync_method_combo()
            return
        revision = METHOD_REVISION_BY_ID.get(method_id)
        if revision is None:
            self._show_error(
                GuiError(UNSUPPORTED_METHOD, "The selected analysis method is not authorable.")
            )
            self._sync_method_combo()
            return
        try:
            self.session.set_analysis_method(method_id, revision)
        except GuiError as exc:
            self._show_error(exc)
            self._sync_method_combo()
            return
        self._after_user_edit()

    def _request_r1_stiffness_text(self) -> tuple[str, bool]:
        return QInputDialog.getText(
            self,
            self._tr("gui.dialog.stiffness_title"),
            self._tr("gui.dialog.stiffness_prompt"),
            QLineEdit.EchoMode.Normal,
            "",
        )

    def _add_fastener(self) -> None:
        current = self._fastener_rows_from_document()
        new_id = next_numbered_id("F", [row.fastener_id for row in current])
        settings = self.session.document.analysis_settings
        if (settings.method_id, settings.method_revision) == (
            R1_METHOD_ID,
            R1_METHOD_REVISION,
        ):
            text, accepted = self._request_r1_stiffness_text()
            if not accepted:
                return
            try:
                stiffness = parse_gui_optional_stiffness(text)
                if stiffness is None:
                    raise GuiError(
                        MISSING_STIFFNESS,
                        (
                            "Every connector must have a finite positive scalar "
                            "stiffness before R1 can be used."
                        ),
                    )
            except GuiError as exc:
                self._show_error(exc)
                return
        else:
            stiffness = None
        try:
            self.session.replace_fasteners(
                (*current, FastenerRow(new_id, 0.0, 0.0, 1.0, stiffness))
            )
        except GuiError as exc:
            self._show_error(exc)
            return
        self._load_fastener_table()
        self._after_user_edit()

    def _remove_fastener(self) -> None:
        selected = self._selected_rows(self._fastener_table)
        if not selected:
            return
        remaining = [
            row
            for index, row in enumerate(self._fastener_rows_from_document())
            if index not in selected
        ]
        try:
            self.session.replace_fasteners(remaining)
        except GuiError as exc:
            self._show_error(exc)
            return
        self._load_fastener_table()
        self._after_user_edit()

    def _add_force(self) -> None:
        current = self._force_rows_from_document()
        load_ids = [row.load_id for row in current] + [
            row.load_id for row in self._moment_rows_from_document()
        ]
        new_id = next_numbered_id("L", load_ids)
        try:
            self.session.replace_forces((*current, ForceRow(new_id, 0.0, 0.0, 0.0, 0.0)))
        except GuiError as exc:
            self._show_error(exc)
            return
        self._load_force_table()
        self._after_user_edit()

    def _remove_force(self) -> None:
        selected = self._selected_rows(self._force_table)
        if not selected:
            return
        remaining = [
            row
            for index, row in enumerate(self._force_rows_from_document())
            if index not in selected
        ]
        try:
            self.session.replace_forces(remaining)
        except GuiError as exc:
            self._show_error(exc)
            return
        self._load_force_table()
        self._after_user_edit()

    def _add_moment(self) -> None:
        current = self._moment_rows_from_document()
        load_ids = [row.load_id for row in current] + [
            row.load_id for row in self._force_rows_from_document()
        ]
        new_id = next_numbered_id("M", load_ids)
        try:
            self.session.replace_moments((*current, MomentRow(new_id, 0.0)))
        except GuiError as exc:
            self._show_error(exc)
            return
        self._load_moment_table()
        self._after_user_edit()

    def _remove_moment(self) -> None:
        selected = self._selected_rows(self._moment_table)
        if not selected:
            return
        remaining = [
            row
            for index, row in enumerate(self._moment_rows_from_document())
            if index not in selected
        ]
        try:
            self.session.replace_moments(remaining)
        except GuiError as exc:
            self._show_error(exc)
            return
        self._load_moment_table()
        self._after_user_edit()

    def _selected_rows(self, table: QTableWidget) -> set[int]:
        return {index.row() for index in table.selectedIndexes()}

    def _on_new_triggered(self) -> None:
        if not self._confirm_discard():
            return
        self.new_document()

    def _on_open_triggered(self) -> None:
        if not self._confirm_discard():
            return
        selected, _filter = QFileDialog.getOpenFileName(
            self,
            self._tr("gui.dialog.open_title"),
            "",
            self._tr("gui.filter.project_open"),
        )
        if selected == "":
            return
        try:
            self.open_path(selected)
        except (GuiError, NytxError, DomainError, OSError) as exc:
            self._show_error(exc)

    def _on_example_triggered(self, action: QAction) -> None:
        if not self._confirm_discard():
            return
        try:
            self.open_example(action.data())
        except (GuiError, NytxError, DomainError, OSError) as exc:
            self._show_error(exc)

    def _on_import_nyt_triggered(self) -> None:
        if not self._confirm_discard():
            return
        source_text, _filter = QFileDialog.getOpenFileName(
            self,
            self._tr("gui.dialog.import_nyt_source_title"),
            "",
            self._tr("gui.filter.nyt"),
        )
        if source_text == "":
            return
        source = Path(source_text)
        dialog = LegacyImportDialog(self, translator=self._tr)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        target_text, _filter = QFileDialog.getSaveFileName(
            self,
            self._tr("gui.dialog.import_nyt_target_title"),
            str(source.with_suffix(PROJECT_SUFFIX)),
            self._tr("gui.filter.project"),
        )
        if target_text == "":
            return
        request = LegacyImportRequest(
            source=source,
            target=Path(target_text),
            project_id=dialog.project_id(),
            encoding=dialog.selected_encoding(),
            project_name=dialog.project_name(),
        )
        try:
            self.import_legacy_path(request)
        except (
            LegacyImportWorkflowError,
            LegacyNytError,
            NytxError,
            DomainError,
            OSError,
        ) as exc:
            self._show_import_error(exc)
            return
        summary = self.last_legacy_import_summary
        if summary is not None:
            self._show_import_report(summary)

    def _on_save_triggered(self) -> None:
        if self.session.path is None:
            self._on_save_as_triggered()
            return
        try:
            self.save_path(self.session.path)
        except (GuiError, NytxError, DomainError, OSError) as exc:
            self._show_error(exc)

    def _on_save_as_triggered(self) -> None:
        path = self.session.path
        selected, _filter = QFileDialog.getSaveFileName(
            self,
            self._tr("gui.dialog.save_title"),
            "" if path is None else str(path.with_suffix(PROJECT_SUFFIX)),
            self._tr("gui.filter.project"),
        )
        if selected == "":
            return
        try:
            self.save_path(selected)
        except (GuiError, NytxError, DomainError, OSError) as exc:
            self._show_error(exc)

    def _on_language_group_triggered(self, action: QAction) -> None:
        locale = "cs" if action.objectName() == "action_language_cs" else "en"
        self.set_locale(locale)

    def _on_theme_group_triggered(self, action: QAction) -> None:
        modes = {
            "action_theme_grey": ThemeMode.GREY,
            "action_theme_system": ThemeMode.SYSTEM,
            "action_theme_light": ThemeMode.LIGHT,
            "action_theme_dark": ThemeMode.DARK,
        }
        self.set_theme_mode(modes[action.objectName()])

    def _sync_language_actions(self) -> None:
        blocked = self._language_group.blockSignals(True)
        self.action_language_en.setChecked(self._locale == "en")
        self.action_language_cs.setChecked(self._locale == "cs")
        self._language_group.blockSignals(blocked)

    def _sync_theme_actions(self) -> None:
        blocked = self._theme_group.blockSignals(True)
        self.action_theme_grey.setChecked(self._theme_mode is ThemeMode.GREY)
        self.action_theme_system.setChecked(self._theme_mode is ThemeMode.SYSTEM)
        self.action_theme_light.setChecked(self._theme_mode is ThemeMode.LIGHT)
        self.action_theme_dark.setChecked(self._theme_mode is ThemeMode.DARK)
        self._theme_group.blockSignals(blocked)

    def _system_color_scheme(self) -> Qt.ColorScheme:
        app = QApplication.instance()
        if not isinstance(app, QApplication):
            return Qt.ColorScheme.Unknown
        return app.styleHints().colorScheme()

    def _connect_system_scheme(self) -> None:
        app = QApplication.instance()
        if not isinstance(app, QApplication):
            return
        app.styleHints().colorSchemeChanged.connect(self._on_system_color_scheme_changed)

    def _on_system_color_scheme_changed(self, scheme: Qt.ColorScheme) -> None:
        if self._theme_mode is not ThemeMode.SYSTEM:
            return
        self._apply_resolved_theme(system_scheme=scheme)

    def _apply_resolved_theme(self, system_scheme: Qt.ColorScheme | None = None) -> None:
        app = QApplication.instance()
        if not isinstance(app, QApplication):
            return
        scheme = self._system_color_scheme() if system_scheme is None else system_scheme
        self._resolved_appearance = resolve_appearance(self._theme_mode, scheme)
        colors = colors_for_mode(self._theme_mode, scheme)
        apply_application_theme(app, colors)
        self.canvas.apply_theme(colors)
        targets: tuple[tuple[str, QToolButton | QAction], ...] = (
            *self._page_buttons.items(),
            ("new", self.action_new),
            ("open", self.action_open),
            ("save", self.action_save),
            ("undo", self.action_undo),
            ("redo", self.action_redo),
            ("fit", self.action_fit),
            ("coordinates", self.action_coordinates),
        )
        for name, target in targets:
            target.setIcon(
                line_icon(
                    name,
                    color=colors.secondary_text,
                    checked_color=colors.accent_text,
                    disabled_color=colors.border_strong,
                )
            )
        # Verdict colors are written into table items, so they follow the theme here.
        self._load_shear_check()

    def _confirm_discard(self) -> bool:
        if not self.session.dirty:
            return True
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(self._tr("gui.dialog.discard_title"))
        box.setText(self._tr("gui.dialog.discard_message"))
        discard = box.addButton(
            self._tr("gui.dialog.discard_confirm"),
            QMessageBox.ButtonRole.AcceptRole,
        )
        box.addButton(
            self._tr("gui.dialog.discard_cancel"),
            QMessageBox.ButtonRole.RejectRole,
        )
        box.exec()
        return box.clickedButton() is discard

    def _on_worker_finished(self, job: object, run: object) -> None:
        if self._worker is not None:
            self.last_worker_thread_ident = self._worker.thread_ident
        self.last_worker_error = None
        self._run_in_progress = False
        self.action_run.setEnabled(True)
        if not isinstance(job, GuiAnalysisJob) or not isinstance(run, LoadSetRun):
            self._set_status_kind(
                "error",
                code="SOLVE_FAILED",
                detail=self._tr("gui.error.analysis_failed"),
            )
            return
        try:
            self.session.accept_run(job, run)
        except StaleGuiResultError as exc:
            self._show_ignored_stale(exc)
            return
        self.last_finished_job = job
        several = len(run.entries) > 1
        self._show_assessment_view(0 if several and self.session.envelope is not None else 1)
        self._refresh_outputs()
        self._set_status_kind("accepted")

    def _on_worker_failed(self, job: object, code: object, message: object) -> None:
        if self._worker is not None:
            self.last_worker_thread_ident = self._worker.thread_ident
        if isinstance(job, GuiAnalysisJob):
            self.last_finished_job = job
        self.last_worker_error = (str(code), str(message))
        self._run_in_progress = False
        self.action_run.setEnabled(True)
        self._set_status_kind(
            "error",
            code=str(code),
            detail=self._tr("gui.error.analysis_failed"),
        )

    def _show_ignored_stale(self, exc: StaleGuiResultError) -> None:
        self._status_kind = "ignored_stale"
        self._status_code = exc.code
        self._status_detail = self._tr("gui.error.stale_result")
        self._refresh_status_text()
        self._load_result_table()
        self._load_shear_check()

    def _show_error(self, exc: object) -> None:
        code = str(getattr(exc, "code", "ERROR"))
        detail_key = _ERROR_DETAIL_KEYS.get(code)
        if detail_key is not None:
            detail = self._tr(detail_key)
        elif isinstance(exc, NytxError | OSError):
            detail = self._tr("gui.error.io_failed")
        else:
            detail = self._tr("gui.error.analysis_failed")
        self._set_status_kind("error", code=code, detail=detail)

    def _show_import_error(self, exc: object) -> None:
        code_value = getattr(exc, "code", None)
        if isinstance(code_value, str) and code_value != "":
            code = code_value
        elif isinstance(exc, OSError):
            code = "UNWRITABLE_TARGET"
        else:
            code = "ERROR"
        self._set_status_kind(
            "error",
            code=code,
            detail=self._tr("gui.error.legacy_import_failed"),
        )

    def _show_import_report(self, summary: LegacyImportSummary) -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle(self._tr("gui.dialog.import_nyt_report_title"))
        box.setText(format_legacy_import_report(summary, self._tr))
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.exec()

    def _set_status_kind(self, kind: str, *, code: str = "", detail: str = "") -> None:
        self._status_kind = kind
        self._status_code = code
        self._status_detail = detail
        self._refresh_status_text()

    def _refresh_status_text(self) -> None:
        kind = self._status_kind
        if kind == "ready":
            text = self._tr("gui.status.ready")
        elif kind == "modified":
            text = self._tr("gui.status.modified")
        elif kind == "stale":
            text = self._tr("gui.status.stale")
        elif kind == "running":
            text = self._tr("gui.status.running")
        elif kind == "accepted":
            text = self._tr("gui.status.accepted")
        elif kind == "imported":
            text = self._tr("gui.status.imported")
        elif kind == "exported":
            text = self._tr("gui.status.exported")
        elif kind == "ignored_stale":
            text = self._tr("gui.status.ignored_stale")
        else:
            text = self._tr(
                "gui.status.error",
                code=self._status_code,
                detail=self._status_detail,
            )
        self._status_label.setText(text)
        self._refresh_load_case_status()

    def _refresh_load_case_status(self) -> None:
        """Name the displayed load set and its place among all of them."""

        identifiers = load_set_ids(self.session.document)
        active_id = self.session.active_load_set_id
        if active_id is None:
            self._load_case_status_label.setText("")
            return
        self._load_case_status_label.setText(
            self._tr(
                "gui.status.load_case",
                id=active_id,
                index=str(identifiers.index(active_id) + 1),
                count=str(len(identifiers)),
            )
        )

    def _update_title(self) -> None:
        if self.session.path is None:
            document = self._tr("gui.window.untitled")
        else:
            document = self.session.path.name
        dirty_prefix = _DIRTY_TITLE_PREFIX if self.session.dirty else ""
        self.setWindowTitle(f"{dirty_prefix}{document} — JOINTBUTION v{__version__}")

    def _update_summary(self) -> None:
        bundle = self.session.result
        if bundle is None:
            self._identity_summary.setText(self._tr("gui.summary.no_result"))
            return
        run = bundle.run
        residuals = run.result.residuals
        self._identity_summary.setText(
            "\n".join(
                (
                    self._tr(
                        "gui.summary.method",
                        method_id=run.method_id,
                        method_revision=run.method_revision,
                    ),
                    self._tr("gui.summary.revision", revision=str(run.input_revision)),
                    self._tr("gui.summary.hash", input_hash=run.input_hash),
                    self._tr(
                        "gui.summary.balance",
                        force_residual=format_gui_number(residuals.relative_force_residual),
                        moment_residual=format_gui_number(residuals.relative_moment_residual),
                    ),
                )
            )
        )
