"""Ultimate fastener shear. Synthetic claims only; no production table.

NASA-STD-5020B section 4.4.1 Eq. 12 and Eq. 13 give the allowable load of
one shear plane. The reserve factor is that load divided by the plane load.
Authored loads are already ultimate: no factor of safety and no fitting
factor. A ratio of exactly one passes.
"""

from __future__ import annotations

import math

import pytest

from jointbution.core import (
    FASTENER_SHEAR_METHOD_ID,
    FASTENER_SHEAR_METHOD_REVISION,
    NASA_STD_5020B_SHEAR_SOURCE,
    AllowableApplicability,
    AllowableBasis,
    AllowableBasisMode,
    AllowableDefinition,
    AllowableProperty,
    AssessmentApplicability,
    AssessmentCheckSet,
    AssessmentEvaluation,
    AssessmentSettings,
    AssessmentSource,
    AssessmentVerdict,
    EmbeddedAllowableSnapshot,
    FastenerAssessmentDefinition,
    FastenerKind,
    FastenerShearAssessment,
    FastenerShearLoad,
    FastenerShearPlane,
    InvalidAssessmentError,
    JointConfiguration,
    MaterialFamily,
    MemberDefinition,
    MetalJointAssessmentInput,
    Provenance,
    Quantity,
    QuantityRange,
    ShearPlaneDefinition,
    StackLayerDefinition,
    StatisticalBasis,
    assess_fastener_shear,
)

_SI_DIAMETER_MM = 4.8
_SI_FSU_MPA = 345.0
_SI_SHANK_AREA_MM2 = math.pi * _SI_DIAMETER_MM * _SI_DIAMETER_MM / 4.0
_SI_ALLOWABLE_N = _SI_FSU_MPA * _SI_SHANK_AREA_MM2
_THREAD_AREA_MM2 = 14.2
_THREAD_ALLOWABLE_N = _THREAD_AREA_MM2 * _SI_FSU_MPA


def _quantity(value: float, unit: str) -> Quantity:
    return Quantity(
        value=value,
        unit=unit,
        provenance=Provenance.USER_PROVIDED,
        confidence=1.0,
        source="synthetic shear",
    )


def _settings() -> AssessmentSettings:
    return AssessmentSettings(
        AllowableBasisMode.SINGLE_VALUE,
        None,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
    )


def _member(member_id: str, designation: str = "synthetic-alloy-A") -> MemberDefinition:
    return MemberDefinition(
        member_id=member_id,
        material_family=MaterialFamily.ALUMINIUM_ALLOY,
        material_designation=designation,
        product_form="sheet",
        condition="synthetic-T",
        direction="L",
    )


def _temperature() -> QuantityRange:
    return QuantityRange(_quantity(219.15, "K"), _quantity(366.15, "K"))


def _source() -> AssessmentSource:
    return AssessmentSource(
        source_id="synthetic-shear-source",
        title="Synthetic controlled fastener shear allowable",
        revision="test",
        locator="contract test only; not a public table",
        public_url=None,
        scope="Shear-check identity only; not a production allowable.",
        limitations=("No numerical production table is stored.",),
    )


def _fastener(
    fastener_id: str,
    *,
    diameter: Quantity | None = None,
    kind: FastenerKind = FastenerKind.BOLT,
    designation: str = "synthetic-fastener-steel",
    threads: tuple[bool, ...] = (False,),
    thread_minor_area: Quantity | None = None,
) -> FastenerAssessmentDefinition:
    return FastenerAssessmentDefinition(
        fastener_id=fastener_id,
        kind=kind,
        material_family=MaterialFamily.STEEL,
        material_designation=designation,
        product_form="bar",
        condition="synthetic-HT",
        direction="L",
        diameter=diameter if diameter is not None else _quantity(_SI_DIAMETER_MM, "mm"),
        shear_planes=tuple(
            FastenerShearPlane(f"P{index + 1}", flag) for index, flag in enumerate(threads)
        ),
        thread_minor_area=thread_minor_area,
    )


def _two_layer(
    fasteners: tuple[FastenerAssessmentDefinition, ...],
) -> MetalJointAssessmentInput:
    return MetalJointAssessmentInput(
        members=(_member("M1"), _member("M2", "synthetic-alloy-B")),
        stack_layers=(
            StackLayerDefinition("L1", "M1", _quantity(1.6, "mm")),
            StackLayerDefinition("L2", "M2", _quantity(2.0, "mm")),
        ),
        shear_planes=(ShearPlaneDefinition("P1", "L1", "L2"),),
        fasteners=fasteners,
        design_temperature=_quantity(296.15, "K"),
    )


