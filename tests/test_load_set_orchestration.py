"""Per-case solve, linear combination, temperature and envelope anchors S14/S15."""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path

import pytest

from conftest import make_minimal_document, make_r1_a01_document, user_quantity
from jointbution.core import (
    AllowableMatchStatus,
    AllowableRejectionReason,
    AssessmentCompleteness,
    AssessmentVerdict,
    FreeMomentDefinition,
    InvalidProjectError,
    JointAssessment,
    LoadCaseDefinition,
    LoadCombinationDefinition,
    LoadCombinationTerm,
    PlanarForceDefinition,
    Quantity,
)
from jointbution.core.project import ProjectDocument
from jointbution.io import load_nytx
from jointbution.orchestration import (
    FrozenResultBundle,
    ResultIdentityError,
    assess_joint_bundle,
    assess_load_sets,
    document_for_load_set,
    freeze_r0_request,
    freeze_r1_request,
    solve_bundle,
    solve_load_sets,
)
from test_fastener_shear_orchestration import _document, _quantity

SYNTHETIC = Path(__file__).resolve().parent / "fixtures" / "synthetic"
PINNED_R0_HASH = "45d63b375a137f5aefed2f30f6a513128b4ab11d7e2647068eb839b691f82e5a"


def _close(actual: float, expected: float) -> None:
    if expected == 0.0:
        assert abs(actual) <= 1e-12
    else:
        assert abs(actual - expected) / abs(expected) <= 1e-12


def _components(bundle: FrozenResultBundle) -> dict[str, tuple[float, float]]:
    return {
        item.fastener_id: (item.qx_n, item.qy_n)
        for item in bundle.run.result.fasteners
    }


def _square(base):
    origin = base.analysis_input.forces[0]
    offset = PlanarForceDefinition(
        load_id="L2",
        fx=user_quantity(0.0, "N"),
        fy=user_quantity(8000.0, "N"),
        x=user_quantity(5.0, "mm"),
        y=user_quantity(0.0, "mm"),
    )
    moment = FreeMomentDefinition("M2", user_quantity(20000.0, "N*mm"))
    first = LoadCaseDefinition("LC1", "", forces=(origin,))
    second = LoadCaseDefinition("LC2", "", forces=(offset,), free_moments=(moment,))
    combination = LoadCombinationDefinition(
        "C1",
        "",
        terms=(
            LoadCombinationTerm("LC1", 1.0),
            LoadCombinationTerm("LC2", 1.5),
        ),
    )
    return replace(
        base,
        analysis_input=replace(base.analysis_input, forces=(), free_moments=()),
        load_cases=(first, second),
        load_combinations=(combination,),
    )


def _assert_superposition(document) -> dict[str, tuple[float, float]]:
    derived = document_for_load_set(document, "C1")
    assert [item.load_id for item in derived.analysis_input.forces] == ["LC1/L1", "LC2/L2"]
    assert [item.load_id for item in derived.analysis_input.free_moments] == ["LC2/M2"]
    scaled = derived.analysis_input.forces[1]
    assert scaled.fx.provenance.value == "derived"
    assert scaled.fy.provenance.value == "derived"
    assert "C1" in (scaled.fy.source or "")
    assert "1.5" in (scaled.fy.source or "")
    assert scaled.x is document.load_cases[1].forces[0].x
    assert scaled.y is document.load_cases[1].forces[0].y
    assert scaled.fy.value == 12000.0
    run = solve_load_sets(document)
    by_id = {entry.load_set_id: entry for entry in run.entries}
    assert all(entry.error_code is None and entry.bundle is not None for entry in run.entries)
    combined = _components(by_id["C1"].bundle)
    first = _components(by_id["LC1"].bundle)
    second = _components(by_id["LC2"].bundle)
    assert any(qy != 0.0 for _qx, qy in second.values())
    for fastener_id, (qx, qy) in combined.items():
        qx_1, qy_1 = first[fastener_id]
        qx_2, qy_2 = second[fastener_id]
        _close(qx, qx_1 + 1.5 * qx_2)
        _close(qy, qy_1 + 1.5 * qy_2)
    return combined


