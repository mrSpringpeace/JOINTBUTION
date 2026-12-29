"""Fail-closed selection of one sourced allowable claim.

Owner decision of 2026-10-26: a field the subject needs and the claim leaves
None never matches; two fitting claims stay ambiguous; missing design
temperature is not room temperature; symmetric double shear requires
identical outer qualifiers and exactly equal thickness. No public standard
equation is applied. This is not a strength method: the allowable value is
not read to choose a claim, no reserve factor is computed, and nothing is
returned to elastic force distribution.

A numerical tolerance is outside this contract. It would be an unsourced
engineering decision.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from jointbution.core.assessment._validation import (
    require_enum,
    require_nonblank,
    require_tuple_of,
)
from jointbution.core.assessment.allowable import AllowableDefinition, QuantityRange
from jointbution.core.assessment.enums import (
    AllowableBasisMode,
    AllowableMatchStatus,
    AllowableProperty,
    AllowableRejectionReason,
    AllowableSubjectKind,
    JointConfiguration,
    JointConfigurationGap,
    StatisticalBasis,
)
from jointbution.core.assessment.settings import AssessmentSettings
from jointbution.core.assessment.snapshot import EmbeddedAllowableSnapshot
from jointbution.core.assessment.topology import (
    FastenerAssessmentDefinition,
    MemberDefinition,
    MetalJointAssessmentInput,
    StackLayerDefinition,
)
from jointbution.core.enums import FastenerKind, MaterialFamily
from jointbution.core.errors import InvalidAssessmentError
from jointbution.core.quantities import Quantity

_MATERIAL_STRESS_PROPERTIES = frozenset(
    {
        AllowableProperty.FTY,
        AllowableProperty.FTU,
        AllowableProperty.FCY,
        AllowableProperty.FSU,
        AllowableProperty.FBRY,
        AllowableProperty.FBRU,
    }
)
_FASTENER_ONLY_PROPERTIES = frozenset(
    {
        AllowableProperty.SYSTEM_CAPACITY,
        AllowableProperty.TENSION_CAPACITY,
    }
)


class _FieldRule(Enum):
    """How one applicability field is read for this subject and property.

    NEEDED: None is unspecified and a stated value must fit.
    OPTIONAL: None is accepted and a stated value must fit.
    NOT_APPLICABLE: a stated value does not belong on this subject.
    METHOD_SELECTED: a later method reads the field; this matcher skips it.
    """

    NEEDED = "needed"
    OPTIONAL = "optional"
    NOT_APPLICABLE = "not_applicable"
    METHOD_SELECTED = "method_selected"


@dataclass(frozen=True, slots=True)
class AllowableReference:
    """Identity of one claim inside one embedded snapshot."""

    snapshot_id: str
    allowable_id: str

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "snapshot_id",
            require_nonblank(
                self.snapshot_id,
                field="snapshot_id",
                code="INVALID_SNAPSHOT_ID",
            ),
        )
        object.__setattr__(
            self,
            "allowable_id",
            require_nonblank(
                self.allowable_id,
                field="allowable_id",
                code="INVALID_ALLOWABLE_ID",
            ),
        )


def _require_rejection_reasons(
    value: object,
) -> tuple[AllowableRejectionReason, ...]:
    if not isinstance(value, tuple):
        raise InvalidAssessmentError(
            "INVALID_REJECTION_REASONS",
            "reasons must be a tuple of AllowableRejectionReason, not "
            f"{type(value).__name__}.",
        )
    if not value:
        raise InvalidAssessmentError(
            "EMPTY_REJECTION_REASONS",
            "reasons must contain at least one AllowableRejectionReason.",
        )
    reasons: list[AllowableRejectionReason] = []
    for item in value:
        if not isinstance(item, AllowableRejectionReason):
            raise InvalidAssessmentError(
                "INVALID_REJECTION_REASONS",
                "each reasons item must be an AllowableRejectionReason member.",
            )
        reasons.append(item)
    if len(set(reasons)) != len(reasons):
        raise InvalidAssessmentError(
            "DUPLICATE_REJECTION_REASON",
            "reasons must be unique; the same gap is recorded once.",
        )
    declaration_order = tuple(AllowableRejectionReason)
    indexes = [declaration_order.index(item) for item in reasons]
    if indexes != sorted(indexes):
        raise InvalidAssessmentError(
            "REJECTION_REASONS_OUT_OF_ORDER",
            "reasons must follow AllowableRejectionReason declaration order.",
        )
    return tuple(reasons)


@dataclass(frozen=True, slots=True)
class AllowableCandidateRejection:
    """Every failing rule for one candidate. The tuple is the audit trail."""

    reference: AllowableReference
    reasons: tuple[AllowableRejectionReason, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.reference, AllowableReference):
            raise InvalidAssessmentError(
                "INVALID_ALLOWABLE_REFERENCE",
                "reference must be an AllowableReference.",
            )
        object.__setattr__(self, "reasons", _require_rejection_reasons(self.reasons))


@dataclass(frozen=True, slots=True)
class AllowableMatchRequest:
    """One subject and one property. The matcher does not infer either."""

    subject_kind: AllowableSubjectKind
    subject_id: str
    property: AllowableProperty

    def __post_init__(self) -> None:
        require_enum(
            self.subject_kind,
            AllowableSubjectKind,
            field="subject_kind",
            code="INVALID_SUBJECT_KIND",
        )
        object.__setattr__(
            self,
            "subject_id",
            require_nonblank(
                self.subject_id,
                field="subject_id",
                code="INVALID_SUBJECT_ID",
            ),
        )
        require_enum(
            self.property,
            AllowableProperty,
            field="property",
            code="INVALID_PROPERTY",
        )


@dataclass(frozen=True, slots=True)
class JointConfigurationDerivation:
    """Supported configuration, or the single reason it cannot be derived."""

    configuration: JointConfiguration | None
    gap: JointConfigurationGap | None

    def __post_init__(self) -> None:
        if self.configuration is not None and not isinstance(
            self.configuration, JointConfiguration
        ):
            raise InvalidAssessmentError(
                "INVALID_JOINT_CONFIGURATION",
                "configuration must be None or a JointConfiguration member.",
            )
        if self.gap is not None and not isinstance(self.gap, JointConfigurationGap):
            raise InvalidAssessmentError(
                "INVALID_JOINT_CONFIGURATION_GAP",
                "gap must be None or a JointConfigurationGap member.",
            )
        if (self.configuration is None) == (self.gap is None):
            raise InvalidAssessmentError(
                "INCONSISTENT_CONFIGURATION_DERIVATION",
                "exactly one of configuration and gap must be None.",
            )


def _matched_count_fits(status: AllowableMatchStatus, count: int) -> bool:
    if status is AllowableMatchStatus.MATCHED:
        return count == 1
    if status is AllowableMatchStatus.AMBIGUOUS:
        return count >= 2
    return count == 0


@dataclass(frozen=True, slots=True)
class AllowableMatch:
    """Standalone match result. It is not an assessment check or a verdict."""

    request: AllowableMatchRequest
    status: AllowableMatchStatus
    matched: tuple[AllowableReference, ...]
    rejections: tuple[AllowableCandidateRejection, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.request, AllowableMatchRequest):
            raise InvalidAssessmentError(
                "INVALID_MATCH_REQUEST",
                "request must be an AllowableMatchRequest.",
            )
        require_enum(
            self.status,
            AllowableMatchStatus,
            field="status",
            code="INVALID_MATCH_STATUS",
        )
        matched = require_tuple_of(
            self.matched,
            AllowableReference,
            field="matched",
            type_code="INVALID_MATCHED_REFERENCES",
        )
        rejections = require_tuple_of(
            self.rejections,
            AllowableCandidateRejection,
            field="rejections",
            type_code="INVALID_REJECTIONS",
        )
        object.__setattr__(self, "matched", matched)
        object.__setattr__(self, "rejections", rejections)
        if not _matched_count_fits(self.status, len(matched)):
            raise InvalidAssessmentError(
                "INCONSISTENT_MATCH_STATUS",
                f"status {self.status.value} does not agree with "
                f"{len(matched)} matched reference(s).",
            )


def _require_assessment(value: object) -> MetalJointAssessmentInput:
    if not isinstance(value, MetalJointAssessmentInput):
        raise InvalidAssessmentError(
            "INVALID_ASSESSMENT_INPUT",
            "assessment must be a MetalJointAssessmentInput.",
        )
    return value


def _member_by_id(
    assessment: MetalJointAssessmentInput,
    member_id: str,
) -> MemberDefinition:
    for member in assessment.members:
        if member.member_id == member_id:
            return member
    raise InvalidAssessmentError(
        "UNKNOWN_LAYER_MEMBER",
        f"stack layer references undeclared member {member_id!r}.",
    )


def _qualifier_key(
    member: MemberDefinition,
) -> tuple[MaterialFamily, str, str, str, str]:
    return (
        member.material_family,
        member.material_designation,
        member.product_form,
        member.condition,
        member.direction,
    )


def derive_joint_configuration(
    assessment: MetalJointAssessmentInput,
) -> JointConfigurationDerivation:
    """Derive single shear or symmetric double shear, or name the gap.

    Two layers are single shear. Three layers are symmetric double shear
    only when the outer layers have the same material qualifiers, exactly
    equal thickness in millimetres, and the middle layer belongs to neither
    outer member. Outer layers may be one fork member or two members.
    Four or more layers are unsupported. The record carries one gap: an
    outer mismatch is reported before a shared middle member.
    """

    checked = _require_assessment(assessment)
    layers = checked.stack_layers
    if len(layers) == 2:
        return JointConfigurationDerivation(JointConfiguration.SINGLE_SHEAR, None)
    if len(layers) != 3:
        return JointConfigurationDerivation(
            None,
            JointConfigurationGap.UNSUPPORTED_LAYER_COUNT,
        )
    outer_members = (
        _member_by_id(checked, layers[0].member_id),
        _member_by_id(checked, layers[2].member_id),
    )
    middle = _member_by_id(checked, layers[1].member_id)
    outer_thickness_mm = (
        layers[0].thickness.convert_to("mm").value,
        layers[2].thickness.convert_to("mm").value,
    )
    # Exact equality is the owner rule; a tolerance would be an unsourced engineering decision.
    outers_differ = _qualifier_key(outer_members[0]) != _qualifier_key(outer_members[1])
    if outers_differ or outer_thickness_mm[0] != outer_thickness_mm[1]:
        return JointConfigurationDerivation(
            None,
            JointConfigurationGap.ASYMMETRIC_OUTER_LAYERS,
        )
    if middle.member_id == outer_members[0].member_id or (
        middle.member_id == outer_members[1].member_id
    ):
        return JointConfigurationDerivation(
            None,
            JointConfigurationGap.MIDDLE_LAYER_SHARES_OUTER_MEMBER,
        )
    return JointConfigurationDerivation(
        JointConfiguration.SYMMETRIC_DOUBLE_SHEAR,
        None,
    )


def _require_layer(
    assessment: MetalJointAssessmentInput,
    layer_id: str,
) -> StackLayerDefinition:
    for layer in assessment.stack_layers:
        if layer.layer_id == layer_id:
            return layer
    raise InvalidAssessmentError(
        "UNKNOWN_MATCH_SUBJECT",
        f"stack layer {layer_id!r} is not in the assessment.",
    )


def _require_fastener(
    assessment: MetalJointAssessmentInput,
    fastener_id: str,
) -> FastenerAssessmentDefinition:
    for fastener in assessment.fasteners:
        if fastener.fastener_id == fastener_id:
            return fastener
    raise InvalidAssessmentError(
        "UNKNOWN_MATCH_SUBJECT",
        f"fastener {fastener_id!r} is not in the assessment.",
    )


def _range_contains(window: QuantityRange, subject: Quantity, target_unit: str) -> bool:
    """Inclusive bounds after conversion to ``target_unit``. No tolerance.

    Stored Quantity objects are not rewritten. Exact comparison is the
    owner rule; a tolerance would be an unsourced engineering decision.
    """

    lower = window.minimum.convert_to(target_unit).value
    upper = window.maximum.convert_to(target_unit).value
    value = subject.convert_to(target_unit).value
    return lower <= value <= upper


def _apply_identity(
    found: set[AllowableRejectionReason],
    rule: _FieldRule,
    claim_value: object,
    subject_value: object,
) -> None:
    # Strings use exact == and enumerations match as members. No case
    # folding, trimming or synonym table is applied.
    if rule is _FieldRule.NOT_APPLICABLE:
        if claim_value is not None:
            found.add(AllowableRejectionReason.QUALIFIER_NOT_APPLICABLE_TO_SUBJECT)
        return
    if claim_value is None:
        if rule is _FieldRule.NEEDED:
            found.add(AllowableRejectionReason.QUALIFIER_UNSPECIFIED)
        return
    if claim_value != subject_value:
        found.add(AllowableRejectionReason.QUALIFIER_MISMATCH)


def _apply_range(
    found: set[AllowableRejectionReason],
    rule: _FieldRule,
    claim_range: QuantityRange | None,
    *,
    out_of_range: AllowableRejectionReason,
    subjects: tuple[Quantity, ...],
    target_unit: str,
) -> None:
    if rule is _FieldRule.METHOD_SELECTED:
        return
    if rule is _FieldRule.NOT_APPLICABLE:
        if claim_range is not None:
            found.add(AllowableRejectionReason.QUALIFIER_NOT_APPLICABLE_TO_SUBJECT)
        return
    if claim_range is None:
        if rule is _FieldRule.NEEDED:
            found.add(AllowableRejectionReason.QUALIFIER_UNSPECIFIED)
        return
    if any(
        not _range_contains(claim_range, subject, target_unit) for subject in subjects
    ):
        found.add(out_of_range)


def _apply_temperature(
    found: set[AllowableRejectionReason],
    claim_range: QuantityRange | None,
    design_temperature: Quantity | None,
) -> None:
    """Temperature is needed. A missing window is not filled by the project.

    A stated window with no design temperature is a named incomplete state.
    It is not compared with an assumed room temperature.
    """

    if claim_range is None:
        found.add(AllowableRejectionReason.QUALIFIER_UNSPECIFIED)
        return
    if design_temperature is None:
        found.add(AllowableRejectionReason.MISSING_DESIGN_TEMPERATURE)
        return
    if not _range_contains(claim_range, design_temperature, "K"):
        found.add(AllowableRejectionReason.TEMPERATURE_OUT_OF_RANGE)


def _apply_joint_configuration(
    found: set[AllowableRejectionReason],
    rule: _FieldRule,
    claim_configuration: JointConfiguration | None,
    derivation: JointConfigurationDerivation,
) -> None:
    if rule is _FieldRule.OPTIONAL and claim_configuration is None:
        return
    if claim_configuration is None:
        found.add(AllowableRejectionReason.QUALIFIER_UNSPECIFIED)
        if derivation.configuration is None:
            found.add(AllowableRejectionReason.JOINT_CONFIGURATION_UNDETERMINED)
        return
    if derivation.configuration is None:
        found.add(AllowableRejectionReason.JOINT_CONFIGURATION_UNDETERMINED)
        return
    if claim_configuration is not derivation.configuration:
        found.add(AllowableRejectionReason.JOINT_CONFIGURATION_MISMATCH)


def _apply_statistical_basis(
    found: set[AllowableRejectionReason],
    settings: AssessmentSettings,
    claim_basis: StatisticalBasis | None,
) -> None:
    if settings.allowable_basis_mode is AllowableBasisMode.SINGLE_VALUE:
        return
    if claim_basis is not settings.required_statistical_basis:
        found.add(AllowableRejectionReason.STATISTICAL_BASIS_MISMATCH)


def _ordered_reasons(
    found: set[AllowableRejectionReason],
) -> tuple[AllowableRejectionReason, ...]:
    return tuple(reason for reason in AllowableRejectionReason if reason in found)


def _field_rules(
    subject_kind: AllowableSubjectKind,
    property_name: AllowableProperty,
) -> tuple[_FieldRule, _FieldRule, _FieldRule, _FieldRule, _FieldRule]:
    """Material, fastener kind, thickness, diameter, joint configuration.

    ``edge_distance_ratio`` on ``Fbru`` and ``Fbry`` is method-selected:
    the matcher neither requires nor compares it.
    """

    if property_name is AllowableProperty.SYSTEM_CAPACITY:
        return (
            _FieldRule.OPTIONAL,
            _FieldRule.NEEDED,
            _FieldRule.OPTIONAL,
            _FieldRule.NEEDED,
            _FieldRule.NEEDED,
        )
    if property_name is AllowableProperty.TENSION_CAPACITY:
        # A fastener rating in tension does not depend on the shear lap.
        return (
            _FieldRule.OPTIONAL,
            _FieldRule.NEEDED,
            _FieldRule.OPTIONAL,
            _FieldRule.NEEDED,
            _FieldRule.OPTIONAL,
        )
    if subject_kind is AllowableSubjectKind.MEMBER_LAYER:
        return (
            _FieldRule.NEEDED,
            _FieldRule.NOT_APPLICABLE,
            _FieldRule.NEEDED,
            _FieldRule.NOT_APPLICABLE,
            _FieldRule.OPTIONAL,
        )
    return (
        _FieldRule.NEEDED,
        _FieldRule.NEEDED,
        _FieldRule.NOT_APPLICABLE,
        _FieldRule.OPTIONAL,
        _FieldRule.OPTIONAL,
    )


def _rejection_reasons(
    allowable: AllowableDefinition,
    *,
    material_rule: _FieldRule,
    material_family: MaterialFamily,
    material_designation: str,
    product_form: str,
    condition: str,
    direction: str,
    fastener_kind_rule: _FieldRule,
    fastener_kind: FastenerKind | None,
    thickness_rule: _FieldRule,
    thicknesses: tuple[Quantity, ...],
    diameter_rule: _FieldRule,
    diameter: Quantity | None,
    design_temperature: Quantity | None,
    joint_rule: _FieldRule,
    derivation: JointConfigurationDerivation,
    settings: AssessmentSettings,
) -> tuple[AllowableRejectionReason, ...]:
    found: set[AllowableRejectionReason] = set()
    applicability = allowable.applicability
    identities = (
        (applicability.material_family, material_family),
        (applicability.material_designation, material_designation),
        (applicability.product_form, product_form),
        (applicability.condition, condition),
        (applicability.direction, direction),
    )
    for claim_value, subject_value in identities:
        _apply_identity(found, material_rule, claim_value, subject_value)
    _apply_identity(
        found,
        fastener_kind_rule,
        applicability.fastener_kind,
        fastener_kind,
    )
    _apply_range(
        found,
        thickness_rule,
        applicability.thickness_range,
        out_of_range=AllowableRejectionReason.THICKNESS_OUT_OF_RANGE,
        subjects=thicknesses,
        target_unit="mm",
    )
    diameter_subjects = () if diameter is None else (diameter,)
    _apply_range(
        found,
        diameter_rule,
        applicability.diameter_range,
        out_of_range=AllowableRejectionReason.DIAMETER_OUT_OF_RANGE,
        subjects=diameter_subjects,
        target_unit="mm",
    )
    _apply_temperature(found, applicability.temperature_range, design_temperature)
    _apply_joint_configuration(
        found,
        joint_rule,
        applicability.joint_configuration,
        derivation,
    )
    _apply_statistical_basis(found, settings, applicability.statistical_basis)
    return _ordered_reasons(found)


def _require_match_arguments(
    request: object,
    assessment: object,
    settings: object,
    snapshots: object,
) -> tuple[
    AllowableMatchRequest,
    MetalJointAssessmentInput,
    AssessmentSettings,
    tuple[EmbeddedAllowableSnapshot, ...],
]:
    if not isinstance(request, AllowableMatchRequest):
        raise InvalidAssessmentError(
            "INVALID_MATCH_REQUEST",
            "request must be an AllowableMatchRequest.",
        )
    checked_assessment = _require_assessment(assessment)
    if not isinstance(settings, AssessmentSettings):
        raise InvalidAssessmentError(
            "INVALID_ASSESSMENT_SETTINGS",
            "settings must be an AssessmentSettings.",
        )
    if not isinstance(snapshots, tuple) or any(
        not isinstance(item, EmbeddedAllowableSnapshot) for item in snapshots
    ):
        raise InvalidAssessmentError(
            "INVALID_SNAPSHOTS",
            "snapshots must be a tuple of EmbeddedAllowableSnapshot.",
        )
    return request, checked_assessment, settings, snapshots


def _status_for(
    fitting: tuple[AllowableReference, ...],
    rejections: tuple[AllowableCandidateRejection, ...],
) -> AllowableMatchStatus:
    if len(fitting) == 1:
        return AllowableMatchStatus.MATCHED
    if len(fitting) >= 2:
        return AllowableMatchStatus.AMBIGUOUS
    missing_temperature = AllowableRejectionReason.MISSING_DESIGN_TEMPERATURE
    if any(item.reasons == (missing_temperature,) for item in rejections):
        return AllowableMatchStatus.MISSING_PROJECT_INPUT
    return AllowableMatchStatus.NO_MATCH


def match_allowable(
    request: AllowableMatchRequest,
    assessment: MetalJointAssessmentInput,
    settings: AssessmentSettings,
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
) -> AllowableMatch:
    """Return every candidate of the requested property and whether one fits.

    Candidates keep snapshot order, then allowable order. Every rule is
    evaluated; failing reasons are not short-circuited. Claims of another
    property are omitted. The allowable magnitude is not a selection key.
    ``edge_distance_ratio`` on ``Fbru`` and ``Fbry`` is method-selected:
    the matcher neither requires nor compares it.
    """

    checked_request, checked_assessment, checked_settings, checked_snapshots = (
        _require_match_arguments(request, assessment, settings, snapshots)
    )
    if (
        checked_request.property in _FASTENER_ONLY_PROPERTIES
        and checked_request.subject_kind is AllowableSubjectKind.MEMBER_LAYER
    ):
        raise InvalidAssessmentError(
            "UNSUPPORTED_SUBJECT_PROPERTY",
            f"{checked_request.property.value} cannot be matched to a member layer.",
        )
    if (
        checked_request.property not in _FASTENER_ONLY_PROPERTIES
        and checked_request.property not in _MATERIAL_STRESS_PROPERTIES
    ):
        raise InvalidAssessmentError(
            "UNSUPPORTED_SUBJECT_PROPERTY",
            f"{checked_request.property.value} is not a matchable property.",
        )
    if checked_request.subject_kind is AllowableSubjectKind.MEMBER_LAYER:
        layer = _require_layer(checked_assessment, checked_request.subject_id)
        member = _member_by_id(checked_assessment, layer.member_id)
        material_family = member.material_family
        material_designation = member.material_designation
        product_form = member.product_form
        condition = member.condition
        direction = member.direction
        fastener_kind = None
        thicknesses: tuple[Quantity, ...] = (layer.thickness,)
        diameter = None
    else:
        fastener = _require_fastener(checked_assessment, checked_request.subject_id)
        material_family = fastener.material_family
        material_designation = fastener.material_designation
        product_form = fastener.product_form
        condition = fastener.condition
        direction = fastener.direction
        fastener_kind = fastener.kind
        thicknesses = tuple(item.thickness for item in checked_assessment.stack_layers)
        diameter = fastener.diameter
    (
        material_rule,
        fastener_kind_rule,
        thickness_rule,
        diameter_rule,
        joint_rule,
    ) = _field_rules(checked_request.subject_kind, checked_request.property)
    derivation = derive_joint_configuration(checked_assessment)
    fitting: list[AllowableReference] = []
    rejections: list[AllowableCandidateRejection] = []
    for snapshot in checked_snapshots:
        for allowable in snapshot.allowables:
            if allowable.property is not checked_request.property:
                continue
            reference = AllowableReference(snapshot.snapshot_id, allowable.allowable_id)
            reasons = _rejection_reasons(
                allowable,
                material_rule=material_rule,
                material_family=material_family,
                material_designation=material_designation,
                product_form=product_form,
                condition=condition,
                direction=direction,
                fastener_kind_rule=fastener_kind_rule,
                fastener_kind=fastener_kind,
                thickness_rule=thickness_rule,
                thicknesses=thicknesses,
                diameter_rule=diameter_rule,
                diameter=diameter,
                design_temperature=checked_assessment.design_temperature,
                joint_rule=joint_rule,
                derivation=derivation,
                settings=checked_settings,
            )
            if reasons:
                rejections.append(AllowableCandidateRejection(reference, reasons))
            else:
                fitting.append(reference)
    matched = tuple(fitting)
    rejected = tuple(rejections)
    return AllowableMatch(
        request=checked_request,
        status=_status_for(matched, rejected),
        matched=matched,
        rejections=rejected,
    )
