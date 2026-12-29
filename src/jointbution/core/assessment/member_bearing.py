"""Ultimate member bearing at one fastener hole, one stack layer.

ECSS-E-HB-32-23A Rev.1 (6 February 2023) section 9.3.4 Eq. 9.3.22 defines
the bearing stress as the bearing force divided by thickness times fastener
diameter. Eq. 9.3.24 is the ultimate check of that stress. The handbook
says a linear stress distribution can give an adequate approximation in
most cases. A thread that extends into the hole carries no bearing; the
engaged bearing length is then unknown, so the check is incomplete.

MIL-HDBK-5J section 1.4.7.1 tabulates ultimate bearing for edge margins
e/D of 1.5 and 2.0. Values for e/D of 1.5 are not used for e/D below 1.5.
Between 1.5 and 2.0 the two stresses are interpolated linearly in
megapascals. At and above 2.0 the 2.0 claim is used and is not
extrapolated. ``e/D`` divides by the hole diameter: the handbook compares
``a_l/D_h`` with 1.5 and 2.0 (printed page 146) and its worked example uses
12/6.5 (printed page 154). A clearance hole lowers the ratio, so the hole must
be stated; the nominal diameter is not a substitute. Bearing design
properties apply for t/D from 0.25 to 0.50 inclusive, where the handbook
writes ``t/D_h`` on the same page. Outside that interval the check is
incomplete. The bearing area keeps the fastener diameter.

Owner decision of 2026-10-26: ultimate bearing only, no yield bearing and
no default wet-pin reduction. Authored loads are already ultimate. The
reserve factor is the allowable bearing load divided by the bearing load
on the layer. PASS when that ratio is greater than or equal to one.

The bearing load follows the owner's equal-split assumption, which is
equilibrium of the fastener only for a stack already derived as symmetric.
Single shear puts the whole resultant on both layers. Symmetric double
shear puts half on each outer layer and the whole resultant on the middle
layer.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from jointbution.core.assessment._validation import require_nonblank, require_unique_strings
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
)
from jointbution.core.assessment.fastener_shear import FastenerShearLoad
from jointbution.core.assessment.matching import (
    AllowableMatch,
    AllowableMatchRequest,
    AllowableReference,
    derive_joint_configuration,
    match_allowable,
)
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

MEMBER_BEARING_METHOD_ID = "ecss_mil5j_member_bearing"
MEMBER_BEARING_METHOD_REVISION = "3"

ECSS_MEMBER_BEARING_SOURCE = AssessmentSource(
    source_id="ECSS-E-HB-32-23A-9.3.4",
    title="ECSS-E-HB-32-23A Threaded fasteners handbook",
    revision="1",
    locator="section 9.3.4, Eq. 9.3.22 and Eq. 9.3.24 (6 February 2023)",
    public_url=(
        "https://ecss.nl/hbstms/ecss-e-hb-32-23a-rev-1-threaded-fasteners-"
        "handbook-6-february-2023/"
    ),
    scope=(
        "Ultimate bearing of a member at a fastener hole. The bearing stress "
        "is the bearing force divided by thickness times fastener diameter. A "
        "thread extending into the hole carries no bearing."
    ),
    limitations=(
        (
            "Ultimate bearing only. Yield bearing and a wet-pin reduction "
            "are not applied (owner decision 2026-10-26)."
        ),
        (
            "A thread in the hole has an unknown bearing length, so the "
            "check is incomplete."
        ),
        (
            "MIL-HDBK-5J bearing design properties apply for t/D from 0.25 "
            "to 0.50 and for e/D of 1.5 and 2.0. Values tabulated at 1.5 "
            "are not used below 1.5. Between 1.5 and 2.0 the stresses are "
            "interpolated. At and above 2.0 the 2.0 claim is used without "
            "extrapolation. e/D is the edge distance over the hole diameter."
        ),
        (
            "Authored loads are ultimate; no factor of safety is applied "
            "(owner decision 2026-10-26)."
        ),
    ),
)

_METHOD_TRACE = f"{MEMBER_BEARING_METHOD_ID} revision {MEMBER_BEARING_METHOD_REVISION}"
_ZERO_SHEAR_LOAD = "ZERO_SHEAR_LOAD"
_EDGE_LOW = 1.5
_EDGE_HIGH = 2.0
_THICKNESS_RATIO_MIN = 0.25
_THICKNESS_RATIO_MAX = 0.50
_RATIO_REL_TOL = 1.0e-12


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


def _optional_force(value: object, *, field: str, positive: bool) -> Quantity | None:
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
    if positive and converted.value <= 0.0:
        raise InvalidAssessmentError(
            "NON_POSITIVE_FORCE",
            f"{field} must be strictly positive.",
        )
    if not positive and converted.value < 0.0:
        raise InvalidAssessmentError(
            "NEGATIVE_FORCE",
            f"{field} must be greater than or equal to zero.",
        )
    return value


def _optional_stress(value: object) -> Quantity | None:
    if value is None:
        return None
    if not isinstance(value, Quantity):
        raise InvalidAssessmentError(
            "INVALID_STRESS",
            f"fbru must be a Quantity or None, not {type(value).__name__}.",
        )
    try:
        converted = value.convert_to("MPa")
    except InvalidQuantityError as exc:
        raise InvalidAssessmentError(
            "INVALID_STRESS_DIMENSION",
            "fbru must be finite and convertible to MPa.",
        ) from exc
    if converted.value <= 0.0:
        raise InvalidAssessmentError(
            "NON_POSITIVE_STRESS",
            "fbru must be strictly positive.",
        )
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


def _snapped(ratio: float) -> float:
    """Return the table limit itself when only unit rounding separates them."""

    for limit in (_THICKNESS_RATIO_MIN, _THICKNESS_RATIO_MAX, _EDGE_LOW, _EDGE_HIGH):
        if math.isclose(ratio, limit, rel_tol=_RATIO_REL_TOL, abs_tol=0.0):
            return limit
    return ratio


def _thickness_ratio(thickness: Quantity, hole_diameter: Quantity | None) -> float | None:
    """Sheet thickness over hole diameter, or None when the hole is not stated."""

    if hole_diameter is None:
        return None
    return _snapped(thickness.convert_to("mm").value / hole_diameter.convert_to("mm").value)


def _edge_ratio(edge_distance: Quantity | None, hole_diameter: Quantity | None) -> float | None:
    """Edge distance over hole diameter, or None when either is not stated."""

    if edge_distance is None or hole_diameter is None:
        return None
    return _snapped(edge_distance.convert_to("mm").value / hole_diameter.convert_to("mm").value)


@dataclass(frozen=True, slots=True)
class MemberBearingResult:
    """One fastener and one stack layer. Unevaluated stress stays None."""

    fastener_id: str
    layer_id: str
    check: AssessmentCheck
    configuration: JointConfiguration | None
    bearing_load: Quantity | None
    thickness: Quantity | None
    diameter: Quantity | None
    hole_diameter: Quantity | None
    edge_distance: Quantity | None
    edge_distance_ratio: float | None
    thickness_diameter_ratio: float | None
    fbru: Quantity | None
    fbru_allowable_ids: tuple[str, ...]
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
            self,
            "bearing_load",
            _optional_force(self.bearing_load, field="bearing_load", positive=False),
        )
        object.__setattr__(
            self,
            "thickness",
            _optional_length(self.thickness, field="thickness"),
        )
        object.__setattr__(
            self,
            "diameter",
            _optional_length(self.diameter, field="diameter"),
        )
        object.__setattr__(
            self,
            "hole_diameter",
            _optional_length(self.hole_diameter, field="hole_diameter"),
        )
        object.__setattr__(
            self,
            "edge_distance",
            _optional_length(self.edge_distance, field="edge_distance"),
        )
        object.__setattr__(
            self,
            "edge_distance_ratio",
            _optional_ratio(self.edge_distance_ratio, field="edge_distance_ratio"),
        )
        object.__setattr__(
            self,
            "thickness_diameter_ratio",
            _optional_ratio(
                self.thickness_diameter_ratio,
                field="thickness_diameter_ratio",
            ),
        )
        object.__setattr__(self, "fbru", _optional_stress(self.fbru))
        object.__setattr__(
            self,
            "fbru_allowable_ids",
            require_unique_strings(
                self.fbru_allowable_ids,
                field="fbru_allowable_ids",
                type_code="INVALID_ALLOWABLE_IDS",
                duplicate_code="DUPLICATE_ALLOWABLE_ID",
            ),
        )
        object.__setattr__(
            self,
            "allowable_load",
            _optional_force(self.allowable_load, field="allowable_load", positive=True),
        )
        object.__setattr__(
            self,
            "reserve_factor",
            _optional_ratio(self.reserve_factor, field="reserve_factor"),
        )
        _require_consistent_bearing(self)


def _require_consistent_bearing(result: MemberBearingResult) -> None:
    check = result.check
    subject = f"{result.fastener_id}:{result.layer_id}"
    if check.check_id != f"member_bearing:{subject}" or check.subject_id != subject:
        raise InvalidAssessmentError(
            "INCONSISTENT_MEMBER_BEARING_RESULT",
            "check_id must be member_bearing:<fastener_id>:<layer_id>.",
        )
    if check.kind is not AssessmentCheckKind.MEMBER_BEARING or not check.required:
        raise InvalidAssessmentError(
            "INCONSISTENT_MEMBER_BEARING_RESULT",
            "the bearing check is a required member_bearing check.",
        )
    if check.missing_inputs != tuple(sorted(check.missing_inputs)):
        raise InvalidAssessmentError(
            "INCONSISTENT_MEMBER_BEARING_RESULT",
            "missing_inputs must be unique and sorted.",
        )
    if result.configuration is None:
        blank = (
            result.bearing_load,
            result.thickness,
            result.diameter,
            result.hole_diameter,
            result.edge_distance,
            result.edge_distance_ratio,
            result.thickness_diameter_ratio,
            result.fbru,
            result.allowable_load,
            result.reserve_factor,
        )
        if any(item is not None for item in blank) or result.fbru_allowable_ids:
            raise InvalidAssessmentError(
                "INCONSISTENT_MEMBER_BEARING_RESULT",
                "an out-of-scope bearing check does not report quantities.",
            )
        if check.applicability is not AssessmentApplicability.OUT_OF_SCOPE:
            raise InvalidAssessmentError(
                "INCONSISTENT_MEMBER_BEARING_RESULT",
                "a missing configuration is out of scope.",
            )
        return
    if (
        result.bearing_load is None
        or result.thickness is None
        or result.diameter is None
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_MEMBER_BEARING_RESULT",
            "an in-scope bearing check reports load, thickness and diameter.",
        )
    thickness_mm = result.thickness.convert_to("mm").value
    diameter_mm = result.diameter.convert_to("mm").value
    if result.thickness_diameter_ratio != _thickness_ratio(
        result.thickness, result.hole_diameter
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_MEMBER_BEARING_RESULT",
            "t/D must equal thickness divided by hole diameter in millimetres.",
        )
    if result.edge_distance_ratio != _edge_ratio(result.edge_distance, result.hole_diameter):
        raise InvalidAssessmentError(
            "INCONSISTENT_MEMBER_BEARING_RESULT",
            "e/D must equal edge distance divided by hole diameter in millimetres.",
        )
    if check.missing_inputs:
        if (
            result.fbru is not None
            or result.allowable_load is not None
            or result.reserve_factor is not None
            or result.fbru_allowable_ids
        ):
            raise InvalidAssessmentError(
                "INCONSISTENT_MEMBER_BEARING_RESULT",
                "a missing input leaves bearing stress, allowable load and "
                "reserve factor empty.",
            )
        return
    if (
        result.fbru is None
        or result.allowable_load is None
        or result.edge_distance_ratio is None
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_MEMBER_BEARING_RESULT",
            "an evaluated bearing check reports e/D, stress and allowable load.",
        )
    expected_allowable = (
        result.fbru.convert_to("MPa").value * diameter_mm * thickness_mm
    )
    if (
        result.allowable_load.unit != "N"
        or result.allowable_load.provenance is not Provenance.DERIVED
        or result.allowable_load.convert_to("N").value != expected_allowable
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_MEMBER_BEARING_RESULT",
            "allowable load in newtons is the bearing stress in MPa times "
            "diameter and thickness in millimetres.",
        )
    if len(result.fbru_allowable_ids) == 2 and (
        result.fbru.unit != "MPa" or result.fbru.provenance is not Provenance.DERIVED
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_MEMBER_BEARING_RESULT",
            "an interpolated bearing stress is a derived megapascal value.",
        )
    bearing_n = result.bearing_load.convert_to("N").value
    if bearing_n == 0.0:
        if result.reserve_factor is not None:
            raise InvalidAssessmentError(
                "INCONSISTENT_MEMBER_BEARING_RESULT",
                "a zero bearing load does not produce an infinite reserve factor.",
            )
    else:
        expected_ratio = result.allowable_load.convert_to("N").value / bearing_n
        if result.reserve_factor != expected_ratio:
            raise InvalidAssessmentError(
                "INCONSISTENT_MEMBER_BEARING_RESULT",
                "reserve_factor must equal allowable load divided by bearing load.",
            )
    evaluated = check.evaluation in {AssessmentEvaluation.PASS, AssessmentEvaluation.FAIL}
    if not evaluated:
        raise InvalidAssessmentError(
            "INCONSISTENT_MEMBER_BEARING_RESULT",
            "a complete bearing check is evaluated.",
        )
    if (
        check.method_id != MEMBER_BEARING_METHOD_ID
        or check.method_revision != MEMBER_BEARING_METHOD_REVISION
        or not check.sources
        or check.sources[0] != ECSS_MEMBER_BEARING_SOURCE
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_MEMBER_BEARING_RESULT",
            "an evaluated bearing check cites ECSS-E-HB-32-23A section 9.3.4.",
        )
    if (_ZERO_SHEAR_LOAD in check.warnings) != (bearing_n == 0.0):
        raise InvalidAssessmentError(
            "INCONSISTENT_MEMBER_BEARING_RESULT",
            "ZERO_SHEAR_LOAD is reported only when the bearing load is exactly zero.",
        )
    if bearing_n == 0.0:
        if check.evaluation is not AssessmentEvaluation.PASS:
            raise InvalidAssessmentError(
                "INCONSISTENT_MEMBER_BEARING_RESULT",
                "zero demand is a pass with no reserve factor.",
            )
        return
    if result.reserve_factor is None:
        raise InvalidAssessmentError(
            "INCONSISTENT_MEMBER_BEARING_RESULT",
            "a positive bearing demand has a reserve factor.",
        )
    if (result.reserve_factor >= 1.0) != (check.evaluation is AssessmentEvaluation.PASS):
        raise InvalidAssessmentError(
            "INCONSISTENT_MEMBER_BEARING_RESULT",
            "PASS is reserved for a reserve factor greater than or equal to one.",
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


def _thread_blocks(fastener: FastenerAssessmentDefinition, layer_index: int) -> bool:
    """True when a shear plane next to this layer crosses the thread.

    ECSS-E-HB-32-23A section 9.3.4: a thread extending into the hole carries
    no bearing. The bearing length is then unknown. Layer 0 meets plane 0
    only, the last layer meets the last plane only, and a middle layer meets
    both neighbouring planes. Fastener planes are the stack planes in order.
    """

    last_index = len(fastener.shear_planes) - 1
    indexes: list[int] = []
    if layer_index > 0:
        indexes.append(layer_index - 1)
    if layer_index <= last_index:
        indexes.append(layer_index)
    return any(fastener.shear_planes[index].thread_in_shear_plane for index in indexes)


def layer_bearing_share(
    configuration: JointConfiguration,
    layer_index: int,
    layer_count: int,
) -> float:
    """Fraction of the fastener resultant carried as bearing on one layer.

    Symmetric double shear puts half the resultant on each outer layer and
    the whole resultant on the middle layer. Every other supported layer
    carries the whole resultant. Single shear therefore puts the whole
    resultant on both layers. The half share is equilibrium of the fastener
    only for a stack already derived as symmetric.
    """

    if not isinstance(configuration, JointConfiguration):
        raise InvalidAssessmentError(
            "INVALID_CONFIGURATION",
            "configuration must be a JointConfiguration member.",
        )
    if isinstance(layer_index, bool) or not isinstance(layer_index, int):
        raise InvalidAssessmentError(
            "INVALID_LAYER_INDEX",
            "layer_index must be an int; bool is not an index.",
        )
    if isinstance(layer_count, bool) or not isinstance(layer_count, int):
        raise InvalidAssessmentError(
            "INVALID_LAYER_COUNT",
            "layer_count must be an int; bool is not a count.",
        )
    if layer_count < 1 or layer_index < 0 or layer_index >= layer_count:
        raise InvalidAssessmentError(
            "INVALID_LAYER_INDEX",
            "layer_index must address one layer inside layer_count.",
        )
    outer = layer_index == 0 or layer_index == layer_count - 1
    if configuration is JointConfiguration.SYMMETRIC_DOUBLE_SHEAR and outer:
        return 0.5
    return 1.0


def _bearing_load(
    resultant: Quantity,
    configuration: JointConfiguration,
    layer_index: int,
    layer_count: int,
) -> Quantity:
    """Bearing demand of one layer.

    Equilibrium of the fastener under the owner's equal-split assumption.
    Single shear puts the whole resultant on both layers. Symmetric double
    shear puts half on each outer layer and the whole resultant on the
    middle layer.
    """

    resultant_n = resultant.convert_to("N")
    if layer_bearing_share(configuration, layer_index, layer_count) == 0.5:
        return Quantity(
            value=resultant_n.value / 2.0,
            unit="N",
            provenance=Provenance.DERIVED,
            confidence=resultant_n.confidence,
            source=(
                f"{_METHOD_TRACE}; symmetric double-shear equal split of the "
                "ultimate resultant on an outer layer"
            ),
            warnings=resultant_n.warnings,
        )
    return resultant_n


def _definition_for(
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
    reference: AllowableReference,
) -> AllowableDefinition:
    for snapshot in snapshots:
        if snapshot.snapshot_id != reference.snapshot_id:
            continue
        for allowable in snapshot.allowables:
            if allowable.allowable_id != reference.allowable_id:
                continue
            if allowable.property is not AllowableProperty.FBRU:
                raise InvalidAssessmentError(
                    "MISSING_MATCHED_ALLOWABLE",
                    f"matched allowable {reference.allowable_id!r} is not an Fbru claim.",
                )
            return allowable
    raise InvalidAssessmentError(
        "MISSING_MATCHED_ALLOWABLE",
        f"matched allowable {reference.allowable_id!r} is not in snapshot "
        f"{reference.snapshot_id!r}.",
    )


def _grouped_fbru(
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
    match: AllowableMatch,
) -> dict[float, list[AllowableDefinition]]:
    grouped: dict[float, list[AllowableDefinition]] = {}
    if match.status not in {AllowableMatchStatus.MATCHED, AllowableMatchStatus.AMBIGUOUS}:
        return grouped
    for reference in match.matched:
        claim = _definition_for(snapshots, reference)
        ratio = claim.applicability.edge_distance_ratio
        if ratio is None:
            continue
        key = ratio.convert_to("dimensionless").value
        grouped.setdefault(key, []).append(claim)
    return grouped


def _needed_edge_ratios(edge_ratio: float) -> tuple[float, ...]:
    if edge_ratio == _EDGE_LOW:
        return (_EDGE_LOW,)
    if edge_ratio >= _EDGE_HIGH:
        return (_EDGE_HIGH,)
    return (_EDGE_LOW, _EDGE_HIGH)


def _missing_fbru_token(ratio: float) -> str:
    if ratio == _EDGE_LOW:
        return "fbru_e_over_d_1.5"
    return "fbru_e_over_d_2.0"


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


def _interpolated_stress(
    low: AllowableDefinition,
    high: AllowableDefinition,
    edge_ratio: float,
) -> Quantity:
    """Linear interpolation of the two ultimate bearing stresses, in MPa.

    MIL-HDBK-5J section 1.4.7.1 allows linear interpolation of properties
    for edge margins between 1.5 and 2.0. The fraction uses e over the
    hole diameter. The stored claim objects are not rewritten.
    """

    fraction = (edge_ratio - _EDGE_LOW) / (_EDGE_HIGH - _EDGE_LOW)
    low_mpa = low.value.convert_to("MPa").value
    high_mpa = high.value.convert_to("MPa").value
    return Quantity(
        value=low_mpa + fraction * (high_mpa - low_mpa),
        unit="MPa",
        provenance=Provenance.DERIVED,
        confidence=min(low.value.confidence, high.value.confidence),
        source=(
            f"{_METHOD_TRACE}; linear interpolation of ultimate bearing "
            "stress between edge-distance ratios 1.5 and 2.0"
        ),
    )


def _selected_stress(
    grouped: dict[float, list[AllowableDefinition]],
    edge_ratio: float,
) -> tuple[Quantity, tuple[AllowableDefinition, ...]]:
    needed = _needed_edge_ratios(edge_ratio)
    if len(needed) == 1:
        claim = grouped[needed[0]][0]
        return claim.value, (claim,)
    low = grouped[_EDGE_LOW][0]
    high = grouped[_EDGE_HIGH][0]
    return _interpolated_stress(low, high, edge_ratio), (low, high)


def _allowable_load(fbru: Quantity, diameter: Quantity, thickness: Quantity) -> Quantity:
    """Ultimate bearing load in newtons.

    ECSS-E-HB-32-23A Rev.1 Eq. 9.3.24 checks the bearing stress of
    Eq. 9.3.22. One megapascal times one millimetre times one millimetre
    is one newton. The stored stress, diameter and thickness stay as they
    are.
    """

    return Quantity(
        value=(
            fbru.convert_to("MPa").value
            * diameter.convert_to("mm").value
            * thickness.convert_to("mm").value
        ),
        unit="N",
        provenance=Provenance.DERIVED,
        confidence=min(fbru.confidence, diameter.confidence, thickness.confidence),
        source=f"{_METHOD_TRACE}; ultimate bearing load from stress, diameter and thickness",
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
    zero_demand: bool,
) -> AssessmentCheck:
    method_id: str | None = None
    method_revision: str | None = None
    if evaluation is not AssessmentEvaluation.NOT_EVALUATED:
        method_id = MEMBER_BEARING_METHOD_ID
        method_revision = MEMBER_BEARING_METHOD_REVISION
    warnings: tuple[str, ...] = (_ZERO_SHEAR_LOAD,) if zero_demand else ()
    subject = f"{fastener_id}:{layer_id}"
    return AssessmentCheck(
        check_id=f"member_bearing:{subject}",
        kind=AssessmentCheckKind.MEMBER_BEARING,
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


def _blank_result(
    fastener_id: str,
    layer_id: str,
    *,
    applicability_basis: str,
) -> MemberBearingResult:
    return MemberBearingResult(
        fastener_id=fastener_id,
        layer_id=layer_id,
        check=_build_check(
            fastener_id,
            layer_id,
            applicability=AssessmentApplicability.OUT_OF_SCOPE,
            applicability_basis=applicability_basis,
            evaluation=AssessmentEvaluation.NOT_EVALUATED,
            missing_inputs=(),
            sources=(),
            zero_demand=False,
        ),
        configuration=None,
        bearing_load=None,
        thickness=None,
        diameter=None,
        hole_diameter=None,
        edge_distance=None,
        edge_distance_ratio=None,
        thickness_diameter_ratio=None,
        fbru=None,
        fbru_allowable_ids=(),
        allowable_load=None,
        reserve_factor=None,
    )


def _collect_missing(
    *,
    thread_blocked: bool,
    edge_distance: Quantity | None,
    hole_diameter: Quantity | None,
    edge_ratio: float | None,
    thickness_ratio: float | None,
    match: AllowableMatch,
    grouped: dict[float, list[AllowableDefinition]],
) -> tuple[str, ...]:
    missing: list[str] = []
    if thread_blocked:
        missing.append("bearing_thread_in_hole")
    if edge_distance is None:
        missing.append("edge_distance")
    if hole_diameter is None:
        missing.append("hole_diameter")
    if edge_ratio is not None and edge_ratio < _EDGE_LOW:
        missing.append("bearing_e_over_d_below_1_5")
    if thickness_ratio is not None and not (
        _THICKNESS_RATIO_MIN <= thickness_ratio <= _THICKNESS_RATIO_MAX
    ):
        missing.append("bearing_t_over_d_outside_0_25_0_50")
    if match.status in {
        AllowableMatchStatus.NO_MATCH,
        AllowableMatchStatus.MISSING_PROJECT_INPUT,
    }:
        missing.append(f"fbru:{match.status.value}")
    elif edge_ratio is not None and edge_ratio >= _EDGE_LOW:
        for ratio in _needed_edge_ratios(edge_ratio):
            claims = grouped.get(ratio, [])
            if len(claims) > 1:
                missing.append("fbru:ambiguous_at_e_over_d")
            elif not claims:
                missing.append(_missing_fbru_token(ratio))
    return tuple(sorted(set(missing)))


def _assess_layer(
    assessment: MetalJointAssessmentInput,
    fastener: FastenerAssessmentDefinition,
    layer: StackLayerDefinition,
    layer_index: int,
    load: FastenerShearLoad,
    settings: AssessmentSettings,
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
    configuration: JointConfiguration,
) -> MemberBearingResult:
    bearing_load = _bearing_load(
        load.resultant,
        configuration,
        layer_index,
        len(assessment.stack_layers),
    )
    thickness = layer.thickness
    diameter = fastener.diameter
    edge = _edge_for(fastener, layer.layer_id)
    edge_distance = None if edge is None else edge.edge_distance
    hole_diameter = fastener.hole_diameter
    thickness_ratio = _thickness_ratio(thickness, hole_diameter)
    edge_ratio = _edge_ratio(edge_distance, hole_diameter)
    match = match_allowable(
        AllowableMatchRequest(
            subject_kind=AllowableSubjectKind.MEMBER_LAYER,
            subject_id=layer.layer_id,
            property=AllowableProperty.FBRU,
        ),
        assessment,
        settings,
        snapshots,
    )
    grouped = _grouped_fbru(snapshots, match)
    missing = _collect_missing(
        thread_blocked=_thread_blocks(fastener, layer_index),
        edge_distance=edge_distance,
        hole_diameter=hole_diameter,
        edge_ratio=edge_ratio,
        thickness_ratio=thickness_ratio,
        match=match,
        grouped=grouped,
    )
    if missing or edge_ratio is None:
        return MemberBearingResult(
            fastener_id=fastener.fastener_id,
            layer_id=layer.layer_id,
            check=_build_check(
                fastener.fastener_id,
                layer.layer_id,
                applicability=AssessmentApplicability.APPLICABLE,
                applicability_basis=configuration.value,
                evaluation=AssessmentEvaluation.NOT_EVALUATED,
                missing_inputs=missing,
                sources=(),
                zero_demand=False,
            ),
            configuration=configuration,
            bearing_load=bearing_load,
            thickness=thickness,
            diameter=diameter,
            hole_diameter=hole_diameter,
            edge_distance=edge_distance,
            edge_distance_ratio=edge_ratio,
            thickness_diameter_ratio=thickness_ratio,
            fbru=None,
            fbru_allowable_ids=(),
            allowable_load=None,
            reserve_factor=None,
        )
    fbru, claims = _selected_stress(grouped, edge_ratio)
    allowable_load = _allowable_load(fbru, diameter, thickness)
    bearing_n = bearing_load.convert_to("N").value
    zero_demand = bearing_n == 0.0
    reserve_factor = None if zero_demand else allowable_load.convert_to("N").value / bearing_n
    if zero_demand or (reserve_factor is not None and reserve_factor >= 1.0):
        evaluation = AssessmentEvaluation.PASS
    else:
        evaluation = AssessmentEvaluation.FAIL
    sources: list[AssessmentSource] = [ECSS_MEMBER_BEARING_SOURCE]
    for claim in claims:
        _cite(sources, claim.source)
    return MemberBearingResult(
        fastener_id=fastener.fastener_id,
        layer_id=layer.layer_id,
        check=_build_check(
            fastener.fastener_id,
            layer.layer_id,
            applicability=AssessmentApplicability.APPLICABLE,
            applicability_basis=configuration.value,
            evaluation=evaluation,
            missing_inputs=(),
            sources=tuple(sources),
            zero_demand=zero_demand,
        ),
        configuration=configuration,
        bearing_load=bearing_load,
        thickness=thickness,
        diameter=diameter,
        hole_diameter=hole_diameter,
        edge_distance=edge_distance,
        edge_distance_ratio=edge_ratio,
        thickness_diameter_ratio=thickness_ratio,
        fbru=fbru,
        fbru_allowable_ids=tuple(claim.allowable_id for claim in claims),
        allowable_load=allowable_load,
        reserve_factor=reserve_factor,
    )


def assess_member_bearing(
    assessment: MetalJointAssessmentInput,
    settings: AssessmentSettings,
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
    loads: tuple[FastenerShearLoad, ...],
) -> tuple[MemberBearingResult, ...]:
    """Assess every fastener and every stack layer. Do not default Fbru.

    Order is fastener order, then stack-layer order. This function does
    not look at ``check_set``. ``loads`` must name exactly the assessment
    fasteners, each once.
    """

    checked_assessment = _require_assessment(assessment)
    checked_settings = _require_settings(settings)
    checked_snapshots = _require_snapshots(snapshots)
    load_by_id = _index_loads(checked_assessment, loads)
    derivation = derive_joint_configuration(checked_assessment)
    results: list[MemberBearingResult] = []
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
