"""Qt-free editor session: default document, atomic edits, freshness, and I/O."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from conftest import make_r1_a01_document
from jointbution.core import R0_METHOD_ID, R0_METHOD_REVISION
from jointbution.gui.presenter import (
    BLANK_ID,
    DUPLICATE_ID,
    EMPTY_FASTENER_GROUP,
    NON_FINITE_VALUE,
    NON_POSITIVE_WEIGHT,
    STALE_GUI_RESULT,
    EditorSession,
    FastenerRow,
    ForceRow,
    GuiError,
    MomentRow,
    StaleGuiResultError,
    make_default_si_r0_document,
    solve_gui_job,
)
from jointbution.io import dumps_nytx, load_nytx
from jointbution.io.errors import InvalidTargetError, NytxJsonError
from jointbution.orchestration import (
    bind_r0_result,
    freeze_r0_request,
    freeze_request,
    solve_r0_request,
)

SYNTHETIC = Path(__file__).resolve().parent / "fixtures" / "synthetic"


def _fastener_rows(session: EditorSession) -> tuple[FastenerRow, ...]:
    return tuple(
        FastenerRow(
            fastener_id=item.fastener_id,
            x_mm=item.x.convert_to("mm").value,
            y_mm=item.y.convert_to("mm").value,
            weight=item.relative_weight.convert_to("dimensionless").value,
            scalar_stiffness_n_per_mm=(
                None
                if item.scalar_stiffness is None
                else item.scalar_stiffness.convert_to("N/mm").value
            ),
        )
        for item in session.document.analysis_input.fasteners
    )


def test_default_document_has_exact_identity_and_freezes_and_solves() -> None:
    session = EditorSession()
    document = session.document
    assert document is make_default_si_r0_document() or document == make_default_si_r0_document()
    assert document.project.project_id == "untitled-joint"
    assert document.project.name == "Untitled joint"
    assert document.input_revision == 0
    assert document.analysis_settings.method_id == R0_METHOD_ID
    assert document.analysis_settings.method_revision == R0_METHOD_REVISION
    fasteners = document.analysis_input.fasteners
    assert [item.fastener_id for item in fasteners] == ["F001", "F002", "F003", "F004"]
    coords = [(item.x.value, item.y.value) for item in fasteners]
    assert coords == [(25.0, 25.0), (-25.0, 25.0), (-25.0, -25.0), (25.0, -25.0)]
    for item in fasteners:
        assert item.relative_weight.value == 1.0
        assert item.x.unit == "mm"
        assert item.y.unit == "mm"
    force = document.analysis_input.forces[0]
    assert force.load_id == "L001"
    assert (force.fx.value, force.fy.value, force.x.value, force.y.value) == (0.0, 0.0, 0.0, 0.0)
    moment = document.analysis_input.free_moments[0]
    assert moment.load_id == "M001"
    assert moment.mz.value == 0.0
    request = freeze_r0_request(document)
    run = solve_r0_request(request)
    bundle = bind_r0_result(request, run)
    assert [item.fastener_id for item in bundle.run.result.fasteners] == [
        "F001",
        "F002",
        "F003",
        "F004",
    ]
    assert session.dirty is False
    assert session.path is None
    assert session.result is None
    assert session.run_id == 0


def test_edits_increment_revision_once_and_hash_tracks_physics() -> None:
    session = EditorSession()
    job = session.prepare_run()
    session.accept_run(job, solve_gui_job(job))
    assert session.result is not None
    physical_hash = freeze_r0_request(session.document).input_hash

    session.set_project_name("Renamed joint")
    assert session.document.input_revision == 1
    assert session.dirty is True
    assert session.result is None
    assert freeze_r0_request(session.document).input_hash == physical_hash

    rows = list(_fastener_rows(session))
    rows[0] = FastenerRow(
        rows[0].fastener_id,
        40.0,
        rows[0].y_mm,
        rows[0].weight,
        rows[0].scalar_stiffness_n_per_mm,
    )
    session.replace_fasteners(tuple(rows))
    assert session.document.input_revision == 2
    assert session.dirty is True
    assert session.result is None
    moved_hash = freeze_r0_request(session.document).input_hash
    assert moved_hash != physical_hash

    session.set_project_id("named-joint")
    assert session.document.input_revision == 3
    assert freeze_r0_request(session.document).input_hash == moved_hash
    session.set_project_id("named-joint-2")
    assert session.document.input_revision == 4
    assert freeze_r0_request(session.document).input_hash == moved_hash


def test_invalid_table_replacement_is_atomic() -> None:
    session = EditorSession()
    session.set_project_name("Keep prior")
    prior = session.document
    prior_hash = freeze_r0_request(prior).input_hash
    rows = _fastener_rows(session)

    with pytest.raises(GuiError) as empty:
        session.replace_fasteners(())
    assert empty.value.code == EMPTY_FASTENER_GROUP
    assert session.document is prior

    with pytest.raises(GuiError) as blank:
        session.replace_fasteners((FastenerRow("", 0.0, 0.0, 1.0, None), *rows[1:]))
    assert blank.value.code == BLANK_ID
    assert session.document is prior

    with pytest.raises(GuiError) as duplicate:
        session.replace_fasteners(
            (
                FastenerRow("F001", 1.0, 1.0, 1.0, None),
                FastenerRow("F001", 2.0, 2.0, 1.0, None),
                *rows[2:],
            )
        )
    assert duplicate.value.code == DUPLICATE_ID
    assert session.document is prior

    with pytest.raises(GuiError) as weight:
        session.replace_fasteners((FastenerRow("F001", 1.0, 1.0, 0.0, None), *rows[1:]))
    assert weight.value.code == NON_POSITIVE_WEIGHT
    assert session.document is prior

    with pytest.raises(GuiError) as non_finite:
        session.replace_fasteners((FastenerRow("F001", float("nan"), 1.0, 1.0, None), *rows[1:]))
    assert non_finite.value.code == NON_FINITE_VALUE
    assert session.document is prior
    assert session.document.project.name == "Keep prior"
    assert freeze_r0_request(session.document).input_hash == prior_hash


def test_save_open_round_trip_preserves_document(tmp_path: Path) -> None:
    session = EditorSession()
    session.set_project_name("Persisted joint")
    session.set_project_id("persisted-joint")
    rows = list(_fastener_rows(session))
    rows[1] = FastenerRow(
        rows[1].fastener_id,
        -40.0,
        12.5,
        2.0,
        rows[1].scalar_stiffness_n_per_mm,
    )
    session.replace_fasteners(tuple(rows))
    path = tmp_path / "persisted.nytx"
    snapshot = dumps_nytx(session.document)
    session.save_path(path)
    assert session.dirty is False
    assert session.path == path
    assert path.read_text(encoding="utf-8") == snapshot

    loaded = EditorSession()
    loaded.open_path(path)
    assert loaded.document == session.document
    assert loaded.dirty is False
    assert loaded.path == path
    assert loaded.result is None
    assert dumps_nytx(loaded.document) == snapshot


def test_failed_open_and_save_leave_session_unchanged(tmp_path: Path) -> None:
    session = EditorSession()
    session.set_project_name("Unchanged")
    prior = session.document
    with pytest.raises(NytxJsonError):
        session.open_path(SYNTHETIC / "invalid_json.nytx")
    assert session.document is prior
    assert session.path is None
    assert session.dirty is True

    with pytest.raises(InvalidTargetError) as exc_info:
        session.save_path(tmp_path / "blocked.nyt")
    assert exc_info.value.code == "NYT_OVERWRITE_REFUSED"
    assert session.document is prior
    assert session.path is None
    assert session.dirty is True


def test_open_does_not_rewrite_source(tmp_path: Path) -> None:
    source = tmp_path / "source.nytx"
    session = EditorSession()
    session.set_project_name("Source joint")
    session.save_path(source)
    original = source.read_bytes()
    opened = EditorSession()
    opened.open_path(source)
    assert source.read_bytes() == original
    assert load_nytx(source) == opened.document


def test_matching_job_is_accepted_and_identity_mismatches_are_stale() -> None:
    session = EditorSession()
    job = session.prepare_run()
    run = solve_gui_job(job)
    bundle = session.accept_run(job, run)
    assert session.result is bundle
    assert session.result is not None
    assert session.result.run.input_hash == job.input_hash
    current_result = session.result
    mutations = {
        "project_id": "other-project",
        "input_revision": job.input_revision + 1,
        "input_hash": "0" * 64,
        "method_id": "other-method",
        "method_revision": "9.9",
        "run_id": job.run_id + 7,
    }
    for field, value in mutations.items():
        stale_job = replace(job, **{field: value})
        with pytest.raises(StaleGuiResultError) as exc_info:
            session.accept_run(stale_job, run)
        assert exc_info.value.code == STALE_GUI_RESULT
        assert session.result is current_result


def test_session_change_rejects_prepared_job_as_stale() -> None:
    session = EditorSession()
    job = session.prepare_run()
    run = solve_gui_job(job)

    session.set_project_id("moved-id")
    with pytest.raises(StaleGuiResultError):
        session.accept_run(job, run)
    assert session.result is None

    session = EditorSession()
    job = session.prepare_run()
    run = solve_gui_job(job)
    rows = list(_fastener_rows(session))
    rows[0] = FastenerRow(
        rows[0].fastener_id,
        30.0,
        rows[0].y_mm,
        rows[0].weight,
        rows[0].scalar_stiffness_n_per_mm,
    )
    session.replace_fasteners(tuple(rows))
    with pytest.raises(StaleGuiResultError):
        session.accept_run(job, run)
    assert session.result is None


def test_older_run_cannot_overwrite_newer_accepted_result() -> None:
    session = EditorSession()
    job1 = session.prepare_run()
    run1 = solve_gui_job(job1)
    session.accept_run(job1, run1)
    job2 = session.prepare_run()
    run2 = solve_gui_job(job2)
    newer = session.accept_run(job2, run2)
    with pytest.raises(StaleGuiResultError) as exc_info:
        session.accept_run(job1, run1)
    assert exc_info.value.code == STALE_GUI_RESULT
    assert session.result is newer


def test_fastener_rebuild_preserves_hidden_scalar_stiffness() -> None:
    session = EditorSession(make_r1_a01_document())
    original = session.document.analysis_input.fasteners[0].scalar_stiffness
    assert original is not None
    rows = list(_fastener_rows(session))
    rows[0] = FastenerRow(
        rows[0].fastener_id,
        12.0,
        rows[0].y_mm,
        rows[0].weight,
        rows[0].scalar_stiffness_n_per_mm,
    )
    session.replace_fasteners(tuple(rows))
    preserved = session.document.analysis_input.fasteners[0].scalar_stiffness
    assert preserved is original
    added_id = "F099"
    session.replace_fasteners(
        (
            *_fastener_rows(session),
            FastenerRow(added_id, 0.0, 0.0, 1.0, 750.0),
        )
    )
    by_id = {item.fastener_id: item for item in session.document.analysis_input.fasteners}
    assert by_id["F1"].scalar_stiffness is original
    added = by_id[added_id].scalar_stiffness
    assert added is not None
    assert added.value == 750.0
    assert added.unit == "N/mm"


def test_open_r1_document_validates_and_saves_stiffness(tmp_path: Path) -> None:
    source = tmp_path / "r1.nytx"
    document = make_r1_a01_document()
    snapshot = dumps_nytx(document)
    source.write_text(snapshot, encoding="utf-8")
    session = EditorSession()
    session.open_path(source)
    assert session.document.analysis_settings.method_id == "r1_scalar_stiffness"
    fasteners = session.document.analysis_input.fasteners
    assert all(item.scalar_stiffness is not None for item in fasteners)
    saved = tmp_path / "r1-saved.nytx"
    session.save_path(saved)
    assert saved.read_text(encoding="utf-8") == snapshot
    job = session.prepare_run()
    run = solve_gui_job(job)
    bundle = session.accept_run(job, run)
    assert len(bundle.run.result.fasteners) == 4
    assert freeze_request(session.document).input_hash == job.input_hash


def test_load_edit_save_preserves_schema3_assessment_quantities(tmp_path: Path) -> None:
    from conftest import make_minimal_document
    from test_assessment_topology import (
        make_synthetic_snapshot,
        make_two_layer_assessment,
    )

    source_document = replace(
        make_minimal_document(),
        assessment_input=make_two_layer_assessment(),
        embedded_library_snapshots=(make_synthetic_snapshot(),),
    )
    path = tmp_path / "assessed.nytx"
    path.write_text(dumps_nytx(source_document), encoding="utf-8")
    session = EditorSession()
    session.open_path(path)
    loaded = session.document
    assert loaded.assessment_input is not None
    assessment = loaded.assessment_input
    thickness = assessment.stack_layers[0].thickness
    diameter = assessment.fasteners[0].diameter
    snapshots = loaded.embedded_library_snapshots
    session.set_project_name("Renamed assessed joint")
    edited = session.document
    assert edited.assessment_input is assessment
    assert edited.assessment_input.stack_layers[0].thickness is thickness
    assert edited.assessment_input.fasteners[0].diameter is diameter
    assert edited.embedded_library_snapshots is snapshots
    saved = tmp_path / "assessed-saved.nytx"
    session.save_path(saved)
    restored = load_nytx(saved)
    assert restored.assessment_input == source_document.assessment_input
    assert restored.embedded_library_snapshots == source_document.embedded_library_snapshots
    assert restored.project.name == "Renamed assessed joint"
    assert restored.assessment_input is not None
    assert restored.assessment_input.stack_layers[0].thickness == thickness
    assert restored.assessment_input.fasteners[0].diameter == diameter


def test_force_and_moment_duplicate_ids_are_rejected() -> None:
    session = EditorSession()
    prior = session.document
    with pytest.raises(GuiError) as exc_info:
        session.replace_forces((ForceRow("M001", 1.0, 0.0, 0.0, 0.0),))
    assert exc_info.value.code == DUPLICATE_ID
    assert session.document is prior
    with pytest.raises(GuiError) as exc_info:
        session.replace_moments((MomentRow("L001", 1.0),))
    assert exc_info.value.code == DUPLICATE_ID
    assert session.document is prior
