"""Selected check sets, joint orchestration and the version-3 assessment report."""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from jointbution.core import (
    AllowableApplicability,
    AllowableBasis,
    AllowableBasisMode,
    AllowableDefinition,
    AllowableProperty,
    AnalysisSettings,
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
    ShearPlaneDefinition,
    StackLayerDefinition,
    UnitSystem,
    assess_joint,
)
from jointbution.io import save_nytx
from jointbution.orchestration import (
    ResultIdentityError,
    assess_joint_bundle,
    solve_bundle,
)

_LIBRARY = Path(__file__).resolve().parents[1] / "libraries" / "mil_hdbk_5j_rt.json"
_CHECK_KEYS = (
    "check_id",
    "kind",
    "subject_id",
    "required",
    "applicability_basis",
    "method_id",
    "method_revision",
    "applicability",
    "evaluation",
    "missing_inputs",
    "warnings",
    "sources",
    "governing_reserve_factor",
    "details",
)
_REPORT_KEYS = (
    "format",
    "report_version",
    "application_version",
    "project_id",
    "input_revision",
    "input_hash",
    "assessment_hash",
    "library_snapshots",
    "analysis_method_id",
    "analysis_method_revision",
    "check_set",
    "completeness",
    "verdict",
    "tension_assessed",
    "checks",
    "load_sets",
    "envelope",
    "cases",
)


def _quantity(value: float, unit: str) -> Quantity:
    return Quantity(
        value=value,
        unit=unit,
        provenance=Provenance.USER_PROVIDED,
        confidence=1.0,
        source="synthetic joint",
    )


def _settings(check_set: AssessmentCheckSet) -> AssessmentSettings:
    return AssessmentSettings(AllowableBasisMode.SINGLE_VALUE, None, check_set)


def _source(source_id: str) -> AssessmentSource:
    return AssessmentSource(
        source_id=source_id,
        title="Synthetic controlled allowable",
        revision="test",
        locator="contract test only; not a public table",
        public_url=None,
        scope="Check-set identity only; not a production allowable.",
        limitations=("No numerical production table is stored.",),
    )


def _temperature() -> QuantityRange:
    return QuantityRange(_quantity(200.0, "K"), _quantity(400.0, "K"))


def _sheet(member_id: str) -> MemberDefinition:
    return MemberDefinition(
        member_id=member_id,
        material_family=MaterialFamily.ALUMINIUM_ALLOY,
        material_designation="synthetic-alloy-A",
        product_form="sheet",
        condition="synthetic-T",
        direction="L",
    )


def _rivet() -> FastenerAssessmentDefinition:
    return FastenerAssessmentDefinition(
        fastener_id="R1",
        kind=FastenerKind.RIVET,
        material_family=MaterialFamily.STEEL,
        material_designation="synthetic-rivet",
        product_form="wire",
        condition="synthetic-AD",
        direction="L",
        diameter=_quantity(4.8, "mm"),
        hole_diameter=_quantity(4.8, "mm"),
        shear_planes=(FastenerShearPlane("P1", False),),
        edge_distances=(
            FastenerEdgeDistance("L1", _quantity(8.4, "mm")),
            FastenerEdgeDistance("L2", _quantity(8.4, "mm")),
        ),
    )


def _assessment() -> MetalJointAssessmentInput:
    return MetalJointAssessmentInput(
        members=(_sheet("M1"), _sheet("M2")),
        stack_layers=(
            StackLayerDefinition("L1", "M1", _quantity(1.6, "mm")),
            StackLayerDefinition("L2", "M2", _quantity(1.6, "mm")),
        ),
        shear_planes=(ShearPlaneDefinition("P1", "L1", "L2"),),
        fasteners=(_rivet(),),
        design_temperature=_quantity(293.15, "K"),
        net_sections=(_net_row("L1"), _net_row("L2")),
    )


def _net_row(layer_id: str) -> NetSectionDefinition:
    """Straight row wide enough that the new required checks still pass.

    One 4.8 mm hole in a 30 mm width leaves a ligament. Authored K_R of 1
    and the sheet Ftu keep net-section tension above the fastener load.
    Edge distance 8.4 mm is below 2D, so shear-out is applicable; the sheet
    Fsu keeps that check above the same load.
    """

    return NetSectionDefinition(
        layer_id=layer_id,
        geometry=NetSectionGeometry.STRAIGHT_ROW,
        tension_source=NetSectionTensionSource.FASTENER_LOAD_SUM,
        reduction_source=NetSectionReductionSource.AUTHORED,
        gross_width=_quantity(30.0, "mm"),
        holes_in_row=1,
        reduction_factor=1.0,
    )


def _claim(
    allowable_id: str,
    property_name: AllowableProperty,
    basis: AllowableBasis,
    value: Quantity,
    *,
    fastener_kind: FastenerKind | None,
    designation: str | None,
    product_form: str | None,
    condition: str | None,
    family: MaterialFamily | None,
    thickness: QuantityRange | None,
    diameter: QuantityRange | None,
    edge_ratio: float | None,
    joint: JointConfiguration | None,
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
            temperature_range=_temperature(),
            statistical_basis=None,
            joint_configuration=joint,
        ),
        source=_source(f"source-{allowable_id}"),
    )


