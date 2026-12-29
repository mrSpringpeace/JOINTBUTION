"""Joint view copies assess_joint_bundle. It does not recompute a check."""

from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import patch

from jointbution.core import (
    R0_METHOD_ID,
    R0_METHOD_REVISION,
    AllowableBasisMode,
    AllowableMatchStatus,
    AnalysisSettings,
    AssessmentCheckKind,
    AssessmentCheckSet,
    AssessmentEvaluation,
    AssessmentSettings,
    FastenerAssessmentDefinition,
    FastenerEdgeDistance,
    FastenerKind,
    FastenerShearPlane,
    MaterialFamily,
    MemberDefinition,
    MetalJointAssessmentInput,
    PlanarForceDefinition,
    Project,
    ProjectDocument,
    Provenance,
    Quantity,
    RigidPlanarDefinition,
    RigidPlanarFastenerDefinition,
    ShearPlaneDefinition,
    StackLayerDefinition,
    StatisticalBasis,
    UnitSystem,
)
from jointbution.gui.presenter import joint_assessment_view
from jointbution.i18n import load_catalogs
from jointbution.io import loads_allowable_library
from jointbution.orchestration import assess_joint_bundle, solve_bundle
from test_gui_shear_view import synthetic_shear_document

_LIBRARY = Path(__file__).resolve().parents[1] / "libraries" / "mil_hdbk_5j_rt.json"

_MISSING_INPUTS = (
    "bearing_thread_in_hole",
    "edge_distance",
    "bearing_e_over_d_below_1_5",
    "bearing_t_over_d_outside_0_25_0_50",
    "fbru:matched",
    "fbru:ambiguous",
    "fbru:no_match",
    "fbru:missing_project_input",
    "fbru:ambiguous_at_e_over_d",
    "fbru_e_over_d_1.5",
    "fbru_e_over_d_2.0",
)


def _quantity(value: float, unit: str) -> Quantity:
    return Quantity(
        value=value,
        unit=unit,
        provenance=Provenance.USER_PROVIDED,
        confidence=1.0,
        source="synthetic joint view",
    )


def _newtons(quantity: Quantity | None) -> float | None:
    if quantity is None:
        return None
    return quantity.convert_to("N").value


def _copied_numbers(document: ProjectDocument) -> None:
    bundle = solve_bundle(document)
    view = joint_assessment_view(document, bundle)
    direct = assess_joint_bundle(document, bundle, None)
    copied: list[tuple[float | None, float | None, float | None]] = []
    for result in direct.fastener_shear:
        for plane in result.planes:
            copied.append(
                (
                    _newtons(plane.plane_load),
                    _newtons(plane.allowable_load),
                    plane.reserve_factor,
                )
            )
    for result in direct.member_bearing:
        copied.append(
            (
                _newtons(result.bearing_load),
                _newtons(result.allowable_load),
                result.reserve_factor,
            )
        )
    for result in direct.edge_shear_out:
        copied.append(
            (
                _newtons(result.edge_force),
                _newtons(result.allowable_load),
                result.reserve_factor,
            )
        )
    for result in direct.net_section:
        copied.append(
            (
                _newtons(result.tension_load),
                _newtons(result.allowable_load),
                result.reserve_factor,
            )
        )
    assert view.kind == "assessed"
    assert view.completeness is direct.summary.completeness
    assert view.verdict is direct.summary.verdict
    assert len(view.rows) == len(copied)
    for row, (demand_n, capacity_n, reserve_factor) in zip(view.rows, copied, strict=True):
        assert row.demand_n == demand_n
        assert row.capacity_n == capacity_n
        # An independent assessment allocates new floats. Exact equality shows
        # the view did not round. Identity is checked against one frozen call.
        assert row.reserve_factor == reserve_factor
    with patch("jointbution.gui.presenter.assess_joint_bundle", return_value=direct):
        copied_view = joint_assessment_view(document, bundle)
    for row, (_demand_n, _capacity_n, reserve_factor) in zip(
        copied_view.rows, copied, strict=True
    ):
        assert row.reserve_factor is reserve_factor


def test_view_numbers_are_the_bundle_numbers() -> None:
    _copied_numbers(synthetic_shear_document(assessment="double"))
    _copied_numbers(synthetic_shear_document())


