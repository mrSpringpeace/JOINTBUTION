"""End-to-end validation, identity and solve tests for the R0 orchestration."""

from dataclasses import replace

import pytest

from conftest import make_minimal_document
from jointbution.core import (
    LEGACY_R0_METHOD_ID,
    LEGACY_R0_METHOD_REVISION,
    AnalysisSettings,
    FreeMomentDefinition,
    InvalidGeometryError,
    InvalidProjectError,
    LoadedMechanismError,
    PlanarForceDefinition,
    ProjectDocument,
    Provenance,
    Quantity,
    RigidPlanarDefinition,
    RigidPlanarFastenerDefinition,
    UnitSystem,
)
from jointbution.io.legacy_nyt import convert_legacy_nyt, parse_legacy_nyt_bytes
from jointbution.orchestration import (
    R0ResultIdentityError,
    bind_r0_result,
    freeze_r0_request,
    solve_r0_bundle,
    solve_r0_document,
    validate_r0_document,
)
from jointbution.orchestration.r0 import R0OrchestrationError

_LEGACY_SANITY = "\n".join(
    [
        "Synthetic legacy joint",
        "2",
        "4 0 0 900 70000 1",
        "2 300 65000 3 320 200000 X",
        "6 20 10 1000 200000 2",
        "5 350 70000 4 360 210000 N",
        "1",
        "1000 5 6 30",
        "250",
        "",
    ]
)


def _replace_fastener(
    document: ProjectDocument,
    index: int,
    **changes: object,
) -> ProjectDocument:
    model = document.analysis_input
    fasteners = list(model.fasteners)
    fasteners[index] = replace(fasteners[index], **changes)
    return replace(document, analysis_input=replace(model, fasteners=tuple(fasteners)))


def test_synthetic_square_runs_end_to_end() -> None:
    document = make_minimal_document()
    validate_r0_document(document)
    request = freeze_r0_request(document)
    run = solve_r0_document(document)
    assert run.input_hash == request.input_hash
    assert len(run.input_hash) == 64
    assert run.project_id == document.project.project_id
    assert [item.fastener_id for item in run.result.fasteners] == ["F1", "F2", "F3", "F4"]
    for item in run.result.fasteners:
        assert item.qx_n == pytest.approx(2500.0)
        assert item.qy_n == pytest.approx(0.0)


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("project_id", "other-project"),
        ("input_revision", 1),
        ("input_hash", "0" * 64),
        ("method_id", "other-method"),
        ("method_revision", "9.9"),
    ],
)
def test_result_binding_rejects_each_identity_mismatch(
    field: str, replacement: object
) -> None:
    bundle = solve_r0_bundle(make_minimal_document())
    changed_run = replace(bundle.run, **{field: replacement})
    with pytest.raises(R0ResultIdentityError) as exc_info:
        bind_r0_result(bundle.request, changed_run)
    assert exc_info.value.code == "RESULT_IDENTITY_MISMATCH"
    assert field in str(exc_info.value)


def test_solve_bundle_freezes_and_solves_once(monkeypatch: pytest.MonkeyPatch) -> None:
    import jointbution.orchestration.r0 as orchestration_r0

    calls = 0
    real_solver = orchestration_r0.solve_rigid_planar_group

    def counted_solver(request: object) -> object:
        nonlocal calls
        calls += 1
        return real_solver(request)  # type: ignore[arg-type]

    monkeypatch.setattr(orchestration_r0, "solve_rigid_planar_group", counted_solver)
    bundle = solve_r0_bundle(make_minimal_document())
    assert calls == 1
    assert bundle.request.input_hash == bundle.run.input_hash


def test_equivalent_imperial_input_has_same_hash_and_canonical_values() -> None:
    metric = make_minimal_document()
    converted_fasteners = tuple(
        replace(
            item,
            x=item.x.convert_to("inch"),
            y=item.y.convert_to("inch"),
        )
        for item in metric.analysis_input.fasteners
    )
    converted_forces = tuple(
        replace(
            item,
            fx=item.fx.convert_to("lbf"),
            fy=item.fy.convert_to("lbf"),
            x=item.x.convert_to("inch"),
            y=item.y.convert_to("inch"),
        )
        for item in metric.analysis_input.forces
    )
    imperial = replace(
        metric,
        project=replace(metric.project, unit_system=UnitSystem.IMPERIAL),
        analysis_input=replace(
            metric.analysis_input,
            fasteners=converted_fasteners,
            forces=converted_forces,
        ),
    )
    metric_request = freeze_r0_request(metric)
    imperial_request = freeze_r0_request(imperial)
    assert imperial_request.input_hash == metric_request.input_hash
    for actual, expected in zip(
        imperial_request.fasteners,
        metric_request.fasteners,
        strict=True,
    ):
        assert actual.fastener_id == expected.fastener_id
        assert actual.x_mm == pytest.approx(expected.x_mm, rel=1e-15, abs=1e-15)
        assert actual.y_mm == pytest.approx(expected.y_mm, rel=1e-15, abs=1e-15)
        assert actual.weight == expected.weight
    for actual, expected in zip(imperial_request.forces, metric_request.forces, strict=True):
        assert actual.fx_n == pytest.approx(expected.fx_n, rel=1e-15)
        assert actual.fy_n == pytest.approx(expected.fy_n, abs=1e-15)


