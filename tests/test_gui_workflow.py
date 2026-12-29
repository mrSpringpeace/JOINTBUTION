"""Offscreen PySide6 workflow: widgets, worker thread, stale ignore, i18n, canvas."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QPointF, Qt, QThread, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsView,
    QLabel,
    QTableWidget,
)

from conftest import isolated_gui_preferences, make_r1_a01_document
from jointbution.gui.canvas import CanvasFastener, CanvasForce, CanvasResultArrow, JointCanvas
from jointbution.gui.main_window import MainWindow
from jointbution.gui.presenter import EditorSession, FastenerRow, GuiAnalysisJob, MomentRow
from jointbution.gui.worker import R0SolveWorker
from jointbution.io import dumps_nytx, load_nytx
from jointbution.orchestration import freeze_r0_request, freeze_request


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
    """Accept the closeEvent discard guard so dirty workflow tests cannot hang."""

    window._confirm_discard = lambda: True
    window.close()


def test_worker_executes_off_gui_thread_and_reports_errors(qapp: QApplication) -> None:
    session = EditorSession()
    job = session.prepare_run()
    worker_thread = QThread()
    worker = R0SolveWorker(job)
    holder: dict[str, object] = {}
    loop = QEventLoop()

    def on_finished(finished_job: object, run: object) -> None:
        holder["job"] = finished_job
        holder["run"] = run
        holder["ident"] = worker.thread_ident
        loop.quit()

    worker.moveToThread(worker_thread)
    worker.finished.connect(on_finished)
    worker.finished.connect(worker_thread.quit, Qt.ConnectionType.DirectConnection)
    worker_thread.started.connect(worker.execute)
    worker_thread.start()
    QTimer.singleShot(10000, loop.quit)
    loop.exec()
    assert "run" in holder
    assert holder["ident"] != threading.get_ident()
    finished_job = holder["job"]
    assert isinstance(finished_job, GuiAnalysisJob)
    assert finished_job.run_id == job.run_id
    assert finished_job.input_hash == job.input_hash
    worker_thread.wait()

    failing = EditorSession()
    failing.replace_fasteners((FastenerRow("F001", 0.0, 0.0, 1.0, None),))
    failing.replace_moments((MomentRow("M001", 1000.0),))
    fail_job = failing.prepare_run()
    fail_thread = QThread()
    fail_worker = R0SolveWorker(fail_job)
    fail_holder: dict[str, object] = {}
    fail_loop = QEventLoop()

    def on_failed(failed_job: object, code: object, message: object) -> None:
        fail_holder["job"] = failed_job
        fail_holder["code"] = code
        fail_holder["message"] = message
        fail_loop.quit()

    fail_worker.moveToThread(fail_thread)
    fail_worker.failed.connect(on_failed)
    fail_worker.failed.connect(fail_thread.quit, Qt.ConnectionType.DirectConnection)
    fail_thread.started.connect(fail_worker.execute)
    fail_thread.start()
    QTimer.singleShot(10000, fail_loop.quit)
    fail_loop.exec()
    fail_thread.wait()
    assert fail_holder["code"] == "LOADED_MECHANISM"
    failed_job = fail_holder["job"]
    assert isinstance(failed_job, GuiAnalysisJob)
    assert failed_job.run_id == fail_job.run_id
    assert fail_worker.thread_ident != threading.get_ident()


def test_worker_is_joined_on_close(qapp: QApplication, tmp_path: Path) -> None:
    window = _window(qapp, tmp_path)
    gate = threading.Event()
    window.solve_gate = gate
    window.run_analysis()
    thread = window.worker_thread
    assert thread is not None
    assert thread.isRunning()
    assert window.action_run.isEnabled() is False

    def release() -> None:
        time.sleep(0.05)
        gate.set()

    threading.Thread(target=release, daemon=True).start()
    _close(window)
    qapp.processEvents()
    assert thread.isFinished()


def test_offscreen_window_exposes_tables_and_f5_fills_results(
    qapp: QApplication, tmp_path: Path
) -> None:
    window = _window(qapp, tmp_path)
    fastener_table = window.findChild(QTableWidget, "fastener_table")
    force_table = window.findChild(QTableWidget, "force_table")
    moment_table = window.findChild(QTableWidget, "moment_table")
    result_table = window.findChild(QTableWidget, "result_table")
    canvas = window.findChild(QGraphicsView, "canvas")
    run_action = window.findChild(QAction, "action_run")
    assert fastener_table is not None
    assert force_table is not None
    assert moment_table is not None
    assert result_table is not None
    assert canvas is not None
    assert run_action is not None
    assert fastener_table.rowCount() == 4
    assert force_table.rowCount() == 1
    assert moment_table.rowCount() == 1
    assert result_table.rowCount() == 0
    run_action.trigger()
    _settle(qapp, lambda: result_table.rowCount() == 4)
    assert result_table.rowCount() == 4
    for row in range(4):
        assert result_table.item(row, 0) is not None
        assert result_table.item(row, 1) is not None
        assert result_table.item(row, 2) is not None
        assert result_table.item(row, 3) is not None
    _close(window)


def test_window_supports_repeated_worker_runs(qapp: QApplication, tmp_path: Path) -> None:
    window = _window(qapp, tmp_path)
    window.run_analysis()
    _settle(qapp, lambda: window.action_run.isEnabled())
    first_job = window.last_finished_job
    assert first_job is not None
    assert first_job.run_id == 1

    window.run_analysis()
    _settle(
        qapp,
        lambda: window.action_run.isEnabled()
        and window.last_finished_job is not None
        and window.last_finished_job.run_id == 2,
    )
    assert window.session.result is not None
    assert window.last_finished_job is not None
    assert window.last_finished_job.run_id == 2
    _close(window)


def test_a_new_run_waits_for_the_previous_thread_to_leave(
    qapp: QApplication, tmp_path: Path
) -> None:
    window = _window(qapp, tmp_path)
    # A thread whose result was accepted but whose event loop has not ended yet.
    lingering = QThread()
    lingering.start()
    window._worker_thread = lingering
    window.run_analysis()
    assert lingering.isFinished()
    _settle(qapp, lambda: window.action_run.isEnabled())
    assert window.session.result is not None
    _close(window)


def test_edit_during_delayed_run_is_ignored(qapp: QApplication, tmp_path: Path) -> None:
    window = _window(qapp, tmp_path)
    gate = threading.Event()
    window.solve_gate = gate
    window.run_analysis()
    fastener_table = window.findChild(QTableWidget, "fastener_table")
    result_table = window.findChild(QTableWidget, "result_table")
    status = window.findChild(QLabel, "status_label")
    assert fastener_table is not None
    assert result_table is not None
    assert status is not None
    x_item = fastener_table.item(0, 1)
    assert x_item is not None
    x_item.setText("40")
    _settle(qapp)
    assert window.session.dirty is True
    assert window.session.result is None
    assert result_table.rowCount() == 0
    assert status.text() == "Stale"
    gate.set()
    _settle(qapp, lambda: window.action_run.isEnabled())
    assert window.session.result is None
    assert result_table.rowCount() == 0
    assert status.text() == "Ignored stale result"
    _close(window)


def test_direct_save_open_does_not_rewrite_source(qapp: QApplication, tmp_path: Path) -> None:
    window = _window(qapp, tmp_path, "save-ui.ini")
    window.session.set_project_name("Workflow joint")
    window.session.set_project_id("workflow-joint")
    source = tmp_path / "workflow.nytx"
    window.save_path(source)
    original = source.read_bytes()
    assert window.session.dirty is False
    opened = _window(qapp, tmp_path, "open-ui.ini")
    opened.open_path(source)
    assert source.read_bytes() == original
    assert opened.session.document.project.name == "Workflow joint"
    assert opened.session.document.project.project_id == "workflow-joint"
    assert opened.session.dirty is False
    assert dumps_nytx(opened.session.document) == original.decode("utf-8")
    _close(window)
    _close(opened)


def test_language_switch_does_not_change_document_hash_or_results(
    qapp: QApplication, tmp_path: Path
) -> None:
    window = _window(qapp, tmp_path)
    window.run_analysis()
    result_table = window.findChild(QTableWidget, "result_table")
    status = window.findChild(QLabel, "status_label")
    cs_action = window.findChild(QAction, "action_language_cs")
    en_action = window.findChild(QAction, "action_language_en")
    assert result_table is not None
    assert status is not None
    assert cs_action is not None
    assert en_action is not None
    _settle(qapp, lambda: result_table.rowCount() == 4)
    serialized = dumps_nytx(window.session.document)
    input_hash = freeze_r0_request(window.session.document).input_hash
    numbers = [
        (
            result_table.item(row, 1).text() if result_table.item(row, 1) is not None else "",
            result_table.item(row, 2).text() if result_table.item(row, 2) is not None else "",
            result_table.item(row, 3).text() if result_table.item(row, 3) is not None else "",
        )
        for row in range(result_table.rowCount())
    ]
    english_new = window.action_new.text()
    english_status = status.text()
    cs_action.trigger()
    _settle(qapp)
    assert window.action_new.text() != english_new
    assert status.text() != english_status
    assert dumps_nytx(window.session.document) == serialized
    assert freeze_r0_request(window.session.document).input_hash == input_hash
    assert [
        (
            result_table.item(row, 1).text() if result_table.item(row, 1) is not None else "",
            result_table.item(row, 2).text() if result_table.item(row, 2) is not None else "",
            result_table.item(row, 3).text() if result_table.item(row, 3) is not None else "",
        )
        for row in range(result_table.rowCount())
    ] == numbers
    en_action.trigger()
    _settle(qapp)
    assert window.action_new.text() == english_new
    _close(window)


def test_canvas_bounds_include_asymmetric_points_and_zero_vectors(
    qapp: QApplication,
) -> None:
    canvas = JointCanvas()
    canvas.set_scene_data(
        fasteners=(
            CanvasFastener("F001", 120.0, -8.0),
            CanvasFastener("F002", 0.0, 0.0),
        ),
        forces=(CanvasForce("L001", 0.0, 0.0, -55.0, 90.0),),
        results=(CanvasResultArrow("F001", 120.0, -8.0, 0.0, 0.0),),
    )
    rect = canvas.bounding_rect_mm()
    assert rect.left() <= -55.0 <= rect.right()
    assert rect.left() <= 120.0 <= rect.right()
    assert rect.top() <= -8.0 <= rect.bottom()
    assert rect.top() <= 90.0 <= rect.bottom()
    assert QPointF(-55.0, 90.0).x() >= rect.left()
    canvas.set_scene_data(
        fasteners=(CanvasFastener("F001", 0.0, 0.0),),
        forces=(CanvasForce("L001", 0.0, 0.0, 0.0, 0.0),),
        results=(CanvasResultArrow("F001", 0.0, 0.0, 0.0, 0.0),),
    )
    qapp.processEvents()
    canvas.close()


def test_offscreen_r1_open_save_run_and_stale_edit(qapp: QApplication, tmp_path: Path) -> None:
    source = tmp_path / "r1-a01.nytx"
    document = make_r1_a01_document()
    snapshot = dumps_nytx(document)
    source.write_text(snapshot, encoding="utf-8", newline="\n")
    original_stiffness = document.analysis_input.fasteners[0].scalar_stiffness
    window = _window(qapp, tmp_path)
    window.open_path(source)
    saved = tmp_path / "r1-saved.nytx"
    window.save_path(saved)
    assert saved.read_text(encoding="utf-8") == snapshot
    reloaded = dumps_nytx(window.session.document)
    assert "scalar_stiffness" in reloaded
    assert all(
        item.scalar_stiffness == original_stiffness
        for item in window.session.document.analysis_input.fasteners
    )
    result_table = window.findChild(QTableWidget, "result_table")
    assert result_table is not None
    window.run_analysis()
    _settle(qapp, lambda: result_table.rowCount() == 4)
    assert result_table.rowCount() == 4
    assert window.last_worker_thread_ident != threading.get_ident()
    assert freeze_request(window.session.document).method_id == "r1_scalar_stiffness"

    fastener_table = window.findChild(QTableWidget, "fastener_table")
    status = window.findChild(QLabel, "status_label")
    assert fastener_table is not None
    assert status is not None
    x_item = fastener_table.item(0, 1)
    assert x_item is not None
    x_item.setText("12")
    _settle(qapp)
    edited = window.session.document.analysis_input.fasteners[0]
    assert edited.scalar_stiffness == original_stiffness
    assert edited.x.convert_to("mm").value == 12.0
    assert window.session.result is None
    assert result_table.rowCount() == 0
    _close(window)


def test_zoom_does_not_dirty_session(qapp: QApplication, tmp_path: Path) -> None:
    window = _window(qapp, tmp_path)
    revision = window.session.document.input_revision
    dirty = window.session.dirty
    hashed = freeze_r0_request(window.session.document).input_hash
    window.canvas.scale(1.25, 1.25)
    qapp.processEvents()
    window.canvas.scale(0.8, 0.8)
    qapp.processEvents()
    assert window.session.dirty is dirty
    assert window.session.document.input_revision == revision
    assert freeze_r0_request(window.session.document).input_hash == hashed
    _close(window)


def test_open_edit_save_preserves_schema3_assessment_fields(
    qapp: QApplication, tmp_path: Path
) -> None:
    from dataclasses import replace

    from conftest import make_minimal_document
    from test_assessment_topology import (
        make_synthetic_snapshot,
        make_two_layer_assessment,
    )

    document = replace(
        make_minimal_document(),
        assessment_input=make_two_layer_assessment(),
        embedded_library_snapshots=(make_synthetic_snapshot(),),
    )
    source = tmp_path / "assessed.nytx"
    source.write_text(dumps_nytx(document), encoding="utf-8", newline="\n")
    window = _window(qapp, tmp_path)
    window.open_path(source)
    loaded_assessment = window.session.document.assessment_input
    loaded_snapshots = window.session.document.embedded_library_snapshots
    assert loaded_assessment is not None
    thickness = loaded_assessment.stack_layers[0].thickness
    window.session.set_project_name("Workflow assessed joint")
    assert window.session.document.assessment_input is loaded_assessment
    assert window.session.document.assessment_input.stack_layers[0].thickness is thickness
    assert window.session.document.embedded_library_snapshots is loaded_snapshots
    saved = tmp_path / "assessed-saved.nytx"
    window.save_path(saved)
    restored = load_nytx(saved)
    assert restored.assessment_input == document.assessment_input
    assert restored.embedded_library_snapshots == document.embedded_library_snapshots
    assert restored.project.name == "Workflow assessed joint"
    _close(window)
