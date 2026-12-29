"""Orchestration and CLI report for the fastener ultimate-shear check."""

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
    AssessmentSettings,
    AssessmentSource,
    EmbeddedAllowableSnapshot,
    FastenerAssessmentDefinition,
    FastenerKind,
    FastenerShearLoad,
    FastenerShearPlane,
    InvalidAssessmentError,
    MaterialFamily,
    MemberDefinition,
    MetalJointAssessmentInput,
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
    assess_fastener_shear,
)
from jointbution.io.project_json import save_nytx
from jointbution.orchestration import (
    ResultIdentityError,
    assess_fastener_shear_bundle,
    assess_joint_bundle,
    solve_bundle,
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
_PLANE_KEYS = (
    "shear_plane_id",
    "thread_in_shear_plane",
    "plane_load_n",
    "shear_area_mm2",
    "fsu_mpa",
    "allowable_load_n",
    "reserve_factor",
)


def _quantity(value: float, unit: str) -> Quantity:
    return Quantity(
        value=value,
        unit=unit,
        provenance=Provenance.USER_PROVIDED,
        confidence=1.0,
        source="synthetic shear",
    )


def _document(*, force_n: float = 10000.0, with_assessment: bool = True) -> ProjectDocument:
    assessment = None
    snapshots: tuple[EmbeddedAllowableSnapshot, ...] = ()
    if with_assessment:
        fastener = FastenerAssessmentDefinition(
            fastener_id="F1",
            kind=FastenerKind.BOLT,
            material_family=MaterialFamily.STEEL,
            material_designation="synthetic-fastener-steel",
            product_form="bar",
            condition="synthetic-HT",
            direction="L",
            diameter=_quantity(4.8, "mm"),
            shear_planes=(FastenerShearPlane("P1", False),),
        )
        assessment = MetalJointAssessmentInput(
            members=(
                MemberDefinition(
                    member_id="M1",
                    material_family=MaterialFamily.ALUMINIUM_ALLOY,
                    material_designation="synthetic-alloy-A",
                    product_form="sheet",
                    condition="synthetic-T",
                    direction="L",
                ),
                MemberDefinition(
                    member_id="M2",
                    material_family=MaterialFamily.ALUMINIUM_ALLOY,
                    material_designation="synthetic-alloy-B",
                    product_form="sheet",
                    condition="synthetic-T",
                    direction="L",
                ),
            ),
            stack_layers=(
                StackLayerDefinition("L1", "M1", _quantity(1.6, "mm")),
                StackLayerDefinition("L2", "M2", _quantity(2.0, "mm")),
            ),
            shear_planes=(ShearPlaneDefinition("P1", "L1", "L2"),),
            fasteners=(fastener,),
            design_temperature=_quantity(296.15, "K"),
        )
        claim = AllowableDefinition(
            allowable_id="fsu-f1",
            property=AllowableProperty.FSU,
            basis=AllowableBasis.ULTIMATE,
            value=_quantity(345.0, "MPa"),
            applicability=AllowableApplicability(
                material_family=MaterialFamily.STEEL,
                fastener_kind=FastenerKind.BOLT,
                material_designation="synthetic-fastener-steel",
                product_form="bar",
                condition="synthetic-HT",
                direction="L",
                thickness_range=None,
                diameter_range=None,
                edge_distance_ratio=None,
                temperature_range=QuantityRange(
                    _quantity(219.15, "K"),
                    _quantity(366.15, "K"),
                ),
                statistical_basis=None,
                joint_configuration=None,
            ),
            source=AssessmentSource(
                source_id="synthetic-shear-source",
                title="Synthetic controlled fastener shear allowable",
                revision="test",
                locator="contract test only; not a public table",
                public_url=None,
                scope="Shear-check identity only; not a production allowable.",
                limitations=("No numerical production table is stored.",),
            ),
        )
        snapshots = (
            EmbeddedAllowableSnapshot(
                snapshot_id="snap-shear",
                library_id="synthetic-controlled-library",
                library_revision="r1",
                allowables=(claim,),
            ),
        )
    return ProjectDocument(
        project=Project(
            project_id="synthetic-shear-0001",
            name="Synthetic shear joint",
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
                    fastener_id="F1",
                    x=_quantity(0.0, "mm"),
                    y=_quantity(0.0, "mm"),
                    relative_weight=_quantity(1.0, "dimensionless"),
                ),
            ),
            forces=(
                PlanarForceDefinition(
                    load_id="L1",
                    fx=_quantity(force_n, "N"),
                    fy=_quantity(0.0, "N"),
                    x=_quantity(0.0, "mm"),
                    y=_quantity(0.0, "mm"),
                ),
            ),
        ),
        assessment_settings=AssessmentSettings(
            AllowableBasisMode.SINGLE_VALUE,
            None,
            AssessmentCheckSet.PUBLIC_NASA_MIL,
        ),
        assessment_input=assessment,
        embedded_library_snapshots=snapshots,
    )


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "jointbution", *args],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def test_orchestration_matches_core_and_rejects_a_stale_bundle() -> None:
    document = _document()
    bundle = solve_bundle(document)
    assert bundle.run.result.fasteners[0].magnitude_n == 10000.0
    assessed = assess_fastener_shear_bundle(document, bundle)
    assert document.assessment_input is not None
    core = assess_fastener_shear(
        document.assessment_input,
        document.assessment_settings,
        document.embedded_library_snapshots,
        tuple(
            FastenerShearLoad(
                fastener_id=item.fastener_id,
                resultant=Quantity(
                    value=item.magnitude_n,
                    unit="N",
                    provenance=Provenance.DERIVED,
                    confidence=1.0,
                    source="synthetic comparison",
                ),
            )
            for item in bundle.run.result.fasteners
        ),
    )
    assert assessed.results[0].governing_reserve_factor == (
        core.results[0].governing_reserve_factor
    )
    assert assessed.results[0].governing_reserve_factor is not None

    edited = replace(document, input_revision=document.input_revision + 1)
    with pytest.raises(ResultIdentityError) as stale:
        assess_fastener_shear_bundle(edited, bundle)
    assert stale.value.code == "STALE_RESULT"

    bare = replace(
        document,
        assessment_input=None,
        embedded_library_snapshots=(),
    )
    with pytest.raises(InvalidAssessmentError) as missing:
        assess_fastener_shear_bundle(bare, bundle)
    assert missing.value.code == "MISSING_ASSESSMENT_INPUT"


