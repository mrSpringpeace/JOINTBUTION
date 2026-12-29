"""Envelope of separately assessed cases: minimum RF, ties, zero demand, failure."""

from __future__ import annotations

import math
from dataclasses import replace

import pytest

from jointbution.core import (
    AssessmentCompleteness,
    AssessmentEvaluation,
    AssessmentVerdict,
    JointAssessment,
    LoadCaseDefinition,
    PlanarForceDefinition,
    build_envelope,
)
from jointbution.core.assessment.envelope import (
    INCONSISTENT_ENVELOPE_CHECKS,
    EnvelopeCaseResult,
)
from jointbution.orchestration import (
    assess_joint_bundle,
    assess_load_sets,
    solve_bundle,
    solve_load_sets,
)
from test_fastener_shear_orchestration import _document, _quantity

_ALLOWABLE_N = 345.0 * math.pi * (4.8**2) / 4.0


def _cases(pairs: tuple[tuple[str, float], ...]):
    base = _document(force_n=1.0)
    cases = tuple(
        LoadCaseDefinition(
            case_id,
            "",
            forces=(
                PlanarForceDefinition(
                    load_id="L1",
                    fx=_quantity(fx_n, "N"),
                    fy=_quantity(0.0, "N"),
                    x=_quantity(0.0, "mm"),
                    y=_quantity(0.0, "mm"),
                ),
            ),
        )
        for case_id, fx_n in pairs
    )
    return replace(
        base,
        analysis_input=replace(base.analysis_input, forces=(), free_moments=()),
        load_cases=cases,
    )


def _envelope(pairs: tuple[tuple[str, float], ...]):
    document = _cases(pairs)
    return assess_load_sets(document, solve_load_sets(document))


def _shear_row(envelope, load_prefix: str = "fastener_shear:"):
    rows = [row for row in envelope.rows if row.check_id.startswith(load_prefix)]
    assert len(rows) == 1
    return rows[0]


def _shear_factor(assessment: JointAssessment) -> float | None:
    return assessment.fastener_shear[0].governing_reserve_factor


def test_minimum_reserve_factor_and_tie_keep_the_first_case() -> None:
    envelope = _envelope((("LC_A", 3000.0), ("LC_B", 10000.0)))
    row = _shear_row(envelope)
    assert row.governing_load_set_id == "LC_B"
    assert row.min_reserve_factor == pytest.approx(_ALLOWABLE_N / 10000.0, rel=1e-12)
    owner = next(item for item in envelope.cases if item.load_set_id == "LC_B")
    assert owner.assessment is not None
    assert row.min_reserve_factor == _shear_factor(owner.assessment)
    assert "LC_B" in row.failing_load_set_ids
    assert "LC_A" not in row.failing_load_set_ids

    tied = _envelope((("LC_FIRST", 3000.0), ("LC_SECOND", 3000.0)))
    tied_row = _shear_row(tied)
    assert tied_row.governing_load_set_id == "LC_FIRST"
    assert tied_row.min_reserve_factor == pytest.approx(_ALLOWABLE_N / 3000.0, rel=1e-12)


def test_zero_demand_does_not_govern_over_a_numeric_reserve_factor() -> None:
    envelope = _envelope((("LC_ZERO", 0.0), ("LC_LOAD", 3000.0)))
    zero = next(item for item in envelope.cases if item.load_set_id == "LC_ZERO")
    loaded = next(item for item in envelope.cases if item.load_set_id == "LC_LOAD")
    assert zero.assessment is not None and loaded.assessment is not None
    zero_shear = zero.assessment.fastener_shear[0]
    assert zero_shear.governing_reserve_factor is None
    assert zero_shear.check.evaluation is AssessmentEvaluation.PASS
    assert "ZERO_SHEAR_LOAD" in zero_shear.check.warnings
    row = _shear_row(envelope)
    assert row.governing_load_set_id == "LC_LOAD"
    assert row.min_reserve_factor == _shear_factor(loaded.assessment)
    assert "LC_ZERO" not in row.failing_load_set_ids
    assert "LC_ZERO" not in row.incomplete_load_set_ids


