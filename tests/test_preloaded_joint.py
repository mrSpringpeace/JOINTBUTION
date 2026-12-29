"""Anchors S16 to S20: preload bounds and the five checks of a preloaded bolt.

References: the worked example of ECSS-E-HB-32-23A Rev.1 section 7.14.1
(printed pages 103 and 104) for preload from torque, and a hand calculation
from NASA-STD-5020B Eq. 1 to 4, 15 to 19 and 86 for the rest. Both repeat in
imperial units.
"""

from __future__ import annotations

import math
from dataclasses import replace

import pytest

from jointbution.core import (
    AllowableBasis,
    AllowableDefinition,
    AllowableProperty,
    AssessmentApplicability,
    AssessmentCheckKind,
    AssessmentCompleteness,
    AssessmentEvaluation,
    BoltPreloadDefinition,
    FastenerKind,
    FastenerTensionDefinition,
    FayingSurface,
    InvalidAssessmentError,
    LoadCaseDefinition,
    LoadCombinationDefinition,
    LoadCombinationTerm,
    MaterialFamily,
    MemberDefinition,
    PreloadedBoltResult,
    PreloadedJointSettings,
    PreloadMethod,
    Quantity,
    QuantityRange,
    ScatterBasis,
    ShearPlaneDefinition,
    StackLayerDefinition,
    preload_bounds,
)
from jointbution.core.assessment.fastener_shear import FastenerShearLoad
from jointbution.core.assessment.preloaded_joint import assess_preloaded_bolts
from jointbution.core.loads.axial import FastenerAxialLoad
from jointbution.core.project import ProjectDocument
from jointbution.orchestration import assess_load_sets, solve_load_sets
from test_fastener_shear_orchestration import _document, _quantity

N_PER_LBF = 4.4482216152605
MM_PER_IN = 25.4

SEPARATION = AssessmentCheckKind.JOINT_SEPARATION
SLIP = AssessmentCheckKind.JOINT_SLIP
YIELD = AssessmentCheckKind.BOLT_YIELD
CRUSHING = AssessmentCheckKind.UNDER_HEAD_CRUSHING
TIGHTENING = AssessmentCheckKind.BOLT_TIGHTENING

UNIT_FACTORS = PreloadedJointSettings(
    ultimate_to_limit_ratio=1.5,
    fitting_factor=1.0,
    separation_factor=1.0,
    slip_factor=1.0,
    yield_factor=1.0,
)
_IMPERIAL = {
    "N": ("lbf", 1.0 / N_PER_LBF),
    "mm": ("in", 1.0 / MM_PER_IN),
    "mm**2": ("in**2", 1.0 / MM_PER_IN**2),
    "MPa": ("psi", MM_PER_IN**2 / N_PER_LBF),
    "N*mm": ("lbf*in", 1.0 / (N_PER_LBF * MM_PER_IN)),
}


def _q(value: float, unit: str, imperial: bool = False) -> Quantity:
    if not imperial:
        return _quantity(value, unit)
    name, factor = _IMPERIAL[unit]
    return _quantity(value * factor, name)


def _nominal(imperial: bool = False, **changes: object) -> BoltPreloadDefinition:
    """30 kN, scatter 0.25, torque 80 +/- 4 N*m, five percent relaxation."""

    fields: dict[str, object] = {
        "torque_tolerance": 0.05,
        "nominal_preload": _q(30000.0, "N", imperial),
        "preload_scatter": 0.25,
        "scatter_basis": ScatterBasis.LUBRICATED,
        "relaxation_fraction": 0.05,
        "creep_loss": _q(0.0, "N", imperial),
        "thermal_gain": _q(0.0, "N", imperial),
        "thermal_loss": _q(0.0, "N", imperial),
        "required_clamp": _q(0.0, "N", imperial),
        "smallest_bearing_area": _q(140.0, "mm**2", imperial),
        "faying_friction": 0.10,
        "faying_surface": FayingSurface.OTHER,
        **changes,
    }
    return BoltPreloadDefinition(PreloadMethod.NOMINAL_PRELOAD, **fields)  # type: ignore[arg-type]


