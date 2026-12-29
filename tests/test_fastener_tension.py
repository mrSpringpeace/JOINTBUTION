"""Anchors S11, S12: preloaded tension, heel-line distribution and interaction.

Reference numbers are worked by hand from NASA-STD-5020B Eq. 6, 7, 10, 11, 20
and 22 and from NASA RP-1228 page 18. Each file entry repeats in imperial.
"""

from __future__ import annotations

import json
import math
from dataclasses import replace

import pytest

from jointbution.core import (
    AllowableApplicability,
    AllowableBasis,
    AllowableDefinition,
    AllowableProperty,
    AssessmentCompleteness,
    AssessmentEvaluation,
    AssessmentVerdict,
    AxialLoadTerm,
    FastenerKind,
    FastenerPosition,
    FastenerTensionDefinition,
    HeelAxisDefinition,
    InvalidAssessmentError,
    InvalidProjectError,
    LoadCaseDefinition,
    LoadCombinationDefinition,
    LoadCombinationTerm,
    OutOfPlaneLoadDefinition,
    Quantity,
    distribute_axial_loads,
    interaction_load_multiplier,
    preloaded_tension_limit,
)
from jointbution.core.project import ProjectDocument
from jointbution.gui.presenter import joint_assessment_view
from jointbution.io import assessment_identity, dumps_nytx, loads_nytx
from jointbution.io.errors import InvalidEnvelopeError
from jointbution.orchestration import (
    assess_joint_bundle,
    assess_load_sets,
    axial_loads_for_load_set,
    load_set_temperature,
    solve_bundle,
    solve_load_sets,
)
from test_fastener_shear_orchestration import _document, _quantity

N_PER_LBF = 4.4482216152605
MM_PER_IN = 25.4


def _claim(
    document: ProjectDocument,
    prop: AllowableProperty,
    value: Quantity,
) -> AllowableDefinition:
    template = document.embedded_library_snapshots[0].allowables[0]
    capacity = prop is AllowableProperty.TENSION_CAPACITY
    applicability: AllowableApplicability = template.applicability
    if capacity:
        diameter = _quantity(4.8, "mm")
        applicability = replace(
            applicability, diameter_range=type(applicability.temperature_range)(diameter, diameter)
        )
    return replace(
        template,
        allowable_id=f"{prop.value}-f1",
        property=prop,
        basis=AllowableBasis.SYSTEM if capacity else AllowableBasis.ULTIMATE,
        value=value,
        applicability=applicability,
    )


def _tension_document(
    *,
    tension: Quantity | None,
    shear_n: float = 0.0,
    ftu: Quantity | None = None,
    capacity: Quantity | None = None,
    **fastener_fields: object,
) -> ProjectDocument:
    base = _document(force_n=shear_n)
    assert base.assessment_input is not None
    claims = list(base.embedded_library_snapshots[0].allowables)
    claims.append(_claim(base, AllowableProperty.FTU, ftu or _quantity(1000.0, "MPa")))
    if capacity is not None:
        claims.append(_claim(base, AllowableProperty.TENSION_CAPACITY, capacity))
    fields: dict[str, object] = {
        "thread_tensile_area": _quantity(10.0, "mm**2"),
        "preload_max": _quantity(5000.0, "N"),
        "joint_load_fraction": 0.2,
        **fastener_fields,
    }
    fastener = replace(base.assessment_input.fasteners[0], **fields)
    case = LoadCaseDefinition(
        "LC1",
        "",
        forces=base.analysis_input.forces,
        fastener_tensions=(
            () if tension is None else (FastenerTensionDefinition("F1", tension),)
        ),
    )
    return replace(
        base,
        analysis_input=replace(base.analysis_input, forces=()),
        assessment_input=replace(base.assessment_input, fasteners=(fastener,)),
        embedded_library_snapshots=(
            replace(base.embedded_library_snapshots[0], allowables=tuple(claims)),
        ),
        load_cases=(case,),
    )


def _assess(document: ProjectDocument, index: int = 0):
    envelope = assess_load_sets(document, solve_load_sets(document))
    assessment = envelope.cases[index].assessment
    assert assessment is not None
    return assessment


