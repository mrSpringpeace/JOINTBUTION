"""Public MIL-HDBK-5J transcription: claims, rebuild check, and matching."""

from __future__ import annotations

import csv
import importlib.util
import subprocess
import sys
from io import StringIO
from pathlib import Path
from types import ModuleType

import pytest

from jointbution.core import (
    AllowableBasis,
    AllowableBasisMode,
    AllowableMatchRequest,
    AllowableMatchStatus,
    AllowableProperty,
    AllowableSubjectKind,
    AnalysisSettings,
    AssessmentCheckSet,
    AssessmentSettings,
    FastenerAssessmentDefinition,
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
    match_allowable,
)
from jointbution.io import loads_allowable_library
from jointbution.orchestration import embed_allowable_snapshot

ROOT = Path(__file__).resolve().parents[1]
CSV_PATH = ROOT / "libraries" / "sources" / "mil_hdbk_5j_rt.csv"
LIBRARY_PATH = ROOT / "libraries" / "mil_hdbk_5j_rt.json"
BUILDER_PATH = ROOT / "tools" / "build_mil_hdbk_5j_library.py"

_BEARING_LIMITATION = (
    "dry-pin bearing value; valid for t/D 0.25-0.50; e/D below 1.5 not covered"
)
_EXACT_CLAIMS = {
    "2024-T3-0p010-0p128-B-Fsu-sheet-L": (40.0, AllowableProperty.FSU, None),
    "2024-T3-0p010-0p128-A-Ftu-L-sheet-L": (64.0, AllowableProperty.FTU, None),
    "2024-T3-0p010-0p128-A-Fty-LT-sheet-LT": (42.0, AllowableProperty.FTY, None),
    "2024-T3-0p010-0p128-B-Fcy-L-sheet-L": (40.0, AllowableProperty.FCY, None),
    "2024-T3-0p010-0p128-B-Fbry-ed2p0-sheet-LT": (90.0, AllowableProperty.FBRY, 2.0),
    "7075-T6-0p126-0p249-A-Fbru-ed2p0-sheet-L": (156.0, AllowableProperty.FBRU, 2.0),
    "7075-T6-0p126-0p249-A-Fbru-ed2p0-sheet-LT": (156.0, AllowableProperty.FBRU, 2.0),
    "7075-T6-0p012-0p039-B-Fsu-sheet-L": (47.0, AllowableProperty.FSU, None),
    "4130-NT-0p000-0p188-S-Fbry-ed2p0-tubing-LT": (129.0, AllowableProperty.FBRY, 2.0),
    "4130-NT-0p000-0p188-S-Fbru-ed2p0-sheet-L": (200.0, AllowableProperty.FBRU, 2.0),
}
_YIELD = frozenset(
    {
        AllowableProperty.FTY,
        AllowableProperty.FCY,
        AllowableProperty.FBRY,
    }
)
_BEARING = frozenset({AllowableProperty.FBRU, AllowableProperty.FBRY})


def _load_builder() -> ModuleType:
    spec = importlib.util.spec_from_file_location("build_mil_hdbk_5j_library", BUILDER_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["build_mil_hdbk_5j_library"] = module
    spec.loader.exec_module(module)
    return module


def _user_quantity(value: float, unit: str) -> Quantity:
    return Quantity(
        value=value,
        unit=unit,
        provenance=Provenance.USER_PROVIDED,
        confidence=1.0,
        source="synthetic member",
    )


def _expanded_claim_count(csv_text: str) -> tuple[int, int]:
    rows = list(csv.DictReader(StringIO(csv_text, newline="")))
    claims = 0
    for row in rows:
        forms = [part for part in row["product_forms"].split("|") if part != ""]
        directions = [part for part in row["directions"].split("|") if part != ""]
        claims += len(forms) * len(directions)
    return len(rows), claims


def _sheet_assessment(thickness_in: float) -> MetalJointAssessmentInput:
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
    layers = (
        StackLayerDefinition("L1", "sheet", _user_quantity(thickness_in, "in")),
        StackLayerDefinition("L2", "other", _user_quantity(2.0, "mm")),
    )
    plane = ShearPlaneDefinition("P1", "L1", "L2")
    fastener = FastenerAssessmentDefinition(
        fastener_id="B1",
        kind=FastenerKind.BOLT,
        material_family=MaterialFamily.STEEL,
        material_designation="synthetic-fastener-steel",
        product_form="bar",
        condition="synthetic-HT",
        direction="L",
        diameter=_user_quantity(4.8, "mm"),
        shear_planes=(FastenerShearPlane(plane.shear_plane_id, False),),
    )
    return MetalJointAssessmentInput(
        members=(sheet, other),
        stack_layers=layers,
        shear_planes=(plane,),
        fasteners=(fastener,),
        design_temperature=_user_quantity(293.15, "K"),
    )


def _document(assessment: MetalJointAssessmentInput) -> ProjectDocument:
    quantity = _user_quantity
    return ProjectDocument(
        project=Project(
            project_id="synthetic-mil-hdbk-project",
            name="Synthetic MIL-HDBK match",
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
                    x=quantity(-10.0, "mm"),
                    y=quantity(-10.0, "mm"),
                    relative_weight=quantity(1.0, "dimensionless"),
                ),
            ),
            forces=(
                PlanarForceDefinition(
                    load_id="L1",
                    fx=quantity(1000.0, "N"),
                    fy=quantity(0.0, "N"),
                    x=quantity(0.0, "mm"),
                    y=quantity(0.0, "mm"),
                ),
            ),
        ),
        assessment_input=assessment,
    )