def _torque(imperial: bool = False, **changes: object) -> BoltPreloadDefinition:
    """ECSS section 7.14.1: M6 x 1, applied torque 13.0 to 14.3 N*m."""

    fields: dict[str, object] = {
        "torque_tolerance": 0.65 / 13.65,
        "torque": _q(13650.0, "N*mm", imperial),
        "thread_pitch": _q(1.0, "mm", imperial),
        "pitch_diameter": _q(5.35048, "mm", imperial),
        "under_head_diameter": _q(8.25, "mm", imperial),
        "thread_friction_min": 0.086,
        "thread_friction_max": 0.176,
        "under_head_friction_min": 0.179,
        "under_head_friction_max": 0.296,
        "prevailing_torque_min": _q(400.0, "N*mm", imperial),
        "prevailing_torque_max": _q(2000.0, "N*mm", imperial),
        # The example states embedding as 764.7 N, not as a share of the minimum.
        "relaxation_fraction": 0.0,
        "creep_loss": _q(764.7, "N", imperial),
        "thermal_gain": _q(179.6, "N", imperial),
        "thermal_loss": _q(105.3, "N", imperial),
        "required_clamp": _q(0.0, "N", imperial),
        "smallest_bearing_area": _q(45.0, "mm**2", imperial),
        "faying_friction": 0.10,
        **changes,
    }
    return BoltPreloadDefinition(PreloadMethod.TIGHTENING_TORQUE, **fields)  # type: ignore[arg-type]


def _joint(
    preload: BoltPreloadDefinition,
    *,
    tension_n: float | None = 12000.0,
    shear_n: float = 1500.0,
    joint: PreloadedJointSettings = UNIT_FACTORS,
    imperial: bool = False,
    diameter: float = 12.0,
    area: float = 84.0,
    fty: float = 640.0,
    fraction: float | None = 0.2,
    fbr: tuple[float, float] = (700.0, 900.0),
    layers: int = 2,
    drop: tuple[AllowableProperty, ...] = (),
    rating_n: float | None = None,
) -> ProjectDocument:
    """One M12 bolt. Authored loads are ultimate: 1.5 times 8 kN and 1 kN."""

    base = _document(force_n=shear_n)
    assert base.assessment_input is not None
    template = base.embedded_library_snapshots[0].allowables[0]
    bolt_window = replace(template.applicability, diameter_range=None)
    claims: list[AllowableDefinition] = [template]
    for prop, value, basis in (
        (AllowableProperty.FTY, fty, AllowableBasis.YIELD),
        (AllowableProperty.FTU, 800.0, AllowableBasis.ULTIMATE),
    ):
        claims.append(
            replace(
                template,
                allowable_id=f"{prop.value}-bolt",
                property=prop,
                basis=basis,
                value=_q(value, "MPa", imperial),
                applicability=bolt_window,
            )
        )
    if rating_n is not None:
        claims.append(
            replace(
                claims[-1],
                allowable_id="rating-bolt",
                property=AllowableProperty.TENSION_CAPACITY,
                basis=AllowableBasis.SYSTEM,
                value=_q(rating_n, "N", imperial),
                applicability=replace(
                    bolt_window,
                    diameter_range=QuantityRange(_quantity(5.0, "mm"), _quantity(20.0, "mm")),
                ),
            )
        )
    members = base.assessment_input.members
    stack = base.assessment_input.stack_layers
    planes = base.assessment_input.shear_planes
    fastener = base.assessment_input.fasteners[0]
    if layers == 3:
        members = (*members, replace(members[0], member_id="M3"))
        stack = (*stack, StackLayerDefinition("L3", "M3", stack[0].thickness))
        planes = (*planes, ShearPlaneDefinition("P2", "L2", "L3"))
        fastener = replace(
            fastener,
            shear_planes=(
                *fastener.shear_planes,
                replace(fastener.shear_planes[0], shear_plane_id="P2"),
            ),
        )
    for member in {item.material_designation: item for item in members}.values():
        for prop, value, basis in (
            (AllowableProperty.FBRY, fbr[0], AllowableBasis.YIELD),
            (AllowableProperty.FBRU, fbr[1], AllowableBasis.ULTIMATE),
        ):
            for ratio, share in ((1.5, 1.0), (2.0, 1.2)):
                claims.append(
                    replace(
                        template,
                        allowable_id=f"{prop.value}-{member.material_designation}-{ratio}",
                        property=prop,
                        basis=basis,
                        value=_q(value * share, "MPa", imperial),
                        applicability=_member_window(template, member, ratio),
                    )
                )
    fastener = replace(
        fastener,
        diameter=_q(diameter, "mm", imperial),
        thread_tensile_area=_q(area, "mm**2", imperial),
        joint_load_fraction=fraction,
        preload=preload,
    )
    case = LoadCaseDefinition(
        "LC1",
        "",
        forces=base.analysis_input.forces,
        fastener_tensions=(
            ()
            if tension_n is None
            else (FastenerTensionDefinition("F1", _q(tension_n, "N", imperial)),)
        ),
    )
    return replace(
        base,
        analysis_input=replace(base.analysis_input, forces=()),
        assessment_input=replace(
            base.assessment_input,
            members=members,
            stack_layers=stack,
            shear_planes=planes,
            fasteners=(fastener,),
            preloaded_joint=joint,
        ),
        embedded_library_snapshots=(
            replace(
                base.embedded_library_snapshots[0],
                allowables=tuple(item for item in claims if item.property not in drop),
            ),
        ),
        load_cases=(case,),
    )


