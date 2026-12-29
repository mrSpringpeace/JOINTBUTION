"""Qt-free allowable policy, snapshot import and match overview."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest

from jointbution.core import (
    AllowableBasisMode,
    AllowableMatchRequest,
    AllowableProperty,
    AllowableRejectionReason,
    AllowableSubjectKind,
    AssessmentCheckSet,
    AssessmentSettings,
    StatisticalBasis,
    match_allowable,
)
from jointbution.gui.presenter import (
    AllowableMatchRow,
    EditorSession,
    GuiError,
    allowable_overview,
    allowable_status_summary,
    next_snapshot_id,
    solve_gui_job,
)
from jointbution.io import dumps_allowable_library
from jointbution.orchestration import freeze_r0_request
from test_allowable_matching import (
    _fastener_fsu,
    _member_fbru,
    _quantity,
    _snapshot,
    _system_claim,
    _two_layer,
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_library(
    path: Path,
    library_id: str,
    library_revision: str,
    allowables: tuple[object, ...],
) -> None:
    path.write_text(
        dumps_allowable_library(library_id, library_revision, allowables),  # type: ignore[arg-type]
        encoding="utf-8",
        newline="\n",
    )


def _accept_result(session: EditorSession) -> object:
    job = session.prepare_run()
    return session.accept_run(job, solve_gui_job(job))


def _reason_union(match: object) -> tuple[AllowableRejectionReason, ...]:
    rejections = match.rejections  # type: ignore[attr-defined]
    found = {reason for rejection in rejections for reason in rejection.reasons}
    return tuple(reason for reason in AllowableRejectionReason if reason in found)


def _direct_row(
    document: object,
    subject_kind: AllowableSubjectKind,
    subject_id: str,
    property_name: AllowableProperty,
) -> AllowableMatchRow:
    assessment = document.assessment_input  # type: ignore[attr-defined]
    settings = document.assessment_settings  # type: ignore[attr-defined]
    snapshots = document.embedded_library_snapshots  # type: ignore[attr-defined]
    match = match_allowable(
        AllowableMatchRequest(subject_kind, subject_id, property_name),
        assessment,
        settings,
        snapshots,
    )
    return AllowableMatchRow(
        subject_kind=subject_kind,
        subject_id=subject_id,
        property=property_name,
        status=match.status,
        matched_ids=tuple(item.allowable_id for item in match.matched),
        reasons=_reason_union(match),
    )


def test_set_assessment_settings_switches_once_and_rejects_illegal_basis() -> None:
    session = EditorSession()
    assert session.document.assessment_settings == AssessmentSettings(
        AllowableBasisMode.SINGLE_VALUE,
        None,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
    )
    assert session.document.input_revision == 0
    assert session.dirty is False
    bundle = _accept_result(session)
    original = session.document

    with pytest.raises(GuiError) as missing:
        session.set_assessment_settings(AllowableBasisMode.STATISTICAL_BASIS, None)
    assert missing.value.code == "MISSING_REQUIRED_STATISTICAL_BASIS"
    assert session.document is original
    assert session.document.input_revision == 0
    assert session.dirty is False
    assert session.result is bundle
    assert session.document.assessment_settings.allowable_basis_mode is (
        AllowableBasisMode.SINGLE_VALUE
    )

    with pytest.raises(GuiError) as unexpected:
        session.set_assessment_settings(
            AllowableBasisMode.SINGLE_VALUE,
            StatisticalBasis.B_BASIS,
        )
    assert unexpected.value.code == "UNEXPECTED_REQUIRED_STATISTICAL_BASIS"
    assert session.document is original
    assert session.document.input_revision == 0
    assert session.dirty is False
    assert session.result is bundle

    session.set_assessment_settings(
        AllowableBasisMode.STATISTICAL_BASIS,
        StatisticalBasis.B_BASIS,
    )
    assert session.document.input_revision == 1
    assert session.dirty is True
    assert session.result is None
    assert session.document.assessment_settings == AssessmentSettings(
        AllowableBasisMode.STATISTICAL_BASIS,
        StatisticalBasis.B_BASIS,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
    )
    changed = session.document
    session.set_assessment_settings(
        AllowableBasisMode.STATISTICAL_BASIS,
        StatisticalBasis.B_BASIS,
    )
    assert session.document is changed
    assert session.document.input_revision == 1
    assert session.dirty is True


def test_embed_allowable_library_commits_one_revision_and_keeps_library_bytes(
    tmp_path: Path,
) -> None:
    session = EditorSession()
    bundle = _accept_result(session)
    library = tmp_path / "synthetic-fbru.json"
    _write_library(
        library,
        "synthetic-lib-fbru",
        "r1",
        (_member_fbru("fbru-1"),),
    )
    digest = _sha256(library)
    assert next_snapshot_id(session.document) == "SNAP001"
    assert allowable_status_summary(session.document) == (
        0,
        0,
        AllowableBasisMode.SINGLE_VALUE,
    )

    session.embed_allowable_library(library, next_snapshot_id(session.document))

    assert session.document.input_revision == 1
    assert session.dirty is True
    assert session.result is None
    assert session.result is not bundle
    assert _sha256(library) == digest
    snapshot = session.document.embedded_library_snapshots[0]
    assert snapshot.snapshot_id == "SNAP001"
    assert snapshot.library_id == "synthetic-lib-fbru"
    assert len(snapshot.allowables) == 1
    assert next_snapshot_id(session.document) == "SNAP002"
    assert allowable_status_summary(session.document) == (
        1,
        1,
        AllowableBasisMode.SINGLE_VALUE,
    )


def test_embed_rejects_hash_mismatch_duplicate_library_and_bad_suffix(
    tmp_path: Path,
) -> None:
    session = EditorSession()
    bundle = _accept_result(session)
    original = session.document
    mismatched = tmp_path / "mismatched.json"
    _write_library(mismatched, "synthetic-lib-mismatch", "r1", (_member_fbru("fbru-1"),))
    payload = json.loads(mismatched.read_text(encoding="utf-8"))
    payload["content_sha256"] = (
        "1" if str(payload["content_sha256"])[0] == "0" else "0"
    ) + str(payload["content_sha256"])[1:]
    mismatched.write_text(
        json.dumps(payload, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    mismatch_digest = _sha256(mismatched)
    with pytest.raises(GuiError) as mismatch:
        session.embed_allowable_library(mismatched, "SNAP001")
    assert mismatch.value.code == "LIBRARY_HASH_MISMATCH"
    assert session.document is original
    assert session.document.input_revision == 0
    assert session.dirty is False
    assert session.result is bundle
    assert _sha256(mismatched) == mismatch_digest

    suffix = tmp_path / "library.txt"
    _write_library(suffix, "synthetic-lib-suffix", "r1", (_member_fbru("fbru-txt"),))
    suffix_digest = _sha256(suffix)
    with pytest.raises(GuiError) as bad_suffix:
        session.embed_allowable_library(suffix, "SNAP001")
    assert bad_suffix.value.code == "INVALID_LIBRARY_SUFFIX"
    assert session.document is original
    assert session.dirty is False
    assert session.result is bundle
    assert _sha256(suffix) == suffix_digest

    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    _write_library(first, "synthetic-lib-shared", "r1", (_member_fbru("fbru-a"),))
    _write_library(
        second,
        "synthetic-lib-shared",
        "r2",
        (_member_fbru("fbru-b"),),
    )
    session.embed_allowable_library(first, "SNAP001")
    embedded = session.document
    second_digest = _sha256(second)
    with pytest.raises(GuiError) as duplicate:
        session.embed_allowable_library(second, "SNAP002")
    assert duplicate.value.code == "DUPLICATE_LIBRARY_ID"
    assert session.document is embedded
    assert session.document.input_revision == 1
    assert len(session.document.embedded_library_snapshots) == 1
    assert _sha256(second) == second_digest


def test_remove_embedded_snapshot_and_unknown_id(tmp_path: Path) -> None:
    session = EditorSession()
    library = tmp_path / "synthetic-remove.json"
    _write_library(library, "synthetic-lib-remove", "r1", (_member_fbru("fbru-1"),))
    session.embed_allowable_library(library, "SNAP001")
    bundle = _accept_result(session)
    kept = session.document
    with pytest.raises(GuiError) as unknown:
        session.remove_embedded_snapshot("SNAP999")
    assert unknown.value.code == "UNKNOWN_SNAPSHOT_ID"
    assert session.document is kept
    assert session.document.input_revision == 1
    assert session.dirty is True
    assert session.result is bundle
    assert session.document.embedded_library_snapshots[0].snapshot_id == "SNAP001"

    session.remove_embedded_snapshot("SNAP001")
    assert session.document.input_revision == 2
    assert session.document.embedded_library_snapshots == ()
    assert session.dirty is True
    assert session.result is None


def test_overview_rows_follow_embedded_properties_and_direct_matches() -> None:
    fsu_then_fbru = _snapshot(
        "SNAP001",
        (
            _member_fbru("fbru-1"),
            _system_claim("sys-1"),
            _fastener_fsu("fsu-1"),
        ),
        library_id="synthetic-lib-rows",
        library_revision="r1",
    )
    material_only = _snapshot(
        "SNAP001",
        (_member_fbru("fbru-1"), _fastener_fsu("fsu-1")),
        library_id="synthetic-lib-rows",
        library_revision="r1",
    )
    base = EditorSession().document
    material = replace(
        base,
        assessment_input=_two_layer(),
        embedded_library_snapshots=(material_only,),
    )
    material_rows = allowable_overview(material).matches
    assert [
        (row.property, row.subject_kind, row.subject_id) for row in material_rows
    ] == [
        (AllowableProperty.FSU, AllowableSubjectKind.MEMBER_LAYER, "L1"),
        (AllowableProperty.FSU, AllowableSubjectKind.MEMBER_LAYER, "L2"),
        (AllowableProperty.FSU, AllowableSubjectKind.FASTENER, "B1"),
        (AllowableProperty.FBRU, AllowableSubjectKind.MEMBER_LAYER, "L1"),
        (AllowableProperty.FBRU, AllowableSubjectKind.MEMBER_LAYER, "L2"),
        (AllowableProperty.FBRU, AllowableSubjectKind.FASTENER, "B1"),
    ]
    for row in material_rows:
        assert row == _direct_row(material, row.subject_kind, row.subject_id, row.property)

    with_system = replace(
        base,
        assessment_input=_two_layer(),
        embedded_library_snapshots=(fsu_then_fbru,),
    )
    system_rows = allowable_overview(with_system).matches
    assert [
        (row.property, row.subject_kind, row.subject_id) for row in system_rows
    ] == [
        (AllowableProperty.FSU, AllowableSubjectKind.MEMBER_LAYER, "L1"),
        (AllowableProperty.FSU, AllowableSubjectKind.MEMBER_LAYER, "L2"),
        (AllowableProperty.FSU, AllowableSubjectKind.FASTENER, "B1"),
        (AllowableProperty.FBRU, AllowableSubjectKind.MEMBER_LAYER, "L1"),
        (AllowableProperty.FBRU, AllowableSubjectKind.MEMBER_LAYER, "L2"),
        (AllowableProperty.FBRU, AllowableSubjectKind.FASTENER, "B1"),
        (AllowableProperty.SYSTEM_CAPACITY, AllowableSubjectKind.FASTENER, "B1"),
    ]
    assert not any(
        row.property is AllowableProperty.SYSTEM_CAPACITY
        and row.subject_kind is AllowableSubjectKind.MEMBER_LAYER
        for row in system_rows
    )
    for row in system_rows:
        assert row == _direct_row(with_system, row.subject_kind, row.subject_id, row.property)

    no_topology = replace(base, embedded_library_snapshots=(material_only,))
    assert allowable_overview(no_topology).matches == ()
    assert allowable_overview(no_topology).snapshots[0].snapshot_id == "SNAP001"
    no_snapshots = replace(base, assessment_input=_two_layer())
    assert allowable_overview(no_snapshots).matches == ()
    assert allowable_overview(no_snapshots).snapshots == ()


def test_statistical_basis_through_presenter_selects_b_claim(tmp_path: Path) -> None:
    session = EditorSession()
    session._document = replace(session.document, assessment_input=_two_layer())
    library = tmp_path / "synthetic-ab.json"
    _write_library(
        library,
        "synthetic-lib-ab",
        "r1",
        (
            _member_fbru(
                "fbru-a",
                value=_quantity(80.0, "ksi"),
                statistical=StatisticalBasis.A_BASIS,
            ),
            _member_fbru(
                "fbru-b",
                value=_quantity(85.0, "ksi"),
                statistical=StatisticalBasis.B_BASIS,
            ),
        ),
    )
    session.embed_allowable_library(library, "SNAP001")
    ambiguous = allowable_overview(session.document)
    layer = next(
        row
        for row in ambiguous.matches
        if row.subject_kind is AllowableSubjectKind.MEMBER_LAYER
        and row.subject_id == "L1"
        and row.property is AllowableProperty.FBRU
    )
    assert layer.status is layer.status.AMBIGUOUS
    assert layer.matched_ids == ("fbru-a", "fbru-b")

    session.set_assessment_settings(
        AllowableBasisMode.STATISTICAL_BASIS,
        StatisticalBasis.B_BASIS,
    )
    selected = allowable_overview(session.document)
    layer = next(
        row
        for row in selected.matches
        if row.subject_kind is AllowableSubjectKind.MEMBER_LAYER
        and row.subject_id == "L1"
        and row.property is AllowableProperty.FBRU
    )
    assert layer.status is layer.status.MATCHED
    assert layer.matched_ids == ("fbru-b",)
    assert AllowableRejectionReason.STATISTICAL_BASIS_MISMATCH in layer.reasons


def test_save_open_keeps_settings_and_snapshots_and_r0_hash(tmp_path: Path) -> None:
    session = EditorSession()
    baseline = freeze_r0_request(session.document).input_hash
    session.set_assessment_settings(
        AllowableBasisMode.STATISTICAL_BASIS,
        StatisticalBasis.B_BASIS,
    )
    assert freeze_r0_request(session.document).input_hash == baseline
    library = tmp_path / "synthetic-round.json"
    _write_library(library, "synthetic-lib-round", "r1", (_member_fbru("fbru-1"),))
    session.embed_allowable_library(library, "SNAP001")
    assert freeze_r0_request(session.document).input_hash == baseline
    target = tmp_path / "round-trip.nytx"
    session.save_path(target)
    opened = EditorSession()
    opened.open_path(target)
    assert opened.document.assessment_settings == session.document.assessment_settings
    assert opened.document.embedded_library_snapshots == session.document.embedded_library_snapshots
    assert opened.document.assessment_settings == AssessmentSettings(
        AllowableBasisMode.STATISTICAL_BASIS,
        StatisticalBasis.B_BASIS,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
    )
    assert opened.document.embedded_library_snapshots[0].snapshot_id == "SNAP001"
    session.remove_embedded_snapshot("SNAP001")
    assert session.document.embedded_library_snapshots == ()
    assert freeze_r0_request(session.document).input_hash == baseline