def test_eq6_applies_when_separation_comes_first() -> None:
    # P'sep = 10000/0.8 = 12500 N, P'tu = (20100-10000)/0.2 = 50500 N.
    limit = preloaded_tension_limit(20100.0, 10000.0, 0.2)
    assert limit.mode == "separation_before_rupture"
    assert limit.separation_load_n == pytest.approx(12500.0, rel=1e-12)
    assert limit.rupture_load_n == pytest.approx(50500.0, rel=1e-12)
    assert limit.limit_load_n == 20100.0


def test_eq7_applies_when_rupture_comes_first() -> None:
    # P'sep = 18000/0.7 = 25714.3 N, P'tu = (20100-18000)/0.3 = 7000 N.
    limit = preloaded_tension_limit(20100.0, 18000.0, 0.3)
    assert limit.mode == "rupture_before_separation"
    assert limit.limit_load_n == pytest.approx(7000.0, rel=1e-12)
    # Dropping preload from the check would report 20100 N, almost three times more.
    assert limit.limit_load_n < 0.35 * 20100.0


def test_limit_is_continuous_where_the_modes_meet_and_never_negative() -> None:
    capacity = 20000.0
    meeting = capacity * (1.0 - 0.25)
    below = preloaded_tension_limit(capacity, meeting * (1.0 - 1e-9), 0.25)
    above = preloaded_tension_limit(capacity, meeting * (1.0 + 1e-9), 0.25)
    assert below.mode != above.mode
    assert above.limit_load_n == pytest.approx(below.limit_load_n, rel=1e-7)
    assert preloaded_tension_limit(capacity, 25000.0, 0.25).limit_load_n == 0.0
    assert preloaded_tension_limit(capacity, 0.0, None).limit_load_n == capacity
    with pytest.raises(InvalidAssessmentError):
        preloaded_tension_limit(capacity, 1.0, None)


@pytest.mark.parametrize("imperial", [False, True])
def test_reserve_factor_from_ftu_and_area(imperial: bool) -> None:
    # Ptu-allow = 1000 MPa * 10 mm2 = 10000 N; separation first; RF = 10000/4000.
    tension = _quantity(4000.0, "N")
    fields: dict[str, object] = {}
    if imperial:
        tension = _quantity(4000.0 / N_PER_LBF, "lbf")
        fields = {
            "thread_tensile_area": _quantity(10.0 / MM_PER_IN**2, "in**2"),
            "preload_max": _quantity(5000.0 / N_PER_LBF, "lbf"),
            "ftu": _quantity(1000.0 * MM_PER_IN**2 / N_PER_LBF, "psi"),
        }
    result = _assess(_tension_document(tension=tension, **fields)).fastener_tension[0]
    assert result.check.evaluation is AssessmentEvaluation.PASS
    assert result.reserve_factor == pytest.approx(2.5, rel=1e-9)
    assert result.tension_capacity is not None
    assert result.tension_capacity.convert_to("N").value == pytest.approx(10000.0, rel=1e-9)
    assert "TENSION_CAPACITY_FROM_FTU_AND_TENSILE_AREA" in result.check.warnings


def test_rated_capacity_wins_over_the_area_product() -> None:
    result = _assess(
        _tension_document(tension=_quantity(4000.0, "N"), capacity=_quantity(8000.0, "N"))
    ).fastener_tension[0]
    assert result.reserve_factor == pytest.approx(2.0, rel=1e-12)
    assert result.capacity_allowable_ids == ("fastener_tension_capacity-f1",)
    assert result.check.warnings == ()


def test_high_preload_fails_even_without_applied_tension() -> None:
    result = _assess(
        _tension_document(tension=_quantity(0.0, "N"), preload_max=_quantity(10000.0, "N"))
    ).fastener_tension[0]
    assert result.reserve_factor == 0.0
    assert result.check.evaluation is AssessmentEvaluation.FAIL
    idle = _assess(_tension_document(tension=_quantity(0.0, "N"))).fastener_tension[0]
    assert idle.reserve_factor is None
    assert idle.check.evaluation is AssessmentEvaluation.PASS
    assert idle.check.warnings[-1] == "ZERO_TENSION_LOAD"


@pytest.mark.parametrize(
    ("field", "code"),
    [
        ("preload_max", "preload_max"),
        ("joint_load_fraction", "joint_load_fraction"),
        ("thread_tensile_area", "thread_tensile_area"),
    ],
)
def test_each_missing_input_keeps_the_check_incomplete(field: str, code: str) -> None:
    assessment = _assess(_tension_document(tension=_quantity(100.0, "N"), **{field: None}))
    assert assessment.fastener_tension[0].check.missing_inputs == (code,)
    assert assessment.fastener_tension[0].reserve_factor is None
    assert assessment.summary.completeness is AssessmentCompleteness.INCOMPLETE