def test_combination_superposition_matches_r0_and_r1() -> None:
    r0 = _assert_superposition(_square(make_minimal_document()))
    r1 = _assert_superposition(_square(make_r1_a01_document()))
    assert set(r0) == {"F1", "F2", "F3", "F4"}
    assert set(r1) == set(r0)
    assert any(abs(qx) > 1.0 or abs(qy) > 1.0 for qx, qy in r0.values())


def test_case_temperature_changes_only_that_match() -> None:
    base = _document(force_n=4000.0)
    assert base.assessment_input is not None
    project_temperature = _quantity(293.15, "K")
    assessment = replace(base.assessment_input, design_temperature=project_temperature)
    force = base.analysis_input.forces[0]
    document = replace(
        base,
        assessment_input=assessment,
        analysis_input=replace(base.analysis_input, forces=(), free_moments=()),
        load_cases=(
            LoadCaseDefinition(
                "LC_COLD",
                "",
                forces=(force,),
                design_temperature=_quantity(293.15, "K"),
            ),
            LoadCaseDefinition(
                "LC_HOT",
                "",
                forces=(force,),
                design_temperature=_quantity(373.15, "K"),
            ),
            LoadCaseDefinition("LC_NONE", "", forces=(force,)),
        ),
    )
    cold = document_for_load_set(document, "LC_COLD")
    hot = document_for_load_set(document, "LC_HOT")
    plain = document_for_load_set(document, "LC_NONE")
    assert cold.assessment_input is not None
    assert hot.assessment_input is not None
    assert plain.assessment_input is not None
    assert cold.assessment_input.design_temperature is not None
    assert cold.assessment_input.design_temperature.value == 293.15
    assert hot.assessment_input.design_temperature is not None
    assert hot.assessment_input.design_temperature.value == 373.15
    assert plain.assessment_input.design_temperature is project_temperature
    assert freeze_r0_request(cold).input_hash == freeze_r0_request(hot).input_hash
    envelope = assess_load_sets(document, solve_load_sets(document))

    def shear(load_set_id: str):
        case = next(item for item in envelope.cases if item.load_set_id == load_set_id)
        assert case.assessment is not None
        return case.assessment.fastener_shear[0]

    cold_match = shear("LC_COLD").fsu_match
    plain_match = shear("LC_NONE").fsu_match
    hot_match = shear("LC_HOT").fsu_match
    assert cold_match.status is AllowableMatchStatus.MATCHED
    assert plain_match.status is AllowableMatchStatus.MATCHED
    assert hot_match.status is AllowableMatchStatus.NO_MATCH
    assert any(
        AllowableRejectionReason.TEMPERATURE_OUT_OF_RANGE in item.reasons
        for item in hot_match.rejections
    )
    assert "fsu_allowable:no_match" in shear("LC_HOT").check.missing_inputs


def _newtons(quantity: Quantity | None) -> float | None:
    if quantity is None:
        return None
    return quantity.convert_to("N").value


def _demands(assessment: JointAssessment) -> list[float]:
    values: list[float] = []

    def add(quantity: Quantity | None) -> None:
        value = _newtons(quantity)
        if value is not None:
            values.append(value)

    for item in assessment.fastener_shear:
        for plane in item.planes:
            add(plane.plane_load)
    for item in assessment.member_bearing:
        add(item.bearing_load)
    for item in assessment.edge_shear_out:
        add(item.edge_force)
    for item in assessment.net_section:
        add(item.tension_load)
    return values


def _shear_cases(pairs: tuple[tuple[str, float, float], ...]) -> ProjectDocument:
    base = _document(force_n=1.0)
    cases = tuple(
        LoadCaseDefinition(
            case_id,
            "",
            forces=(
                PlanarForceDefinition(
                    load_id="L1",
                    fx=_quantity(fx_n, "N"),
                    fy=_quantity(fy_n, "N"),
                    x=_quantity(0.0, "mm"),
                    y=_quantity(0.0, "mm"),
                ),
            ),
        )
        for case_id, fx_n, fy_n in pairs
    )
    return replace(
        base,
        analysis_input=replace(base.analysis_input, forces=(), free_moments=()),
        load_cases=cases,
    )


