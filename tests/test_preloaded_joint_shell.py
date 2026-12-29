"""Project file, command line, report and window of the preloaded bolt."""

from __future__ import annotations

import csv
import io
import json
from dataclasses import replace
from functools import partial
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QComboBox

from jointbution.cli import main
from jointbution.core import (
    DEFAULT_PRELOADED_JOINT_SETTINGS,
    AssessmentCheckKind,
    PreloadMethod,
    ProjectDocument,
)
from jointbution.gui.edit_dialog import set_cell
from jointbution.gui.main_window import MainWindow
from jointbution.gui.preload_dialog import PreloadDialog
from jointbution.gui.preload_rows import (
    document_with_preload,
    preload_columns,
)
from jointbution.gui.presenter import (
    EditorSession,
    GuiError,
    build_assessment_input_from_topology_state,
    topology_editor_state_from_document,
)
from jointbution.gui.settings import GuiPreferences
from jointbution.gui.tension_dialog import TensionDialog
from jointbution.i18n import SUPPORTED_LOCALES, load_catalogs, translate
from jointbution.io import save_nytx
from jointbution.io.errors import InvalidEnvelopeError
from jointbution.io.project_json import dumps_nytx, loads_nytx
from jointbution.orchestration import assess_load_sets, solve_load_sets
from jointbution.reporting.csv_export import render_csv
from jointbution.reporting.envelope_view import STATE_NOT_ASSESSED, envelope_view
from jointbution.reporting.html import render_html
from jointbution.reporting.model import solved_report
from jointbution.reporting.preload_fields import (
    FACTOR_FIELDS,
    PRELOAD_FIELDS,
    REQUIREMENT_FIELDS,
)
from jointbution.reporting.rows import joint_rows
from jointbution.reporting.text import check_detail_lines
from test_preloaded_joint import UNIT_FACTORS, _joint, _nominal, _q, _torque

ROW = {name: row for row, (name, _) in enumerate(PRELOAD_FIELDS, start=1)}


def _en(key: str, **values: str) -> str:
    return load_catalogs()["en"][key].format(**values)


def _torque_joint() -> ProjectDocument:
    return _joint(_torque(), diameter=6.0, area=20.12, fty=950.0)


@pytest.mark.parametrize("imperial", [False, True])
def test_round_trip_keeps_every_authored_input(imperial: bool) -> None:
    joint = replace(UNIT_FACTORS, yield_factor=None, require_crushing=False)
    for document in (_joint(_nominal(imperial), joint=joint, imperial=imperial), _torque_joint()):
        text = dumps_nytx(document)
        assert loads_nytx(text) == document
        assert dumps_nytx(loads_nytx(text)) == text


def test_schema_11_gains_no_preload_and_no_factor() -> None:
    payload = json.loads(dumps_nytx(_joint(_nominal())))
    payload["schema_version"] = 11
    with pytest.raises(InvalidEnvelopeError, match="unknown field"):
        loads_nytx(json.dumps(payload))
    del payload["assessment_input"]["preloaded_joint"]
    for fastener in payload["assessment_input"]["fasteners"]:
        del fastener["preload"]
    migrated = loads_nytx(json.dumps(payload)).assessment_input
    assert migrated is not None
    assert migrated.preloaded_joint == DEFAULT_PRELOADED_JOINT_SETTINGS
    assert migrated.preloaded_joint.fitting_factor is None
    assert [item.preload for item in migrated.fasteners] == [None]


@pytest.mark.parametrize("value", [1, True, "1.5", 0.9])
def test_a_stored_factor_must_be_a_number_of_at_least_one(value: object) -> None:
    payload = json.loads(dumps_nytx(_joint(_nominal())))
    payload["assessment_input"]["preloaded_joint"]["fitting_factor"] = value
    if value == 1 and value is not True:
        assert loads_nytx(json.dumps(payload)) == _joint(_nominal())
        return
    with pytest.raises(InvalidEnvelopeError):
        loads_nytx(json.dumps(payload))


def test_cli_reports_every_check_and_its_unit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = tmp_path / "bolt.nytx"
    save_nytx(_torque_joint(), project)
    main(["assess", str(project)])
    checks = {
        item["kind"]: item["details"]
        for item in json.loads(capsys.readouterr().out)["checks"]
    }
    assert checks["bolt_tightening"]["unit"] == "MPa"
    assert checks["bolt_tightening"]["capacity"] == pytest.approx(950.0)
    assert checks["joint_separation"]["unit"] == "N"
    assert checks["joint_separation"]["preload_min_n"] == pytest.approx(4848.0, rel=5e-4)
    assert checks["joint_separation"]["demand"] == pytest.approx(8000.0)