def test_project_without_axial_load_has_no_tension_checks() -> None:
    document = _tension_document(tension=None, shear_n=100.0, preload_max=None)
    assert axial_loads_for_load_set(document, "LC1") is None
    assessment = _assess(document)
    assert not assessment.tension_assessed
    assert assessment.fastener_interaction == ()


def test_stated_preload_makes_an_unstated_tension_missing_data() -> None:
    assessment = _assess(_tension_document(tension=None, shear_n=100.0))
    tension = assessment.fastener_tension[0]
    assert tension.check.missing_inputs == ("axial_load",)
    assert tension.reserve_factor is None
    assert assessment.summary.failed_check_ids == ()


@pytest.mark.parametrize("imperial", [False, True])
@pytest.mark.parametrize("tension_n", [None, 0.0, 1.0])
@pytest.mark.parametrize("preload_n", [10000.0, 10000.0 * (1.0 - 1.0e-15), 10001.0])
def test_preload_at_the_capacity_fails_whatever_the_tension(
    imperial: bool, tension_n: float | None, preload_n: float
) -> None:
    """1000 MPa on 10 mm**2 carries 10 kN. NASA-STD-5020B Eq. 10 leaves nothing."""

    def newtons(value: float) -> Quantity:
        return _quantity(value / N_PER_LBF, "lbf") if imperial else _quantity(value, "N")

    tension = None if tension_n is None else newtons(tension_n)
    failed = _assess(
        _tension_document(tension=tension, shear_n=100.0, preload_max=newtons(preload_n))
    )
    result = failed.fastener_tension[0]
    assert result.check.evaluation is AssessmentEvaluation.FAIL
    assert result.reserve_factor == 0.0
    assert "PRELOAD_REACHES_TENSION_CAPACITY" in result.check.warnings
    assert result.check.check_id in failed.summary.failed_check_ids
    below = _assess(
        _tension_document(tension=tension, shear_n=100.0, preload_max=newtons(9999.0))
    ).fastener_tension[0]
    assert below.check.evaluation is not AssessmentEvaluation.FAIL


def test_every_view_of_a_project_without_cases_sees_the_preload() -> None:
    document = _tension_document(
        tension=None, shear_n=100.0, preload_max=_quantity(11000.0, "N")
    )
    case = document.load_cases[0]
    unnamed = replace(
        document,
        analysis_input=replace(document.analysis_input, forces=case.forces),
        load_cases=(),
    )
    direct = assess_joint_bundle(unnamed, solve_bundle(unnamed), None)
    assert direct.summary.verdict is AssessmentVerdict.FAIL
    view = joint_assessment_view(unnamed, solve_bundle(unnamed))
    assert view.verdict is AssessmentVerdict.FAIL


def test_silent_case_beside_a_tension_case_is_missing_data() -> None:
    document = _tension_document(tension=_quantity(100.0, "N"))
    silent = replace(document.load_cases[0], case_id="LC2", fastener_tensions=())
    document = replace(document, load_cases=(*document.load_cases, silent))
    second = _assess(document, 1).fastener_tension[0]
    assert second.check.evaluation is AssessmentEvaluation.NOT_EVALUATED
    assert second.check.missing_inputs == ("axial_load",)


def test_rivet_in_tension_is_incomplete_and_unloaded_rivet_is_not_applicable() -> None:
    rivet = {
        "kind": FastenerKind.RIVET,
        "thread_tensile_area": None,
        "preload_max": None,
        "joint_load_fraction": None,
    }
    loaded = _assess(_tension_document(tension=_quantity(10.0, "N"), **rivet))
    assert loaded.fastener_tension[0].check.missing_inputs == ("rivet_tension_method",)
    assert loaded.fastener_interaction[0].check.missing_inputs == ("rivet_tension_method",)
    idle = _assess(_tension_document(tension=_quantity(0.0, "N"), **rivet))
    assert idle.fastener_tension[0].check.applicability.value == "not_applicable"
    assert idle.fastener_interaction[0].check.applicability.value == "not_applicable"


