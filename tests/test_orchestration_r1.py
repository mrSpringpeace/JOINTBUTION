"""End-to-end validation, identity and solve tests for R1 orchestration."""

from __future__ import annotations

import math
from dataclasses import replace

import pytest

from conftest import (
    R1_ANALYTIC_ABS,
    R1_ANALYTIC_REL,
    make_minimal_document,
    make_r1_a01_document,
    user_quantity,
)
from jointbution.core import (
    R0_METHOD_ID,
    R1_METHOD_ID,
    R1_METHOD_REVISION,
    AnalysisSettings,
    ProjectDocument,
    Provenance,
    UnitSystem,
)
from jointbution.orchestration import (
    FrozenR1Request,
    R1ResultIdentityError,
    ResultIdentityError,
    UnsupportedMethodError,
    bind_r1_result,
    bind_result,
    freeze_r1_request,
    freeze_request,
    solve_bundle,
    solve_r1_bundle,
    solve_r1_document,
    solve_r1_request,
    validate_document,
    validate_r1_document,
)
from jointbution.orchestration.r1 import R1OrchestrationError


def _replace_fastener(document: ProjectDocument, index: int, **changes: object) -> ProjectDocument:
    model = document.analysis_input
    fasteners = list(model.fasteners)
    fasteners[index] = replace(fasteners[index], **changes)
    return replace(document, analysis_input=replace(model, fasteners=tuple(fasteners)))


def _close(expected: float) -> pytest.approx:
    return pytest.approx(expected, rel=R1_ANALYTIC_REL, abs=R1_ANALYTIC_ABS)