def test_bearing_capacity_is_the_published_fbru_product() -> None:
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
    document = ProjectDocument(
        project=Project(
            project_id="synthetic-bearing-0001",
            name="Synthetic bearing joint",
            part_designation=None,
            drawing_number=None,
            revision=None,
            notes=None,
            unit_system=UnitSystem.SI,
        ),
        input_revision=0,
        analysis_settings=AnalysisSettings(
            method_id=R0_METHOD_ID,
            method_revision=R0_METHOD_REVISION,
        ),
        analysis_input=RigidPlanarDefinition(
            fasteners=(
                RigidPlanarFastenerDefinition(
                    fastener_id="B1",
                    x=_quantity(0.0, "mm"),
                    y=_quantity(0.0, "mm"),
                    relative_weight=_quantity(1.0, "dimensionless"),
                ),
            ),
            forces=(
                PlanarForceDefinition(
                    load_id="L1",
                    fx=_quantity(1000.0, "N"),
                    fy=_quantity(0.0, "N"),
                    x=_quantity(0.0, "mm"),
                    y=_quantity(0.0, "mm"),
                ),
            ),
        ),
        assessment_settings=AssessmentSettings(
            AllowableBasisMode.STATISTICAL_BASIS,
            StatisticalBasis.B_BASIS,
            AssessmentCheckSet.PUBLIC_NASA_MIL,
        ),
        assessment_input=assessment,
        embedded_library_snapshots=(snapshot,),
    )
    bundle = solve_bundle(document)
    view = joint_assessment_view(document, bundle)
    direct = assess_joint_bundle(document, bundle, None)
    core = next(item for item in direct.member_bearing if item.layer_id == "L1")
    row = next(item for item in view.rows if item.subject == "B1 / L1")
    assert core.fbru is not None
    assert core.diameter is not None
    assert core.thickness is not None
    assert core.allowable_load is not None
    assert core.fbru.unit == "MPa"
    assert core.allowable_load.unit == "N"
    product_n = (
        core.fbru.value
        * core.diameter.convert_to("mm").value
        * core.thickness.convert_to("mm").value
    )
    assert core.allowable_load.value == product_n
    assert row.capacity_n == core.allowable_load.value
    assert row.capacity_n == product_n
    assert row.reserve_factor == core.reserve_factor
    assert row.kind is AssessmentCheckKind.MEMBER_BEARING
    with patch("jointbution.gui.presenter.assess_joint_bundle", return_value=direct):
        copied_view = joint_assessment_view(document, bundle)
    copied_row = next(item for item in copied_view.rows if item.subject == "B1 / L1")
    assert copied_row.reserve_factor is core.reserve_factor


def test_missing_edge_distance_leaves_bearing_unevaluated() -> None:
    document = synthetic_shear_document()
    bundle = solve_bundle(document)
    view = joint_assessment_view(document, bundle)
    bearing = [row for row in view.rows if row.kind is AssessmentCheckKind.MEMBER_BEARING]
    assert len(bearing) == 2
    for row in bearing:
        assert row.evaluation is AssessmentEvaluation.NOT_EVALUATED
        assert "edge_distance" in row.missing_inputs
        assert row.reserve_factor is None
        assert row.capacity_n is None


def test_every_core_tension_code_has_a_text_in_both_catalogs() -> None:
    """Read the codes from the core, so a new one cannot reach the user raw."""

    folder = Path(__file__).resolve().parents[1] / "src" / "jointbution" / "core"
    text = "\n".join(
        (folder / name).read_text(encoding="utf-8")
        for name in (
            "loads/axial.py",
            "assessment/fastener_tension.py",
            "assessment/fastener_interaction.py",
        )
    )
    constants = dict(re.findall(r'^(_?[A-Z][A-Z0-9_]+) = "([A-Za-z0-9_]+)"$', text, re.M))
    warnings = {code for code in constants.values() if code.isupper()}
    missing = {code for name, code in constants.items() if "HEEL" in name and code.islower()}
    assert "OUT_OF_PLANE_COMPRESSION_IGNORED" in warnings
    assert missing
    for catalog in load_catalogs().values():
        assert {f"gui.joint.warning.{code}" for code in warnings} <= catalog.keys()
        assert {f"gui.joint.missing.{code}" for code in missing} <= catalog.keys()


def test_every_joint_code_and_enum_has_distinct_en_and_cs_text() -> None:
    catalogs = load_catalogs()
    keys: set[str] = set()
    for kind in AssessmentCheckKind:
        keys.add(f"gui.joint.kind.{kind.value}")
    for check_set in AssessmentCheckSet:
        keys.add(f"gui.joint.check_set.{check_set.value}")
    for status in AllowableMatchStatus:
        keys.add(f"gui.joint.missing.fbru.{status.value}")
    for code in _MISSING_INPUTS:
        keys.add(f"gui.joint.missing.{code.replace(':', '.')}")
    for key in keys:
        english = catalogs["en"][key]
        czech = catalogs["cs"][key]
        assert english != ""
        assert czech != ""
        assert english != czech
