"""Ultimate net-section tension of one stack layer.

ECSS-E-HB-32-23A Rev.1 (6 February 2023) section 9.3.3, Eq. 9.3.18 through
Eq. 9.3.21. The minimum net area must exceed the tension divided by
``K_R`` times the ultimate tensile strength. The minimum net area is the
gross area minus the largest hole area of the paths considered.

The section text names ``p`` as the pitch across the load and ``s`` as the
stagger along the load. Figure 9-15 and the worked example in section 9.5.2
define ``p`` as the stagger along the load and ``s`` as the spacing across
the load. This method follows the figure and the example. ``Δu`` is the
stagger along the tension and ``Δv`` is the spacing across it. The angle
bracket in Eq. 9.3.20 is ``max(x, 0)``.

The section text calls ``sigma_ult`` yield strength. The symbol and the worked
example use the ultimate strength. Owner decision of 2026-10-27: the stress
is Ftu.

``K_R`` is the authored factor, or the harness digitization of Figure 9-16
when the author selects a curve. A hole fraction outside the solid curve is
incomplete. Section 9.5.2 reads curve 1 at 0.12 as approximately 0.9; the
digitized table returns 0.883.

Revision 2 takes the authored hole diameter. Revision 1 used the nominal
fastener diameter and overstated the net area of clearance holes. A straight
row or staggered path without a stated hole is incomplete.

The worked example names failure lines ABCDF and ABCEG. On that hole set
those lines are the fastener sequences B-C-D and B-C-E. A, F and G are the
plate edges, not extra holes.

Owner decision of 2026-10-27: ultimate net-section tension only, in both
check sets, reserve factor only, no factor of safety and no bypass split.
The tension is either the authored force or the sum of each fastener's
layer share of its resultant magnitude. That sum is conservative: it does
not remove a bypass load from the fastener forces. The layer share is the
same equal split as member bearing.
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
    NetSectionGeometry,
    NetSectionReductionSource,
    NetSectionTensionSource,
)
from jointbution.core.assessment.fastener_shear import FastenerShearLoad
from jointbution.core.assessment.matching import (
    AllowableMatchRequest,
    AllowableReference,
    derive_joint_configuration,
    match_allowable,
)
from jointbution.core.assessment.member_bearing import layer_bearing_share
from jointbution.core.assessment.net_section_reduction import ecss_reduction_factor
from jointbution.core.assessment.settings import AssessmentSettings
from jointbution.core.assessment.snapshot import EmbeddedAllowableSnapshot
from jointbution.core.assessment.source import AssessmentSource
from jointbution.core.assessment.topology import (
    MetalJointAssessmentInput,
    NetSectionDefinition,
    StackLayerDefinition,
)
from jointbution.core.enums import Provenance
from jointbution.core.errors import InvalidAssessmentError, InvalidQuantityError
from jointbution.core.quantities import Quantity

NET_SECTION_METHOD_ID = "ecss_net_section_tension"
NET_SECTION_METHOD_REVISION = "3"

_ECSS_URL = (
    "https://ecss.nl/hbstms/ecss-e-hb-32-23a-rev-1-threaded-fasteners-"
    "handbook-6-february-2023/"
)

ECSS_NET_SECTION_SOURCE = AssessmentSource(
    source_id="ECSS-E-HB-32-23A-9.3.3",
    title="ECSS-E-HB-32-23A Threaded fasteners handbook",
    revision="1",
    locator=(
        "section 9.3.3, Eq. 9.3.18, Eq. 9.3.19, Eq. 9.3.20 and "
        "Eq. 9.3.21 (6 February 2023)"
    ),
    public_url=_ECSS_URL,
    scope=(
        "Ultimate net-section tension of a member. The minimum net area is "
        "the gross area minus the largest hole area on the paths considered."
    ),
    limitations=(
        (
            "Ultimate tension only, in both check sets. No factor of safety "
            "is applied. The reserve factor is the only result "
            "(owner decision 2026-10-27)."
        ),
        (
            "The section text swaps the names of the stagger and the "
            "spacing. Figure 9-15 and section 9.5.2 are followed: the "
            "stagger is along the load and the spacing is across it."
        ),
        (
            "The section text calls the stress yield strength. The symbol "
            "and section 9.5.2 use the ultimate strength. The stress is Ftu "
            "(owner decision 2026-10-27)."
        ),
        (
            "A summed fastener tension uses magnitudes of the layer shares. "
            "It does not split a bypass load out of those forces."
        ),
        (
            "No yield net-section check and no tear-out beyond the separate "
            "shear-out equation are performed."
        ),
    ),
)

ECSS_NET_SECTION_KR_SOURCE = AssessmentSource(
    source_id="ECSS-E-HB-32-23A-9.3.3.2",
    title="ECSS-E-HB-32-23A Threaded fasteners handbook",
    revision="1",
    locator=(
        "section 9.3.3.2, Figure 9-16, harness digitization 2026-10-27 "
        "(6 February 2023)"
    ),
    public_url=_ECSS_URL,
    scope=(
        "Reduction factor K_R versus the hole fraction of the governing "
        "path, for the four alloy groups drawn as solid curves on Figure 9-16."
    ),
    limitations=(
        (
            "Only the solid, measured portions are stored. Dashed "
            "extrapolations on the figure are not used. Reading accuracy "
            "is about ±0.01."
        ),
        (
            "Section 9.5.2 reads curve 1 at a hole fraction of 0.12 as "
            "approximately 0.9. The digitized table returns 0.883."
        ),
        (
            "A hole fraction outside the stored abscissae of the selected "
            "curve has no factor unless the user authors K_R."
        ),
    ),
)

_METHOD_TRACE = f"{NET_SECTION_METHOD_ID} revision {NET_SECTION_METHOD_REVISION}"
_ZERO_TENSION_LOAD = "ZERO_TENSION_LOAD"
_MISSING_TENSION = "net_section_tension_load"
_ACROSS_TOLERANCE_MM = 1e-9


def _require_float(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, float):
        raise InvalidAssessmentError(
            "INVALID_STAGGERED_PATH",
            f"{field} must be a finite float; bool and int are rejected.",
        )
    if not math.isfinite(value):
        raise InvalidAssessmentError(
            "INVALID_STAGGERED_PATH",
            f"{field} must be finite.",
        )
    return value


def _stagger_bracket(delta_along_mm: float, delta_across_mm: float, diameter_mm: float) -> float:
    """One term of Eq. 9.3.20.

    ``delta_along_mm`` is the stagger along the load and
    ``delta_across_mm`` is the spacing across the load, as Figure 9-15 and
    section 9.5.2 use them. The angle bracket keeps only a positive removal.
    """

    raw = 1.0 - (delta_along_mm * delta_along_mm) / (4.0 * delta_across_mm * diameter_mm)
    if raw > 0.0:
        return raw
    return 0.0


def _path_coefficient(
    along_mm: tuple[float, ...],
    across_mm: tuple[float, ...],
    diameter_mm: float,
) -> float:
    """Hole-area coefficient in units of diameter. A single hole is 1."""

    coefficient = 1.0
    for index in range(1, len(along_mm)):
        coefficient += _stagger_bracket(
            along_mm[index] - along_mm[index - 1],
            across_mm[index] - across_mm[index - 1],
            diameter_mm,
        )
    return coefficient


def staggered_path_hole_area_mm2(
    along_mm: tuple[float, ...],
    across_mm: tuple[float, ...],
    diameter_mm: float,
    thickness_mm: float,
) -> float:
    """Hole area of one staggered path, in square millimetres.

    Eq. 9.3.20 with the Figure 9-15 naming: ``along_mm`` increases with the
    stagger ``p`` and ``across_mm`` increases with the spacing ``s``. The
    area is thickness times diameter times ``1 + sum of max(0, 1 - du^2/(4*dv*d))``.
    Across-coordinates must increase by more than 1e-9 mm at every step.
    The same expression chooses the governing path.
    """

    if not isinstance(along_mm, tuple) or not isinstance(across_mm, tuple):
        raise InvalidAssessmentError(
            "INVALID_STAGGERED_PATH",
            "along_mm and across_mm must be tuples of finite floats.",
        )
    if len(along_mm) != len(across_mm) or not along_mm:
        raise InvalidAssessmentError(
            "INVALID_STAGGERED_PATH",
            "along_mm and across_mm must be the same non-empty length.",
        )
    along = tuple(_require_float(item, "along_mm") for item in along_mm)
    across = tuple(_require_float(item, "across_mm") for item in across_mm)
    diameter = _require_float(diameter_mm, "diameter_mm")
    thickness = _require_float(thickness_mm, "thickness_mm")
    if diameter <= 0.0 or thickness <= 0.0:
        raise InvalidAssessmentError(
            "INVALID_STAGGERED_PATH",
            "diameter_mm and thickness_mm must be strictly positive.",
        )
    for index in range(1, len(across)):
        if across[index] - across[index - 1] <= _ACROSS_TOLERANCE_MM:
            raise InvalidAssessmentError(
                "INVALID_STAGGERED_PATH",
                "across_mm must strictly increase by more than 1e-9 mm.",
            )
    return thickness * diameter * _path_coefficient(along, across, diameter)


@dataclass(frozen=True, slots=True)
class _Hole:
    fastener_id: str
    order: int
    along_mm: float
    across_mm: float


def _path_better(
    value: float,
    count: int,
    path: tuple[int, ...],
    other_value: float,
    other_count: int,
    other_path: tuple[int, ...],
) -> bool:
    """Prefer more removed material, then fewer holes, then the earlier path.

    A bracket of zero removes no material. Section 9.5.2 makes B-D-E tie
    B-D, and the shorter path B-D governs. A remaining tie keeps the
    lexicographically earlier sequence of indexes in the sort order
    (across, along, fastener order).
    """

    if value > other_value:
        return True
    if value < other_value:
        return False
    if count < other_count:
        return True
    if count > other_count:
        return False
    return path < other_path


def _governing_indexes(holes: tuple[_Hole, ...], diameter_mm: float) -> tuple[int, ...]:
    """Dynamic program over holes sorted by across, along, then fastener order."""

    ordered = tuple(
        sorted(holes, key=lambda hole: (hole.across_mm, hole.along_mm, hole.order))
    )
    count = len(ordered)
    values = [1.0] * count
    lengths = [1] * count
    paths: list[tuple[int, ...]] = [(index,) for index in range(count)]
    for index in range(count):
        for previous in range(index):
            delta_across = ordered[index].across_mm - ordered[previous].across_mm
            if delta_across <= _ACROSS_TOLERANCE_MM:
                continue
            delta_along = ordered[index].along_mm - ordered[previous].along_mm
            candidate_value = values[previous] + _stagger_bracket(
                delta_along,
                delta_across,
                diameter_mm,
            )
            candidate_length = lengths[previous] + 1
            candidate_path = paths[previous] + (index,)
            if _path_better(
                candidate_value,
                candidate_length,
                candidate_path,
                values[index],
                lengths[index],
                paths[index],
            ):
                values[index] = candidate_value
                lengths[index] = candidate_length
                paths[index] = candidate_path
    best = 0
    for index in range(1, count):
        if _path_better(
            values[index],
            lengths[index],
            paths[index],
            values[best],
            lengths[best],
            paths[best],
        ):
            best = index
    return paths[best]


def _optional_area(value: object, *, field: str) -> Quantity | None:
    if value is None:
        return None
    if not isinstance(value, Quantity):
        raise InvalidAssessmentError(
            "INVALID_AREA",
            f"{field} must be a Quantity or None, not {type(value).__name__}.",
        )
    try:
        converted = value.convert_to("mm**2")
    except InvalidQuantityError as exc:
        raise InvalidAssessmentError(
            "INVALID_AREA_DIMENSION",
            f"{field} must be finite and convertible to mm**2.",
        ) from exc
    if converted.value <= 0.0:
        raise InvalidAssessmentError(
            "NON_POSITIVE_AREA",
            f"{field} must be strictly positive when it is known.",
        )
    return value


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


def _optional_stress(value: object) -> Quantity | None:
    if value is None:
        return None
    if not isinstance(value, Quantity):
        raise InvalidAssessmentError(
            "INVALID_STRESS",
            f"ftu must be a Quantity or None, not {type(value).__name__}.",
        )
    try:
        converted = value.convert_to("MPa")
    except InvalidQuantityError as exc:
        raise InvalidAssessmentError(
            "INVALID_STRESS_DIMENSION",
            "ftu must be finite and convertible to MPa.",
        ) from exc
    if converted.value <= 0.0:
        raise InvalidAssessmentError(
            "NON_POSITIVE_STRESS",
            "ftu must be strictly positive when it is known.",
        )
    return value


def _optional_fraction(value: object, *, field: str, positive: bool) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, float):
        raise InvalidAssessmentError(
            "INVALID_RATIO",
            f"{field} must be a float or None, not {type(value).__name__}.",
        )
    if not math.isfinite(value) or value < 0.0 or (positive and value <= 0.0):
        raise InvalidAssessmentError(
            "INVALID_RATIO",
            f"{field} must be finite and "
            f"{'strictly positive' if positive else 'greater than or equal to zero'}.",
        )
    return value


@dataclass(frozen=True, slots=True)
class NetSectionResult:
    """One stack layer. Unevaluated strength stays None.

    ``governing_fastener_ids`` is the staggered path in increasing
    across-load order. A straight row and an authored net area leave it
    empty. ``ftu_allowable_ids`` names the one matched Ftu claim when the
    check is evaluated.
    """

    layer_id: str
    check: AssessmentCheck
    configuration: JointConfiguration | None
    geometry: NetSectionGeometry | None
    thickness: Quantity | None
    gross_width: Quantity | None
    gross_area: Quantity | None
    hole_area: Quantity | None
    net_area: Quantity | None
    hole_fraction: float | None
    governing_fastener_ids: tuple[str, ...]
    tension_source: NetSectionTensionSource | None
    tension_load: Quantity | None
    reduction_source: NetSectionReductionSource | None
    reduction_factor: float | None
    ftu: Quantity | None
    ftu_allowable_ids: tuple[str, ...]
    allowable_load: Quantity | None
    reserve_factor: float | None

    def __post_init__(self) -> None:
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
        if self.geometry is not None and not isinstance(self.geometry, NetSectionGeometry):
            raise InvalidAssessmentError(
                "INVALID_NET_SECTION_GEOMETRY",
                "geometry must be None or a NetSectionGeometry member.",
            )
        object.__setattr__(self, "thickness", _optional_length(self.thickness, field="thickness"))
        object.__setattr__(
            self,
            "gross_width",
            _optional_length(self.gross_width, field="gross_width"),
        )
        object.__setattr__(
            self, "gross_area", _optional_area(self.gross_area, field="gross_area")
        )
        object.__setattr__(self, "hole_area", _optional_area(self.hole_area, field="hole_area"))
        object.__setattr__(self, "net_area", _optional_area(self.net_area, field="net_area"))
        object.__setattr__(
            self,
            "hole_fraction",
            _optional_fraction(self.hole_fraction, field="hole_fraction", positive=False),
        )
        object.__setattr__(
            self,
            "governing_fastener_ids",
            require_unique_strings(
                self.governing_fastener_ids,
                field="governing_fastener_ids",
                type_code="INVALID_FASTENER_IDS",
                duplicate_code="DUPLICATE_FASTENER_ID",
            ),
        )
        if self.tension_source is not None and not isinstance(
            self.tension_source, NetSectionTensionSource
        ):
            raise InvalidAssessmentError(
                "INVALID_NET_SECTION_TENSION_SOURCE",
                "tension_source must be None or a NetSectionTensionSource member.",
            )
        object.__setattr__(
            self,
            "tension_load",
            _optional_force(self.tension_load, field="tension_load"),
        )
        if self.reduction_source is not None and not isinstance(
            self.reduction_source, NetSectionReductionSource
        ):
            raise InvalidAssessmentError(
                "INVALID_NET_SECTION_REDUCTION_SOURCE",
                "reduction_source must be None or a NetSectionReductionSource member.",
            )
        object.__setattr__(
            self,
            "reduction_factor",
            _optional_fraction(self.reduction_factor, field="reduction_factor", positive=True),
        )
        object.__setattr__(self, "ftu", _optional_stress(self.ftu))
        object.__setattr__(
            self,
            "ftu_allowable_ids",
            require_unique_strings(
                self.ftu_allowable_ids,
                field="ftu_allowable_ids",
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
            _optional_fraction(self.reserve_factor, field="reserve_factor", positive=False),
        )
        _require_consistent_net_section(self)


def _require_consistent_net_section(result: NetSectionResult) -> None:
    check = result.check
    if check.check_id != f"net_section_tension:{result.layer_id}":
        raise InvalidAssessmentError(
            "INCONSISTENT_NET_SECTION_RESULT",
            "check_id must be net_section_tension:<layer_id>.",
        )
    if check.subject_id != result.layer_id:
        raise InvalidAssessmentError(
            "INCONSISTENT_NET_SECTION_RESULT",
            "subject_id must be the layer id.",
        )
    if check.kind is not AssessmentCheckKind.NET_SECTION_TENSION or not check.required:
        raise InvalidAssessmentError(
            "INCONSISTENT_NET_SECTION_RESULT",
            "the net-section check is a required net_section_tension check.",
        )
    if check.missing_inputs != tuple(sorted(check.missing_inputs)):
        raise InvalidAssessmentError(
            "INCONSISTENT_NET_SECTION_RESULT",
            "missing_inputs must be unique and sorted.",
        )
    zero_demand = False
    if (
        check.evaluation is not AssessmentEvaluation.NOT_EVALUATED
        and result.tension_load is not None
    ):
        zero_demand = result.tension_load.convert_to("N").value == 0.0
    expected_warnings = (_ZERO_TENSION_LOAD,) if zero_demand else ()
    if check.warnings != expected_warnings:
        raise InvalidAssessmentError(
            "INCONSISTENT_NET_SECTION_RESULT",
            "the only net-section warning is zero tension on an evaluated check.",
        )
    if result.configuration is None:
        _require_blank(result)
        return
    if result.thickness is None:
        raise InvalidAssessmentError(
            "INCONSISTENT_NET_SECTION_RESULT",
            "an in-scope net-section check reports the layer thickness.",
        )
    if result.geometry is None:
        _require_missing_definition(result)
        return
    _require_definition_fields(result)
    _require_areas(result)
    if check.missing_inputs:
        _require_unevaluated_strength(result)
        return
    _require_evaluated(result)


def _require_blank(result: NetSectionResult) -> None:
    populated = (
        result.geometry,
        result.thickness,
        result.gross_width,
        result.gross_area,
        result.hole_area,
        result.net_area,
        result.hole_fraction,
        result.tension_source,
        result.tension_load,
        result.reduction_source,
        result.reduction_factor,
        result.ftu,
        result.allowable_load,
        result.reserve_factor,
    )
    if (
        any(item is not None for item in populated)
        or result.governing_fastener_ids
        or result.ftu_allowable_ids
        or result.check.applicability is not AssessmentApplicability.OUT_OF_SCOPE
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_NET_SECTION_RESULT",
            "an out-of-scope net-section check does not report quantities.",
        )


def _require_missing_definition(result: NetSectionResult) -> None:
    populated = (
        result.gross_width,
        result.gross_area,
        result.hole_area,
        result.net_area,
        result.hole_fraction,
        result.tension_source,
        result.tension_load,
        result.reduction_source,
        result.reduction_factor,
        result.ftu,
        result.allowable_load,
        result.reserve_factor,
    )
    if (
        any(item is not None for item in populated)
        or result.governing_fastener_ids
        or result.ftu_allowable_ids
        or result.check.missing_inputs != ("net_section_geometry",)
        or result.check.evaluation is not AssessmentEvaluation.NOT_EVALUATED
        or result.check.method_id is not None
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_NET_SECTION_RESULT",
            "a layer without a net-section record is missing net_section_geometry.",
        )


def _require_definition_fields(result: NetSectionResult) -> None:
    if result.tension_source is None or result.reduction_source is None:
        raise InvalidAssessmentError(
            "INCONSISTENT_NET_SECTION_RESULT",
            "a stated net-section geometry names its tension and reduction sources.",
        )
    unstated = _MISSING_TENSION in result.check.missing_inputs
    if (result.tension_load is None) != unstated:
        raise InvalidAssessmentError(
            "INCONSISTENT_NET_SECTION_RESULT",
            "a stated net-section geometry reports the tension or names it as missing.",
        )
    if result.geometry is not NetSectionGeometry.STAGGERED_PATHS and result.governing_fastener_ids:
        raise InvalidAssessmentError(
            "INCONSISTENT_NET_SECTION_RESULT",
            "only a staggered path names governing fasteners.",
        )
    if result.tension_source is NetSectionTensionSource.FASTENER_LOAD_SUM:
        tension = result.tension_load
        if tension is None or tension.unit != "N" or tension.provenance is not Provenance.DERIVED:
            raise InvalidAssessmentError(
                "INCONSISTENT_NET_SECTION_RESULT",
                "a summed tension is a derived force in newtons.",
            )


def _require_derived_area(area: Quantity, expected_mm2: float, reason: str) -> None:
    if (
        area.unit != "mm**2"
        or area.provenance is not Provenance.DERIVED
        or area.convert_to("mm**2").value != expected_mm2
    ):
        raise InvalidAssessmentError("INCONSISTENT_NET_SECTION_RESULT", reason)


def _require_areas(result: NetSectionResult) -> None:
    if result.thickness is None:
        raise InvalidAssessmentError(
            "INCONSISTENT_NET_SECTION_RESULT",
            "an in-scope net-section check reports the layer thickness.",
        )
    thickness_mm = result.thickness.convert_to("mm").value
    if (result.gross_width is None) != (result.gross_area is None):
        raise InvalidAssessmentError(
            "INCONSISTENT_NET_SECTION_RESULT",
            "gross width and gross area are both present or both absent.",
        )
    if result.gross_width is not None and result.gross_area is not None:
        expected_gross = result.gross_width.convert_to("mm").value * thickness_mm
        _require_derived_area(
            result.gross_area,
            expected_gross,
            "gross area in mm**2 is width times thickness in millimetres.",
        )
    if result.geometry in {NetSectionGeometry.STRAIGHT_ROW, NetSectionGeometry.STAGGERED_PATHS}:
        if result.gross_area is None or result.gross_width is None:
            raise InvalidAssessmentError(
                "INCONSISTENT_NET_SECTION_RESULT",
                "a row or staggered path reports gross width and gross area.",
            )
    if result.hole_area is not None:
        if result.gross_area is None:
            raise InvalidAssessmentError(
                "INCONSISTENT_NET_SECTION_RESULT",
                "a hole area requires the gross area it is subtracted from.",
            )
        hole_mm2 = result.hole_area.convert_to("mm**2").value
        gross_mm2 = result.gross_area.convert_to("mm**2").value
        if hole_mm2 >= gross_mm2:
            if result.net_area is not None or "net_section_no_ligament" not in (
                result.check.missing_inputs
            ):
                raise InvalidAssessmentError(
                    "INCONSISTENT_NET_SECTION_RESULT",
                    "a hole area at least the gross area leaves no ligament.",
                )
        elif result.net_area is None:
            raise InvalidAssessmentError(
                "INCONSISTENT_NET_SECTION_RESULT",
                "a hole area below the gross area has a net area.",
            )
        else:
            _require_derived_area(
                result.net_area,
                gross_mm2 - hole_mm2,
                "net area in mm**2 is gross area minus the governing hole area.",
            )
    elif result.geometry is NetSectionGeometry.AUTHORED_NET_AREA:
        if result.net_area is None:
            raise InvalidAssessmentError(
                "INCONSISTENT_NET_SECTION_RESULT",
                "an authored net area reports that area.",
            )
        if result.gross_area is not None and result.hole_fraction is not None:
            gross_mm2 = result.gross_area.convert_to("mm**2").value
            net_mm2 = result.net_area.convert_to("mm**2").value
            expected_fraction = (gross_mm2 - net_mm2) / gross_mm2
            if result.hole_fraction != expected_fraction:
                raise InvalidAssessmentError(
                    "INCONSISTENT_NET_SECTION_RESULT",
                    "an authored hole fraction is (A_gross - A_net) / A_gross.",
                )
    if (
        result.geometry is NetSectionGeometry.STAGGERED_PATHS
        and result.hole_area is not None
        and not result.governing_fastener_ids
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_NET_SECTION_RESULT",
            "a computed staggered hole area names its governing fasteners.",
        )


def _require_unevaluated_strength(result: NetSectionResult) -> None:
    if (
        result.reduction_factor is not None
        or result.ftu is not None
        or result.ftu_allowable_ids
        or result.allowable_load is not None
        or result.reserve_factor is not None
        or result.check.evaluation is not AssessmentEvaluation.NOT_EVALUATED
        or result.check.method_id is not None
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_NET_SECTION_RESULT",
            "a missing input leaves K_R, Ftu, allowable load and reserve factor empty.",
        )


def _require_curve_citation(result: NetSectionResult) -> None:
    check = result.check
    if not check.sources or check.sources[0] != ECSS_NET_SECTION_SOURCE:
        raise InvalidAssessmentError(
            "INCONSISTENT_NET_SECTION_RESULT",
            "an evaluated net-section check cites ECSS-E-HB-32-23A section 9.3.3.",
        )
    cited = ECSS_NET_SECTION_KR_SOURCE in check.sources
    uses_curve = result.reduction_source is not NetSectionReductionSource.AUTHORED
    if cited != uses_curve:
        raise InvalidAssessmentError(
            "INCONSISTENT_NET_SECTION_RESULT",
            "Figure 9-16 is cited only when a curve supplied K_R.",
        )
    if (
        uses_curve
        and result.reduction_factor is not None
        and result.hole_fraction is not None
        and result.reduction_source is not None
    ):
        expected = ecss_reduction_factor(result.reduction_source, result.hole_fraction)
        if result.reduction_factor != expected:
            raise InvalidAssessmentError(
                "INCONSISTENT_NET_SECTION_RESULT",
                "K_R must be the Figure 9-16 value at the reported hole fraction.",
            )


def _require_evaluated(result: NetSectionResult) -> None:
    check = result.check
    if (
        result.net_area is None
        or result.tension_load is None
        or result.reduction_factor is None
        or result.ftu is None
        or result.allowable_load is None
        or result.reduction_source is None
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_NET_SECTION_RESULT",
            "an evaluated net-section check reports net area, tension, K_R, Ftu and load.",
        )
    if len(result.ftu_allowable_ids) != 1:
        raise InvalidAssessmentError(
            "INCONSISTENT_NET_SECTION_RESULT",
            "an evaluated net-section check cites exactly one Ftu allowable.",
        )
    if (
        check.method_id != NET_SECTION_METHOD_ID
        or check.method_revision != NET_SECTION_METHOD_REVISION
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_NET_SECTION_RESULT",
            "an evaluated net-section check carries the method identity.",
        )
    _require_curve_citation(result)
    expected_allowable = (
        result.reduction_factor
        * result.ftu.convert_to("MPa").value
        * result.net_area.convert_to("mm**2").value
    )
    allowable = result.allowable_load
    if (
        allowable.unit != "N"
        or allowable.provenance is not Provenance.DERIVED
        or allowable.convert_to("N").value != expected_allowable
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_NET_SECTION_RESULT",
            "allowable load in newtons is K_R times Ftu in MPa times net area in mm**2.",
        )
    tension_n = result.tension_load.convert_to("N").value
    if tension_n == 0.0:
        if result.reserve_factor is not None or check.evaluation is not AssessmentEvaluation.PASS:
            raise InvalidAssessmentError(
                "INCONSISTENT_NET_SECTION_RESULT",
                "zero tension is a pass with no reserve factor.",
            )
        return
    expected_ratio = allowable.convert_to("N").value / tension_n
    if result.reserve_factor != expected_ratio:
        raise InvalidAssessmentError(
            "INCONSISTENT_NET_SECTION_RESULT",
            "reserve_factor must equal allowable load divided by tension.",
        )
    passed = result.reserve_factor >= 1.0
    if passed != (check.evaluation is AssessmentEvaluation.PASS):
        raise InvalidAssessmentError(
            "INCONSISTENT_NET_SECTION_RESULT",
            "PASS is reserved for a reserve factor greater than or equal to one.",
        )
    if check.evaluation not in {AssessmentEvaluation.PASS, AssessmentEvaluation.FAIL}:
        raise InvalidAssessmentError(
            "INCONSISTENT_NET_SECTION_RESULT",
            "a complete net-section check is evaluated.",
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


def _definition_for_layer(
    assessment: MetalJointAssessmentInput,
    layer_id: str,
) -> NetSectionDefinition | None:
    for item in assessment.net_sections:
        if item.layer_id == layer_id:
            return item
    return None


def _claim_for(
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
    reference: AllowableReference,
) -> AllowableDefinition:
    for snapshot in snapshots:
        if snapshot.snapshot_id != reference.snapshot_id:
            continue
        for allowable in snapshot.allowables:
            if allowable.allowable_id != reference.allowable_id:
                continue
            if allowable.property is not AllowableProperty.FTU:
                raise InvalidAssessmentError(
                    "MISSING_MATCHED_ALLOWABLE",
                    f"matched allowable {reference.allowable_id!r} is not an Ftu claim.",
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
class _ResolvedFtu:
    ftu: Quantity | None
    allowable_ids: tuple[str, ...]
    missing: tuple[str, ...]
    source: AssessmentSource | None


def _resolve_ftu(
    assessment: MetalJointAssessmentInput,
    layer_id: str,
    settings: AssessmentSettings,
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
) -> _ResolvedFtu:
    match = match_allowable(
        AllowableMatchRequest(
            subject_kind=AllowableSubjectKind.MEMBER_LAYER,
            subject_id=layer_id,
            property=AllowableProperty.FTU,
        ),
        assessment,
        settings,
        snapshots,
    )
    if match.status is AllowableMatchStatus.MATCHED:
        claim = _claim_for(snapshots, match.matched[0])
        return _ResolvedFtu(claim.value, (claim.allowable_id,), (), claim.source)
    return _ResolvedFtu(None, (), (f"ftu:{match.status.value}",), None)


def _derived_area(value_mm2: float, confidence: float, source: str) -> Quantity:
    return Quantity(
        value=value_mm2,
        unit="mm**2",
        provenance=Provenance.DERIVED,
        confidence=confidence,
        source=source,
    )


def _gross_area(width: Quantity, thickness: Quantity) -> Quantity:
    return _derived_area(
        width.convert_to("mm").value * thickness.convert_to("mm").value,
        min(width.confidence, thickness.confidence),
        f"{_METHOD_TRACE}; gross area is width times thickness",
    )


def _hole_diameters(assessment: MetalJointAssessmentInput) -> tuple[Quantity, ...] | None:
    """Every authored hole diameter, or None when one is not stated.

    The nominal fastener diameter is not a substitute. A clearance hole
    removes more material, so the substitute would overstate the net area.
    """

    holes = tuple(
        fastener.hole_diameter
        for fastener in assessment.fasteners
        if fastener.hole_diameter is not None
    )
    return holes if len(holes) == len(assessment.fasteners) else None


def _largest(holes: tuple[Quantity, ...]) -> Quantity:
    largest = holes[0]
    for hole in holes[1:]:
        if hole.convert_to("mm").value > largest.convert_to("mm").value:
            largest = hole
    return largest


def _common_diameter_mm(holes: tuple[Quantity, ...]) -> float | None:
    values = tuple(hole.convert_to("mm").value for hole in holes)
    if any(value != values[0] for value in values):
        return None
    return values[0]


def _positions_complete(loads: dict[str, FastenerShearLoad]) -> bool:
    return all(item.x is not None and item.y is not None for item in loads.values())


def _share_force(quantity: Quantity, share: float) -> Quantity:
    converted = quantity.convert_to("N")
    if share == 0.5:
        return Quantity(
            value=converted.value / 2.0,
            unit="N",
            provenance=Provenance.DERIVED,
            confidence=converted.confidence,
            source=(
                f"{_METHOD_TRACE}; symmetric double-shear equal split of the "
                "ultimate resultant on an outer layer"
            ),
            warnings=converted.warnings,
        )
    return converted


def _summed_tension(
    assessment: MetalJointAssessmentInput,
    loads: dict[str, FastenerShearLoad],
    share: float,
) -> Quantity:
    parts = tuple(
        _share_force(loads[fastener.fastener_id].resultant, share)
        for fastener in assessment.fasteners
    )
    return Quantity(
        value=math.fsum(part.convert_to("N").value for part in parts),
        unit="N",
        provenance=Provenance.DERIVED,
        confidence=min(part.confidence for part in parts),
        source=(
            f"{_METHOD_TRACE}; sum of layer shares of the fastener resultant "
            "magnitudes, with no bypass split"
        ),
    )


def _tension_quantity(
    definition: NetSectionDefinition,
    assessment: MetalJointAssessmentInput,
    loads: dict[str, FastenerShearLoad],
    share: float,
) -> Quantity | None:
    """Tension of the section. An authored one that is not stated stays None."""

    if definition.tension_source is NetSectionTensionSource.AUTHORED:
        return definition.tension_load
    return _summed_tension(assessment, loads, share)


def _build_check(
    layer_id: str,
    *,
    applicability: AssessmentApplicability,
    applicability_basis: str,
    evaluation: AssessmentEvaluation,
    missing_inputs: tuple[str, ...],
    sources: tuple[AssessmentSource, ...],
    warnings: tuple[str, ...],
) -> AssessmentCheck:
    method_id = None
    method_revision = None
    if evaluation is not AssessmentEvaluation.NOT_EVALUATED:
        method_id = NET_SECTION_METHOD_ID
        method_revision = NET_SECTION_METHOD_REVISION
    return AssessmentCheck(
        check_id=f"net_section_tension:{layer_id}",
        kind=AssessmentCheckKind.NET_SECTION_TENSION,
        subject_id=layer_id,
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
    layer_id: str,
    check: AssessmentCheck,
    *,
    configuration: JointConfiguration | None,
    geometry: NetSectionGeometry | None = None,
    thickness: Quantity | None = None,
    gross_width: Quantity | None = None,
    gross_area: Quantity | None = None,
    hole_area: Quantity | None = None,
    net_area: Quantity | None = None,
    hole_fraction: float | None = None,
    governing_fastener_ids: tuple[str, ...] = (),
    tension_source: NetSectionTensionSource | None = None,
    tension_load: Quantity | None = None,
    reduction_source: NetSectionReductionSource | None = None,
    reduction_factor: float | None = None,
    ftu: Quantity | None = None,
    ftu_allowable_ids: tuple[str, ...] = (),
    allowable_load: Quantity | None = None,
    reserve_factor: float | None = None,
) -> NetSectionResult:
    return NetSectionResult(
        layer_id=layer_id,
        check=check,
        configuration=configuration,
        geometry=geometry,
        thickness=thickness,
        gross_width=gross_width,
        gross_area=gross_area,
        hole_area=hole_area,
        net_area=net_area,
        hole_fraction=hole_fraction,
        governing_fastener_ids=governing_fastener_ids,
        tension_source=tension_source,
        tension_load=tension_load,
        reduction_source=reduction_source,
        reduction_factor=reduction_factor,
        ftu=ftu,
        ftu_allowable_ids=ftu_allowable_ids,
        allowable_load=allowable_load,
        reserve_factor=reserve_factor,
    )


def _blank_result(layer_id: str, *, applicability_basis: str) -> NetSectionResult:
    return _result(
        layer_id,
        _build_check(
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


@dataclass(frozen=True, slots=True)
class _OpenedSection:
    gross_width: Quantity | None
    gross_area: Quantity | None
    hole_area: Quantity | None
    net_area: Quantity | None
    hole_fraction: float | None
    governing_fastener_ids: tuple[str, ...]
    missing: tuple[str, ...]


def _require_width(definition: NetSectionDefinition) -> Quantity:
    if definition.gross_width is None:
        raise InvalidAssessmentError(
            "MISSING_NET_SECTION_WIDTH",
            "this net-section geometry requires gross_width.",
        )
    return definition.gross_width


def _straight_section(
    assessment: MetalJointAssessmentInput,
    definition: NetSectionDefinition,
    thickness: Quantity,
) -> _OpenedSection:
    width = _require_width(definition)
    if definition.holes_in_row is None:
        raise InvalidAssessmentError(
            "MISSING_HOLES_IN_ROW",
            "a straight row requires holes_in_row.",
        )
    holes = _hole_diameters(assessment)
    if holes is None:
        return _OpenedSection(
            width, _gross_area(width, thickness), None, None, None, (), ("hole_diameter",)
        )
    diameter = _largest(holes)
    diameter_mm = diameter.convert_to("mm").value
    thickness_mm = thickness.convert_to("mm").value
    hole_count = definition.holes_in_row
    hole_mm2 = hole_count * diameter_mm * thickness_mm
    width_mm = width.convert_to("mm").value
    return _OpenedSection(
        gross_width=width,
        gross_area=_gross_area(width, thickness),
        hole_area=_derived_area(
            hole_mm2,
            min(diameter.confidence, thickness.confidence),
            (
                f"{_METHOD_TRACE}; straight-row hole area is the row count "
                "times the largest hole diameter times thickness"
            ),
        ),
        net_area=None,
        hole_fraction=hole_count * diameter_mm / width_mm,
        governing_fastener_ids=(),
        missing=(),
    )


def _staggered_section(
    assessment: MetalJointAssessmentInput,
    definition: NetSectionDefinition,
    thickness: Quantity,
    loads: dict[str, FastenerShearLoad],
) -> _OpenedSection:
    width = _require_width(definition)
    gross = _gross_area(width, thickness)
    missing: list[str] = []
    if not _positions_complete(loads):
        missing.append("fastener_positions")
    hole_diameters = _hole_diameters(assessment)
    diameter_mm = None
    if hole_diameters is None:
        missing.append("hole_diameter")
    else:
        diameter_mm = _common_diameter_mm(hole_diameters)
        if diameter_mm is None:
            missing.append("net_section_mixed_diameters")
    if missing or diameter_mm is None or hole_diameters is None:
        return _OpenedSection(width, gross, None, None, None, (), tuple(missing))
    if definition.tension_direction_angle is None:
        raise InvalidAssessmentError(
            "MISSING_TENSION_DIRECTION",
            "staggered paths require tension_direction_angle.",
        )
    alpha_rad = definition.tension_direction_angle.convert_to("rad").value
    holes: list[_Hole] = []
    confidences = [
        thickness.confidence,
        min(hole.confidence for hole in hole_diameters),
        definition.tension_direction_angle.confidence,
    ]
    for order, fastener in enumerate(assessment.fasteners):
        load = loads[fastener.fastener_id]
        if load.x is None or load.y is None:
            raise InvalidAssessmentError(
                "INCOMPLETE_FASTENER_POSITION",
                "a staggered path requires both coordinates of every fastener.",
            )
        along_mm, across_mm = _projected_axes(
            load.x.convert_to("mm").value,
            load.y.convert_to("mm").value,
            alpha_rad,
        )
        holes.append(
            _Hole(
                fastener_id=fastener.fastener_id,
                order=order,
                along_mm=along_mm,
                across_mm=across_mm,
            )
        )
        confidences.append(load.x.confidence)
        confidences.append(load.y.confidence)
    ordered = tuple(holes)
    indexes = _governing_indexes(ordered, diameter_mm)
    sorted_holes = tuple(
        sorted(ordered, key=lambda hole: (hole.across_mm, hole.along_mm, hole.order))
    )
    path = tuple(sorted_holes[index] for index in indexes)
    along = tuple(hole.along_mm for hole in path)
    across = tuple(hole.across_mm for hole in path)
    thickness_mm = thickness.convert_to("mm").value
    hole_mm2 = staggered_path_hole_area_mm2(along, across, diameter_mm, thickness_mm)
    width_mm = width.convert_to("mm").value
    return _OpenedSection(
        gross_width=width,
        gross_area=gross,
        hole_area=_derived_area(
            hole_mm2,
            min(confidences),
            (
                f"{_METHOD_TRACE}; governing staggered path hole area from "
                "Eq. 9.3.20 using Figure 9-15"
            ),
        ),
        net_area=None,
        hole_fraction=len(path) * diameter_mm / width_mm,
        governing_fastener_ids=tuple(hole.fastener_id for hole in path),
        missing=(),
    )


def _projected_axes(x_mm: float, y_mm: float, alpha_rad: float) -> tuple[float, float]:
    """Along-load and across-load coordinates.

    ``u = x*cos(alpha) + y*sin(alpha)`` follows the tension.
    ``v = -x*sin(alpha) + y*cos(alpha)`` is across the tension.
    A path may only step to a larger ``v``.
    """

    cosine = math.cos(alpha_rad)
    sine = math.sin(alpha_rad)
    return (x_mm * cosine + y_mm * sine, -x_mm * sine + y_mm * cosine)


def _authored_section(
    definition: NetSectionDefinition,
    thickness: Quantity,
) -> _OpenedSection:
    if definition.net_area is None:
        raise InvalidAssessmentError(
            "MISSING_NET_AREA",
            "an authored net area requires net_area.",
        )
    width = definition.gross_width
    gross = None if width is None else _gross_area(width, thickness)
    fraction = None
    if gross is not None:
        gross_mm2 = gross.convert_to("mm**2").value
        net_mm2 = definition.net_area.convert_to("mm**2").value
        fraction = (gross_mm2 - net_mm2) / gross_mm2
    return _OpenedSection(
        gross_width=width,
        gross_area=gross,
        hole_area=None,
        net_area=definition.net_area,
        hole_fraction=fraction,
        governing_fastener_ids=(),
        missing=(),
    )


def _open_section(
    assessment: MetalJointAssessmentInput,
    definition: NetSectionDefinition,
    thickness: Quantity,
    loads: dict[str, FastenerShearLoad],
) -> _OpenedSection:
    if definition.geometry is NetSectionGeometry.STRAIGHT_ROW:
        return _straight_section(assessment, definition, thickness)
    if definition.geometry is NetSectionGeometry.STAGGERED_PATHS:
        return _staggered_section(assessment, definition, thickness, loads)
    return _authored_section(definition, thickness)


def _apply_ligament(opened: _OpenedSection) -> _OpenedSection:
    if opened.hole_area is None or opened.gross_area is None:
        return opened
    hole_mm2 = opened.hole_area.convert_to("mm**2").value
    gross_mm2 = opened.gross_area.convert_to("mm**2").value
    if hole_mm2 >= gross_mm2:
        return _OpenedSection(
            opened.gross_width,
            opened.gross_area,
            opened.hole_area,
            None,
            opened.hole_fraction,
            opened.governing_fastener_ids,
            (*opened.missing, "net_section_no_ligament"),
        )
    net = _derived_area(
        gross_mm2 - hole_mm2,
        min(opened.gross_area.confidence, opened.hole_area.confidence),
        f"{_METHOD_TRACE}; net area is gross area minus the governing hole area",
    )
    return _OpenedSection(
        opened.gross_width,
        opened.gross_area,
        opened.hole_area,
        net,
        opened.hole_fraction,
        opened.governing_fastener_ids,
        opened.missing,
    )


def _reduction_factor(
    definition: NetSectionDefinition,
    hole_fraction: float | None,
) -> tuple[float | None, tuple[str, ...]]:
    if definition.reduction_source is NetSectionReductionSource.AUTHORED:
        if definition.reduction_factor is None:
            raise InvalidAssessmentError(
                "MISSING_REDUCTION_FACTOR",
                "an authored reduction source requires reduction_factor.",
            )
        return definition.reduction_factor, ()
    if hole_fraction is None:
        return None, ("net_section_hole_fraction",)
    factor = ecss_reduction_factor(definition.reduction_source, hole_fraction)
    if factor is None:
        return None, ("kr_outside_ecss_curve",)
    return factor, ()


def _allowable_load(factor: float, ftu: Quantity, net_area: Quantity) -> Quantity:
    return Quantity(
        value=(
            factor * ftu.convert_to("MPa").value * net_area.convert_to("mm**2").value
        ),
        unit="N",
        provenance=Provenance.DERIVED,
        confidence=min(ftu.confidence, net_area.confidence),
        source=f"{_METHOD_TRACE}; ultimate net-section load is K_R times Ftu times A_net",
    )


def _assess_layer(
    assessment: MetalJointAssessmentInput,
    layer: StackLayerDefinition,
    layer_index: int,
    loads: dict[str, FastenerShearLoad],
    settings: AssessmentSettings,
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
    configuration: JointConfiguration,
) -> NetSectionResult:
    definition = _definition_for_layer(assessment, layer.layer_id)
    if definition is None:
        return _result(
            layer.layer_id,
            _build_check(
                layer.layer_id,
                applicability=AssessmentApplicability.APPLICABLE,
                applicability_basis=configuration.value,
                evaluation=AssessmentEvaluation.NOT_EVALUATED,
                missing_inputs=("net_section_geometry",),
                sources=(),
                warnings=(),
            ),
            configuration=configuration,
            thickness=layer.thickness,
        )
    opened = _apply_ligament(
        _open_section(assessment, definition, layer.thickness, loads)
    )
    factor, factor_missing = _reduction_factor(definition, opened.hole_fraction)
    resolved = _resolve_ftu(assessment, layer.layer_id, settings, snapshots)
    share = layer_bearing_share(configuration, layer_index, len(assessment.stack_layers))
    tension = _tension_quantity(definition, assessment, loads, share)
    missing = tuple(
        sorted(
            set(
                opened.missing
                + factor_missing
                + resolved.missing
                + ((_MISSING_TENSION,) if tension is None else ())
            )
        )
    )
    if (
        missing
        or factor is None
        or resolved.ftu is None
        or opened.net_area is None
        or tension is None
    ):
        return _result(
            layer.layer_id,
            _build_check(
                layer.layer_id,
                applicability=AssessmentApplicability.APPLICABLE,
                applicability_basis=configuration.value,
                evaluation=AssessmentEvaluation.NOT_EVALUATED,
                missing_inputs=missing,
                sources=(),
                warnings=(),
            ),
            configuration=configuration,
            geometry=definition.geometry,
            thickness=layer.thickness,
            gross_width=opened.gross_width,
            gross_area=opened.gross_area,
            hole_area=opened.hole_area,
            net_area=opened.net_area,
            hole_fraction=opened.hole_fraction,
            governing_fastener_ids=opened.governing_fastener_ids,
            tension_source=definition.tension_source,
            tension_load=tension,
            reduction_source=definition.reduction_source,
        )
    allowable = _allowable_load(factor, resolved.ftu, opened.net_area)
    tension_n = tension.convert_to("N").value
    zero_demand = tension_n == 0.0
    reserve_factor = None if zero_demand else allowable.convert_to("N").value / tension_n
    if zero_demand or (reserve_factor is not None and reserve_factor >= 1.0):
        evaluation = AssessmentEvaluation.PASS
    else:
        evaluation = AssessmentEvaluation.FAIL
    sources: list[AssessmentSource] = [ECSS_NET_SECTION_SOURCE]
    if definition.reduction_source is not NetSectionReductionSource.AUTHORED:
        sources.append(ECSS_NET_SECTION_KR_SOURCE)
    if resolved.source is not None:
        _cite(sources, resolved.source)
    warnings = (_ZERO_TENSION_LOAD,) if zero_demand else ()
    return _result(
        layer.layer_id,
        _build_check(
            layer.layer_id,
            applicability=AssessmentApplicability.APPLICABLE,
            applicability_basis=configuration.value,
            evaluation=evaluation,
            missing_inputs=(),
            sources=tuple(sources),
            warnings=warnings,
        ),
        configuration=configuration,
        geometry=definition.geometry,
        thickness=layer.thickness,
        gross_width=opened.gross_width,
        gross_area=opened.gross_area,
        hole_area=opened.hole_area,
        net_area=opened.net_area,
        hole_fraction=opened.hole_fraction,
        governing_fastener_ids=opened.governing_fastener_ids,
        tension_source=definition.tension_source,
        tension_load=tension,
        reduction_source=definition.reduction_source,
        reduction_factor=factor,
        ftu=resolved.ftu,
        ftu_allowable_ids=resolved.allowable_ids,
        allowable_load=allowable,
        reserve_factor=reserve_factor,
    )


def assess_net_section(
    assessment: MetalJointAssessmentInput,
    settings: AssessmentSettings,
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
    loads: tuple[FastenerShearLoad, ...],
) -> tuple[NetSectionResult, ...]:
    """Assess every stack layer. Do not default a missing net-section record.

    Order is stack-layer order. This function does not look at
    ``check_set``. ``loads`` must name exactly the assessment fasteners,
    each once. A stack with no derived configuration returns one
    out-of-scope result per layer.
    """

    checked_assessment = _require_assessment(assessment)
    checked_settings = _require_settings(settings)
    checked_snapshots = _require_snapshots(snapshots)
    load_by_id = _index_loads(checked_assessment, loads)
    derivation = derive_joint_configuration(checked_assessment)
    results: list[NetSectionResult] = []
    for layer_index, layer in enumerate(checked_assessment.stack_layers):
        if derivation.configuration is None:
            if derivation.gap is None:
                raise InvalidAssessmentError(
                    "INCONSISTENT_CONFIGURATION_DERIVATION",
                    "a missing joint configuration requires a named gap.",
                )
            results.append(
                _blank_result(layer.layer_id, applicability_basis=derivation.gap.value)
            )
            continue
        results.append(
            _assess_layer(
                checked_assessment,
                layer,
                layer_index,
                load_by_id,
                checked_settings,
                checked_snapshots,
                derivation.configuration,
            )
        )
    return tuple(results)
