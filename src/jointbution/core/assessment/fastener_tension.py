"""Ultimate tension of a preloaded threaded fastener.

Source: NASA-STD-5020B, section 4.4.1, Eq. 6 to Eq. 11 (PDF pages 27-28) and
section 4.4.5. Linear theory decides which happens first as the applied
tension grows from zero at maximum preload:

* separation, at ``P'sep = Pp-max / (1 - n*phi)`` (Eq. 11). The bolt then
  carries the applied load alone and the limit is ``Ptu-allow`` (Eq. 6);
* rupture, at ``P'tu = (Ptu-allow - Pp-max) / (n*phi)`` (Eq. 10). The limit
  is then ``P'tu`` (Eq. 7) and preload takes part of the capacity.

The authored tension is ultimate, so the fitting factor and factor of safety
of Eq. 6 and Eq. 7 are not applied again. The reserve factor is the number
that multiplies the applied tension until the limit is reached. Preload is
not multiplied. A maximum preload at or above ``Ptu-allow`` leaves nothing for
any applied tension, so it fails even when that tension is not stated.

``Ptu-allow`` is a sourced ``fastener_tension_capacity``. When the library
has none for this fastener, it is ``Ftu * A_t`` with the authored tensile
area, and the result says so. That product does not cover the nut, an insert
or the head. Validity: threaded fasteners; no prying, bolt bending, yield or
separation requirement is checked here.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from jointbution.core.assessment.allowable import AllowableDefinition
from jointbution.core.assessment.check import AssessmentCheck
from jointbution.core.assessment.enums import (
    AllowableMatchStatus,
    AllowableProperty,
    AllowableSubjectKind,
    AssessmentApplicability,
    AssessmentCheckKind,
    AssessmentEvaluation,
)
from jointbution.core.assessment.matching import AllowableMatchRequest, match_allowable
from jointbution.core.assessment.preload import preload_bounds
from jointbution.core.assessment.settings import AssessmentSettings
from jointbution.core.assessment.snapshot import EmbeddedAllowableSnapshot
from jointbution.core.assessment.source import AssessmentSource
from jointbution.core.assessment.topology import (
    FastenerAssessmentDefinition,
    MetalJointAssessmentInput,
)
from jointbution.core.enums import FastenerKind, Provenance
from jointbution.core.errors import InvalidAssessmentError
from jointbution.core.loads.axial import FastenerAxialLoad
from jointbution.core.quantities import Quantity

FASTENER_TENSION_METHOD_ID = "nasa_std_5020b_fastener_tension"
FASTENER_TENSION_METHOD_REVISION = "2"

SEPARATION_FIRST = "separation_before_rupture"
RUPTURE_FIRST = "rupture_before_separation"

_ZERO_TENSION_LOAD = "ZERO_TENSION_LOAD"
# Absorbs the rounding of Ftu * A_t when the preload equals the capacity.
_CAPACITY_REL_TOL = 1.0e-9
_PRELOAD_USES_CAPACITY = "PRELOAD_REACHES_TENSION_CAPACITY"
_CAPACITY_FROM_AREA = "TENSION_CAPACITY_FROM_FTU_AND_TENSILE_AREA"
_TRACE = f"{FASTENER_TENSION_METHOD_ID} revision {FASTENER_TENSION_METHOD_REVISION}"

NASA_STD_5020B_TENSION_SOURCE = AssessmentSource(
    source_id="NASA-STD-5020B-4.4.1-tension",
    title=(
        "NASA-STD-5020B Requirements for Threaded Fastening Systems in "
        "Spaceflight Hardware"
    ),
    revision="B",
    locator="section 4.4.1, Eq. 6 to Eq. 11, and section 4.4.5 (PDF pages 27-28, 34)",
    public_url="https://standards.nasa.gov/standard/NASA/NASA-STD-5020",
    scope=(
        "Ultimate tension of a preloaded threaded fastener with linear theory: "
        "separation before rupture or rupture before separation."
    ),
    limitations=(
        "Authored loads are ultimate; no factor of safety or fitting factor is applied.",
        "Prying, bolt bending, yield and design separation are not checked.",
        "Threaded fasteners only; a rivet in tension stays incomplete.",
    ),
)


@dataclass(frozen=True, slots=True)
class PreloadedTensionLimit:
    """Applied tension at the ultimate limit, in newtons, and its mode."""

    separation_load_n: float | None
    rupture_load_n: float | None
    limit_load_n: float
    mode: str


def preloaded_tension_limit(
    capacity_n: float,
    preload_n: float,
    load_fraction: float | None,
) -> PreloadedTensionLimit:
    """Eq. 6, 7, 10 and 11 without load factors.

    Zero preload means no clamping, so the bolt carries the applied load and
    ``n*phi`` is not needed. Both branches meet at ``Ptu-allow`` when the two
    events coincide, so the limit has no jump.
    """

    if preload_n == 0.0:
        return PreloadedTensionLimit(None, None, capacity_n, SEPARATION_FIRST)
    if load_fraction is None:
        raise InvalidAssessmentError(
            "MISSING_JOINT_LOAD_FRACTION",
            "a preloaded fastener requires n*phi.",
        )
    separation_n = preload_n / (1.0 - load_fraction)
    rupture_n = (capacity_n - preload_n) / load_fraction
    if separation_n < rupture_n:
        return PreloadedTensionLimit(separation_n, rupture_n, capacity_n, SEPARATION_FIRST)
    # Preload at or above capacity leaves nothing for an applied load.
    return PreloadedTensionLimit(
        separation_n, rupture_n, max(0.0, rupture_n), RUPTURE_FIRST
    )


@dataclass(frozen=True, slots=True)
class FastenerTensionResult:
    """One fastener's ultimate tension check. Absent numbers were not evaluated."""

    fastener_id: str
    check: AssessmentCheck
    tension: Quantity | None = None
    heel_axis_id: str | None = None
    tension_capacity: Quantity | None = None
    capacity_allowable_ids: tuple[str, ...] = ()
    preload_max: Quantity | None = None
    joint_load_fraction: float | None = None
    separation_load: Quantity | None = None
    rupture_load: Quantity | None = None
    allowable_load: Quantity | None = None
    mode: str | None = None
    reserve_factor: float | None = None

    def __post_init__(self) -> None:
        if (
            self.check.kind is not AssessmentCheckKind.FASTENER_TENSION
            or self.check.subject_id != self.fastener_id
        ):
            raise InvalidAssessmentError(
                "INCONSISTENT_FASTENER_TENSION",
                "the check must be the tension check of this fastener.",
            )
        evaluated = self.check.evaluation is not AssessmentEvaluation.NOT_EVALUATED
        if evaluated != (self.allowable_load is not None):
            raise InvalidAssessmentError(
                "INCONSISTENT_FASTENER_TENSION",
                "an allowable load is present exactly when the check was evaluated.",
            )
        if self.reserve_factor is not None:
            expected = (
                AssessmentEvaluation.PASS
                if self.reserve_factor >= 1.0
                else AssessmentEvaluation.FAIL
            )
            if self.check.evaluation is not expected:
                raise InvalidAssessmentError(
                    "INCONSISTENT_FASTENER_TENSION",
                    "the evaluation must follow the reserve factor.",
                )


