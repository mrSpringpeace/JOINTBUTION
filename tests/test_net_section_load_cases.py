"""Net-section tension of each load case, its combinations and the empty project.

Section 30 mm x 1.6 mm with one 4.8 mm hole: A_net = 40.32 mm**2. With Ftu
from the claim and K_R = 1 the capacity is ``Ftu * A_net``. The tension of a
combination is the sum of ``factor * F`` (ECSS-E-HB-32-23A Rev.1 section 9.3.3).
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from jointbution.cli import main
from jointbution.core import (
    AllowableProperty,
    AssessmentCheckSet,
    AssessmentEvaluation,
    AssessmentVerdict,
    InvalidProjectError,
    LoadCaseDefinition,
    LoadCombinationDefinition,
    LoadCombinationTerm,
    NetSectionTensionDefinition,
    NetSectionTensionSource,
    ProjectDocument,
)
from jointbution.gui.edit_dialog import set_cell
from jointbution.gui.presenter import EditorSession, topology_editor_state_from_document
from jointbution.gui.tension_dialog import TensionDialog
from jointbution.io import dumps_nytx, loads_nytx, save_nytx
from jointbution.orchestration import (
    ResultIdentityError,
    assess_joint_bundle,
    assess_load_sets,
    solve_bundle,
    solve_load_sets,
)
from jointbution.reporting.model import build_report
from test_edge_shear_out import (
    _edge,
    _joint_claims,
    _net_row,
    _quantity,
    _settings,
    _single,
    _snapshot,
)
from test_fastener_shear_orchestration import _document

N_PER_LBF = 4.4482216152605
_NET_AREA_MM2 = (30.0 - 4.8) * 1.6


def _capacity_n() -> float:
    ftu = next(item for item in _joint_claims() if item.property is AllowableProperty.FTU)
    return ftu.value.convert_to("MPa").value * _NET_AREA_MM2


def _passing() -> ProjectDocument:
    """A complete one-bolt joint that passes every check under 1000 N."""

    base = _document(force_n=1000.0)
    joint = _single(
        diameter=_quantity(4.8, "mm"),
        thickness=_quantity(1.6, "mm"),
        edges=(_edge("L1", 9.7), _edge("L2", 9.7)),
        net_sections=(_net_row("L1"), _net_row("L2")),
    )
    fastener = replace(
        joint.fasteners[0], fastener_id=base.analysis_input.fasteners[0].fastener_id
    )
    return replace(
        base,
        assessment_input=replace(joint, fasteners=(fastener,)),
        assessment_settings=_settings(AssessmentCheckSet.PUBLIC_NASA_MIL),
        embedded_library_snapshots=_snapshot(*_joint_claims()),
    )


def _case(name: str, document: ProjectDocument, *tensions: tuple[str, float], unit: str = "N"):
    return LoadCaseDefinition(
        name,
        "",
        forces=document.analysis_input.forces,
        net_section_tensions=tuple(
            NetSectionTensionDefinition(layer_id, _quantity(value, unit))
            for layer_id, value in tensions
        ),
    )


def _authored(project_tension_n: float | None) -> ProjectDocument:
    document = _passing()
    assert document.assessment_input is not None
    tension = None if project_tension_n is None else _quantity(project_tension_n, "N")
    sections = tuple(
        replace(item, tension_source=NetSectionTensionSource.AUTHORED, tension_load=tension)
        for item in document.assessment_input.net_sections
    )
    return replace(
        document, assessment_input=replace(document.assessment_input, net_sections=sections)
    )


def _with_cases(
    document: ProjectDocument,
    cases: tuple[LoadCaseDefinition, ...],
    terms: tuple[tuple[str, float], ...] = (),
) -> ProjectDocument:
    combination = LoadCombinationDefinition(
        "C1", "", tuple(LoadCombinationTerm(*term) for term in terms)
    ) if terms else None
    return replace(
        document,
        analysis_input=replace(document.analysis_input, forces=()),
        load_cases=cases,
        load_combinations=() if combination is None else (combination,),
    )


def _sections(document: ProjectDocument) -> dict[str, object]:
    envelope = assess_load_sets(document, solve_load_sets(document))
    return {
        case.load_set_id: case.assessment.net_section[0]
        for case in envelope.cases
        if case.assessment is not None
    }


@pytest.mark.parametrize("imperial", [False, True])
def test_combination_multiplies_the_section_tension_of_its_case(imperial: bool) -> None:
    unit, scale = ("lbf", N_PER_LBF) if imperial else ("N", 1.0)
    document = _authored(None)
    applied_n = _capacity_n() / 1.6
    both = (("L1", applied_n / scale), ("L2", applied_n / scale))
    results = _sections(
        _with_cases(document, (_case("LC1", document, *both, unit=unit),), (("LC1", 2.0),))
    )
    assert results["LC1"].reserve_factor == pytest.approx(1.6, rel=1e-12)
    assert results["LC1"].check.evaluation is AssessmentEvaluation.PASS
    assert results["C1"].reserve_factor == pytest.approx(0.8, rel=1e-12)
    assert results["C1"].check.evaluation is AssessmentEvaluation.FAIL


def test_signs_add_exactly_and_net_compression_is_no_tension() -> None:
    document = _authored(None)
    pull = _case("LC1", document, ("L1", 5000.0), ("L2", 5000.0))
    push = _case("LC2", document, ("L1", -2000.0), ("L2", -9000.0))
    envelope = assess_load_sets(
        joint := _with_cases(document, (pull, push), (("LC1", 1.0), ("LC2", 1.0))),
        solve_load_sets(joint),
    )
    first, second = envelope.cases[2].assessment.net_section
    assert first.tension_load.convert_to("N").value == pytest.approx(3000.0, rel=1e-12)
    assert second.tension_load.convert_to("N").value == 0.0
    assert second.reserve_factor is None
    reversed_push = _with_cases(document, (pull, push), (("LC2", -1.0),))
    assert _sections(reversed_push)["C1"].tension_load.convert_to("N").value == 2000.0


def test_one_project_tension_serves_one_load_set_only() -> None:
    document = _authored(1000.0)
    assert _sections(_with_cases(document, (_case("LC1", document),)))["LC1"].reserve_factor == (
        pytest.approx(_capacity_n() / 1000.0, rel=1e-12)
    )
    several = _sections(
        _with_cases(document, (_case("LC1", document),), (("LC1", 2.0),))
    )
    for result in several.values():
        assert result.check.evaluation is AssessmentEvaluation.NOT_EVALUATED
        assert result.check.missing_inputs == ("net_section_tension_load",)


def test_one_silent_case_leaves_the_combination_incomplete() -> None:
    document = _authored(None)
    stated = _case("LC1", document, ("L1", 1000.0), ("L2", 1000.0))
    results = _sections(
        _with_cases(document, (stated, _case("LC2", document)), (("LC1", 1.0), ("LC2", 1.0)))
    )
    assert results["LC1"].check.evaluation is AssessmentEvaluation.PASS
    assert results["LC2"].check.missing_inputs == ("net_section_tension_load",)
    assert results["C1"].check.missing_inputs == ("net_section_tension_load",)


def test_section_tension_survives_the_file_and_must_name_a_layer() -> None:
    document = _authored(None)
    case = _case("LC1", document, ("L1", 1000.0), ("L2", -5.0))
    stored = _with_cases(document, (case,))
    text = dumps_nytx(stored)
    assert loads_nytx(text).load_cases[0].net_section_tensions == case.net_section_tensions
    assert dumps_nytx(loads_nytx(text)) == text
    with pytest.raises(InvalidProjectError) as unknown:
        _with_cases(document, (_case("LC1", document, ("L9", 1.0)),))
    assert unknown.value.code == "UNKNOWN_TENSION_LAYER"
    with pytest.raises(InvalidProjectError) as twice:
        _case("LC1", document, ("L1", 1.0), ("L1", 2.0))
    assert twice.value.code == "DUPLICATE_NET_SECTION_TENSION"
    with pytest.raises(InvalidProjectError) as unit:
        NetSectionTensionDefinition("L1", _quantity(1.0, "mm"))
    assert unit.value.code == "INVALID_NET_SECTION_TENSION_DIMENSION"


def test_dialog_edits_the_section_tension_of_each_case(qapp: QApplication) -> None:
    document = _authored(None)
    cases = (_case("LC1", document, ("L1", 7.0)), _case("LC2", document))
    session = EditorSession(_with_cases(document, cases))
    dialog = TensionDialog(session, lambda key, **values: key)
    # Load case, Fz, Mx, My, one fastener, then the layers L1 and L2.
    assert dialog.axial_table.columnCount() == 7
    set_cell(dialog.axial_table, 1, 6, -30.0)
    dialog._on_ok()
    dialog.close()
    first, second = session.document.load_cases
    assert first.net_section_tensions == cases[0].net_section_tensions
    assert [(item.layer_id, item.tension.value) for item in second.net_section_tensions] == [
        ("L2", -30.0)
    ]
    session.clear_assessment_topology()
    assert all(case.net_section_tensions == () for case in session.document.load_cases)


def test_section_and_case_never_state_the_tension_together() -> None:
    document = _authored(1000.0)
    with pytest.raises(InvalidProjectError) as twice:
        _with_cases(document, (_case("LC1", document, ("L1", 20000.0)),))
    assert twice.value.code == "SECTION_TENSION_STATED_TWICE"
    summed = _passing()
    with pytest.raises(InvalidProjectError) as unused:
        _with_cases(summed, (_case("LC1", summed, ("L1", 1000.0)),))
    assert unused.value.code == "UNKNOWN_TENSION_LAYER"


def _set_section(session: EditorSession, **values: object) -> None:
    state = topology_editor_state_from_document(session.document)
    rows = tuple(
        replace(row, **values) if row.layer_id == "L1" else row for row in state.net_sections
    )
    session.replace_assessment_topology(replace(state, net_sections=rows))


def test_switching_the_tension_source_does_not_revive_an_old_case_value() -> None:
    document = _authored(None)
    case = _case("LC1", document, ("L1", 1000.0), ("L2", 1000.0))
    session = EditorSession(_with_cases(document, (case,)))
    _set_section(session, tension_source=NetSectionTensionSource.FASTENER_LOAD_SUM)
    kept = session.document.load_cases[0].net_section_tensions
    assert [item.layer_id for item in kept] == ["L2"]
    _set_section(
        session, tension_source=NetSectionTensionSource.AUTHORED, tension_load_n=20000.0
    )
    result = _sections(session.document)["LC1"]
    assert result.reserve_factor == pytest.approx(_capacity_n() / 20000.0, rel=1e-12)
    assert result.check.evaluation is AssessmentEvaluation.FAIL


def test_tension_typed_into_the_topology_replaces_the_case_value() -> None:
    document = _authored(None)
    session = EditorSession(
        _with_cases(document, (_case("LC1", document, ("L1", 1000.0), ("L2", 1.0)),))
    )
    _set_section(session, tension_load_n=20000.0)
    assert _sections(session.document)["LC1"].check.evaluation is AssessmentEvaluation.FAIL


def test_dialog_moves_the_section_tension_to_the_cases(qapp: QApplication) -> None:
    session = EditorSession(_authored(1000.0))
    dialog = TensionDialog(session, lambda key, **values: key)
    set_cell(dialog.axial_table, 0, 5, 20000.0)
    dialog._on_ok()
    dialog.close()
    assessment = session.document.assessment_input
    assert assessment is not None
    first, second = assessment.net_sections
    assert first.tension_load is None
    assert second.tension_load is not None and second.tension_load.value == 1000.0
    assert _sections(session.document)["LC1"].check.evaluation is AssessmentEvaluation.FAIL


def test_unchanged_dialog_text_keeps_the_authored_quantity(qapp: QApplication) -> None:
    """15 shown digits of 100 lbf or of a computed force are not a new number."""

    document = _authored(None)
    base = _case("LC1", document, ("L1", 100.0), unit="lbf")
    exact = NetSectionTensionDefinition("L2", _quantity(17740.800000000003, "N"))
    case = replace(base, net_section_tensions=(*base.net_section_tensions, exact))
    session = EditorSession(_with_cases(document, (case,)))
    before = session.document
    dialog = TensionDialog(session, lambda key, **values: key)
    dialog._on_ok()
    dialog.close()
    assert session.document is before
    swapped = replace(case, net_section_tensions=tuple(reversed(case.net_section_tensions)))
    session = EditorSession(_with_cases(document, (swapped,)))
    before = session.document
    dialog = TensionDialog(session, lambda key, **values: key)
    dialog._on_ok()
    dialog.close()
    assert session.document is before


def test_run_of_the_same_revision_with_other_strength_inputs_is_stale() -> None:
    document = _authored(None)
    light = _with_cases(document, (_case("LC1", document, ("L1", 1.0), ("L2", 1.0)),))
    heavy = _with_cases(document, (_case("LC1", document, ("L1", 90000.0), ("L2", 1.0)),))
    assert light.input_revision == heavy.input_revision
    run = solve_load_sets(light)
    envelope = assess_load_sets(light, run)
    with pytest.raises(ResultIdentityError):
        assess_load_sets(heavy, run)
    with pytest.raises(ResultIdentityError):
        build_report(heavy, run, envelope)


def test_run_without_every_load_set_is_stale() -> None:
    document = _authored(None)
    passing = _case("LC1", document, ("L1", 1000.0), ("L2", 1000.0))
    failing = _case("LC2", document, ("L1", 90000.0), ("L2", 1000.0))
    part = solve_load_sets(_with_cases(document, (passing,)))
    whole = _with_cases(document, (passing, failing))
    with pytest.raises(ResultIdentityError):
        assess_load_sets(whole, part)
    with pytest.raises(ResultIdentityError):
        build_report(whole, part, None)


def test_assessment_takes_one_load_set_with_loads() -> None:
    document = _authored(None)
    named = _with_cases(document, (_case("LC1", document, ("L1", 1.0)),))
    empty = replace(document, analysis_input=replace(document.analysis_input, forces=()))
    for wrong, code in ((named, "LOAD_SET_NOT_SELECTED"), (empty, "EMPTY_LOAD_SET")):
        with pytest.raises(InvalidProjectError) as caught:
            assess_joint_bundle(wrong, solve_bundle(wrong), None)
        assert caught.value.code == code


def test_project_without_loads_is_an_error_and_not_a_pass(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = _passing()
    loaded = tmp_path / "loaded.nytx"
    save_nytx(document, loaded)
    assert main(["assess", str(loaded)]) == 0
    envelope = json.loads(capsys.readouterr().out)["envelope"]
    assert envelope["verdict"] == AssessmentVerdict.PASS.value
    several = tmp_path / "several.nytx"
    save_nytx(
        _with_cases(document, (LoadCaseDefinition("LC1", ""), LoadCaseDefinition("LC2", ""))),
        several,
    )
    assert main(["assess", str(several)]) != 0
    assert "EMPTY_LOAD_SET" in capsys.readouterr().err
    empty = tmp_path / "empty.nytx"
    save_nytx(
        replace(document, analysis_input=replace(document.analysis_input, forces=())), empty
    )
    assert main(["assess", str(empty)]) != 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "EMPTY_LOAD_SET" in captured.err