def _member_window(template: AllowableDefinition, member: MemberDefinition, ratio: float):
    return replace(
        template.applicability,
        material_family=MaterialFamily.ALUMINIUM_ALLOY,
        fastener_kind=None,
        material_designation=member.material_designation,
        product_form=member.product_form,
        condition=member.condition,
        direction=member.direction,
        thickness_range=QuantityRange(
            _quantity(1.0, "mm"), _quantity(3.0, "mm")
        ),
        edge_distance_ratio=_quantity(ratio, "dimensionless"),
    )


def _results(
    document: ProjectDocument, index: int = 0
) -> dict[AssessmentCheckKind, PreloadedBoltResult]:
    envelope = assess_load_sets(document, solve_load_sets(document))
    sets = envelope.cases
    assessment = sets[index].assessment
    assert assessment is not None, sets[index].error_code
    return {item.check.kind: item for item in assessment.preloaded_bolts}


def test_bounds_from_nominal_preload() -> None:
    bounds = preload_bounds(_nominal())
    assert bounds.maximum is not None and bounds.minimum is not None
    assert bounds.maximum.value == pytest.approx(39375.0, rel=1e-12)
    # 0.95 * 0.75 * 30000 = 21375, less five percent.
    assert bounds.minimum.value == pytest.approx(20306.25, rel=1e-12)
    shifted = preload_bounds(
        _nominal(
            thermal_gain=_q(500.0, "N"), thermal_loss=_q(300.0, "N"), creep_loss=_q(200.0, "N")
        )
    )
    assert shifted.maximum is not None and shifted.minimum is not None
    assert shifted.maximum.value == pytest.approx(39875.0, rel=1e-12)
    assert shifted.minimum.value == pytest.approx(19806.25, rel=1e-12)


@pytest.mark.parametrize("imperial", [False, True])
def test_bounds_from_torque_match_the_ecss_worked_example(imperial: bool) -> None:
    bounds = preload_bounds(_torque(imperial))
    assert bounds.maximum is not None and bounds.minimum is not None
    # The handbook prints 12129 N and 4848 N from rounded intermediate values.
    assert bounds.maximum.value == pytest.approx(12129.0, rel=5e-4)
    assert bounds.minimum.value == pytest.approx(4848.0, rel=5e-4)