def _three_layer(
    fasteners: tuple[FastenerAssessmentDefinition, ...],
    *,
    outer_mm: tuple[float, float] = (1.6, 1.6),
) -> MetalJointAssessmentInput:
    return MetalJointAssessmentInput(
        members=(
            _member("M1"),
            _member("M2", "synthetic-alloy-B"),
            _member("M3"),
        ),
        stack_layers=(
            StackLayerDefinition("L1", "M1", _quantity(outer_mm[0], "mm")),
            StackLayerDefinition("L2", "M2", _quantity(2.0, "mm")),
            StackLayerDefinition("L3", "M3", _quantity(outer_mm[1], "mm")),
        ),
        shear_planes=(
            ShearPlaneDefinition("P1", "L1", "L2"),
            ShearPlaneDefinition("P2", "L2", "L3"),
        ),
        fasteners=fasteners,
        design_temperature=_quantity(296.15, "K"),
    )


def _fsu(
    allowable_id: str,
    value: Quantity,
    *,
    kind: FastenerKind = FastenerKind.BOLT,
    designation: str = "synthetic-fastener-steel",
    statistical: StatisticalBasis | None = None,
) -> AllowableDefinition:
    return AllowableDefinition(
        allowable_id=allowable_id,
        property=AllowableProperty.FSU,
        basis=AllowableBasis.ULTIMATE,
        value=value,
        applicability=AllowableApplicability(
            material_family=MaterialFamily.STEEL,
            fastener_kind=kind,
            material_designation=designation,
            product_form="bar",
            condition="synthetic-HT",
            direction="L",
            thickness_range=None,
            diameter_range=None,
            edge_distance_ratio=None,
            temperature_range=_temperature(),
            statistical_basis=statistical,
            joint_configuration=None,
        ),
        source=_source(),
    )


def _load(fastener_id: str, resultant_n: float) -> FastenerShearLoad:
    return FastenerShearLoad(fastener_id, _quantity(resultant_n, "N"))


def _assess(
    assessment: MetalJointAssessmentInput,
    claims: tuple[AllowableDefinition, ...],
    loads: tuple[FastenerShearLoad, ...],
) -> FastenerShearAssessment:
    snapshots: tuple[EmbeddedAllowableSnapshot, ...] = ()
    if claims:
        snapshots = (
            EmbeddedAllowableSnapshot(
                snapshot_id="snap-shear",
                library_id="synthetic-controlled-library",
                library_revision="r1",
                allowables=claims,
            ),
        )
    return assess_fastener_shear(assessment, _settings(), snapshots, loads)


def test_s01_si_boundary_reserve_factor_of_one_passes() -> None:
    assert _SI_SHANK_AREA_MM2 == 18.09557368467721
    assert _SI_ALLOWABLE_N == 6242.972921213637
    assessment = _two_layer((_fastener("B1"),))
    claim = _fsu("fsu-si", _quantity(_SI_FSU_MPA, "MPa"))
    boundary = _assess(assessment, (claim,), (_load("B1", _SI_ALLOWABLE_N),))
    result = boundary.results[0]
    plane = result.planes[0]

    assert result.governing_reserve_factor == 1.0
    assert result.governing_shear_plane_id == "P1"
    assert result.check.evaluation is AssessmentEvaluation.PASS
    assert boundary.summary.verdict is AssessmentVerdict.PASS
    assert plane.shear_area is not None
    assert plane.shear_area.convert_to("mm**2").value == _SI_SHANK_AREA_MM2
    assert plane.allowable_load is not None
    assert plane.allowable_load.convert_to("N").value == _SI_ALLOWABLE_N
    assert plane.allowable_load.provenance is Provenance.DERIVED
    assert plane.fsu is claim.value

    over = _assess(
        assessment,
        (claim,),
        (_load("B1", _SI_ALLOWABLE_N * (1.0 + 1e-9)),),
    )
    failed = over.results[0]
    assert failed.governing_reserve_factor is not None
    assert failed.governing_reserve_factor < 1.0
    assert failed.check.evaluation is AssessmentEvaluation.FAIL
    assert over.summary.verdict is AssessmentVerdict.FAIL