def test_cli_assess_report_matches_orchestration_and_is_not_localized(
    tmp_path: Path,
    minimal_document: ProjectDocument,
) -> None:
    document = _document()
    path = tmp_path / "shear.nytx"
    save_nytx(document, path)
    english = _run("--language", "en", "assess", str(path))
    czech = _run("--language", "cs", "assess", str(path))
    assert english.returncode == 0
    assert czech.returncode == 0
    assert english.stderr == ""
    assert czech.stderr == ""
    assert english.stdout == czech.stdout
    assert english.stdout.endswith("\n")
    assert not english.stdout.endswith("\n\n")

    payload = json.loads(english.stdout)
    json.dumps(payload, allow_nan=False)
    assert list(payload) == list(_REPORT_KEYS)
    assert payload["format"] == "jointbution.assessment_report"
    assert payload["report_version"] == 6
    assert payload["application_version"] == "2.42"
    assert payload["check_set"] == "public_nasa_mil"
    check = payload["checks"][0]
    assert list(check) == list(_CHECK_KEYS)
    assert list(check["details"]["planes"][0]) == list(_PLANE_KEYS)

    bundle = solve_bundle(document)
    joint = assess_joint_bundle(document, bundle, None)
    shear = assess_fastener_shear_bundle(document, bundle)
    assert payload["verdict"] == joint.summary.verdict.value
    assert payload["completeness"] == joint.summary.completeness.value
    assert [item["check_id"] for item in payload["checks"]] == [
        item.check.check_id
        for item in (
            *joint.fastener_shear,
            *joint.member_bearing,
            *joint.edge_shear_out,
            *joint.net_section,
        )
    ]
    assert check["governing_reserve_factor"] == shear.results[0].governing_reserve_factor
    assert check["method_id"] == "nasa_std_5020b_fastener_shear"
    assert check["method_revision"] == "1"
    assert payload["input_hash"] == bundle.request.input_hash

    bare_path = tmp_path / "bare.nytx"
    save_nytx(minimal_document, bare_path)
    rejected = _run("assess", str(bare_path))
    assert rejected.returncode != 0
    assert "MISSING_ASSESSMENT_INPUT" in rejected.stderr

    zero_path = tmp_path / "zero.nytx"
    save_nytx(_document(force_n=0.0), zero_path)
    zero = _run("assess", str(zero_path))
    assert zero.returncode == 0
    zero_payload = json.loads(zero.stdout)
    json.dumps(zero_payload, allow_nan=False)
    zero_shear = zero_payload["checks"][0]
    assert zero_payload["verdict"] == "not_evaluated"
    assert zero_payload["completeness"] == "incomplete"
    assert zero_shear["governing_reserve_factor"] is None
    assert zero_shear["warnings"] == ["ZERO_SHEAR_LOAD"]
    assert zero_shear["details"]["planes"][0]["reserve_factor"] is None
    assert len(zero_payload["checks"]) == 7
    assert zero_payload["checks"][0]["kind"] == "fastener_shear"
    bearing_checks = [
        item for item in zero_payload["checks"] if item["kind"] == "member_bearing"
    ]
    assert len(bearing_checks) == 2
    for bearing in bearing_checks:
        assert bearing["evaluation"] == "not_evaluated"
        assert bearing["missing_inputs"] == [
            "edge_distance",
            "fbru:no_match",
            "hole_diameter",
        ]