def test_losses_above_the_preload_leave_zero_and_fail_separation() -> None:
    preload = _nominal(creep_loss=_q(50000.0, "N"))
    bounds = preload_bounds(preload)
    assert bounds.minimum is not None and bounds.minimum.value == 0.0
    results = _results(_joint(preload, tension_n=0.0))
    for kind in (SEPARATION, SLIP):
        assert results[kind].reserve_factor == 0.0
        assert results[kind].check.evaluation is AssessmentEvaluation.FAIL
        assert "PRELOAD_LEAVES_NO_RESERVE" in results[kind].check.warnings


def test_each_bound_names_only_its_own_missing_inputs() -> None:
    bounds = preload_bounds(_nominal(relaxation_fraction=None, thermal_gain=None))
    assert bounds.missing_maximum == ("thermal_gain",)
    assert bounds.missing_minimum == ("relaxation_fraction",)
    torque = preload_bounds(_torque(thread_friction_max=None))
    assert torque.maximum is not None
    assert torque.missing_minimum == ("thread_friction_max",)


@pytest.mark.parametrize("imperial", [False, True])
def test_reference_joint(imperial: bool) -> None:
    results = _results(_joint(_nominal(imperial), imperial=imperial))
    separation, slip = results[SEPARATION], results[SLIP]
    # 20306.25 / 8000. With (1 - n*phi) it would be 3.17.
    assert separation.reserve_factor == pytest.approx(2.53828125, rel=1e-9)
    # 0.1 * 20306.25 / (1000 + 0.1 * 8000)
    assert slip.reserve_factor == pytest.approx(1.128125, rel=1e-9)
    bolt_yield = results[YIELD]
    # Pty = 640 * 84 = 53760 N. Separation at 49219 N comes before yield at 71925 N.
    assert bolt_yield.mode == "separation_before_yield"
    assert bolt_yield.reserve_factor == pytest.approx(6.72, rel=1e-9)
    # 0.2 * 8000 / (2 * 84)
    assert bolt_yield.stress_amplitude is not None
    assert bolt_yield.stress_amplitude.value == pytest.approx(9.5238095238, rel=1e-9)
    crushing = results[CRUSHING]
    # Yield 700 * 140 = 98000 N at 8 kN, ultimate 900 * 140 = 126000 N at 12 kN.
    # The joint separates first, so the bolt carries the load alone.
    assert crushing.mode == "fbru"
    assert crushing.reserve_factor == pytest.approx(10.5, rel=1e-9)
    assert crushing.strength_ids == ("Fbru-synthetic-alloy-A-1.5",)
    assert crushing.location == "L1"


def test_fitting_factor_decides_the_slip_verdict() -> None:
    joint = replace(UNIT_FACTORS, fitting_factor=1.15)
    slip = _results(_joint(_nominal(), joint=joint))[SLIP]
    assert slip.reserve_factor == pytest.approx(1.128125 / 1.15, rel=1e-9)
    assert slip.check.evaluation is AssessmentEvaluation.FAIL
    assert "FITTING_FACTOR_BELOW_1_15" not in slip.check.warnings
    assert "FITTING_FACTOR_BELOW_1_15" in _results(_joint(_nominal()))[SLIP].check.warnings


@pytest.mark.parametrize(
    ("kind", "field"),
    [
        (SEPARATION, "separation_factor"),
        (SLIP, "slip_factor"),
        (YIELD, "yield_factor"),
    ],
)
def test_own_factor_divides_the_reserve(kind: AssessmentCheckKind, field: str) -> None:
    plain = _results(_joint(_nominal()))
    factored = _results(_joint(_nominal(), joint=replace(UNIT_FACTORS, **{field: 1.25})))
    for other in (SEPARATION, SLIP, YIELD):
        expected = plain[other].reserve_factor
        assert expected is not None
        if other is kind:
            expected /= 1.25
        assert factored[other].reserve_factor == pytest.approx(expected, rel=1e-9)


