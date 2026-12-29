"""Net-section tension. ECSS-E-HB-32-23A Rev.1 section 9.3.3.

Section 9.5.2 is the cited worked example. Figure 9-15 and that example
take the stagger along the load and the spacing across the load. The
handbook lines ABCDF and ABCEG are the hole sequences B-C-D and B-C-E;
A, F and G are plate edges, not holes. Owner decision of 2026-10-27:
sigma_ult is Ftu.
"""

from __future__ import annotations

import math
from dataclasses import replace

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
    FastenerKind,
    FastenerShearLoad,
    FastenerShearPlane,
    JointConfiguration,
    MaterialFamily,
    MemberDefinition,
    MetalJointAssessmentInput,
    NetSectionDefinition,
    NetSectionGeometry,
    NetSectionReductionSource,
    NetSectionTensionSource,
    Provenance,
    Quantity,
    QuantityRange,
    ShearPlaneDefinition,
    StackLayerDefinition,
    assess_net_section,
    ecss_reduction_factor,
    staggered_path_hole_area_mm2,
)

_ECSS_NET = "ECSS-E-HB-32-23A-9.3.3"
_ECSS_KR = "ECSS-E-HB-32-23A-9.3.3.2"
_HOLES_MM = (
    ("B", 0.0, 0.0),
    ("C", 32.0, 25.0),
    ("D", 12.0, 50.0),
    ("E", 52.0, 62.0),
)


def _quantity(value: float, unit: str) -> Quantity:
    return Quantity(
        value=value,
        unit=unit,
        provenance=Provenance.USER_PROVIDED,
        confidence=1.0,
        source="synthetic net section",
    )


def _settings() -> AssessmentSettings:
    return AssessmentSettings(
        AllowableBasisMode.SINGLE_VALUE,
        None,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
    )


def _source() -> AssessmentSource:
    return AssessmentSource(
        source_id="synthetic-net-source",
        title="Synthetic controlled net-section allowable",
        revision="test",
        locator="contract test only; not a public table",
        public_url=None,
        scope="Net-section identity only; not a production allowable.",
        limitations=("No numerical production table is stored.",),
    )


def _member(member_id: str) -> MemberDefinition:
    return MemberDefinition(
        member_id=member_id,
        material_family=MaterialFamily.ALUMINIUM_ALLOY,
        material_designation="synthetic-alloy-A",
        product_form="sheet",
        condition="synthetic-T",
        direction="L",
    )


def _bolt(fastener_id: str, diameter_mm: float) -> FastenerAssessmentDefinition:
    return FastenerAssessmentDefinition(
        fastener_id=fastener_id,
        kind=FastenerKind.BOLT,
        material_family=MaterialFamily.STEEL,
        material_designation="synthetic-fastener-steel",
        product_form="bar",
        condition="synthetic-HT",
        direction="L",
        diameter=_quantity(diameter_mm, "mm"),
        hole_diameter=_quantity(diameter_mm, "mm"),
        shear_planes=(FastenerShearPlane("P1", False),),
    )


def _ftu(value: float, unit: str, allowable_id: str = "ftu-sheet") -> AllowableDefinition:
    return AllowableDefinition(
        allowable_id=allowable_id,
        property=AllowableProperty.FTU,
        basis=AllowableBasis.ULTIMATE,
        value=_quantity(value, unit),
        applicability=AllowableApplicability(
            material_family=MaterialFamily.ALUMINIUM_ALLOY,
            fastener_kind=None,
            material_designation="synthetic-alloy-A",
            product_form="sheet",
            condition="synthetic-T",
            direction="L",
            thickness_range=QuantityRange(_quantity(0.1, "mm"), _quantity(80.0, "mm")),
            diameter_range=None,
            edge_distance_ratio=None,
            temperature_range=QuantityRange(_quantity(200.0, "K"), _quantity(400.0, "K")),
            statistical_basis=None,
            joint_configuration=None,
        ),
        source=_source(),
    )


def _snapshot(*claims: AllowableDefinition) -> tuple[EmbeddedAllowableSnapshot, ...]:
    return (
        EmbeddedAllowableSnapshot(
            snapshot_id="snap-net",
            library_id="synthetic-controlled-library",
            library_revision="r1",
            allowables=claims,
        ),
    )