@pytest.mark.parametrize("language", SUPPORTED_LOCALES)
def test_report_lists_inputs_factors_and_the_scope(language: str) -> None:
    tr = partial(translate, language)
    text = render_html(solved_report(_torque_joint()), tr, language=language)
    assert tr("report.preload_scope") in text
    assert tr("report.loads_with_limit_checks") in text
    assert tr("report.loads_are_ultimate") not in text
    assert tr("gui.preload.field.torque") in text
    # An input that no bolt states takes no row.
    assert tr("gui.preload.field.nominal_preload") not in text
    assert "13.65" in text
    for leftover in ("gui.", "report.", "require_", "_factor"):
        assert leftover not in text
    missing = _joint(
        _nominal(faying_friction=0.5), joint=DEFAULT_PRELOADED_JOINT_SETTINGS, fraction=None
    )
    shown = render_html(solved_report(missing), tr, language=language)
    assert tr("gui.joint.missing.fitting_factor") in shown
    assert tr("gui.joint.missing.faying_friction_above_untested_limit") in shown
    assert "fitting_factor" not in shown


def test_a_switched_off_check_is_neither_a_pass_nor_open_work() -> None:
    document = _joint(_nominal(), joint=replace(UNIT_FACTORS, require_tightening=False))
    run = solve_load_sets(document)
    envelope = assess_load_sets(document, run)
    states = {row.kind: row.state for row in envelope_view(envelope, run).rows}
    assert states[AssessmentCheckKind.BOLT_TIGHTENING] == STATE_NOT_ASSESSED
    assessment = envelope.cases[0].assessment
    assert assessment is not None
    row = next(item for item in envelope.rows if item.kind is AssessmentCheckKind.BOLT_TIGHTENING)
    assert not row.required
    assert row.incomplete_load_set_ids == ()
    required = _joint(_nominal())
    other = assess_load_sets(required, solve_load_sets(required))
    row = next(item for item in other.rows if item.kind is AssessmentCheckKind.BOLT_TIGHTENING)
    assert row.required
    assert row.incomplete_load_set_ids == ("LC1",)
    table = {
        item["check"]: item
        for item in csv.DictReader(io.StringIO(render_csv(solved_report(document), language="en")))
    }
    assert table["bolt_tightening"]["required"] == "no"
    assert table["bolt_tightening"]["applicability_basis"] == "not_required_by_author"
    assert table["joint_slip"]["required"] == "yes"
    rows = [
        row for row in joint_rows(assessment) if row.kind is AssessmentCheckKind.BOLT_TIGHTENING
    ]
    assert any("switched off" in line for line in check_detail_lines(_en, rows[0]))


def test_tightening_row_never_shows_a_stress_as_a_force() -> None:
    document = _torque_joint()
    assessment = assess_load_sets(document, solve_load_sets(document)).cases[0].assessment
    assert assessment is not None
    row = next(
        item for item in joint_rows(assessment) if item.kind is AssessmentCheckKind.BOLT_TIGHTENING
    )
    assert row.demand_n is None and row.capacity_n is None and row.reserve_factor is not None
    assert any("[MPa]" in line for line in check_detail_lines(_en, row))


def test_dialog_stores_a_new_preload_as_one_undo_step(qapp: QApplication) -> None:
    document = _joint(_nominal(), joint=DEFAULT_PRELOADED_JOINT_SETTINGS)
    assert document.assessment_input is not None
    empty = replace(
        document,
        assessment_input=replace(
            document.assessment_input,
            fasteners=(replace(document.assessment_input.fasteners[0], preload=None),),
        ),
    )
    session = EditorSession(empty)
    dialog = PreloadDialog(session, _en)
    dialog._methods[0].setCurrentIndex(
        dialog._methods[0].findData(PreloadMethod.TIGHTENING_TORQUE.value)
    )
    set_cell(dialog.table, ROW["torque"], 1, "13.65")
    dialog.factor_edits["fitting_factor"].setText("1.15")
    dialog.requirement_boxes["require_slip"].setChecked(False)
    dialog._on_ok()
    stored = session.document.assessment_input
    assert stored is not None
    preload = stored.fasteners[0].preload
    assert preload is not None and preload.torque is not None
    assert preload.torque.convert_to("N*mm").value == pytest.approx(13650.0)
    assert preload.thread_pitch is None
    assert stored.preloaded_joint.fitting_factor == 1.15
    assert stored.preloaded_joint.slip_factor is None
    assert stored.preloaded_joint.require_slip is False
    session.undo()
    assert session.document.assessment_input == empty.assessment_input