def test_imperial_anchor_keeps_authored_units() -> None:
    diameter = _quantity(0.25, "in")
    fsu = _quantity(95.0, "ksi")
    area_in2 = math.pi * 0.25 * 0.25 / 4.0
    allowable_lbf = area_in2 * 95000.0
    allowable_n = _quantity(allowable_lbf, "lbf").convert_to("N").value
    assert area_in2 == 0.04908738521234052
    assert allowable_lbf == 4663.301595172349
    assert allowable_n == 20743.398954124415

    assessment = _two_layer((_fastener("B1", diameter=diameter),))
    claim = _fsu("fsu-imperial", fsu)
    assessed = _assess(assessment, (claim,), (_load("B1", 10000.0),))
    result = assessed.results[0]
    assert result.governing_reserve_factor is not None
    expected = allowable_n / 10000.0
    relative = abs(result.governing_reserve_factor - expected) / expected
    assert relative <= 1e-12
    assert assessment.fasteners[0].diameter.unit == "in"
    assert assessment.fasteners[0].diameter.value == 0.25
    assert assessment.fasteners[0].diameter.provenance is Provenance.USER_PROVIDED
    assert result.planes[0].fsu is claim.value
    assert claim.value.unit == "ksi"
    assert claim.value.source == "synthetic shear"


def test_s02_symmetric_double_shear_splits_resultant_in_half() -> None:
    claim = _fsu("fsu-si", _quantity(_SI_FSU_MPA, "MPa"))
    single = _assess(
        _two_layer((_fastener("B1"),)),
        (claim,),
        (_load("B1", 10000.0),),
    )
    double = _assess(
        _three_layer((_fastener("B1", threads=(False, False)),)),
        (claim,),
        (_load("B1", 10000.0),),
    )
    single_ratio = single.results[0].governing_reserve_factor
    result = double.results[0]
    assert result.configuration is JointConfiguration.SYMMETRIC_DOUBLE_SHEAR
    assert single_ratio is not None
    assert result.governing_reserve_factor == 2.0 * single_ratio
    assert result.governing_shear_plane_id == "P1"
    assert len(result.planes) == 2
    for plane in result.planes:
        assert plane.plane_load is not None
        assert plane.plane_load.convert_to("N").value == 5000.0
        assert plane.reserve_factor == result.governing_reserve_factor


def test_s03_asymmetric_outer_layers_are_out_of_scope() -> None:
    assessed = _assess(
        _three_layer(
            (_fastener("B1", threads=(False, False)),),
            outer_mm=(1.6, 2.0),
        ),
        (_fsu("fsu-si", _quantity(_SI_FSU_MPA, "MPa")),),
        (_load("B1", 10000.0),),
    )
    result = assessed.results[0]
    assert result.configuration is None
    assert result.check.applicability is AssessmentApplicability.OUT_OF_SCOPE
    assert result.check.applicability_basis == "asymmetric_outer_layers"
    assert result.check.evaluation is AssessmentEvaluation.NOT_EVALUATED
    assert result.check.method_id is None
    assert result.governing_reserve_factor is None
    assert result.governing_shear_plane_id is None
    assert assessed.summary.completeness.value == "incomplete"
    assert assessed.summary.verdict is AssessmentVerdict.NOT_EVALUATED
    for plane in result.planes:
        assert plane.plane_load is None
        assert plane.shear_area is None
        assert plane.fsu is None
        assert plane.allowable_load is None
        assert plane.reserve_factor is None


