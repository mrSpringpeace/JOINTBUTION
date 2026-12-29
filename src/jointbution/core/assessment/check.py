"""Immutable state of one metal-assessment check. No strength arithmetic."""

from __future__ import annotations

from dataclasses import dataclass

from jointbution.core.assessment._validation import (
    require_bool,
    require_enum,
    require_nonblank,
    require_unique_strings,
)
from jointbution.core.assessment.enums import (
    AssessmentApplicability,
    AssessmentCheckKind,
    AssessmentEvaluation,
)
from jointbution.core.assessment.source import AssessmentSource
from jointbution.core.errors import InvalidAssessmentError


def _require_sources(value: object) -> tuple[AssessmentSource, ...]:
    if not isinstance(value, tuple):
        raise InvalidAssessmentError(
            "INVALID_SOURCES",
            f"sources must be a tuple of AssessmentSource, not {type(value).__name__}.",
        )
    seen: set[str] = set()
    items: list[AssessmentSource] = []
    for item in value:
        if not isinstance(item, AssessmentSource):
            raise InvalidAssessmentError(
                "INVALID_SOURCES",
                "each sources item must be an AssessmentSource.",
            )
        if item.source_id in seen:
            raise InvalidAssessmentError(
                "DUPLICATE_SOURCE_ID",
                f"source_id {item.source_id!r} is duplicated; citations must "
                "be unique.",
            )
        seen.add(item.source_id)
        items.append(item)
    return tuple(items)


def _require_method_identity(
    method_id: object,
    method_revision: object,
) -> tuple[str | None, str | None]:
    if method_id is None and method_revision is None:
        return None, None
    if method_id is None or method_revision is None:
        raise InvalidAssessmentError(
            "INCOMPLETE_METHOD_IDENTITY",
            "method_id and method_revision must both be present or both absent.",
        )
    return (
        require_nonblank(method_id, field="method_id", code="INVALID_METHOD_ID"),
        require_nonblank(
            method_revision,
            field="method_revision",
            code="INVALID_METHOD_REVISION",
        ),
    )


def _validate_state(
    applicability: AssessmentApplicability,
    evaluation: AssessmentEvaluation,
    method_id: str | None,
    sources: tuple[AssessmentSource, ...],
    missing_inputs: tuple[str, ...],
) -> None:
    evaluated = evaluation in {AssessmentEvaluation.PASS, AssessmentEvaluation.FAIL}
    if evaluated:
        if applicability is not AssessmentApplicability.APPLICABLE:
            raise InvalidAssessmentError(
                "EVALUATION_REQUIRES_APPLICABLE",
                "pass and fail are legal only for an applicable check.",
            )
        if method_id is None:
            raise InvalidAssessmentError(
                "EVALUATION_REQUIRES_METHOD",
                "an evaluated check requires method_id and method_revision.",
            )
        if not sources:
            raise InvalidAssessmentError(
                "EVALUATION_REQUIRES_SOURCE",
                "an evaluated check requires at least one AssessmentSource.",
            )
        if missing_inputs:
            raise InvalidAssessmentError(
                "EVALUATION_FORBIDS_MISSING_INPUTS",
                "an evaluated check must not still name missing inputs.",
            )
        return
    if method_id is not None:
        raise InvalidAssessmentError(
            "UNEVALUATED_FORBIDS_METHOD",
            "a not_evaluated check must not carry method identity.",
        )
    if applicability is AssessmentApplicability.UNDETERMINED:
        if not missing_inputs:
            raise InvalidAssessmentError(
                "UNDETERMINED_REQUIRES_MISSING_INPUT",
                "undetermined applicability requires at least one named "
                "missing input.",
            )
        return
    if applicability is AssessmentApplicability.NOT_APPLICABLE:
        if missing_inputs:
            raise InvalidAssessmentError(
                "NOT_APPLICABLE_FORBIDS_MISSING_INPUTS",
                "explicit not_applicable must not carry missing inputs.",
            )
        return
    if applicability is AssessmentApplicability.OUT_OF_SCOPE:
        return
    if not missing_inputs:
        raise InvalidAssessmentError(
            "APPLICABLE_NOT_EVALUATED_REQUIRES_MISSING_INPUT",
            "applicable not_evaluated silence is invalid; name the missing "
            "allowable, geometry, method or other blocker.",
        )


@dataclass(frozen=True, slots=True)
class AssessmentCheck:
    """One required or optional check. Citations do not create a pass."""

    check_id: str
    kind: AssessmentCheckKind
    subject_id: str
    required: bool
    applicability: AssessmentApplicability
    applicability_basis: str
    evaluation: AssessmentEvaluation
    method_id: str | None = None
    method_revision: str | None = None
    sources: tuple[AssessmentSource, ...] = ()
    missing_inputs: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "check_id",
            require_nonblank(self.check_id, field="check_id", code="INVALID_CHECK_ID"),
        )
        require_enum(
            self.kind,
            AssessmentCheckKind,
            field="kind",
            code="INVALID_KIND",
        )
        object.__setattr__(
            self,
            "subject_id",
            require_nonblank(self.subject_id, field="subject_id", code="INVALID_SUBJECT_ID"),
        )
        object.__setattr__(
            self,
            "required",
            require_bool(self.required, field="required"),
        )
        applicability = require_enum(
            self.applicability,
            AssessmentApplicability,
            field="applicability",
            code="INVALID_APPLICABILITY",
        )
        object.__setattr__(
            self,
            "applicability_basis",
            require_nonblank(
                self.applicability_basis,
                field="applicability_basis",
                code="INVALID_APPLICABILITY_BASIS",
            ),
        )
        evaluation = require_enum(
            self.evaluation,
            AssessmentEvaluation,
            field="evaluation",
            code="INVALID_EVALUATION",
        )
        method_id, method_revision = _require_method_identity(
            self.method_id,
            self.method_revision,
        )
        object.__setattr__(self, "method_id", method_id)
        object.__setattr__(self, "method_revision", method_revision)
        sources = _require_sources(self.sources)
        object.__setattr__(self, "sources", sources)
        missing_inputs = require_unique_strings(
            self.missing_inputs,
            field="missing_inputs",
            type_code="INVALID_MISSING_INPUTS",
            duplicate_code="DUPLICATE_MISSING_INPUT",
        )
        object.__setattr__(self, "missing_inputs", missing_inputs)
        object.__setattr__(
            self,
            "warnings",
            require_unique_strings(
                self.warnings,
                field="warnings",
                type_code="INVALID_WARNINGS",
                duplicate_code="DUPLICATE_WARNING",
            ),
        )
        _validate_state(
            applicability,
            evaluation,
            method_id,
            sources,
            missing_inputs,
        )