def _joint(
    fasteners: tuple[FastenerAssessmentDefinition, ...],
    net_sections: tuple[NetSectionDefinition, ...],
    thickness: Quantity,
) -> MetalJointAssessmentInput:
    return MetalJointAssessmentInput(
        members=(_member("M1"), _member("M2")),
        stack_layers=(
            StackLayerDefinition("L1", "M1", thickness),
            StackLayerDefinition("L2", "M2", thickness),
        ),
        shear_planes=(ShearPlaneDefinition("P1", "L1", "L2"),),
        fasteners=fasteners,
        design_temperature=_quantity(293.15, "K"),
        net_sections=net_sections,
    )


def _placed(fastener_id: str, x: Quantity, y: Quantity) -> FastenerShearLoad:
    return FastenerShearLoad(fastener_id, _quantity(1.0, "N"), x=x, y=y)


def _definition(
    *,
    geometry: NetSectionGeometry,
    reduction: NetSectionReductionSource,
    tension: NetSectionTensionSource,
    width: Quantity | None = None,
    holes_in_row: int | None = None,
    net_area: Quantity | None = None,
    angle: Quantity | None = None,
    tension_load: Quantity | None = None,
    factor: float | None = None,
    layer_id: str = "L1",
) -> NetSectionDefinition:
    return NetSectionDefinition(
        layer_id=layer_id,
        geometry=geometry,
        tension_source=tension,
        reduction_source=reduction,
        gross_width=width,
        holes_in_row=holes_in_row,
        net_area=net_area,
        tension_direction_angle=angle,
        tension_load=tension_load,
        reduction_factor=factor,
    )


def _layer(
    joint: MetalJointAssessmentInput,
    claims: tuple[AllowableDefinition, ...],
    loads: tuple[FastenerShearLoad, ...],
    layer_id: str = "L1",
):
    results = assess_net_section(joint, _settings(), _snapshot(*claims), loads)
    return next(item for item in results if item.layer_id == layer_id)


def test_section_9_5_2_paths_reproduce_the_handbook_areas() -> None:
    """ABCDF is B-C-D and ABCEG is B-C-E. Edges A, F and G are not holes."""

    diameter = 6.0
    thickness = 12.5
    bcd = staggered_path_hole_area_mm2(
        (0.0, 32.0, 12.0),
        (0.0, 25.0, 50.0),
        diameter,
        thickness,
    )
    bcd_bracket = 1.0 - (12.0 - 32.0) ** 2 / (4.0 * 25.0 * diameter)
    bcd_hand = thickness * diameter * (1.0 + max(0.0, bcd_bracket))
    assert bcd == bcd_hand
    # 12.5 * 6 * (1 + 1/3) is 100 in exact arithmetic. This binary value is
    # 100.00000000000001, so equality with the float 100.0 does not hold.
    assert bcd == 100.00000000000001
    assert round(bcd, 10) == 100.0

    bce = staggered_path_hole_area_mm2(
        (0.0, 32.0, 52.0),
        (0.0, 25.0, 62.0),
        diameter,
        thickness,
    )
    bce_bracket = 1.0 - (52.0 - 32.0) ** 2 / (4.0 * 37.0 * diameter)
    bce_hand = thickness * diameter * (1.0 + 0.0 + max(0.0, bce_bracket))
    assert bce == bce_hand
    assert bce == 4300.0 / 37.0
    assert round(bce, 1) == 116.2


def _handbook(
    *,
    positions: tuple[tuple[str, float, float], ...] = _HOLES_MM,
    angle: Quantity | None = None,
    reduction: NetSectionReductionSource = NetSectionReductionSource.AUTHORED,
    factor: float | None = 0.9,
    tension: Quantity | None = None,
    ftu_mpa: float = 427.0,
):
    if angle is None:
        angle = _quantity(0.0, "deg")
    if tension is None:
        tension = _quantity(50.0, "kN")
    fasteners = tuple(_bolt(fastener_id, 6.0) for fastener_id, _x, _y in positions)
    width = _quantity(100.0, "mm")
    sections = tuple(
        _definition(
            geometry=NetSectionGeometry.STAGGERED_PATHS,
            reduction=reduction,
            tension=NetSectionTensionSource.AUTHORED,
            width=width,
            angle=angle,
            tension_load=tension,
            factor=factor,
            layer_id=layer_id,
        )
        for layer_id in ("L1", "L2")
    )
    joint = _joint(fasteners, sections, _quantity(12.5, "mm"))
    loads = tuple(
        _placed(fastener_id, _quantity(x_mm, "mm"), _quantity(y_mm, "mm"))
        for fastener_id, x_mm, y_mm in positions
    )
    return joint, loads, (_ftu(ftu_mpa, "MPa"),)


