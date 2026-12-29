"""Aggregate required metal-assessment checks without inventing a pass."""

from __future__ import annotations

from dataclasses import dataclass

from jointbution.core.assessment._validation import require_enum, require_unique_strings
from jointbution.core.assessment.check import AssessmentCheck
from jointbution.core.assessment.enums import (
    AssessmentApplicability,
    AssessmentCompleteness,
    AssessmentEvaluation,
    AssessmentVerdict,
)
from jointbution.core.errors import InvalidAssessmentError


def _require_id_tuple(value: object, *, field: str) -> tuple[str, ...]:
    return require_unique_strings(
        value,
        field=field,
        type_code="INVALID_SUMMARY_IDS",
        duplicate_code="DUPLICATE_CHECK_ID",
    )


def _is_subsequence(items: tuple[str, ...], parent: tuple[str, ...]) -> bool:
    index = 0
    for item in parent:
        if index < len(items) and items[index] == item:
            index += 1
    return index == len(items)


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
class AssessmentSummary:
    """Required-set completeness and verdict. Optional checks do not govern.

    Completeness and verdict are independent: a required fail remains fail
    while another required check can still make the set incomplete
    (docs/VALIDACE_A_PLAN.md acceptance case S08 and the fail-plus-incomplete
    discriminator).
    """

    completeness: AssessmentCompleteness
    verdict: AssessmentVerdict
    required_check_ids: tuple[str, ...]
    incomplete_check_ids: tuple[str, ...]
    failed_check_ids: tuple[str, ...]
    passed_check_ids: tuple[str, ...]
    not_applicable_check_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        require_enum(
            self.completeness,
            AssessmentCompleteness,
            field="completeness",
            code="INVALID_COMPLETENESS",
        )
        require_enum(
            self.verdict,
            AssessmentVerdict,
            field="verdict",
            code="INVALID_VERDICT",
        )
        required_check_ids = _require_id_tuple(
            self.required_check_ids,
            field="required_check_ids",
        )
        incomplete_check_ids = _require_id_tuple(
            self.incomplete_check_ids,
            field="incomplete_check_ids",
        )
        failed_check_ids = _require_id_tuple(
            self.failed_check_ids,
            field="failed_check_ids",
        )
        passed_check_ids = _require_id_tuple(
            self.passed_check_ids,
            field="passed_check_ids",
        )
        not_applicable_check_ids = _require_id_tuple(
            self.not_applicable_check_ids,
            field="not_applicable_check_ids",
        )
        object.__setattr__(self, "required_check_ids", required_check_ids)
        object.__setattr__(self, "incomplete_check_ids", incomplete_check_ids)
        object.__setattr__(self, "failed_check_ids", failed_check_ids)
        object.__setattr__(self, "passed_check_ids", passed_check_ids)
        object.__setattr__(self, "not_applicable_check_ids", not_applicable_check_ids)
        if not required_check_ids:
            raise InvalidAssessmentError(
                "NO_REQUIRED_CHECKS",
                "an assessment summary must be governed by at least one "
                "required check.",
            )
        classified = (
            incomplete_check_ids
            + failed_check_ids
            + passed_check_ids
            + not_applicable_check_ids
        )
        if len(classified) != len(set(classified)):
            raise InvalidAssessmentError(
                "INCONSISTENT_SUMMARY",
                "a required check must appear in exactly one classification "
                "tuple.",
            )
        if set(classified) != set(required_check_ids):
            raise InvalidAssessmentError(
                "INCONSISTENT_SUMMARY",
                "classification tuples must cover the required checks and no "
                "others.",
            )
        for field_name, items in (
            ("incomplete_check_ids", incomplete_check_ids),
            ("failed_check_ids", failed_check_ids),
            ("passed_check_ids", passed_check_ids),
            ("not_applicable_check_ids", not_applicable_check_ids),
        ):
            if not _is_subsequence(items, required_check_ids):
                raise InvalidAssessmentError(
                    "INCONSISTENT_SUMMARY",
                    f"{field_name} must preserve required-check input order.",
                )
        if incomplete_check_ids:
            expected_completeness = AssessmentCompleteness.INCOMPLETE
        else:
            expected_completeness = AssessmentCompleteness.COMPLETE
        if self.completeness is not expected_completeness:
            raise InvalidAssessmentError(
                "INCONSISTENT_SUMMARY",
                "completeness must follow whether any required check is still "
                "incomplete.",
            )
        if failed_check_ids:
            expected_verdict = AssessmentVerdict.FAIL
        elif incomplete_check_ids:
            expected_verdict = AssessmentVerdict.NOT_EVALUATED
        elif passed_check_ids:
            expected_verdict = AssessmentVerdict.PASS
        else:
            expected_verdict = AssessmentVerdict.NOT_APPLICABLE
        if self.verdict is not expected_verdict:
            raise InvalidAssessmentError(
                "INCONSISTENT_SUMMARY",
                "verdict must follow required fails, incompleteness and "
                "explicit not_applicable resolution.",
            )