@pytest.mark.parametrize("metadata_field", ["provenance", "confidence", "source", "warnings"])
def test_quantity_metadata_changes_hash(metadata_field: str) -> None:
    document = make_minimal_document()
    original = document.analysis_input.fasteners[0].x
    changes: dict[str, object] = {
        "provenance": Provenance.ESTIMATED,
        "confidence": 0.5,
        "source": "synthetic source",
        "warnings": ("synthetic warning",),
    }
    changed_quantity = replace(original, **{metadata_field: changes[metadata_field]})
    changed = _replace_fastener(document, 0, x=changed_quantity)
    assert freeze_r0_request(changed).input_hash != freeze_r0_request(document).input_hash


def test_value_and_stable_id_change_hash_but_display_text_does_not() -> None:
    document = make_minimal_document()
    original_hash = freeze_r0_request(document).input_hash
    changed_value = _replace_fastener(
        document,
        0,
        x=replace(document.analysis_input.fasteners[0].x, value=-9.0),
    )
    changed_id = _replace_fastener(document, 0, fastener_id="F0")
    display_only = replace(
        document,
        project=replace(
            document.project,
            name="Other synthetic name",
            notes="Display-only synthetic note",
            unit_system=UnitSystem.IMPERIAL,
        ),
    )
    assert freeze_r0_request(changed_value).input_hash != original_hash
    assert freeze_r0_request(changed_id).input_hash != original_hash
    assert freeze_r0_request(display_only).input_hash == original_hash


def test_collection_permutation_does_not_change_identity_or_output_order() -> None:
    document = make_minimal_document()
    permuted = replace(
        document,
        analysis_input=replace(
            document.analysis_input,
            fasteners=tuple(reversed(document.analysis_input.fasteners)),
        ),
    )
    base = freeze_r0_request(document)
    changed = freeze_r0_request(permuted)
    assert changed.input_hash == base.input_hash
    assert [item.fastener_id for item in changed.fasteners] == ["F1", "F2", "F3", "F4"]


def test_validate_rejects_wrong_dimension_without_solving() -> None:
    document = make_minimal_document()
    invalid = _replace_fastener(
        document,
        0,
        x=Quantity(1.0, "N", Provenance.USER_PROVIDED, 1.0),
    )
    with pytest.raises(R0OrchestrationError) as exc_info:
        validate_r0_document(invalid)
    assert exc_info.value.code == "INVALID_DIMENSION"


def test_unknown_method_is_rejected_before_solver() -> None:
    document = make_minimal_document()
    invalid = replace(
        document,
        analysis_settings=AnalysisSettings(method_id="r0", method_revision="9.9"),
    )
    with pytest.raises(R0OrchestrationError) as exc_info:
        freeze_r0_request(invalid)
    assert exc_info.value.code == "UNSUPPORTED_METHOD"


def test_legacy_method_identity_is_accepted_and_restamped() -> None:
    imported = convert_legacy_nyt(
        parse_legacy_nyt_bytes(_LEGACY_SANITY.encode("utf-8"), encoding="utf-8"),
        project_id="synthetic-legacy-0007",
    )
    assert imported.document.legacy_import is not None
    legacy_run = solve_r0_document(imported.document)
    assert legacy_run.method_id == LEGACY_R0_METHOD_ID
    assert legacy_run.method_revision == LEGACY_R0_METHOD_REVISION
    assert legacy_run.result.method_id == LEGACY_R0_METHOD_ID
    assert legacy_run.result.method_revision == LEGACY_R0_METHOD_REVISION
    baseline = make_minimal_document()
    assert baseline.legacy_import is None
    baseline_run = solve_r0_document(baseline)
    assert baseline_run.method_id == "r0"
    assert baseline_run.method_revision == "0.1"
    assert baseline_run.result.method_id == "r0"
    assert baseline_run.input_hash != legacy_run.input_hash


def test_legacy_method_without_snapshot_is_rejected() -> None:
    document = replace(
        make_minimal_document(),
        analysis_settings=AnalysisSettings(
            method_id=LEGACY_R0_METHOD_ID,
            method_revision=LEGACY_R0_METHOD_REVISION,
        ),
    )
    assert document.legacy_import is None
    with pytest.raises(R0OrchestrationError) as exc_info:
        freeze_r0_request(document)
    assert exc_info.value.code == "MISSING_LEGACY_IMPORT"


def test_other_method_revision_pairs_remain_unsupported() -> None:
    document = make_minimal_document()
    invalid = replace(
        document,
        analysis_settings=AnalysisSettings(
            method_id=LEGACY_R0_METHOD_ID,
            method_revision="9.9",
        ),
    )
    with pytest.raises(R0OrchestrationError) as exc_info:
        freeze_r0_request(invalid)
    assert exc_info.value.code == "UNSUPPORTED_METHOD"


