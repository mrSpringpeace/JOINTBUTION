"""Run the check set the project selected. One summary over that set.

``public_nasa_mil`` is NASA-STD-5020B fastener shear plus member bearing of
every stack layer at every fastener. The set also requires edge shear-out of
every fastener and layer, then net-section tension of every layer. Owner
decision of 2026-10-27.

The summary is ``summarize_assessment`` of the required checks in report
order: the set's own checks, then shear-out by fastener and layer, then
net section by layer, then fastener tension and shear-tension interaction.
The last two run only when the project states an axial load or a preload;
their absence means tension was not assessed, never that it is zero. With a
preload and no axial load the tension is missing data. A fastener with a
preload block adds the five checks of ``preloaded_joint``.

Each strength function still runs on its own. This module only chooses
which family the project asked for and always appends the two shared
checks. Unknown fastener load sets are ``FASTENER_LOAD_MISMATCH``, raised
by the selected functions.
"""

from __future__ import annotations

from dataclasses import dataclass

from jointbution.core.assessment._validation import require_enum, require_tuple_of
from jointbution.core.assessment.edge_shear_out import (
    EdgeShearOutResult,
    assess_edge_shear_out,
)
from jointbution.core.assessment.enums import AssessmentCheckSet
from jointbution.core.assessment.fastener_interaction import (
    FastenerInteractionResult,
    assess_fastener_interaction,
)
from jointbution.core.assessment.fastener_shear import (
    FastenerShearLoad,
    FastenerShearResult,
    assess_fastener_shear,
)
from jointbution.core.assessment.fastener_tension import (
    FastenerTensionResult,
    assess_fastener_tension,
)
from jointbution.core.assessment.member_bearing import (
    MemberBearingResult,
    assess_member_bearing,
)
from jointbution.core.assessment.net_section import NetSectionResult, assess_net_section
from jointbution.core.assessment.preloaded_joint import (
    PreloadedBoltResult,
    assess_preloaded_bolts,
)
from jointbution.core.assessment.settings import AssessmentSettings
from jointbution.core.assessment.snapshot import EmbeddedAllowableSnapshot
from jointbution.core.assessment.summary import AssessmentSummary, summarize_assessment
from jointbution.core.assessment.topology import MetalJointAssessmentInput
from jointbution.core.errors import InvalidAssessmentError
from jointbution.core.loads.axial import MISSING_AXIAL_LOAD, FastenerAxialLoad

JointCheckResult = (
    FastenerShearResult
    | MemberBearingResult
    | EdgeShearOutResult
    | NetSectionResult
    | FastenerTensionResult
    | FastenerInteractionResult
    | PreloadedBoltResult
)


@dataclass(frozen=True, slots=True)
class JointAssessment:
    """The selected check set, its typed results, and one required-check summary."""

    check_set: AssessmentCheckSet
    fastener_shear: tuple[FastenerShearResult, ...]
    member_bearing: tuple[MemberBearingResult, ...]
    edge_shear_out: tuple[EdgeShearOutResult, ...]
    net_section: tuple[NetSectionResult, ...]
    summary: AssessmentSummary
    fastener_tension: tuple[FastenerTensionResult, ...] = ()
    fastener_interaction: tuple[FastenerInteractionResult, ...] = ()
    preloaded_bolts: tuple[PreloadedBoltResult, ...] = ()

    def __post_init__(self) -> None:
        require_enum(
            self.check_set,
            AssessmentCheckSet,
            field="check_set",
            code="INVALID_CHECK_SET",
        )
        object.__setattr__(
            self,
            "fastener_shear",
            require_tuple_of(
                self.fastener_shear,
                FastenerShearResult,
                field="fastener_shear",
                type_code="INVALID_FASTENER_SHEAR_RESULTS",
            ),
        )
        object.__setattr__(
            self,
            "member_bearing",
            require_tuple_of(
                self.member_bearing,
                MemberBearingResult,
                field="member_bearing",
                type_code="INVALID_MEMBER_BEARING_RESULTS",
            ),
        )
        object.__setattr__(
            self,
            "edge_shear_out",
            require_tuple_of(
                self.edge_shear_out,
                EdgeShearOutResult,
                field="edge_shear_out",
                type_code="INVALID_EDGE_SHEAR_OUT_RESULTS",
            ),
        )
        object.__setattr__(
            self,
            "net_section",
            require_tuple_of(
                self.net_section,
                NetSectionResult,
                field="net_section",
                type_code="INVALID_NET_SECTION_RESULTS",
            ),
        )
        object.__setattr__(
            self,
            "fastener_tension",
            require_tuple_of(
                self.fastener_tension,
                FastenerTensionResult,
                field="fastener_tension",
                type_code="INVALID_FASTENER_TENSION_RESULTS",
            ),
        )
        object.__setattr__(
            self,
            "fastener_interaction",
            require_tuple_of(
                self.fastener_interaction,
                FastenerInteractionResult,
                field="fastener_interaction",
                type_code="INVALID_FASTENER_INTERACTION_RESULTS",
            ),
        )
        object.__setattr__(
            self,
            "preloaded_bolts",
            require_tuple_of(
                self.preloaded_bolts,
                PreloadedBoltResult,
                field="preloaded_bolts",
                type_code="INVALID_PRELOADED_BOLT_RESULTS",
            ),
        )
        if tuple(item.fastener_id for item in self.fastener_tension) != tuple(
            item.fastener_id for item in self.fastener_interaction
        ):
            raise InvalidAssessmentError(
                "INCONSISTENT_JOINT_ASSESSMENT",
                "tension and interaction must cover the same fasteners.",
            )
        if not isinstance(self.summary, AssessmentSummary):
            raise InvalidAssessmentError(
                "INVALID_SUMMARY",
                "summary must be an AssessmentSummary.",
            )
        if not self.edge_shear_out or not self.net_section:
            raise InvalidAssessmentError(
                "INCONSISTENT_JOINT_ASSESSMENT",
                "every check set reports edge shear-out and net-section tension.",
            )
        if not self.fastener_shear or not self.member_bearing:
            raise InvalidAssessmentError(
                "INCONSISTENT_JOINT_ASSESSMENT",
                "the public check set reports fastener shear and member bearing.",
            )
        checks = tuple(item.check for item in self.ordered_results())
        if self.summary != summarize_assessment(checks):
            raise InvalidAssessmentError(
                "INCONSISTENT_JOINT_ASSESSMENT",
                "summary must be summarize_assessment of the selected checks.",
            )

    def ordered_results(self) -> tuple[JointCheckResult, ...]:
        """Every result in report order. All views and reports use this order."""

        return (
            *self.fastener_shear,
            *self.member_bearing,
            *self.edge_shear_out,
            *self.net_section,
            *self.fastener_tension,
            *self.fastener_interaction,
            *self.preloaded_bolts,
        )

    @property
    def tension_assessed(self) -> bool:
        return bool(self.fastener_tension)


