"""Member bearing. Ultimate Fbru only; synthetic claims plus the public library.

ECSS-E-HB-32-23A Rev.1 section 9.3.4 Eq. 9.3.22 and Eq. 9.3.24.
MIL-HDBK-5J section 1.4.7.1: e/D 1.5 and 2.0, linear interpolation between
them, no use below 1.5, no extrapolation above 2.0, t/D from 0.25 to 0.50.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from jointbution.core import (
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
    EmbeddedAllowableSnapshot,
    FastenerAssessmentDefinition,
    FastenerEdgeDistance,
    FastenerKind,
    FastenerShearLoad,
    FastenerShearPlane,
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
    assess_member_bearing,
)
from jointbution.io import loads_allowable_library

_LIBRARY = Path(__file__).resolve().parents[1] / "libraries" / "mil_hdbk_5j_rt.json"


def _quantity(value: float, unit: str) -> Quantity:
    return Quantity(
        value=value,
        unit=unit,
        provenance=Provenance.USER_PROVIDED,
        confidence=1.0,
        source="synthetic bearing",
    )


def _settings(
    *,
    statistical: StatisticalBasis | None = None,
) -> AssessmentSettings:
    if statistical is None:
        return AssessmentSettings(
            AllowableBasisMode.SINGLE_VALUE,
            None,
            AssessmentCheckSet.PUBLIC_NASA_MIL,
        )
    return AssessmentSettings(
        AllowableBasisMode.STATISTICAL_BASIS,
        statistical,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
    )


def _source() -> AssessmentSource:
    return AssessmentSource(
        source_id="synthetic-bearing-source",
        title="Synthetic controlled bearing allowable",
        revision="test",
        locator="contract test only; not a public table",
        public_url=None,
        scope="Bearing-check identity only; not a production allowable.",
        limitations=("No numerical production table is stored.",),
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


def _range(low: float, high: float, unit: str) -> QuantityRange:
    return QuantityRange(_quantity(low, unit), _quantity(high, unit))


def _fbru(
    allowable_id: str,
    ksi: float,
    edge_ratio: float | None,
    *,
    designation: str = "synthetic-alloy-A",
    statistical: StatisticalBasis | None = None,
    thickness: QuantityRange | None = None,
) -> AllowableDefinition:
    ratio = None if edge_ratio is None else _quantity(edge_ratio, "dimensionless")
    return AllowableDefinition(
        allowable_id=allowable_id,
        property=AllowableProperty.FBRU,
        basis=AllowableBasis.ULTIMATE,
        value=_quantity(ksi, "ksi"),
        applicability=AllowableApplicability(
            material_family=MaterialFamily.ALUMINIUM_ALLOY,
            fastener_kind=None,
            material_designation=designation,
            product_form="sheet",
            condition="synthetic-T",
            direction="L",
            thickness_range=thickness if thickness is not None else _range(0.1, 80.0, "mm"),
            diameter_range=None,
            edge_distance_ratio=ratio,
            temperature_range=_range(200.0, 400.0, "K"),
            statistical_basis=statistical,
            joint_configuration=None,
        ),
        source=_source(),
    )


def _bolt(
    diameter_mm: float,
    *,
    edges: tuple[tuple[str, float], ...] = (),
    threads: tuple[bool, ...] = (False,),
    fastener_id: str = "B1",
    hole_mm: float | None = -1.0,
) -> FastenerAssessmentDefinition:
    """A negative ``hole_mm`` means a hole of nominal size; None leaves it unstated."""

    hole = diameter_mm if hole_mm is not None and hole_mm < 0.0 else hole_mm
    return FastenerAssessmentDefinition(
        fastener_id=fastener_id,
        kind=FastenerKind.BOLT,
        material_family=MaterialFamily.STEEL,
        material_designation="synthetic-fastener-steel",
        product_form="bar",
        condition="synthetic-HT",
        direction="L",
        diameter=_quantity(diameter_mm, "mm"),
        hole_diameter=None if hole is None else _quantity(hole, "mm"),
        shear_planes=tuple(
            FastenerShearPlane(f"P{index + 1}", flag) for index, flag in enumerate(threads)
        ),
        edge_distances=tuple(
            FastenerEdgeDistance(layer_id, _quantity(edge_mm, "mm"))
            for layer_id, edge_mm in edges
        ),
    )


def _joint(
    thicknesses_mm: tuple[float, ...],
    fastener: FastenerAssessmentDefinition,
    *,
    designations: tuple[str, ...] | None = None,
) -> MetalJointAssessmentInput:
    count = len(thicknesses_mm)
    if designations is None:
        names = tuple("synthetic-alloy-A" for _ in range(count))
    else:
        names = designations
    members = tuple(_member(f"M{index + 1}", name) for index, name in enumerate(names))
    layers = tuple(
        StackLayerDefinition(f"L{index + 1}", f"M{index + 1}", _quantity(thickness, "mm"))
        for index, thickness in enumerate(thicknesses_mm)
    )
    planes = tuple(
        ShearPlaneDefinition(f"P{index + 1}", f"L{index + 1}", f"L{index + 2}")
        for index in range(count - 1)
    )
    return MetalJointAssessmentInput(
        members=members,
        stack_layers=layers,
        shear_planes=planes,
        fasteners=(fastener,),
        design_temperature=_quantity(293.15, "K"),
    )


def _load(fastener_id: str, resultant_n: float) -> FastenerShearLoad:
    return FastenerShearLoad(fastener_id, _quantity(resultant_n, "N"))


def _snapshot(*claims: AllowableDefinition) -> tuple[EmbeddedAllowableSnapshot, ...]:
    return (
        EmbeddedAllowableSnapshot(
            snapshot_id="snap-bearing",
            library_id="synthetic-controlled-library",
            library_revision="r1",
            allowables=claims,
        ),
    )


def _one(
    assessment: MetalJointAssessmentInput,
    claims: tuple[AllowableDefinition, ...],
    resultant_n: float,
    *,
    statistical: StatisticalBasis | None = None,
) -> tuple:
    return assess_member_bearing(
        assessment,
        _settings(statistical=statistical),
        _snapshot(*claims),
        (_load(assessment.fasteners[0].fastener_id, resultant_n),),
    )


def _ksi(value: float) -> Quantity:
    return _quantity(value, "ksi")


def test_edge_ratio_interpolation_does_not_extrapolate() -> None:
    pair = (
        _fbru("fbru-1.5", 104.0, 1.5),
        _fbru("fbru-2.0", 129.0, 2.0),
    )
    sanity = _joint((1.6, 1.6), _bolt(4.8, edges=(("L1", 8.4), ("L2", 8.4))))
    results = _one(sanity, pair, 1000.0)
    expected_mpa = _ksi(116.5).convert_to("MPa").value
    for result in results:
        assert result.fbru is not None
        assert result.fbru.unit == "MPa"
        assert result.fbru.provenance is Provenance.DERIVED
        assert result.fbru.value == expected_mpa
        assert result.fbru_allowable_ids == ("fbru-1.5", "fbru-2.0")
        assert result.allowable_load is not None
        assert result.allowable_load.value == expected_mpa * 4.8 * 1.6
        assert result.check.evaluation is AssessmentEvaluation.PASS
        assert result.check.sources[0].source_id == "ECSS-E-HB-32-23A-9.3.4"
        assert result.check.sources[0].public_url == (
            "https://ecss.nl/hbstms/"
            "ecss-e-hb-32-23a-rev-1-threaded-fasteners-handbook-6-february-2023/"
        )

    ignored = (*pair, _fbru("fbru-unstated", 10.0, None))
    with_unstated = _one(sanity, ignored, 1000.0)
    assert with_unstated[0].fbru is not None
    assert with_unstated[0].fbru.value == expected_mpa

    # Thickness 4 mm keeps t/D = 0.40 inside 0.25-0.50, so e/D = 2.4 is the rule under test.
    above = _joint((4.0, 4.0), _bolt(10.0, edges=(("L1", 24.0), ("L2", 24.0))))
    above_result = _one(above, pair, 1000.0)[0]
    assert above_result.fbru == pair[1].value
    assert above_result.fbru_allowable_ids == ("fbru-2.0",)
    assert above_result.edge_distance_ratio == 2.4

    exact_two = _joint((1.6, 1.6), _bolt(4.0, edges=(("L1", 8.0), ("L2", 8.0))))
    only_two = (_fbru("fbru-2.0", 129.0, 2.0),)
    exact_two_result = _one(exact_two, only_two, 1000.0)[0]
    assert exact_two_result.fbru == only_two[0].value
    assert exact_two_result.edge_distance_ratio == 2.0
    assert exact_two_result.check.evaluation is AssessmentEvaluation.PASS

    exact_one = _joint((1.6, 1.6), _bolt(4.0, edges=(("L1", 6.0), ("L2", 6.0))))
    only_one = (_fbru("fbru-1.5", 104.0, 1.5),)
    exact_one_result = _one(exact_one, only_one, 1000.0)[0]
    assert exact_one_result.fbru == only_one[0].value
    assert exact_one_result.edge_distance_ratio == 1.5

    below = _joint((40.0, 40.0), _bolt(100.0, edges=(("L1", 149.0), ("L2", 149.0))))
    below_result = _one(below, pair, 1000.0)[0]
    assert below_result.check.missing_inputs == ("bearing_e_over_d_below_1_5",)
    assert below_result.fbru is None
    assert below_result.reserve_factor is None

    missing_low = _joint((1.6, 1.6), _bolt(4.0, edges=(("L1", 7.0), ("L2", 7.0))))
    missing_low_result = _one(missing_low, only_two, 1000.0)[0]
    assert missing_low_result.edge_distance_ratio == 1.75
    assert missing_low_result.check.missing_inputs == ("fbru_e_over_d_1.5",)
    assert missing_low_result.fbru is None

    ambiguous = (
        _fbru("fbru-2.0-a", 129.0, 2.0),
        _fbru("fbru-2.0-b", 130.0, 2.0),
    )
    ambiguous_joint = _joint((1.6, 1.6), _bolt(4.0, edges=(("L1", 8.0), ("L2", 8.0))))
    ambiguous_result = _one(ambiguous_joint, ambiguous, 1000.0)[0]
    assert ambiguous_result.check.missing_inputs == ("fbru:ambiguous_at_e_over_d",)


@pytest.mark.parametrize("imperial", [False, True])
def test_edge_ratio_uses_the_hole_as_in_ecss_example_9_5(imperial: bool) -> None:
    """ECSS-E-HB-32-23A Rev.1 printed page 154, flange 2.

    ``a_l/D_h`` is 12/6.5. The handbook prints an ultimate bearing stress of
    822.6 MPa between 689 and 882 MPa.
    """

    pair = (
        replace(_fbru("low", 1.0, 1.5), value=_quantity(689.0, "MPa")),
        replace(_fbru("high", 1.0, 2.0), value=_quantity(882.0, "MPa")),
    )
    unit, scale = ("in", 25.4) if imperial else ("mm", 1.0)
    base = _bolt(6.0, edges=(("L1", 12.0), ("L2", 12.0)), hole_mm=6.5)
    fastener = replace(
        base,
        diameter=_quantity(6.0 / scale, unit),
        hole_diameter=_quantity(6.5 / scale, unit),
        edge_distances=tuple(
            FastenerEdgeDistance(layer_id, _quantity(12.0 / scale, unit))
            for layer_id in ("L1", "L2")
        ),
    )
    result = _one(_joint((3.0, 3.0), fastener), pair, 2300.0)[0]
    ratio = 12.0 / 6.5
    stress = 689.0 + (ratio - 1.5) / 0.5 * (882.0 - 689.0)
    assert result.edge_distance_ratio == pytest.approx(ratio, rel=1e-12)
    assert result.fbru is not None and result.allowable_load is not None
    assert result.fbru.value == pytest.approx(stress, rel=1e-12)
    assert result.fbru.value == pytest.approx(822.6, abs=0.05)
    # Eq. 9.3.22 keeps the fastener diameter in the bearing area.
    assert result.allowable_load.value == pytest.approx(stress * 6.0 * 3.0, rel=1e-12)
    # The nominal ratio is 2.0. It would have used 882 MPa.
    assert result.fbru.value < 0.94 * 882.0


def test_hole_moves_the_edge_ratio_below_the_table_and_must_be_stated() -> None:
    pair = (_fbru("fbru-1.5", 104.0, 1.5), _fbru("fbru-2.0", 129.0, 2.0))
    edges = (("L1", 9.5), ("L2", 9.5))
    clearance = _one(_joint((2.0, 2.0), _bolt(6.0, edges=edges, hole_mm=6.6)), pair, 100.0)[0]
    assert clearance.check.missing_inputs == ("bearing_e_over_d_below_1_5",)
    fitted = _one(_joint((2.0, 2.0), _bolt(6.0, edges=edges)), pair, 100.0)[0]
    assert fitted.check.evaluation is AssessmentEvaluation.PASS
    silent = _one(_joint((2.0, 2.0), _bolt(6.0, edges=edges, hole_mm=None)), pair, 100.0)[0]
    assert silent.check.missing_inputs == ("hole_diameter",)
    assert silent.edge_distance_ratio is None
    assert silent.reserve_factor is None


def test_thickness_ratio_divides_by_the_hole() -> None:
    """ECSS-E-HB-32-23A Rev.1 printed page 146 writes ``t/D_h``.

    A 6 mm bolt in a 6.6 mm hole: 1.5/6.6 = 0.227 lies outside the table although
    1.5/6 = 0.25 does not, and 3.2/6.6 = 0.485 lies inside although 3.2/6 does not.
    """

    claim = (_fbru("fbru-2.0", 129.0, 2.0),)
    edges = (("L1", 13.2), ("L2", 13.2))
    thin = _one(_joint((1.5, 1.5), _bolt(6.0, edges=edges, hole_mm=6.6)), claim, 100.0)[0]
    assert thin.check.missing_inputs == ("bearing_t_over_d_outside_0_25_0_50",)
    assert thin.thickness_diameter_ratio == 1.5 / 6.6
    fitted = _one(_joint((1.5, 1.5), _bolt(6.0, edges=edges)), claim, 100.0)[0]
    assert fitted.check.evaluation is AssessmentEvaluation.PASS
    thick = _one(_joint((3.2, 3.2), _bolt(6.0, edges=edges, hole_mm=6.6)), claim, 100.0)[0]
    assert thick.check.evaluation is AssessmentEvaluation.PASS
    # The bearing area keeps the fastener diameter.
    assert thick.allowable_load is not None and thick.fbru is not None
    assert thick.allowable_load.value == pytest.approx(
        6.0 * 3.2 * thick.fbru.convert_to("MPa").value, rel=1e-12
    )


def test_table_limits_do_not_depend_on_the_unit() -> None:
    """0.060 in over a 6.096 mm hole is 0.25, also when the inch entry rounds."""

    claim = (_fbru("fbru-1.5", 104.0, 1.5),)
    edges = (("L1", 9.144), ("L2", 9.144))
    joint = _joint((1.524, 1.524), _bolt(6.096, edges=edges))
    inches = replace(
        joint,
        stack_layers=tuple(
            replace(item, thickness=_quantity(0.060, "in")) for item in joint.stack_layers
        ),
    )
    for assessment in (joint, inches):
        result = _one(assessment, claim, 100.0)[0]
        assert result.check.evaluation is AssessmentEvaluation.PASS
        assert result.thickness_diameter_ratio == 0.25
        assert result.edge_distance_ratio == 1.5


def test_thickness_ratio_thread_and_missing_edge_stay_incomplete() -> None:
    claim = (_fbru("fbru-2.0", 129.0, 2.0),)
    for thickness, token in ((24.0, True), (51.0, True), (25.0, False), (50.0, False)):
        assessment = _joint(
            (thickness, thickness),
            _bolt(100.0, edges=(("L1", 200.0), ("L2", 200.0))),
        )
        result = _one(assessment, claim, 1.0)[0]
        if token:
            assert result.check.missing_inputs == ("bearing_t_over_d_outside_0_25_0_50",)
            assert result.fbru is None
            assert result.thickness_diameter_ratio == thickness / 100.0
        else:
            assert result.check.missing_inputs == ()
            assert result.fbru == claim[0].value
            assert result.reserve_factor is not None

    threaded = _joint(
        (1.6, 1.6, 1.6),
        _bolt(4.0, edges=(("L1", 8.0), ("L2", 8.0), ("L3", 8.0)), threads=(True, False)),
        designations=("synthetic-alloy-A", "synthetic-alloy-A", "synthetic-alloy-A"),
    )
    threaded_results = _one(threaded, claim, 1000.0)
    assert threaded_results[0].check.missing_inputs == ("bearing_thread_in_hole",)
    assert threaded_results[1].check.missing_inputs == ("bearing_thread_in_hole",)
    assert threaded_results[2].check.missing_inputs == ()
    assert threaded_results[2].check.evaluation is AssessmentEvaluation.PASS

    no_edge = _joint((1.6, 1.6), _bolt(4.8))
    unrelated = _fbru("fbru-other-alloy", 129.0, 2.0, designation="synthetic-alloy-B")
    no_edge_result = _one(no_edge, (unrelated,), 1000.0)[0]
    assert no_edge_result.check.missing_inputs == ("edge_distance", "fbru:no_match")
    assert no_edge_result.edge_distance is None
    assert no_edge_result.fbru is None

    edge_only = _one(no_edge, claim, 1000.0)[0]
    assert edge_only.check.missing_inputs == ("edge_distance",)
    assert edge_only.bearing_load is not None
    assert edge_only.thickness_diameter_ratio is not None


def test_single_shear_and_symmetric_double_shear_split_bearing_load() -> None:
    claim = (_fbru("fbru-2.0", 129.0, 2.0),)
    single = _joint((1.6, 2.0), _bolt(4.0, edges=(("L1", 8.0), ("L2", 8.0))))
    single_results = _one(single, claim, 1000.0)
    assert single_results[0].configuration is JointConfiguration.SINGLE_SHEAR
    assert single_results[0].bearing_load is not None
    assert single_results[1].bearing_load is not None
    assert single_results[0].bearing_load.value == 1000.0
    assert single_results[1].bearing_load.value == 1000.0

    double = _joint(
        (1.6, 2.0, 1.6),
        _bolt(4.0, edges=(("L1", 8.0), ("L2", 8.0), ("L3", 8.0)), threads=(False, False)),
        designations=("synthetic-alloy-A", "synthetic-alloy-B", "synthetic-alloy-A"),
    )
    both = (*claim, _fbru("fbru-middle", 129.0, 2.0, designation="synthetic-alloy-B"))
    double_results = _one(double, both, 1000.0)
    assert double_results[0].configuration is JointConfiguration.SYMMETRIC_DOUBLE_SHEAR
    assert double_results[0].bearing_load is not None
    assert double_results[1].bearing_load is not None
    assert double_results[2].bearing_load is not None
    assert double_results[0].bearing_load.value == 500.0
    assert double_results[0].bearing_load.provenance is Provenance.DERIVED
    assert double_results[1].bearing_load.value == 1000.0
    assert double_results[2].bearing_load.value == 500.0

    zero = _one(single, claim, 0.0)[0]
    assert zero.check.evaluation is AssessmentEvaluation.PASS
    assert zero.reserve_factor is None
    assert zero.check.warnings == ("ZERO_SHEAR_LOAD",)
    assert zero.check.applicability is AssessmentApplicability.APPLICABLE


def test_public_library_b_basis_interpolates_between_106_and_131_ksi() -> None:
    library_text = _LIBRARY.read_text(encoding="utf-8")
    snapshot = loads_allowable_library(library_text, snapshot_id="mil-hdbk-5j-snapshot")
    sheet = MemberDefinition(
        member_id="sheet",
        material_family=MaterialFamily.ALUMINIUM_ALLOY,
        material_designation="2024",
        product_form="sheet",
        condition="T3",
        direction="L",
    )
    other = MemberDefinition(
        member_id="other",
        material_family=MaterialFamily.STEEL,
        material_designation="synthetic-other-steel",
        product_form="plate",
        condition="synthetic-HT",
        direction="L",
    )
    diameter = _quantity(0.1875, "in")
    fastener = FastenerAssessmentDefinition(
        fastener_id="B1",
        kind=FastenerKind.BOLT,
        material_family=MaterialFamily.STEEL,
        material_designation="synthetic-fastener-steel",
        product_form="bar",
        condition="synthetic-HT",
        direction="L",
        diameter=diameter,
        hole_diameter=diameter,
        shear_planes=(FastenerShearPlane("P1", False),),
        edge_distances=(FastenerEdgeDistance("L1", _quantity(0.328125, "in")),),
    )
    assessment = MetalJointAssessmentInput(
        members=(sheet, other),
        stack_layers=(
            StackLayerDefinition("L1", "sheet", _quantity(0.063, "in")),
            StackLayerDefinition("L2", "other", _quantity(2.0, "mm")),
        ),
        shear_planes=(ShearPlaneDefinition("P1", "L1", "L2"),),
        fasteners=(fastener,),
        design_temperature=_quantity(293.15, "K"),
    )
    loads = (_load("B1", 1000.0),)
    statistical = assess_member_bearing(
        assessment,
        _settings(statistical=StatisticalBasis.B_BASIS),
        (snapshot,),
        loads,
    )[0]
    expected = _ksi(118.5).convert_to("MPa")
    assert statistical.fbru is not None
    # Interpolation is performed on the two converted MPa values. That result and
    # Quantity(118.5, "ksi") agree well inside the 1e-9 relative gate; they are
    # not required to be the same floating-point bit pattern.
    stress_gap = abs(statistical.fbru.value - expected.value) / abs(expected.value)
    assert stress_gap <= 1e-9
    assert statistical.fbru.unit == "MPa"
    assert statistical.fbru.provenance is Provenance.DERIVED
    assert statistical.fbru_allowable_ids == (
        "2024-T3-0p010-0p128-B-Fbru-ed1p5-sheet-L",
        "2024-T3-0p010-0p128-B-Fbru-ed2p0-sheet-L",
    )
    assert statistical.allowable_load is not None
    assert statistical.diameter is not None and statistical.thickness is not None
    diameter_mm = statistical.diameter.convert_to("mm").value
    thickness_mm = statistical.thickness.convert_to("mm").value
    assert statistical.allowable_load.value == (
        statistical.fbru.value * diameter_mm * thickness_mm
    )
    load_gap = abs(
        statistical.allowable_load.value - expected.value * diameter_mm * thickness_mm
    ) / abs(expected.value * diameter_mm * thickness_mm)
    assert load_gap <= 1e-9
    authored_ratio = _quantity(0.328125, "in").convert_to("mm").value / diameter_mm
    assert statistical.edge_distance_ratio == authored_ratio
    assert abs(authored_ratio - 1.75) / 1.75 <= 1e-9
    assert statistical.check.evaluation is AssessmentEvaluation.PASS
    assert [item.source_id for item in statistical.check.sources] == [
        "ECSS-E-HB-32-23A-9.3.4",
        "MIL-HDBK-5J-3.2.3.0(b1)",
    ]

    single = assess_member_bearing(
        assessment,
        _settings(),
        (snapshot,),
        loads,
    )[0]
    assert single.check.missing_inputs == ("fbru:ambiguous_at_e_over_d",)
    assert single.fbru is None
