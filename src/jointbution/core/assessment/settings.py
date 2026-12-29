"""Project policy for later allowable matching. This module stores the policy only."""

from __future__ import annotations

from dataclasses import dataclass

from jointbution.core.assessment.enums import (
    AllowableBasisMode,
    AssessmentCheckSet,
    ShearOutLengthRule,
    StatisticalBasis,
)
from jointbution.core.errors import InvalidAssessmentError


@dataclass(frozen=True, slots=True)
class AssessmentSettings:
    """Which statistical basis a later matcher may use.

    SINGLE_VALUE means the later matcher ignores the claim's statistical
    basis, and an A and a B value for the same qualifiers is an ambiguity,
    never an automatic choice. STATISTICAL_BASIS means only claims with
    exactly the required basis match, and a claim without basis never
    matches. This record stores the policy only; it does not match claims.
    """

    allowable_basis_mode: AllowableBasisMode
    required_statistical_basis: StatisticalBasis | None
    check_set: AssessmentCheckSet
    shear_out_length_rule: ShearOutLengthRule = ShearOutLengthRule.EDGE_MINUS_RADIUS

    def __post_init__(self) -> None:
        if not isinstance(self.allowable_basis_mode, AllowableBasisMode):
            raise InvalidAssessmentError(
                "INVALID_ALLOWABLE_BASIS_MODE",
                "allowable_basis_mode must be an AllowableBasisMode member.",
            )
        if self.required_statistical_basis is not None and not isinstance(
            self.required_statistical_basis, StatisticalBasis
        ):
            raise InvalidAssessmentError(
                "INVALID_REQUIRED_STATISTICAL_BASIS",
                "required_statistical_basis must be None or a StatisticalBasis member.",
            )
        if self.allowable_basis_mode is AllowableBasisMode.SINGLE_VALUE:
            if self.required_statistical_basis is not None:
                raise InvalidAssessmentError(
                    "UNEXPECTED_REQUIRED_STATISTICAL_BASIS",
                    "single_value mode has no required statistical basis.",
                )
        elif self.required_statistical_basis is None:
            raise InvalidAssessmentError(
                "MISSING_REQUIRED_STATISTICAL_BASIS",
                "statistical_basis mode requires an explicit StatisticalBasis.",
            )
        # After the basis checks so a bad mode or basis keeps its existing code.
        if not isinstance(self.check_set, AssessmentCheckSet):
            raise InvalidAssessmentError(
                "INVALID_CHECK_SET",
                "check_set must be an AssessmentCheckSet member.",
            )
        # After the check-set so a bad set keeps INVALID_CHECK_SET.
        if not isinstance(self.shear_out_length_rule, ShearOutLengthRule):
            raise InvalidAssessmentError(
                "INVALID_SHEAR_OUT_LENGTH_RULE",
                "shear_out_length_rule must be a ShearOutLengthRule member.",
            )


# Owner product default (2026-10-26): one material value, A/B switched on
# explicitly, and the public NASA/MIL check set. That set keeps today's
# fastener-shear behaviour and adds member bearing. The serializer always
# writes this value; it is not omitted. Owner decision 2026-10-27: the
# default shear-out length is a_l = e - D/2.
DEFAULT_ASSESSMENT_SETTINGS = AssessmentSettings(
    AllowableBasisMode.SINGLE_VALUE,
    None,
    AssessmentCheckSet.PUBLIC_NASA_MIL,
    ShearOutLengthRule.EDGE_MINUS_RADIUS,
)