def test_csv_sanity_and_exact_claims() -> None:
    builder = _load_builder()
    csv_text = CSV_PATH.read_text(encoding="utf-8")
    row_count, expanded = _expanded_claim_count(csv_text)
    assert row_count == 116
    assert expanded == 208
    claims = builder.build_mil_hdbk_5j_allowables(csv_text)
    assert len(claims) == 208
    by_id = {claim.allowable_id: claim for claim in claims}
    assert len(by_id) == 208
    # value_id 2024-T3-0p010-0p128-A-Ftu-L states direction L only.
    # LT is the separate row 2024-T3-0p010-0p128-A-Ftu-LT (63 ksi).
    assert "2024-T3-0p010-0p128-A-Ftu-L-sheet-L" in by_id
    assert "2024-T3-0p010-0p128-A-Ftu-L-sheet-LT" not in by_id
    assert by_id["2024-T3-0p010-0p128-A-Ftu-LT-sheet-LT"].value.value == 63.0

    for allowable_id, (magnitude, property_name, edge) in _EXACT_CLAIMS.items():
        claim = by_id[allowable_id]
        assert claim.property is property_name
        assert claim.value.value == magnitude
        assert claim.value.unit == "ksi"
        assert claim.value.provenance is Provenance.LIBRARY
        assert claim.value.confidence == 1.0
        assert claim.value.source == allowable_id.split("-sheet-")[0].split("-tubing-")[0]
        ratio = claim.applicability.edge_distance_ratio
        if edge is None:
            assert ratio is None
        else:
            assert ratio is not None
            assert ratio.value == edge
            assert ratio.unit == "dimensionless"

    tubing = by_id["4130-NT-0p000-0p188-S-Fbru-ed2p0-tubing-LT"]
    assert tubing.value.value == 200.0
    forms = {
        claim.applicability.product_form
        for claim in claims
        if claim.allowable_id.startswith("4130-NT-0p000-0p188-S-Fbru-ed2p0-")
    }
    assert forms == {"sheet", "strip", "plate", "tubing"}

    for claim in claims:
        if claim.property in _YIELD:
            assert claim.basis is AllowableBasis.YIELD
        else:
            assert claim.basis is AllowableBasis.ULTIMATE
        assert claim.applicability.fastener_kind is None
        assert claim.applicability.diameter_range is None
        assert claim.applicability.joint_configuration is None
        thickness = claim.applicability.thickness_range
        assert thickness is not None
        assert thickness.minimum.unit == "in"
        assert thickness.maximum.unit == "in"
        window = claim.applicability.temperature_range
        assert window is not None
        assert window.minimum.value == 288.15
        assert window.minimum.unit == "K"
        assert window.maximum.value == 303.15
        assert window.maximum.unit == "K"
        if claim.property in _BEARING:
            assert claim.applicability.edge_distance_ratio is not None
            assert _BEARING_LIMITATION in claim.applicability.limitations
        else:
            assert claim.applicability.edge_distance_ratio is None
            assert _BEARING_LIMITATION not in claim.applicability.limitations

    fsu = by_id["2024-T3-0p010-0p128-B-Fsu-sheet-L"]
    assert fsu.applicability.limitations == (
        "source states no grain direction; value applies to L and LT",
    )
    ftu = by_id["2024-T3-0p010-0p128-A-Ftu-L-sheet-L"]
    assert ftu.applicability.limitations == ()
    assert ftu.applicability.material_designation == "2024"
    assert ftu.applicability.condition == "T3"
    assert ftu.applicability.direction == "L"
    assert ftu.source.source_id == "MIL-HDBK-5J-3.2.3.0(b1)"
    assert ftu.source.revision == "J (31 January 2003)"
    assert ftu.source.public_url == (
        "https://everyspec.com/MIL-HDBK/MIL-HDBK-0001-0099/MIL_HDBK_5J_139/"
    )
    assert ftu.source.locator == (
        "Table 3.2.3.0(b1), PDF page 373 (printed 3-71), column T3 sheet 0.010-0.128 A"
    )
    assert ftu.source.scope == "2024 T3; product forms: sheet"
    assert ftu.source.limitations == (
        "Cancelled handbook superseded by MMPDS; values are not current MMPDS allowables.",
        "Room temperature only.",
    )
    assert by_id["7075-T6-0p126-0p249-A-Fbru-ed2p0-sheet-L"].source.source_id == (
        "MIL-HDBK-5J-3.7.6.0(b1)"
    )
    assert tubing.source.source_id == "MIL-HDBK-5J-2.3.1.0(c1)"
    assert tubing.source.scope == (
        "AISI 4130 normalized and tempered; product forms: sheet, strip, plate, tubing"
    )


