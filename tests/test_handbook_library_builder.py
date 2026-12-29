"""Generic handbook builder: public MIL profile and licensed MMPDS profile.

Numbers in the licensed cases are synthetic. No MMPDS table is transcribed.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

from conftest import make_minimal_document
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
from jointbution.io import load_allowable_library, loads_allowable_library
from jointbution.orchestration import embed_allowable_snapshot

ROOT = Path(__file__).resolve().parents[1]
CSV_PATH = ROOT / "libraries" / "sources" / "mil_hdbk_5j_rt.csv"
LIBRARY_PATH = ROOT / "libraries" / "mil_hdbk_5j_rt.json"
HANDBOOK_PATH = ROOT / "tools" / "build_handbook_library.py"
WRAPPER_PATH = ROOT / "tools" / "build_mil_hdbk_5j_library.py"
_REFUSED_NAME = "task0029-refused-library.json"
_BEARING_LIMITATION = (
    "dry-pin bearing value; valid for t/D 0.25-0.50; e/D below 1.5 not covered"
)
_MMPDS_LIMITATIONS = (
    "Licensed handbook (copyright FAA, licensed to Battelle); values must not be redistributed.",
    "Room temperature only.",
    "MMPDS-03 is not the current MMPDS edition.",
)
_MMPDS_TITLE = "MMPDS-03 Metallic Materials Properties Development and Standardization"
_INSIDE_REPOSITORY_RULE = (
    "A licensed handbook CSV or library must stay outside the repository."
)
_SYNTHETIC_ROWS = (
    "SYN-A-Ftu,Table 0.0.0(syn),0,0-0,synthetic column A,Ftu,a_basis,11.5,ksi,"
    "aluminium_alloy,SYN-ALLOY,sheet,SYN-T,L,0.5,1.5,in,,",
    "SYN-B-Fbry,Table 0.0.0(syn),0,0-0,synthetic column B,Fbry,b_basis,22.5,ksi,"
    "aluminium_alloy,SYN-ALLOY,sheet,SYN-T,L|LT,0.5,1.5,in,1.25,",
    "SYN-S-Fsu,Table 0.0.1(syn),0,0-0,synthetic column S,Fsu,s_basis,33.5,ksi,"
    "steel,SYN-STEEL,plate|bar,SYN-HT,L,1.0,2.0,in,,synthetic transcription note",
)
# Same qualifiers as the public 2024-T3 sheet claim. The magnitude is not
# the public table value; it exists so two libraries can match one member.
_OVERLAP_ROW = (
    "SYN-OVERLAP-A-Ftu,Table 0.0.0(syn),0,0-0,synthetic overlap A,Ftu,a_basis,11.5,ksi,"
    "aluminium_alloy,2024,sheet,T3,L,0.010,0.128,in,,"
)


def _load_module(module_name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(module_name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def _modules() -> tuple[ModuleType, ModuleType]:
    wrapper = _load_module("build_mil_hdbk_5j_library", WRAPPER_PATH)
    handbook = sys.modules["build_handbook_library"]
    return handbook, wrapper


HANDBOOK, WRAPPER = _modules()


def _header() -> str:
    return CSV_PATH.read_text(encoding="utf-8").splitlines()[0]


def _synthetic_csv() -> str:
    return _header() + "\n" + "\n".join(_SYNTHETIC_ROWS) + "\n"


def _overlap_csv() -> str:
    return _header() + "\n" + _OVERLAP_ROW + "\n"


def _run(script: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def _is_inside_repository(path: Path) -> bool:
    resolved_key = path.resolve().as_posix().casefold().rstrip("/")
    root_key = ROOT.resolve().as_posix().casefold().rstrip("/")
    return resolved_key == root_key or resolved_key.startswith(f"{root_key}/")


@pytest.fixture
def outside_repo() -> Iterator[Path]:
    """Scratch directory the licensed profile is allowed to write.

    Verification points TEMP at a directory inside the repository. The
    licensed profile must reject that, so the success path uses a temp
    directory that resolves outside the repository root.
    """

    local_appdata = os.environ.get("LOCALAPPDATA")
    if not local_appdata:
        pytest.fail("LOCALAPPDATA is unset.")
    # Parallel test processes must not delete each other's folder.
    scratch = Path(local_appdata) / "Temp" / f"jointbution-task0029-licensed-{os.getpid()}"
    if _is_inside_repository(scratch):
        pytest.fail("licensed scratch directory resolved inside the repository.")
    if scratch.exists():
        shutil.rmtree(scratch)
    scratch.mkdir(parents=True)
    try:
        yield scratch
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _user_quantity(value: float, unit: str) -> Quantity:
    return Quantity(
        value=value,
        unit=unit,
        provenance=Provenance.USER_PROVIDED,
        confidence=1.0,
        source="synthetic member",
    )


def _sheet_assessment() -> MetalJointAssessmentInput:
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
        StackLayerDefinition("L1", "sheet", _user_quantity(0.063, "in")),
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
    # Identity fields are synthetic. The geometry is only here so the
    # document validator accepts an assessment input.
    return ProjectDocument(
        project=Project(
            project_id="synthetic-handbook-project",
            name="Synthetic handbook match",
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


def test_profiles_name_the_two_handbooks() -> None:
    assert set(HANDBOOK.PROFILES) == {"mil-hdbk-5j", "mmpds-03"}
    assert HANDBOOK.PROFILES["mil-hdbk-5j"] is HANDBOOK.MIL_HDBK_5J_PROFILE
    assert HANDBOOK.PROFILES["mmpds-03"] is HANDBOOK.MMPDS_03_PROFILE
    mil = HANDBOOK.MIL_HDBK_5J_PROFILE
    assert mil.library_id == "mil-hdbk-5j-rt"
    assert mil.library_revision == "MIL-HDBK-5J 2003-01-31; transcription 1"
    assert mil.licensed is False
    assert mil.default_csv == CSV_PATH
    assert mil.default_library == LIBRARY_PATH
    mmpds = HANDBOOK.MMPDS_03_PROFILE
    assert mmpds.library_id == "mmpds-03-rt"
    assert mmpds.library_revision == "MMPDS-03 2006-10-01; transcription 1"
    assert mmpds.handbook_title == _MMPDS_TITLE
    assert mmpds.handbook_revision == "MMPDS-03 (1 October 2006)"
    assert mmpds.public_url is None
    assert mmpds.source_limitations == _MMPDS_LIMITATIONS
    assert mmpds.licensed is True
    assert mmpds.default_csv is None
    assert mmpds.default_library is None
    assert WRAPPER.MilHdbk5jLibraryError is HANDBOOK.HandbookLibraryError


def test_mil_profile_matches_the_committed_library() -> None:
    csv_text = CSV_PATH.read_text(encoding="utf-8")
    produced = HANDBOOK.library_text_from_csv(csv_text, HANDBOOK.MIL_HDBK_5J_PROFILE)
    assert produced.encode("utf-8") == LIBRARY_PATH.read_bytes()
    assert WRAPPER.library_text_from_csv(csv_text) == produced
    assert WRAPPER.build_mil_hdbk_5j_allowables(csv_text) == (
        HANDBOOK.build_handbook_allowables(csv_text, HANDBOOK.MIL_HDBK_5J_PROFILE)
    )
    generic = _run(HANDBOOK_PATH, ["--profile", "mil-hdbk-5j", "--check"])
    wrapped = _run(WRAPPER_PATH, ["--check"])
    assert generic.returncode == 0
    assert generic.stdout == ""
    assert generic.stderr == ""
    assert wrapped.returncode == 0
    assert wrapped.stdout == ""
    assert wrapped.stderr == ""


def test_licensed_profile_transcribes_synthetic_rows(outside_repo: Path) -> None:
    csv_text = _synthetic_csv()
    claims = HANDBOOK.build_handbook_allowables(csv_text, HANDBOOK.MMPDS_03_PROFILE)
    assert len(claims) == 5
    by_id = {claim.allowable_id: claim for claim in claims}
    assert set(by_id) == {
        "SYN-A-Ftu-sheet-L",
        "SYN-B-Fbry-sheet-L",
        "SYN-B-Fbry-sheet-LT",
        "SYN-S-Fsu-plate-L",
        "SYN-S-Fsu-bar-L",
    }
    basis_a = by_id["SYN-A-Ftu-sheet-L"]
    basis_b = by_id["SYN-B-Fbry-sheet-LT"]
    basis_s = by_id["SYN-S-Fsu-bar-L"]
    assert basis_a.basis is AllowableBasis.ULTIMATE
    assert basis_a.applicability.statistical_basis is StatisticalBasis.A_BASIS
    assert basis_a.value.value == 11.5
    assert basis_a.applicability.edge_distance_ratio is None
    assert basis_a.applicability.limitations == ()
    assert basis_a.source.source_id == "MMPDS-03-0.0.0(syn)"
    assert basis_b.basis is AllowableBasis.YIELD
    assert basis_b.applicability.statistical_basis is StatisticalBasis.B_BASIS
    assert basis_b.value.value == 22.5
    edge = basis_b.applicability.edge_distance_ratio
    assert edge is not None
    assert edge.value == 1.25
    assert edge.unit == "dimensionless"
    assert basis_b.applicability.limitations == (_BEARING_LIMITATION,)
    assert basis_b.source.source_id == "MMPDS-03-0.0.0(syn)"
    assert basis_s.basis is AllowableBasis.ULTIMATE
    assert basis_s.applicability.statistical_basis is StatisticalBasis.S_BASIS
    assert basis_s.value.value == 33.5
    assert basis_s.applicability.edge_distance_ratio is None
    assert basis_s.applicability.limitations == ("synthetic transcription note",)
    assert _BEARING_LIMITATION not in basis_s.applicability.limitations
    assert basis_s.source.source_id == "MMPDS-03-0.0.1(syn)"
    for claim in claims:
        assert claim.value.unit == "ksi"
        assert claim.value.provenance is Provenance.LIBRARY
        assert claim.value.confidence == 1.0
        assert claim.source.public_url is None
        assert claim.source.title == _MMPDS_TITLE
        assert claim.source.revision == "MMPDS-03 (1 October 2006)"
        assert claim.source.limitations == _MMPDS_LIMITATIONS
        window = claim.applicability.temperature_range
        assert window is not None
        assert window.minimum.value == 288.15
        assert window.maximum.value == 303.15
        assert window.minimum.unit == "K"
        assert window.maximum.unit == "K"

    csv_path = outside_repo / "handbook.csv"
    library_path = outside_repo / "mmpds-03-rt.json"
    csv_path.write_text(csv_text, encoding="utf-8", newline="\n")
    assert not _is_inside_repository(csv_path)
    assert not _is_inside_repository(library_path)
    written = _run(
        HANDBOOK_PATH,
        [
            "--profile",
            "mmpds-03",
            "--write",
            "--csv",
            str(csv_path),
            "--library",
            str(library_path),
        ],
    )
    assert written.returncode == 0
    assert written.stdout == ""
    assert written.stderr == ""
    assert library_path.name not in written.stdout
    assert library_path.name not in written.stderr
    produced = HANDBOOK.library_text_from_csv(csv_text, HANDBOOK.MMPDS_03_PROFILE)
    assert library_path.read_bytes() == produced.encode("utf-8")
    loaded = load_allowable_library(library_path, snapshot_id="mmpds-03-snapshot")
    assert loaded.library_id == "mmpds-03-rt"
    assert loaded.library_revision == "MMPDS-03 2006-10-01; transcription 1"
    assert loaded.allowables == claims
    checked = _run(
        HANDBOOK_PATH,
        [
            "--profile",
            "mmpds-03",
            "--check",
            "--csv",
            str(csv_path),
            "--library",
            str(library_path),
        ],
    )
    assert checked.returncode == 0
    assert checked.stdout == ""
    assert checked.stderr == ""


def test_licensed_profile_refuses_a_library_inside_the_repository(outside_repo: Path) -> None:
    csv_path = outside_repo / "handbook.csv"
    csv_path.write_text(_synthetic_csv(), encoding="utf-8", newline="\n")
    direct = ROOT / "libraries" / _REFUSED_NAME
    disguised = ROOT / "tools" / ".." / "libraries" / _REFUSED_NAME
    mil_bytes = LIBRARY_PATH.read_bytes()
    try:
        for candidate in (direct, disguised):
            if direct.exists():
                direct.unlink()
            result = _run(
                HANDBOOK_PATH,
                [
                    "--profile",
                    "mmpds-03",
                    "--write",
                    "--csv",
                    str(csv_path),
                    "--library",
                    str(candidate),
                ],
            )
            assert result.returncode == 2
            assert result.stdout == ""
            assert result.stderr.strip() == _INSIDE_REPOSITORY_RULE
            assert _REFUSED_NAME not in result.stdout
            assert _REFUSED_NAME not in result.stderr
            assert not direct.exists()
    finally:
        if direct.exists():
            direct.unlink()
    assert LIBRARY_PATH.read_bytes() == mil_bytes


def test_licensed_profile_refuses_a_csv_inside_the_repository(outside_repo: Path) -> None:
    library_path = outside_repo / "mmpds-03-rt.json"
    csv_bytes = CSV_PATH.read_bytes()
    mil_bytes = LIBRARY_PATH.read_bytes()
    result = _run(
        HANDBOOK_PATH,
        [
            "--profile",
            "mmpds-03",
            "--write",
            "--csv",
            str(CSV_PATH),
            "--library",
            str(library_path),
        ],
    )
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.strip() == _INSIDE_REPOSITORY_RULE
    assert CSV_PATH.name not in result.stderr
    assert library_path.name not in result.stderr
    assert not library_path.exists()
    assert CSV_PATH.read_bytes() == csv_bytes
    assert LIBRARY_PATH.read_bytes() == mil_bytes


def test_licensed_profile_requires_csv_and_library(outside_repo: Path) -> None:
    csv_path = outside_repo / "handbook.csv"
    library_path = outside_repo / "mmpds-03-rt.json"
    csv_path.write_text(_synthetic_csv(), encoding="utf-8", newline="\n")
    cases = (
        ["--profile", "mmpds-03", "--check"],
        ["--profile", "mmpds-03", "--check", "--csv", str(csv_path)],
        ["--profile", "mmpds-03", "--write", "--library", str(library_path)],
    )
    for args in cases:
        result = _run(HANDBOOK_PATH, args)
        assert result.returncode == 2
        assert "error:" in result.stderr
        assert not library_path.exists()


def test_header_mismatch_and_duplicate_value_id_name_the_row() -> None:
    broken_header = _header().replace("value_id", "id", 1)
    broken = broken_header + "\n" + "\n".join(_SYNTHETIC_ROWS) + "\n"
    with pytest.raises(HANDBOOK.HandbookLibraryError) as header_caught:
        HANDBOOK.build_handbook_allowables(broken, HANDBOOK.MMPDS_03_PROFILE)
    assert header_caught.value.value_id == ""

    lines = _synthetic_csv().splitlines()
    duplicated = "\n".join((*lines, lines[1])) + "\n"
    with pytest.raises(HANDBOOK.HandbookLibraryError) as duplicate_caught:
        HANDBOOK.build_handbook_allowables(duplicated, HANDBOOK.MMPDS_03_PROFILE)
    assert duplicate_caught.value.value_id == "SYN-A-Ftu"
    assert "SYN-A-Ftu" in str(duplicate_caught.value)
    with pytest.raises(WRAPPER.MilHdbk5jLibraryError) as wrapped:
        WRAPPER.build_mil_hdbk_5j_allowables(duplicated)
    assert wrapped.value.value_id == "SYN-A-Ftu"


def test_licensed_library_embeds_beside_mil_without_changing_either_snapshot() -> None:
    mil_text = LIBRARY_PATH.read_text(encoding="utf-8")
    mil_bytes = LIBRARY_PATH.read_bytes()
    licensed_text = HANDBOOK.library_text_from_csv(
        _synthetic_csv(),
        HANDBOOK.MMPDS_03_PROFILE,
    )
    mil_snapshot = loads_allowable_library(mil_text, snapshot_id="mil-hdbk-5j-snapshot")
    licensed_snapshot = loads_allowable_library(
        licensed_text,
        snapshot_id="mmpds-03-snapshot",
    )
    document = embed_allowable_snapshot(make_minimal_document(), mil_snapshot)
    document = embed_allowable_snapshot(document, licensed_snapshot)
    assert document.input_revision == 2
    assert document.embedded_library_snapshots[0] is mil_snapshot
    assert document.embedded_library_snapshots[1] is licensed_snapshot
    assert document.embedded_library_snapshots[0].library_id == "mil-hdbk-5j-rt"
    assert document.embedded_library_snapshots[1].library_id == "mmpds-03-rt"
    assert len(licensed_snapshot.allowables) == 5
    reloaded_mil = loads_allowable_library(mil_text, snapshot_id="mil-hdbk-5j-snapshot")
    reloaded_licensed = loads_allowable_library(
        licensed_text,
        snapshot_id="mmpds-03-snapshot",
    )
    assert reloaded_mil == mil_snapshot
    assert reloaded_licensed == licensed_snapshot
    assert LIBRARY_PATH.read_bytes() == mil_bytes


def test_same_material_in_both_libraries_stays_ambiguous() -> None:
    mil_text = LIBRARY_PATH.read_text(encoding="utf-8")
    overlap_text = HANDBOOK.library_text_from_csv(
        _overlap_csv(),
        HANDBOOK.MMPDS_03_PROFILE,
    )
    mil_snapshot = loads_allowable_library(mil_text, snapshot_id="mil-hdbk-5j-snapshot")
    overlap_snapshot = loads_allowable_library(
        overlap_text,
        snapshot_id="mmpds-03-overlap-snapshot",
    )
    assert overlap_snapshot.allowables[0].value.value == 11.5
    public_ftu = next(
        claim
        for claim in mil_snapshot.allowables
        if claim.allowable_id == "2024-T3-0p010-0p128-A-Ftu-L-sheet-L"
    )
    assert public_ftu.value.value == 64.0
    assessment = _sheet_assessment()
    request = AllowableMatchRequest(
        AllowableSubjectKind.MEMBER_LAYER,
        "L1",
        AllowableProperty.FTU,
    )
    settings = AssessmentSettings(
        AllowableBasisMode.STATISTICAL_BASIS,
        StatisticalBasis.A_BASIS,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
    )
    mil_only = embed_allowable_snapshot(_document(assessment), mil_snapshot)
    matched = match_allowable(
        request,
        assessment,
        settings,
        mil_only.embedded_library_snapshots,
    )
    assert matched.status is AllowableMatchStatus.MATCHED
    assert matched.matched[0].allowable_id == "2024-T3-0p010-0p128-A-Ftu-L-sheet-L"
    both = embed_allowable_snapshot(mil_only, overlap_snapshot)
    ambiguous = match_allowable(
        request,
        assessment,
        settings,
        both.embedded_library_snapshots,
    )
    assert ambiguous.status is AllowableMatchStatus.AMBIGUOUS
    assert {item.snapshot_id for item in ambiguous.matched} == {
        "mil-hdbk-5j-snapshot",
        "mmpds-03-overlap-snapshot",
    }
    assert {item.allowable_id for item in ambiguous.matched} == {
        "2024-T3-0p010-0p128-A-Ftu-L-sheet-L",
        "SYN-OVERLAP-A-Ftu-sheet-L",
    }
    assert both.embedded_library_snapshots[0] is mil_snapshot
    assert both.embedded_library_snapshots[1] is overlap_snapshot
    assert public_ftu.value.value == 64.0
    assert overlap_snapshot.allowables[0].value.value == 11.5