@pytest.mark.parametrize(
    "field",
    [
        "ultimate_to_limit_ratio",
        "fitting_factor",
        "separation_factor",
        "slip_factor",
        "yield_factor",
    ],
)
def test_a_missing_factor_is_never_assumed(field: str) -> None:
    document = _joint(_nominal(), joint=replace(UNIT_FACTORS, **{field: None}))
    envelope = assess_load_sets(document, solve_load_sets(document))
    assert envelope.completeness is AssessmentCompleteness.INCOMPLETE
    named = [
        item for item in _results(document).values() if field in item.check.missing_inputs
    ]
    assert named
    assert all(item.reserve_factor is None for item in named)


def test_required_clamp_lowers_the_separation_reserve() -> None:
    result = _results(_joint(_nominal(required_clamp=_q(12306.25, "N"))))[SEPARATION]
    assert result.reserve_factor == pytest.approx(1.0, rel=1e-9)
    blank = _results(_joint(_nominal(required_clamp=None)))[SEPARATION]
    assert blank.check.missing_inputs == ("required_clamp",)


def test_double_shear_halves_the_shear_of_one_surface() -> None:
    result = _results(_joint(_nominal(), layers=3))[SLIP]
    # 2030.625 / (0.5 * 1000 + 800)
    assert result.reserve_factor == pytest.approx(2030.625 / 1300.0, rel=1e-9)
    assert "RELAXATION_MORE_FAYING_SURFACES" in result.check.warnings


def test_friction_above_the_untested_limit_is_not_used() -> None:
    for surface, friction, allowed in (
        (FayingSurface.OTHER, 0.10, True),
        (FayingSurface.OTHER, 0.11, False),
        (FayingSurface.CLEAN_BARE_METAL, 0.20, True),
        (FayingSurface.CLEAN_BARE_METAL, 0.21, False),
        (FayingSurface.TESTED, 0.35, True),
    ):
        slip = _results(
            _joint(_nominal(faying_friction=friction, faying_surface=surface))
        )[SLIP]
        assert (slip.reserve_factor is not None) is allowed
        if not allowed:
            assert slip.check.missing_inputs == ("faying_friction_above_untested_limit",)


def test_friction_does_not_enter_an_ultimate_check() -> None:
    def ultimate(friction: float):
        document = _joint(
            _nominal(faying_friction=friction, faying_surface=FayingSurface.TESTED)
        )
        assessment = assess_load_sets(document, solve_load_sets(document)).cases[0].assessment
        assert assessment is not None
        return (assessment.fastener_shear, assessment.member_bearing, assessment.fastener_tension)

    assert ultimate(0.05) == ultimate(0.5)


def test_yield_before_separation_counts_the_preload() -> None:
    # Pty = 500 * 84 = 42000 N. P'ty = (42000 - 39375) / 0.2 = 13125 N < P'sep.
    result = _results(_joint(_nominal(), fty=500.0))[YIELD]
    assert result.mode == "yield_before_separation"
    assert result.reserve_factor == pytest.approx(13125.0 / 8000.0, rel=1e-9)


def test_preload_at_yield_fails_even_without_a_stated_tension() -> None:
    result = _results(_joint(_nominal(), fty=39375.0 / 84.0, tension_n=None))[YIELD]
    assert result.reserve_factor == 0.0
    assert result.check.evaluation is AssessmentEvaluation.FAIL


def test_crushing_counts_preload_and_takes_the_weaker_criterion() -> None:
    # 300 * 140 = 42000 N yield, 13125 N left for 8 kN; ultimate 900 * 140 is far away.
    result = _results(_joint(_nominal(), fbr=(300.0, 900.0)))[CRUSHING]
    assert result.mode == "fbry"
    assert result.reserve_factor == pytest.approx(13125.0 / 8000.0, rel=1e-9)
    crushed = _results(_joint(_nominal(), fbr=(281.0, 900.0)))[CRUSHING]
    assert crushed.reserve_factor == 0.0
    missing = _results(_joint(_nominal(), drop=(AllowableProperty.FBRY,)))[CRUSHING]
    assert missing.check.missing_inputs == ("fbry:no_match",)


