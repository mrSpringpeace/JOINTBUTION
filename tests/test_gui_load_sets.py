"""Load sets, envelope, undo and the tension dialogs of the desktop window."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QLabel, QTableWidget

from jointbution.core import (
    LoadCaseDefinition,
    LoadCombinationDefinition,
    LoadCombinationTerm,
    ProjectDocument,
)
from jointbution.gui.canvas import CanvasFastener, JointCanvas
from jointbution.gui.edit_dialog import set_cell
from jointbution.gui.load_set_rows import (
    EMPTY_COMBINATION,
    INCOMPLETE_OUT_OF_PLANE,
    CombinationRow,
    LoadCaseRow,
    axial_load_rows,
    combination_rows,
    document_with_load_sets,
    document_with_tension_inputs,
    fastener_input_rows,
    heel_axis_rows,
    load_case_rows,
)
from jointbution.gui.load_sets_dialog import LoadSetsDialog
from jointbution.gui.main_window import MainWindow
from jointbution.gui.presenter import (
    EditorSession,
    ForceRow,
    GuiError,
    StaleGuiResultError,
    solve_gui_job,
)
from jointbution.gui.settings import GuiPreferences
from jointbution.gui.tension_dialog import TensionDialog
from jointbution.i18n import load_catalogs
from jointbution.io import save_nytx
from jointbution.reporting.envelope_view import STATE_FAIL, STATE_INCOMPLETE, envelope_view
from test_fastener_shear_orchestration import _document


def _en(key: str, **values: str) -> str:
    return load_catalogs()["en"][key].format(**values)


def _two_cases(force_n: float) -> ProjectDocument:
    """Two equal cases and their sum. The sum carries twice the force."""

    base = _document(force_n=force_n)
    forces = base.analysis_input.forces
    return replace(
        base,
        analysis_input=replace(base.analysis_input, forces=()),
        load_cases=(
            LoadCaseDefinition("LC1", "limit", forces=forces),
            LoadCaseDefinition("LC2", "", forces=forces),
        ),
        load_combinations=(
            LoadCombinationDefinition(
                "C1", "", (LoadCombinationTerm("LC1", 1.0), LoadCombinationTerm("LC2", 1.0))
            ),
        ),
    )


def _solved(document: ProjectDocument) -> EditorSession:
    session = EditorSession(document)
    job = session.prepare_run()
    session.accept_run(job, solve_gui_job(job))
    return session


def _failing_force() -> float:
    """A force each case survives and their sum does not."""

    probe = _solved(_two_cases(100.0)).envelope
    minimum = envelope_view(probe, None).minimum
    assert minimum is not None
    assert minimum.reserve_factor is not None
    # The minimum belongs to C1, so one case has twice this reserve.
    return 100.0 * minimum.reserve_factor * 1.5


def test_a_failing_combination_decides_even_when_the_shown_case_passes() -> None:
    session = _solved(_two_cases(_failing_force()))
    assert session.active_load_set_id == "LC1"
    view = envelope_view(session.envelope, session.run)
    assert view.state == STATE_FAIL
    assert view.minimum is not None
    assert view.minimum.governing_load_set_id == "C1"
    assert view.minimum.reserve_factor == pytest.approx(1.0 / 1.5, rel=1e-9)
    failing = [row for row in view.rows if row.state == STATE_FAIL]
    assert all(row.load_set_ids == ("C1",) for row in failing)


def test_top_bar_shows_the_envelope_and_a_combination_is_read_only(
    qapp: QApplication, tmp_path: Path
) -> None:
    settings = QSettings(str(tmp_path / "gui.ini"), QSettings.Format.IniFormat)
    path = tmp_path / "two-cases.nytx"
    save_nytx(_two_cases(_failing_force()), path)
    window = MainWindow(preferences=GuiPreferences(settings))
    window.open_path(path)
    window.set_locale("en")
    badge = window.findChild(QLabel, "verdict_badge")
    table = window.findChild(QTableWidget, "envelope_table")
    assert badge is not None
    assert table is not None
    assert badge.property("state") == "none"
    window.run_analysis()
    _wait(qapp, lambda: window.action_run.isEnabled() and table.rowCount() > 0)
    assert badge.property("state") == "fail"
    assert badge.text() == "FAIL"
    # The shown case passes by itself; the badge must not follow it.
    window._load_set_combo.setCurrentIndex(1)
    assert window.session.active_load_set_id == "LC2"
    assert badge.property("state") == "fail"
    assert window._force_add.isEnabled()
    window._load_set_combo.setCurrentIndex(2)
    assert not window._force_add.isEnabled()
    revision = window.session.document.input_revision
    with pytest.raises(GuiError) as caught:
        window.session.replace_forces((ForceRow("F", 1.0, 0.0, 0.0, 0.0),))
    assert caught.value.code == "COMBINATION_LOADS_READ_ONLY"
    assert window.session.document.input_revision == revision
    window.close()


def test_solved_forces_without_a_topology_are_not_shown_as_not_calculated(
    qapp: QApplication, tmp_path: Path
) -> None:
    settings = QSettings(str(tmp_path / "gui.ini"), QSettings.Format.IniFormat)
    path = tmp_path / "forces-only.nytx"
    save_nytx(replace(_two_cases(100.0), assessment_input=None), path)
    window = MainWindow(preferences=GuiPreferences(settings))
    window.open_path(path)
    window.set_locale("en")
    badge = window.findChild(QLabel, "verdict_badge")
    notice = window.findChild(QLabel, "assessment_notice")
    assert badge is not None
    assert notice is not None
    assert badge.text() == _en("gui.verdict.none")
    assert badge.toolTip() == ""
    window.run_analysis()
    _wait(qapp, lambda: window.action_run.isEnabled() and window.session.run is not None)
    assert badge.property("state") == "not_assessed"
    assert badge.text() == _en("gui.verdict.not_assessed")
    assert badge.toolTip() == _en("gui.notice.strength_not_assessed")
    assert _en("gui.notice.strength_not_assessed") in notice.text()
    window.close()


def test_an_edit_after_solved_forces_returns_to_not_calculated() -> None:
    session = _solved(replace(_two_cases(100.0), assessment_input=None))
    assert envelope_view(session.envelope, session.run).state == "not_assessed"
    session.replace_forces((ForceRow("F", 1.0, 0.0, 0.0, 0.0),))
    assert envelope_view(session.envelope, session.run).state == "none"


def _wait(qapp: QApplication, done: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 10.0
    while not done():
        assert time.monotonic() < deadline
        qapp.processEvents()
        time.sleep(0.005)


def test_undo_returns_the_content_and_drops_the_result() -> None:
    session = _solved(_two_cases(100.0))
    before = session.document
    rows = (ForceRow("F9", 5.0, 0.0, 0.0, 0.0),)
    session.replace_forces(rows)
    assert session.dirty
    assert session.result is None
    session.undo()
    assert replace(session.document, input_revision=before.input_revision) == before
    assert session.document.input_revision > before.input_revision
    assert not session.dirty
    assert session.result is None
    session.redo()
    assert session.dirty
    assert [item.load_id for item in session.authored_forces()] == ["F9"]
    assert not session.can_redo


def test_a_run_started_before_undo_is_not_accepted() -> None:
    session = EditorSession(_two_cases(100.0))
    session.replace_forces((ForceRow("F9", 5.0, 0.0, 0.0, 0.0),))
    job = session.prepare_run()
    session.undo()
    with pytest.raises(StaleGuiResultError):
        session.accept_run(job, solve_gui_job(job))
    assert session.result is None
    assert session.envelope is None


def test_renaming_a_case_keeps_its_loads_and_its_combination_factor() -> None:
    document = _two_cases(100.0)
    first, second = load_case_rows(document)
    combination = combination_rows(document)[0]
    edited = document_with_load_sets(
        document,
        (replace(first, case_id="GUST", temperature_c=70.0), second),
        (replace(combination, factors=(1.5, None)),),
    )
    assert edited.load_cases[0].case_id == "GUST"
    assert edited.load_cases[0].forces == document.load_cases[0].forces
    temperature = edited.load_cases[0].design_temperature
    assert temperature is not None
    assert temperature.convert_to("K").value == pytest.approx(343.15)
    assert edited.load_combinations[0].terms == (LoadCombinationTerm("GUST", 1.5),)
    assert document_with_load_sets(document, (first, second), (combination,)) == document


def test_unchanged_combination_keeps_every_digit_of_its_factor() -> None:
    base = _two_cases(1000.0)
    terms = (LoadCombinationTerm(base.load_cases[0].case_id, 1.0 + 1.0 / 7.0),)
    document = replace(
        base, load_combinations=(LoadCombinationDefinition("C1", "", terms),)
    )
    shown = tuple(
        replace(
            row,
            factors=tuple(
                None if item is None else float(format(item, ".15g")) for item in row.factors
            ),
        )
        for row in combination_rows(document)
    )
    assert document_with_load_sets(document, load_case_rows(document), shown) == document


def test_load_set_lists_reject_duplicates_and_empty_combinations() -> None:
    document = _two_cases(100.0)
    rows = load_case_rows(document)
    with pytest.raises(GuiError) as caught:
        taken = CombinationRow(None, "LC1", "", None, (1.0, 1.0))
        document_with_load_sets(document, rows, (taken,))
    assert caught.value.code == "DUPLICATE_ID"
    with pytest.raises(GuiError) as caught:
        empty = CombinationRow(None, "C2", "", None, (None, None))
        document_with_load_sets(document, rows, (empty,))
    assert caught.value.code == EMPTY_COMBINATION
    with pytest.raises(GuiError) as caught:
        document_with_load_sets(document, (), ())
    assert caught.value.code == "NO_LOAD_CASE"


def test_load_sets_dialog_is_one_undo_step(qapp: QApplication) -> None:
    session = EditorSession(_two_cases(100.0))
    before = session.document
    dialog = LoadSetsDialog(session, _en)
    dialog.case_table.selectRow(1)
    dialog.remove_cases()
    dialog.add_case()
    dialog.add_case()
    dialog.add_combination()
    # The case and its factor column leave together.
    assert dialog.combination_table.columnCount() == 3 + 3
    dialog._on_ok()
    assert [case.case_id for case in session.document.load_cases] == ["LC1", "LC2", "LC3"]
    assert session.document.load_cases[1].forces == ()
    assert session.document.load_combinations[0].terms == (LoadCombinationTerm("LC1", 1.0),)
    assert len(session.document.load_combinations[1].terms) == 3
    assert session.document.input_revision == before.input_revision + 1
    session.undo()
    assert session.document.load_cases == before.load_cases
    dialog.close()


def test_dialog_with_an_invalid_factor_stays_open_and_edits_nothing(qapp: QApplication) -> None:
    session = EditorSession(_two_cases(100.0))
    before = session.document
    dialog = LoadSetsDialog(session, _en)
    set_cell(dialog.combination_table, 0, 3, "1,5")
    dialog._on_ok()
    assert session.document is before
    assert dialog._error_label.text() != ""
    dialog.close()


def test_tension_dialog_stores_every_table_as_one_edit(qapp: QApplication) -> None:
    session = EditorSession(_document(force_n=100.0))
    before = session.document
    dialog = TensionDialog(session, _en)
    for column, value in enumerate((5.0, 10.0, 5000.0, 0.2), start=1):
        set_cell(dialog.fastener_table, 0, column, value)
    set_cell(dialog.axial_table, 0, 4, 4000.0)
    dialog.add_axis()
    dialog._on_ok()
    assessment = session.document.assessment_input
    assert assessment is not None
    fastener = assessment.fasteners[0]
    assert fastener.hole_diameter is not None
    assert fastener.hole_diameter.convert_to("mm").value == 5.0
    assert fastener.joint_load_fraction == 0.2
    assert assessment.heel_axes[0].axis_id == "H1"
    case = session.document.load_cases[0]
    # The planar loads move into the case together with the new tension.
    assert case.forces == before.analysis_input.forces
    assert case.fastener_tensions[0].tension.value == 4000.0
    assert session.document.input_revision == before.input_revision + 1
    dialog.close()


def test_unchanged_tension_dialog_is_not_an_edit(qapp: QApplication) -> None:
    session = EditorSession(_document(force_n=100.0))
    before = session.document
    dialog = TensionDialog(session, _en)
    dialog._on_ok()
    assert session.document is before
    dialog.close()


def test_out_of_plane_load_is_stated_whole_or_not_at_all() -> None:
    document = _document(force_n=100.0)
    fasteners = fastener_input_rows(document)
    axes = heel_axis_rows(document)
    row = axial_load_rows(document)[0]
    with pytest.raises(GuiError) as caught:
        document_with_tension_inputs(document, (replace(row, fz_n=10.0),), fasteners, axes)
    assert caught.value.code == INCOMPLETE_OUT_OF_PLANE
    edited = document_with_tension_inputs(
        document, (replace(row, fz_n=10.0, mx_nmm=0.0, my_nmm=0.0),), fasteners, axes
    )
    assert edited.load_cases[0].out_of_plane is not None


def test_not_evaluated_is_never_shown_as_a_pass() -> None:
    document = _document(force_n=1.0)
    assert document.assessment_input is not None
    view = envelope_view(
        _solved(replace(document, embedded_library_snapshots=())).envelope, None
    )
    assert view.state == STATE_INCOMPLETE
    assert view.minimum is None


def test_canvas_follows_a_resize_until_the_user_zooms(qapp: QApplication) -> None:
    canvas = JointCanvas()
    canvas.set_scene_data(
        (CanvasFastener("A", -50.0, 0.0), CanvasFastener("B", 50.0, 0.0)), (), ()
    )
    canvas.resize(400, 300)
    canvas.show()
    qapp.processEvents()
    small = canvas.transform().m11()
    canvas.resize(800, 600)
    qapp.processEvents()
    assert canvas.transform().m11() > 1.5 * small
    canvas._user_view = True
    kept = canvas.transform().m11()
    canvas.resize(400, 300)
    qapp.processEvents()
    assert canvas.transform().m11() == kept
    canvas.fit_to_view()
    assert canvas.transform().m11() == pytest.approx(small, rel=0.05)
    canvas.close()


def test_load_case_row_without_an_original_starts_empty() -> None:
    document = _document(force_n=100.0)
    rows = (*load_case_rows(document), LoadCaseRow(None, "LC2", "new", None))
    edited = document_with_load_sets(document, rows, ())
    assert edited.load_cases[1].forces == ()
    assert edited.load_cases[0].forces == document.analysis_input.forces
