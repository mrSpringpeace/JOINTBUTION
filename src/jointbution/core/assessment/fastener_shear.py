"""Ultimate fastener shear per shear plane.

NASA-STD-5020B, Requirements for Threaded Fastening Systems in Spaceflight
Hardware, revision B, section 4.4.1 "Ultimate Design Loads", Eq. 12 and
Eq. 13 (PDF pages 28-29). Public landing page:
https://standards.nasa.gov/standard/NASA/NASA-STD-5020

Eq. 12, threads not in the shear plane: the allowable ultimate shear load
of one shear plane is pi*D^2*F_su/4. Eq. 13, threads in the shear plane:
F_su*A_m. D is the nominal shank diameter. A_m is the authored minimum
minor-diameter area. F_su is the allowable ultimate shear strength.

Eq. 14 (a margin that applies a fitting factor and a factor of safety to a
limit load) is not this method. Owner decision of 2026-10-26: authored
loads are already ultimate, and the reserve factor is the allowable load
divided by the shear-plane load. No factor of safety, fitting factor or
other load multiplier is applied. PASS when that ratio is greater than or
equal to one, including exact equality.

The equal split of a symmetric double-shear resultant is the owner's
assumption for a configuration that derive_joint_configuration has already
classified as symmetric. It is not an equilibrium solution of an asymmetric
stack. An asymmetric stack stays out of scope and is not split.

Rivets use the shank form with the nominal diameter. That is the classical
area formula. NASA-STD-5020B covers threaded fasteners only.

Range of validity: one ultimate resultant per fastener; single shear or
symmetric double shear; F_su only from match_allowable; A_m never estimated.
Bearing, net section, edge shear-out, tension and interaction are not
computed here. The check does not feed forces back into distribution.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from jointbution.core.assessment._validation import (
    require_bool,
    require_nonblank,
    require_tuple_of,
    require_unique_ids,
)
from jointbution.core.assessment.check import AssessmentCheck
from jointbution.core.assessment.enums import (
    AllowableMatchStatus,
    AllowableProperty,
    AllowableSubjectKind,
    AssessmentApplicability,
    AssessmentCheckKind,
    AssessmentEvaluation,
    JointConfiguration,
    JointConfigurationGap,
)
from jointbution.core.assessment.matching import (
    AllowableMatch,
    AllowableMatchRequest,
    derive_joint_configuration,
    match_allowable,
)
from jointbution.core.assessment.settings import AssessmentSettings
from jointbution.core.assessment.snapshot import EmbeddedAllowableSnapshot
from jointbution.core.assessment.source import AssessmentSource
from jointbution.core.assessment.summary import AssessmentSummary, summarize_assessment
from jointbution.core.assessment.topology import (
    FastenerAssessmentDefinition,
    MetalJointAssessmentInput,
)
from jointbution.core.enums import FastenerKind, Provenance
from jointbution.core.errors import InvalidAssessmentError, InvalidQuantityError
from jointbution.core.quantities import Quantity

FASTENER_SHEAR_METHOD_ID = "nasa_std_5020b_fastener_shear"
FASTENER_SHEAR_METHOD_REVISION = "1"

NASA_STD_5020B_SHEAR_SOURCE = AssessmentSource(
    source_id="NASA-STD-5020B-4.4.1",
    title=(
        "NASA-STD-5020B Requirements for Threaded Fastening Systems in "
        "Spaceflight Hardware"
    ),
    revision="B",
    locator="section 4.4.1, Eq. 12 and Eq. 13 (PDF pages 28-29)",
    public_url="https://standards.nasa.gov/standard/NASA/NASA-STD-5020",
    scope=(
        "Allowable ultimate shear load per shear plane of a threaded "
        "fastener: shank pi*D^2*Fsu/4, thread Fsu*Am."
    ),
    limitations=(
        (
            "Authored loads are ultimate; no factor of safety or fitting "
            "factor is applied (owner decision 2026-10-26)."
        ),
        (
            "Rivets use the same area-times-Fsu form with nominal shank "
            "diameter as the classical area formula; NASA-STD-5020B covers "
            "threaded fasteners only."
        ),
        (
            "Fsu comes only from an embedded sourced allowable matched by "
            "match_allowable; no default."
        ),
    ),
)

_METHOD_TRACE = f"{FASTENER_SHEAR_METHOD_ID} revision {FASTENER_SHEAR_METHOD_REVISION}"
_ZERO_SHEAR_LOAD = "ZERO_SHEAR_LOAD"
_RIVET_OWNER_CLASSIC_METHOD = "RIVET_OWNER_CLASSIC_METHOD"
_THREAD_MINOR_AREA = "thread_minor_area"


def _fsu_missing_input(status: AllowableMatchStatus) -> str:
    return f"fsu_allowable:{status.value}"


def _optional_load_quantity(
    value: object,
    *,
    field: str,
    target_unit: str,
    type_code: str,
    dimension_code: str,
) -> Quantity | None:
    if value is None:
        return None
    if not isinstance(value, Quantity):
        raise InvalidAssessmentError(
            type_code,
            f"{field} must be a Quantity or None, not {type(value).__name__}.",
        )
    try:
        value.convert_to(target_unit)
    except InvalidQuantityError as exc:
        raise InvalidAssessmentError(
            dimension_code,
            f"{field} must be finite and convertible to {target_unit}.",
        ) from exc
    return value


@dataclass(frozen=True, slots=True)
class FastenerShearLoad:
    """Ultimate shear resultant of one fastener, in a force unit.

    Zero is a real demand and is accepted. A negative value is not a sign
    convention: the resultant magnitude has no direction left to reverse.

    ``qx`` and ``qy`` are the in-plane components of that resultant. They
    are both present or both absent. When present, each is a force and
    ``hypot(qx, qy)`` agrees with the resultant to the stated tolerance.
    ``x`` and ``y`` are the fastener coordinates in the joint plane. They
    are both present or both absent, and a coordinate may be negative.
    Fastener shear does not read the four optional fields. Callers that
    pass only the resultant stay valid.
    """

    fastener_id: str
    resultant: Quantity
    qx: Quantity | None = None
    qy: Quantity | None = None
    x: Quantity | None = None
    y: Quantity | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "fastener_id",
            require_nonblank(
                self.fastener_id,
                field="fastener_id",
                code="INVALID_FASTENER_ID",
            ),
        )
        if not isinstance(self.resultant, Quantity):
            raise InvalidAssessmentError(
                "INVALID_RESULTANT",
                "resultant must be a Quantity, not "
                f"{type(self.resultant).__name__}.",
            )
        try:
            resultant_n = self.resultant.convert_to("N")
        except InvalidQuantityError as exc:
            raise InvalidAssessmentError(
                "INVALID_RESULTANT_DIMENSION",
                "resultant must be finite and convertible to N.",
            ) from exc
        if resultant_n.value < 0.0:
            raise InvalidAssessmentError(
                "NEGATIVE_SHEAR_LOAD",
                "resultant must be greater than or equal to zero; the shear "
                "resultant is a magnitude.",
            )
        qx = _optional_load_quantity(
            self.qx,
            field="qx",
            target_unit="N",
            type_code="INVALID_LOAD_COMPONENT",
            dimension_code="INVALID_LOAD_COMPONENT_DIMENSION",
        )
        qy = _optional_load_quantity(
            self.qy,
            field="qy",
            target_unit="N",
            type_code="INVALID_LOAD_COMPONENT",
            dimension_code="INVALID_LOAD_COMPONENT_DIMENSION",
        )
        if (qx is None) != (qy is None):
            raise InvalidAssessmentError(
                "INCOMPLETE_LOAD_COMPONENTS",
                "qx and qy must both be present or both be absent.",
            )
        if qx is not None and qy is not None:
            difference_n = abs(
                math.hypot(qx.convert_to("N").value, qy.convert_to("N").value)
                - resultant_n.value
            )
            tolerance_n = 1e-9 * max(1.0, resultant_n.value)
            if difference_n > tolerance_n:
                raise InvalidAssessmentError(
                    "INCONSISTENT_LOAD_COMPONENTS",
                    "hypot(qx, qy) must agree with the resultant in newtons "
                    "within 1e-9 times max(1, resultant).",
                )
        x_coordinate = _optional_load_quantity(
            self.x,
            field="x",
            target_unit="mm",
            type_code="INVALID_FASTENER_POSITION",
            dimension_code="INVALID_FASTENER_POSITION_DIMENSION",
        )
        y_coordinate = _optional_load_quantity(
            self.y,
            field="y",
            target_unit="mm",
            type_code="INVALID_FASTENER_POSITION",
            dimension_code="INVALID_FASTENER_POSITION_DIMENSION",
        )
        if (x_coordinate is None) != (y_coordinate is None):
            raise InvalidAssessmentError(
                "INCOMPLETE_FASTENER_POSITION",
                "x and y must both be present or both be absent.",
            )
        object.__setattr__(self, "qx", qx)
        object.__setattr__(self, "qy", qy)
        object.__setattr__(self, "x", x_coordinate)
        object.__setattr__(self, "y", y_coordinate)


def _optional_quantity(
    value: object,
    *,
    field: str,
    target_unit: str,
    type_code: str,
    dimension_code: str,
) -> Quantity | None:
    if value is None:
        return None
    if not isinstance(value, Quantity):
        raise InvalidAssessmentError(
            type_code,
            f"{field} must be a Quantity or None, not {type(value).__name__}.",
        )
    try:
        value.convert_to(target_unit)
    except InvalidQuantityError as exc:
        raise InvalidAssessmentError(
            dimension_code,
            f"{field} must be finite and convertible to {target_unit}.",
        ) from exc
    return value


def _require_ratio(value: object, *, field: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, float):
        raise InvalidAssessmentError(
            "INVALID_RESERVE_FACTOR",
            f"{field} must be a float or None, not {type(value).__name__}.",
        )
    if not math.isfinite(value):
        raise InvalidAssessmentError(
            "NON_FINITE_RESERVE_FACTOR",
            f"{field} must be finite; an unlimited ratio is not reported.",
        )
    if value < 0.0:
        raise InvalidAssessmentError(
            "NEGATIVE_RESERVE_FACTOR",
            f"{field} must be greater than or equal to zero.",
        )
    return value


@dataclass(frozen=True, slots=True)
class FastenerShearPlaneResult:
    """One shear plane. Numeric fields stay None when they were not computed.

    ``fsu`` is the matched allowable value object, unconverted. ``shear_area``
    for a shank plane is derived in mm**2. For a thread plane it is the
    authored ``thread_minor_area`` object, which may still carry the author's
    unit. ``allowable_load`` is always expressed in N with provenance
    DERIVED when it exists.
    """

    shear_plane_id: str
    thread_in_shear_plane: bool
    plane_load: Quantity | None
    shear_area: Quantity | None
    fsu: Quantity | None
    allowable_load: Quantity | None
    reserve_factor: float | None

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "shear_plane_id",
            require_nonblank(
                self.shear_plane_id,
                field="shear_plane_id",
                code="INVALID_SHEAR_PLANE_ID",
            ),
        )
        object.__setattr__(
            self,
            "thread_in_shear_plane",
            require_bool(self.thread_in_shear_plane, field="thread_in_shear_plane"),
        )
        plane_load = _optional_quantity(
            self.plane_load,
            field="plane_load",
            target_unit="N",
            type_code="INVALID_PLANE_LOAD",
            dimension_code="INVALID_PLANE_LOAD_DIMENSION",
        )
        if plane_load is not None and plane_load.convert_to("N").value < 0.0:
            raise InvalidAssessmentError(
                "NEGATIVE_PLANE_LOAD",
                "plane_load must be greater than or equal to zero.",
            )
        shear_area = _optional_quantity(
            self.shear_area,
            field="shear_area",
            target_unit="mm**2",
            type_code="INVALID_SHEAR_AREA",
            dimension_code="INVALID_SHEAR_AREA_DIMENSION",
        )
        if shear_area is not None and shear_area.convert_to("mm**2").value <= 0.0:
            raise InvalidAssessmentError(
                "NON_POSITIVE_SHEAR_AREA",
                "shear_area must be strictly positive when it is known.",
            )
        fsu = _optional_quantity(
            self.fsu,
            field="fsu",
            target_unit="MPa",
            type_code="INVALID_FSU",
            dimension_code="INVALID_FSU_DIMENSION",
        )
        if fsu is not None and fsu.convert_to("MPa").value <= 0.0:
            raise InvalidAssessmentError(
                "NON_POSITIVE_FSU",
                "fsu must be strictly positive when a claim was matched.",
            )
        allowable_load = _optional_quantity(
            self.allowable_load,
            field="allowable_load",
            target_unit="N",
            type_code="INVALID_ALLOWABLE_LOAD",
            dimension_code="INVALID_ALLOWABLE_LOAD_DIMENSION",
        )
        if allowable_load is not None:
            if allowable_load.provenance is not Provenance.DERIVED:
                raise InvalidAssessmentError(
                    "ALLOWABLE_LOAD_NOT_DERIVED",
                    "allowable_load is Fsu times area and must have provenance "
                    "DERIVED.",
                )
            if allowable_load.convert_to("N").value <= 0.0:
                raise InvalidAssessmentError(
                    "NON_POSITIVE_ALLOWABLE_LOAD",
                    "allowable_load must be strictly positive when computed.",
                )
        reserve_factor = _require_ratio(self.reserve_factor, field="reserve_factor")
        _require_consistent_plane(
            plane_load=plane_load,
            shear_area=shear_area,
            fsu=fsu,
            allowable_load=allowable_load,
            reserve_factor=reserve_factor,
        )


def _require_consistent_plane(
    *,
    plane_load: Quantity | None,
    shear_area: Quantity | None,
    fsu: Quantity | None,
    allowable_load: Quantity | None,
    reserve_factor: float | None,
) -> None:
    # A fastener-level missing input can leave allowable_load empty even
    # when this plane already has a load, an area and a matched Fsu.
    if plane_load is None and (
        shear_area is not None
        or fsu is not None
        or allowable_load is not None
        or reserve_factor is not None
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_SHEAR_PLANE",
            "a plane without a load does not carry area, Fsu, allowable or "
            "a reserve factor.",
        )
    if allowable_load is None:
        if reserve_factor is not None:
            raise InvalidAssessmentError(
                "INCONSISTENT_SHEAR_PLANE",
                "reserve_factor requires an allowable load.",
            )
        return
    if shear_area is None or fsu is None or plane_load is None:
        raise InvalidAssessmentError(
            "INCONSISTENT_SHEAR_PLANE",
            "allowable_load requires a plane load, a shear area and Fsu.",
        )
    plane_n = plane_load.convert_to("N").value
    if plane_n == 0.0:
        if reserve_factor is not None:
            raise InvalidAssessmentError(
                "INCONSISTENT_SHEAR_PLANE",
                "a zero plane load does not produce an infinite reserve factor.",
            )
        return
    expected = allowable_load.convert_to("N").value / plane_n
    if reserve_factor != expected:
        raise InvalidAssessmentError(
            "INCONSISTENT_SHEAR_PLANE",
            "reserve_factor must equal allowable_load divided by plane_load "
            "in newtons, with no extra factor.",
        )


@dataclass(frozen=True, slots=True)
class FastenerShearResult:
    """One fastener. Planes stay in topology order. The governing plane is first on a tie."""

    fastener_id: str
    check: AssessmentCheck
    configuration: JointConfiguration | None
    fsu_match: AllowableMatch
    planes: tuple[FastenerShearPlaneResult, ...]
    governing_reserve_factor: float | None
    governing_shear_plane_id: str | None

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "fastener_id",
            require_nonblank(
                self.fastener_id,
                field="fastener_id",
                code="INVALID_FASTENER_ID",
            ),
        )
        if not isinstance(self.check, AssessmentCheck):
            raise InvalidAssessmentError(
                "INVALID_CHECK",
                "check must be an AssessmentCheck.",
            )
        if self.configuration is not None and not isinstance(
            self.configuration, JointConfiguration
        ):
            raise InvalidAssessmentError(
                "INVALID_CONFIGURATION",
                "configuration must be None or a JointConfiguration member.",
            )
        if not isinstance(self.fsu_match, AllowableMatch):
            raise InvalidAssessmentError(
                "INVALID_FSU_MATCH",
                "fsu_match must be an AllowableMatch.",
            )
        planes = require_tuple_of(
            self.planes,
            FastenerShearPlaneResult,
            field="planes",
            type_code="INVALID_SHEAR_PLANES",
        )
        if not planes:
            raise InvalidAssessmentError(
                "EMPTY_SHEAR_PLANES",
                "planes must contain the topology shear planes.",
            )
        object.__setattr__(self, "planes", planes)
        require_unique_ids(
            tuple(item.shear_plane_id for item in planes),
            field="planes",
            duplicate_code="DUPLICATE_SHEAR_PLANE_ID",
        )
        governing_reserve_factor = _require_ratio(
            self.governing_reserve_factor,
            field="governing_reserve_factor",
        )
        if self.governing_shear_plane_id is not None:
            object.__setattr__(
                self,
                "governing_shear_plane_id",
                require_nonblank(
                    self.governing_shear_plane_id,
                    field="governing_shear_plane_id",
                    code="INVALID_SHEAR_PLANE_ID",
                ),
            )
        _require_consistent_result(
            fastener_id=self.fastener_id,
            check=self.check,
            configuration=self.configuration,
            fsu_match=self.fsu_match,
            planes=planes,
            governing_reserve_factor=governing_reserve_factor,
            governing_shear_plane_id=self.governing_shear_plane_id,
        )


def _expected_governing(
    planes: tuple[FastenerShearPlaneResult, ...],
) -> tuple[float, str] | None:
    chosen_ratio: float | None = None
    chosen_plane_id: str | None = None
    for plane in planes:
        ratio = plane.reserve_factor
        if ratio is None:
            continue
        if chosen_ratio is None or ratio < chosen_ratio:
            chosen_ratio = ratio
            chosen_plane_id = plane.shear_plane_id
    if chosen_ratio is None or chosen_plane_id is None:
        return None
    return chosen_ratio, chosen_plane_id


def _planes_are_all_zero(planes: tuple[FastenerShearPlaneResult, ...]) -> bool:
    for plane in planes:
        if plane.plane_load is None or plane.plane_load.convert_to("N").value != 0.0:
            return False
        if plane.allowable_load is None:
            return False
    return True


def _require_consistent_result(
    *,
    fastener_id: str,
    check: AssessmentCheck,
    configuration: JointConfiguration | None,
    fsu_match: AllowableMatch,
    planes: tuple[FastenerShearPlaneResult, ...],
    governing_reserve_factor: float | None,
    governing_shear_plane_id: str | None,
) -> None:
    if check.check_id != f"fastener_shear:{fastener_id}":
        raise InvalidAssessmentError(
            "INCONSISTENT_FASTENER_SHEAR_RESULT",
            "check_id must be fastener_shear:<fastener_id>.",
        )
    if check.kind is not AssessmentCheckKind.FASTENER_SHEAR:
        raise InvalidAssessmentError(
            "INCONSISTENT_FASTENER_SHEAR_RESULT",
            "check kind must be fastener_shear.",
        )
    if check.subject_id != fastener_id or not check.required:
        raise InvalidAssessmentError(
            "INCONSISTENT_FASTENER_SHEAR_RESULT",
            "the shear check is required and its subject is the fastener id.",
        )
    request = fsu_match.request
    if (
        request.subject_kind is not AllowableSubjectKind.FASTENER
        or request.subject_id != fastener_id
        or request.property is not AllowableProperty.FSU
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_FASTENER_SHEAR_RESULT",
            "fsu_match must request Fsu for this fastener.",
        )
    if check.missing_inputs != tuple(sorted(check.missing_inputs)):
        raise InvalidAssessmentError(
            "INCONSISTENT_FASTENER_SHEAR_RESULT",
            "missing_inputs must be unique and sorted.",
        )
    if (governing_reserve_factor is None) != (governing_shear_plane_id is None):
        raise InvalidAssessmentError(
            "INCONSISTENT_GOVERNING_PLANE",
            "governing reserve factor and governing plane id are both present "
            "or both absent.",
        )
    expected = _expected_governing(planes)
    if expected is None:
        if governing_reserve_factor is not None:
            raise InvalidAssessmentError(
                "INCONSISTENT_GOVERNING_PLANE",
                "governing values require at least one finite plane ratio.",
            )
    elif (governing_reserve_factor, governing_shear_plane_id) != expected:
        raise InvalidAssessmentError(
            "INCONSISTENT_GOVERNING_PLANE",
            "the governing plane is the minimum reserve factor, the first "
            "plane in topology order on a tie.",
        )
    evaluated = check.evaluation in {AssessmentEvaluation.PASS, AssessmentEvaluation.FAIL}
    if configuration is None:
        _require_out_of_scope(check, planes, governing_reserve_factor)
        return
    if check.applicability is not AssessmentApplicability.APPLICABLE:
        raise InvalidAssessmentError(
            "INCONSISTENT_FASTENER_SHEAR_RESULT",
            "a derived configuration is applicable.",
        )
    if check.applicability_basis != configuration.value:
        raise InvalidAssessmentError(
            "INCONSISTENT_FASTENER_SHEAR_RESULT",
            "applicability_basis must name the derived configuration.",
        )
    if any(plane.plane_load is None for plane in planes):
        raise InvalidAssessmentError(
            "INCONSISTENT_FASTENER_SHEAR_RESULT",
            "an in-scope plane reports its shear-plane load.",
        )
    _require_fsu_reporting(check, fsu_match, planes)
    _require_thread_area_reporting(check, planes)
    zero_demand = _planes_are_all_zero(planes)
    warning_present = _ZERO_SHEAR_LOAD in check.warnings
    if evaluated:
        _require_evaluated_identity(
            check,
            planes,
            governing_reserve_factor,
            zero_demand,
        )
    else:
        if check.evaluation is not AssessmentEvaluation.NOT_EVALUATED:
            raise InvalidAssessmentError(
                "INCONSISTENT_FASTENER_SHEAR_RESULT",
                "an in-scope shear check is evaluated or explicitly not evaluated.",
            )
        if check.method_id is not None or check.sources:
            raise InvalidAssessmentError(
                "INCONSISTENT_FASTENER_SHEAR_RESULT",
                "a not-evaluated shear check does not carry method identity.",
            )
        if any(plane.allowable_load is not None for plane in planes):
            raise InvalidAssessmentError(
                "INCONSISTENT_FASTENER_SHEAR_RESULT",
                "missing inputs leave allowable_load empty.",
            )
        if not check.missing_inputs:
            raise InvalidAssessmentError(
                "INCONSISTENT_FASTENER_SHEAR_RESULT",
                "an applicable not-evaluated shear check names a missing input.",
            )
    if warning_present != (evaluated and zero_demand):
        raise InvalidAssessmentError(
            "INCONSISTENT_FASTENER_SHEAR_RESULT",
            "ZERO_SHEAR_LOAD is reported only for an evaluated check whose "
            "every plane load is exactly zero.",
        )
    if zero_demand and check.evaluation is AssessmentEvaluation.FAIL:
        raise InvalidAssessmentError(
            "INCONSISTENT_FASTENER_SHEAR_RESULT",
            "zero demand against a positive capacity is not a failure.",
        )


def _require_out_of_scope(
    check: AssessmentCheck,
    planes: tuple[FastenerShearPlaneResult, ...],
    governing_reserve_factor: float | None,
) -> None:
    if check.applicability is not AssessmentApplicability.OUT_OF_SCOPE:
        raise InvalidAssessmentError(
            "INCONSISTENT_FASTENER_SHEAR_RESULT",
            "a missing configuration is out of scope.",
        )
    if check.evaluation is not AssessmentEvaluation.NOT_EVALUATED:
        raise InvalidAssessmentError(
            "INCONSISTENT_FASTENER_SHEAR_RESULT",
            "an out-of-scope configuration is not evaluated.",
        )
    if check.applicability_basis not in {item.value for item in JointConfigurationGap}:
        raise InvalidAssessmentError(
            "INCONSISTENT_FASTENER_SHEAR_RESULT",
            "applicability_basis must name the configuration gap.",
        )
    if check.method_id is not None or check.sources or check.missing_inputs:
        raise InvalidAssessmentError(
            "INCONSISTENT_FASTENER_SHEAR_RESULT",
            "an out-of-scope shear check has no method identity and no "
            "missing-input list.",
        )
    if governing_reserve_factor is not None:
        raise InvalidAssessmentError(
            "INCONSISTENT_FASTENER_SHEAR_RESULT",
            "an out-of-scope shear check has no governing reserve factor.",
        )
    for plane in planes:
        if (
            plane.plane_load is not None
            or plane.shear_area is not None
            or plane.fsu is not None
            or plane.allowable_load is not None
            or plane.reserve_factor is not None
        ):
            raise InvalidAssessmentError(
                "INCONSISTENT_FASTENER_SHEAR_RESULT",
                "an out-of-scope plane does not report a split load or a ratio.",
            )


def _require_fsu_reporting(
    check: AssessmentCheck,
    fsu_match: AllowableMatch,
    planes: tuple[FastenerShearPlaneResult, ...],
) -> None:
    token = _fsu_missing_input(fsu_match.status)
    if fsu_match.status is AllowableMatchStatus.MATCHED:
        if token in check.missing_inputs or any(plane.fsu is None for plane in planes):
            raise InvalidAssessmentError(
                "INCONSISTENT_FASTENER_SHEAR_RESULT",
                "a matched Fsu is reported on every in-scope plane and is not "
                "also a missing input.",
            )
        return
    if token not in check.missing_inputs or any(plane.fsu is not None for plane in planes):
        raise InvalidAssessmentError(
            "INCONSISTENT_FASTENER_SHEAR_RESULT",
            "an unmatched Fsu stays empty and is named fsu_allowable:<status>.",
        )


def _require_thread_area_reporting(
    check: AssessmentCheck,
    planes: tuple[FastenerShearPlaneResult, ...],
) -> None:
    missing_thread = any(
        plane.thread_in_shear_plane and plane.shear_area is None for plane in planes
    )
    if missing_thread != (_THREAD_MINOR_AREA in check.missing_inputs):
        raise InvalidAssessmentError(
            "INCONSISTENT_FASTENER_SHEAR_RESULT",
            "a threaded plane without A_m names thread_minor_area and does "
            "not invent an area.",
        )


def _require_evaluated_identity(
    check: AssessmentCheck,
    planes: tuple[FastenerShearPlaneResult, ...],
    governing_reserve_factor: float | None,
    zero_demand: bool,
) -> None:
    if (
        check.method_id != FASTENER_SHEAR_METHOD_ID
        or check.method_revision != FASTENER_SHEAR_METHOD_REVISION
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_FASTENER_SHEAR_RESULT",
            "an evaluated shear check uses nasa_std_5020b_fastener_shear revision 1.",
        )
    if not check.sources or check.sources[0] != NASA_STD_5020B_SHEAR_SOURCE:
        raise InvalidAssessmentError(
            "INCONSISTENT_FASTENER_SHEAR_RESULT",
            "an evaluated shear check cites the NASA-STD-5020B section 4.4.1 source.",
        )
    if any(
        plane.allowable_load is None or plane.shear_area is None or plane.fsu is None
        for plane in planes
    ):
        raise InvalidAssessmentError(
            "INCONSISTENT_FASTENER_SHEAR_RESULT",
            "an evaluated shear plane reports area, Fsu and allowable load.",
        )
    if check.missing_inputs:
        raise InvalidAssessmentError(
            "INCONSISTENT_FASTENER_SHEAR_RESULT",
            "an evaluated shear check has no missing inputs.",
        )
    if zero_demand:
        if (
            check.evaluation is not AssessmentEvaluation.PASS
            or governing_reserve_factor is not None
        ):
            raise InvalidAssessmentError(
                "INCONSISTENT_FASTENER_SHEAR_RESULT",
                "zero demand is a pass with no governing reserve factor.",
            )
        return
    if governing_reserve_factor is None:
        raise InvalidAssessmentError(
            "INCONSISTENT_FASTENER_SHEAR_RESULT",
            "a positive shear demand has a governing reserve factor.",
        )
    passed = governing_reserve_factor >= 1.0
    if passed != (check.evaluation is AssessmentEvaluation.PASS):
        raise InvalidAssessmentError(
            "INCONSISTENT_FASTENER_SHEAR_RESULT",
            "PASS is reserved for a governing reserve factor greater than or "
            "equal to one.",
        )


@dataclass(frozen=True, slots=True)
class FastenerShearAssessment:
    """Fastener-order results and the required-check summary.

    A report reads this summary. It does not compute the summary again.
    """

    results: tuple[FastenerShearResult, ...]
    summary: AssessmentSummary

    def __post_init__(self) -> None:
        results = require_tuple_of(
            self.results,
            FastenerShearResult,
            field="results",
            type_code="INVALID_FASTENER_SHEAR_RESULTS",
        )
        if not results:
            raise InvalidAssessmentError(
                "EMPTY_FASTENER_SHEAR_ASSESSMENT",
                "results must contain one shear result per assessment fastener.",
            )
        object.__setattr__(self, "results", results)
        require_unique_ids(
            tuple(item.fastener_id for item in results),
            field="results",
            duplicate_code="DUPLICATE_FASTENER_ID",
        )
        if not isinstance(self.summary, AssessmentSummary):
            raise InvalidAssessmentError(
                "INVALID_SUMMARY",
                "summary must be an AssessmentSummary.",
            )
        expected = summarize_assessment(tuple(item.check for item in results))
        if self.summary != expected:
            raise InvalidAssessmentError(
                "INCONSISTENT_FASTENER_SHEAR_SUMMARY",
                "summary must be summarize_assessment of the fastener shear checks.",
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


def _require_snapshots(
    value: object,
) -> tuple[EmbeddedAllowableSnapshot, ...]:
    if not isinstance(value, tuple):
        raise InvalidAssessmentError(
            "INVALID_SNAPSHOTS",
            "snapshots must be a tuple of EmbeddedAllowableSnapshot, not "
            f"{type(value).__name__}.",
        )
    items: list[EmbeddedAllowableSnapshot] = []
    for item in value:
        if not isinstance(item, EmbeddedAllowableSnapshot):
            raise InvalidAssessmentError(
                "INVALID_SNAPSHOTS",
                "each snapshots item must be an EmbeddedAllowableSnapshot.",
            )
        items.append(item)
    return tuple(items)


def index_fastener_loads(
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


def _shank_area(diameter: Quantity) -> Quantity:
    """Eq. 12 shank area from the nominal diameter, in mm**2.

    The diameter Quantity is not rewritten. Rivets use this same expression
    by the classical area formula; the check warning records that separately.
    """

    diameter_mm = diameter.convert_to("mm").value
    area_mm2 = math.pi * diameter_mm * diameter_mm / 4.0
    return Quantity(
        value=area_mm2,
        unit="mm**2",
        provenance=Provenance.DERIVED,
        confidence=diameter.confidence,
        source=f"{_METHOD_TRACE}; nominal shank area from diameter",
    )


def _plane_load(resultant: Quantity, configuration: JointConfiguration) -> Quantity:
    """Shear demand of one plane. Eq. 12 and Eq. 13 are per shear plane.

    Single shear carries the whole ultimate resultant. Symmetric double
    shear carries half of it on each plane. That split is the owner
    assumption and is reached only after the stack has been derived as
    symmetric.
    """

    resultant_n = resultant.convert_to("N")
    if configuration is JointConfiguration.SINGLE_SHEAR:
        return resultant_n
    return Quantity(
        value=resultant_n.value / 2.0,
        unit="N",
        provenance=Provenance.DERIVED,
        confidence=resultant_n.confidence,
        source=(
            f"{_METHOD_TRACE}; symmetric double-shear equal split of the "
            "ultimate resultant"
        ),
        warnings=resultant_n.warnings,
    )


def _allowable_load(fsu: Quantity, area: Quantity) -> Quantity:
    """Eq. 12 or Eq. 13 in canonical units.

    One megapascal is one newton per square millimetre, so the product of
    the canonical magnitudes is the allowable load in newtons. Fsu and an
    authored thread area stay on their own Quantity objects.
    """

    fsu_mpa = fsu.convert_to("MPa").value
    area_mm2 = area.convert_to("mm**2").value
    return Quantity(
        value=fsu_mpa * area_mm2,
        unit="N",
        provenance=Provenance.DERIVED,
        confidence=min(fsu.confidence, area.confidence),
        source=f"{_METHOD_TRACE}; ultimate shear load Fsu times shear area",
    )


def _reserve_factor(allowable_load: Quantity, plane_load: Quantity) -> float | None:
    """Allowable ultimate load divided by the plane load. No extra factor.

    A plane load of exactly zero has no finite ratio. The caller reports the
    positive capacity and a zero-demand warning instead of an infinity.
    """

    plane_n = plane_load.convert_to("N").value
    if plane_n == 0.0:
        return None
    return allowable_load.convert_to("N").value / plane_n


def _matched_definition(
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
    match: AllowableMatch,
) -> Quantity | None:
    if match.status is not AllowableMatchStatus.MATCHED:
        return None
    if len(match.matched) != 1:
        raise InvalidAssessmentError(
            "INCONSISTENT_MATCH_STATUS",
            "a matched Fsu result must contain exactly one allowable reference.",
        )
    reference = match.matched[0]
    for snapshot in snapshots:
        if snapshot.snapshot_id != reference.snapshot_id:
            continue
        for allowable in snapshot.allowables:
            if allowable.allowable_id != reference.allowable_id:
                continue
            if allowable.property is not AllowableProperty.FSU:
                raise InvalidAssessmentError(
                    "MISSING_MATCHED_ALLOWABLE",
                    f"matched allowable {reference.allowable_id!r} is not an Fsu claim.",
                )
            return allowable.value
    raise InvalidAssessmentError(
        "MISSING_MATCHED_ALLOWABLE",
        f"matched allowable {reference.allowable_id!r} is not in snapshot "
        f"{reference.snapshot_id!r}.",
    )


def _matched_source(
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
    match: AllowableMatch,
) -> AssessmentSource | None:
    if match.status is not AllowableMatchStatus.MATCHED:
        return None
    reference = match.matched[0]
    for snapshot in snapshots:
        if snapshot.snapshot_id != reference.snapshot_id:
            continue
        for allowable in snapshot.allowables:
            if allowable.allowable_id == reference.allowable_id:
                return allowable.source
    return None


def _check_sources(
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
    match: AllowableMatch,
) -> tuple[AssessmentSource, ...]:
    source = _matched_source(snapshots, match)
    if match.status is AllowableMatchStatus.MATCHED and source is None:
        reference = match.matched[0]
        raise InvalidAssessmentError(
            "MISSING_MATCHED_ALLOWABLE",
            f"matched allowable {reference.allowable_id!r} has no source in "
            f"snapshot {reference.snapshot_id!r}.",
        )
    if source is None or source.source_id == NASA_STD_5020B_SHEAR_SOURCE.source_id:
        return (NASA_STD_5020B_SHEAR_SOURCE,)
    return (NASA_STD_5020B_SHEAR_SOURCE, source)


def _warnings_for(fastener: FastenerAssessmentDefinition, *, zero_demand: bool) -> tuple[str, ...]:
    warnings: list[str] = []
    if fastener.kind is FastenerKind.RIVET:
        warnings.append(_RIVET_OWNER_CLASSIC_METHOD)
    if zero_demand:
        warnings.append(_ZERO_SHEAR_LOAD)
    return tuple(warnings)


def _blank_planes(
    fastener: FastenerAssessmentDefinition,
) -> tuple[FastenerShearPlaneResult, ...]:
    return tuple(
        FastenerShearPlaneResult(
            shear_plane_id=plane.shear_plane_id,
            thread_in_shear_plane=plane.thread_in_shear_plane,
            plane_load=None,
            shear_area=None,
            fsu=None,
            allowable_load=None,
            reserve_factor=None,
        )
        for plane in fastener.shear_planes
    )


def _collect_areas(
    fastener: FastenerAssessmentDefinition,
    missing: list[str],
) -> tuple[Quantity | None, ...]:
    areas: list[Quantity | None] = []
    for plane in fastener.shear_planes:
        if not plane.thread_in_shear_plane:
            areas.append(_shank_area(fastener.diameter))
            continue
        # Eq. 13 uses the authored minimum minor-diameter area. None is not zero.
        if fastener.thread_minor_area is None:
            missing.append(_THREAD_MINOR_AREA)
            areas.append(None)
            continue
        areas.append(fastener.thread_minor_area)
    return tuple(areas)


def _build_check(
    fastener: FastenerAssessmentDefinition,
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
        method_id = FASTENER_SHEAR_METHOD_ID
        method_revision = FASTENER_SHEAR_METHOD_REVISION
    return AssessmentCheck(
        check_id=f"fastener_shear:{fastener.fastener_id}",
        kind=AssessmentCheckKind.FASTENER_SHEAR,
        subject_id=fastener.fastener_id,
        required=True,
        applicability=applicability,
        applicability_basis=applicability_basis,
        evaluation=evaluation,
        method_id=method_id,
        method_revision=method_revision,
        sources=sources,
        missing_inputs=missing_inputs,
        warnings=_warnings_for(fastener, zero_demand=zero_demand),
    )


def _out_of_scope_result(
    fastener: FastenerAssessmentDefinition,
    *,
    gap: JointConfigurationGap,
    fsu_match: AllowableMatch,
) -> FastenerShearResult:
    return FastenerShearResult(
        fastener_id=fastener.fastener_id,
        check=_build_check(
            fastener,
            applicability=AssessmentApplicability.OUT_OF_SCOPE,
            applicability_basis=gap.value,
            evaluation=AssessmentEvaluation.NOT_EVALUATED,
            missing_inputs=(),
            sources=(),
            zero_demand=False,
        ),
        configuration=None,
        fsu_match=fsu_match,
        planes=_blank_planes(fastener),
        governing_reserve_factor=None,
        governing_shear_plane_id=None,
    )


def _in_scope_planes(
    fastener: FastenerAssessmentDefinition,
    *,
    plane_load: Quantity,
    areas: tuple[Quantity | None, ...],
    fsu: Quantity | None,
    blocked: bool,
) -> tuple[FastenerShearPlaneResult, ...]:
    planes: list[FastenerShearPlaneResult] = []
    for plane, area in zip(fastener.shear_planes, areas, strict=True):
        allowable_load: Quantity | None = None
        reserve_factor: float | None = None
        if not blocked and area is not None and fsu is not None:
            allowable_load = _allowable_load(fsu, area)
            reserve_factor = _reserve_factor(allowable_load, plane_load)
        planes.append(
            FastenerShearPlaneResult(
                shear_plane_id=plane.shear_plane_id,
                thread_in_shear_plane=plane.thread_in_shear_plane,
                plane_load=plane_load,
                shear_area=area,
                fsu=fsu,
                allowable_load=allowable_load,
                reserve_factor=reserve_factor,
            )
        )
    return tuple(planes)


def _governing_identity(
    planes: tuple[FastenerShearPlaneResult, ...],
) -> tuple[float, str]:
    expected = _expected_governing(planes)
    if expected is None:
        raise InvalidAssessmentError(
            "INCONSISTENT_FASTENER_SHEAR_RESULT",
            "a positive shear demand produced no reserve factor.",
        )
    return expected


def _in_scope_result(
    fastener: FastenerAssessmentDefinition,
    load: FastenerShearLoad,
    *,
    configuration: JointConfiguration,
    fsu_match: AllowableMatch,
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
) -> FastenerShearResult:
    missing: list[str] = []
    if fsu_match.status is not AllowableMatchStatus.MATCHED:
        missing.append(_fsu_missing_input(fsu_match.status))
    areas = _collect_areas(fastener, missing)
    missing_inputs = tuple(sorted(set(missing)))
    blocked = bool(missing_inputs)
    fsu = _matched_definition(snapshots, fsu_match)
    plane_load = _plane_load(load.resultant, configuration)
    planes = _in_scope_planes(
        fastener,
        plane_load=plane_load,
        areas=areas,
        fsu=fsu,
        blocked=blocked,
    )
    if blocked:
        return FastenerShearResult(
            fastener_id=fastener.fastener_id,
            check=_build_check(
                fastener,
                applicability=AssessmentApplicability.APPLICABLE,
                applicability_basis=configuration.value,
                evaluation=AssessmentEvaluation.NOT_EVALUATED,
                missing_inputs=missing_inputs,
                sources=(),
                zero_demand=False,
            ),
            configuration=configuration,
            fsu_match=fsu_match,
            planes=planes,
            governing_reserve_factor=None,
            governing_shear_plane_id=None,
        )
    # Every in-scope plane of this fastener receives this same demand.
    zero_demand = plane_load.convert_to("N").value == 0.0
    governing_ratio: float | None = None
    governing_plane_id: str | None = None
    if zero_demand:
        evaluation = AssessmentEvaluation.PASS
    else:
        governing_ratio, governing_plane_id = _governing_identity(planes)
        if governing_ratio >= 1.0:
            evaluation = AssessmentEvaluation.PASS
        else:
            evaluation = AssessmentEvaluation.FAIL
    return FastenerShearResult(
        fastener_id=fastener.fastener_id,
        check=_build_check(
            fastener,
            applicability=AssessmentApplicability.APPLICABLE,
            applicability_basis=configuration.value,
            evaluation=evaluation,
            missing_inputs=(),
            sources=_check_sources(snapshots, fsu_match),
            zero_demand=zero_demand,
        ),
        configuration=configuration,
        fsu_match=fsu_match,
        planes=planes,
        governing_reserve_factor=governing_ratio,
        governing_shear_plane_id=governing_plane_id,
    )


def _assess_one(
    assessment: MetalJointAssessmentInput,
    fastener: FastenerAssessmentDefinition,
    load: FastenerShearLoad,
    settings: AssessmentSettings,
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
    configuration: JointConfiguration | None,
    gap: JointConfigurationGap | None,
) -> FastenerShearResult:
    fsu_match = match_allowable(
        AllowableMatchRequest(
            subject_kind=AllowableSubjectKind.FASTENER,
            subject_id=fastener.fastener_id,
            property=AllowableProperty.FSU,
        ),
        assessment,
        settings,
        snapshots,
    )
    if configuration is None:
        if gap is None:
            raise InvalidAssessmentError(
                "INCONSISTENT_CONFIGURATION_DERIVATION",
                "a missing joint configuration requires a named gap.",
            )
        return _out_of_scope_result(fastener, gap=gap, fsu_match=fsu_match)
    return _in_scope_result(
        fastener,
        load,
        configuration=configuration,
        fsu_match=fsu_match,
        snapshots=snapshots,
    )


def assess_fastener_shear(
    assessment: MetalJointAssessmentInput,
    settings: AssessmentSettings,
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
    loads: tuple[FastenerShearLoad, ...],
) -> FastenerShearAssessment:
    """Assess every fastener in authored order. Do not default Fsu or A_m.

    ``loads`` must name exactly the assessment fasteners, each once. A force
    set from another group is ``FASTENER_LOAD_MISMATCH`` and is not assessed.
    """

    checked_assessment = _require_assessment(assessment)
    checked_settings = _require_settings(settings)
    checked_snapshots = _require_snapshots(snapshots)
    load_by_id = index_fastener_loads(checked_assessment, loads)
    derivation = derive_joint_configuration(checked_assessment)
    results = tuple(
        _assess_one(
            checked_assessment,
            fastener,
            load_by_id[fastener.fastener_id],
            checked_settings,
            checked_snapshots,
            derivation.configuration,
            derivation.gap,
        )
        for fastener in checked_assessment.fasteners
    )
    return FastenerShearAssessment(
        results=results,
        summary=summarize_assessment(tuple(item.check for item in results)),
    )
