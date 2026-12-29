"""Ultimate edge shear-out at one fastener hole, one stack layer.

ECSS-E-HB-32-23A Rev.1 (6 February 2023) section 9.3.5 Eq. 9.3.26 and
Eq. 9.3.27. The shear stress on the two ligaments between the hole and the
nearest edge is the edge-directed force divided by ``2·a_l·t``. The check
compares that stress with the ultimate shear strength by the reserve factor
of the allowable load ``2·a_l·t·Fsu`` over the edge-directed force.

``a_l`` follows the project rule. ``edge_minus_radius`` is ``e - D/2``.
``forty_degree`` is ``e - (D/2)*cos(40 degrees)``, with the cosine of
``math.radians(40.0)``. Both are shorter than
the ``a_l`` of Figure 9-22, which the handbook measures from that axis.

Fasteners more than two hole diameters from the edge are not checked, as the
handbook says. Exactly two is checked. Figure 9-22 (printed page 147) marks ``d`` on the
hole. A hole is never smaller than its
fastener, so an unstated hole leaves the limit undetermined only when the
nominal ratio is already above 2.

``F_Q`` is the absolute component of the layer force along the outward
normal of the nearest edge. The absolute value is required because the two
sides of a joint are loaded in opposite directions: one member's fastener
load points out of its edge while the other points the opposite way in the
same global components. Without an authored normal, the whole layer force
is taken towards the edge and the check warns
``SHEAR_OUT_FULL_FORCE_ASSUMED``. An authored normal without force
components is incomplete.

Owner decision of 2026-10-27: ultimate shear-out only, in both check sets,
reserve factor only, no factor of safety. A missing Fsu claim falls back
to 0.6 times one matched Ftu, with ``FSU_ESTIMATED_FROM_FTU``. An ambiguous
Fsu claim does not fall back. Since 2026-12-29 the estimate can fail the
check but not pass it: the factor 0.6 has no source for the given alloy, so
a reserve factor of one or more is reported and the check stays incomplete
until Fsu is stated. The layer force uses the same equal split as
member bearing.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from jointbution.core.assessment._validation import (
    require_bool,
    require_nonblank,
    require_unique_strings,
)
from jointbution.core.assessment.allowable import AllowableDefinition
from jointbution.core.assessment.check import AssessmentCheck
from jointbution.core.assessment.enums import (
    AllowableMatchStatus,
    AllowableProperty,
    AllowableSubjectKind,
    AssessmentApplicability,
    AssessmentCheckKind,
    AssessmentEvaluation,
    JointConfiguration,
    ShearOutLengthRule,
)
from jointbution.core.assessment.fastener_shear import FastenerShearLoad
from jointbution.core.assessment.matching import (
    AllowableMatchRequest,
    AllowableReference,
    derive_joint_configuration,
    match_allowable,
)
from jointbution.core.assessment.member_bearing import layer_bearing_share
from jointbution.core.assessment.settings import AssessmentSettings
from jointbution.core.assessment.snapshot import EmbeddedAllowableSnapshot
from jointbution.core.assessment.source import AssessmentSource
from jointbution.core.assessment.topology import (
    FastenerAssessmentDefinition,
    FastenerEdgeDistance,
    MetalJointAssessmentInput,
    StackLayerDefinition,
)
from jointbution.core.enums import Provenance
from jointbution.core.errors import InvalidAssessmentError, InvalidQuantityError
from jointbution.core.quantities import Quantity

EDGE_SHEAR_OUT_METHOD_ID = "ecss_edge_shear_out"
EDGE_SHEAR_OUT_METHOD_REVISION = "3"

ECSS_EDGE_SHEAR_OUT_SOURCE = AssessmentSource(
    source_id="ECSS-E-HB-32-23A-9.3.5",
    title="ECSS-E-HB-32-23A Threaded fasteners handbook",
    revision="1",
    locator="section 9.3.5, Eq. 9.3.26 and Eq. 9.3.27 (6 February 2023)",
    public_url=(
        "https://ecss.nl/hbstms/ecss-e-hb-32-23a-rev-1-threaded-fasteners-"
        "handbook-6-february-2023/"
    ),
    scope=(
        "Ultimate shear-out of a member between a fastener hole and the "
        "nearest edge. The shear stress is the edge-directed force divided "
        "by two times the shear-out length times the thickness."
    ),
    limitations=(
        (
            "Ultimate shear-out only, in both check sets. No factor of "
            "safety is applied. The reserve factor is the only result "
            "(owner decision 2026-10-27)."
        ),
        (
            "The shear-out length follows the project rule: e minus D/2, "
            "or e minus (D/2) times cos of 40 degrees."
        ),
        (
            "Without an edge-normal angle the whole layer force is taken "
            "towards the edge and the check warns "
            "SHEAR_OUT_FULL_FORCE_ASSUMED. An angle without force components "
            "leaves the check incomplete."
        ),
        (
            "The edge component is an absolute value because the two sides "
            "of a joint are loaded in opposite directions."
        ),
        (
            "A fastener more than two hole diameters from the edge is not "
            "applicable. Exactly two diameters is checked."
        ),
        (
            "When no Fsu claim matches and exactly one Ftu claim does, Fsu "
            "is taken as 0.6 times that Ftu and the check warns "
            "FSU_ESTIMATED_FROM_FTU. The estimate can fail the check but "
            "never pass it. An ambiguous or temperature-blocked Fsu claim "
            "does not fall back."
        ),
    ),
)

_METHOD_TRACE = f"{EDGE_SHEAR_OUT_METHOD_ID} revision {EDGE_SHEAR_OUT_METHOD_REVISION}"
_NOT_APPLICABLE_RATIO = 2.0
# Absorbs the rounding of an inch entry of exactly two diameters.
_RATIO_REL_TOL = 1.0e-12
_PROJECTION_REL_TOL = 1.0e-14
_FULL_FORCE = "SHEAR_OUT_FULL_FORCE_ASSUMED"
_ESTIMATED_FSU = "FSU_ESTIMATED_FROM_FTU"
_NEEDS_SOURCED_FSU = "fsu:estimated_from_ftu"
_ZERO_SHEAR_LOAD = "ZERO_SHEAR_LOAD"
_NOT_APPLICABLE_BASIS = "edge_distance_ratio_above_2"


def _optional_length(value: object, *, field: str) -> Quantity | None:
    if value is None:
        return None
    if not isinstance(value, Quantity):
        raise InvalidAssessmentError(
            "INVALID_LENGTH",
            f"{field} must be a Quantity or None, not {type(value).__name__}.",
        )
    try:
        converted = value.convert_to("mm")
    except InvalidQuantityError as exc:
        raise InvalidAssessmentError(
            "INVALID_LENGTH_DIMENSION",
            f"{field} must be finite and convertible to mm.",
        ) from exc
    if converted.value <= 0.0:
        raise InvalidAssessmentError(
            "NON_POSITIVE_LENGTH",
            f"{field} must be strictly positive.",
        )
    return value


def _optional_force(value: object, *, field: str) -> Quantity | None:
    if value is None:
        return None
    if not isinstance(value, Quantity):
        raise InvalidAssessmentError(
            "INVALID_FORCE",
            f"{field} must be a Quantity or None, not {type(value).__name__}.",
        )
    try:
        converted = value.convert_to("N")
    except InvalidQuantityError as exc:
        raise InvalidAssessmentError(
            "INVALID_FORCE_DIMENSION",
            f"{field} must be finite and convertible to N.",
        ) from exc
    if converted.value < 0.0:
        raise InvalidAssessmentError(
            "NEGATIVE_FORCE",
            f"{field} must be greater than or equal to zero.",
        )
    return value


def _optional_stress(value: object, *, field: str) -> Quantity | None:
    if value is None:
        return None
    if not isinstance(value, Quantity):
        raise InvalidAssessmentError(
            "INVALID_STRESS",
            f"{field} must be a Quantity or None, not {type(value).__name__}.",
        )
    try:
        converted = value.convert_to("MPa")
    except InvalidQuantityError as exc:
        raise InvalidAssessmentError(
            "INVALID_STRESS_DIMENSION",
            f"{field} must be finite and convertible to MPa.",
        ) from exc
    if converted.value <= 0.0:
        raise InvalidAssessmentError(
            "NON_POSITIVE_STRESS",
            f"{field} must be strictly positive when it is known.",
        )
    return value


def _optional_angle(value: object) -> Quantity | None:
    if value is None:
        return None
    if not isinstance(value, Quantity):
        raise InvalidAssessmentError(
            "INVALID_EDGE_NORMAL_ANGLE",
            "edge_normal_angle must be a Quantity or None, not "
            f"{type(value).__name__}.",
        )
    try:
        value.convert_to("deg")
    except InvalidQuantityError as exc:
        raise InvalidAssessmentError(
            "INVALID_EDGE_NORMAL_ANGLE_DIMENSION",
            "edge_normal_angle must be finite and convertible to deg.",
        ) from exc
    return value


def _optional_ratio(value: object, *, field: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, float):
        raise InvalidAssessmentError(
            "INVALID_RATIO",
            f"{field} must be a float or None, not {type(value).__name__}.",
        )
    if not math.isfinite(value) or value < 0.0:
        raise InvalidAssessmentError(
            "INVALID_RATIO",
            f"{field} must be finite and greater than or equal to zero.",
        )
    return value


def _edge_ratio(edge_distance: Quantity | None, hole_diameter: Quantity | None) -> float | None:
    """Edge distance over hole diameter, or None when either is not stated."""

    if edge_distance is None or hole_diameter is None:
        return None
    return edge_distance.convert_to("mm").value / hole_diameter.convert_to("mm").value


def _is_far_from_edge(ratio: float) -> bool:
    """More than two diameters. Exactly two is near."""

    return ratio > _NOT_APPLICABLE_RATIO * (1.0 + _RATIO_REL_TOL)


def _limit_needs_hole(
    edge_distance: Quantity | None,
    diameter: Quantity,
    hole_diameter: Quantity | None,
) -> bool:
    """True when only the unstated hole can decide the two-diameter limit."""

    if edge_distance is None or hole_diameter is not None:
        return False
    nominal = edge_distance.convert_to("mm").value / diameter.convert_to("mm").value
    return _is_far_from_edge(nominal)


def _length_mm(edge_mm: float, diameter_mm: float, rule: ShearOutLengthRule) -> float:
    radius_mm = diameter_mm / 2.0
    if rule is ShearOutLengthRule.EDGE_MINUS_RADIUS:
        return edge_mm - radius_mm
    if rule is ShearOutLengthRule.FORTY_DEGREE:
        return edge_mm - radius_mm * math.cos(math.radians(40.0))
    raise InvalidAssessmentError(
        "INVALID_SHEAR_OUT_LENGTH_RULE",
        "length_rule must be a ShearOutLengthRule member.",
    )


def _warning_names(*, full_force: bool, estimated: bool, zero_demand: bool) -> tuple[str, ...]:
    names: list[str] = []
    if full_force:
        names.append(_FULL_FORCE)
    if estimated:
        names.append(_ESTIMATED_FSU)
    if zero_demand:
        names.append(_ZERO_SHEAR_LOAD)
    return tuple(names)


@dataclass(frozen=True, slots=True)
class EdgeShearOutResult:
    """One fastener and one stack layer. Unevaluated strength stays None.

    ``fsu_allowable_ids`` names the claim that supplied the stress: the
    matched Fsu claim, or the Ftu claim when Fsu was estimated from it.
    ``fsu_estimated`` is true only for that owner fallback.
    """

    fastener_id: str
    layer_id: str
    check: AssessmentCheck
    configuration: JointConfiguration | None
    edge_distance: Quantity | None
    edge_distance_ratio: float | None
    diameter: Quantity | None
    hole_diameter: Quantity | None
    thickness: Quantity | None
    length_rule: ShearOutLengthRule | None
    shear_out_length: Quantity | None
    layer_force: Quantity | None
    edge_force: Quantity | None
    edge_normal_angle: Quantity | None
    fsu: Quantity | None
    fsu_estimated: bool
    fsu_allowable_ids: tuple[str, ...]
    allowable_load: Quantity | None
    reserve_factor: float | None

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "fastener_id",
            require_nonblank(self.fastener_id, field="fastener_id", code="INVALID_FASTENER_ID"),
        )
        object.__setattr__(
            self,
            "layer_id",
            require_nonblank(self.layer_id, field="layer_id", code="INVALID_LAYER_ID"),
        )
        if not isinstance(self.check, AssessmentCheck):
            raise InvalidAssessmentError("INVALID_CHECK", "check must be an AssessmentCheck.")
        if self.configuration is not None and not isinstance(
            self.configuration, JointConfiguration
        ):
            raise InvalidAssessmentError(
                "INVALID_CONFIGURATION",
                "configuration must be None or a JointConfiguration member.",
            )
        object.__setattr__(
            self, "edge_distance", _optional_length(self.edge_distance, field="edge_distance")
        )
        object.__setattr__(
            self,
            "edge_distance_ratio",
            _optional_ratio(self.edge_distance_ratio, field="edge_distance_ratio"),
        )
        object.__setattr__(self, "diameter", _optional_length(self.diameter, field="diameter"))
        object.__setattr__(
            self, "hole_diameter", _optional_length(self.hole_diameter, field="hole_diameter")
        )
        object.__setattr__(self, "thickness", _optional_length(self.thickness, field="thickness"))
        if self.length_rule is not None and not isinstance(self.length_rule, ShearOutLengthRule):
            raise InvalidAssessmentError(
                "INVALID_SHEAR_OUT_LENGTH_RULE",
                "length_rule must be None or a ShearOutLengthRule member.",
            )
        object.__setattr__(
            self,
            "shear_out_length",
            _optional_length(self.shear_out_length, field="shear_out_length"),
        )
        object.__setattr__(
            self, "layer_force", _optional_force(self.layer_force, field="layer_force")
        )
        object.__setattr__(self, "edge_force", _optional_force(self.edge_force, field="edge_force"))
        object.__setattr__(self, "edge_normal_angle", _optional_angle(self.edge_normal_angle))
        object.__setattr__(self, "fsu", _optional_stress(self.fsu, field="fsu"))
        object.__setattr__(
            self, "fsu_estimated", require_bool(self.fsu_estimated, field="fsu_estimated")
        )
        object.__setattr__(
            self,
            "fsu_allowable_ids",
            require_unique_strings(
                self.fsu_allowable_ids,
                field="fsu_allowable_ids",
                type_code="INVALID_ALLOWABLE_IDS",
                duplicate_code="DUPLICATE_ALLOWABLE_ID",
            ),
        )
        object.__setattr__(
            self,
            "allowable_load",
            _optional_force(self.allowable_load, field="allowable_load"),
        )
        if self.allowable_load is not None and self.allowable_load.convert_to("N").value <= 0.0:
            raise InvalidAssessmentError(
                "NON_POSITIVE_FORCE",
                "allowable_load must be strictly positive when it is known.",
            )
        object.__setattr__(
            self,
            "reserve_factor",
            _optional_ratio(self.reserve_factor, field="reserve_factor"),
        )
        _require_consistent_shear_out(self)


def _require_consistent_shear_out(result: EdgeShearOutResult) -> None:
    check = result.check
    subject = f"{result.fastener_id}:{result.layer_id}"
    if check.check_id != f"edge_shear_out:{subject}" or check.subject_id != subject:
        raise InvalidAssessmentError(
            "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
            "check_id must be edge_shear_out:<fastener_id>:<layer_id>.",
        )
    if check.kind is not AssessmentCheckKind.EDGE_SHEAR_OUT or not check.required:
        raise InvalidAssessmentError(
            "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
            "the shear-out check is a required edge_shear_out check.",
        )
    if check.missing_inputs != tuple(sorted(check.missing_inputs)):
        raise InvalidAssessmentError(
            "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
            "missing_inputs must be unique and sorted.",
        )
    full_force = result.edge_normal_angle is None and result.edge_force is not None
    zero_demand = False
    if (
        check.evaluation is not AssessmentEvaluation.NOT_EVALUATED
        and result.edge_force is not None
    ):
        zero_demand = result.edge_force.convert_to("N").value == 0.0
    if check.warnings != _warning_names(
        full_force=full_force,
        estimated=result.fsu_estimated,
        zero_demand=zero_demand,
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
            "warnings must match the full-force assumption, the Fsu estimate "
            "and a zero edge force.",
        )
    if result.configuration is None:
        _require_blank(result)
        return
    if check.applicability is AssessmentApplicability.NOT_APPLICABLE:
        _require_not_applicable(result)
        return
    if result.diameter is None or result.thickness is None or result.layer_force is None:
        raise InvalidAssessmentError(
            "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
            "an in-scope shear-out check reports diameter, thickness and layer force.",
        )
    _require_edge_geometry(result)
    if (result.shear_out_length is None) != (result.length_rule is None):
        raise InvalidAssessmentError(
            "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
            "shear-out length and its rule are both present or both absent.",
        )
    if (
        result.shear_out_length is not None
        and result.length_rule is not None
        and result.edge_distance is not None
    ):
        _require_length(result, result.length_rule)
    screened = result.fsu_estimated and check.missing_inputs == (_NEEDS_SOURCED_FSU,)
    if check.missing_inputs and not screened:
        _require_unevaluated_strength(result)
        return
    _require_evaluated(result)


def _require_blank(result: EdgeShearOutResult) -> None:
    populated = (
        result.edge_distance,
        result.edge_distance_ratio,
        result.diameter,
        result.hole_diameter,
        result.thickness,
        result.length_rule,
        result.shear_out_length,
        result.layer_force,
        result.edge_force,
        result.edge_normal_angle,
        result.fsu,
        result.allowable_load,
        result.reserve_factor,
    )
    if (
        any(item is not None for item in populated)
        or result.fsu_estimated
        or result.fsu_allowable_ids
        or result.check.applicability is not AssessmentApplicability.OUT_OF_SCOPE
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
            "an out-of-scope shear-out check does not report quantities.",
        )


def _require_not_applicable(result: EdgeShearOutResult) -> None:
    check = result.check
    if (
        check.applicability_basis != _NOT_APPLICABLE_BASIS
        or check.evaluation is not AssessmentEvaluation.NOT_EVALUATED
        or check.missing_inputs
        or check.method_id is not None
        or check.sources
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
            "e/D above 2 is not applicable and carries no method.",
        )
    if (
        result.edge_distance is None
        or result.edge_distance_ratio is None
        or result.diameter is None
        or result.thickness is None
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
            "a not-applicable shear-out check reports e, e/D, D and t.",
        )
    _require_edge_ratio(result)
    if not _is_far_from_edge(result.edge_distance_ratio):
        raise InvalidAssessmentError(
            "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
            "not applicable requires e/D above 2.",
        )
    hidden = (
        result.length_rule,
        result.shear_out_length,
        result.layer_force,
        result.edge_force,
        result.edge_normal_angle,
        result.fsu,
        result.allowable_load,
        result.reserve_factor,
    )
    if any(item is not None for item in hidden) or result.fsu_estimated or result.fsu_allowable_ids:
        raise InvalidAssessmentError(
            "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
            "a not-applicable shear-out check reports no numbers beyond e, e/D, D and t.",
        )


def _require_edge_ratio(result: EdgeShearOutResult) -> None:
    if result.edge_distance_ratio != _edge_ratio(result.edge_distance, result.hole_diameter):
        raise InvalidAssessmentError(
            "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
            "e/D must equal edge distance divided by hole diameter in millimetres.",
        )


def _require_edge_geometry(result: EdgeShearOutResult) -> None:
    if result.diameter is None:
        raise InvalidAssessmentError(
            "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
            "an in-scope shear-out check reports the nominal diameter.",
        )
    _require_edge_ratio(result)
    if result.edge_distance is None:
        if "edge_distance" not in result.check.missing_inputs:
            raise InvalidAssessmentError(
                "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
                "a missing edge distance is named edge_distance.",
            )
        return
    if (
        result.edge_distance_ratio is not None
        and _is_far_from_edge(result.edge_distance_ratio)
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
            "e/D of 2 or more is not applicable rather than incomplete.",
        )
    limit_unknown = _limit_needs_hole(
        result.edge_distance, result.diameter, result.hole_diameter
    )
    undetermined = result.check.applicability is AssessmentApplicability.UNDETERMINED
    if limit_unknown != undetermined or (
        limit_unknown and "hole_diameter" not in result.check.missing_inputs
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
            "an unstated hole at a nominal e/D of 2 or more leaves the check undetermined.",
        )


def _require_length(result: EdgeShearOutResult, rule: ShearOutLengthRule) -> None:
    if result.edge_distance is None or result.diameter is None or result.shear_out_length is None:
        raise InvalidAssessmentError(
            "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
            "shear-out length requires edge distance and diameter.",
        )
    expected_mm = _length_mm(
        result.edge_distance.convert_to("mm").value,
        result.diameter.convert_to("mm").value,
        rule,
    )
    length = result.shear_out_length
    if (
        length.unit != "mm"
        or length.provenance is not Provenance.DERIVED
        or length.convert_to("mm").value != expected_mm
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
            "shear-out length must be the derived millimetre value of the selected rule.",
        )


def _require_unevaluated_strength(result: EdgeShearOutResult) -> None:
    if (
        result.fsu is not None
        or result.allowable_load is not None
        or result.reserve_factor is not None
        or result.fsu_allowable_ids
        or result.fsu_estimated
        or result.check.evaluation is not AssessmentEvaluation.NOT_EVALUATED
        or result.check.method_id is not None
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
            "a missing input leaves Fsu, allowable load and reserve factor empty.",
        )


def _evaluation(reserve_factor: float | None, estimated: bool) -> AssessmentEvaluation:
    """No edge force passes. An estimated Fsu may fail the check, not pass it."""

    if reserve_factor is None:
        return AssessmentEvaluation.PASS
    if reserve_factor < 1.0:
        return AssessmentEvaluation.FAIL
    if estimated:
        return AssessmentEvaluation.NOT_EVALUATED
    return AssessmentEvaluation.PASS


def _require_evaluated(result: EdgeShearOutResult) -> None:
    check = result.check
    if (
        result.shear_out_length is None
        or result.length_rule is None
        or result.edge_force is None
        or result.layer_force is None
        or result.fsu is None
        or result.allowable_load is None
        or result.diameter is None
        or result.thickness is None
        or result.edge_distance is None
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
            "an evaluated shear-out check reports length, forces, Fsu and allowable load.",
        )
    if len(result.fsu_allowable_ids) != 1:
        raise InvalidAssessmentError(
            "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
            "an evaluated shear-out check cites exactly one allowable.",
        )
    if result.fsu_estimated and (
        result.fsu.unit != "MPa" or result.fsu.provenance is not Provenance.DERIVED
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
            "an estimated Fsu is a derived megapascal value.",
        )
    if result.edge_normal_angle is None:
        if result.edge_force.convert_to("N").value != result.layer_force.convert_to("N").value:
            raise InvalidAssessmentError(
                "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
                "without an edge normal the edge force is the whole layer force.",
            )
    length_mm = result.shear_out_length.convert_to("mm").value
    thickness_mm = result.thickness.convert_to("mm").value
    fsu_mpa = result.fsu.convert_to("MPa").value
    expected_allowable = 2.0 * length_mm * thickness_mm * fsu_mpa
    allowable = result.allowable_load
    if (
        allowable.unit != "N"
        or allowable.provenance is not Provenance.DERIVED
        or allowable.convert_to("N").value != expected_allowable
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
            "allowable load in newtons is two times length and thickness in "
            "millimetres times Fsu in MPa.",
        )
    edge_n = result.edge_force.convert_to("N").value
    if edge_n == 0.0:
        if result.reserve_factor is not None or check.evaluation is not AssessmentEvaluation.PASS:
            raise InvalidAssessmentError(
                "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
                "zero edge force is a pass with no reserve factor.",
            )
    else:
        expected_ratio = allowable.convert_to("N").value / edge_n
        if result.reserve_factor != expected_ratio:
            raise InvalidAssessmentError(
                "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
                "reserve_factor must equal allowable load divided by edge force.",
            )
        if result.reserve_factor is None:
            raise InvalidAssessmentError(
                "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
                "a positive edge force has a reserve factor.",
            )
        if check.evaluation is not _evaluation(result.reserve_factor, result.fsu_estimated):
            raise InvalidAssessmentError(
                "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
                "PASS needs a reserve factor of one or more and a stated Fsu.",
            )
        if check.evaluation is AssessmentEvaluation.NOT_EVALUATED:
            return
    if check.evaluation not in {AssessmentEvaluation.PASS, AssessmentEvaluation.FAIL}:
        raise InvalidAssessmentError(
            "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
            "a complete shear-out check is evaluated.",
        )
    if (
        check.method_id != EDGE_SHEAR_OUT_METHOD_ID
        or check.method_revision != EDGE_SHEAR_OUT_METHOD_REVISION
        or not check.sources
        or check.sources[0] != ECSS_EDGE_SHEAR_OUT_SOURCE
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_EDGE_SHEAR_OUT_RESULT",
            "an evaluated shear-out check cites ECSS-E-HB-32-23A section 9.3.5.",
        )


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


def _index_loads(
    assessment: MetalJointAssessmentInput,
    loads: object,
) -> dict[str, FastenerShearLoad]:
    if not isinstance(loads, tuple):
        raise InvalidAssessmentError(
            "INVALID_FASTENER_LOADS",
            f"loads must be a tuple of FastenerShearLoad, not {type(loads).__name__}.",
        )
    indexed: dict[str, FastenerShearLoad] = {}
    for item in loads:
        if not isinstance(item, FastenerShearLoad):
            raise InvalidAssessmentError(
                "INVALID_FASTENER_LOADS",
                "each loads item must be a FastenerShearLoad.",
            )
        if item.fastener_id in indexed:
            raise InvalidAssessmentError(
                "FASTENER_LOAD_MISMATCH",
                "loads must contain each assessment fastener id exactly once.",
            )
        indexed[item.fastener_id] = item
    expected = {fastener.fastener_id for fastener in assessment.fasteners}
    if set(indexed) != expected:
        raise InvalidAssessmentError(
            "FASTENER_LOAD_MISMATCH",
            "loads must contain each assessment fastener id exactly once; a "
            "result from another group is not assessed.",
        )
    return indexed


def _edge_for(
    fastener: FastenerAssessmentDefinition,
    layer_id: str,
) -> FastenerEdgeDistance | None:
    for item in fastener.edge_distances:
        if item.layer_id == layer_id:
            return item
    return None


def _definition_for(
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
    reference: AllowableReference,
    property_name: AllowableProperty,
) -> AllowableDefinition:
    for snapshot in snapshots:
        if snapshot.snapshot_id != reference.snapshot_id:
            continue
        for allowable in snapshot.allowables:
            if allowable.allowable_id != reference.allowable_id:
                continue
            if allowable.property is not property_name:
                raise InvalidAssessmentError(
                    "MISSING_MATCHED_ALLOWABLE",
                    f"matched allowable {reference.allowable_id!r} is not a "
                    f"{property_name.value} claim.",
                )
            return allowable
    raise InvalidAssessmentError(
        "MISSING_MATCHED_ALLOWABLE",
        f"matched allowable {reference.allowable_id!r} is not in snapshot "
        f"{reference.snapshot_id!r}.",
    )


def _cite(sources: list[AssessmentSource], source: AssessmentSource) -> None:
    for existing in sources:
        if existing.source_id != source.source_id:
            continue
        if existing != source:
            raise InvalidAssessmentError(
                "DUPLICATE_SOURCE_ID",
                f"source_id {source.source_id!r} cites two different documents.",
            )
        return
    sources.append(source)


@dataclass(frozen=True, slots=True)
class _ResolvedFsu:
    fsu: Quantity | None
    estimated: bool
    allowable_ids: tuple[str, ...]
    missing: tuple[str, ...]
    source: AssessmentSource | None


def _estimated_fsu(claim: AllowableDefinition) -> Quantity:
    """Owner rule: one matched Ftu supplies Fsu as 0.6 times that Ftu, in MPa."""

    ftu_mpa = claim.value.convert_to("MPa")
    return Quantity(
        value=0.6 * ftu_mpa.value,
        unit="MPa",
        provenance=Provenance.DERIVED,
        confidence=ftu_mpa.confidence,
        source=(
            f"{_METHOD_TRACE}; owner decision 2026-10-27, Fsu taken as 0.6 "
            f"times matched Ftu allowable {claim.allowable_id}"
        ),
    )


def _resolve_fsu(
    assessment: MetalJointAssessmentInput,
    layer_id: str,
    settings: AssessmentSettings,
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
) -> _ResolvedFsu:
    match = match_allowable(
        AllowableMatchRequest(
            subject_kind=AllowableSubjectKind.MEMBER_LAYER,
            subject_id=layer_id,
            property=AllowableProperty.FSU,
        ),
        assessment,
        settings,
        snapshots,
    )
    if match.status is AllowableMatchStatus.MATCHED:
        claim = _definition_for(snapshots, match.matched[0], AllowableProperty.FSU)
        return _ResolvedFsu(claim.value, False, (claim.allowable_id,), (), claim.source)
    if match.status is AllowableMatchStatus.AMBIGUOUS:
        return _ResolvedFsu(None, False, (), ("fsu:ambiguous",), None)
    if match.status is AllowableMatchStatus.MISSING_PROJECT_INPUT:
        return _ResolvedFsu(None, False, (), ("fsu:missing_project_input",), None)
    ftu_match = match_allowable(
        AllowableMatchRequest(
            subject_kind=AllowableSubjectKind.MEMBER_LAYER,
            subject_id=layer_id,
            property=AllowableProperty.FTU,
        ),
        assessment,
        settings,
        snapshots,
    )
    if ftu_match.status is AllowableMatchStatus.MATCHED:
        claim = _definition_for(snapshots, ftu_match.matched[0], AllowableProperty.FTU)
        return _ResolvedFsu(
            _estimated_fsu(claim),
            True,
            (claim.allowable_id,),
            (),
            claim.source,
        )
    return _ResolvedFsu(
        None,
        False,
        (),
        ("fsu:no_match", f"ftu:{ftu_match.status.value}"),
        None,
    )


def _scaled_force(quantity: Quantity, share: float, *, outer_split: bool) -> Quantity:
    converted = quantity.convert_to("N")
    if share == 0.5:
        source = (
            f"{_METHOD_TRACE}; symmetric double-shear equal split of the "
            "ultimate resultant on an outer layer"
        )
        if not outer_split:
            source = (
                f"{_METHOD_TRACE}; symmetric double-shear equal split of one "
                "load component on an outer layer"
            )
        return Quantity(
            value=converted.value / 2.0,
            unit="N",
            provenance=Provenance.DERIVED,
            confidence=converted.confidence,
            source=source,
            warnings=converted.warnings,
        )
    return converted


def _layer_force(resultant: Quantity, share: float) -> Quantity:
    return _scaled_force(resultant, share, outer_split=True)


def _projected_force(fx: Quantity, fy: Quantity, angle: Quantity) -> Quantity:
    """Absolute edge component.

    The two sides of a joint are loaded in opposite directions, so the sign
    of the global component is not the sign of demand. The magnitude towards
    the nearest edge is the absolute value.
    """

    phi_rad = angle.convert_to("rad").value
    fx_n = fx.convert_to("N").value
    fy_n = fy.convert_to("N").value
    component_n = fx_n * math.cos(phi_rad) + fy_n * math.sin(phi_rad)
    # A force along the edge leaves only the rounding of cos(90 deg).
    if abs(component_n) <= _PROJECTION_REL_TOL * math.hypot(fx_n, fy_n):
        component_n = 0.0
    return Quantity(
        value=abs(component_n),
        unit="N",
        provenance=Provenance.DERIVED,
        confidence=min(fx.confidence, fy.confidence, angle.confidence),
        source=(
            f"{_METHOD_TRACE}; absolute component of the layer force along "
            "the outward edge normal"
        ),
    )


def _length_quantity(
    edge_distance: Quantity,
    diameter: Quantity,
    rule: ShearOutLengthRule,
) -> Quantity:
    length_mm = _length_mm(
        edge_distance.convert_to("mm").value,
        diameter.convert_to("mm").value,
        rule,
    )
    return Quantity(
        value=length_mm,
        unit="mm",
        provenance=Provenance.DERIVED,
        confidence=min(edge_distance.confidence, diameter.confidence),
        source=f"{_METHOD_TRACE}; shear-out length from the selected edge rule",
    )


def _allowable_load(fsu: Quantity, length: Quantity, thickness: Quantity) -> Quantity:
    return Quantity(
        value=(
            2.0
            * length.convert_to("mm").value
            * thickness.convert_to("mm").value
            * fsu.convert_to("MPa").value
        ),
        unit="N",
        provenance=Provenance.DERIVED,
        confidence=min(fsu.confidence, length.confidence, thickness.confidence),
        source=(
            f"{_METHOD_TRACE}; ultimate shear-out load from two ligaments, "
            "length, thickness and Fsu"
        ),
    )


def _build_check(
    fastener_id: str,
    layer_id: str,
    *,
    applicability: AssessmentApplicability,
    applicability_basis: str,
    evaluation: AssessmentEvaluation,
    missing_inputs: tuple[str, ...],
    sources: tuple[AssessmentSource, ...],
    warnings: tuple[str, ...],
) -> AssessmentCheck:
    method_id: str | None = None
    method_revision: str | None = None
    if evaluation is not AssessmentEvaluation.NOT_EVALUATED:
        method_id = EDGE_SHEAR_OUT_METHOD_ID
        method_revision = EDGE_SHEAR_OUT_METHOD_REVISION
    subject = f"{fastener_id}:{layer_id}"
    return AssessmentCheck(
        check_id=f"edge_shear_out:{subject}",
        kind=AssessmentCheckKind.EDGE_SHEAR_OUT,
        subject_id=subject,
        required=True,
        applicability=applicability,
        applicability_basis=applicability_basis,
        evaluation=evaluation,
        method_id=method_id,
        method_revision=method_revision,
        sources=sources,
        missing_inputs=missing_inputs,
        warnings=warnings,
    )


def _result(
    fastener_id: str,
    layer_id: str,
    check: AssessmentCheck,
    *,
    configuration: JointConfiguration | None,
    edge_distance: Quantity | None = None,
    edge_distance_ratio: float | None = None,
    diameter: Quantity | None = None,
    hole_diameter: Quantity | None = None,
    thickness: Quantity | None = None,
    length_rule: ShearOutLengthRule | None = None,
    shear_out_length: Quantity | None = None,
    layer_force: Quantity | None = None,
    edge_force: Quantity | None = None,
    edge_normal_angle: Quantity | None = None,
    fsu: Quantity | None = None,
    fsu_estimated: bool = False,
    fsu_allowable_ids: tuple[str, ...] = (),
    allowable_load: Quantity | None = None,
    reserve_factor: float | None = None,
) -> EdgeShearOutResult:
    return EdgeShearOutResult(
        fastener_id=fastener_id,
        layer_id=layer_id,
        check=check,
        configuration=configuration,
        edge_distance=edge_distance,
        edge_distance_ratio=edge_distance_ratio,
        diameter=diameter,
        hole_diameter=hole_diameter,
        thickness=thickness,
        length_rule=length_rule,
        shear_out_length=shear_out_length,
        layer_force=layer_force,
        edge_force=edge_force,
        edge_normal_angle=edge_normal_angle,
        fsu=fsu,
        fsu_estimated=fsu_estimated,
        fsu_allowable_ids=fsu_allowable_ids,
        allowable_load=allowable_load,
        reserve_factor=reserve_factor,
    )


def _blank_result(
    fastener_id: str,
    layer_id: str,
    *,
    applicability_basis: str,
) -> EdgeShearOutResult:
    return _result(
        fastener_id,
        layer_id,
        _build_check(
            fastener_id,
            layer_id,
            applicability=AssessmentApplicability.OUT_OF_SCOPE,
            applicability_basis=applicability_basis,
            evaluation=AssessmentEvaluation.NOT_EVALUATED,
            missing_inputs=(),
            sources=(),
            warnings=(),
        ),
        configuration=None,
    )


def _not_applicable(
    fastener: FastenerAssessmentDefinition,
    layer: StackLayerDefinition,
    *,
    configuration: JointConfiguration,
    edge_distance: Quantity,
    edge_ratio: float,
) -> EdgeShearOutResult:
    return _result(
        fastener.fastener_id,
        layer.layer_id,
        _build_check(
            fastener.fastener_id,
            layer.layer_id,
            applicability=AssessmentApplicability.NOT_APPLICABLE,
            applicability_basis=_NOT_APPLICABLE_BASIS,
            evaluation=AssessmentEvaluation.NOT_EVALUATED,
            missing_inputs=(),
            sources=(),
            warnings=(),
        ),
        configuration=configuration,
        edge_distance=edge_distance,
        edge_distance_ratio=edge_ratio,
        diameter=fastener.diameter,
        hole_diameter=fastener.hole_diameter,
        thickness=layer.thickness,
    )


def _assess_layer(
    assessment: MetalJointAssessmentInput,
    fastener: FastenerAssessmentDefinition,
    layer: StackLayerDefinition,
    layer_index: int,
    load: FastenerShearLoad,
    settings: AssessmentSettings,
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
    configuration: JointConfiguration,
) -> EdgeShearOutResult:
    diameter = fastener.diameter
    thickness = layer.thickness
    hole_diameter = fastener.hole_diameter
    edge = _edge_for(fastener, layer.layer_id)
    edge_distance = None if edge is None else edge.edge_distance
    edge_angle = None if edge is None else edge.edge_normal_angle
    edge_ratio = _edge_ratio(edge_distance, hole_diameter)
    if edge_ratio is not None and edge_distance is not None and _is_far_from_edge(edge_ratio):
        return _not_applicable(
            fastener,
            layer,
            configuration=configuration,
            edge_distance=edge_distance,
            edge_ratio=edge_ratio,
        )

    share = layer_bearing_share(configuration, layer_index, len(assessment.stack_layers))
    layer_force = _layer_force(load.resultant, share)
    missing: list[str] = []
    if edge_distance is None:
        missing.append("edge_distance")
    limit_unknown = _limit_needs_hole(edge_distance, diameter, hole_diameter)
    if limit_unknown:
        missing.append("hole_diameter")
    edge_force: Quantity | None
    if edge_angle is None:
        edge_force = layer_force
    elif load.qx is None or load.qy is None:
        edge_force = None
        missing.append("fastener_force_direction")
    else:
        edge_force = _projected_force(
            _scaled_force(load.qx, share, outer_split=False),
            _scaled_force(load.qy, share, outer_split=False),
            edge_angle,
        )
    length_rule: ShearOutLengthRule | None = None
    shear_length: Quantity | None = None
    if edge_distance is not None:
        length_rule = settings.shear_out_length_rule
        shear_length = _length_quantity(edge_distance, diameter, length_rule)
    resolved = _resolve_fsu(assessment, layer.layer_id, settings, snapshots)
    missing.extend(resolved.missing)
    missing_inputs = tuple(sorted(set(missing)))
    if missing_inputs or edge_force is None or shear_length is None or resolved.fsu is None:
        return _result(
            fastener.fastener_id,
            layer.layer_id,
            _build_check(
                fastener.fastener_id,
                layer.layer_id,
                applicability=(
                    AssessmentApplicability.UNDETERMINED
                    if limit_unknown
                    else AssessmentApplicability.APPLICABLE
                ),
                applicability_basis=configuration.value,
                evaluation=AssessmentEvaluation.NOT_EVALUATED,
                missing_inputs=missing_inputs,
                sources=(),
                warnings=_warning_names(
                    full_force=edge_angle is None and edge_force is not None,
                    estimated=False,
                    zero_demand=False,
                ),
            ),
            configuration=configuration,
            edge_distance=edge_distance,
            edge_distance_ratio=edge_ratio,
            diameter=diameter,
            hole_diameter=hole_diameter,
            thickness=thickness,
            length_rule=length_rule,
            shear_out_length=shear_length,
            layer_force=layer_force,
            edge_force=edge_force,
            edge_normal_angle=edge_angle,
        )

    allowable = _allowable_load(resolved.fsu, shear_length, thickness)
    edge_n = edge_force.convert_to("N").value
    zero_demand = edge_n == 0.0
    reserve_factor = None if zero_demand else allowable.convert_to("N").value / edge_n
    evaluation = _evaluation(reserve_factor, resolved.estimated)
    screened = evaluation is AssessmentEvaluation.NOT_EVALUATED
    sources: list[AssessmentSource] = [ECSS_EDGE_SHEAR_OUT_SOURCE]
    if resolved.source is not None:
        _cite(sources, resolved.source)
    return _result(
        fastener.fastener_id,
        layer.layer_id,
        _build_check(
            fastener.fastener_id,
            layer.layer_id,
            applicability=AssessmentApplicability.APPLICABLE,
            applicability_basis=configuration.value,
            evaluation=evaluation,
            missing_inputs=(_NEEDS_SOURCED_FSU,) if screened else (),
            sources=tuple(sources),
            warnings=_warning_names(
                full_force=edge_angle is None,
                estimated=resolved.estimated,
                zero_demand=zero_demand,
            ),
        ),
        configuration=configuration,
        edge_distance=edge_distance,
        edge_distance_ratio=edge_ratio,
        diameter=diameter,
        hole_diameter=hole_diameter,
        thickness=thickness,
        length_rule=length_rule,
        shear_out_length=shear_length,
        layer_force=layer_force,
        edge_force=edge_force,
        edge_normal_angle=edge_angle,
        fsu=resolved.fsu,
        fsu_estimated=resolved.estimated,
        fsu_allowable_ids=resolved.allowable_ids,
        allowable_load=allowable,
        reserve_factor=reserve_factor,
    )


def assess_edge_shear_out(
    assessment: MetalJointAssessmentInput,
    settings: AssessmentSettings,
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
    loads: tuple[FastenerShearLoad, ...],
) -> tuple[EdgeShearOutResult, ...]:
    """Assess every fastener and every stack layer. Do not default Fsu.

    Order is fastener order, then stack-layer order. This function does
    not look at ``check_set``. ``loads`` must name exactly the assessment
    fasteners, each once. A stack with no derived configuration returns one
    out-of-scope result per fastener and layer.
    """

    checked_assessment = _require_assessment(assessment)
    checked_settings = _require_settings(settings)
    checked_snapshots = _require_snapshots(snapshots)
    load_by_id = _index_loads(checked_assessment, loads)
    derivation = derive_joint_configuration(checked_assessment)
    results: list[EdgeShearOutResult] = []
    for fastener in checked_assessment.fasteners:
        for layer_index, layer in enumerate(checked_assessment.stack_layers):
            if derivation.configuration is None:
                if derivation.gap is None:
                    raise InvalidAssessmentError(
                        "INCONSISTENT_CONFIGURATION_DERIVATION",
                        "a missing joint configuration requires a named gap.",
                    )
                results.append(
                    _blank_result(
                        fastener.fastener_id,
                        layer.layer_id,
                        applicability_basis=derivation.gap.value,
                    )
                )
                continue
            results.append(
                _assess_layer(
                    checked_assessment,
                    fastener,
                    layer,
                    layer_index,
                    load_by_id[fastener.fastener_id],
                    checked_settings,
                    checked_snapshots,
                    derivation.configuration,
                )
            )
    return tuple(results)
