"""Edge shear-out. ECSS-E-HB-32-23A Rev.1 section 9.3.5, Eq. 9.3.26 and 9.3.27.

Owner decision of 2026-10-27: ultimate reserve factor only, both check sets.
The synthetic Fsu of 270 MPa is not a handbook allowable.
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
    AnalysisSettings,
    AssessmentApplicability,
    AssessmentCheckSet,
    AssessmentCompleteness,
    AssessmentEvaluation,
    AssessmentSettings,
    AssessmentSource,
    AssessmentVerdict,
    EmbeddedAllowableSnapshot,
    FastenerAssessmentDefinition,
    FastenerEdgeDistance,
    FastenerKind,
    FastenerShearLoad,
    FastenerShearPlane,
    InvalidAssessmentError,
    JointConfiguration,
    MaterialFamily,
    MemberDefinition,
    MetalJointAssessmentInput,
    NetSectionDefinition,
    NetSectionGeometry,
    NetSectionReductionSource,
    NetSectionTensionSource,
    PlanarForceDefinition,
    Project,
    ProjectDocument,
    Provenance,
    Quantity,
    QuantityRange,
    RigidPlanarDefinition,
    RigidPlanarFastenerDefinition,
    ShearOutLengthRule,
    ShearPlaneDefinition,
    StackLayerDefinition,
    UnitSystem,
    assess_edge_shear_out,
    assess_fastener_shear,
    assess_joint,
    assess_member_bearing,
    assess_net_section,
    layer_bearing_share,
)
from jointbution.orchestration import assess_joint_bundle, solve_bundle

_POINTS_MM = (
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
        source="synthetic shear-out",
    )


def _settings(
    check_set: AssessmentCheckSet = AssessmentCheckSet.PUBLIC_NASA_MIL,
    rule: ShearOutLengthRule = ShearOutLengthRule.EDGE_MINUS_RADIUS,
) -> AssessmentSettings:
    return AssessmentSettings(AllowableBasisMode.SINGLE_VALUE, None, check_set, rule)


def _source(source_id: str = "synthetic-shear-out-source") -> AssessmentSource:
    return AssessmentSource(
        source_id=source_id,
        title="Synthetic controlled shear-out allowable",
        revision="test",
        locator="contract test only; not a public table",
        public_url=None,
        scope="Shear-out identity only; not a production allowable.",
        limitations=("No numerical production table is stored.",),
    )


def _range(low: float, high: float, unit: str) -> QuantityRange:
    return QuantityRange(_quantity(low, unit), _quantity(high, unit))


def _member(member_id: str, designation: str = "synthetic-alloy-A") -> MemberDefinition:
    return MemberDefinition(
        member_id=member_id,
        material_family=MaterialFamily.ALUMINIUM_ALLOY,
        material_designation=designation,
        product_form="sheet",
        condition="synthetic-T",
        direction="L",
    )


def _claim(
    allowable_id: str,
    property_name: AllowableProperty,
    basis: AllowableBasis,
    value: Quantity,
    *,
    fastener_kind: FastenerKind | None,
    designation: str | None,
    family: MaterialFamily | None,
    thickness: QuantityRange | None,
    diameter: QuantityRange | None,
    edge_ratio: float | None,
    joint: JointConfiguration | None,
    product_form: str | None = "sheet",
    condition: str | None = "synthetic-T",
) -> AllowableDefinition:
    ratio = None if edge_ratio is None else _quantity(edge_ratio, "dimensionless")
    return AllowableDefinition(
        allowable_id=allowable_id,
        property=property_name,
        basis=basis,
        value=value,
        applicability=AllowableApplicability(
            material_family=family,
            fastener_kind=fastener_kind,
            material_designation=designation,
            product_form=product_form,
            condition=condition,
            direction="L" if family is not None else None,
            thickness_range=thickness,
            diameter_range=diameter,
            edge_distance_ratio=ratio,
            temperature_range=_range(200.0, 400.0, "K"),
            statistical_basis=None,
            joint_configuration=joint,
        ),
        source=_source(f"source-{allowable_id}"),
    )


def _sheet_strength(
    allowable_id: str,
    property_name: AllowableProperty,
    value: float,
    unit: str,
) -> AllowableDefinition:
    return _claim(
        allowable_id,
        property_name,
        AllowableBasis.ULTIMATE,
        _quantity(value, unit),
        fastener_kind=None,
        designation="synthetic-alloy-A",
        family=MaterialFamily.ALUMINIUM_ALLOY,
        thickness=_range(0.1, 80.0, "mm"),
        diameter=None,
        edge_ratio=None,
        joint=None,
    )


def _snapshot(*claims: AllowableDefinition) -> tuple[EmbeddedAllowableSnapshot, ...]:
    return (
        EmbeddedAllowableSnapshot(
            snapshot_id="snap-shear-out",
            library_id="synthetic-controlled-library",
            library_revision="r1",
            allowables=claims,
        ),
    )


def _bolt(
    fastener_id: str,
    diameter: Quantity,
    edges: tuple[FastenerEdgeDistance, ...],
    planes: tuple[str, ...] = ("P1",),
) -> FastenerAssessmentDefinition:
    return FastenerAssessmentDefinition(
        fastener_id=fastener_id,
        kind=FastenerKind.BOLT,
        material_family=MaterialFamily.STEEL,
        material_designation="synthetic-fastener-steel",
        product_form="bar",
        condition="synthetic-HT",
        direction="L",
        diameter=diameter,
        hole_diameter=diameter,
        shear_planes=tuple(FastenerShearPlane(plane_id, False) for plane_id in planes),
        edge_distances=edges,
    )


def _edge(layer_id: str, edge_mm: float, angle: Quantity | None = None) -> FastenerEdgeDistance:
    return FastenerEdgeDistance(layer_id, _quantity(edge_mm, "mm"), angle)


_DEFAULT_TEMPERATURE = object()


def _single(
    *,
    diameter: Quantity,
    thickness: Quantity,
    edges: tuple[FastenerEdgeDistance, ...],
    net_sections: tuple[NetSectionDefinition, ...] = (),
    temperature: Quantity | None | object = _DEFAULT_TEMPERATURE,
) -> MetalJointAssessmentInput:
    """Build a two-layer joint. An omitted temperature is 293.15 K; None stays missing."""

    design_temperature: Quantity | None
    if temperature is _DEFAULT_TEMPERATURE:
        design_temperature = _quantity(293.15, "K")
    elif temperature is None or isinstance(temperature, Quantity):
        design_temperature = temperature
    else:
        raise AssertionError("temperature must be a Quantity, None, or omitted.")
    return MetalJointAssessmentInput(
        members=(_member("M1"), _member("M2")),
        stack_layers=(
            StackLayerDefinition("L1", "M1", thickness),
            StackLayerDefinition("L2", "M2", thickness),
        ),
        shear_planes=(ShearPlaneDefinition("P1", "L1", "L2"),),
        fasteners=(_bolt("B1", diameter, edges),),
        design_temperature=design_temperature,
        net_sections=net_sections,
    )


def _load(
    fastener_id: str,
    resultant: Quantity,
    *,
    qx: Quantity | None = None,
    qy: Quantity | None = None,
    x: Quantity | None = None,
    y: Quantity | None = None,
) -> FastenerShearLoad:
    return FastenerShearLoad(fastener_id, resultant, qx=qx, qy=qy, x=x, y=y)


def _one(
    assessment: MetalJointAssessmentInput,
    claims: tuple[AllowableDefinition, ...],
    load: FastenerShearLoad,
    settings: AssessmentSettings | None = None,
):
    results = assess_edge_shear_out(
        assessment,
        _settings() if settings is None else settings,
        _snapshot(*claims),
        (load,),
    )
    return results


@pytest.mark.parametrize("imperial", [False, True])
def test_two_diameter_limit_counts_the_hole(imperial: bool) -> None:
    """ECSS-E-HB-32-23A Rev.1 Figure 9-22 marks ``d`` on the hole.

    A 6 mm bolt 12.5 mm from the edge is over 2 bolt diameters away, but only
    12.5/6.6 hole diameters. The check must run.
    """

    unit, scale = ("in", 25.4) if imperial else ("mm", 1.0)
    base = _single(
        diameter=_quantity(6.0 / scale, unit),
        thickness=_quantity(2.0 / scale, unit),
        edges=tuple(
            FastenerEdgeDistance(layer_id, _quantity(12.5 / scale, unit))
            for layer_id in ("L1", "L2")
        ),
    )
    claims = (_sheet_strength("fsu-sheet", AllowableProperty.FSU, 270.0, "MPa"),)
    load = _load("B1", _quantity(3000.0, "N"))

    def with_hole(hole_mm: float | None) -> MetalJointAssessmentInput:
        hole = None if hole_mm is None else _quantity(hole_mm / scale, unit)
        return replace(base, fasteners=(replace(base.fasteners[0], hole_diameter=hole),))

    checked = _one(with_hole(6.6), claims, load)[0]
    assert checked.check.applicability is AssessmentApplicability.APPLICABLE
    assert checked.edge_distance_ratio == pytest.approx(12.5 / 6.6, rel=1e-12)
    # The owner's length rule keeps the nominal radius: 12.5 - 3 = 9.5 mm.
    assert checked.allowable_load is not None
    assert checked.allowable_load.value == pytest.approx(2.0 * 9.5 * 2.0 * 270.0, rel=1e-12)
    assert checked.reserve_factor == pytest.approx(10260.0 / 3000.0, rel=1e-12)

    unknown = _one(with_hole(None), claims, load)[0]
    assert unknown.check.applicability is AssessmentApplicability.UNDETERMINED
    assert unknown.check.missing_inputs == ("hole_diameter",)
    assert unknown.reserve_factor is None


@pytest.mark.parametrize("imperial", [False, True])
def test_exactly_two_diameters_is_checked(imperial: bool) -> None:
    """ECSS-E-HB-32-23A Rev.1 section 9.3.5 exempts more than ``2d``.

    2*(12 - 3)*2*200 = 7200 N against 10000 N is a reserve factor of 0.72.
    """

    unit, scale = ("in", 25.4) if imperial else ("mm", 1.0)

    def at(edge_mm: float):
        joint = _single(
            diameter=_quantity(6.0 / scale, unit),
            thickness=_quantity(2.0 / scale, unit),
            edges=tuple(
                FastenerEdgeDistance(layer_id, _quantity(edge_mm / scale, unit))
                for layer_id in ("L1", "L2")
            ),
        )
        claims = (_sheet_strength("fsu-sheet", AllowableProperty.FSU, 200.0, "MPa"),)
        return _one(joint, claims, _load("B1", _quantity(10000.0, "N")))[0]

    exact = at(12.0)
    assert exact.check.evaluation is AssessmentEvaluation.FAIL
    assert exact.reserve_factor == pytest.approx(0.72, rel=1e-12)
    assert at(12.01).check.applicability is AssessmentApplicability.NOT_APPLICABLE


def test_estimated_shear_strength_can_fail_a_layer_but_not_pass_it() -> None:
    """0.6*400 = 240 MPa gives 2*7*2*240 = 6720 N. A stated 200 MPa gives 5600 N."""

    joint = _single(
        diameter=_quantity(6.0, "mm"),
        thickness=_quantity(2.0, "mm"),
        edges=(_edge("L1", 10.0), _edge("L2", 10.0)),
    )
    ftu = (_sheet_strength("ftu-sheet", AllowableProperty.FTU, 400.0, "MPa"),)
    fsu = (*ftu, _sheet_strength("fsu-sheet", AllowableProperty.FSU, 200.0, "MPa"))

    screened = _one(joint, ftu, _load("B1", _quantity(6000.0, "N")))[0]
    assert screened.check.evaluation is AssessmentEvaluation.NOT_EVALUATED
    assert screened.reserve_factor == pytest.approx(1.12, rel=1e-12)
    stated = _one(joint, fsu, _load("B1", _quantity(6000.0, "N")))[0]
    assert stated.check.evaluation is AssessmentEvaluation.FAIL
    assert stated.reserve_factor == pytest.approx(5600.0 / 6000.0, rel=1e-12)
    overloaded = _one(joint, ftu, _load("B1", _quantity(8000.0, "N")))[0]
    assert overloaded.check.evaluation is AssessmentEvaluation.FAIL
    assert overloaded.check.missing_inputs == ()
    idle = _one(joint, ftu, _load("B1", _quantity(0.0, "N")))[0]
    assert idle.check.evaluation is AssessmentEvaluation.PASS


@pytest.mark.parametrize("turn_deg", [0.0, 90.0])
def test_force_along_the_edge_is_no_demand_in_any_axes(turn_deg: float) -> None:
    joint = _single(
        diameter=_quantity(6.0, "mm"),
        thickness=_quantity(2.0, "mm"),
        edges=tuple(
            _edge(layer_id, 10.0, _quantity(90.0 + turn_deg, "deg")) for layer_id in ("L1", "L2")
        ),
    )
    qx, qy = (1000.0, 0.0) if turn_deg == 0.0 else (0.0, 1000.0)
    load = _load("B1", _quantity(1000.0, "N"), qx=_quantity(qx, "N"), qy=_quantity(qy, "N"))
    claims = (_sheet_strength("ftu-sheet", AllowableProperty.FTU, 400.0, "MPa"),)
    result = _one(joint, claims, load)[0]
    assert result.edge_force is not None and result.edge_force.value == 0.0
    assert result.check.evaluation is AssessmentEvaluation.PASS


def test_unstated_hole_does_not_block_a_fastener_that_is_certainly_near() -> None:
    """A hole is never smaller than its fastener, so e/D below 2 settles it."""

    base = _single(
        diameter=_quantity(4.8, "mm"),
        thickness=_quantity(1.6, "mm"),
        edges=(_edge("L1", 8.0), _edge("L2", 8.0)),
    )
    joint = replace(base, fasteners=(replace(base.fasteners[0], hole_diameter=None),))
    claims = (_sheet_strength("fsu-sheet", AllowableProperty.FSU, 270.0, "MPa"),)
    result = _one(joint, claims, _load("B1", _quantity(3000.0, "N")))[0]
    assert result.reserve_factor == 4838.4 / 3000.0
    assert result.edge_distance_ratio is None


def test_load_components_and_positions_stay_paired() -> None:
    resultant = _quantity(3000.0, "N")
    with pytest.raises(InvalidAssessmentError) as incomplete:
        FastenerShearLoad("B1", resultant, qx=_quantity(3000.0, "N"))
    assert incomplete.value.code == "INCOMPLETE_LOAD_COMPONENTS"
    with pytest.raises(InvalidAssessmentError) as inconsistent:
        FastenerShearLoad(
            "B1",
            resultant,
            qx=_quantity(1000.0, "N"),
            qy=_quantity(0.0, "N"),
        )
    assert inconsistent.value.code == "INCONSISTENT_LOAD_COMPONENTS"
    with pytest.raises(InvalidAssessmentError) as position:
        FastenerShearLoad("B1", resultant, x=_quantity(1.0, "mm"))
    assert position.value.code == "INCOMPLETE_FASTENER_POSITION"
    legacy = FastenerShearLoad("B1", resultant)
    assert legacy.qx is None and legacy.x is None
    signed = FastenerShearLoad(
        "B1",
        resultant,
        qx=_quantity(-3000.0, "N"),
        qy=_quantity(0.0, "N"),
        x=_quantity(-2.0, "mm"),
        y=_quantity(4.0, "mm"),
    )
    assert signed.qx is not None
    assert signed.x is not None
    assert signed.x.convert_to("mm").value == -2.0


def test_shear_out_sanity_length_projection_and_applicability() -> None:
    diameter = _quantity(4.8, "mm")
    thickness = _quantity(1.6, "mm")
    claims = (_sheet_strength("fsu-sheet", AllowableProperty.FSU, 270.0, "MPa"),)
    assessment = _single(
        diameter=diameter,
        thickness=thickness,
        edges=(_edge("L1", 8.0), _edge("L2", 8.0)),
    )
    result = _one(assessment, claims, _load("B1", _quantity(3000.0, "N")))[0]
    length_mm = 8.0 - 4.8 / 2.0
    allowable_n = 2.0 * length_mm * 1.6 * 270.0
    assert result.shear_out_length is not None
    assert result.allowable_load is not None
    assert result.shear_out_length.convert_to("mm").value == length_mm
    assert length_mm == 5.6
    assert result.allowable_load.convert_to("N").value == allowable_n
    assert allowable_n == 4838.4
    assert result.reserve_factor == allowable_n / 3000.0
    assert result.check.evaluation is AssessmentEvaluation.PASS
    assert result.check.warnings == ("SHEAR_OUT_FULL_FORCE_ASSUMED",)
    assert result.fsu_estimated is False
    assert result.fsu_allowable_ids == ("fsu-sheet",)
    assert result.length_rule is ShearOutLengthRule.EDGE_MINUS_RADIUS

    forty = _one(
        assessment,
        claims,
        _load("B1", _quantity(3000.0, "N")),
        _settings(rule=ShearOutLengthRule.FORTY_DEGREE),
    )[0]
    forty_length = 8.0 - (4.8 / 2.0) * math.cos(math.radians(40.0))
    assert forty.shear_out_length is not None
    assert forty.shear_out_length.convert_to("mm").value == forty_length
    assert forty.length_rule is ShearOutLengthRule.FORTY_DEGREE

    angled = _single(
        diameter=diameter,
        thickness=thickness,
        edges=(
            _edge("L1", 8.0, _quantity(60.0, "deg")),
            _edge("L2", 8.0, _quantity(180.0, "deg")),
        ),
    )
    components = _load(
        "B1",
        _quantity(3000.0, "N"),
        qx=_quantity(3000.0, "N"),
        qy=_quantity(0.0, "N"),
    )
    projected = _one(angled, claims, components)
    toward_sixty = abs(3000.0 * math.cos(math.radians(60.0)))
    actual_sixty = projected[0].edge_force
    assert actual_sixty is not None
    assert abs(actual_sixty.convert_to("N").value / toward_sixty - 1.0) <= 1e-12
    assert projected[0].check.warnings == ()
    actual_one_eighty = projected[1].edge_force
    assert actual_one_eighty is not None
    assert actual_one_eighty.convert_to("N").value == 3000.0

    far = _single(
        diameter=diameter,
        thickness=thickness,
        edges=(_edge("L1", 9.7), _edge("L2", 9.7)),
    )
    skipped = _one(far, claims, _load("B1", _quantity(3000.0, "N")))[0]
    assert skipped.check.applicability is AssessmentApplicability.NOT_APPLICABLE
    assert skipped.check.applicability_basis == "edge_distance_ratio_above_2"
    assert skipped.check.missing_inputs == ()
    assert skipped.edge_distance_ratio == 9.7 / 4.8
    assert skipped.shear_out_length is None
    assert skipped.edge_force is None
    assert skipped.layer_force is None
    assert skipped.reserve_factor is None

    missing_edge = _single(diameter=diameter, thickness=thickness, edges=())
    incomplete = _one(missing_edge, claims, _load("B1", _quantity(3000.0, "N")))[0]
    assert incomplete.check.evaluation is AssessmentEvaluation.NOT_EVALUATED
    assert incomplete.check.missing_inputs == ("edge_distance",)
    assert incomplete.reserve_factor is None

    zero = _one(assessment, claims, _load("B1", _quantity(0.0, "N")))[0]
    assert zero.check.evaluation is AssessmentEvaluation.PASS
    assert zero.reserve_factor is None
    assert zero.check.warnings == ("SHEAR_OUT_FULL_FORCE_ASSUMED", "ZERO_SHEAR_LOAD")


def test_missing_fsu_uses_six_tenths_of_one_ftu_and_ambiguity_does_not() -> None:
    assessment = _single(
        diameter=_quantity(4.8, "mm"),
        thickness=_quantity(1.6, "mm"),
        edges=(_edge("L1", 8.0), _edge("L2", 8.0)),
    )
    load = _load("B1", _quantity(1000.0, "N"))
    estimated = _one(
        assessment,
        (_sheet_strength("ftu-sheet", AllowableProperty.FTU, 440.0, "MPa"),),
        load,
    )[0]
    assert estimated.fsu is not None
    assert estimated.fsu.convert_to("MPa").value == 264.0
    assert estimated.fsu.provenance is Provenance.DERIVED
    assert estimated.fsu_estimated is True
    assert estimated.fsu_allowable_ids == ("ftu-sheet",)
    assert "FSU_ESTIMATED_FROM_FTU" in estimated.check.warnings
    # 2*(8 - 2.4)*1.6*264 = 4730.88 N. The number is shown, but it does not pass.
    assert estimated.reserve_factor == pytest.approx(4.73088, rel=1e-12)
    assert estimated.check.evaluation is AssessmentEvaluation.NOT_EVALUATED
    assert estimated.check.missing_inputs == ("fsu:estimated_from_ftu",)
    assert "0.6 times" in estimated.fsu.source

    ambiguous = _one(
        assessment,
        (
            _sheet_strength("fsu-a", AllowableProperty.FSU, 270.0, "MPa"),
            _sheet_strength("fsu-b", AllowableProperty.FSU, 280.0, "MPa"),
            _sheet_strength("ftu-sheet", AllowableProperty.FTU, 440.0, "MPa"),
        ),
        load,
    )[0]
    assert ambiguous.check.missing_inputs == ("fsu:ambiguous",)
    assert ambiguous.fsu is None
    assert ambiguous.fsu_estimated is False
    assert "FSU_ESTIMATED_FROM_FTU" not in ambiguous.check.warnings

    blocked = _single(
        diameter=_quantity(4.8, "mm"),
        thickness=_quantity(1.6, "mm"),
        edges=(_edge("L1", 8.0), _edge("L2", 8.0)),
        temperature=None,
    )
    temperature = _one(
        blocked,
        (
            _sheet_strength("fsu-sheet", AllowableProperty.FSU, 270.0, "MPa"),
            _sheet_strength("ftu-sheet", AllowableProperty.FTU, 440.0, "MPa"),
        ),
        load,
    )[0]
    assert temperature.check.missing_inputs == ("fsu:missing_project_input",)
    assert temperature.fsu is None


def test_symmetric_double_shear_halves_the_outer_layer() -> None:
    assert layer_bearing_share(JointConfiguration.SYMMETRIC_DOUBLE_SHEAR, 0, 3) == 0.5
    assert layer_bearing_share(JointConfiguration.SYMMETRIC_DOUBLE_SHEAR, 1, 3) == 1.0
    assert layer_bearing_share(JointConfiguration.SINGLE_SHEAR, 0, 2) == 1.0
    edges = (_edge("L1", 8.0), _edge("L2", 8.0), _edge("L3", 8.0))
    fasteners = tuple(
        _bolt(fastener_id, _quantity(4.8, "mm"), edges, ("P1", "P2"))
        for fastener_id in ("F1", "F2")
    )
    net = tuple(
        NetSectionDefinition(
            layer_id=layer_id,
            geometry=NetSectionGeometry.STRAIGHT_ROW,
            tension_source=NetSectionTensionSource.FASTENER_LOAD_SUM,
            reduction_source=NetSectionReductionSource.AUTHORED,
            gross_width=_quantity(40.0, "mm"),
            holes_in_row=2,
            reduction_factor=1.0,
        )
        for layer_id in ("L1", "L2", "L3")
    )
    assessment = MetalJointAssessmentInput(
        members=(_member("M1"), _member("M2"), _member("M3")),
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
        net_sections=net,
    )
    loads = (
        _load(
            "F1",
            _quantity(4000.0, "N"),
            qx=_quantity(4000.0, "N"),
            qy=_quantity(0.0, "N"),
        ),
        _load(
            "F2",
            _quantity(2000.0, "N"),
            qx=_quantity(2000.0, "N"),
            qy=_quantity(0.0, "N"),
        ),
    )
    claims = (
        _sheet_strength("fsu-sheet", AllowableProperty.FSU, 270.0, "MPa"),
        _sheet_strength("ftu-sheet", AllowableProperty.FTU, 440.0, "MPa"),
    )
    # Angle 0 uses the component path. F_Q is then the shared qx.
    angled = MetalJointAssessmentInput(
        members=assessment.members,
        stack_layers=assessment.stack_layers,
        shear_planes=assessment.shear_planes,
        fasteners=tuple(
            _bolt(
                fastener.fastener_id,
                fastener.diameter,
                tuple(
                    _edge(layer_id, 8.0, _quantity(0.0, "deg"))
                    for layer_id in ("L1", "L2", "L3")
                ),
                ("P1", "P2"),
            )
            for fastener in fasteners
        ),
        design_temperature=assessment.design_temperature,
        net_sections=assessment.net_sections,
    )
    shear = assess_edge_shear_out(angled, _settings(), _snapshot(*claims), loads)
    forces = tuple(
        item.layer_force.convert_to("N").value for item in shear if item.layer_force is not None
    )
    edge_forces = tuple(
        item.edge_force.convert_to("N").value for item in shear if item.edge_force is not None
    )
    assert forces == (2000.0, 4000.0, 2000.0, 1000.0, 2000.0, 1000.0)
    assert edge_forces == forces
    assert shear[0].layer_force is not None
    assert shear[0].layer_force.provenance is Provenance.DERIVED
    nets = assess_net_section(assessment, _settings(), _snapshot(*claims), loads)
    tensions = tuple(
        item.tension_load.convert_to("N").value for item in nets if item.tension_load is not None
    )
    assert tensions == (3000.0, 6000.0, 3000.0)


def _net_row(layer_id: str) -> NetSectionDefinition:
    return NetSectionDefinition(
        layer_id=layer_id,
        geometry=NetSectionGeometry.STRAIGHT_ROW,
        tension_source=NetSectionTensionSource.FASTENER_LOAD_SUM,
        reduction_source=NetSectionReductionSource.AUTHORED,
        gross_width=_quantity(30.0, "mm"),
        holes_in_row=1,
        reduction_factor=1.0,
    )


def _joint_claims() -> tuple[AllowableDefinition, ...]:
    thickness = _range(1.0, 3.0, "mm")
    return (
        _claim(
            "fsu-bolt",
            AllowableProperty.FSU,
            AllowableBasis.ULTIMATE,
            _quantity(600.0, "MPa"),
            fastener_kind=FastenerKind.BOLT,
            designation="synthetic-fastener-steel",
            family=MaterialFamily.STEEL,
            thickness=None,
            diameter=None,
            edge_ratio=None,
            joint=None,
            product_form="bar",
            condition="synthetic-HT",
        ),
        _claim(
            "fbru-1.5",
            AllowableProperty.FBRU,
            AllowableBasis.ULTIMATE,
            _quantity(300.0, "ksi"),
            fastener_kind=None,
            designation="synthetic-alloy-A",
            family=MaterialFamily.ALUMINIUM_ALLOY,
            thickness=thickness,
            diameter=None,
            edge_ratio=1.5,
            joint=None,
        ),
        _claim(
            "fbru-2.0",
            AllowableProperty.FBRU,
            AllowableBasis.ULTIMATE,
            _quantity(300.0, "ksi"),
            fastener_kind=None,
            designation="synthetic-alloy-A",
            family=MaterialFamily.ALUMINIUM_ALLOY,
            thickness=thickness,
            diameter=None,
            edge_ratio=2.0,
            joint=None,
        ),
        _sheet_strength("ftu-sheet", AllowableProperty.FTU, 440.0, "MPa"),
        _sheet_strength("fsu-sheet", AllowableProperty.FSU, 270.0, "MPa"),
    )


def _joint_case(
    *,
    edge_mm: float,
    load_n: float,
    with_net: bool,
):
    sections = (_net_row("L1"), _net_row("L2")) if with_net else ()
    assessment = _single(
        diameter=_quantity(4.8, "mm"),
        thickness=_quantity(1.6, "mm"),
        edges=(_edge("L1", edge_mm), _edge("L2", edge_mm)),
        net_sections=sections,
    )
    return assess_joint(
        assessment,
        _settings(),
        _snapshot(*_joint_claims()),
        (_load("B1", _quantity(load_n, "N")),),
    )


_PUBLIC_IDS = (
    "fastener_shear:B1",
    "member_bearing:B1:L1",
    "member_bearing:B1:L2",
    "edge_shear_out:B1:L1",
    "edge_shear_out:B1:L2",
    "net_section_tension:L1",
    "net_section_tension:L2",
)


def test_missing_net_section_leaves_the_set_incomplete() -> None:
    assessed = _joint_case(edge_mm=9.7, load_n=1000.0, with_net=False)
    assert assessed.edge_shear_out
    assert assessed.net_section
    assert assessed.summary.required_check_ids == _PUBLIC_IDS
    assert assessed.summary.completeness is AssessmentCompleteness.INCOMPLETE
    assert assessed.summary.verdict is AssessmentVerdict.NOT_EVALUATED
    assert assessed.summary.incomplete_check_ids == (
        "net_section_tension:L1",
        "net_section_tension:L2",
    )
    assert assessed.summary.not_applicable_check_ids == (
        "edge_shear_out:B1:L1",
        "edge_shear_out:B1:L2",
    )
    assert assessed.summary.failed_check_ids == ()
    assert all(
        item.check.missing_inputs == ("net_section_geometry",) for item in assessed.net_section
    )


def test_failing_shear_out_fails_the_set() -> None:
    length_mm = 8.0 - 4.8 / 2.0
    allowable_n = 2.0 * length_mm * 1.6 * 270.0
    ratio = allowable_n / 6000.0
    assessed = _joint_case(edge_mm=8.0, load_n=6000.0, with_net=True)
    assert assessed.summary.required_check_ids == _PUBLIC_IDS
    assert assessed.summary.completeness is AssessmentCompleteness.COMPLETE
    assert assessed.summary.verdict is AssessmentVerdict.FAIL
    assert assessed.summary.failed_check_ids == (
        "edge_shear_out:B1:L1",
        "edge_shear_out:B1:L2",
    )
    assert assessed.summary.incomplete_check_ids == ()
    assert all(item.reserve_factor == ratio for item in assessed.edge_shear_out)
    assert all(
        item.check.evaluation is AssessmentEvaluation.FAIL for item in assessed.edge_shear_out
    )
    passed = (*assessed.fastener_shear, *assessed.member_bearing, *assessed.net_section)
    assert all(item.check.evaluation is AssessmentEvaluation.PASS for item in passed)


def test_an_underived_stack_is_out_of_scope() -> None:
    assessment = MetalJointAssessmentInput(
        members=(_member("M1"), _member("M2"), _member("M3")),
        stack_layers=(
            StackLayerDefinition("L1", "M1", _quantity(1.6, "mm")),
            StackLayerDefinition("L2", "M2", _quantity(2.0, "mm")),
            StackLayerDefinition("L3", "M3", _quantity(3.0, "mm")),
        ),
        shear_planes=(
            ShearPlaneDefinition("P1", "L1", "L2"),
            ShearPlaneDefinition("P2", "L2", "L3"),
        ),
        fasteners=(
            _bolt("B1", _quantity(4.8, "mm"), (), ("P1", "P2")),
        ),
        design_temperature=_quantity(293.15, "K"),
    )
    load = (_load("B1", _quantity(1000.0, "N")),)
    shear = assess_edge_shear_out(assessment, _settings(), (), load)
    nets = assess_net_section(assessment, _settings(), (), load)
    assert len(shear) == 3
    assert len(nets) == 3
    assert all(
        item.check.applicability is AssessmentApplicability.OUT_OF_SCOPE for item in shear
    )
    assert all(item.check.applicability_basis == "asymmetric_outer_layers" for item in shear)
    assert all(item.edge_distance is None and item.reserve_factor is None for item in shear)
    assert all(item.geometry is None and item.net_area is None for item in nets)


def test_imperial_shear_out_matches_the_inch_formula() -> None:
    """D = 0.25 in, t = 0.08 in, e = 0.40 in, Fsu = 39 ksi, load = 800 lbf."""

    diameter = _quantity(0.25, "in")
    thickness = _quantity(0.08, "in")
    edge = _quantity(0.40, "in")
    fsu = _quantity(39.0, "ksi")
    assessment = _single(
        diameter=diameter,
        thickness=thickness,
        edges=(
            FastenerEdgeDistance("L1", edge),
            FastenerEdgeDistance("L2", edge),
        ),
    )
    claim = _sheet_strength("fsu-sheet", AllowableProperty.FSU, 1.0, "MPa")
    claim = AllowableDefinition(
        allowable_id=claim.allowable_id,
        property=claim.property,
        basis=claim.basis,
        value=fsu,
        applicability=claim.applicability,
        source=claim.source,
    )
    result = _one(assessment, (claim,), _load("B1", _quantity(800.0, "lbf")))[0]
    edge_mm = edge.convert_to("mm").value
    diameter_mm = diameter.convert_to("mm").value
    thickness_mm = thickness.convert_to("mm").value
    fsu_mpa = fsu.convert_to("MPa").value
    length_mm = edge_mm - diameter_mm / 2.0
    expected_n = 2.0 * length_mm * thickness_mm * fsu_mpa
    length_in = 0.40 - 0.25 / 2.0
    inch_lbf = 2.0 * length_in * 0.08 * 39.0 * 1000.0
    from_lbf = _quantity(inch_lbf, "lbf").convert_to("N").value
    assert result.shear_out_length is not None
    assert result.allowable_load is not None
    assert result.shear_out_length.convert_to("mm").value == length_mm
    assert result.allowable_load.convert_to("N").value == expected_n
    assert abs(from_lbf / expected_n - 1.0) <= 1e-9
    load_n = _quantity(800.0, "lbf").convert_to("N").value
    assert result.reserve_factor == expected_n / load_n


def _derived(value: float, unit: str, source: str) -> Quantity:
    return Quantity(
        value=value,
        unit=unit,
        provenance=Provenance.DERIVED,
        confidence=1.0,
        source=source,
    )


def _handbook_document(method_id: str, method_revision: str, *, stiffness: bool) -> ProjectDocument:
    stiffness_value = _quantity(1000.0, "N/mm") if stiffness else None
    points = tuple(
        RigidPlanarFastenerDefinition(
            fastener_id=fastener_id,
            x=_quantity(x_mm, "mm"),
            y=_quantity(y_mm, "mm"),
            relative_weight=_quantity(1.0, "dimensionless"),
            scalar_stiffness=stiffness_value,
        )
        for fastener_id, x_mm, y_mm in _POINTS_MM
    )
    centroid_x = sum(item[1] for item in _POINTS_MM) / 4.0
    centroid_y = sum(item[2] for item in _POINTS_MM) / 4.0
    angle = _quantity(90.0, "deg")
    edges = tuple(_edge(layer_id, 8.0, angle) for layer_id in ("L1", "L2"))
    fasteners = tuple(
        _bolt(fastener_id, _quantity(6.0, "mm"), edges) for fastener_id, _, _ in _POINTS_MM
    )
    sections = tuple(
        NetSectionDefinition(
            layer_id=layer_id,
            geometry=NetSectionGeometry.STAGGERED_PATHS,
            tension_source=NetSectionTensionSource.FASTENER_LOAD_SUM,
            reduction_source=NetSectionReductionSource.AUTHORED,
            gross_width=_quantity(100.0, "mm"),
            tension_direction_angle=_quantity(0.0, "deg"),
            reduction_factor=1.0,
        )
        for layer_id in ("L1", "L2")
    )
    assessment = MetalJointAssessmentInput(
        members=(_member("M1"), _member("M2")),
        stack_layers=(
            StackLayerDefinition("L1", "M1", _quantity(12.5, "mm")),
            StackLayerDefinition("L2", "M2", _quantity(12.5, "mm")),
        ),
        shear_planes=(ShearPlaneDefinition("P1", "L1", "L2"),),
        fasteners=fasteners,
        design_temperature=_quantity(293.15, "K"),
        net_sections=sections,
    )
    return ProjectDocument(
        project=Project(
            project_id=f"synthetic-shear-out-{method_id}",
            name="Synthetic shear-out group",
            part_designation=None,
            drawing_number=None,
            revision=None,
            notes=None,
            unit_system=UnitSystem.SI,
        ),
        input_revision=0,
        analysis_settings=AnalysisSettings(method_id=method_id, method_revision=method_revision),
        analysis_input=RigidPlanarDefinition(
            fasteners=points,
            forces=(
                PlanarForceDefinition(
                    load_id="Q",
                    fx=_quantity(4000.0, "N"),
                    fy=_quantity(0.0, "N"),
                    x=_quantity(centroid_x, "mm"),
                    y=_quantity(centroid_y, "mm"),
                ),
            ),
        ),
        assessment_settings=_settings(),
        assessment_input=assessment,
        embedded_library_snapshots=_snapshot(
            _sheet_strength("fsu-sheet", AllowableProperty.FSU, 270.0, "MPa"),
            _sheet_strength("ftu-sheet", AllowableProperty.FTU, 427.0, "MPa"),
        ),
    )


def _loads_from_records(bundle) -> tuple[FastenerShearLoad, ...]:
    request = bundle.request
    source = (
        f"{request.method_id} revision {request.method_revision}; "
        f"input_hash {request.input_hash}"
    )
    return tuple(
        FastenerShearLoad(
            fastener_id=item.fastener_id,
            resultant=_derived(item.magnitude_n, "N", source),
            qx=_derived(item.qx_n, "N", source),
            qy=_derived(item.qy_n, "N", source),
            x=_derived(item.x_mm, "mm", source),
            y=_derived(item.y_mm, "mm", source),
        )
        for item in bundle.run.result.fasteners
    )


@pytest.mark.parametrize(
    ("method_id", "method_revision", "stiffness"),
    (
        ("r0", "0.1", False),
        ("r1_scalar_stiffness", "0.1", True),
    ),
)
def test_bundle_loads_carry_components_and_handbook_positions(
    method_id: str,
    method_revision: str,
    stiffness: bool,
) -> None:
    document = _handbook_document(method_id, method_revision, stiffness=stiffness)
    bundle = solve_bundle(document)
    joint = assess_joint_bundle(document, bundle, None)
    assert document.assessment_input is not None
    assessment = document.assessment_input
    settings = document.assessment_settings
    snapshots = document.embedded_library_snapshots
    full = _loads_from_records(bundle)
    bare = tuple(FastenerShearLoad(item.fastener_id, item.resultant) for item in full)
    assert joint.edge_shear_out == assess_edge_shear_out(assessment, settings, snapshots, full)
    assert joint.net_section == assess_net_section(assessment, settings, snapshots, full)
    assert joint.fastener_shear == assess_fastener_shear(
        assessment, settings, snapshots, full
    ).results
    assert joint.member_bearing == assess_member_bearing(assessment, settings, snapshots, full)
    assert assess_fastener_shear(assessment, settings, snapshots, full) == assess_fastener_shear(
        assessment, settings, snapshots, bare
    )
    assert assess_member_bearing(assessment, settings, snapshots, full) == assess_member_bearing(
        assessment, settings, snapshots, bare
    )
    authored = {fastener_id: (x_mm, y_mm) for fastener_id, x_mm, y_mm in _POINTS_MM}
    records = {item.fastener_id: item for item in bundle.run.result.fasteners}
    for fastener_id, (x_mm, y_mm) in authored.items():
        assert records[fastener_id].x_mm == x_mm
        assert records[fastener_id].y_mm == y_mm
    angle = _quantity(90.0, "deg").convert_to("rad").value
    differed = False
    for result in joint.edge_shear_out:
        record = records[result.fastener_id]
        expected = abs(record.qx_n * math.cos(angle) + record.qy_n * math.sin(angle))
        # A force along the edge is exactly zero, not the rounding of cos(90 deg).
        if expected <= 1.0e-14 * record.magnitude_n:
            expected = 0.0
        assert result.edge_force is not None
        assert result.edge_force.convert_to("N").value == expected
        if expected != record.magnitude_n:
            differed = True
    assert differed
    assert all(
        item.hole_area is not None and item.hole_area.convert_to("mm**2").value == 141.0
        for item in joint.net_section
    )
    assert all(item.governing_fastener_ids == ("B", "D") for item in joint.net_section)
    bare_edge = assess_edge_shear_out(assessment, settings, snapshots, bare)
    assert all(item.check.missing_inputs == ("fastener_force_direction",) for item in bare_edge)
    bare_net = assess_net_section(assessment, settings, snapshots, bare)
    assert all(item.check.missing_inputs == ("fastener_positions",) for item in bare_net)