@pytest.mark.parametrize(("a", "b"), [(2.5, 1.5), (1.2, 2.0)])
def test_interaction_root_is_a_load_multiplier(a: float, b: float) -> None:
    # Each term is 0.5 at lam = 2, so the ratios are half of 0.5**(1/exponent).
    shear = 0.5 * 0.5 ** (1.0 / a)
    tension = 0.5 * 0.5 ** (1.0 / b)
    assert interaction_load_multiplier(shear, tension, a, b) == pytest.approx(2.0, rel=1e-12)
    # The left side at lam = 1 is not the inverse of the multiplier.
    assert 1.0 / (shear**a + tension**b) != pytest.approx(2.0, rel=0.05)


def test_interaction_limits_and_extreme_ratios() -> None:
    assert interaction_load_multiplier(0.0, 0.0, 2.5, 1.5) is None
    assert interaction_load_multiplier(0.4, 0.0, 2.5, 1.5) == 2.5
    assert interaction_load_multiplier(0.0, 0.4, 2.5, 1.5) == 2.5
    tiny = interaction_load_multiplier(1.0, 1e-9, 2.5, 1.5)
    assert tiny is not None and 0.999999 < tiny <= 1.0
    with pytest.raises(InvalidAssessmentError):
        interaction_load_multiplier(-0.1, 0.1, 2.5, 1.5)


@pytest.mark.parametrize("threads", [False, True])
def test_interaction_uses_shear_and_tension_of_the_same_case(threads: bool) -> None:
    shear_exponent, tension_exponent = (1.2, 2.0) if threads else (2.5, 1.5)
    base = _document()
    assert base.assessment_input is not None
    plane = replace(
        base.assessment_input.fasteners[0].shear_planes[0], thread_in_shear_plane=threads
    )
    minor_mm2 = 12.0
    area = minor_mm2 if threads else math.pi * 4.8**2 / 4.0
    document = _tension_document(
        tension=_quantity(5000.0 * 0.5 ** (1.0 / tension_exponent), "N"),
        shear_n=0.5 * 345.0 * area * 0.5 ** (1.0 / shear_exponent),
        shear_planes=(plane,),
        thread_minor_area=_quantity(minor_mm2, "mm**2") if threads else None,
    )
    assessment = _assess(document)
    interaction = assessment.fastener_interaction[0]
    assert interaction.reserve_factor == pytest.approx(2.0, rel=1e-9)
    assert interaction.reserve_factor < min(
        assessment.fastener_tension[0].reserve_factor,
        assessment.fastener_shear[0].governing_reserve_factor,
    )
    assert "BOLT_BENDING_NOT_INCLUDED" in interaction.check.warnings


def _axis(angle_deg: float = 0.0, x: float = 0.0, y: float = -30.0) -> HeelAxisDefinition:
    return HeelAxisDefinition(
        "H1", _quantity(x, "mm"), _quantity(y, "mm"), _quantity(angle_deg, "deg")
    )


_FOUR = (
    FastenerPosition("F1", -15.0, -20.0),
    FastenerPosition("F2", 15.0, -20.0),
    FastenerPosition("F3", -15.0, 20.0),
    FastenerPosition("F4", 15.0, 20.0),
)


def _plate_load(fz: Quantity, mx: Quantity, my: Quantity | None = None) -> AxialLoadTerm:
    zero = _quantity(0.0, "N*mm")
    return AxialLoadTerm(1.0, (), OutOfPlaneLoadDefinition(fz, mx, my or zero))


@pytest.mark.parametrize("imperial", [False, True])
def test_heel_line_distribution_balances_the_moment(imperial: bool) -> None:
    # Arms 10, 10, 50, 50 mm; sum r^2 = 5200; T = M*r/5200 = 1000 and 5000 N.
    moment = _quantity(520000.0, "N*mm")
    force = _quantity(400.0, "N")
    if imperial:
        moment = _quantity(520000.0 / (N_PER_LBF * MM_PER_IN), "lbf*in")
        force = _quantity(400.0 / N_PER_LBF, "lbf")
    loads = distribute_axial_loads((_plate_load(force, moment),), _FOUR, (_axis(),))
    tensions = [item.tension.convert_to("N").value for item in loads if item.tension]
    assert tensions == pytest.approx([1100.0, 1100.0, 5100.0, 5100.0], rel=1e-9)
    arms = (10.0, 10.0, 50.0, 50.0)
    moment_part = math.fsum((t - 100.0) * r for t, r in zip(tensions, arms, strict=True))
    assert moment_part == pytest.approx(520000.0, rel=1e-9)