def test_check_passes_and_rejects_a_changed_transcription(tmp_path: Path) -> None:
    passed = subprocess.run(
        [sys.executable, str(BUILDER_PATH), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert passed.returncode == 0

    source_text = CSV_PATH.read_text(encoding="utf-8")
    needle = (
        "2024-T3-0p010-0p128-B-Fsu,Table 3.2.3.0(b1),373,3-71,"
        "T3 sheet 0.010-0.128 B,Fsu,b_basis,40,ksi,"
    )
    assert source_text.count(needle) == 1
    changed = tmp_path / "changed.csv"
    changed.write_text(
        source_text.replace(needle, needle.replace(",40,ksi,", ",41,ksi,"), 1),
        encoding="utf-8",
        newline="\n",
    )
    assert CSV_PATH.read_text(encoding="utf-8") == source_text
    failed = subprocess.run(
        [sys.executable, str(BUILDER_PATH), "--check", "--csv", str(changed)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert failed.returncode != 0


def test_blank_cell_names_the_value_id() -> None:
    builder = _load_builder()
    csv_text = CSV_PATH.read_text(encoding="utf-8")
    broken = csv_text.replace(
        "2024-T3-0p010-0p128-A-Ftu-L,Table 3.2.3.0(b1),373,3-71,"
        "T3 sheet 0.010-0.128 A,Ftu,a_basis,64,ksi,aluminium_alloy,2024,",
        "2024-T3-0p010-0p128-A-Ftu-L,Table 3.2.3.0(b1),373,3-71,"
        "T3 sheet 0.010-0.128 A,Ftu,a_basis,64,ksi,aluminium_alloy,,",
        1,
    )
    with pytest.raises(builder.MilHdbk5jLibraryError) as caught:
        builder.build_mil_hdbk_5j_allowables(broken)
    assert caught.value.value_id == "2024-T3-0p010-0p128-A-Ftu-L"


def test_library_embeds_and_matches_2024_t3_fsu() -> None:
    library_text = LIBRARY_PATH.read_text(encoding="utf-8")
    snapshot = loads_allowable_library(library_text, snapshot_id="mil-hdbk-5j-snapshot")
    assert snapshot.library_id == "mil-hdbk-5j-rt"
    assert snapshot.library_revision == "MIL-HDBK-5J 2003-01-31; transcription 1"
    assessment = _sheet_assessment(0.063)
    document = embed_allowable_snapshot(_document(assessment), snapshot)
    assert document.input_revision == 1
    assert document.assessment_input is assessment
    request = AllowableMatchRequest(
        AllowableSubjectKind.MEMBER_LAYER,
        "L1",
        AllowableProperty.FSU,
    )
    single = match_allowable(
        request,
        assessment,
        AssessmentSettings(
            AllowableBasisMode.SINGLE_VALUE,
            None,
            AssessmentCheckSet.PUBLIC_NASA_MIL,
        ),
        document.embedded_library_snapshots,
    )
    assert single.status is AllowableMatchStatus.AMBIGUOUS
    assert {item.allowable_id for item in single.matched} == {
        "2024-T3-0p010-0p128-A-Fsu-sheet-L",
        "2024-T3-0p010-0p128-B-Fsu-sheet-L",
    }
    statistical = match_allowable(
        request,
        assessment,
        AssessmentSettings(
            AllowableBasisMode.STATISTICAL_BASIS,
            StatisticalBasis.B_BASIS,
            AssessmentCheckSet.PUBLIC_NASA_MIL,
        ),
        document.embedded_library_snapshots,
    )
    assert statistical.status is AllowableMatchStatus.MATCHED
    assert statistical.matched[0].allowable_id == "2024-T3-0p010-0p128-B-Fsu-sheet-L"
    matched = next(
        claim
        for claim in snapshot.allowables
        if claim.allowable_id == statistical.matched[0].allowable_id
    )
    assert matched.value.value == 40.0
    assert matched.value.unit == "ksi"

    thicker = _sheet_assessment(0.130)
    thick_match = match_allowable(
        request,
        thicker,
        AssessmentSettings(
            AllowableBasisMode.SINGLE_VALUE,
            None,
            AssessmentCheckSet.PUBLIC_NASA_MIL,
        ),
        document.embedded_library_snapshots,
    )
    thick_ids = {item.allowable_id for item in thick_match.matched}
    assert thick_ids == {
        "2024-T3-0p129-0p249-A-Fsu-sheet-L",
        "2024-T3-0p129-0p249-B-Fsu-sheet-L",
    }
    assert all("0p129-0p249" in allowable_id for allowable_id in thick_ids)
    assert all("0p010-0p128" not in allowable_id for allowable_id in thick_ids)