@pytest.mark.parametrize("imperial", [False, True])
def test_tightening_stress_matches_the_ecss_worked_example(imperial: bool) -> None:
    document = _joint(
        _torque(imperial), imperial=imperial, diameter=6.0, area=20.12, fty=950.0
    )
    result = _results(document)[TIGHTENING]
    assert result.demand is not None and result.capacity is not None
    # ECSS prints 593.8 MPa of tension and 161.3 MPa of torsion with the plastic
    # modulus pi*d^3/12. This check uses pi*d^3/16, so torsion is 16/12 larger.
    expected = math.hypot(593.8, math.sqrt(3.0) * 161.3 * 16.0 / 12.0)
    assert result.demand.value == pytest.approx(expected, rel=2e-3)
    assert result.reserve_factor == pytest.approx(950.0 / expected, rel=2e-3)
    assert "ECSS-E-HB-32-23A-preloaded-joint" in {
        item.source_id for item in result.check.sources
    }


def test_tightening_needs_a_torque_and_not_a_load() -> None:
    nominal = _results(_joint(_nominal()))[TIGHTENING]
    assert nominal.check.missing_inputs == ("tightening_torque",)
    unloaded = _joint(_torque(), diameter=6.0, area=20.12, fty=950.0, tension_n=None)
    assert _results(unloaded)[TIGHTENING].check.evaluation is AssessmentEvaluation.PASS


def test_a_check_the_author_does_not_require_is_reported_as_not_assessed() -> None:
    joint = replace(UNIT_FACTORS, require_tightening=False)
    document = _joint(_nominal(), joint=joint)
    result = _results(document)[TIGHTENING]
    assert not result.check.required
    assert result.check.applicability is AssessmentApplicability.OUT_OF_SCOPE
    assert result.check.applicability_basis == "not_required_by_author"
    assessment = assess_load_sets(document, solve_load_sets(document)).cases[0].assessment
    assert assessment is not None
    assert result.check.check_id not in assessment.summary.required_check_ids


def test_combination_factor_multiplies_the_load_and_not_the_preload() -> None:
    document = _joint(_nominal())
    combined = replace(
        document,
        load_combinations=(
            LoadCombinationDefinition("C1", "", (LoadCombinationTerm("LC1", 2.0),)),
        ),
    )
    single, double = _results(combined, 0), _results(combined, 1)
    for kind in (SEPARATION, SLIP, YIELD):
        first, second = single[kind].reserve_factor, double[kind].reserve_factor
        assert first is not None and second is not None
        assert second == pytest.approx(first / 2.0, rel=1e-9)
        assert single[kind].preload_max == double[kind].preload_max


def test_the_block_feeds_the_ultimate_tension_check() -> None:
    document = _joint(_nominal(), fraction=0.2)
    assessment = assess_load_sets(document, solve_load_sets(document)).cases[0].assessment
    assert assessment is not None
    tension = assessment.fastener_tension[0]
    assert tension.preload_max is not None
    assert tension.preload_max.value == pytest.approx(39375.0, rel=1e-12)
    # A fastener without the block keeps its old checks and gains none.
    assert document.assessment_input is not None
    plain = replace(document.assessment_input.fasteners[0], preload=None)
    bare = replace(
        document, assessment_input=replace(document.assessment_input, fasteners=(plain,))
    )
    assert _results(bare) == {}