def test_r1_rejects_missing_stiffness_and_does_not_use_relative_weight(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import jointbution.orchestration.r1 as orchestration_r1

    def forbidden_solver(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("R1 solver must not run for missing stiffness")

    monkeypatch.setattr(orchestration_r1, "solve_scalar_stiffness_group", forbidden_solver)
    document = make_r1_a01_document()
    missing = _replace_fastener(document, 0, scalar_stiffness=None)
    huge_weight = _replace_fastener(
        missing,
        0,
        relative_weight=user_quantity(1000.0, "dimensionless"),
    )
    with pytest.raises(R1OrchestrationError) as missing_info:
        validate_r1_document(missing)
    assert missing_info.value.code == "MISSING_STIFFNESS"
    with pytest.raises(R1OrchestrationError) as weight_info:
        freeze_r1_request(huge_weight)
    assert weight_info.value.code == "MISSING_STIFFNESS"
    assert "relative_weight" in str(weight_info.value)


@pytest.mark.parametrize("unit", ["N", "MPa"])
def test_r1_rejects_force_and_stress_stiffness_dimension(unit: str) -> None:
    document = make_r1_a01_document()
    invalid = _replace_fastener(
        document,
        0,
        scalar_stiffness=user_quantity(1000.0, unit),
    )
    with pytest.raises(R1OrchestrationError) as exc_info:
        validate_r1_document(invalid)
    assert exc_info.value.code == "INVALID_DIMENSION"


@pytest.mark.parametrize("value", [0.0, -25.0])
def test_r1_rejects_non_positive_stiffness_before_solver(
    value: float, monkeypatch: pytest.MonkeyPatch
) -> None:
    import jointbution.orchestration.r1 as orchestration_r1

    def forbidden_solver(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("R1 solver must not run for non-positive stiffness")

    monkeypatch.setattr(orchestration_r1, "solve_scalar_stiffness_group", forbidden_solver)
    document = make_r1_a01_document()
    invalid = _replace_fastener(
        document,
        0,
        scalar_stiffness=user_quantity(value, "N/mm"),
    )
    with pytest.raises(R1OrchestrationError) as exc_info:
        freeze_r1_request(invalid)
    assert exc_info.value.code == "NON_POSITIVE_STIFFNESS"


def test_r1_rejects_non_finite_stiffness_before_solver() -> None:
    document = make_r1_a01_document()
    original = document.analysis_input.fasteners[0].scalar_stiffness
    assert original is not None
    bogus = object.__new__(type(original))
    object.__setattr__(bogus, "value", math.nan)
    object.__setattr__(bogus, "unit", original.unit)
    object.__setattr__(bogus, "provenance", original.provenance)
    object.__setattr__(bogus, "confidence", original.confidence)
    object.__setattr__(bogus, "source", original.source)
    object.__setattr__(bogus, "warnings", original.warnings)
    invalid = _replace_fastener(document, 0, scalar_stiffness=bogus)
    with pytest.raises(R1OrchestrationError) as exc_info:
        validate_r1_document(invalid)
    assert exc_info.value.code == "NON_FINITE_VALUE"


def test_r1_a01_end_to_end_from_authored_quantities() -> None:
    document = make_r1_a01_document()
    validate_r1_document(document)
    request = freeze_r1_request(document)
    run = solve_r1_document(document)
    assert request.method_id == R1_METHOD_ID
    assert request.method_revision == R1_METHOD_REVISION
    assert run.input_hash == request.input_hash
    assert len(run.input_hash) == 64
    result = run.result
    assert result.method_id == R1_METHOD_ID
    assert result.method_revision == R1_METHOD_REVISION
    assert result.displacement.ux_at_stiffness_center_mm == _close(2.5)
    assert result.displacement.uy_at_stiffness_center_mm == _close(0.0)
    assert result.displacement.theta_z_rad == _close(0.0)
    assert result.strain_energy_n_mm == _close(12500.0)
    assert result.generalized_external_work_n_mm == _close(25000.0)
    assert result.diagnostics.numerical_rank == 3
    assert result.diagnostics.condition_number == _close(1.0)
    for item in result.fasteners:
        assert item.qx_n == _close(2500.0)
        assert item.qy_n == _close(0.0)
        assert item.stiffness_n_per_mm == _close(1000.0)


def test_r1_equivalent_imperial_input_has_same_hash_and_result() -> None:
    metric = make_r1_a01_document()
    converted_fasteners = tuple(
        replace(
            item,
            x=item.x.convert_to("inch"),
            y=item.y.convert_to("inch"),
            scalar_stiffness=(
                None
                if item.scalar_stiffness is None
                else item.scalar_stiffness.convert_to("lbf/in")
            ),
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
    metric_request = freeze_r1_request(metric)
    imperial_request = freeze_r1_request(imperial)
    assert imperial_request.input_hash == metric_request.input_hash
    metric_run = solve_r1_request(metric_request)
    imperial_run = solve_r1_request(imperial_request)
    assert imperial_run.result == metric_run.result
    for actual, expected in zip(
        imperial_request.fasteners,
        metric_request.fasteners,
        strict=True,
    ):
        assert actual.fastener_id == expected.fastener_id
        assert actual.x_mm == pytest.approx(expected.x_mm, rel=1e-15, abs=1e-12)
        assert actual.y_mm == pytest.approx(expected.y_mm, rel=1e-15, abs=1e-12)
        assert actual.stiffness_n_per_mm == pytest.approx(
            expected.stiffness_n_per_mm, rel=1e-15, abs=1e-12
        )


@pytest.mark.parametrize("metadata_field", ["provenance", "confidence", "source", "warnings"])
def test_r1_stiffness_metadata_changes_hash(metadata_field: str) -> None:
    document = make_r1_a01_document()
    original = document.analysis_input.fasteners[0].scalar_stiffness
    assert original is not None
    changes: dict[str, object] = {
        "provenance": Provenance.ESTIMATED,
        "confidence": 0.5,
        "source": "synthetic source",
        "warnings": ("synthetic warning",),
    }
    changed_quantity = replace(original, **{metadata_field: changes[metadata_field]})
    changed = _replace_fastener(document, 0, scalar_stiffness=changed_quantity)
    assert freeze_r1_request(changed).input_hash != freeze_r1_request(document).input_hash


def test_r1_hash_changes_for_value_ids_coordinates_and_revision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import jointbution.orchestration.r1 as orchestration_r1

    document = make_r1_a01_document()
    original_hash = freeze_r1_request(document).input_hash
    original_stiffness = document.analysis_input.fasteners[0].scalar_stiffness
    assert original_stiffness is not None
    changed_value = _replace_fastener(
        document,
        0,
        scalar_stiffness=replace(original_stiffness, value=900.0),
    )
    changed_coordinate = _replace_fastener(
        document,
        0,
        x=replace(document.analysis_input.fasteners[0].x, value=-9.0),
    )
    changed_id = _replace_fastener(document, 0, fastener_id="F0")
    changed_weight = _replace_fastener(
        document,
        0,
        relative_weight=user_quantity(9.0, "dimensionless"),
    )
    display_only = replace(
        document,
        project=replace(
            document.project,
            name="Other synthetic name",
            notes="Display-only synthetic note",
            unit_system=UnitSystem.IMPERIAL,
        ),
    )
    monkeypatch.setattr(
        orchestration_r1,
        "_SUPPORTED_R1_METHODS",
        frozenset(
            {
                (R1_METHOD_ID, R1_METHOD_REVISION),
                (R1_METHOD_ID, "9.9"),
            }
        ),
    )
    changed_revision = replace(
        document,
        analysis_settings=AnalysisSettings(method_id=R1_METHOD_ID, method_revision="9.9"),
    )
    assert freeze_r1_request(changed_value).input_hash != original_hash
    assert freeze_r1_request(changed_coordinate).input_hash != original_hash
    assert freeze_r1_request(changed_id).input_hash != original_hash
    assert freeze_r1_request(changed_revision).input_hash != original_hash
    assert freeze_r1_request(changed_weight).input_hash == original_hash
    assert freeze_r1_request(display_only).input_hash == original_hash


def test_r1_collection_permutation_does_not_change_identity() -> None:
    document = make_r1_a01_document()
    permuted = replace(
        document,
        analysis_input=replace(
            document.analysis_input,
            fasteners=tuple(reversed(document.analysis_input.fasteners)),
        ),
    )
    base = freeze_r1_request(document)
    changed = freeze_r1_request(permuted)
    assert changed.input_hash == base.input_hash
    assert [item.fastener_id for item in changed.fasteners] == ["F1", "F2", "F3", "F4"]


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
def test_r1_result_binding_rejects_each_identity_mismatch(
    field: str, replacement: object
) -> None:
    bundle = solve_r1_bundle(make_r1_a01_document())
    changed_run = replace(bundle.run, **{field: replacement})
    with pytest.raises(R1ResultIdentityError) as exc_info:
        bind_r1_result(bundle.request, changed_run)
    assert exc_info.value.code == "RESULT_IDENTITY_MISMATCH"
    assert field in str(exc_info.value)


def test_r1_binding_rejects_payload_with_foreign_method() -> None:
    bundle = solve_r1_bundle(make_r1_a01_document())
    foreign_result = replace(bundle.run.result, method_id=R0_METHOD_ID)
    foreign_run = replace(bundle.run, result=foreign_result)
    with pytest.raises(R1ResultIdentityError) as exc_info:
        bind_r1_result(bundle.request, foreign_run)
    assert exc_info.value.code == "RESULT_IDENTITY_MISMATCH"


def test_dispatcher_solve_bundle_freezes_and_solves_once(monkeypatch: pytest.MonkeyPatch) -> None:
    import jointbution.orchestration.r1 as orchestration_r1

    calls = 0
    real_solver = orchestration_r1.solve_scalar_stiffness_group

    def counted_solver(request: object) -> object:
        nonlocal calls
        calls += 1
        return real_solver(request)  # type: ignore[arg-type]

    monkeypatch.setattr(orchestration_r1, "solve_scalar_stiffness_group", counted_solver)
    bundle = solve_bundle(make_r1_a01_document())
    assert calls == 1
    assert isinstance(bundle.request, FrozenR1Request)
    assert bundle.request.input_hash == bundle.run.input_hash
    assert bind_result(bundle.request, bundle.run) == bundle


def test_dispatcher_unknown_method_fails_before_solver(monkeypatch: pytest.MonkeyPatch) -> None:
    import jointbution.orchestration.r0 as orchestration_r0
    import jointbution.orchestration.r1 as orchestration_r1

    def forbidden(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("solver must not run for an unsupported method")

    monkeypatch.setattr(orchestration_r0, "solve_rigid_planar_group", forbidden)
    monkeypatch.setattr(orchestration_r1, "solve_scalar_stiffness_group", forbidden)
    invalid = replace(
        make_minimal_document(),
        analysis_settings=AnalysisSettings(method_id="r0", method_revision="9.9"),
    )
    with pytest.raises(UnsupportedMethodError) as exc_info:
        validate_document(invalid)
    assert exc_info.value.code == "UNSUPPORTED_METHOD"
    with pytest.raises(UnsupportedMethodError):
        freeze_request(invalid)
    with pytest.raises(UnsupportedMethodError):
        solve_bundle(invalid)


def test_dispatcher_routes_r0_and_r1() -> None:
    r0_document = make_minimal_document()
    r1_document = make_r1_a01_document()
    validate_document(r0_document)
    validate_document(r1_document)
    r0_request = freeze_request(r0_document)
    r1_request = freeze_request(r1_document)
    assert r0_request.method_id == "r0"
    assert r1_request.method_id == R1_METHOD_ID
    r0_bundle = solve_bundle(r0_document)
    r1_bundle = solve_bundle(r1_document)
    assert r0_bundle.run.result.fasteners[0].qx_n == pytest.approx(2500.0)
    assert r1_bundle.run.result.fasteners[0].qx_n == pytest.approx(2500.0)


def test_r1_specific_functions_reject_r0_method() -> None:
    with pytest.raises(R1OrchestrationError) as exc_info:
        freeze_r1_request(make_minimal_document())
    assert exc_info.value.code == "UNSUPPORTED_METHOD"


def test_r1_does_not_inspect_relative_weight_dimension() -> None:
    document = make_r1_a01_document()
    odd_weight = _replace_fastener(
        document,
        0,
        relative_weight=user_quantity(1.0, "N"),
    )
    request = freeze_r1_request(odd_weight)
    assert request.input_hash == freeze_r1_request(document).input_hash


def test_r1_hash_and_result_ignore_assessment_input_and_snapshots() -> None:
    from test_assessment_topology import (
        make_synthetic_snapshot,
        make_two_layer_assessment,
    )

    document = make_r1_a01_document()
    baseline = freeze_r1_request(document)
    baseline_run = solve_r1_document(document)
    with_assessment = replace(
        document,
        assessment_input=make_two_layer_assessment(),
        embedded_library_snapshots=(make_synthetic_snapshot(),),
    )
    assessed = freeze_r1_request(with_assessment)
    assessed_run = solve_r1_document(with_assessment)
    assert assessed.input_hash == baseline.input_hash
    assert assessed_run.input_hash == baseline_run.input_hash
    assert assessed_run.result == baseline_run.result


def test_r1_hash_and_result_ignore_assessment_settings() -> None:
    from jointbution.core import (
        AllowableBasisMode,
        AssessmentCheckSet,
        AssessmentSettings,
        StatisticalBasis,
    )

    document = make_r1_a01_document()
    baseline = freeze_r1_request(document)
    baseline_run = solve_r1_document(document)
    changed = replace(
        document,
        assessment_settings=AssessmentSettings(
            AllowableBasisMode.STATISTICAL_BASIS,
            StatisticalBasis.A_BASIS,
            AssessmentCheckSet.PUBLIC_NASA_MIL,
        ),
    )
    assessed = freeze_r1_request(changed)
    assessed_run = solve_r1_document(changed)
    assert assessed.input_hash == baseline.input_hash
    assert assessed_run.input_hash == baseline_run.input_hash
    assert assessed_run.result == baseline_run.result


def test_bind_result_rejects_cross_method_payload() -> None:
    r0_bundle = solve_bundle(make_minimal_document())
    r1_bundle = solve_bundle(make_r1_a01_document())
    with pytest.raises(ResultIdentityError) as exc_info:
        bind_result(r1_bundle.request, r0_bundle.run)
    assert exc_info.value.code == "RESULT_IDENTITY_MISMATCH"