def _newtons(value: float, confidence: float, source: str) -> Quantity:
    return Quantity(value, "N", Provenance.DERIVED, confidence, f"{_TRACE}; {source}")


def _claim(
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
    snapshot_id: str,
    allowable_id: str,
) -> AllowableDefinition:
    for snapshot in snapshots:
        if snapshot.snapshot_id == snapshot_id:
            for allowable in snapshot.allowables:
                if allowable.allowable_id == allowable_id:
                    return allowable
    raise InvalidAssessmentError(
        "MISSING_MATCHED_ALLOWABLE",
        f"matched allowable {allowable_id!r} is not in snapshot {snapshot_id!r}.",
    )


@dataclass(frozen=True, slots=True)
class _Capacity:
    load: Quantity | None
    claim: AllowableDefinition | None
    from_area: bool
    missing: tuple[str, ...]


def tension_capacity(
    fastener: FastenerAssessmentDefinition,
    assessment: MetalJointAssessmentInput,
    settings: AssessmentSettings,
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
) -> _Capacity:
    """Rated capacity first. The area product is used only when no rating fits.

    An ambiguous rating or a missing temperature is not bypassed by the
    product, because that would hide a library conflict.
    """

    rating = match_allowable(
        AllowableMatchRequest(
            subject_kind=AllowableSubjectKind.FASTENER,
            subject_id=fastener.fastener_id,
            property=AllowableProperty.TENSION_CAPACITY,
        ),
        assessment,
        settings,
        snapshots,
    )
    if rating.status is AllowableMatchStatus.MATCHED:
        reference = rating.matched[0]
        claim = _claim(snapshots, reference.snapshot_id, reference.allowable_id)
        return _Capacity(claim.value.convert_to("N"), claim, False, ())
    if rating.status is not AllowableMatchStatus.NO_MATCH:
        return _Capacity(None, None, False, (f"tension_capacity:{rating.status.value}",))
    ftu = match_allowable(
        AllowableMatchRequest(
            subject_kind=AllowableSubjectKind.FASTENER,
            subject_id=fastener.fastener_id,
            property=AllowableProperty.FTU,
        ),
        assessment,
        settings,
        snapshots,
    )
    missing: list[str] = []
    if ftu.status is not AllowableMatchStatus.MATCHED:
        missing.append(f"fastener_ftu:{ftu.status.value}")
    if fastener.thread_tensile_area is None:
        missing.append("thread_tensile_area")
    if missing or fastener.thread_tensile_area is None:
        return _Capacity(None, None, False, tuple(missing))
    reference = ftu.matched[0]
    claim = _claim(snapshots, reference.snapshot_id, reference.allowable_id)
    area = fastener.thread_tensile_area
    load = _newtons(
        claim.value.convert_to("MPa").value * area.convert_to("mm**2").value,
        min(claim.value.confidence, area.confidence),
        "Ptu-allow is Ftu times the authored tensile area",
    )
    return _Capacity(load, claim, True, ())