def test_reversed_moment_needs_the_opposite_heel_line() -> None:
    reverse = _plate_load(_quantity(0.0, "N"), _quantity(-520000.0, "N*mm"))
    missing = distribute_axial_loads((reverse,), _FOUR, (_axis(),))
    assert all(item.missing == ("heel_axis",) and item.tension is None for item in missing)
    both = (_axis(), replace(_axis(180.0, y=30.0), axis_id="H2"))
    loads = distribute_axial_loads((reverse,), _FOUR, both)
    assert [item.heel_axis_id for item in loads] == ["H2"] * 4
    values = [item.tension.value for item in loads if item.tension]
    assert values == pytest.approx([5000.0, 5000.0, 1000.0, 1000.0], rel=1e-9)


def test_moments_that_cancel_in_a_combination_need_no_heel_line() -> None:
    load = OutOfPlaneLoadDefinition(
        _quantity(0.0, "N"), _quantity(100.1, "N*mm"), _quantity(0.0, "N*mm")
    )
    third = replace(load, mx=_quantity(300.3, "N*mm"))
    loads = distribute_axial_loads(
        (AxialLoadTerm(3.0, (), load), AxialLoadTerm(-1.0, (), third)), _FOUR, ()
    )
    assert all(item.tension is not None and item.tension.value == 0.0 for item in loads)


def test_compression_and_negative_tension_are_not_credited() -> None:
    push = _plate_load(_quantity(-400.0, "N"), _quantity(520000.0, "N*mm"))
    loads = distribute_axial_loads((push,), _FOUR, (_axis(),))
    assert loads[2].tension is not None
    assert loads[2].tension.value == pytest.approx(5000.0, rel=1e-9)
    assert "OUT_OF_PLANE_COMPRESSION_IGNORED" in loads[2].warnings


def test_negative_factor_cannot_reverse_an_authored_tension() -> None:
    """The reversed moment would lift F3 and F4; the entry cannot say how much."""

    def term(factor: float, tensions: tuple[float, ...]) -> AxialLoadTerm:
        return AxialLoadTerm(
            factor,
            tuple(
                FastenerTensionDefinition(position.fastener_id, _quantity(value, "N"))
                for position, value in zip(_FOUR, tensions, strict=True)
            ),
            None,
        )

    first = term(1.0, (1000.0, 1000.0, 0.0, 0.0))
    loads = distribute_axial_loads((first, term(-1.0, (900.0, 900.0, 0.0, 0.0))), _FOUR, ())
    assert all(item.tension is None for item in loads)
    assert all(item.missing == ("reversed_fastener_tension",) for item in loads)
    zero = distribute_axial_loads((first, term(-1.0, (0.0,) * 4)), _FOUR, ())
    assert [item.tension.value for item in zero if item.tension] == [1000.0, 1000.0, 0.0, 0.0]


def test_distant_heel_line_is_flagged_and_a_near_one_is_not() -> None:
    # The group is 50 mm across its diagonal.
    load = _plate_load(_quantity(0.0, "N"), _quantity(520000.0, "N*mm"))
    near = distribute_axial_loads((load,), _FOUR, (_axis(y=-69.9),))
    far = distribute_axial_loads((load,), _FOUR, (_axis(y=-70.1),))
    assert not any("HEEL_AXIS_FAR_FROM_FASTENERS" in item.warnings for item in near)
    assert all("HEEL_AXIS_FAR_FROM_FASTENERS" in item.warnings for item in far)


def test_derived_tension_keeps_the_lowest_input_confidence() -> None:
    load = _plate_load(
        replace(_quantity(400.0, "N"), confidence=0.6), _quantity(520000.0, "N*mm")
    )
    authored = FastenerTensionDefinition("F1", replace(_quantity(5.0, "N"), confidence=0.3))
    loads = distribute_axial_loads(
        (replace(load, fastener_tensions=(authored,)),), _FOUR, (_axis(),)
    )
    assert [item.tension.confidence for item in loads if item.tension] == [0.3, 0.6, 0.6, 0.6]


