"""Versioned result envelope, integrity, round-trip, and file I/O tests."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from conftest import make_minimal_document, make_r1_a01_document, make_r1_rank2_document
from jointbution.io import (
    InvalidResultEnvelopeError,
    InvalidResultTargetError,
    ResultHashMismatchError,
    ResultJsonDecodeError,
    UnsupportedResultSchemaError,
    bundle_to_mapping,
    dumps_result_json,
    load_result_json,
    loads_result_json,
    save_result_json,
)
from jointbution.orchestration import (
    FrozenR0ResultBundle,
    FrozenR1ResultBundle,
    R0AnalysisRun,
    R0ResultIdentityError,
    R1AnalysisRun,
    bind_r0_result,
    bind_r1_result,
    solve_r0_bundle,
    solve_r1_bundle,
)


def _bundle() -> FrozenR0ResultBundle:
    return solve_r0_bundle(make_minimal_document())


def _payload() -> dict[str, object]:
    return json.loads(dumps_result_json(_bundle()))


def test_result_round_trip_is_byte_stable_and_rebinds() -> None:
    bundle = _bundle()
    first = dumps_result_json(bundle)
    loaded = loads_result_json(first)
    rebound = bind_r0_result(bundle.request, loaded)
    second = dumps_result_json(rebound)
    assert first == second
    assert loaded == bundle.run
    assert second.endswith("\n")
    assert not second.endswith("\n\n")


def test_result_envelope_has_exact_versioned_shape() -> None:
    payload = _payload()
    assert list(payload) == [
        "format",
        "schema_version",
        "application_version",
        "bundle_hash",
        "identity",
        "result",
    ]
    assert payload["format"] == "jointbution.result"
    assert payload["schema_version"] == 2
    assert len(payload["bundle_hash"]) == 64  # type: ignore[arg-type]
    identity = payload["identity"]
    assert isinstance(identity, dict)
    assert list(identity) == [
        "project_id",
        "input_revision",
        "input_hash",
        "method_id",
        "method_revision",
    ]


def test_changed_result_without_new_hash_is_rejected() -> None:
    payload = _payload()
    result = payload["result"]
    assert isinstance(result, dict)
    fasteners = result["fasteners"]
    assert isinstance(fasteners, list)
    first = fasteners[0]
    assert isinstance(first, dict)
    first["qx_n"] = 2499.0
    with pytest.raises(ResultHashMismatchError) as exc_info:
        loads_result_json(json.dumps(payload))
    assert exc_info.value.code == "RESULT_HASH_MISMATCH"


@pytest.mark.parametrize("change", ["missing", "extra"])
def test_result_envelope_requires_exact_keys(change: str) -> None:
    payload = _payload()
    if change == "missing":
        del payload["application_version"]
        expected = "MISSING_FIELD"
    else:
        payload["unexpected"] = True
        expected = "UNKNOWN_FIELD"
    with pytest.raises(InvalidResultEnvelopeError) as exc_info:
        loads_result_json(json.dumps(payload))
    assert exc_info.value.code == expected


def test_future_schema_wins_over_new_fields() -> None:
    payload = _payload()
    payload["schema_version"] = 3
    payload["future_field"] = "future"
    with pytest.raises(UnsupportedResultSchemaError) as exc_info:
        loads_result_json(json.dumps(payload))
    assert exc_info.value.code == "UNSUPPORTED_RESULT_SCHEMA_VERSION"


def test_duplicate_json_key_is_rejected() -> None:
    text = dumps_result_json(_bundle())
    duplicate = text.replace(
        '  "format": "jointbution.result",',
        '  "format": "jointbution.result",\n  "format": "jointbution.result",',
        1,
    )
    with pytest.raises(InvalidResultEnvelopeError) as exc_info:
        loads_result_json(duplicate)
    assert exc_info.value.code == "DUPLICATE_KEY"


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("input_revision", True, "INVALID_TYPE"),
        ("input_hash", "A" * 64, "INVALID_HASH"),
        ("project_id", " ", "INVALID_VALUE"),
    ],
)
def test_invalid_identity_values_are_rejected(field: str, value: object, code: str) -> None:
    payload = _payload()
    identity = payload["identity"]
    assert isinstance(identity, dict)
    identity[field] = value
    with pytest.raises(InvalidResultEnvelopeError) as exc_info:
        loads_result_json(json.dumps(payload))
    assert exc_info.value.code == code


def test_nan_and_boolean_result_numbers_are_rejected() -> None:
    payload = _payload()
    result = payload["result"]
    assert isinstance(result, dict)
    result["total_weight"] = True
    with pytest.raises(InvalidResultEnvelopeError) as bool_error:
        loads_result_json(json.dumps(payload))
    assert bool_error.value.code == "INVALID_TYPE"

    text = dumps_result_json(_bundle()).replace('"total_weight": 4.0', '"total_weight": NaN')
    with pytest.raises(InvalidResultEnvelopeError) as nan_error:
        loads_result_json(text)
    assert nan_error.value.code == "INVALID_NUMBER"


def test_invalid_fastener_contract_is_rejected() -> None:
    payload = _payload()
    result = payload["result"]
    assert isinstance(result, dict)
    fasteners = result["fasteners"]
    assert isinstance(fasteners, list)
    first = fasteners[0]
    second = fasteners[1]
    assert isinstance(first, dict)
    assert isinstance(second, dict)
    first["weight"] = 0.0
    with pytest.raises(InvalidResultEnvelopeError) as weight_error:
        loads_result_json(json.dumps(payload))
    assert weight_error.value.code == "INVALID_VALUE"

    payload = _payload()
    result = payload["result"]
    assert isinstance(result, dict)
    fasteners = result["fasteners"]
    assert isinstance(fasteners, list)
    first = fasteners[0]
    second = fasteners[1]
    assert isinstance(first, dict)
    assert isinstance(second, dict)
    second["fastener_id"] = first["fastener_id"]
    with pytest.raises(InvalidResultEnvelopeError) as duplicate_error:
        loads_result_json(json.dumps(payload))
    assert duplicate_error.value.code == "DUPLICATE_FASTENER_ID"


def test_atomic_save_load_and_suffix_guard(tmp_path: Path) -> None:
    bundle = _bundle()
    target = tmp_path / "result.json"
    save_result_json(target, bundle)
    assert load_result_json(target) == bundle.run
    assert target.read_bytes().startswith(b"{\n")
    assert not target.read_bytes().startswith(b"\xef\xbb\xbf")

    for suffix in (".nytx", ".nyt", ".txt"):
        with pytest.raises(InvalidResultTargetError) as exc_info:
            save_result_json(tmp_path / f"result{suffix}", bundle)
        assert exc_info.value.code == "INVALID_RESULT_TARGET_SUFFIX"
        wrong_target = tmp_path / f"existing{suffix}"
        wrong_target.write_text(dumps_result_json(bundle), encoding="utf-8")
        with pytest.raises(InvalidResultTargetError) as load_error:
            load_result_json(wrong_target)
        assert load_error.value.code == "INVALID_RESULT_TARGET_SUFFIX"


def test_failed_serialization_does_not_replace_existing_file(tmp_path: Path) -> None:
    bundle = _bundle()
    target = tmp_path / "result.json"
    target.write_text("original", encoding="utf-8")
    stale_run = replace(bundle.run, input_revision=bundle.run.input_revision + 1)
    invalid_bundle = FrozenR0ResultBundle(request=bundle.request, run=stale_run)
    with pytest.raises(R0ResultIdentityError):
        save_result_json(target, invalid_bundle)
    assert target.read_text(encoding="utf-8") == "original"


def test_file_loader_rejects_bom_and_invalid_utf8(tmp_path: Path) -> None:
    bom = tmp_path / "bom.json"
    bom.write_bytes(b"\xef\xbb\xbf{}")
    with pytest.raises(ResultJsonDecodeError) as bom_error:
        load_result_json(bom)
    assert bom_error.value.code == "INVALID_ENCODING"

    invalid = tmp_path / "invalid.json"
    invalid.write_bytes(b"\xff")
    with pytest.raises(ResultJsonDecodeError) as encoding_error:
        load_result_json(invalid)
    assert encoding_error.value.code == "INVALID_ENCODING"


def test_mapping_loading_and_binding_do_not_run_solver(monkeypatch: pytest.MonkeyPatch) -> None:
    bundle = _bundle()
    text = dumps_result_json(bundle)

    def forbidden_solver(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("solver must not run while handling a frozen result")

    monkeypatch.setattr(
        "jointbution.orchestration.r0.solve_rigid_planar_group",
        forbidden_solver,
    )
    monkeypatch.setattr(
        "jointbution.orchestration.r1.solve_scalar_stiffness_group",
        forbidden_solver,
    )
    mapping = bundle_to_mapping(bundle)
    assert mapping["format"] == "jointbution.result"
    loaded = loads_result_json(text)
    assert isinstance(loaded, R0AnalysisRun)
    assert bind_r0_result(bundle.request, loaded).run == bundle.run


def test_schema1_r0_result_remains_readable_without_solver(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bundle = _bundle()
    schema2 = json.loads(dumps_result_json(bundle))
    schema2["schema_version"] = 1
    stored = json.dumps(schema2)

    def forbidden_solver(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("solver must not run while reading a stored result")

    monkeypatch.setattr(
        "jointbution.orchestration.r0.solve_rigid_planar_group",
        forbidden_solver,
    )
    loaded = loads_result_json(stored)
    assert isinstance(loaded, R0AnalysisRun)
    assert loaded == bundle.run
    rewritten = dumps_result_json(bind_r0_result(bundle.request, loaded))
    assert json.loads(rewritten)["schema_version"] == 2


def test_r1_result_round_trip_is_byte_stable_and_preserves_a01(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bundle = solve_r1_bundle(make_r1_a01_document())
    first = dumps_result_json(bundle)
    payload = json.loads(first)
    assert payload["schema_version"] == 2
    assert payload["identity"]["method_id"] == "r1_scalar_stiffness"
    assert payload["identity"]["method_revision"] == "0.1"
    result = payload["result"]
    assert result["kind"] == "scalar_stiffness_group"
    assert list(result) == [
        "kind",
        "stiffness_center",
        "total_stiffness_n_per_mm",
        "polar_stiffness_n_mm",
        "reduced_load",
        "fasteners",
        "displacement",
        "strain_energy_n_mm",
        "generalized_external_work_n_mm",
        "diagnostics",
        "residuals",
    ]
    assert result["displacement"]["ux_at_stiffness_center_mm"] == pytest.approx(2.5)
    assert result["displacement"]["theta_z_rad"] == pytest.approx(0.0)
    assert result["strain_energy_n_mm"] == pytest.approx(12500.0)
    assert result["generalized_external_work_n_mm"] == pytest.approx(25000.0)
    assert result["diagnostics"]["numerical_rank"] == 3
    assert result["diagnostics"]["condition_number"] == pytest.approx(1.0)
    assert result["diagnostics"]["is_ill_conditioned"] is False
    assert result["diagnostics"]["rotation_determined"] is True
    assert isinstance(result["diagnostics"]["is_ill_conditioned"], bool)
    for item in result["fasteners"]:
        assert item["qx_n"] == pytest.approx(2500.0)
        assert list(item) == [
            "fastener_id",
            "x_mm",
            "y_mm",
            "stiffness_n_per_mm",
            "x_from_stiffness_center_mm",
            "y_from_stiffness_center_mm",
            "displacement_x_mm",
            "displacement_y_mm",
            "qx_n",
            "qy_n",
            "magnitude_n",
        ]

    def forbidden_solver(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("solver must not run while handling a frozen R1 result")

    monkeypatch.setattr(
        "jointbution.orchestration.r1.solve_scalar_stiffness_group",
        forbidden_solver,
    )
    loaded = loads_result_json(first)
    assert isinstance(loaded, R1AnalysisRun)
    rebound = bind_r1_result(bundle.request, loaded)
    second = dumps_result_json(rebound)
    assert first == second
    assert loaded == bundle.run


def test_r1_rank2_nulls_are_preserved() -> None:
    bundle = solve_r1_bundle(make_r1_rank2_document())
    text = dumps_result_json(bundle)
    payload = json.loads(text)
    result = payload["result"]
    assert result["displacement"]["theta_z_rad"] is None
    assert result["diagnostics"]["condition_number"] is None
    assert result["diagnostics"]["numerical_rank"] == 2
    assert result["diagnostics"]["rotation_determined"] is False
    assert result["diagnostics"]["is_ill_conditioned"] is False
    loaded = loads_result_json(text)
    assert isinstance(loaded, R1AnalysisRun)
    assert loaded.result.displacement.theta_z_rad is None
    assert loaded.result.diagnostics.condition_number is None
    assert "null" in text
    assert dumps_result_json(FrozenR1ResultBundle(request=bundle.request, run=loaded)) == text


def test_r1_result_tampering_and_wrong_kind_fail() -> None:
    bundle = solve_r1_bundle(make_r1_a01_document())
    payload = json.loads(dumps_result_json(bundle))
    result = payload["result"]
    assert isinstance(result, dict)
    result["strain_energy_n_mm"] = 1.0
    with pytest.raises(ResultHashMismatchError) as hash_error:
        loads_result_json(json.dumps(payload))
    assert hash_error.value.code == "RESULT_HASH_MISMATCH"

    payload = json.loads(dumps_result_json(bundle))
    identity = payload["identity"]
    assert isinstance(identity, dict)
    identity["method_id"] = "r0"
    with pytest.raises(InvalidResultEnvelopeError) as kind_error:
        loads_result_json(json.dumps(payload))
    assert kind_error.value.code == "INVALID_RESULT_KIND"

    payload = json.loads(dumps_result_json(bundle))
    result = payload["result"]
    assert isinstance(result, dict)
    result["kind"] = "rigid_planar_group"
    with pytest.raises(InvalidResultEnvelopeError) as wrong_kind:
        loads_result_json(json.dumps(payload))
    assert wrong_kind.value.code in {"INVALID_RESULT_KIND", "MISSING_FIELD"}

    payload = json.loads(dumps_result_json(bundle))
    result = payload["result"]
    assert isinstance(result, dict)
    diagnostics = result["diagnostics"]
    assert isinstance(diagnostics, dict)
    diagnostics["scaled_group_stiffness_n_per_mm"] = [[1.0, 0.0], [0.0, 1.0]]
    with pytest.raises(InvalidResultEnvelopeError) as shape_error:
        loads_result_json(json.dumps(payload))
    assert shape_error.value.code == "INVALID_VALUE"

    text = dumps_result_json(bundle).replace(
        '"total_stiffness_n_per_mm": 4000.0',
        '"total_stiffness_n_per_mm": NaN',
    )
    with pytest.raises(InvalidResultEnvelopeError) as nan_error:
        loads_result_json(text)
    assert nan_error.value.code == "INVALID_NUMBER"

    payload = json.loads(dumps_result_json(bundle))
    result = payload["result"]
    assert isinstance(result, dict)
    fasteners = result["fasteners"]
    assert isinstance(fasteners, list)
    first = fasteners[0]
    second = fasteners[1]
    assert isinstance(first, dict)
    assert isinstance(second, dict)
    second["fastener_id"] = first["fastener_id"]
    with pytest.raises(InvalidResultEnvelopeError) as duplicate_error:
        loads_result_json(json.dumps(payload))
    assert duplicate_error.value.code == "DUPLICATE_FASTENER_ID"

    payload = json.loads(dumps_result_json(bundle))
    result = payload["result"]
    assert isinstance(result, dict)
    result["unexpected"] = True
    with pytest.raises(InvalidResultEnvelopeError) as unknown:
        loads_result_json(json.dumps(payload))
    assert unknown.value.code == "UNKNOWN_FIELD"