def test_s10_thread_minor_area_selects_allowable_and_governs() -> None:
    assert _THREAD_ALLOWABLE_N == 4899.0
    area = _quantity(_THREAD_AREA_MM2, "mm**2")
    claim = _fsu("fsu-si", _quantity(_SI_FSU_MPA, "MPa"))
    threaded = _assess(
        _two_layer((_fastener("B1", threads=(True,), thread_minor_area=area),)),
        (claim,),
        (_load("B1", _THREAD_ALLOWABLE_N),),
    )
    plane = threaded.results[0].planes[0]
    assert plane.shear_area is area
    assert plane.allowable_load is not None
    assert plane.allowable_load.convert_to("N").value == 4899.0
    assert threaded.results[0].governing_reserve_factor == 1.0
    assert plane.allowable_load.convert_to("N").value != _SI_ALLOWABLE_N

    missing_area = _assess(
        _two_layer((_fastener("B1", threads=(True,)),)),
        (claim,),
        (_load("B1", 1000.0),),
    )
    blocked = missing_area.results[0]
    assert blocked.check.evaluation is AssessmentEvaluation.NOT_EVALUATED
    assert blocked.check.missing_inputs == ("thread_minor_area",)
    assert blocked.planes[0].plane_load is not None
    assert blocked.planes[0].plane_load.convert_to("N").value == 1000.0
    assert blocked.planes[0].shear_area is None
    assert blocked.planes[0].allowable_load is None
    assert blocked.governing_reserve_factor is None

    both_missing = _assess(
        _two_layer((_fastener("B1", threads=(True,)),)),
        (),
        (_load("B1", 1000.0),),
    )
    assert both_missing.results[0].check.missing_inputs == (
        "fsu_allowable:no_match",
        "thread_minor_area",
    )

    # The threaded plane is second, so a check that always keeps the first
    # plane cannot pass this governing-plane assertion.
    double = _assess(
        _three_layer(
            (_fastener("B1", threads=(False, True), thread_minor_area=area),),
        ),
        (claim,),
        (_load("B1", 10000.0),),
    )
    governed = double.results[0]
    shank, thread = governed.planes
    assert shank.allowable_load is not None
    assert thread.allowable_load is not None
    assert shank.plane_load is not None
    assert shank.plane_load.convert_to("N").value == 5000.0
    assert thread.plane_load is not None
    assert thread.plane_load.convert_to("N").value == 5000.0
    assert thread.allowable_load.convert_to("N").value == 4899.0
    assert shank.reserve_factor is not None
    assert thread.reserve_factor is not None
    assert thread.reserve_factor < shank.reserve_factor
    assert governed.governing_shear_plane_id == "P2"
    assert governed.governing_reserve_factor == 4899.0 / 5000.0


def test_s08_missing_or_ambiguous_fsu_keeps_summary_incomplete() -> None:
    passing = _fastener("B_ok")
    unmatched = _fastener("B_gap", designation="synthetic-fastener-other")
    no_match = _assess(
        _two_layer((passing, unmatched)),
        (_fsu("fsu-ok", _quantity(_SI_FSU_MPA, "MPa")),),
        (_load("B_ok", 1000.0), _load("B_gap", 1000.0)),
    )
    assert no_match.results[0].check.evaluation is AssessmentEvaluation.PASS
    gap = no_match.results[1]
    assert gap.check.evaluation is AssessmentEvaluation.NOT_EVALUATED
    assert gap.check.missing_inputs == ("fsu_allowable:no_match",)
    assert gap.fsu_match.status.value == "no_match"
    assert gap.planes[0].fsu is None
    assert gap.planes[0].shear_area is not None
    assert gap.governing_reserve_factor is None
    assert no_match.summary.completeness.value == "incomplete"
    assert no_match.summary.verdict is AssessmentVerdict.NOT_EVALUATED

    ambiguous_fastener = _fastener("B_amb", designation="synthetic-fastener-ambiguous")
    ambiguous = _assess(
        _two_layer((passing, ambiguous_fastener)),
        (
            _fsu("fsu-ok", _quantity(_SI_FSU_MPA, "MPa")),
            _fsu(
                "fsu-a",
                _quantity(_SI_FSU_MPA, "MPa"),
                designation="synthetic-fastener-ambiguous",
                statistical=StatisticalBasis.A_BASIS,
            ),
            _fsu(
                "fsu-b",
                _quantity(_SI_FSU_MPA, "MPa"),
                designation="synthetic-fastener-ambiguous",
                statistical=StatisticalBasis.B_BASIS,
            ),
        ),
        (_load("B_ok", 1000.0), _load("B_amb", 1000.0)),
    )
    assert ambiguous.results[0].check.evaluation is AssessmentEvaluation.PASS
    amb = ambiguous.results[1]
    assert amb.fsu_match.status.value == "ambiguous"
    assert amb.check.evaluation is AssessmentEvaluation.NOT_EVALUATED
    assert amb.check.missing_inputs == ("fsu_allowable:ambiguous",)
    assert amb.governing_reserve_factor is None
    assert ambiguous.summary.completeness.value == "incomplete"
    assert ambiguous.summary.verdict is AssessmentVerdict.NOT_EVALUATED