def test_zero_load_passes_without_a_number() -> None:
    results = _results(_joint(_nominal(), tension_n=0.0, shear_n=0.0))
    for kind in (SEPARATION, SLIP, YIELD, CRUSHING):
        assert results[kind].reserve_factor is None
        assert results[kind].check.evaluation is AssessmentEvaluation.PASS
        assert "ZERO_LIMIT_LOAD" in results[kind].check.warnings


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"preload_scatter": 25.0}, "PRELOAD_INPUT_OUT_OF_RANGE"),
        ({"nominal_preload": _quantity(0.0, "N")}, "PRELOAD_INPUT_OUT_OF_RANGE"),
        ({"creep_loss": _quantity(-1.0, "N")}, "PRELOAD_INPUT_OUT_OF_RANGE"),
        ({"creep_loss": _quantity(1.0, "mm")}, "INVALID_PRELOAD_DIMENSION"),
        ({"torque": _quantity(1.0, "N*mm")}, "PRELOAD_INPUT_OF_OTHER_METHOD"),
    ],
)
def test_wrong_inputs_are_refused(changes: dict[str, object], code: str) -> None:
    with pytest.raises(InvalidAssessmentError) as caught:
        _nominal(**changes)
    assert caught.value.code == code


def test_reversed_friction_bounds_are_refused() -> None:
    with pytest.raises(InvalidAssessmentError) as caught:
        _torque(thread_friction_min=0.2)
    assert caught.value.code == "PRELOAD_BOUNDS_REVERSED"


def test_the_block_must_fit_its_fastener() -> None:
    fastener = _joint(_nominal()).assessment_input.fasteners[0]  # type: ignore[union-attr]
    for changes, code in (
        ({"preload_max": _quantity(1.0, "N")}, "PRELOAD_STATED_TWICE"),
        (
            {"preload": _torque(), "diameter": _quantity(5.0, "mm"), "thread_tensile_area": None},
            "PRELOAD_GEOMETRY_MISMATCH",
        ),
        ({"preload": _torque(), "diameter": _quantity(12.0, "mm")}, "PRELOAD_GEOMETRY_MISMATCH"),
        (
            {"kind": FastenerKind.RIVET, "thread_tensile_area": None, "joint_load_fraction": None},
            "TENSION_INPUT_ON_RIVET",
        ),
    ):
        with pytest.raises(InvalidAssessmentError) as caught:
            replace(fastener, **changes)
        assert caught.value.code == code


# Regressions of the independent review of version 2.42.


def test_a_lower_rated_capacity_governs_bolt_yield() -> None:
    # Pty = 640/800 * 48000 = 38400 N is below the maximum preload of 39375 N.
    result = _results(_joint(_nominal(), rating_n=48000.0))[YIELD]
    assert result.reserve_factor == 0.0
    # 640/800 * 60000 = 48000 N; P'ty = 43125 N, P'sep = 49219 N.
    higher = _results(_joint(_nominal(), rating_n=60000.0))[YIELD]
    assert higher.reserve_factor == pytest.approx(43125.0 / 8000.0, rel=1e-9)
    blind = _results(_joint(_nominal(), rating_n=60000.0, drop=(AllowableProperty.FTU,)))[YIELD]
    assert blind.check.missing_inputs == ("fastener_ftu:no_match",)


def test_high_thread_friction_can_govern_tightening() -> None:
    def tightening(**changes: object) -> PreloadedBoltResult:
        preload = _torque(**changes)
        return _results(_joint(preload, diameter=6.0, area=20.12, fty=700.0))[TIGHTENING]

    wide = tightening(thread_friction_min=0.176, thread_friction_max=0.300)
    assert wide.demand is not None
    assert wide.demand.value == pytest.approx(717.274, rel=1e-5)
    assert wide.check.evaluation is AssessmentEvaluation.FAIL
    assert wide.mode == "max_thread_friction_max_prevailing_torque"
    # No condition inside the stated bounds is worse than the reported one.
    for thread in (0.176, 0.2, 0.25, 0.3):
        for prevailing in (400.0, 1000.0, 2000.0):
            point = tightening(
                thread_friction_min=thread,
                thread_friction_max=thread,
                prevailing_torque_min=_q(prevailing, "N*mm"),
                prevailing_torque_max=_q(prevailing, "N*mm"),
            )
            assert point.demand is not None
            assert point.demand.value <= wide.demand.value * (1.0 + 1e-12)
    blank = tightening(thread_friction_max=None)
    assert blank.check.missing_inputs == ("thread_friction_max",)


