"""Envelope of already assessed load sets. No force is composed here.

``build_envelope`` copies reserve factors from the per-case assessments.
It does not form a resultant from components that belong to different
cases, and it does not recompute a reserve factor. A zero-demand pass has
no reserve factor and never governs over a numeric one. Ties keep the
first load set in the given order.

One missing, failed or incomplete case makes the envelope incomplete.
A differing check-set or check-id sequence is recorded as
``INCONSISTENT_ENVELOPE_CHECKS`` and an incomplete envelope. It is not
raised. ``error_code`` carries that code; the contract dataclass has no
separate place for it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from jointbution.core.assessment.check import AssessmentCheck
from jointbution.core.assessment.enums import (
    AssessmentApplicability,
    AssessmentCheckKind,
    AssessmentCheckSet,
    AssessmentCompleteness,
    AssessmentEvaluation,
    AssessmentVerdict,
)
from jointbution.core.assessment.joint_assessment import (
    JointAssessment,
    JointCheckResult,
    result_reserve_factor,
)
from jointbution.core.errors import InvalidAssessmentError

INCONSISTENT_ENVELOPE_CHECKS = "INCONSISTENT_ENVELOPE_CHECKS"


def _require_text_tuple(value: object, field: str) -> tuple[str, ...]:
    if not isinstance(value, tuple) or not all(isinstance(item, str) for item in value):
        raise InvalidAssessmentError(
            "INVALID_ENVELOPE",
            f"{field} must be a tuple of strings.",
        )
    if len(value) != len(set(value)):
        raise InvalidAssessmentError(
            "INVALID_ENVELOPE",
            f"{field} must not repeat a load set id.",
        )
    return value


def _is_incomplete(check: AssessmentCheck) -> bool:
    if check.applicability is AssessmentApplicability.NOT_APPLICABLE:
        return False
    if check.applicability in {
        AssessmentApplicability.UNDETERMINED,
        AssessmentApplicability.OUT_OF_SCOPE,
    }:
        return True
    return check.evaluation is AssessmentEvaluation.NOT_EVALUATED


@dataclass(frozen=True, slots=True)
class EnvelopeCaseResult:
    """One load set after solve and assessment. A missing assessment is not a pass."""

    load_set_id: str
    assessment: JointAssessment | None
    error_code: str | None

    def __post_init__(self) -> None:
        if not isinstance(self.load_set_id, str):
            raise InvalidAssessmentError(
                "INVALID_ENVELOPE",
                "load_set_id must be a string.",
            )
        if self.assessment is not None and not isinstance(self.assessment, JointAssessment):
            raise InvalidAssessmentError(
                "INVALID_ENVELOPE",
                "assessment must be a JointAssessment or None.",
            )
        if self.error_code is not None and (
            not isinstance(self.error_code, str) or self.error_code.strip() == ""
        ):
            raise InvalidAssessmentError(
                "INVALID_ENVELOPE",
                "error_code must be None or a non-empty string.",
            )
        if self.assessment is not None and self.error_code is not None:
            raise InvalidAssessmentError(
                "INVALID_ENVELOPE",
                "a case with an assessment must not also carry error_code.",
            )


@dataclass(frozen=True, slots=True)
class EnvelopeCheckRow:
    """Minimum copied reserve factor of one check, and the sets that did not pass it."""

    check_id: str
    kind: AssessmentCheckKind
    subject_id: str
    governing_load_set_id: str | None
    min_reserve_factor: float | None
    failing_load_set_ids: tuple[str, ...]
    incomplete_load_set_ids: tuple[str, ...]
    not_applicable_load_set_ids: tuple[str, ...]
    # False: the author switched the check off, so no set is listed for it.
    required: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.check_id, str) or self.check_id.strip() == "":
            raise InvalidAssessmentError(
                "INVALID_ENVELOPE",
                "check_id must be a non-empty string.",
            )
        if not isinstance(self.kind, AssessmentCheckKind):
            raise InvalidAssessmentError(
                "INVALID_ENVELOPE",
                "kind must be an AssessmentCheckKind.",
            )
        if not isinstance(self.subject_id, str):
            raise InvalidAssessmentError(
                "INVALID_ENVELOPE",
                "subject_id must be a string.",
            )
        if self.governing_load_set_id is not None and not isinstance(
            self.governing_load_set_id, str
        ):
            raise InvalidAssessmentError(
                "INVALID_ENVELOPE",
                "governing_load_set_id must be a string or None.",
            )
        if self.min_reserve_factor is not None and (
            isinstance(self.min_reserve_factor, bool)
            or not isinstance(self.min_reserve_factor, float)
            or not math.isfinite(self.min_reserve_factor)
        ):
            raise InvalidAssessmentError(
                "INVALID_ENVELOPE",
                "min_reserve_factor must be a finite float or None.",
            )
        if (self.governing_load_set_id is None) != (self.min_reserve_factor is None):
            raise InvalidAssessmentError(
                "INVALID_ENVELOPE",
                "governing_load_set_id and min_reserve_factor are both absent or both set.",
            )
        object.__setattr__(
            self,
            "failing_load_set_ids",
            _require_text_tuple(self.failing_load_set_ids, "failing_load_set_ids"),
        )
        object.__setattr__(
            self,
            "incomplete_load_set_ids",
            _require_text_tuple(self.incomplete_load_set_ids, "incomplete_load_set_ids"),
        )
        object.__setattr__(
            self,
            "not_applicable_load_set_ids",
            _require_text_tuple(
                self.not_applicable_load_set_ids,
                "not_applicable_load_set_ids",
            ),
        )


@dataclass(frozen=True, slots=True)
class JointEnvelope:
    """Per-check minimum reserve factor across load sets that were assessed separately."""

    check_set: AssessmentCheckSet | None
    cases: tuple[EnvelopeCaseResult, ...]
    rows: tuple[EnvelopeCheckRow, ...]
    completeness: AssessmentCompleteness
    verdict: AssessmentVerdict
    error_code: str | None = None

    def __post_init__(self) -> None:
        if self.check_set is not None and not isinstance(self.check_set, AssessmentCheckSet):
            raise InvalidAssessmentError(
                "INVALID_ENVELOPE",
                "check_set must be an AssessmentCheckSet or None.",
            )
        if not isinstance(self.cases, tuple) or not all(
            isinstance(item, EnvelopeCaseResult) for item in self.cases
        ):
            raise InvalidAssessmentError(
                "INVALID_ENVELOPE",
                "cases must be a tuple of EnvelopeCaseResult.",
            )
        if not isinstance(self.rows, tuple) or not all(
            isinstance(item, EnvelopeCheckRow) for item in self.rows
        ):
            raise InvalidAssessmentError(
                "INVALID_ENVELOPE",
                "rows must be a tuple of EnvelopeCheckRow.",
            )
        if not isinstance(self.completeness, AssessmentCompleteness):
            raise InvalidAssessmentError(
                "INVALID_ENVELOPE",
                "completeness must be an AssessmentCompleteness.",
            )
        if not isinstance(self.verdict, AssessmentVerdict):
            raise InvalidAssessmentError(
                "INVALID_ENVELOPE",
                "verdict must be an AssessmentVerdict.",
            )
        if self.error_code is not None and (
            not isinstance(self.error_code, str) or self.error_code.strip() == ""
        ):
            raise InvalidAssessmentError(
                "INVALID_ENVELOPE",
                "error_code must be None or a non-empty string.",
            )
        if (
            self.error_code is not None
            and self.completeness is not AssessmentCompleteness.INCOMPLETE
        ):
            raise InvalidAssessmentError(
                "INVALID_ENVELOPE",
                "an envelope error_code requires an incomplete envelope.",
            )
        row_ids = [item.check_id for item in self.rows]
        if len(row_ids) != len(set(row_ids)):
            raise InvalidAssessmentError(
                "INVALID_ENVELOPE",
                "envelope rows must not repeat a check_id.",
            )


def _check_id_sequence(assessment: JointAssessment) -> tuple[str, ...]:
    return tuple(item.check.check_id for item in assessment.ordered_results())


def build_envelope(cases: tuple[EnvelopeCaseResult, ...]) -> JointEnvelope:
    """Build the envelope from assessments that were already run one case at a time.

    An empty ``cases`` tuple is incomplete and not evaluated. It is not a
    vacuous pass. A numeric reserve factor is copied from the case that
    owns it. The smallest copied value governs, and the first case wins a tie.
    """

    if not isinstance(cases, tuple) or not all(
        isinstance(item, EnvelopeCaseResult) for item in cases
    ):
        raise InvalidAssessmentError(
            "INVALID_ENVELOPE",
            "cases must be a tuple of EnvelopeCaseResult.",
        )
    checked = tuple(cases)
    present = tuple(item for item in checked if item.assessment is not None)
    check_sets = {item.assessment.check_set for item in present if item.assessment is not None}
    sequences = {
        _check_id_sequence(item.assessment)
        for item in present
        if item.assessment is not None
    }
    consistent = len(check_sets) <= 1 and len(sequences) <= 1
    error_code = None if consistent or not present else INCONSISTENT_ENVELOPE_CHECKS
    all_present = len(checked) > 0 and len(present) == len(checked)
    assessments_complete = all(
        item.assessment is not None
        and item.assessment.summary.completeness is AssessmentCompleteness.COMPLETE
        for item in present
    )
    complete = all_present and assessments_complete and consistent and bool(present)
    completeness = (
        AssessmentCompleteness.COMPLETE if complete else AssessmentCompleteness.INCOMPLETE
    )
    check_set = next(iter(check_sets)) if len(check_sets) == 1 else None

    order: list[str] = []
    meta: dict[str, tuple[AssessmentCheckKind, str, bool]] = {}
    by_case: dict[str, dict[str, JointCheckResult]] = {}
    for case in checked:
        assessment = case.assessment
        if assessment is None:
            continue
        found: dict[str, JointCheckResult] = {}
        for result in assessment.ordered_results():
            check = result.check
            found[check.check_id] = result
            if check.check_id not in meta:
                meta[check.check_id] = (check.kind, check.subject_id, check.required)
                order.append(check.check_id)
        by_case[case.load_set_id] = found

    rows: list[EnvelopeCheckRow] = []
    for check_id in order:
        kind, subject_id, required = meta[check_id]
        failing: list[str] = []
        incomplete: list[str] = []
        not_applicable: list[str] = []
        governing_id: str | None = None
        minimum: float | None = None
        for case in checked:
            case_result = by_case.get(case.load_set_id, {}).get(check_id)
            if case.assessment is None or case_result is None:
                incomplete.append(case.load_set_id)
                continue
            check = case_result.check
            if check.applicability is AssessmentApplicability.NOT_APPLICABLE:
                not_applicable.append(case.load_set_id)
            elif not check.required and check.evaluation is AssessmentEvaluation.NOT_EVALUATED:
                # Switched off by the author: neither open work nor a pass.
                continue
            elif _is_incomplete(check):
                incomplete.append(case.load_set_id)
            elif check.evaluation is AssessmentEvaluation.FAIL:
                failing.append(case.load_set_id)
            reserve_factor = result_reserve_factor(case_result)
            if reserve_factor is not None and (minimum is None or reserve_factor < minimum):
                minimum = reserve_factor
                governing_id = case.load_set_id
        rows.append(
            EnvelopeCheckRow(
                check_id=check_id,
                kind=kind,
                subject_id=subject_id,
                governing_load_set_id=governing_id,
                min_reserve_factor=minimum,
                failing_load_set_ids=tuple(failing),
                incomplete_load_set_ids=tuple(incomplete),
                not_applicable_load_set_ids=tuple(not_applicable),
                required=required,
            )
        )

    verdicts = tuple(
        item.assessment.summary.verdict for item in present if item.assessment is not None
    )
    if any(item is AssessmentVerdict.FAIL for item in verdicts):
        verdict = AssessmentVerdict.FAIL
    elif (
        complete
        and any(item is AssessmentVerdict.PASS for item in verdicts)
        and all(
            item in {AssessmentVerdict.PASS, AssessmentVerdict.NOT_APPLICABLE}
            for item in verdicts
        )
    ):
        # A case whose required set is not applicable does not veto the passes.
        verdict = AssessmentVerdict.PASS
    elif all_present and verdicts and all(
        item is AssessmentVerdict.NOT_APPLICABLE for item in verdicts
    ):
        verdict = AssessmentVerdict.NOT_APPLICABLE
    else:
        verdict = AssessmentVerdict.NOT_EVALUATED
    return JointEnvelope(
        check_set=check_set,
        cases=checked,
        rows=tuple(rows),
        completeness=completeness,
        verdict=verdict,
        error_code=error_code,
    )