@pytest.mark.parametrize("imperial", [False, True])
def test_unchanged_dialog_is_not_an_edit(qapp: QApplication, imperial: bool) -> None:
    document = _joint(_nominal(imperial), imperial=imperial)
    session = EditorSession(document)
    assert PreloadDialog(session, _en).edited_document() == document


def test_numbers_longer_than_a_cell_survive_an_unchanged_dialog(qapp: QApplication) -> None:
    joint = replace(UNIT_FACTORS, fitting_factor=1.0 + 1.0 / 7.0)
    # Above the untested limit in the last digit; the cell shows 0.1.
    document = _joint(
        _torque(faying_friction=0.10000000000000005),
        joint=joint,
        fraction=1.0 / 7.0,
        diameter=6.0,
        area=20.12,
    )
    session = EditorSession(document)
    assert PreloadDialog(session, _en).edited_document() == document
    assert TensionDialog(session, _en).edited_document() == document


def test_changing_the_method_drops_the_inputs_of_the_other_one(qapp: QApplication) -> None:
    session = EditorSession(_joint(_nominal()))
    dialog = PreloadDialog(session, _en)
    dialog._methods[0].setCurrentIndex(2)
    preload = dialog.edited_document().assessment_input.fasteners[0].preload  # type: ignore[union-attr]
    assert preload is not None
    assert preload.method is PreloadMethod.TIGHTENING_TORQUE
    assert preload.nominal_preload is None
    assert preload.creep_loss == _q(0.0, "N")
    dialog._methods[0].setCurrentIndex(0)
    assert dialog.edited_document().assessment_input.fasteners[0].preload is None  # type: ignore[union-attr]
    # Going back restores what was typed.
    dialog._methods[0].setCurrentIndex(1)
    assert dialog.edited_document() == session.document


def test_a_percentage_keeps_the_dialog_open(qapp: QApplication) -> None:
    session = EditorSession(_joint(_nominal()))
    before = session.document
    dialog = PreloadDialog(session, _en)
    set_cell(dialog.table, ROW["preload_scatter"], 1, "25")
    dialog._on_ok()
    assert session.document == before
    assert dialog._error_label.text() == _en("gui.error.preload_input_out_of_range")


def test_other_editors_keep_the_preload(qapp: QApplication) -> None:
    document = _joint(_nominal())
    assert document.assessment_input is not None
    assert TensionDialog(EditorSession(document), _en).edited_document() == document
    rebuilt = build_assessment_input_from_topology_state(
        topology_editor_state_from_document(document),
        previous=document.assessment_input,
    )
    assert rebuilt.preloaded_joint == document.assessment_input.preloaded_joint
    assert rebuilt.fasteners[0].preload == document.assessment_input.fasteners[0].preload


def test_a_factor_below_one_is_refused_by_the_window() -> None:
    document = _joint(_nominal())
    factors: dict[str, float | None] = dict.fromkeys(FACTOR_FIELDS, 1.0)
    factors["slip_factor"] = 0.9
    with pytest.raises(GuiError) as caught:
        document_with_preload(
            document, preload_columns(document), factors, dict.fromkeys(REQUIREMENT_FIELDS, True)
        )
    assert caught.value.code == "INVALID_PRELOADED_JOINT_FACTOR"


def test_window_offers_the_dialog(qapp: QApplication, tmp_path: Path) -> None:
    settings = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    project = tmp_path / "bolt.nytx"
    save_nytx(_joint(_nominal()), project)
    window = MainWindow(preferences=GuiPreferences(settings))
    window.session.open_path(project)
    assert window.action_edit_preload.text() == _en("gui.action.edit_preload")
    dialog = PreloadDialog(window.session, _en, window)
    assert len(dialog.findChildren(QComboBox)) == 3
    window.close()
