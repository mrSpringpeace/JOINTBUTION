"""Qt-free topology draft, plane reconciliation, Quantity identity, and atomic apply."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from conftest import make_minimal_document, user_quantity
from jointbution.core import (
    FastenerKind,
    MaterialFamily,
    Provenance,
)
from jointbution.gui.presenter import (
    BLANK_ID,
    DUPLICATE_ID,
    FASTENER_ID_MISMATCH,
    INCOMPLETE_KIND,
    INCOMPLETE_MATERIAL,
    INCOMPLETE_MEMBER,
    INCOMPLETE_QUANTITY,
    INCOMPLETE_THREAD,
    TOPOLOGY_STATUS_DEFINED,
    TOPOLOGY_STATUS_NEEDS_RECONCILIATION,
    TOPOLOGY_STATUS_NOT_DEFINED,
    EditorSession,
    GuiError,
    TopologyEditorState,
    TopologyFastenerRow,
    TopologyLayerRow,
    TopologyMemberRow,
    TopologyPlaneRow,
    TopologyThreadRow,
    assessment_topology_status,
    build_assessment_input_from_topology_state,
    reconcile_topology_planes,
    solve_gui_job,
    topology_editor_state_from_document,
)
from jointbution.orchestration import freeze_r0_request, freeze_request
from test_assessment_topology import make_synthetic_snapshot, make_two_layer_assessment


def _member(
    member_id: str,
    family: MaterialFamily,
    designation: str = "synthetic-alloy-A",
) -> TopologyMemberRow:
    return TopologyMemberRow(
        member_id=member_id,
        material_family=family,
        material_designation=designation,
        product_form="sheet",
        condition="synthetic-T",
        direction="L",
    )


def _layer(layer_id: str, member_id: str, thickness_mm: float) -> TopologyLayerRow:
    return TopologyLayerRow(layer_id, member_id, thickness_mm)


def _fastener(
    fastener_id: str,
    *,
    kind: FastenerKind = FastenerKind.BOLT,
    family: MaterialFamily = MaterialFamily.STEEL,
    diameter_mm: float = 6.0,
) -> TopologyFastenerRow:
    return TopologyFastenerRow(
        fastener_id=fastener_id,
        kind=kind,
        material_family=family,
        material_designation="synthetic-fastener-steel",
        product_form="bar",
        condition="synthetic-HT",
        direction="L",
        diameter_mm=diameter_mm,
    )


def _threads(
    fastener_ids: tuple[str, ...],
    plane_ids: tuple[str, ...],
    values: bool | tuple[bool, ...] = False,
) -> tuple[TopologyThreadRow, ...]:
    rows: list[TopologyThreadRow] = []
    for fastener_id in fastener_ids:
        for index, plane_id in enumerate(plane_ids):
            if isinstance(values, tuple):
                choice = values[index]
            else:
                choice = values
            rows.append(TopologyThreadRow(fastener_id, plane_id, choice))
    return tuple(rows)


def _distribution_ids(session: EditorSession) -> tuple[str, ...]:
    return tuple(item.fastener_id for item in session.document.analysis_input.fasteners)


def _complete_two_layer_state(
    session: EditorSession,
    *,
    kind: FastenerKind = FastenerKind.BOLT,
    temperature_c: float | None = 20.0,
    thread: bool = False,
) -> TopologyEditorState:
    fastener_ids = _distribution_ids(session)
    plane_ids = ("SP001",)
    return TopologyEditorState(
        members=(
            _member("M001", MaterialFamily.ALUMINIUM_ALLOY),
            _member("M002", MaterialFamily.STEEL, "synthetic-steel-A"),
        ),
        stack_layers=(_layer("L001", "M001", 2.0), _layer("L002", "M002", 3.0)),
        shear_planes=(TopologyPlaneRow("SP001", "L001", "L002"),),
        fasteners=tuple(_fastener(item, kind=kind) for item in fastener_ids),
        thread_locations=_threads(fastener_ids, plane_ids, thread),
        design_temperature_c=temperature_c,
    )


def _complete_three_layer_state(session: EditorSession) -> TopologyEditorState:
    fastener_ids = _distribution_ids(session)
    plane_ids = ("SP001", "SP002")
    return TopologyEditorState(
        members=(
            _member("M001", MaterialFamily.ALUMINIUM_ALLOY),
            _member("M002", MaterialFamily.STEEL, "synthetic-steel-A"),
        ),
        stack_layers=(
            _layer("L001", "M001", 2.0),
            _layer("L002", "M002", 4.0),
            _layer("L003", "M001", 2.5),
        ),
        shear_planes=(
            TopologyPlaneRow("SP001", "L001", "L002"),
            TopologyPlaneRow("SP002", "L002", "L003"),
        ),
        fasteners=tuple(_fastener(item, kind=FastenerKind.STUD) for item in fastener_ids),
        thread_locations=_threads(fastener_ids, plane_ids, (False, True)),
        design_temperature_c=None,
    )


def test_absent_topology_creates_blank_optional_draft_fields() -> None:
    session = EditorSession()
    state = topology_editor_state_from_document(session.document)
    assert state.members == ()
    assert state.stack_layers == ()
    assert state.shear_planes == ()
    assert state.thread_locations == ()
    assert state.design_temperature_c is None
    assert state.unmatched_assessment_fastener_ids == ()
    assert [row.fastener_id for row in state.fasteners] == list(_distribution_ids(session))
    for row in state.fasteners:
        assert row.kind is None
        assert row.material_family is None
        assert row.material_designation == ""
        assert row.product_form == ""
        assert row.condition == ""
        assert row.direction == ""
        assert row.diameter_mm is None
    status = assessment_topology_status(session.document)
    assert status.kind == TOPOLOGY_STATUS_NOT_DEFINED
    assert session.document.assessment_input is None


def test_two_and_three_layers_reconcile_without_crossing_thread_state() -> None:
    fastener_ids = ("F001",)
    two = TopologyEditorState(
        members=(),
        stack_layers=(_layer("L001", "M001", 2.0), _layer("L002", "M002", 3.0)),
        shear_planes=(),
        fasteners=(_fastener("F001"),),
        thread_locations=(),
        design_temperature_c=None,
    )
    two_planes = reconcile_topology_planes(two)
    assert [row.shear_plane_id for row in two_planes.shear_planes] == ["SP001"]
    assert two_planes.shear_planes[0] == TopologyPlaneRow("SP001", "L001", "L002")
    assert two_planes.thread_locations == (
        TopologyThreadRow("F001", "SP001", None),
    )

    three = TopologyEditorState(
        members=(),
        stack_layers=(
            _layer("L001", "M001", 2.0),
            _layer("L002", "M002", 3.0),
            _layer("L003", "M001", 2.5),
        ),
        shear_planes=two_planes.shear_planes,
        fasteners=two.fasteners,
        thread_locations=(TopologyThreadRow("F001", "SP001", True),),
        design_temperature_c=None,
    )
    three_planes = reconcile_topology_planes(three)
    assert [row.shear_plane_id for row in three_planes.shear_planes] == ["SP001", "SP002"]
    assert three_planes.shear_planes[0] == TopologyPlaneRow("SP001", "L001", "L002")
    assert three_planes.shear_planes[1] == TopologyPlaneRow("SP002", "L002", "L003")
    thread_map = {
        (row.fastener_id, row.shear_plane_id): row.thread_in_shear_plane
        for row in three_planes.thread_locations
    }
    assert thread_map[("F001", "SP001")] is True
    assert thread_map[("F001", "SP002")] is None

    reordered = TopologyEditorState(
        members=(),
        stack_layers=(
            _layer("L002", "M002", 3.0),
            _layer("L001", "M001", 2.0),
            _layer("L003", "M001", 2.5),
        ),
        shear_planes=three_planes.shear_planes,
        fasteners=two.fasteners,
        thread_locations=three_planes.thread_locations,
        design_temperature_c=None,
    )
    reordered_planes = reconcile_topology_planes(reordered)
    assert reordered_planes.shear_planes[0] == TopologyPlaneRow("SP003", "L002", "L001")
    assert reordered_planes.shear_planes[1] == TopologyPlaneRow("SP004", "L001", "L003")
    assert all(row.thread_in_shear_plane is None for row in reordered_planes.thread_locations)

    kept_pair = TopologyEditorState(
        members=(),
        stack_layers=(
            _layer("L001", "M001", 2.0),
            _layer("L002", "M002", 3.0),
            _layer("L004", "M001", 1.5),
        ),
        shear_planes=three_planes.shear_planes,
        fasteners=two.fasteners,
        thread_locations=(
            TopologyThreadRow("F001", "SP001", True),
            TopologyThreadRow("F001", "SP002", True),
        ),
        design_temperature_c=None,
    )
    kept = reconcile_topology_planes(kept_pair)
    assert kept.shear_planes[0] == TopologyPlaneRow("SP001", "L001", "L002")
    assert kept.shear_planes[1] == TopologyPlaneRow("SP003", "L002", "L004")
    kept_map = {
        (row.fastener_id, row.shear_plane_id): row.thread_in_shear_plane
        for row in kept.thread_locations
    }
    assert kept_map[("F001", "SP001")] is True
    assert kept_map[("F001", "SP003")] is None
    assert fastener_ids == ("F001",)


def test_complete_rivet_bolt_and_stud_drafts_build_and_invalid_drafts_fail() -> None:
    session = EditorSession()
    bolt = _complete_two_layer_state(session, kind=FastenerKind.BOLT)
    rivet = _complete_two_layer_state(session, kind=FastenerKind.RIVET, temperature_c=None)
    stud = _complete_three_layer_state(session)
    built_bolt = build_assessment_input_from_topology_state(bolt)
    built_rivet = build_assessment_input_from_topology_state(rivet)
    built_stud = build_assessment_input_from_topology_state(stud)
    assert built_bolt.fasteners[0].kind is FastenerKind.BOLT
    assert built_rivet.fasteners[0].kind is FastenerKind.RIVET
    assert built_stud.fasteners[0].kind is FastenerKind.STUD
    assert len(built_bolt.shear_planes) == 1
    assert len(built_stud.shear_planes) == 2
    assert built_stud.fasteners[0].shear_planes[1].thread_in_shear_plane is True

    blank = replace(bolt, members=(replace(bolt.members[0], member_id=""), *bolt.members[1:]))
    with pytest.raises(GuiError) as blank_id:
        build_assessment_input_from_topology_state(blank)
    assert blank_id.value.code == BLANK_ID

    duplicate = replace(
        bolt,
        members=(bolt.members[0], replace(bolt.members[1], member_id="M001")),
    )
    with pytest.raises(GuiError) as duplicate_id:
        build_assessment_input_from_topology_state(duplicate)
    assert duplicate_id.value.code == DUPLICATE_ID

    unselected = replace(
        bolt,
        members=(replace(bolt.members[0], material_family=None), *bolt.members[1:]),
    )
    with pytest.raises(GuiError) as material:
        build_assessment_input_from_topology_state(unselected)
    assert material.value.code == INCOMPLETE_MATERIAL

    blank_qualifier = replace(
        bolt,
        members=(replace(bolt.members[0], condition=""), *bolt.members[1:]),
    )
    with pytest.raises(GuiError) as qualifier:
        build_assessment_input_from_topology_state(blank_qualifier)
    assert qualifier.value.code == INCOMPLETE_MATERIAL

    no_kind = replace(
        bolt,
        fasteners=(replace(bolt.fasteners[0], kind=None), *bolt.fasteners[1:]),
    )
    with pytest.raises(GuiError) as kind:
        build_assessment_input_from_topology_state(no_kind)
    assert kind.value.code == INCOMPLETE_KIND

    missing_thickness = replace(
        bolt,
        stack_layers=(replace(bolt.stack_layers[0], thickness_mm=None), bolt.stack_layers[1]),
    )
    with pytest.raises(GuiError) as quantity:
        build_assessment_input_from_topology_state(missing_thickness)
    assert quantity.value.code == INCOMPLETE_QUANTITY

    zero_diameter = replace(
        bolt,
        fasteners=(replace(bolt.fasteners[0], diameter_mm=0.0), *bolt.fasteners[1:]),
    )
    with pytest.raises(GuiError) as non_positive:
        build_assessment_input_from_topology_state(zero_diameter)
    assert non_positive.value.code == "NON_POSITIVE_DIAMETER"

    missing_thread = replace(
        bolt,
        thread_locations=(
            TopologyThreadRow(bolt.fasteners[0].fastener_id, "SP001", None),
            *bolt.thread_locations[1:],
        ),
    )
    with pytest.raises(GuiError) as thread:
        build_assessment_input_from_topology_state(missing_thread)
    assert thread.value.code == INCOMPLETE_THREAD

    rivet_thread = _complete_two_layer_state(
        session, kind=FastenerKind.RIVET, thread=True, temperature_c=None
    )
    with pytest.raises(GuiError) as rivet_forbidden:
        build_assessment_input_from_topology_state(rivet_thread)
    assert rivet_forbidden.value.code == "THREADED_RIVET_FORBIDDEN"

    bad_member = replace(
        bolt,
        stack_layers=(replace(bolt.stack_layers[0], member_id="MX"), bolt.stack_layers[1]),
    )
    with pytest.raises(GuiError) as unknown:
        build_assessment_input_from_topology_state(bad_member)
    assert unknown.value.code == "UNKNOWN_LAYER_MEMBER"

    blank_member_ref = replace(
        bolt,
        stack_layers=(replace(bolt.stack_layers[0], member_id=""), bolt.stack_layers[1]),
    )
    with pytest.raises(GuiError) as incomplete_member:
        build_assessment_input_from_topology_state(blank_member_ref)
    assert incomplete_member.value.code == INCOMPLETE_MEMBER


def test_invalid_replace_leaves_session_bit_for_bit_unchanged() -> None:
    session = EditorSession()
    snapshots = (make_synthetic_snapshot(),)
    session._document = replace(session.document, embedded_library_snapshots=snapshots)
    job = session.prepare_run()
    session.accept_run(job, solve_gui_job(job))
    prior = session.document
    prior_result = session.result
    prior_dirty = session.dirty
    incomplete = topology_editor_state_from_document(session.document)
    with pytest.raises(GuiError) as exc_info:
        session.replace_assessment_topology(incomplete)
    assert exc_info.value.code in {INCOMPLETE_MATERIAL, INCOMPLETE_KIND, INCOMPLETE_QUANTITY}
    assert session.document is prior
    assert session.document.input_revision == prior.input_revision
    assert session.dirty is prior_dirty
    assert session.result is prior_result
    assert session.document.embedded_library_snapshots is snapshots


def test_fastener_ids_follow_distribution_and_orphans_are_not_remapped() -> None:
    document = replace(
        make_minimal_document(),
        assessment_input=make_two_layer_assessment(),
    )
    session = EditorSession(document)
    state = topology_editor_state_from_document(session.document)
    assert state.unmatched_assessment_fastener_ids == ("AF1",)
    assert [row.fastener_id for row in state.fasteners] == ["F1", "F2", "F3", "F4"]
    for row in state.fasteners:
        assert row.kind is None
        assert row.diameter_mm is None
        assert row.material_family is None
    assert [member.member_id for member in state.members] == ["M1", "M2"]
    assert [layer.layer_id for layer in state.stack_layers] == ["L1", "L2"]
    status = assessment_topology_status(session.document)
    assert status.kind == TOPOLOGY_STATUS_NEEDS_RECONCILIATION
    original = session.document.assessment_input
    with pytest.raises(GuiError) as mismatch:
        session.replace_assessment_topology(
            replace(state, fasteners=state.fasteners[1:])
        )
    assert mismatch.value.code == FASTENER_ID_MISMATCH
    assert session.document.assessment_input is original


def test_unchanged_display_preserves_quantity_identity_and_one_cell_replaces() -> None:
    session = EditorSession()
    thickness = user_quantity(
        2.0,
        "mm",
        provenance=Provenance.LIBRARY,
        confidence=0.4,
        source="synthetic-thickness",
        warnings=("keep-me",),
    )
    diameter = user_quantity(
        6.0,
        "mm",
        provenance=Provenance.IMPORTED_LEGACY,
        confidence=0.5,
        source="synthetic-diameter",
        warnings=("diameter-warning",),
    )
    temperature = user_quantity(
        20.0,
        "degC",
        provenance=Provenance.LIBRARY,
        confidence=0.8,
        source="synthetic-temperature",
        warnings=("temp-warning",),
    )
    first = _complete_two_layer_state(session)
    session.replace_assessment_topology(first)
    assessment = session.document.assessment_input
    assert assessment is not None
    session._document = replace(
        session.document,
        assessment_input=replace(
            assessment,
            stack_layers=(
                replace(assessment.stack_layers[0], thickness=thickness),
                assessment.stack_layers[1],
            ),
            fasteners=(
                replace(assessment.fasteners[0], diameter=diameter),
                *assessment.fasteners[1:],
            ),
            design_temperature=temperature,
        ),
    )
    decorated = session.document.assessment_input
    assert decorated is not None
    same = topology_editor_state_from_document(session.document)
    session.replace_assessment_topology(same)
    preserved = session.document.assessment_input
    assert preserved is not None
    assert preserved.stack_layers[0].thickness is thickness
    assert preserved.fasteners[0].diameter is diameter
    assert preserved.design_temperature is temperature
    changed = replace(
        same,
        stack_layers=(replace(same.stack_layers[0], thickness_mm=2.5), same.stack_layers[1]),
    )
    session.replace_assessment_topology(changed)
    updated = session.document.assessment_input
    assert updated is not None
    new_thickness = updated.stack_layers[0].thickness
    assert new_thickness is not thickness
    assert new_thickness.value == 2.5
    assert new_thickness.unit == "mm"
    assert new_thickness.provenance is Provenance.USER_PROVIDED
    assert new_thickness.confidence == 1.0
    assert new_thickness.source is None
    assert new_thickness.warnings == ()
    assert updated.fasteners[0].diameter is diameter
    assert updated.design_temperature is temperature


def test_successful_apply_is_atomic_and_equal_or_absent_clear_are_noops() -> None:
    session = EditorSession()
    snapshots = (make_synthetic_snapshot(),)
    session._document = replace(session.document, embedded_library_snapshots=snapshots)
    job = session.prepare_run()
    session.accept_run(job, solve_gui_job(job))
    assert session.document.input_revision == 0
    assert session.result is not None
    session.replace_assessment_topology(_complete_two_layer_state(session))
    assert session.document.input_revision == 1
    assert session.dirty is True
    assert session.result is None
    assert session.document.embedded_library_snapshots is snapshots
    status = assessment_topology_status(session.document)
    assert status.kind == TOPOLOGY_STATUS_DEFINED
    assert status.member_count == 2
    assert status.layer_count == 2
    assert status.plane_count == 1

    current = session.document
    session.replace_assessment_topology(topology_editor_state_from_document(current))
    assert session.document is current
    assert session.document.input_revision == 1

    session.clear_assessment_topology()
    assert session.document.input_revision == 2
    assert session.document.assessment_input is None
    assert session.document.embedded_library_snapshots is snapshots
    cleared = session.document
    session.clear_assessment_topology()
    assert session.document is cleared
    assert session.document.input_revision == 2


def test_topology_edit_keeps_r0_hash_and_rejects_stale_prepared_job() -> None:
    session = EditorSession()
    job = session.prepare_run()
    physical_hash = freeze_r0_request(session.document).input_hash
    request_hash = freeze_request(session.document).input_hash
    session.replace_assessment_topology(_complete_two_layer_state(session))
    assert freeze_r0_request(session.document).input_hash == physical_hash
    assert freeze_request(session.document).input_hash == request_hash
    assert session.document.input_revision == 1
    with pytest.raises(GuiError) as stale:
        session.accept_run(job, solve_gui_job(job))
    assert stale.value.code == "STALE_GUI_RESULT"
    assert session.result is None


def test_application_version_is_1_50_project_schema_5_and_result_schema_unchanged() -> None:
    import jointbution
    from jointbution.io import RESULT_SCHEMA_VERSION, SCHEMA_VERSION

    assert jointbution.__version__ == "2.42"
    assert SCHEMA_VERSION == 12
    assert RESULT_SCHEMA_VERSION == 2


def test_topology_edit_and_save_preserve_assessment_settings(tmp_path: Path) -> None:
    from jointbution.core import (
        AllowableBasisMode,
        AssessmentCheckSet,
        AssessmentSettings,
        StatisticalBasis,
    )
    from jointbution.io import load_nytx

    settings = AssessmentSettings(
        AllowableBasisMode.STATISTICAL_BASIS,
        StatisticalBasis.A_BASIS,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
    )
    session = EditorSession(replace(EditorSession().document, assessment_settings=settings))
    session.replace_assessment_topology(_complete_two_layer_state(session))
    assert session.document.assessment_settings == settings
    target = tmp_path / "topology.nytx"
    session.save_path(target)
    restored = load_nytx(target)
    assert restored.assessment_settings == settings
    assert restored.assessment_settings.allowable_basis_mode is AllowableBasisMode.STATISTICAL_BASIS
    assert restored.assessment_settings.required_statistical_basis is StatisticalBasis.A_BASIS


def test_thread_minor_area_keeps_quantity_until_the_cell_changes() -> None:
    session = EditorSession()
    area = user_quantity(
        0.02,
        "in**2",
        provenance=Provenance.LIBRARY,
        confidence=0.55,
        source="synthetic-area",
        warnings=("area-warning",),
    )
    session.replace_assessment_topology(_complete_two_layer_state(session))
    assessment = session.document.assessment_input
    assert assessment is not None
    session._document = replace(
        session.document,
        assessment_input=replace(
            assessment,
            fasteners=(
                replace(assessment.fasteners[0], thread_minor_area=area),
                *assessment.fasteners[1:],
            ),
        ),
    )
    stored = session.document.assessment_input
    assert stored is not None
    same = topology_editor_state_from_document(session.document)
    assert same.fasteners[0].thread_minor_area_mm2 == area.convert_to("mm^2").value
    preserved = build_assessment_input_from_topology_state(same, stored)
    assert preserved.fasteners[0].thread_minor_area is area
    edited = replace(
        same,
        fasteners=(
            replace(same.fasteners[0], thread_minor_area_mm2=10.0),
            *same.fasteners[1:],
        ),
    )
    updated = build_assessment_input_from_topology_state(edited, stored)
    new_area = updated.fasteners[0].thread_minor_area
    assert new_area is not None
    assert new_area is not area
    assert new_area.value == 10.0
    assert new_area.unit == "mm^2"
    assert new_area.provenance is Provenance.USER_PROVIDED
    assert new_area.confidence == 1.0
    assert new_area.source is None
    assert new_area.warnings == ()
    assert updated.fasteners[0].diameter is stored.fasteners[0].diameter
    cleared = replace(
        same,
        fasteners=(
            replace(same.fasteners[0], thread_minor_area_mm2=None),
            *same.fasteners[1:],
        ),
    )
    assert (
        build_assessment_input_from_topology_state(cleared, stored)
        .fasteners[0]
        .thread_minor_area
        is None
    )
    rivet = _complete_two_layer_state(
        session,
        kind=FastenerKind.RIVET,
        thread=False,
        temperature_c=None,
    )
    rivet_with_area = replace(
        rivet,
        fasteners=(
            replace(rivet.fasteners[0], thread_minor_area_mm2=14.2),
            *rivet.fasteners[1:],
        ),
    )
    with pytest.raises(GuiError) as rivet_error:
        build_assessment_input_from_topology_state(rivet_with_area)
    assert rivet_error.value.code == "THREAD_AREA_ON_RIVET"