def test_one_failed_case_makes_the_envelope_fail() -> None:
    envelope = _envelope((("LC_PASS", 3000.0), ("LC_FAIL", 10000.0)))
    assert envelope.verdict is AssessmentVerdict.FAIL
    row = _shear_row(envelope)
    assert "LC_FAIL" in row.failing_load_set_ids
    passed = next(item for item in envelope.cases if item.load_set_id == "LC_PASS")
    failed = next(item for item in envelope.cases if item.load_set_id == "LC_FAIL")
    assert passed.assessment is not None and failed.assessment is not None
    assert passed.assessment.fastener_shear[0].check.evaluation is AssessmentEvaluation.PASS
    assert failed.assessment.summary.verdict is AssessmentVerdict.FAIL


def test_differing_check_sequences_are_incomplete_and_not_raised() -> None:
    def assessed(fastener_id: str) -> JointAssessment:
        base = _document(force_n=3000.0)
        analysis_fastener = replace(
            base.analysis_input.fasteners[0],
            fastener_id=fastener_id,
        )
        assert base.assessment_input is not None
        assessed_fastener = replace(
            base.assessment_input.fasteners[0],
            fastener_id=fastener_id,
        )
        document = replace(
            base,
            analysis_input=replace(
                base.analysis_input,
                fasteners=(analysis_fastener,),
            ),
            assessment_input=replace(
                base.assessment_input,
                fasteners=(assessed_fastener,),
            ),
        )
        bundle = solve_bundle(document)
        return assess_joint_bundle(document, bundle, None)

    first = assessed("F1")
    second = assessed("F9")
    envelope = build_envelope(
        (
            EnvelopeCaseResult("LC1", first, None),
            EnvelopeCaseResult("LC2", second, None),
        )
    )
    assert envelope.completeness is AssessmentCompleteness.INCOMPLETE
    assert envelope.error_code == INCONSISTENT_ENVELOPE_CHECKS
    assert envelope.verdict is not AssessmentVerdict.PASS
    # Both cases ran the same set; only the check-id sequence differs.
    assert envelope.check_set is first.check_set


def test_empty_envelope_is_not_a_vacuous_pass() -> None:
    envelope = build_envelope(())
    assert envelope.completeness is AssessmentCompleteness.INCOMPLETE
    assert envelope.verdict is AssessmentVerdict.NOT_EVALUATED
    assert envelope.rows == ()
    assert envelope.error_code is None
    assert envelope.check_set is None


def test_complete_cases_plus_one_unsolved_set_stay_incomplete() -> None:
    """Harness discriminator: a missing set must not hide behind complete ones."""

    from jointbution.core import AssessmentCheckSet, AssessmentCompleteness
    from jointbution.core.assessment.envelope import EnvelopeCaseResult, build_envelope
    from jointbution.orchestration import assess_joint_bundle, solve_bundle
    from test_joint_assessment import _claims
    from test_joint_assessment import _document as complete_document

    document = complete_document(AssessmentCheckSet.PUBLIC_NASA_MIL, _claims(), force_n=1000.0)
    assessed = assess_joint_bundle(document, solve_bundle(document), None)
    assert assessed.summary.completeness is AssessmentCompleteness.COMPLETE
    assert assessed.summary.verdict is AssessmentVerdict.PASS

    alone = build_envelope((EnvelopeCaseResult("LC1", assessed, None),))
    assert alone.completeness is AssessmentCompleteness.COMPLETE
    assert alone.verdict is AssessmentVerdict.PASS

    envelope = build_envelope(
        (
            EnvelopeCaseResult("LC1", assessed, None),
            EnvelopeCaseResult("C1", None, "EMPTY_LOAD_SET"),
        )
    )
    assert envelope.completeness is AssessmentCompleteness.INCOMPLETE
    assert envelope.verdict is not AssessmentVerdict.PASS