def _check(
    fastener_id: str,
    applicability: AssessmentApplicability,
    basis: str,
    evaluation: AssessmentEvaluation,
    missing: tuple[str, ...] = (),
    sources: tuple[AssessmentSource, ...] = (),
    warnings: tuple[str, ...] = (),
) -> AssessmentCheck:
    evaluated = evaluation is not AssessmentEvaluation.NOT_EVALUATED
    return AssessmentCheck(
        check_id=f"fastener_tension:{fastener_id}",
        kind=AssessmentCheckKind.FASTENER_TENSION,
        subject_id=fastener_id,
        required=True,
        applicability=applicability,
        applicability_basis=basis,
        evaluation=evaluation,
        method_id=FASTENER_TENSION_METHOD_ID if evaluated else None,
        method_revision=FASTENER_TENSION_METHOD_REVISION if evaluated else None,
        sources=sources,
        missing_inputs=missing,
        warnings=warnings,
    )


def _sources(claim: AllowableDefinition) -> tuple[AssessmentSource, ...]:
    if claim.source.source_id == NASA_STD_5020B_TENSION_SOURCE.source_id:
        return (NASA_STD_5020B_TENSION_SOURCE,)
    return (NASA_STD_5020B_TENSION_SOURCE, claim.source)


def _assess_one(
    fastener: FastenerAssessmentDefinition,
    axial: FastenerAxialLoad,
    assessment: MetalJointAssessmentInput,
    settings: AssessmentSettings,
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
) -> FastenerTensionResult:
    identifier = fastener.fastener_id
    tension_n = None if axial.tension is None else axial.tension.convert_to("N").value
    if fastener.kind is FastenerKind.RIVET:
        if tension_n == 0.0:
            return FastenerTensionResult(
                identifier,
                _check(
                    identifier,
                    AssessmentApplicability.NOT_APPLICABLE,
                    "rivet_without_tension",
                    AssessmentEvaluation.NOT_EVALUATED,
                    warnings=axial.warnings,
                ),
                tension=axial.tension,
                heel_axis_id=axial.heel_axis_id,
            )
        missing = axial.missing or ("rivet_tension_method",)
        return FastenerTensionResult(
            identifier,
            _check(
                identifier,
                AssessmentApplicability.APPLICABLE,
                "rivet_in_tension",
                AssessmentEvaluation.NOT_EVALUATED,
                missing=missing,
                warnings=axial.warnings,
            ),
            tension=axial.tension,
            heel_axis_id=axial.heel_axis_id,
        )
    capacity = tension_capacity(fastener, assessment, settings, snapshots)
    bounds = None if fastener.preload is None else preload_bounds(fastener.preload)
    preload = fastener.preload_max if bounds is None else bounds.maximum
    preload_n = None if preload is None else preload.convert_to("N").value
    gaps = [*axial.missing, *capacity.missing]
    if preload_n is None:
        gaps.extend(("preload_max",) if bounds is None else bounds.missing_maximum)
    elif preload_n > 0.0 and fastener.joint_load_fraction is None:
        gaps.append("joint_load_fraction")
    warnings = axial.warnings + ((_CAPACITY_FROM_AREA,) if capacity.from_area else ())
    capacity_ids = () if capacity.claim is None else (capacity.claim.allowable_id,)
    preload_uses_capacity = (
        capacity.load is not None
        and preload_n is not None
        and preload_n >= capacity.load.value * (1.0 - _CAPACITY_REL_TOL)
    )
    if preload_uses_capacity and capacity.load is not None and capacity.claim is not None:
        return FastenerTensionResult(
            identifier,
            _check(
                identifier,
                AssessmentApplicability.APPLICABLE,
                "threaded_fastener",
                AssessmentEvaluation.FAIL,
                sources=_sources(capacity.claim),
                warnings=(*warnings, _PRELOAD_USES_CAPACITY),
            ),
            tension=axial.tension,
            heel_axis_id=axial.heel_axis_id,
            tension_capacity=capacity.load,
            capacity_allowable_ids=capacity_ids,
            preload_max=preload,
            joint_load_fraction=fastener.joint_load_fraction,
            allowable_load=_newtons(
                0.0,
                min(capacity.load.confidence, 1.0 if preload is None else preload.confidence),
                "maximum preload reaches Ptu-allow",
            ),
            mode=RUPTURE_FIRST,
            reserve_factor=0.0,
        )
    if (
        gaps
        or axial.tension is None
        or tension_n is None
        or capacity.load is None
        or capacity.claim is None
        or preload is None
        or preload_n is None
    ):
        return FastenerTensionResult(
            identifier,
            _check(
                identifier,
                AssessmentApplicability.APPLICABLE,
                "threaded_fastener",
                AssessmentEvaluation.NOT_EVALUATED,
                missing=tuple(sorted(set(gaps))),
                warnings=warnings,
            ),
            tension=axial.tension,
            heel_axis_id=axial.heel_axis_id,
            tension_capacity=capacity.load,
            capacity_allowable_ids=capacity_ids,
            preload_max=preload,
            joint_load_fraction=fastener.joint_load_fraction,
        )
    limit = preloaded_tension_limit(
        capacity.load.value, preload_n, fastener.joint_load_fraction
    )
    if tension_n > 0.0:
        reserve_factor: float | None = limit.limit_load_n / tension_n
    elif limit.limit_load_n > 0.0:
        reserve_factor = None
        warnings = (*warnings, _ZERO_TENSION_LOAD)
    else:
        reserve_factor = 0.0
    if reserve_factor is not None and not math.isfinite(reserve_factor):
        raise InvalidAssessmentError(
            "NON_FINITE_RESERVE_FACTOR",
            "the applied tension is too small for a finite reserve factor.",
        )
    passed = reserve_factor is None or reserve_factor >= 1.0
    confidence = min(capacity.load.confidence, preload.confidence)
    return FastenerTensionResult(
        identifier,
        _check(
            identifier,
            AssessmentApplicability.APPLICABLE,
            "threaded_fastener",
            AssessmentEvaluation.PASS if passed else AssessmentEvaluation.FAIL,
            sources=_sources(capacity.claim),
            warnings=warnings,
        ),
        tension=axial.tension,
        heel_axis_id=axial.heel_axis_id,
        tension_capacity=capacity.load,
        capacity_allowable_ids=capacity_ids,
        preload_max=preload,
        joint_load_fraction=fastener.joint_load_fraction,
        separation_load=(
            None
            if limit.separation_load_n is None
            else _newtons(limit.separation_load_n, confidence, "P'sep of Eq. 11")
        ),
        rupture_load=(
            None
            if limit.rupture_load_n is None
            else _newtons(limit.rupture_load_n, confidence, "P'tu of Eq. 10")
        ),
        allowable_load=_newtons(
            limit.limit_load_n, confidence, f"applied tension limit, {limit.mode}"
        ),
        mode=limit.mode,
        reserve_factor=reserve_factor,
    )


def index_axial_loads(
    assessment: MetalJointAssessmentInput,
    axial_loads: tuple[FastenerAxialLoad, ...],
) -> dict[str, FastenerAxialLoad]:
    """Axial loads by fastener. They must name exactly the assessed fasteners."""

    indexed = {item.fastener_id: item for item in axial_loads}
    expected = {item.fastener_id for item in assessment.fasteners}
    if len(indexed) != len(axial_loads) or set(indexed) != expected:
        raise InvalidAssessmentError(
            "FASTENER_LOAD_MISMATCH",
            "axial loads must name exactly the assessment fasteners, each once.",
        )
    return indexed


def assess_fastener_tension(
    assessment: MetalJointAssessmentInput,
    settings: AssessmentSettings,
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
    axial_loads: tuple[FastenerAxialLoad, ...],
) -> tuple[FastenerTensionResult, ...]:
    """Assess every fastener in authored order for one simultaneous load set."""

    indexed = index_axial_loads(assessment, axial_loads)
    return tuple(
        _assess_one(fastener, indexed[fastener.fastener_id], assessment, settings, snapshots)
        for fastener in assessment.fasteners
    )