def summarize_assessment(checks: tuple[AssessmentCheck, ...]) -> AssessmentSummary:
    """Summarize required checks. An empty or all-optional set is an error.

    Optional pass or fail records are ignored for completeness and verdict.
    A required pass cannot hide a missing required bearing allowable
    (docs/VALIDACE_A_PLAN.md S08).
    """

    if not isinstance(checks, tuple):
        raise InvalidAssessmentError(
            "INVALID_CHECKS",
            f"checks must be a tuple of AssessmentCheck, not {type(checks).__name__}.",
        )
    if not checks:
        raise InvalidAssessmentError(
            "EMPTY_ASSESSMENT",
            "checks must contain at least one AssessmentCheck.",
        )
    seen: set[str] = set()
    required: list[AssessmentCheck] = []
    for check in checks:
        if not isinstance(check, AssessmentCheck):
            raise InvalidAssessmentError(
                "INVALID_CHECKS",
                "every checks item must be an AssessmentCheck.",
            )
        if check.check_id in seen:
            raise InvalidAssessmentError(
                "DUPLICATE_CHECK_ID",
                f"check_id {check.check_id!r} is duplicated; identities must "
                "be unique.",
            )
        seen.add(check.check_id)
        if check.required:
            required.append(check)
    if not required:
        raise InvalidAssessmentError(
            "NO_REQUIRED_CHECKS",
            "at least one check must be marked required; optional records "
            "cannot complete an assessment.",
        )
    required_check_ids: list[str] = []
    incomplete_check_ids: list[str] = []
    failed_check_ids: list[str] = []
    passed_check_ids: list[str] = []
    not_applicable_check_ids: list[str] = []
    for check in required:
        required_check_ids.append(check.check_id)
        if check.applicability is AssessmentApplicability.NOT_APPLICABLE:
            not_applicable_check_ids.append(check.check_id)
            continue
        if _is_incomplete(check):
            incomplete_check_ids.append(check.check_id)
            continue
        if check.evaluation is AssessmentEvaluation.FAIL:
            failed_check_ids.append(check.check_id)
            continue
        passed_check_ids.append(check.check_id)
    if failed_check_ids:
        verdict = AssessmentVerdict.FAIL
    elif incomplete_check_ids:
        verdict = AssessmentVerdict.NOT_EVALUATED
    elif passed_check_ids:
        verdict = AssessmentVerdict.PASS
    else:
        verdict = AssessmentVerdict.NOT_APPLICABLE
    if incomplete_check_ids:
        completeness = AssessmentCompleteness.INCOMPLETE
    else:
        completeness = AssessmentCompleteness.COMPLETE
    return AssessmentSummary(
        completeness=completeness,
        verdict=verdict,
        required_check_ids=tuple(required_check_ids),
        incomplete_check_ids=tuple(incomplete_check_ids),
        failed_check_ids=tuple(failed_check_ids),
        passed_check_ids=tuple(passed_check_ids),
        not_applicable_check_ids=tuple(not_applicable_check_ids),
    )
