"""Checks of a preloaded bolted joint at limit load and at tightening.

Sources: NASA-STD-5020B and ECSS-E-HB-32-23A Rev.1, both public. This is not
a verification to CSN EN 17976 or VDI 2230 and takes nothing from them.

Five checks per fastener that states a ``BoltPreloadDefinition``:

* separation, NASA Eq. 19 with a required residual clamp (ECSS 7.8.1);
* slip of the clamped surfaces, NASA Eq. 86, each bolt on its own;
* bolt yield under load, NASA Eq. 15 to 18;
* crushing under the head and the nut, ECSS 7.11.1 and 7.11.2;
* yield during tightening, tension with torsion, ECSS 6.5.1 to 6.5.7.

Authored loads are ultimate. The limit load is the authored load divided by
``ultimate_to_limit_ratio``. Preload is never multiplied by a load factor or
by a combination factor. ``n*phi`` is not used in separation: a value that is
safe for the bolt force is unsafe there (NASA appendix A.11).

The reserve factor is the multiplier of the applied load that reaches the
limit. Tightening has no applied load, so its factor is yield strength over
equivalent stress.

Validity: one through bolt with a nut, tension along its axis, all-metal
clamped parts, linear behaviour. Prying, bolt bending, thread engagement,
inserts and a fatigue verdict are outside.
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
    JointConfiguration,
)
from jointbution.core.assessment.fastener_shear import FastenerShearLoad, index_fastener_loads
from jointbution.core.assessment.fastener_tension import (
    index_axial_loads,
    preloaded_tension_limit,
    tension_capacity,
)
from jointbution.core.assessment.matching import (
    AllowableMatchRequest,
    JointConfigurationDerivation,
    derive_joint_configuration,
    match_allowable,
)
from jointbution.core.assessment.preload import (
    UNTESTED_FRICTION_LIMIT,
    BoltPreloadDefinition,
    PreloadBounds,
    PreloadedJointSettings,
    PreloadMethod,
    ScatterBasis,
    preload_bounds,
    tightening_conditions,
)
from jointbution.core.assessment.settings import AssessmentSettings
from jointbution.core.assessment.snapshot import EmbeddedAllowableSnapshot
from jointbution.core.assessment.source import AssessmentSource
from jointbution.core.assessment.topology import (
    FastenerAssessmentDefinition,
    MetalJointAssessmentInput,
)
from jointbution.core.enums import Provenance
from jointbution.core.errors import InvalidAssessmentError
from jointbution.core.loads.axial import FastenerAxialLoad
from jointbution.core.quantities import Quantity

PRELOADED_JOINT_METHOD_REVISION = "1"
PRELOADED_JOINT_METHOD_IDS = {
    AssessmentCheckKind.JOINT_SEPARATION: "nasa_std_5020b_joint_separation",
    AssessmentCheckKind.JOINT_SLIP: "nasa_std_5020b_joint_slip",
    AssessmentCheckKind.BOLT_YIELD: "nasa_std_5020b_bolt_yield",
    AssessmentCheckKind.UNDER_HEAD_CRUSHING: "ecss_32_23a_under_head_crushing",
    AssessmentCheckKind.BOLT_TIGHTENING: "ecss_32_23a_bolt_tightening",
}

NOT_REQUIRED = "not_required_by_author"
_THREADED = "preloaded_threaded_fastener"
_ZERO_LOAD = "ZERO_LIMIT_LOAD"
_NO_RESERVE = "PRELOAD_LEAVES_NO_RESERVE"
_SCATTER = "SEPARATION_CRITICAL_NEEDS_TESTED_SCATTER"
_CRITERION_OPEN = "ANOTHER_CRITERION_NOT_EVALUATED"
_RELAXATION = "RELAXATION_BELOW_5_PERCENT"
_FAYING_SURFACES = "RELAXATION_MORE_FAYING_SURFACES"
_FITTING = "FITTING_FACTOR_BELOW_1_15"
_FRICTION_LIMIT = "faying_friction_above_untested_limit"
# Absorbs the rounding of a strength product that equals the preload.
_REL_TOL = 1.0e-9
# A ratio this close to one is one, whatever unit the inputs came in.
_UNITY_TOL = 1.0e-12
_YIELD_MODES = {
    "separation_before_rupture": "separation_before_yield",
    "rupture_before_separation": "yield_before_separation",
}

_NOT_EN = "This is not a verification to CSN EN 17976 or VDI 2230."
NASA_STD_5020B_PRELOAD_SOURCE = AssessmentSource(
    source_id="NASA-STD-5020B-preloaded-joint",
    title=(
        "NASA-STD-5020B Requirements for Threaded Fastening Systems in "
        "Spaceflight Hardware"
    ),
    revision="B",
    locator=(
        "sections 4.2.2, 4.3.1 (Eq. 1 to 4), 4.4.2 (Eq. 15 to 18), 4.4.3 (Eq. 19), "
        "4.4.6 and appendix A.10 (Eq. 86)"
    ),
    public_url="https://standards.nasa.gov/standard/NASA/NASA-STD-5020",
    scope="Preload bounds, separation, slip and yield of a preloaded bolt at limit load.",
    limitations=(
        _NOT_EN,
        "Every bolt is assessed alone; bolts do not share slip resistance.",
        "A separation-critical joint needs preload scatter from tests (Table 3).",
        "Prying, bolt bending and a fatigue verdict are not included.",
    ),
)
ECSS_PRELOADED_JOINT_SOURCE = AssessmentSource(
    source_id="ECSS-E-HB-32-23A-preloaded-joint",
    title="ECSS-E-HB-32-23A Rev.1 Threaded fasteners handbook",
    revision="Rev.1",
    locator=(
        "sections 6.3.2 (Eq. 6.3.9 to 6.3.15), 6.5 (Eq. 6.5.1 to 6.5.7), "
        "7.8 and 7.11 (Eq. 7.11.1 and 7.11.2)"
    ),
    public_url=(
        "https://ecss.nl/hbstms/ecss-e-hb-32-23a-rev-1-threaded-fasteners-"
        "handbook-6-february-2023/"
    ),
    scope="Preload from torque, stress during tightening and crushing under the head.",
    limitations=(
        _NOT_EN,
        "Torsion uses the elastic section modulus of the tensile stress area, also for "
        "a shank wider than the thread.",
        "Metric or unified thread form and a flat bearing face under the head.",
    ),
)

_REQUIRED_FLAG = {
    AssessmentCheckKind.JOINT_SEPARATION: "require_separation",
    AssessmentCheckKind.JOINT_SLIP: "require_slip",
    AssessmentCheckKind.BOLT_YIELD: "require_yield",
    AssessmentCheckKind.UNDER_HEAD_CRUSHING: "require_crushing",
    AssessmentCheckKind.BOLT_TIGHTENING: "require_tightening",
}


@dataclass(frozen=True, slots=True)
class PreloadedBoltResult:
    """One check of one preloaded bolt.

    ``demand`` and ``capacity`` are forces, or stresses for tightening. Their
    ratio is the reserve factor. ``location`` is the crushed stack layer.
    ``stress_amplitude`` is informative and carries no verdict. ``open_inputs``
    names what another criterion of a failed check still needs.
    """

    fastener_id: str
    check: AssessmentCheck
    preload_max: Quantity | None = None
    preload_min: Quantity | None = None
    demand: Quantity | None = None
    capacity: Quantity | None = None
    reserve_factor: float | None = None
    mode: str | None = None
    location: str | None = None
    strength_ids: tuple[str, ...] = ()
    stress_amplitude: Quantity | None = None
    open_inputs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        kind = self.check.kind
        if (
            kind not in PRELOADED_JOINT_METHOD_IDS
            or self.check.subject_id != self.fastener_id
            or self.check.check_id != f"{kind.value}:{self.fastener_id}"
        ):
            raise InvalidAssessmentError(
                "INCONSISTENT_PRELOADED_BOLT",
                "the check must be a preloaded-joint check of this fastener.",
            )
        evaluated = self.check.evaluation is not AssessmentEvaluation.NOT_EVALUATED
        if evaluated != (self.capacity is not None):
            raise InvalidAssessmentError(
                "INCONSISTENT_PRELOADED_BOLT",
                "a capacity is present exactly when the check was evaluated.",
            )
        if self.reserve_factor is None:
            if self.check.evaluation is AssessmentEvaluation.FAIL:
                raise InvalidAssessmentError(
                    "INCONSISTENT_PRELOADED_BOLT", "a failed check has a reserve factor."
                )
            return
        passed = self.reserve_factor >= 1.0
        if self.check.evaluation is not (
            AssessmentEvaluation.PASS if passed else AssessmentEvaluation.FAIL
        ):
            raise InvalidAssessmentError(
                "INCONSISTENT_PRELOADED_BOLT",
                "the evaluation must follow the reserve factor.",
            )


@dataclass(frozen=True, slots=True)
class _Bolt:
    """Everything one bolt brings to its five checks."""

    fastener: FastenerAssessmentDefinition
    preload: BoltPreloadDefinition
    bounds: PreloadBounds
    tension: Quantity | None
    tension_missing: tuple[str, ...]
    load_warnings: tuple[str, ...]
    shear: Quantity
    joint: PreloadedJointSettings
    assessment: MetalJointAssessmentInput
    settings: AssessmentSettings
    snapshots: tuple[EmbeddedAllowableSnapshot, ...]


@dataclass(frozen=True, slots=True)
class _Ratio:
    """Capacity over demand of one criterion. ``None`` is not known yet."""

    capacity: Quantity | None
    demand: Quantity | None
    missing: tuple[str, ...]
    source: AssessmentSource
    claims: tuple[AllowableDefinition, ...] = ()
    warnings: tuple[str, ...] = ()
    mode: str | None = None
    location: str | None = None

    @property
    def exhausted(self) -> bool:
        """No load is left to add. This fails whatever else is missing."""

        return self.capacity is not None and self.capacity.value <= 0.0

    @property
    def reserve_factor(self) -> float | None:
        if self.exhausted:
            return 0.0
        if self.missing or self.capacity is None or self.demand is None:
            return None
        if self.demand.value == 0.0:
            return None
        ratio = self.capacity.value / self.demand.value
        return 1.0 if abs(ratio - 1.0) <= _UNITY_TOL else ratio


def _derived(value: float, unit: str, name: str, *inputs: Quantity | None) -> Quantity:
    confidence = min((item.confidence for item in inputs if item is not None), default=1.0)
    return Quantity(value, unit, Provenance.DERIVED, confidence, name)


def _strength(
    bolt: _Bolt,
    subject_kind: AllowableSubjectKind,
    subject_id: str,
    property_name: AllowableProperty,
    label: str,
) -> tuple[AllowableDefinition | None, tuple[str, ...]]:
    """The sourced claim, or what keeps it from being chosen.

    Bearing strengths of a member come in several edge-distance ratios. Under
    the head no ratio selects between them, so the lowest one is used.
    """

    match = match_allowable(
        AllowableMatchRequest(subject_kind, subject_id, property_name),
        bolt.assessment,
        bolt.settings,
        bolt.snapshots,
    )
    usable = match.status is AllowableMatchStatus.MATCHED or (
        subject_kind is AllowableSubjectKind.MEMBER_LAYER
        and match.status is AllowableMatchStatus.AMBIGUOUS
    )
    if not usable:
        return None, (f"{label}:{match.status.value}",)
    wanted = {(item.snapshot_id, item.allowable_id) for item in match.matched}
    claims = [
        claim
        for snapshot in bolt.snapshots
        for claim in snapshot.allowables
        if (snapshot.snapshot_id, claim.allowable_id) in wanted
    ]
    return min(claims, key=lambda item: item.value.convert_to("MPa").value), ()


def _limit_load(
    bolt: _Bolt, factor: float | None, factor_name: str
) -> tuple[float | None, tuple[str, ...]]:
    """What multiplies an authored ultimate force into ``FF*FS*limit force``."""

    ratio = bolt.joint.ultimate_to_limit_ratio
    fitting = bolt.joint.fitting_factor
    missing = tuple(
        name
        for name, value in (
            ("ultimate_to_limit_ratio", ratio),
            ("fitting_factor", fitting),
            (factor_name, factor),
        )
        if value is None
    )
    if ratio is None or fitting is None or factor is None:
        return None, missing
    return fitting * factor / ratio, ()


def _factored_tension(
    bolt: _Bolt, factor: float | None, factor_name: str
) -> tuple[Quantity | None, tuple[str, ...]]:
    scale, missing = _limit_load(bolt, factor, factor_name)
    if bolt.tension is None:
        return None, (*missing, *bolt.tension_missing)
    if scale is None:
        return None, missing
    tension = bolt.tension.convert_to("N")
    return (
        _derived(tension.value * scale, "N", "FF*FS*limit tension of one bolt", tension),
        (),
    )


def _loss_warnings(bolt: _Bolt) -> tuple[str, ...]:
    """Loss assumptions that are milder than NASA-STD-5020B section 4.3."""

    found: list[str] = []
    relaxation = bolt.preload.relaxation_fraction
    if relaxation is not None and relaxation < 0.05:
        found.append(_RELAXATION)
    if len(bolt.assessment.shear_planes) > 1:
        found.append(_FAYING_SURFACES)
    return tuple(found)


def _separation(bolt: _Bolt) -> _Ratio:
    demand, missing = _factored_tension(
        bolt, bolt.joint.separation_factor, "separation_factor"
    )
    minimum, clamp = bolt.bounds.minimum, bolt.preload.required_clamp
    gaps = [*missing, *bolt.bounds.missing_minimum]
    capacity = None
    if clamp is None:
        gaps.append("required_clamp")
    elif minimum is not None:
        left = minimum.value - clamp.convert_to("N").value
        capacity = _derived(
            0.0 if left <= minimum.value * _REL_TOL else left,
            "N",
            "minimum preload less the required clamp",
            minimum,
            clamp,
        )
    warnings = _loss_warnings(bolt)
    if bolt.preload.scatter_basis in {ScatterBasis.LUBRICATED, ScatterBasis.DRY}:
        warnings = (*warnings, _SCATTER)
    return _Ratio(
        capacity, demand, tuple(gaps), NASA_STD_5020B_PRELOAD_SOURCE, warnings=warnings
    )


def _slip(bolt: _Bolt, configuration: JointConfiguration) -> _Ratio:
    """Friction works at limit load only. No ultimate check may use this."""

    scale, missing = _limit_load(bolt, bolt.joint.slip_factor, "slip_factor")
    gaps = [*missing, *bolt.bounds.missing_minimum]
    friction = bolt.preload.faying_friction
    if friction is None:
        gaps.append("faying_friction")
    else:
        limit = UNTESTED_FRICTION_LIMIT.get(bolt.preload.faying_surface)
        if limit is not None and friction > limit:
            gaps.append(_FRICTION_LIMIT)
            friction = None
    if bolt.tension is None:
        gaps.extend(bolt.tension_missing)
    capacity = demand = None
    if friction is not None and bolt.bounds.minimum is not None:
        capacity = _derived(
            friction * bolt.bounds.minimum.value,
            "N",
            "friction force of one faying surface",
            bolt.bounds.minimum,
        )
    if friction is not None and scale is not None and bolt.tension is not None:
        # One faying surface carries half of the shear only in a stack that the
        # program derived as symmetric double shear.
        share = 1.0 if configuration is JointConfiguration.SINGLE_SHEAR else 0.5
        shear = bolt.shear.convert_to("N")
        tension = bolt.tension.convert_to("N")
        demand = _derived(
            scale * (share * shear.value + friction * tension.value),
            "N",
            "FF*FS*(limit shear of one surface + friction times limit tension)",
            shear,
            tension,
        )
    return _Ratio(
        capacity,
        demand,
        tuple(gaps),
        NASA_STD_5020B_PRELOAD_SOURCE,
        warnings=_loss_warnings(bolt),
    )


def _load_that_reaches(
    bolt: _Bolt, strength: Quantity, name: str
) -> tuple[Quantity | None, str | None, tuple[str, ...]]:
    """Applied tension at which the bolt force reaches ``strength``.

    Until separation the bolt takes ``n*phi`` of the applied load on top of
    the maximum preload; after it the whole load. Same relation as NASA Eq. 6
    to 11 and 15 to 18.
    """

    maximum = bolt.bounds.maximum
    if maximum is None:
        return None, None, bolt.bounds.missing_maximum
    if maximum.value >= strength.value * (1.0 - _REL_TOL):
        return _derived(0.0, "N", name, strength, maximum), None, ()
    fraction = bolt.fastener.joint_load_fraction
    if maximum.value > 0.0 and fraction is None:
        return None, None, ("joint_load_fraction",)
    limit = preloaded_tension_limit(strength.value, maximum.value, fraction)
    return _derived(limit.limit_load_n, "N", name, strength, maximum), limit.mode, ()


def _yield_strength(
    bolt: _Bolt,
) -> tuple[Quantity | None, tuple[AllowableDefinition, ...], tuple[str, ...]]:
    """``Pty-allow`` of NASA Eq. 18: a rated tension capacity times Fty/Ftu.

    Without a rating it is Fty times the tensile area. That product must not
    replace a rating, which may be lower because of the head or the nut.
    """

    identifier = bolt.fastener.fastener_id
    fty, missing = _strength(
        bolt,
        AllowableSubjectKind.FASTENER,
        identifier,
        AllowableProperty.FTY,
        "fastener_fty",
    )
    rating = tension_capacity(
        bolt.fastener, bolt.assessment, bolt.settings, bolt.snapshots
    )
    conflict = tuple(
        item for item in rating.missing if item.startswith("tension_capacity:")
    )
    if conflict:
        return None, (), (*missing, *conflict)
    if rating.load is not None and rating.claim is not None and not rating.from_area:
        ftu, ftu_missing = _strength(
            bolt,
            AllowableSubjectKind.FASTENER,
            identifier,
            AllowableProperty.FTU,
            "fastener_ftu",
        )
        if fty is None or ftu is None:
            return None, (), (*missing, *ftu_missing)
        share = fty.value.convert_to("MPa").value / ftu.value.convert_to("MPa").value
        strength = _derived(
            rating.load.value * share,
            "N",
            "Pty-allow is the rated tension capacity times Fty/Ftu",
            rating.load,
            fty.value,
            ftu.value,
        )
        return strength, (rating.claim, fty, ftu), ()
    area = bolt.fastener.thread_tensile_area
    if area is None:
        missing = (*missing, "thread_tensile_area")
    if fty is None or area is None:
        return None, (), missing
    strength = _derived(
        fty.value.convert_to("MPa").value * area.convert_to("mm**2").value,
        "N",
        "Pty-allow is Fty times the authored tensile area",
        fty.value,
        area,
    )
    return strength, (fty,), ()


def _bolt_yield(bolt: _Bolt) -> _Ratio:
    demand, missing = _factored_tension(bolt, bolt.joint.yield_factor, "yield_factor")
    strength, claims, strength_missing = _yield_strength(bolt)
    capacity, mode = None, None
    if strength is None:
        preload_missing = bolt.bounds.missing_maximum
    else:
        capacity, mode, preload_missing = _load_that_reaches(
            bolt, strength, "applied tension at bolt yield"
        )
    return _Ratio(
        capacity,
        demand,
        (*missing, *strength_missing, *preload_missing),
        NASA_STD_5020B_PRELOAD_SOURCE,
        claims=claims,
        mode=None if mode is None else _YIELD_MODES[mode],
    )


def _crushing(bolt: _Bolt) -> tuple[_Ratio, ...]:
    """Yield and ultimate crushing of the part under the head and the nut.

    The ultimate criterion uses the authored load as it is, like every other
    ultimate check of this program.
    """

    limit_demand, limit_missing = _factored_tension(
        bolt, bolt.joint.yield_factor, "yield_factor"
    )
    ultimate = None if bolt.tension is None else bolt.tension.convert_to("N")
    area = bolt.preload.smallest_bearing_area
    layers = bolt.assessment.stack_layers
    ratios: list[_Ratio] = []
    for layer in (layers[0], layers[-1]):
        for property_name, label, demand, missing in (
            (AllowableProperty.FBRY, "fbry", limit_demand, limit_missing),
            (AllowableProperty.FBRU, "fbru", ultimate, bolt.tension_missing),
        ):
            claim, strength_missing = _strength(
                bolt,
                AllowableSubjectKind.MEMBER_LAYER,
                layer.layer_id,
                property_name,
                label,
            )
            gaps = [*missing, *strength_missing]
            if area is None:
                gaps.append("smallest_bearing_area")
            capacity = None
            if claim is not None and area is not None:
                strength = _derived(
                    claim.value.convert_to("MPa").value * area.convert_to("mm**2").value,
                    "N",
                    "bearing strength times the area under the head",
                    claim.value,
                    area,
                )
                capacity, _, preload_missing = _load_that_reaches(
                    bolt, strength, "applied tension at crushing under the head"
                )
                gaps.extend(preload_missing)
            else:
                gaps.extend(bolt.bounds.missing_maximum)
            ratios.append(
                _Ratio(
                    capacity,
                    demand,
                    tuple(gaps),
                    ECSS_PRELOADED_JOINT_SOURCE,
                    claims=() if claim is None else (claim,),
                    mode=label,
                    location=layer.layer_id,
                )
            )
    return tuple(ratios)


def _tightening(bolt: _Bolt) -> _Ratio:
    """Largest equivalent stress of tension and thread torque while tightening."""

    preload = bolt.preload
    claim, strength_missing = _strength(
        bolt,
        AllowableSubjectKind.FASTENER,
        bolt.fastener.fastener_id,
        AllowableProperty.FTY,
        "fastener_fty",
    )
    gaps = list(strength_missing)
    area = bolt.fastener.thread_tensile_area
    if area is None:
        gaps.append("thread_tensile_area")
    demand, mode = None, None
    if preload.method is not PreloadMethod.TIGHTENING_TORQUE:
        gaps.append("tightening_torque")
    else:
        conditions, missing = tightening_conditions(preload)
        gaps.extend(missing)
        if conditions and area is not None:
            area_mm2 = area.convert_to("mm**2").value
            stress_diameter = math.sqrt(4.0 * area_mm2 / math.pi)
            modulus = math.pi * stress_diameter**3 / 16.0
            stress, mode = max(
                (
                    math.sqrt(
                        (item.force_n / area_mm2) ** 2
                        + 3.0 * (item.shank_torque_nmm / modulus) ** 2
                    ),
                    item.name,
                )
                for item in conditions
            )
            demand = _derived(
                stress, "MPa", "equivalent stress during tightening", area, preload.torque
            )
    return _Ratio(
        None if claim is None else claim.value.convert_to("MPa"),
        demand,
        tuple(gaps),
        ECSS_PRELOADED_JOINT_SOURCE,
        claims=() if claim is None else (claim,),
        mode=mode,
    )


def _stress_amplitude(bolt: _Bolt) -> Quantity | None:
    """ECSS 7.13.1 for a tension that varies between zero and the limit load.

    Valid while the joint stays closed at minimum preload.
    """

    ratio = bolt.joint.ultimate_to_limit_ratio
    fraction = bolt.fastener.joint_load_fraction
    area, minimum = bolt.fastener.thread_tensile_area, bolt.bounds.minimum
    if ratio is None or fraction is None or area is None or minimum is None:
        return None
    if bolt.tension is None:
        return None
    limit_n = bolt.tension.convert_to("N").value / ratio
    if limit_n > minimum.value:
        return None
    return _derived(
        fraction * limit_n / (2.0 * area.convert_to("mm**2").value),
        "MPa",
        "ECSS-E-HB-32-23A Rev.1 Eq. 7.13.1; information only",
        bolt.tension,
        area,
        minimum,
    )


def _cited(ratios: tuple[_Ratio, ...], torque_preload: bool) -> tuple[AssessmentSource, ...]:
    """Method first, then the preload method, then each strength claim once."""

    sources = [ratios[0].source, NASA_STD_5020B_PRELOAD_SOURCE]
    if torque_preload:
        sources.append(ECSS_PRELOADED_JOINT_SOURCE)
    sources.extend(claim.source for ratio in ratios for claim in ratio.claims)
    found: dict[str, AssessmentSource] = {}
    for source in sources:
        if found.setdefault(source.source_id, source) != source:
            raise InvalidAssessmentError(
                "DUPLICATE_SOURCE_ID",
                f"source_id {source.source_id!r} cites two different documents.",
            )
    return tuple(found.values())


def _not_evaluated(
    bolt: _Bolt,
    kind: AssessmentCheckKind,
    *,
    required: bool,
    applicability: AssessmentApplicability,
    basis: str,
    missing: tuple[str, ...] = (),
    warnings: tuple[str, ...] = (),
) -> PreloadedBoltResult:
    identifier = bolt.fastener.fastener_id
    return PreloadedBoltResult(
        identifier,
        AssessmentCheck(
            check_id=f"{kind.value}:{identifier}",
            kind=kind,
            subject_id=identifier,
            required=required,
            applicability=applicability,
            applicability_basis=basis,
            evaluation=AssessmentEvaluation.NOT_EVALUATED,
            missing_inputs=missing,
            warnings=warnings,
        ),
        preload_max=bolt.bounds.maximum,
        preload_min=bolt.bounds.minimum,
    )


def _result(
    bolt: _Bolt, kind: AssessmentCheckKind, ratios: tuple[_Ratio, ...]
) -> PreloadedBoltResult:
    """The lowest ratio governs. A missing input stops a pass, but it does not
    hide a criterion that already fails."""

    exhausted = [item for item in ratios if item.exhausted]
    loaded = [item for item in ratios if item.reserve_factor is not None]
    failing = [item for item in loaded if (item.reserve_factor or 0.0) < 1.0]
    missing = tuple(sorted({name for item in ratios for name in item.missing}))
    uses_load = kind is not AssessmentCheckKind.BOLT_TIGHTENING
    warnings = list(bolt.load_warnings) if uses_load else []
    warnings.extend(name for item in ratios[:1] for name in item.warnings)
    fitting = bolt.joint.fitting_factor
    if uses_load and fitting is not None and fitting < 1.15:
        warnings.append(_FITTING)
    if missing and not failing:
        return _not_evaluated(
            bolt,
            kind,
            required=True,
            applicability=AssessmentApplicability.APPLICABLE,
            basis=_THREADED,
            missing=missing,
            warnings=tuple(warnings),
        )
    if missing:
        warnings.append(_CRITERION_OPEN)
    if exhausted:
        governing = exhausted[0]
        warnings.append(_NO_RESERVE)
    elif loaded:
        governing = min(loaded, key=lambda item: item.reserve_factor or 0.0)
    else:
        governing = ratios[0]
        warnings.append(_ZERO_LOAD)
    reserve_factor = governing.reserve_factor
    if reserve_factor is not None and not math.isfinite(reserve_factor):
        raise InvalidAssessmentError(
            "NON_FINITE_RESERVE_FACTOR",
            "the applied load is too small for a finite reserve factor.",
        )
    passed = reserve_factor is None or reserve_factor >= 1.0
    identifier = bolt.fastener.fastener_id
    return PreloadedBoltResult(
        identifier,
        AssessmentCheck(
            check_id=f"{kind.value}:{identifier}",
            kind=kind,
            subject_id=identifier,
            required=True,
            applicability=AssessmentApplicability.APPLICABLE,
            applicability_basis=_THREADED,
            evaluation=AssessmentEvaluation.PASS if passed else AssessmentEvaluation.FAIL,
            method_id=PRELOADED_JOINT_METHOD_IDS[kind],
            method_revision=PRELOADED_JOINT_METHOD_REVISION,
            sources=_cited(ratios, bolt.preload.method is PreloadMethod.TIGHTENING_TORQUE),
            warnings=tuple(warnings),
        ),
        preload_max=bolt.bounds.maximum,
        preload_min=bolt.bounds.minimum,
        demand=governing.demand,
        capacity=governing.capacity,
        reserve_factor=reserve_factor,
        mode=governing.mode,
        location=governing.location,
        strength_ids=tuple(item.allowable_id for item in governing.claims),
        stress_amplitude=(
            _stress_amplitude(bolt) if kind is AssessmentCheckKind.BOLT_YIELD else None
        ),
        open_inputs=missing,
    )


def _assess_bolt(
    bolt: _Bolt, stack: JointConfigurationDerivation
) -> tuple[PreloadedBoltResult, ...]:
    results: list[PreloadedBoltResult] = []
    for kind, flag in _REQUIRED_FLAG.items():
        if not getattr(bolt.joint, flag):
            results.append(
                _not_evaluated(
                    bolt,
                    kind,
                    required=False,
                    applicability=AssessmentApplicability.OUT_OF_SCOPE,
                    basis=NOT_REQUIRED,
                )
            )
        elif kind is AssessmentCheckKind.JOINT_SEPARATION:
            results.append(_result(bolt, kind, (_separation(bolt),)))
        elif kind is AssessmentCheckKind.JOINT_SLIP:
            if stack.configuration is None:
                gap = "unknown_stack" if stack.gap is None else stack.gap.value
                results.append(
                    _not_evaluated(
                        bolt,
                        kind,
                        required=True,
                        applicability=AssessmentApplicability.OUT_OF_SCOPE,
                        basis=gap,
                    )
                )
            else:
                results.append(_result(bolt, kind, (_slip(bolt, stack.configuration),)))
        elif kind is AssessmentCheckKind.BOLT_YIELD:
            results.append(_result(bolt, kind, (_bolt_yield(bolt),)))
        elif kind is AssessmentCheckKind.UNDER_HEAD_CRUSHING:
            results.append(_result(bolt, kind, _crushing(bolt)))
        else:
            results.append(_result(bolt, kind, (_tightening(bolt),)))
    return tuple(results)


def assess_preloaded_bolts(
    assessment: MetalJointAssessmentInput,
    settings: AssessmentSettings,
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
    loads: tuple[FastenerShearLoad, ...],
    axial_loads: tuple[FastenerAxialLoad, ...],
) -> tuple[PreloadedBoltResult, ...]:
    """Five checks of every fastener with a preload block, in authored order."""

    axial = index_axial_loads(assessment, axial_loads)
    shear = index_fastener_loads(assessment, loads)
    stack = derive_joint_configuration(assessment)
    results: list[PreloadedBoltResult] = []
    for fastener in assessment.fasteners:
        if fastener.preload is None:
            continue
        load = axial[fastener.fastener_id]
        results.extend(
            _assess_bolt(
                _Bolt(
                    fastener=fastener,
                    preload=fastener.preload,
                    bounds=preload_bounds(fastener.preload),
                    tension=load.tension,
                    tension_missing=load.missing,
                    load_warnings=load.warnings,
                    shear=shear[fastener.fastener_id].resultant,
                    joint=assessment.preloaded_joint,
                    assessment=assessment,
                    settings=settings,
                    snapshots=snapshots,
                ),
                stack,
            )
        )
    return tuple(results)
