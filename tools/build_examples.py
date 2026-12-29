"""Build the example projects shipped with the application.

Run ``python tools/build_examples.py`` after a change of the project format or of
an example. The notes of each project say where its numbers come from and what the
program shows. Material values marked as example values are made up; they are not
design allowables.

Sources: ECSS-E-HB-32-23A Rev.1 (6 February 2023) sections 7.14.1, 9.5.1, 9.5.2 and
9.5.3; NASA RP-1228 (1990) printed page 18; NASA-STD-5020B; MIL-HDBK-5J (2003).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from jointbution.core import (
    AllowableApplicability,
    AllowableBasis,
    AllowableBasisMode,
    AllowableDefinition,
    AllowableProperty,
    AnalysisSettings,
    AssessmentCheckSet,
    AssessmentSettings,
    AssessmentSource,
    BoltPreloadDefinition,
    EmbeddedAllowableSnapshot,
    FastenerAssessmentDefinition,
    FastenerEdgeDistance,
    FastenerKind,
    FastenerShearPlane,
    FastenerTensionDefinition,
    FayingSurface,
    FreeMomentDefinition,
    HeelAxisDefinition,
    LoadCaseDefinition,
    LoadCombinationDefinition,
    LoadCombinationTerm,
    MaterialFamily,
    MemberDefinition,
    MetalJointAssessmentInput,
    NetSectionDefinition,
    NetSectionGeometry,
    NetSectionReductionSource,
    NetSectionTensionSource,
    OutOfPlaneLoadDefinition,
    PlanarForceDefinition,
    PreloadedJointSettings,
    PreloadMethod,
    Project,
    ProjectDocument,
    Provenance,
    Quantity,
    QuantityRange,
    RigidPlanarDefinition,
    RigidPlanarFastenerDefinition,
    ScatterBasis,
    ShearPlaneDefinition,
    StackLayerDefinition,
    StatisticalBasis,
    UnitSystem,
)
from jointbution.io import PROJECT_SUFFIX, dumps_nytx, loads_allowable_library

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES_DIR = ROOT / "src" / "jointbution" / "examples"
MIL_LIBRARY = ROOT / "libraries" / "mil_hdbk_5j_rt.json"

ECSS = AssessmentSource(
    source_id="ECSS-E-HB-32-23A-example",
    title="ECSS-E-HB-32-23A Rev.1, Threaded fasteners handbook",
    revision="Rev.1, 6 February 2023",
    locator="worked examples of sections 7.14.1, 9.5.1 and 9.5.2",
    public_url="https://ecss.nl/hbstms/ecss-e-hb-32-23a-rev-1-threaded-fasteners-handbook-6-february-2023/",
    scope="Input values of a worked example.",
    limitations=("Not a design allowable.",),
)
MADE_UP = AssessmentSource(
    source_id="example-value",
    title="Made-up example value",
    revision="1",
    locator="tools/build_examples.py",
    public_url=None,
    scope="Demonstration of the program.",
    limitations=("Not a design allowable.",),
)
SINGLE = AssessmentSettings(
    AllowableBasisMode.SINGLE_VALUE, None, AssessmentCheckSet.PUBLIC_NASA_MIL
)
ROOM = 293.15

Points = tuple[tuple[str, float, float], ...]


def _q(value: float, unit: str) -> Quantity:
    return Quantity(
        value=value,
        unit=unit,
        provenance=Provenance.USER_PROVIDED,
        confidence=1.0,
        source="example",
    )


def _force(load_id: str, fx: float, fy: float, x: float, y: float) -> PlanarForceDefinition:
    return PlanarForceDefinition(
        load_id=load_id, fx=_q(fx, "N"), fy=_q(fy, "N"), x=_q(x, "mm"), y=_q(y, "mm")
    )


def _grid(columns: tuple[float, ...], rows: tuple[float, ...]) -> Points:
    """Points named F1, F2, ... from the bottom row up, left to right."""

    places = [(x, y) for y in rows for x in columns]
    return tuple((f"F{index}", x, y) for index, (x, y) in enumerate(places, start=1))


def _document(
    project_id: str,
    name: str,
    notes: str,
    points: Points,
    *,
    cases: tuple[LoadCaseDefinition, ...],
    combinations: tuple[LoadCombinationDefinition, ...] = (),
    joint: MetalJointAssessmentInput | None = None,
    settings: AssessmentSettings = SINGLE,
    snapshots: tuple[EmbeddedAllowableSnapshot, ...] = (),
    stiffness_n_per_mm: tuple[float, ...] | None = None,
) -> ProjectDocument:
    stiffness = stiffness_n_per_mm or (None,) * len(points)
    return ProjectDocument(
        project=Project(
            project_id=project_id,
            name=name,
            part_designation=None,
            drawing_number=None,
            revision=None,
            notes=notes,
            unit_system=UnitSystem.SI,
        ),
        input_revision=0,
        analysis_settings=AnalysisSettings(
            method_id="r0" if stiffness_n_per_mm is None else "r1_scalar_stiffness",
            method_revision="0.1",
        ),
        analysis_input=RigidPlanarDefinition(
            fasteners=tuple(
                RigidPlanarFastenerDefinition(
                    fastener_id=fastener_id,
                    x=_q(x, "mm"),
                    y=_q(y, "mm"),
                    relative_weight=_q(1.0, "dimensionless"),
                    scalar_stiffness=None if k is None else _q(k, "N/mm"),
                )
                for (fastener_id, x, y), k in zip(points, stiffness, strict=True)
            ),
            forces=(),
        ),
        assessment_settings=settings,
        assessment_input=joint,
        embedded_library_snapshots=snapshots,
        load_cases=cases,
        load_combinations=combinations,
    )


def _member(
    member_id: str, designation: str, condition: str, family: MaterialFamily
) -> MemberDefinition:
    return MemberDefinition(
        member_id=member_id,
        material_family=family,
        material_designation=designation,
        product_form="sheet",
        condition=condition,
        direction="L",
    )


def _material_claim(
    subject: MemberDefinition | FastenerAssessmentDefinition,
    prop: AllowableProperty,
    value_mpa: float,
    source: AssessmentSource,
    *,
    edge_ratio: float | None = None,
    statistical_basis: StatisticalBasis | None = None,
) -> AllowableDefinition:
    """One stress of one material. Yield properties get the yield basis."""

    yields = {AllowableProperty.FTY, AllowableProperty.FBRY}
    suffix = "" if edge_ratio is None else f"-{edge_ratio}"
    return AllowableDefinition(
        allowable_id=f"{subject.material_designation}-{prop.value}{suffix}",
        property=prop,
        basis=AllowableBasis.YIELD if prop in yields else AllowableBasis.ULTIMATE,
        value=_q(value_mpa, "MPa"),
        applicability=AllowableApplicability(
            material_family=subject.material_family,
            fastener_kind=(
                subject.kind if isinstance(subject, FastenerAssessmentDefinition) else None
            ),
            material_designation=subject.material_designation,
            product_form=subject.product_form,
            condition=subject.condition,
            direction=subject.direction,
            thickness_range=(
                None
                if isinstance(subject, FastenerAssessmentDefinition)
                else QuantityRange(_q(0.5, "mm"), _q(20.0, "mm"))
            ),
            diameter_range=None,
            edge_distance_ratio=None if edge_ratio is None else _q(edge_ratio, "dimensionless"),
            temperature_range=QuantityRange(_q(277.15, "K"), _q(323.15, "K")),
            statistical_basis=statistical_basis,
            joint_configuration=None,
        ),
        source=source,
    )


def _snapshot(*claims: AllowableDefinition) -> EmbeddedAllowableSnapshot:
    return EmbeddedAllowableSnapshot(
        snapshot_id="example-values",
        library_id="jointbution-examples",
        library_revision="1",
        allowables=claims,
    )


def _sheet_claims(
    member: MemberDefinition,
    source: AssessmentSource,
    *,
    ftu: float,
    fsu: float,
    bearing: dict[AllowableProperty, tuple[float, float]],
) -> tuple[AllowableDefinition, ...]:
    """``bearing`` gives the value at e/D 1.5 and at 2.0."""

    return (
        _material_claim(member, AllowableProperty.FTU, ftu, source),
        _material_claim(member, AllowableProperty.FSU, fsu, source),
        *(
            _material_claim(member, prop, value, source, edge_ratio=ratio)
            for prop, values in bearing.items()
            for ratio, value in zip((1.5, 2.0), values, strict=True)
        ),
    )


def _row_section(layer_id: str, width_mm: float, holes: int) -> NetSectionDefinition:
    return NetSectionDefinition(
        layer_id=layer_id,
        geometry=NetSectionGeometry.STRAIGHT_ROW,
        tension_source=NetSectionTensionSource.FASTENER_LOAD_SUM,
        reduction_source=NetSectionReductionSource.AUTHORED,
        gross_width=_q(width_mm, "mm"),
        holes_in_row=holes,
        reduction_factor=0.9,
    )


def _bolt(designation: str, condition: str, diameter_mm: float) -> FastenerAssessmentDefinition:
    """A steel bolt with its smooth shank in one shear plane and a fitted hole."""

    return FastenerAssessmentDefinition(
        fastener_id="F1",
        kind=FastenerKind.BOLT,
        material_family=MaterialFamily.STEEL,
        material_designation=designation,
        product_form="bar",
        condition=condition,
        direction="L",
        diameter=_q(diameter_mm, "mm"),
        hole_diameter=_q(diameter_mm, "mm"),
        shear_planes=(FastenerShearPlane("P1", False),),
    )


def _edges(**distances_mm: float) -> tuple[FastenerEdgeDistance, ...]:
    return tuple(
        FastenerEdgeDistance(layer_id, _q(value, "mm")) for layer_id, value in distances_mm.items()
    )


def _stack(
    *layers: tuple[MemberDefinition, float],
) -> tuple[
    tuple[MemberDefinition, ...],
    tuple[StackLayerDefinition, ...],
    tuple[ShearPlaneDefinition, ...],
]:
    stack = tuple(
        StackLayerDefinition(f"L{index}", member.member_id, _q(thickness, "mm"))
        for index, (member, thickness) in enumerate(layers, start=1)
    )
    planes = tuple(
        ShearPlaneDefinition(f"P{index}", f"L{index}", f"L{index + 1}")
        for index in range(1, len(stack))
    )
    return tuple(member for member, _ in layers), stack, planes


def ecss_eccentric_group() -> ProjectDocument:
    """Section 9.5.3, Figures 9-28 and 9-29. Loads are at the lug, 75 mm from the centroid."""

    return _document(
        "example-ecss-9-5-3",
        "ECSS 9.5.3: eccentric load on six fasteners",
        "Source: ECSS-E-HB-32-23A Rev.1, section 9.5.3, Figures 9-28 and 9-29. "
        "20000 N and 10000 N act 75 mm from the centroid of six equal fasteners. "
        "The handbook gives 4134 N from the moment on b, c, d and e, and 1452 N on f and g. "
        "Fastener c is critical: the program shows Fx = 7204 N, Fy = -3118 N, |F| = 7850 N. "
        "The example calculates forces only.",
        (
            ("b", -15.0, 40.0),
            ("c", 15.0, 40.0),
            ("f", -15.0, 0.0),
            ("g", 15.0, 0.0),
            ("e", -15.0, -40.0),
            ("d", 15.0, -40.0),
        ),
        cases=(
            LoadCaseDefinition(
                "LC1",
                "",
                forces=(
                    _force("H", 20000.0, 0.0, 75.0, 0.0),
                    _force("V", 0.0, -10000.0, 75.0, 0.0),
                ),
            ),
        ),
    )


def ecss_net_section() -> ProjectDocument:
    """Section 9.5.2, Figure 9-27: four staggered 6 mm holes, 50 kN times 1.4."""

    plate = _member("Plate", "ECSS 9.5.2 plate", "example", MaterialFamily.ALUMINIUM_ALLOY)
    other = replace(plate, member_id="Mating plate")
    bolt = _bolt("example bolt steel", "example", 6.0)
    members, stack, planes = _stack((plate, 12.5), (other, 12.5))
    points = (("B", 0.0, 0.0), ("C", 32.0, 25.0), ("D", 12.0, 50.0), ("E", 52.0, 62.0))
    ultimate_n = 1.4 * 50000.0
    section = NetSectionDefinition(
        layer_id="L1",
        geometry=NetSectionGeometry.STAGGERED_PATHS,
        tension_source=NetSectionTensionSource.AUTHORED,
        reduction_source=NetSectionReductionSource.AUTHORED,
        gross_width=_q(100.0, "mm"),
        tension_direction_angle=_q(0.0, "deg"),
        tension_load=_q(ultimate_n, "N"),
        reduction_factor=0.9,
    )
    joint = MetalJointAssessmentInput(
        members=members,
        stack_layers=stack,
        shear_planes=planes,
        fasteners=tuple(replace(bolt, fastener_id=name) for name, _x, _y in points),
        design_temperature=_q(ROOM, "K"),
        net_sections=(section, replace(section, layer_id="L2")),
    )
    return _document(
        "example-ecss-9-5-2",
        "ECSS 9.5.2: net section with staggered holes",
        "Source: ECSS-E-HB-32-23A Rev.1, section 9.5.2, Figure 9-27. "
        "Plate 100 x 12.5 mm, Ftu 427 MPa, holes 6 mm, 50 kN with the factor 1.4 = 70 kN. "
        "The handbook gives the path B-D, a hole area of 141 mm2, a net area of 1109 mm2 and "
        "a margin of 5.07. The program shows RF 6.09, that is a margin of 5.09; the handbook "
        "rounds. The handbook states no data for the other checks, so they stay incomplete "
        "and the joint has no verdict.",
        points,
        cases=(LoadCaseDefinition("LC1", "", forces=(_force("F", ultimate_n, 0.0, 24.0, 34.25),)),),
        joint=joint,
        snapshots=(_snapshot(_material_claim(plate, AllowableProperty.FTU, 427.0, ECSS)),),
    )


def ecss_preloaded_joint() -> ProjectDocument:
    """Sections 7.14.1 and 9.5.1: one M6 bolt, 1000 N axial and 1000 N shear, factor 2.3."""

    upper = _member("Upper flange", "7075", "T7351", MaterialFamily.ALUMINIUM_ALLOY)
    lower = replace(upper, member_id="Lower flange")
    members, stack, planes = _stack((upper, 2.0), (lower, 3.0))
    preload = BoltPreloadDefinition(
        PreloadMethod.TIGHTENING_TORQUE,
        torque_tolerance=0.65 / 13.65,
        torque=_q(13650.0, "N*mm"),
        thread_pitch=_q(1.0, "mm"),
        pitch_diameter=_q(5.35048, "mm"),
        under_head_diameter=_q(8.25, "mm"),
        thread_friction_min=0.086,
        thread_friction_max=0.176,
        under_head_friction_min=0.179,
        under_head_friction_max=0.296,
        prevailing_torque_min=_q(400.0, "N*mm"),
        prevailing_torque_max=_q(2000.0, "N*mm"),
        # The handbook states embedding as 764.7 N, not as a share of the minimum.
        relaxation_fraction=0.0,
        creep_loss=_q(764.7, "N"),
        thermal_gain=_q(179.6, "N"),
        thermal_loss=_q(105.3, "N"),
        required_clamp=_q(0.0, "N"),
        # Head 10 mm on a 6.5 mm hole.
        smallest_bearing_area=_q(45.4, "mm**2"),
        faying_friction=0.30,
        faying_surface=FayingSurface.TESTED,
    )
    bolt = replace(
        _bolt("A-286", "LN 29949", 6.0),
        hole_diameter=_q(6.5, "mm"),
        thread_tensile_area=_q(20.123, "mm**2"),
        joint_load_fraction=0.1345,
        preload=preload,
        edge_distances=_edges(L1=16.0, L2=12.0),
    )
    joint = MetalJointAssessmentInput(
        members=members,
        stack_layers=stack,
        shear_planes=planes,
        fasteners=(bolt,),
        design_temperature=_q(ROOM, "K"),
        net_sections=(_row_section("L1", 32.0, 1), _row_section("L2", 32.0, 1)),
        preloaded_joint=PreloadedJointSettings(
            ultimate_to_limit_ratio=2.3,
            fitting_factor=1.0,
            separation_factor=1.0,
            slip_factor=1.25,
            yield_factor=1.4375,
        ),
    )
    flange = _sheet_claims(
        upper,
        ECSS,
        ftu=475.0,
        fsu=262.0,
        bearing={
            AllowableProperty.FBRY: (524.0, 613.0),
            AllowableProperty.FBRU: (689.0, 882.0),
        },
    )
    # The handbook does not state Ftu of the flange nor its width.
    flange = (_material_claim(upper, AllowableProperty.FTU, 475.0, MADE_UP), *flange[1:])
    fastener = tuple(
        _material_claim(bolt, prop, value, ECSS)
        for prop, value in (
            (AllowableProperty.FTY, 950.0),
            (AllowableProperty.FTU, 1100.0),
            (AllowableProperty.FSU, 655.0),
        )
    )
    return _document(
        "example-ecss-9-5-1",
        "ECSS 7.14.1 and 9.5.1: preloaded M6 bolt",
        "Source: ECSS-E-HB-32-23A Rev.1, sections 7.14.1 and 9.5.1. M6 bolt, 13.65 N.m, "
        "flanges 2 mm and 3 mm. Limit loads 1000 N in tension and 1000 N in shear are entered "
        "with the handbook factor 2.3. The handbook gives a preload of 4848 N to 12129 N, a "
        "slip margin of -0.04 and 822.6 MPa in bearing of the lower flange; the program shows "
        "the same preload and bearing stress. The joint FAILS in slip, as in the handbook, "
        "which then treats it as a bearing joint. Differences: slip uses NASA-STD-5020B "
        "Eq. 86, bearing uses the bolt diameter instead of the hole, and the shear plane "
        "crosses the smooth shank. The flange width of 32 mm and Ftu 475 MPa are made up.",
        (("F1", 0.0, 0.0),),
        cases=(
            LoadCaseDefinition(
                "LC1",
                "",
                forces=(_force("FQ", 2300.0, 0.0, 0.0, 0.0),),
                fastener_tensions=(FastenerTensionDefinition("F1", _q(2300.0, "N")),),
            ),
        ),
        joint=joint,
        snapshots=(_snapshot(*flange, *fastener),),
    )


def nasa_bracket_tension() -> ProjectDocument:
    """RP-1228 printed page 18, Figure 30: bracket that heels about its lower bolts."""

    bracket = _member("Bracket", "example aluminium", "example", MaterialFamily.ALUMINIUM_ALLOY)
    base = replace(bracket, member_id="Base")
    members, stack, planes = _stack((bracket, 3.0), (base, 3.0))
    bolt = replace(
        _bolt("example bolt steel", "example", 8.0),
        thread_tensile_area=_q(36.6, "mm**2"),
        preload_max=_q(0.0, "N"),
        joint_load_fraction=0.2,
        edge_distances=_edges(L1=20.0, L2=20.0),
    )
    points = _grid((-30.0, 30.0), (-60.0, -20.0, 20.0, 60.0))
    joint = MetalJointAssessmentInput(
        members=members,
        stack_layers=stack,
        shear_planes=planes,
        fasteners=tuple(replace(bolt, fastener_id=name) for name, _x, _y in points),
        design_temperature=_q(ROOM, "K"),
        net_sections=(_row_section("L1", 100.0, 2), _row_section("L2", 100.0, 2)),
        heel_axes=(HeelAxisDefinition("Heel", _q(0.0, "mm"), _q(-60.0, "mm"), _q(0.0, "deg")),),
    )
    return _document(
        "example-nasa-rp-1228",
        "NASA RP-1228: bracket with tension from a moment",
        "Method: NASA RP-1228 (1990), printed page 18, Figure 30. The page gives the method "
        "without numbers, so the dimensions, loads and material values are made up. "
        "8 bolts, Fz = 4000 N, Mx = 1200 N.m, heel line through the lower row. "
        "By hand: T = Fz/8 + Mx*r/sum(r^2) with sum(r^2) = 44800 mm2, so the upper bolts "
        "F7 and F8 carry 500 + 3214 = 3714 N. The shear of 12000 N gives 1500 N per bolt.",
        points,
        cases=(
            LoadCaseDefinition(
                "LC1",
                "",
                forces=(_force("Shear", 0.0, -12000.0, 0.0, 0.0),),
                out_of_plane=OutOfPlaneLoadDefinition(
                    _q(4000.0, "N"), _q(1200000.0, "N*mm"), _q(0.0, "N*mm")
                ),
            ),
        ),
        joint=joint,
        snapshots=(
            _snapshot(
                *_sheet_claims(
                    bracket,
                    MADE_UP,
                    ftu=420.0,
                    fsu=250.0,
                    bearing={AllowableProperty.FBRU: (620.0, 800.0)},
                ),
                _material_claim(bolt, AllowableProperty.FTU, 900.0, MADE_UP),
                _material_claim(bolt, AllowableProperty.FSU, 540.0, MADE_UP),
            ),
        ),
    )


def nasa_preloaded_m12() -> ProjectDocument:
    """Preload stated as a force, NASA-STD-5020B Eq. 1 to 4, 15 to 19 and 86."""

    plate = _member("Upper plate", "example aluminium", "example", MaterialFamily.ALUMINIUM_ALLOY)
    lower = replace(plate, member_id="Lower plate")
    members, stack, planes = _stack((plate, 5.0), (lower, 5.0))
    bolt = replace(
        _bolt("example bolt 8.8", "example", 12.0),
        thread_tensile_area=_q(84.0, "mm**2"),
        joint_load_fraction=0.2,
        edge_distances=_edges(L1=30.0, L2=30.0),
        preload=BoltPreloadDefinition(
            PreloadMethod.NOMINAL_PRELOAD,
            torque_tolerance=0.05,
            nominal_preload=_q(30000.0, "N"),
            preload_scatter=0.25,
            scatter_basis=ScatterBasis.LUBRICATED,
            relaxation_fraction=0.05,
            creep_loss=_q(0.0, "N"),
            thermal_gain=_q(0.0, "N"),
            thermal_loss=_q(0.0, "N"),
            required_clamp=_q(0.0, "N"),
            smallest_bearing_area=_q(140.0, "mm**2"),
            faying_friction=0.10,
            faying_surface=FayingSurface.OTHER,
        ),
    )
    joint = MetalJointAssessmentInput(
        members=members,
        stack_layers=stack,
        shear_planes=planes,
        fasteners=(bolt,),
        design_temperature=_q(ROOM, "K"),
        net_sections=(_row_section("L1", 60.0, 1), _row_section("L2", 60.0, 1)),
        preloaded_joint=PreloadedJointSettings(
            ultimate_to_limit_ratio=1.5,
            fitting_factor=1.0,
            separation_factor=1.0,
            slip_factor=1.0,
            yield_factor=1.0,
            # The preload is stated as a force, so there is no torque to check.
            require_tightening=False,
        ),
    )
    return _document(
        "example-nasa-std-5020b",
        "NASA-STD-5020B: preloaded M12 bolt",
        "Method: NASA-STD-5020B, Eq. 1 to 4, 15 to 19 and 86. The numbers are made up and "
        "checked by hand. Nominal preload 30 kN with the scatter 0.25 and the torque tolerance "
        "0.05 gives 20306 N to 39375 N. Ultimate loads 12 kN in tension and 1.5 kN in shear "
        "are 8 kN and 1 kN at limit. Separation RF 20306/8000 = 2.54, slip RF "
        "2031/(1000 + 800) = 1.13.",
        (("F1", 0.0, 0.0),),
        cases=(
            LoadCaseDefinition(
                "LC1",
                "",
                forces=(_force("Shear", 1500.0, 0.0, 0.0, 0.0),),
                fastener_tensions=(FastenerTensionDefinition("F1", _q(12000.0, "N")),),
            ),
        ),
        joint=joint,
        snapshots=(
            _snapshot(
                *_sheet_claims(
                    plate,
                    MADE_UP,
                    ftu=420.0,
                    fsu=250.0,
                    bearing={
                        AllowableProperty.FBRY: (500.0, 600.0),
                        AllowableProperty.FBRU: (620.0, 800.0),
                    },
                ),
                _material_claim(bolt, AllowableProperty.FTY, 640.0, MADE_UP),
                _material_claim(bolt, AllowableProperty.FTU, 800.0, MADE_UP),
                _material_claim(bolt, AllowableProperty.FSU, 480.0, MADE_UP),
            ),
        ),
    )


def mil_riveted_lap_joint() -> ProjectDocument:
    """2024-T3 sheet of MIL-HDBK-5J, two load cases and one combination."""

    skin = _member("Skin", "2024", "T3", MaterialFamily.ALUMINIUM_ALLOY)
    doubler = replace(skin, member_id="Doubler")
    members, stack, planes = _stack((skin, 1.6), (doubler, 2.0))
    points = _grid((-12.5, 12.5), (-30.0, -10.0, 10.0, 30.0))
    rivet = FastenerAssessmentDefinition(
        fastener_id="F1",
        kind=FastenerKind.RIVET,
        material_family=MaterialFamily.ALUMINIUM_ALLOY,
        material_designation="example rivet",
        product_form="wire",
        condition="example",
        direction="L",
        diameter=_q(4.8, "mm"),
        hole_diameter=_q(4.9, "mm"),
        shear_planes=(FastenerShearPlane("P1", False),),
        edge_distances=_edges(L1=12.0, L2=12.0),
    )
    joint = MetalJointAssessmentInput(
        members=members,
        stack_layers=stack,
        shear_planes=planes,
        fasteners=tuple(replace(rivet, fastener_id=name) for name, _x, _y in points),
        design_temperature=_q(ROOM, "K"),
        net_sections=(_row_section("L1", 84.0, 4), _row_section("L2", 84.0, 4)),
    )
    library = loads_allowable_library(
        MIL_LIBRARY.read_text(encoding="utf-8"), snapshot_id="mil-hdbk-5j-2024-t3"
    )
    sheet = tuple(
        claim
        for claim in library.allowables
        if claim.applicability.material_designation == "2024"
        and claim.applicability.direction == "L"
        and claim.applicability.statistical_basis is StatisticalBasis.B_BASIS
    )
    excerpt = replace(
        library, library_id=f"{library.library_id}-excerpt-2024-t3-l-b", allowables=sheet
    )
    return _document(
        "example-mil-hdbk-5j",
        "MIL-HDBK-5J: riveted lap joint, two load cases",
        "Sheet values: MIL-HDBK-5J (2003), Table 3.2.3.0(b1), 2024-T3 sheet, B basis; the "
        "handbook is cancelled and superseded by MMPDS. The geometry, the loads and the rivet "
        "strength of 260 MPa are made up. Shows load cases, the combination Tension + 0.7 "
        "Shear and the envelope of all load sets. The joint passes with the least RF 1.28 in "
        "the shear of rivet F8.",
        points,
        cases=(
            LoadCaseDefinition("Shear", "", forces=(_force("Fy", 0.0, -6000.0, 45.0, 0.0),)),
            LoadCaseDefinition("Tension", "", forces=(_force("Fx", 14000.0, 0.0, 0.0, 8.0),)),
        ),
        combinations=(
            LoadCombinationDefinition(
                "Combined",
                "",
                (LoadCombinationTerm("Tension", 1.0), LoadCombinationTerm("Shear", 0.7)),
            ),
        ),
        joint=joint,
        settings=AssessmentSettings(
            AllowableBasisMode.STATISTICAL_BASIS,
            StatisticalBasis.B_BASIS,
            AssessmentCheckSet.PUBLIC_NASA_MIL,
        ),
        snapshots=(
            excerpt,
            _snapshot(
                _material_claim(
                    rivet,
                    AllowableProperty.FSU,
                    260.0,
                    MADE_UP,
                    statistical_basis=StatisticalBasis.B_BASIS,
                )
            ),
        ),
    )


def fitting_load_cases() -> ProjectDocument:
    """Four load cases and three combinations on one fitting; made-up numbers."""

    fitting = _member("Fitting", "example aluminium", "example", MaterialFamily.ALUMINIUM_ALLOY)
    base = replace(fitting, member_id="Base")
    members, stack, planes = _stack((fitting, 4.0), (base, 4.0))
    bolt = replace(
        _bolt("example bolt steel", "example", 8.0),
        thread_tensile_area=_q(36.6, "mm**2"),
        preload_max=_q(0.0, "N"),
        joint_load_fraction=0.2,
        edge_distances=_edges(L1=16.0, L2=20.0),
    )
    points = _grid((-25.0, 25.0), (-40.0, 0.0, 40.0))
    joint = MetalJointAssessmentInput(
        members=members,
        stack_layers=stack,
        shear_planes=planes,
        fasteners=tuple(replace(bolt, fastener_id=name) for name, _x, _y in points),
        design_temperature=_q(ROOM, "K"),
        net_sections=(_row_section("L1", 112.0, 3), _row_section("L2", 120.0, 3)),
        heel_axes=(HeelAxisDefinition("Heel", _q(0.0, "mm"), _q(-40.0, "mm"), _q(0.0, "deg")),),
    )
    no_lift = OutOfPlaneLoadDefinition(_q(0.0, "N"), _q(0.0, "N*mm"), _q(0.0, "N*mm"))
    return _document(
        "example-load-cases",
        "Fitting with four load cases and three combinations",
        "Made-up example. The cases Pull, Side, Lift and Twist act alone or combined: "
        "Pull + Side, Pull - Side with a negative factor, and All = Pull + 0.5 Side + Lift + "
        "Twist. The forces of a combination are the sum of the forces of its cases times "
        "their factors; by hand bolt F2 in Pull + Side carries Fx = 4000 + 2128 N and "
        "Fy = 2830 N, |F| = 6750 N. Lift loads the bolts in tension, F5 and F6 with 3333 + "
        "10000 = 13333 N. The other cases state zero tension, because an empty one would be a "
        "missing input. Twist is at 313.15 K, so All states its temperature too. The envelope "
        "names the governing load set of every check. The least RF is 2.34 in bolts F5 and F6 "
        "in All, where shear and tension act together.",
        points,
        cases=(
            LoadCaseDefinition(
                "Pull",
                "",
                forces=(_force("Fx", 24000.0, 0.0, 0.0, 0.0),),
                out_of_plane=no_lift,
            ),
            LoadCaseDefinition(
                "Side",
                "",
                forces=(_force("Fy", 0.0, 9000.0, 60.0, 0.0),),
                out_of_plane=no_lift,
            ),
            LoadCaseDefinition(
                "Lift",
                "",
                forces=(_force("None", 0.0, 0.0, 0.0, 0.0),),
                out_of_plane=OutOfPlaneLoadDefinition(
                    _q(20000.0, "N"), _q(2000000.0, "N*mm"), _q(0.0, "N*mm")
                ),
            ),
            LoadCaseDefinition(
                "Twist",
                "",
                free_moments=(FreeMomentDefinition("Mz", _q(-300000.0, "N*mm")),),
                design_temperature=_q(313.15, "K"),
                out_of_plane=no_lift,
            ),
        ),
        combinations=(
            LoadCombinationDefinition(
                "Pull + Side",
                "",
                (LoadCombinationTerm("Pull", 1.0), LoadCombinationTerm("Side", 1.0)),
            ),
            LoadCombinationDefinition(
                "Pull - Side",
                "",
                (LoadCombinationTerm("Pull", 1.0), LoadCombinationTerm("Side", -1.0)),
            ),
            LoadCombinationDefinition(
                "All",
                "",
                (
                    LoadCombinationTerm("Pull", 1.0),
                    LoadCombinationTerm("Side", 0.5),
                    LoadCombinationTerm("Lift", 1.0),
                    LoadCombinationTerm("Twist", 1.0),
                ),
                # The cases differ in temperature, so the combination must state its own.
                design_temperature=_q(313.15, "K"),
            ),
        ),
        joint=joint,
        snapshots=(
            _snapshot(
                *_sheet_claims(
                    fitting,
                    MADE_UP,
                    ftu=420.0,
                    fsu=250.0,
                    bearing={AllowableProperty.FBRU: (620.0, 800.0)},
                ),
                _material_claim(bolt, AllowableProperty.FTU, 900.0, MADE_UP),
                _material_claim(bolt, AllowableProperty.FSU, 540.0, MADE_UP),
            ),
        ),
    )


def double_shear_bolts() -> ProjectDocument:
    """A fork and lug: the middle layer takes the whole load, each outer one half."""

    fork = _member("Fork 1", "example steel", "example", MaterialFamily.STEEL)
    lug = replace(fork, member_id="Lug")
    members, stack, planes = _stack(
        (fork, 4.0), (lug, 6.0), (replace(fork, member_id="Fork 2"), 4.0)
    )
    points = _grid((-20.0, 20.0), (0.0,))
    bolt = replace(
        _bolt("example bolt steel", "example", 12.0),
        shear_planes=(FastenerShearPlane("P1", False), FastenerShearPlane("P2", False)),
        edge_distances=_edges(L1=24.0, L2=24.0, L3=24.0),
    )
    joint = MetalJointAssessmentInput(
        members=members,
        stack_layers=stack,
        shear_planes=planes,
        fasteners=tuple(replace(bolt, fastener_id=name) for name, _x, _y in points),
        design_temperature=_q(ROOM, "K"),
        net_sections=tuple(_row_section(f"L{index}", 48.0, 1) for index in (1, 2, 3)),
    )
    return _document(
        "example-double-shear",
        "Double shear: fork and lug with two bolts",
        "Made-up example. 60 kN on two 12 mm bolts, so 30 kN per bolt. Two shear planes "
        "share it: 15 kN each. The lug takes the whole load, each fork plate one half. "
        "By hand: bolt shear RF = 113.1 mm2 * 540 MPa / 15000 N = 4.07, lug bearing "
        "RF = 900 MPa * 12 mm * 6 mm / 30000 N = 2.16. The least RF is 2.01 in the net section "
        "of the lug.",
        points,
        cases=(LoadCaseDefinition("LC1", "", forces=(_force("Pull", 60000.0, 0.0, 0.0, 0.0),)),),
        joint=joint,
        snapshots=(
            _snapshot(
                *_sheet_claims(
                    fork,
                    MADE_UP,
                    ftu=620.0,
                    fsu=370.0,
                    bearing={AllowableProperty.FBRU: (750.0, 900.0)},
                ),
                _material_claim(bolt, AllowableProperty.FSU, 540.0, MADE_UP),
            ),
        ),
    )


def square_group_moment() -> ProjectDocument:
    """Closed form of a square group: |F| = M / (4 * sqrt(2) * a)."""

    return _document(
        "example-pure-moment",
        "Textbook: pure moment on a square group",
        "Closed-form check. Four equal fasteners at (+-20, +-20) mm and a free moment of "
        "+32 N.m, counter-clockwise. By hand: |F| = M / (4*sqrt(2)*a) = 32000/(4*1.4142*20) "
        "= 282.8 N on every fastener, perpendicular to its radius. Forces only.",
        (("NE", 20.0, 20.0), ("NW", -20.0, 20.0), ("SW", -20.0, -20.0), ("SE", 20.0, -20.0)),
        cases=(
            LoadCaseDefinition(
                "LC1", "", free_moments=(FreeMomentDefinition("M", _q(32000.0, "N*mm")),)
            ),
        ),
    )


def unequal_stiffness() -> ProjectDocument:
    """Method R1: two connectors k and 3k share a force through their stiffness centre."""

    return _document(
        "example-unequal-stiffness",
        "Textbook: two fasteners of unequal stiffness",
        "Closed-form check of the stiffness method. Stiffness 1000 and 3000 N/mm at "
        "x = -20 and +20 mm, so the stiffness centre is at x = +10 mm. The force of 8000 N "
        "acts there: by hand 1/4 = 2000 N and 3/4 = 6000 N, without rotation. Forces only.",
        (("F1", -20.0, 0.0), ("F2", 20.0, 0.0)),
        cases=(LoadCaseDefinition("LC1", "", forces=(_force("Fy", 0.0, 8000.0, 10.0, 0.0),)),),
        stiffness_n_per_mm=(1000.0, 3000.0),
    )


def overloaded_joint() -> ProjectDocument:
    """A joint that fails: bearing of a thin sheet and shear-out near its edge."""

    thin = _member("Thin sheet", "example aluminium", "example", MaterialFamily.ALUMINIUM_ALLOY)
    thick = replace(thin, member_id="Thick sheet")
    members, stack, planes = _stack((thin, 1.5), (thick, 2.5))
    points = _grid((-10.0, 10.0), (-12.0, 12.0))
    bolt = replace(
        _bolt("example bolt steel", "example", 5.0),
        edge_distances=_edges(L1=8.0, L2=10.0),
    )
    joint = MetalJointAssessmentInput(
        members=members,
        stack_layers=stack,
        shear_planes=planes,
        fasteners=tuple(replace(bolt, fastener_id=name) for name, _x, _y in points),
        design_temperature=_q(ROOM, "K"),
        net_sections=(_row_section("L1", 48.0, 2), _row_section("L2", 48.0, 2)),
    )
    return _document(
        "example-overloaded",
        "A joint that fails: thin sheet, short edge",
        "Made-up example. 22 kN on four 5 mm bolts, 5500 N per bolt. The 1.5 mm sheet with "
        "the edge distance 8 mm FAILS: by hand bearing RF = 656 MPa * 5 mm * 1.5 mm / 5500 N "
        "= 0.89 and shear-out RF = 2 * 5.5 mm * 1.5 mm * 250 MPa / 5500 N = 0.75. "
        "Try a thicker sheet or a longer edge distance.",
        points,
        cases=(LoadCaseDefinition("LC1", "", forces=(_force("Pull", 22000.0, 0.0, 0.0, 0.0),)),),
        joint=joint,
        snapshots=(
            _snapshot(
                *_sheet_claims(
                    thin,
                    MADE_UP,
                    ftu=420.0,
                    fsu=250.0,
                    bearing={AllowableProperty.FBRU: (620.0, 800.0)},
                ),
                _material_claim(bolt, AllowableProperty.FSU, 540.0, MADE_UP),
            ),
        ),
    )


BUILDERS = {
    "ecss_eccentric_group": ecss_eccentric_group,
    "ecss_net_section": ecss_net_section,
    "ecss_preloaded_joint": ecss_preloaded_joint,
    "nasa_bracket_tension": nasa_bracket_tension,
    "nasa_preloaded_m12": nasa_preloaded_m12,
    "mil_riveted_lap_joint": mil_riveted_lap_joint,
    "fitting_load_cases": fitting_load_cases,
    "double_shear_bolts": double_shear_bolts,
    "square_group_moment": square_group_moment,
    "unequal_stiffness": unequal_stiffness,
    "overloaded_joint": overloaded_joint,
}


def main() -> int:
    EXAMPLES_DIR.mkdir(exist_ok=True)
    for name, build in BUILDERS.items():
        path = EXAMPLES_DIR / f"{name}{PROJECT_SUFFIX}"
        path.write_text(dumps_nytx(build()), encoding="utf-8", newline="\n")
        print(path.name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