def _claims() -> tuple[AllowableDefinition, ...]:
    diameter = QuantityRange(_quantity(4.0, "mm"), _quantity(5.0, "mm"))
    thickness = QuantityRange(_quantity(1.0, "mm"), _quantity(3.0, "mm"))
    return (
        _claim(
            "fsu-rivet",
            AllowableProperty.FSU,
            AllowableBasis.ULTIMATE,
            _quantity(345.0, "MPa"),
            fastener_kind=FastenerKind.RIVET,
            designation="synthetic-rivet",
            product_form="wire",
            condition="synthetic-AD",
            family=MaterialFamily.STEEL,
            thickness=None,
            diameter=None,
            edge_ratio=None,
            joint=None,
        ),
        _claim(
            "fbru-1.5",
            AllowableProperty.FBRU,
            AllowableBasis.ULTIMATE,
            _quantity(104.0, "ksi"),
            fastener_kind=None,
            designation="synthetic-alloy-A",
            product_form="sheet",
            condition="synthetic-T",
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
            _quantity(129.0, "ksi"),
            fastener_kind=None,
            designation="synthetic-alloy-A",
            product_form="sheet",
            condition="synthetic-T",
            family=MaterialFamily.ALUMINIUM_ALLOY,
            thickness=thickness,
            diameter=None,
            edge_ratio=2.0,
            joint=None,
        ),
        _claim(
            "capacity",
            AllowableProperty.SYSTEM_CAPACITY,
            AllowableBasis.SYSTEM,
            _quantity(10000.0, "N"),
            fastener_kind=FastenerKind.RIVET,
            designation=None,
            product_form=None,
            condition=None,
            family=None,
            thickness=None,
            diameter=diameter,
            edge_ratio=None,
            joint=JointConfiguration.SINGLE_SHEAR,
        ),
        _claim(
            "ftu-sheet",
            AllowableProperty.FTU,
            AllowableBasis.ULTIMATE,
            _quantity(400.0, "MPa"),
            fastener_kind=None,
            designation="synthetic-alloy-A",
            product_form="sheet",
            condition="synthetic-T",
            family=MaterialFamily.ALUMINIUM_ALLOY,
            thickness=thickness,
            diameter=None,
            edge_ratio=None,
            joint=None,
        ),
        _claim(
            "fsu-sheet",
            AllowableProperty.FSU,
            AllowableBasis.ULTIMATE,
            _quantity(300.0, "MPa"),
            fastener_kind=None,
            designation="synthetic-alloy-A",
            product_form="sheet",
            condition="synthetic-T",
            family=MaterialFamily.ALUMINIUM_ALLOY,
            thickness=thickness,
            diameter=None,
            edge_ratio=None,
            joint=None,
        ),
    )


def _snapshot(claims: tuple[AllowableDefinition, ...]) -> EmbeddedAllowableSnapshot:
    return EmbeddedAllowableSnapshot(
        snapshot_id="snap-joint",
        library_id="synthetic-controlled-library",
        library_revision="r1",
        allowables=claims,
    )


def _loads(resultant_n: float) -> tuple[FastenerShearLoad, ...]:
    return (FastenerShearLoad("R1", _quantity(resultant_n, "N")),)


def test_public_set_names_every_required_check() -> None:
    assessment = _assessment()
    snapshots = (_snapshot(_claims()),)
    loads = _loads(100.0)
    public = assess_joint(
        assessment,
        _settings(AssessmentCheckSet.PUBLIC_NASA_MIL),
        snapshots,
        loads,
    )
    assert public.check_set is AssessmentCheckSet.PUBLIC_NASA_MIL
    assert public.summary.required_check_ids == (
        "fastener_shear:R1",
        "member_bearing:R1:L1",
        "member_bearing:R1:L2",
        "edge_shear_out:R1:L1",
        "edge_shear_out:R1:L2",
        "net_section_tension:L1",
        "net_section_tension:L2",
    )
    assert public.fastener_shear[0].check.method_id == "nasa_std_5020b_fastener_shear"
    assert all(
        item.check.evaluation is AssessmentEvaluation.PASS for item in public.member_bearing
    )
    assert public.summary.verdict is AssessmentVerdict.PASS
    assert public.summary.completeness is AssessmentCompleteness.COMPLETE