def test_authored_ids_and_revision_are_validated_before_freeze() -> None:
    document = make_minimal_document()
    with pytest.raises(InvalidProjectError) as blank:
        replace(document.analysis_input.fasteners[0], fastener_id=" ")
    assert blank.value.code == "INVALID_ID"
    with pytest.raises(InvalidProjectError) as revision:
        replace(document, input_revision=-1)
    assert revision.value.code == "INVALID_INPUT_REVISION"

    force = document.analysis_input.forces[0]
    moment = FreeMomentDefinition(
        load_id=force.load_id,
        mz=Quantity(0.0, "N*mm", Provenance.USER_PROVIDED, 1.0),
    )
    with pytest.raises(InvalidProjectError) as duplicate:
        RigidPlanarDefinition(
            fasteners=document.analysis_input.fasteners,
            forces=(
                PlanarForceDefinition(
                    load_id=force.load_id,
                    fx=force.fx,
                    fy=force.fy,
                    x=force.x,
                    y=force.y,
                ),
            ),
            free_moments=(moment,),
        )
    assert duplicate.value.code == "DUPLICATE_LOAD_ID"


def test_nonpositive_relative_weight_is_rejected_during_validation() -> None:
    document = make_minimal_document()
    invalid_fastener = RigidPlanarFastenerDefinition(
        fastener_id="F0",
        x=Quantity(0.0, "mm", Provenance.USER_PROVIDED, 1.0),
        y=Quantity(0.0, "mm", Provenance.USER_PROVIDED, 1.0),
        relative_weight=Quantity(0.0, "dimensionless", Provenance.USER_PROVIDED, 1.0),
    )
    invalid = replace(
        document,
        analysis_input=RigidPlanarDefinition(fasteners=(invalid_fastener,)),
    )
    with pytest.raises(InvalidGeometryError) as exc_info:
        validate_r0_document(invalid)
    assert exc_info.value.code == "NON_POSITIVE_WEIGHT"


def test_unused_scalar_stiffness_does_not_change_r0_hash_or_result() -> None:
    from conftest import user_quantity

    document = make_minimal_document()
    baseline_request = freeze_r0_request(document)
    baseline_run = solve_r0_document(document)
    with_stiffness = _replace_fastener(
        document,
        0,
        scalar_stiffness=user_quantity(1000.0, "N/mm"),
    )
    changed_stiffness = _replace_fastener(
        document,
        0,
        scalar_stiffness=user_quantity(50.0, "lbf/in"),
    )
    assert freeze_r0_request(with_stiffness).input_hash == baseline_request.input_hash
    assert freeze_r0_request(changed_stiffness).input_hash == baseline_request.input_hash
    assert freeze_r0_request(with_stiffness).fasteners == baseline_request.fasteners
    assert solve_r0_document(with_stiffness).result == baseline_run.result
    assert solve_r0_document(changed_stiffness).result == baseline_run.result


def test_r0_hash_and_result_ignore_assessment_input_and_snapshots() -> None:
    from test_assessment_topology import (
        make_synthetic_snapshot,
        make_two_layer_assessment,
    )

    document = make_minimal_document()
    baseline = freeze_r0_request(document)
    baseline_run = solve_r0_document(document)
    with_assessment = replace(
        document,
        assessment_input=make_two_layer_assessment(),
        embedded_library_snapshots=(make_synthetic_snapshot(),),
    )
    assessed = freeze_r0_request(with_assessment)
    assessed_run = solve_r0_document(with_assessment)
    assert assessed.input_hash == baseline.input_hash
    assert assessed_run.input_hash == baseline_run.input_hash
    assert assessed_run.result == baseline_run.result
    assert assessed.fasteners == baseline.fasteners


def test_r0_hash_and_result_ignore_assessment_settings() -> None:
    from jointbution.core import (
        AllowableBasisMode,
        AssessmentCheckSet,
        AssessmentSettings,
        StatisticalBasis,
    )

    document = make_minimal_document()
    baseline = freeze_r0_request(document)
    baseline_run = solve_r0_document(document)
    changed = replace(
        document,
        assessment_settings=AssessmentSettings(
            AllowableBasisMode.STATISTICAL_BASIS,
            StatisticalBasis.B_BASIS,
            AssessmentCheckSet.PUBLIC_NASA_MIL,
        ),
    )
    assessed = freeze_r0_request(changed)
    assessed_run = solve_r0_document(changed)
    assert assessed.input_hash == baseline.input_hash
    assert assessed_run.input_hash == baseline_run.input_hash
    assert assessed_run.result == baseline_run.result
    assert assessed.fasteners == baseline.fasteners


def test_loaded_mechanism_validates_but_fails_only_when_solved() -> None:
    document = make_minimal_document()
    one_fastener = (document.analysis_input.fasteners[0],)
    mechanism = replace(
        document,
        analysis_input=RigidPlanarDefinition(
            fasteners=one_fastener,
            free_moments=(
                FreeMomentDefinition(
                    load_id="M1",
                    mz=Quantity(100.0, "N*mm", Provenance.USER_PROVIDED, 1.0),
                ),
            ),
        ),
    )
    validate_r0_document(mechanism)
    with pytest.raises(LoadedMechanismError):
        solve_r0_document(mechanism)