def test_section_9_5_2_governing_path_capacity_and_reserve_factor() -> None:
    joint, loads, claims = _handbook()
    result = _layer(joint, claims, loads)
    assert result.governing_fastener_ids == ("B", "D")
    assert result.hole_area is not None
    assert result.net_area is not None
    assert result.hole_area.convert_to("mm**2").value == 141.0
    assert result.gross_area is not None
    assert result.gross_area.convert_to("mm**2").value == 1250.0
    assert result.net_area.convert_to("mm**2").value == 1109.0
    assert result.hole_fraction == 0.12
    assert result.reduction_factor == 0.9
    assert result.tension_load is not None
    assert result.tension_load.convert_to("N").value == 50000.0
    assert result.allowable_load is not None
    allowable_n = result.allowable_load.convert_to("N").value
    assert allowable_n == 0.9 * 427.0 * 1109.0
    assert abs(allowable_n / 426188.7 - 1.0) <= 1e-9
    assert result.reserve_factor == allowable_n / 50000.0
    assert result.reserve_factor is not None
    assert abs(result.reserve_factor / 8.523774 - 1.0) <= 1e-9
    assert result.check.evaluation is AssessmentEvaluation.PASS
    assert result.check.method_id == "ecss_net_section_tension"
    assert result.check.sources[0].source_id == _ECSS_NET
    assert _ECSS_KR not in {item.source_id for item in result.check.sources}
    assert result.ftu_allowable_ids == ("ftu-sheet",)


def test_section_9_5_2_curve_1_is_the_digitized_ordinate() -> None:
    joint, loads, claims = _handbook(
        reduction=NetSectionReductionSource.ECSS_CURVE_1,
        factor=None,
    )
    result = _layer(joint, claims, loads)
    assert result.hole_fraction == 0.12
    assert result.reduction_factor == 0.883
    assert result.reduction_factor == ecss_reduction_factor(
        NetSectionReductionSource.ECSS_CURVE_1,
        0.12,
    )
    source_ids = {item.source_id for item in result.check.sources}
    assert result.check.sources[0].source_id == _ECSS_NET
    assert _ECSS_KR in source_ids


def test_section_9_5_2_rotated_by_30_degrees_keeps_the_hole_area() -> None:
    angle = _quantity(30.0, "deg")
    alpha = angle.convert_to("rad").value
    cosine = math.cos(alpha)
    sine = math.sin(alpha)
    rotated = tuple(
        (fastener_id, u_mm * cosine - v_mm * sine, u_mm * sine + v_mm * cosine)
        for fastener_id, u_mm, v_mm in _HOLES_MM
    )
    joint, loads, claims = _handbook(positions=rotated, angle=angle)
    result = _layer(joint, claims, loads)
    assert result.governing_fastener_ids == ("B", "D")
    assert result.hole_area is not None
    assert result.hole_area.convert_to("mm**2").value == 141.0
    assert result.hole_fraction == 0.12