def test_s14_envelope_does_not_compose_non_simultaneous_components() -> None:
    document = _shear_cases((("LC1", 10000.0, 0.0), ("LC2", 0.0, 8000.0)))
    separate: list[float] = []
    for load_set_id in ("LC1", "LC2"):
        derived = document_for_load_set(document, load_set_id)
        bundle = solve_bundle(derived)
        separate.extend(_demands(assess_joint_bundle(derived, bundle, None)))
    envelope = assess_load_sets(document, solve_load_sets(document))
    envelope_demands: list[float] = []
    for case in envelope.cases:
        assert case.assessment is not None
        envelope_demands.extend(_demands(case.assessment))
    assert envelope_demands
    assert all(value in separate for value in envelope_demands)
    forbidden = math.hypot(10000.0, 8000.0)
    assert not any(abs(value - forbidden) <= 1e-6 for value in envelope_demands)
    assert not any(abs(value - forbidden) <= 1e-6 for value in separate)
    shear_rows = [
        row for row in envelope.rows if row.check_id.startswith("fastener_shear:")
    ]
    assert len(shear_rows) == 1
    shear = shear_rows[0]
    assert shear.governing_load_set_id == "LC1"
    allowable_n = 345.0 * math.pi * (4.8**2) / 4.0
    assert shear.min_reserve_factor == pytest.approx(allowable_n / 10000.0, rel=1e-12)
    for row in envelope.rows:
        if row.governing_load_set_id is None:
            assert row.min_reserve_factor is None
            continue
        assert row.governing_load_set_id in {"LC1", "LC2"}


def test_s15_unsolved_load_set_keeps_the_envelope_incomplete() -> None:
    base = _shear_cases((("LC1", 3000.0, 0.0),))
    empty = LoadCaseDefinition("LC_EMPTY", "", forces=(), free_moments=())
    combination = LoadCombinationDefinition(
        "C1",
        "",
        terms=(LoadCombinationTerm("LC1", 1.0),),
    )
    document = replace(
        base,
        load_cases=(*base.load_cases, empty),
        load_combinations=(combination,),
    )
    with pytest.raises(InvalidProjectError) as direct:
        document_for_load_set(document, "LC_EMPTY")
    assert direct.value.code == "EMPTY_LOAD_SET"
    zero = _shear_cases((("LC0", 0.0, 0.0),))
    assert document_for_load_set(zero, "LC0").analysis_input.forces[0].fx.value == 0.0
    run = solve_load_sets(document)
    by_id = {entry.load_set_id: entry for entry in run.entries}
    assert by_id["LC1"].bundle is not None
    assert by_id["C1"].bundle is not None
    assert by_id["LC_EMPTY"].bundle is None
    assert by_id["LC_EMPTY"].error_code == "EMPTY_LOAD_SET"
    envelope = assess_load_sets(document, run)
    assert envelope.completeness is AssessmentCompleteness.INCOMPLETE
    assert envelope.verdict is not AssessmentVerdict.PASS
    reported = {case.load_set_id: case.assessment for case in envelope.cases}
    assert reported["LC1"] is not None
    assert reported["C1"] is not None
    assert reported["LC_EMPTY"] is None
    stale = replace(document, input_revision=document.input_revision + 1)
    with pytest.raises(ResultIdentityError) as identity:
        assess_load_sets(stale, run)
    assert identity.value.code == "STALE_RESULT"


def test_migrated_lc1_hash_matches_the_schema8_identity() -> None:
    loaded = load_nytx(SYNTHETIC / "schema8_valid.nytx")
    derived = document_for_load_set(loaded, "LC1")
    assert freeze_r0_request(derived).input_hash == PINNED_R0_HASH
    assert freeze_r0_request(make_minimal_document()).input_hash == PINNED_R0_HASH
    authored = make_r1_a01_document()
    expected = freeze_r1_request(authored).input_hash
    moved = replace(
        authored,
        analysis_input=replace(authored.analysis_input, forces=(), free_moments=()),
        load_cases=(
            LoadCaseDefinition(
                "LC1",
                "",
                forces=authored.analysis_input.forces,
                free_moments=authored.analysis_input.free_moments,
            ),
        ),
    )
    assert freeze_r1_request(document_for_load_set(moved, "LC1")).input_hash == expected