def test_s13_reserve_factor_uses_the_authored_ultimate_load() -> None:
    claim = _fsu("fsu-si", _quantity(_SI_FSU_MPA, "MPa"))
    assessed = _assess(
        _two_layer((_fastener("B1"),)),
        (claim,),
        (_load("B1", 3000.0),),
    )
    result = assessed.results[0]
    plane = result.planes[0]
    assert plane.plane_load is not None
    assert plane.allowable_load is not None
    demand_n = plane.plane_load.convert_to("N").value
    allowable_n = plane.allowable_load.convert_to("N").value
    assert demand_n == 3000.0
    assert result.governing_reserve_factor == allowable_n / demand_n
    assert result.governing_reserve_factor == _SI_ALLOWABLE_N / 3000.0


def test_zero_shear_load_passes_without_an_infinite_ratio() -> None:
    assessed = _assess(
        _two_layer((_fastener("B1"),)),
        (_fsu("fsu-si", _quantity(_SI_FSU_MPA, "MPa")),),
        (_load("B1", 0.0),),
    )
    result = assessed.results[0]
    assert result.check.evaluation is AssessmentEvaluation.PASS
    assert result.check.warnings == ("ZERO_SHEAR_LOAD",)
    assert result.governing_reserve_factor is None
    assert result.governing_shear_plane_id is None
    assert result.planes[0].reserve_factor is None
    assert result.planes[0].allowable_load is not None
    assert assessed.summary.verdict is AssessmentVerdict.PASS


def test_rivet_uses_nominal_shank_diameter_and_owner_warning() -> None:
    diameter = _quantity(4.0, "mm")
    claim = _fsu(
        "fsu-rivet",
        _quantity(_SI_FSU_MPA, "MPa"),
        kind=FastenerKind.RIVET,
        designation="synthetic-rivet-steel",
    )
    assessed = _assess(
        _two_layer(
            (
                _fastener(
                    "R1",
                    diameter=diameter,
                    kind=FastenerKind.RIVET,
                    designation="synthetic-rivet-steel",
                ),
            )
        ),
        (claim,),
        (_load("R1", 1000.0),),
    )
    result = assessed.results[0]
    area = result.planes[0].shear_area
    assert area is not None
    assert area.convert_to("mm**2").value == math.pi * 4.0 * 4.0 / 4.0
    assert result.check.warnings == ("RIVET_OWNER_CLASSIC_METHOD",)
    assert result.check.method_id == FASTENER_SHEAR_METHOD_ID
    assert result.check.method_revision == FASTENER_SHEAR_METHOD_REVISION


def test_load_set_must_name_each_assessment_fastener_once() -> None:
    assessment = _two_layer((_fastener("B1"), _fastener("B2")))
    claim = _fsu("fsu-si", _quantity(_SI_FSU_MPA, "MPa"))
    with pytest.raises(InvalidAssessmentError) as missing:
        _assess(assessment, (claim,), (_load("B1", 1000.0),))
    assert missing.value.code == "FASTENER_LOAD_MISMATCH"
    with pytest.raises(InvalidAssessmentError) as extra:
        _assess(
            _two_layer((_fastener("B1"),)),
            (claim,),
            (_load("B1", 1000.0), _load("OTHER", 1000.0)),
        )
    assert extra.value.code == "FASTENER_LOAD_MISMATCH"


def test_negative_resultant_is_rejected() -> None:
    with pytest.raises(InvalidAssessmentError) as exc_info:
        FastenerShearLoad("B1", _quantity(-1.0, "N"))
    assert exc_info.value.code == "NEGATIVE_SHEAR_LOAD"


def test_evaluated_check_cites_nasa_and_the_matched_allowable() -> None:
    claim = _fsu("fsu-si", _quantity(_SI_FSU_MPA, "MPa"))
    assessed = _assess(
        _two_layer((_fastener("B1"),)),
        (claim,),
        (_load("B1", 1000.0),),
    )
    check = assessed.results[0].check
    assert check.method_id == FASTENER_SHEAR_METHOD_ID
    assert check.method_revision == FASTENER_SHEAR_METHOD_REVISION
    assert check.sources == (NASA_STD_5020B_SHEAR_SOURCE, claim.source)
    assert check.check_id == "fastener_shear:B1"
    assert check.kind.value == "fastener_shear"
    assert check.required is True