def test_straight_row_interpolates_curve_1_at_two_holes() -> None:
    """Two 4.8 mm holes, W = 30 mm, t = 1.6 mm, Ftu = 440 MPa, curve 1."""

    fasteners = (_bolt("B1", 4.8), _bolt("B2", 4.8))
    section = _definition(
        geometry=NetSectionGeometry.STRAIGHT_ROW,
        reduction=NetSectionReductionSource.ECSS_CURVE_1,
        tension=NetSectionTensionSource.AUTHORED,
        width=_quantity(30.0, "mm"),
        holes_in_row=2,
        tension_load=_quantity(1000.0, "N"),
    )
    joint = _joint(fasteners, (section, _definition_copy(section, "L2")), _quantity(1.6, "mm"))
    loads = (
        FastenerShearLoad("B1", _quantity(500.0, "N")),
        FastenerShearLoad("B2", _quantity(500.0, "N")),
    )
    result = _layer(joint, (_ftu(440.0, "MPa"),), loads)
    fraction = 2.0 * 4.8 / 30.0
    weight = (fraction - 0.30) / (0.35 - 0.30)
    kr = 0.918 + weight * (0.934 - 0.918)
    hole_mm2 = 2.0 * 4.8 * 1.6
    net_mm2 = 30.0 * 1.6 - hole_mm2
    capacity_n = kr * 440.0 * net_mm2
    assert fraction == 0.32
    assert result.hole_fraction == fraction
    assert result.reduction_factor == kr
    assert result.reduction_factor == ecss_reduction_factor(
        NetSectionReductionSource.ECSS_CURVE_1,
        fraction,
    )
    assert result.governing_fastener_ids == ()
    assert result.hole_area is not None
    assert result.net_area is not None
    assert result.hole_area.convert_to("mm**2").value == hole_mm2
    assert result.net_area.convert_to("mm**2").value == net_mm2
    assert net_mm2 == 32.64
    assert result.allowable_load is not None
    assert result.allowable_load.convert_to("N").value == capacity_n
    assert result.reserve_factor == capacity_n / 1000.0
    assert result.check.evaluation is AssessmentEvaluation.PASS


def _definition_copy(section: NetSectionDefinition, layer_id: str) -> NetSectionDefinition:
    return NetSectionDefinition(
        layer_id=layer_id,
        geometry=section.geometry,
        tension_source=section.tension_source,
        reduction_source=section.reduction_source,
        gross_width=section.gross_width,
        holes_in_row=section.holes_in_row,
        net_area=section.net_area,
        tension_direction_angle=section.tension_direction_angle,
        tension_load=section.tension_load,
        reduction_factor=section.reduction_factor,
    )


def test_imperial_straight_row_matches_the_inch_formula() -> None:
    """W = 1.5 in, two 0.25 in holes, t = 0.063 in, Ftu = 64 ksi, K_R = 0.9."""

    width = _quantity(1.5, "in")
    diameter = _quantity(0.25, "in")
    thickness = _quantity(0.063, "in")
    ftu = _quantity(64.0, "ksi")
    fasteners = (
        _bolt_quantity("B1", diameter),
        _bolt_quantity("B2", diameter),
    )
    section = _definition(
        geometry=NetSectionGeometry.STRAIGHT_ROW,
        reduction=NetSectionReductionSource.AUTHORED,
        tension=NetSectionTensionSource.AUTHORED,
        width=width,
        holes_in_row=2,
        tension_load=_quantity(1000.0, "lbf"),
        factor=0.9,
    )
    joint = _joint(fasteners, (section, _definition_copy(section, "L2")), thickness)
    loads = (
        FastenerShearLoad("B1", _quantity(500.0, "lbf")),
        FastenerShearLoad("B2", _quantity(500.0, "lbf")),
    )
    result = _layer(joint, (_ftu_quantity(ftu),), loads)
    width_mm = width.convert_to("mm").value
    diameter_mm = diameter.convert_to("mm").value
    thickness_mm = thickness.convert_to("mm").value
    net_mm2 = width_mm * thickness_mm - 2.0 * diameter_mm * thickness_mm
    expected_n = 0.9 * ftu.convert_to("MPa").value * net_mm2
    net_in2 = 1.5 * 0.063 - 2.0 * 0.25 * 0.063
    inch_lbf = 0.9 * 64.0 * net_in2 * 1000.0
    from_lbf = _quantity(inch_lbf, "lbf").convert_to("N").value
    assert result.hole_fraction == 2.0 * diameter_mm / width_mm
    assert result.allowable_load is not None
    assert result.allowable_load.convert_to("N").value == expected_n
    assert abs(from_lbf / expected_n - 1.0) <= 1e-9


def _bolt_quantity(fastener_id: str, diameter: Quantity) -> FastenerAssessmentDefinition:
    bolt = _bolt(fastener_id, 1.0)
    return FastenerAssessmentDefinition(
        fastener_id=bolt.fastener_id,
        kind=bolt.kind,
        material_family=bolt.material_family,
        material_designation=bolt.material_designation,
        product_form=bolt.product_form,
        condition=bolt.condition,
        direction=bolt.direction,
        diameter=diameter,
        hole_diameter=diameter,
        shear_planes=bolt.shear_planes,
    )