@pytest.mark.parametrize(("hole_mm", "flagged"), [(4.8, False), (6.0, True)])
def test_hole_clearance_flags_the_bending_that_is_not_computed(
    hole_mm: float, flagged: bool
) -> None:
    document = _tension_document(
        tension=_quantity(100.0, "N"), shear_n=100.0, hole_diameter=_quantity(hole_mm, "mm")
    )
    warnings = _assess(document).fastener_interaction[0].check.warnings
    assert ("HOLE_CLEARANCE_BENDING_NOT_ASSESSED" in warnings) is flagged


def test_schema10_round_trip_and_unknown_tension_fastener() -> None:
    document = _tension_document(
        tension=_quantity(4000.0, "N"), hole_diameter=_quantity(0.2, "in")
    )
    assert document.assessment_input is not None
    document = replace(
        document,
        assessment_input=replace(document.assessment_input, heel_axes=(_axis(),)),
        load_cases=(
            replace(
                document.load_cases[0],
                out_of_plane=OutOfPlaneLoadDefinition(
                    _quantity(1.0, "N"), _quantity(2.0, "N*mm"), _quantity(3.0, "N*mm")
                ),
            ),
        ),
    )
    text = dumps_nytx(document)
    assert loads_nytx(text) == document
    assert dumps_nytx(loads_nytx(text)) == text
    older = json.loads(text)
    older["schema_version"] = 9
    with pytest.raises(InvalidEnvelopeError, match="unknown field"):
        loads_nytx(json.dumps(older))
    wrong = FastenerTensionDefinition("F9", _quantity(1.0, "N"))
    with pytest.raises(InvalidProjectError):
        replace(
            document,
            load_cases=(replace(document.load_cases[0], fastener_tensions=(wrong,)),),
        )


def test_assessment_hash_follows_allowables_and_ignores_the_revision_counter() -> None:
    document = _tension_document(tension=_quantity(4000.0, "N"))
    weaker = _tension_document(tension=_quantity(4000.0, "N"), ftu=_quantity(500.0, "MPa"))
    first = assessment_identity(document)
    assert first.assessment_hash != assessment_identity(weaker).assessment_hash
    assert first == assessment_identity(replace(document, input_revision=7))
    assert first.snapshots[0].library_revision == "r1"
    runs = [solve_load_sets(item).entries[0].bundle for item in (document, weaker)]
    assert runs[0] is not None and runs[1] is not None
    assert runs[0].request.input_hash == runs[1].request.input_hash


def _with_temperatures(
    first: Quantity | None, second: Quantity | None, own: Quantity | None = None
) -> ProjectDocument:
    document = _tension_document(tension=_quantity(100.0, "N"), shear_n=100.0)
    case = document.load_cases[0]
    return replace(
        document,
        load_cases=(
            replace(case, design_temperature=first),
            replace(case, case_id="LC2", design_temperature=second),
        ),
        load_combinations=(
            LoadCombinationDefinition(
                "C1",
                "",
                (LoadCombinationTerm("LC1", 1.0), LoadCombinationTerm("LC2", 1.0)),
                own,
            ),
        ),
    )


def test_combination_temperature_comes_from_its_cases() -> None:
    hot = _quantity(450.0, "K")
    shared = load_set_temperature(_with_temperatures(hot, _quantity(176.85, "degC")), "C1")
    assert (shared.value, shared.origin) == (hot, "member_cases")
    # 450 K is outside the allowable's range. The project's 296 K would pass.
    envelope_document = _with_temperatures(hot, hot)
    combined = _assess(envelope_document, 2)
    assert combined.summary.verdict is AssessmentVerdict.NOT_EVALUATED
    own = load_set_temperature(_with_temperatures(hot, hot, _quantity(300.0, "K")), "C1")
    assert own.origin == "own_differs_from_cases"
    assert own.value is not None and own.value.value == 300.0
    same = load_set_temperature(_with_temperatures(hot, hot, _quantity(176.85, "degC")), "C1")
    assert same.origin == "own"
    plain = load_set_temperature(_with_temperatures(None, None), "C1")
    assert plain.origin == "project"
    assert plain.value is not None and plain.value.value == 296.15


def test_disagreeing_case_temperatures_leave_the_combination_incomplete() -> None:
    document = _with_temperatures(None, _quantity(310.0, "K"))
    assert load_set_temperature(document, "C1").origin == "conflict"
    assert _assess(document, 0).fastener_shear[0].governing_reserve_factor is not None
    combined = _assess(document, 2)
    assert combined.fastener_shear[0].governing_reserve_factor is None
    assert combined.summary.completeness is AssessmentCompleteness.INCOMPLETE