def _document(
    check_set: AssessmentCheckSet,
    claims: tuple[AllowableDefinition, ...],
    *,
    force_n: float,
) -> ProjectDocument:
    return ProjectDocument(
        project=Project(
            project_id="synthetic-joint-0001",
            name="Synthetic joint assessment",
            part_designation=None,
            drawing_number=None,
            revision=None,
            notes=None,
            unit_system=UnitSystem.SI,
        ),
        input_revision=0,
        analysis_settings=AnalysisSettings(method_id="r0", method_revision="0.1"),
        analysis_input=RigidPlanarDefinition(
            fasteners=(
                RigidPlanarFastenerDefinition(
                    fastener_id="R1",
                    x=_quantity(0.0, "mm"),
                    y=_quantity(0.0, "mm"),
                    relative_weight=_quantity(1.0, "dimensionless"),
                ),
            ),
            forces=(
                PlanarForceDefinition(
                    load_id="P1",
                    fx=_quantity(force_n, "N"),
                    fy=_quantity(0.0, "N"),
                    x=_quantity(0.0, "mm"),
                    y=_quantity(0.0, "mm"),
                ),
            ),
        ),
        assessment_settings=_settings(check_set),
        assessment_input=_assessment(),
        embedded_library_snapshots=(_snapshot(claims),),
    )


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "jointbution", *args],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def test_cli_v2_report_matches_core_in_both_languages(tmp_path: Path) -> None:
    public = _document(
        AssessmentCheckSet.PUBLIC_NASA_MIL,
        _claims(),
        force_n=1000.0,
    )
    public_path = tmp_path / "public.nytx"
    save_nytx(public, public_path)
    english = _run("--language", "en", "assess", str(public_path))
    czech = _run("--language", "cs", "assess", str(public_path))
    assert english.returncode == 0
    assert czech.returncode == 0
    assert english.stdout == czech.stdout
    payload = json.loads(english.stdout)
    assert list(payload) == list(_REPORT_KEYS)
    assert payload["format"] == "jointbution.assessment_report"
    assert payload["report_version"] == 6
    assert payload["check_set"] == "public_nasa_mil"
    bundle = solve_bundle(public)
    core = assess_joint_bundle(public, bundle, None)
    reported_results = (
        *core.fastener_shear,
        *core.member_bearing,
        *core.edge_shear_out,
        *core.net_section,
    )
    assert [item["check_id"] for item in payload["checks"]] == [
        item.check.check_id for item in reported_results
    ]
    assert payload["verdict"] == core.summary.verdict.value
    for reported, result in zip(payload["checks"], reported_results, strict=True):
        assert list(reported) == list(_CHECK_KEYS)
        assert reported["governing_reserve_factor"] == (
            result.governing_reserve_factor
            if hasattr(result, "governing_reserve_factor")
            else result.reserve_factor
        )
        if result.check.kind.value == "member_bearing":
            assert reported["details"]["fbru_mpa"] == result.fbru.convert_to("MPa").value
            assert reported["details"]["reserve_factor"] == result.reserve_factor
        if result.check.kind.value == "edge_shear_out":
            assert reported["details"]["e_over_d"] == result.edge_distance_ratio
            assert reported["details"]["length_rule"] == "edge_minus_radius"
            assert reported["details"]["fsu_estimated"] is False
            assert reported["details"]["edge_force_n"] == result.edge_force.convert_to("N").value
            assert reported["details"]["allowable_load_n"] == (
                result.allowable_load.convert_to("N").value
            )
            assert reported["details"]["reserve_factor"] == result.reserve_factor
        if result.check.kind.value == "net_section_tension":
            assert reported["details"]["geometry"] == "straight_row"
            assert reported["details"]["net_area_mm2"] == result.net_area.convert_to("mm**2").value
            assert reported["details"]["reduction_source"] == "authored"
            assert reported["details"]["reduction_factor"] == 1.0
            assert reported["details"]["tension_source"] == "fastener_load_sum"
            assert reported["details"]["ftu_mpa"] == result.ftu.convert_to("MPa").value
            assert reported["details"]["governing_fasteners"] == []
            tension_n = result.tension_load.convert_to("N").value
            assert reported["details"]["tension_load_n"] == tension_n
            assert reported["details"]["allowable_load_n"] == (
                result.allowable_load.convert_to("N").value
            )
            assert reported["details"]["reserve_factor"] == result.reserve_factor

    bare = replace(public, assessment_input=None, embedded_library_snapshots=())
    bare_path = tmp_path / "bare.nytx"
    save_nytx(bare, bare_path)
    rejected = _run("assess", str(bare_path))
    assert rejected.returncode != 0
    assert "MISSING_ASSESSMENT_INPUT" in rejected.stderr


def test_joint_bundle_rejects_stale_identity_and_missing_input() -> None:
    document = _document(
        AssessmentCheckSet.PUBLIC_NASA_MIL,
        _claims(),
        force_n=1000.0,
    )
    bundle = solve_bundle(document)
    assessed = assess_joint_bundle(document, bundle, None)
    assert assessed.summary.completeness is AssessmentCompleteness.COMPLETE

    edited = replace(document, input_revision=document.input_revision + 1)
    with pytest.raises(ResultIdentityError) as stale:
        assess_joint_bundle(edited, bundle, None)
    assert stale.value.code == "STALE_RESULT"

    bare = replace(document, assessment_input=None, embedded_library_snapshots=())
    with pytest.raises(InvalidAssessmentError) as missing:
        assess_joint_bundle(bare, bundle, None)
    assert missing.value.code == "MISSING_ASSESSMENT_INPUT"