def _ftu_quantity(value: Quantity) -> AllowableDefinition:
    claim = _ftu(1.0, "MPa")
    return AllowableDefinition(
        allowable_id=claim.allowable_id,
        property=claim.property,
        basis=claim.basis,
        value=value,
        applicability=claim.applicability,
        source=claim.source,
    )


def test_imperial_handbook_positions_keep_the_metric_hole_area() -> None:
    positions = tuple(
        (
            fastener_id,
            _quantity(u_mm, "mm").convert_to("in").value,
            _quantity(v_mm, "mm").convert_to("in").value,
        )
        for fastener_id, u_mm, v_mm in _HOLES_MM
    )
    fasteners = tuple(
        _bolt_quantity(fastener_id, _quantity(6.0, "mm")) for fastener_id, _, _ in positions
    )
    width = _quantity(100.0, "mm")
    angle = _quantity(0.0, "deg")
    tension = _quantity(50.0, "kN")
    sections = tuple(
        _definition(
            geometry=NetSectionGeometry.STAGGERED_PATHS,
            reduction=NetSectionReductionSource.AUTHORED,
            tension=NetSectionTensionSource.AUTHORED,
            width=_quantity(width.convert_to("in").value, "in"),
            angle=angle,
            tension_load=tension,
            factor=0.9,
            layer_id=layer_id,
        )
        for layer_id in ("L1", "L2")
    )
    thickness = _quantity(_quantity(12.5, "mm").convert_to("in").value, "in")
    joint = _joint(fasteners, sections, thickness)
    loads = tuple(
        _placed(fastener_id, _quantity(x_in, "in"), _quantity(y_in, "in"))
        for fastener_id, x_in, y_in in positions
    )
    result = _layer(joint, (_ftu(427.0, "MPa"),), loads)
    assert result.hole_area is not None
    hole_mm2 = result.hole_area.convert_to("mm**2").value
    assert abs(hole_mm2 / 141.0 - 1.0) <= 1e-9
    assert result.net_area is not None
    net_mm2 = result.net_area.convert_to("mm**2").value
    assert abs(net_mm2 / 1109.0 - 1.0) <= 1e-9


def test_a_layer_without_a_definition_names_only_the_geometry() -> None:
    joint = _joint((_bolt("B1", 4.8),), (), _quantity(1.6, "mm"))
    loads = (FastenerShearLoad("B1", _quantity(100.0, "N")),)
    result = _layer(joint, (_ftu(440.0, "MPa"),), loads)
    assert result.check.missing_inputs == ("net_section_geometry",)
    assert result.check.evaluation is AssessmentEvaluation.NOT_EVALUATED
    assert result.check.method_id is None
    assert result.ftu is None
    assert result.reduction_factor is None


def test_staggered_paths_require_positions_and_one_diameter() -> None:
    width = _quantity(100.0, "mm")
    angle = _quantity(0.0, "deg")
    section = _definition(
        geometry=NetSectionGeometry.STAGGERED_PATHS,
        reduction=NetSectionReductionSource.AUTHORED,
        tension=NetSectionTensionSource.AUTHORED,
        width=width,
        angle=angle,
        tension_load=_quantity(100.0, "N"),
        factor=0.9,
    )
    same = (_bolt("B1", 6.0), _bolt("B2", 6.0))
    joint = _joint(same, (section, _definition_copy(section, "L2")), _quantity(2.0, "mm"))
    unplaced = (
        FastenerShearLoad("B1", _quantity(50.0, "N")),
        FastenerShearLoad("B2", _quantity(50.0, "N")),
    )
    missing_position = _layer(joint, (_ftu(440.0, "MPa"),), unplaced)
    assert missing_position.check.missing_inputs == ("fastener_positions",)

    mixed = (_bolt("B1", 4.8), _bolt("B2", 6.0))
    mixed_joint = _joint(mixed, (section, _definition_copy(section, "L2")), _quantity(2.0, "mm"))
    placed = (
        _placed("B1", _quantity(0.0, "mm"), _quantity(0.0, "mm")),
        _placed("B2", _quantity(10.0, "mm"), _quantity(20.0, "mm")),
    )
    missing_diameter = _layer(mixed_joint, (_ftu(440.0, "MPa"),), placed)
    assert missing_diameter.check.missing_inputs == ("net_section_mixed_diameters",)