@pytest.mark.parametrize("imperial", [False, True])
def test_rounding_residue_is_not_clamping(imperial: bool) -> None:
    small = _nominal(
        imperial,
        nominal_preload=_q(10000.0, "N", imperial),
        torque_tolerance=0.10,
        preload_scatter=0.35,
        creep_loss=_q(5557.5, "N", imperial),
    )
    whole = _nominal(imperial, creep_loss=_q(20306.25, "N", imperial))
    clamp = _nominal(imperial, required_clamp=_q(20306.25, "N", imperial))
    for preload in (small, whole, clamp):
        results = _results(_joint(preload, tension_n=0.0, shear_n=0.0, imperial=imperial))
        assert results[SEPARATION].check.evaluation is AssessmentEvaluation.FAIL
        if preload is not clamp:
            assert results[SLIP].check.evaluation is AssessmentEvaluation.FAIL


@pytest.mark.parametrize("imperial", [False, True])
def test_a_reserve_of_exactly_one_passes_in_both_unit_systems(imperial: bool) -> None:
    result = _results(_joint(_nominal(imperial), shear_n=1845.9375, imperial=imperial))[SLIP]
    assert result.reserve_factor == 1.0
    assert result.check.evaluation is AssessmentEvaluation.PASS


def test_a_failing_criterion_is_not_hidden_by_a_missing_one() -> None:
    preload = _torque(thread_friction_min=0.176, thread_friction_max=0.2)
    document = _joint(
        preload,
        tension_n=1000.0,
        diameter=6.0,
        area=20.12,
        fty=950.0,
        fbr=(700.0, 220.0),
        drop=(AllowableProperty.FBRY,),
    )
    result = _results(document)[CRUSHING]
    assert result.reserve_factor == pytest.approx(0.37869, rel=1e-3)
    assert result.check.evaluation is AssessmentEvaluation.FAIL
    assert result.open_inputs == ("fbry:no_match",)
    assert "ANOTHER_CRITERION_NOT_EVALUATED" in result.check.warnings


def test_untested_scatter_has_a_minimum() -> None:
    for basis, scatter, allowed in (
        (ScatterBasis.LUBRICATED, 0.25, True),
        (ScatterBasis.LUBRICATED, 0.24, False),
        (ScatterBasis.DRY, 0.35, True),
        (ScatterBasis.DRY, 0.25, False),
        (ScatterBasis.TESTED, 0.10, True),
    ):
        bounds = preload_bounds(_nominal(preload_scatter=scatter, scatter_basis=basis))
        assert (bounds.maximum is not None) is allowed
        assert (bounds.minimum is not None) is allowed
    assert preload_bounds(_nominal(scatter_basis=None)).missing_minimum == ("scatter_basis",)
    warning = "SEPARATION_CRITICAL_NEEDS_TESTED_SCATTER"
    assert warning in _results(_joint(_nominal()))[SEPARATION].check.warnings
    tested = _joint(_nominal(scatter_basis=ScatterBasis.TESTED))
    assert warning not in _results(tested)[SEPARATION].check.warnings


def test_shear_loads_must_name_each_bolt_once() -> None:
    document = _joint(_nominal())
    assert document.assessment_input is not None
    axial = (FastenerAxialLoad("F1", _q(0.0, "N")),)
    first = FastenerShearLoad("F1", _q(5000.0, "N"), _q(0.0, "N"), _q(5000.0, "N"))
    second = FastenerShearLoad("F1", _q(0.0, "N"), _q(0.0, "N"), _q(0.0, "N"))
    for loads in ((first, second), (second, first), ()):
        with pytest.raises(InvalidAssessmentError) as caught:
            assess_preloaded_bolts(
                document.assessment_input,
                document.assessment_settings,
                document.embedded_library_snapshots,
                loads,
                axial,
            )
        assert caught.value.code == "FASTENER_LOAD_MISMATCH"