def _require_assessment(value: object) -> MetalJointAssessmentInput:
    if not isinstance(value, MetalJointAssessmentInput):
        raise InvalidAssessmentError(
            "INVALID_ASSESSMENT_INPUT",
            "assessment must be a MetalJointAssessmentInput.",
        )
    return value


def _require_settings(value: object) -> AssessmentSettings:
    if not isinstance(value, AssessmentSettings):
        raise InvalidAssessmentError(
            "INVALID_ASSESSMENT_SETTINGS",
            "settings must be an AssessmentSettings.",
        )
    return value


def _require_snapshots(value: object) -> tuple[EmbeddedAllowableSnapshot, ...]:
    if not isinstance(value, tuple) or any(
        not isinstance(item, EmbeddedAllowableSnapshot) for item in value
    ):
        raise InvalidAssessmentError(
            "INVALID_SNAPSHOTS",
            "snapshots must be a tuple of EmbeddedAllowableSnapshot.",
        )
    return value


def _states_preload(assessment: MetalJointAssessmentInput) -> bool:
    """A preload loads the bolt by itself and may use up its capacity."""

    return any(
        item.preload is not None
        or (item.preload_max is not None and item.preload_max.value > 0.0)
        for item in assessment.fasteners
    )


def assess_joint(
    assessment: MetalJointAssessmentInput,
    settings: AssessmentSettings,
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
    loads: tuple[FastenerShearLoad, ...],
    axial_loads: tuple[FastenerAxialLoad, ...] | None = None,
) -> JointAssessment:
    """Evaluate the check set named by ``settings``.

    ``axial_loads`` is ``None`` when the project states no axial load at all.
    """

    checked_assessment = _require_assessment(assessment)
    checked_settings = _require_settings(settings)
    checked_snapshots = _require_snapshots(snapshots)
    inputs = (checked_assessment, checked_settings, checked_snapshots, loads)
    if checked_settings.check_set is not AssessmentCheckSet.PUBLIC_NASA_MIL:
        raise InvalidAssessmentError(
            "INVALID_CHECK_SET",
            "check_set must be public_nasa_mil.",
        )
    shear = assess_fastener_shear(*inputs).results
    bearing = assess_member_bearing(*inputs)
    shear_out = assess_edge_shear_out(*inputs)
    net_section = assess_net_section(*inputs)
    tension: tuple[FastenerTensionResult, ...] = ()
    interaction: tuple[FastenerInteractionResult, ...] = ()
    preloaded: tuple[PreloadedBoltResult, ...] = ()
    if axial_loads is None and _states_preload(checked_assessment):
        axial_loads = tuple(
            FastenerAxialLoad(item.fastener_id, None, missing=(MISSING_AXIAL_LOAD,))
            for item in checked_assessment.fasteners
        )
    if axial_loads is not None:
        tension = assess_fastener_tension(
            checked_assessment, checked_settings, checked_snapshots, axial_loads
        )
        interaction = assess_fastener_interaction(checked_assessment, shear, tension)
        preloaded = assess_preloaded_bolts(
            checked_assessment, checked_settings, checked_snapshots, loads, axial_loads
        )
    results: tuple[JointCheckResult, ...] = (
        *shear,
        *bearing,
        *shear_out,
        *net_section,
        *tension,
        *interaction,
        *preloaded,
    )
    return JointAssessment(
        check_set=checked_settings.check_set,
        fastener_shear=shear,
        member_bearing=bearing,
        edge_shear_out=shear_out,
        net_section=net_section,
        summary=summarize_assessment(tuple(item.check for item in results)),
        fastener_tension=tension,
        fastener_interaction=interaction,
        preloaded_bolts=preloaded,
    )


def result_reserve_factor(result: JointCheckResult) -> float | None:
    """The one governing reserve factor a result publishes. Nothing is computed."""

    if isinstance(result, FastenerShearResult):
        return result.governing_reserve_factor
    return result.reserve_factor