def test_no_ligament_outside_curve_and_missing_hole_fraction() -> None:
    aligned = (_bolt("B1", 6.0), _bolt("B2", 6.0))
    staggered = _definition(
        geometry=NetSectionGeometry.STAGGERED_PATHS,
        reduction=NetSectionReductionSource.AUTHORED,
        tension=NetSectionTensionSource.AUTHORED,
        width=_quantity(10.0, "mm"),
        angle=_quantity(0.0, "deg"),
        tension_load=_quantity(100.0, "N"),
        factor=0.9,
    )
    joint = _joint(aligned, (staggered, _definition_copy(staggered, "L2")), _quantity(2.0, "mm"))
    loads = (
        _placed("B1", _quantity(0.0, "mm"), _quantity(0.0, "mm")),
        _placed("B2", _quantity(0.0, "mm"), _quantity(20.0, "mm")),
    )
    no_ligament = _layer(joint, (_ftu(440.0, "MPa"),), loads)
    assert no_ligament.check.missing_inputs == ("net_section_no_ligament",)
    assert no_ligament.net_area is None
    assert no_ligament.hole_area is not None
    assert no_ligament.hole_area.convert_to("mm**2").value == 24.0

    wide_hole = _definition(
        geometry=NetSectionGeometry.STRAIGHT_ROW,
        reduction=NetSectionReductionSource.ECSS_CURVE_1,
        tension=NetSectionTensionSource.AUTHORED,
        width=_quantity(6.0, "mm"),
        holes_in_row=1,
        tension_load=_quantity(100.0, "N"),
    )
    outside_joint = _joint(
        (_bolt("B1", 4.8),),
        (wide_hole, _definition_copy(wide_hole, "L2")),
        _quantity(1.6, "mm"),
    )
    outside = _layer(
        outside_joint,
        (_ftu(440.0, "MPa"),),
        (FastenerShearLoad("B1", _quantity(100.0, "N")),),
    )
    assert outside.hole_fraction == 4.8 / 6.0
    assert outside.check.missing_inputs == ("kr_outside_ecss_curve",)
    assert outside.reduction_factor is None

    authored = _definition(
        geometry=NetSectionGeometry.AUTHORED_NET_AREA,
        reduction=NetSectionReductionSource.ECSS_CURVE_1,
        tension=NetSectionTensionSource.AUTHORED,
        net_area=_quantity(10.0, "mm**2"),
        tension_load=_quantity(100.0, "N"),
    )
    authored_joint = _joint(
        (_bolt("B1", 4.8),),
        (authored, _definition_copy(authored, "L2")),
        _quantity(1.6, "mm"),
    )
    no_fraction = _layer(
        authored_joint,
        (_ftu(440.0, "MPa"),),
        (FastenerShearLoad("B1", _quantity(100.0, "N")),),
    )
    assert no_fraction.hole_fraction is None
    assert no_fraction.check.missing_inputs == ("net_section_hole_fraction",)


def test_zero_tension_passes_without_a_reserve_factor() -> None:
    section = _definition(
        geometry=NetSectionGeometry.STRAIGHT_ROW,
        reduction=NetSectionReductionSource.AUTHORED,
        tension=NetSectionTensionSource.AUTHORED,
        width=_quantity(30.0, "mm"),
        holes_in_row=1,
        tension_load=_quantity(0.0, "N"),
        factor=1.0,
    )
    joint = _joint(
        (_bolt("B1", 4.8),),
        (section, _definition_copy(section, "L2")),
        _quantity(1.6, "mm"),
    )
    result = _layer(
        joint,
        (_ftu(440.0, "MPa"),),
        (FastenerShearLoad("B1", _quantity(0.0, "N")),),
    )
    assert result.check.evaluation is AssessmentEvaluation.PASS
    assert result.check.warnings == ("ZERO_TENSION_LOAD",)
    assert result.reserve_factor is None
    assert result.allowable_load is not None
    assert result.check.applicability is AssessmentApplicability.APPLICABLE


def test_fastener_load_sum_adds_layer_shares_of_two_fasteners() -> None:
    """Symmetric double shear. Outers take half of each resultant magnitude."""

    from jointbution.core import layer_bearing_share

    assert layer_bearing_share(JointConfiguration.SYMMETRIC_DOUBLE_SHEAR, 0, 3) == 0.5
    assert layer_bearing_share(JointConfiguration.SYMMETRIC_DOUBLE_SHEAR, 1, 3) == 1.0
    fasteners = tuple(
        FastenerAssessmentDefinition(
            fastener_id=fastener_id,
            kind=FastenerKind.BOLT,
            material_family=MaterialFamily.STEEL,
            material_designation="synthetic-fastener-steel",
            product_form="bar",
            condition="synthetic-HT",
            direction="L",
            diameter=_quantity(4.8, "mm"),
            hole_diameter=_quantity(4.8, "mm"),
            shear_planes=(FastenerShearPlane("P1", False), FastenerShearPlane("P2", False)),
        )
        for fastener_id in ("F1", "F2")
    )
    section = _definition(
        geometry=NetSectionGeometry.STRAIGHT_ROW,
        reduction=NetSectionReductionSource.AUTHORED,
        tension=NetSectionTensionSource.FASTENER_LOAD_SUM,
        width=_quantity(40.0, "mm"),
        holes_in_row=2,
        factor=1.0,
    )
    sections = tuple(_definition_copy(section, layer_id) for layer_id in ("L1", "L2", "L3"))
    joint = MetalJointAssessmentInput(
        members=(
            _member("M1"),
            MemberDefinition(
                member_id="M2",
                material_family=MaterialFamily.ALUMINIUM_ALLOY,
                material_designation="synthetic-alloy-A",
                product_form="sheet",
                condition="synthetic-T",
                direction="L",
            ),
            _member("M3"),
        ),
        stack_layers=(
            StackLayerDefinition("L1", "M1", _quantity(1.6, "mm")),
            StackLayerDefinition("L2", "M2", _quantity(2.0, "mm")),
            StackLayerDefinition("L3", "M3", _quantity(1.6, "mm")),
        ),
        shear_planes=(
            ShearPlaneDefinition("P1", "L1", "L2"),
            ShearPlaneDefinition("P2", "L2", "L3"),
        ),
        fasteners=fasteners,
        design_temperature=_quantity(293.15, "K"),
        net_sections=sections,
    )
    loads = (
        FastenerShearLoad("F1", _quantity(4000.0, "N")),
        FastenerShearLoad("F2", _quantity(2000.0, "N")),
    )
    results = assess_net_section(joint, _settings(), _snapshot(_ftu(440.0, "MPa")), loads)
    assert results[0].configuration is JointConfiguration.SYMMETRIC_DOUBLE_SHEAR
    tensions = tuple(
        item.tension_load.convert_to("N").value for item in results if item.tension_load is not None
    )
    assert tensions == (3000.0, 6000.0, 3000.0)
    assert all(
        item.tension_load is not None and item.tension_load.provenance is Provenance.DERIVED
        for item in results
    )


@pytest.mark.parametrize("imperial", [False, True])
def test_clearance_holes_set_the_net_area(imperial: bool) -> None:
    # Five 5.1 mm holes in W = 100, t = 1.6: A_net = (100 - 25.5) * 1.6 = 119.2 mm2.
    # The nominal 4.8 mm would give 121.6 mm2.
    def length(value_mm: float) -> Quantity:
        return _quantity(value_mm / 25.4, "in") if imperial else _quantity(value_mm, "mm")

    bolts = tuple(
        replace(_bolt(f"F{index}", 4.8), hole_diameter=length(5.1)) for index in range(5)
    )
    section = _definition(
        geometry=NetSectionGeometry.STRAIGHT_ROW,
        reduction=NetSectionReductionSource.AUTHORED,
        tension=NetSectionTensionSource.AUTHORED,
        width=length(100.0),
        holes_in_row=5,
        factor=1.0,
        tension_load=_quantity(1000.0, "N"),
    )
    other = replace(section, layer_id="L2")
    thickness = length(1.6)
    loads = tuple(_placed(item.fastener_id, length(0.0), length(0.0)) for item in bolts)
    claims = (_ftu(427.0, "MPa"),)
    result = _layer(_joint(bolts, (section, other), thickness), claims, loads)
    assert result.net_area is not None
    assert result.net_area.convert_to("mm**2").value == pytest.approx(119.2, rel=1e-9)
    unstated = (*bolts[:4], replace(bolts[4], hole_diameter=None))
    missing = _layer(_joint(unstated, (section, other), thickness), claims, loads)
    assert missing.reserve_factor is None
    assert "hole_diameter" in missing.check.missing_inputs
