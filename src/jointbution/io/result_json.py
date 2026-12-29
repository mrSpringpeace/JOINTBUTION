"""Versioned, deterministic JSON adapter for frozen R0 and R1 result bundles.

Schema 1 R0 documents keep their original shape and hash rule. The serializer
always writes schema 2. Physics is never recomputed during serialization or
loading.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
from collections.abc import Mapping
from pathlib import Path

from jointbution.core import (
    LEGACY_R0_METHOD_ID,
    R0_METHOD_ID,
    R1_METHOD_ID,
)
from jointbution.core.results import (
    EquilibriumResiduals,
    FastenerForceResult,
    R1MatrixDiagnostics,
    ReducedPlanarLoad,
    RigidBodyDisplacement,
    RigidPlanarGroupResult,
    ScalarStiffnessFastenerResult,
    ScalarStiffnessGroupResult,
)
from jointbution.io.errors import (
    InvalidResultEnvelopeError,
    InvalidResultTargetError,
    ResultHashMismatchError,
    ResultJsonDecodeError,
    UnsupportedResultSchemaError,
)
from jointbution.orchestration import (
    FrozenR0ResultBundle,
    FrozenR1ResultBundle,
    FrozenResultBundle,
    R0AnalysisRun,
    R1AnalysisRun,
    bind_r0_result,
    bind_r1_result,
)

RESULT_FORMAT_ID = "jointbution.result"
RESULT_SCHEMA_VERSION = 2
RESULT_SCHEMA_VERSION_V1 = 1

ENVELOPE_KEYS = (
    "format",
    "schema_version",
    "application_version",
    "bundle_hash",
    "identity",
    "result",
)
IDENTITY_KEYS = (
    "project_id",
    "input_revision",
    "input_hash",
    "method_id",
    "method_revision",
)
R0_RESULT_KEYS = (
    "kind",
    "centroid",
    "total_weight",
    "j_w_mm2",
    "reduced_load",
    "fasteners",
    "residuals",
)
R1_RESULT_KEYS = (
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
)
CENTROID_KEYS = ("x_mm", "y_mm")
STIFFNESS_CENTER_KEYS = ("x_mm", "y_mm")
REDUCED_LOAD_KEYS = ("fx_n", "fy_n", "mz_origin_n_mm", "mz_centroid_n_mm")
R0_FASTENER_KEYS = (
    "fastener_id",
    "x_mm",
    "y_mm",
    "weight",
    "x_from_centroid_mm",
    "y_from_centroid_mm",
    "direct_qx_n",
    "direct_qy_n",
    "moment_qx_n",
    "moment_qy_n",
    "qx_n",
    "qy_n",
    "magnitude_n",
)
R1_FASTENER_KEYS = (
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
)
DISPLACEMENT_KEYS = (
    "ux_at_stiffness_center_mm",
    "uy_at_stiffness_center_mm",
    "theta_z_rad",
)
DIAGNOSTICS_KEYS = (
    "scaled_group_stiffness_n_per_mm",
    "reference_length_mm",
    "numerical_rank",
    "condition_number",
    "condition_warning_limit",
    "is_ill_conditioned",
    "rotation_determined",
)
RESIDUAL_KEYS = (
    "sum_qx_n",
    "sum_qy_n",
    "force_residual_fx_n",
    "force_residual_fy_n",
    "moment_residual_origin_n_mm",
    "moment_residual_centroid_n_mm",
    "relative_force_residual",
    "relative_moment_residual",
    "force_scale_n",
    "moment_scale_n_mm",
    "length_ref_mm",
)

_RESULT_KIND_R0 = "rigid_planar_group"
_RESULT_KIND_R1 = "scalar_stiffness_group"
_R0_METHOD_IDS = frozenset({R0_METHOD_ID, LEGACY_R0_METHOD_ID})
_JSON_SUFFIX = ".json"
_LOWER_HEX = frozenset("0123456789abcdef")

# Schema 1 used these names; keep aliases so the old hash rule stays obvious.
RESULT_KEYS = R0_RESULT_KEYS
FASTENER_KEYS = R0_FASTENER_KEYS


def _number(value: float) -> float:
    """Normalize signed zero and reject non-finite derived values."""

    if not math.isfinite(value):
        raise InvalidResultEnvelopeError("INVALID_NUMBER", "Result values must be finite.")
    return 0.0 if value == 0.0 else value


def _identity_mapping(run: R0AnalysisRun | R1AnalysisRun) -> dict[str, object]:
    return {
        "project_id": run.project_id,
        "input_revision": run.input_revision,
        "input_hash": run.input_hash,
        "method_id": run.method_id,
        "method_revision": run.method_revision,
    }


def _reduced_load_mapping(reduced: ReducedPlanarLoad) -> dict[str, object]:
    return {
        "fx_n": _number(reduced.fx_n),
        "fy_n": _number(reduced.fy_n),
        "mz_origin_n_mm": _number(reduced.mz_origin_n_mm),
        "mz_centroid_n_mm": _number(reduced.mz_centroid_n_mm),
    }


def _residuals_mapping(residuals: EquilibriumResiduals) -> dict[str, object]:
    return {
        "sum_qx_n": _number(residuals.sum_qx_n),
        "sum_qy_n": _number(residuals.sum_qy_n),
        "force_residual_fx_n": _number(residuals.force_residual_fx_n),
        "force_residual_fy_n": _number(residuals.force_residual_fy_n),
        "moment_residual_origin_n_mm": _number(residuals.moment_residual_origin_n_mm),
        "moment_residual_centroid_n_mm": _number(residuals.moment_residual_centroid_n_mm),
        "relative_force_residual": _number(residuals.relative_force_residual),
        "relative_moment_residual": _number(residuals.relative_moment_residual),
        "force_scale_n": _number(residuals.force_scale_n),
        "moment_scale_n_mm": _number(residuals.moment_scale_n_mm),
        "length_ref_mm": _number(residuals.length_ref_mm),
    }


def _r0_result_mapping(run: R0AnalysisRun) -> dict[str, object]:
    result = run.result
    return {
        "kind": _RESULT_KIND_R0,
        "centroid": {
            "x_mm": _number(result.centroid_x_mm),
            "y_mm": _number(result.centroid_y_mm),
        },
        "total_weight": _number(result.total_weight),
        "j_w_mm2": _number(result.j_w_mm2),
        "reduced_load": _reduced_load_mapping(result.reduced_load),
        "fasteners": [
            {
                "fastener_id": item.fastener_id,
                "x_mm": _number(item.x_mm),
                "y_mm": _number(item.y_mm),
                "weight": _number(item.weight),
                "x_from_centroid_mm": _number(item.x_from_centroid_mm),
                "y_from_centroid_mm": _number(item.y_from_centroid_mm),
                "direct_qx_n": _number(item.direct_qx_n),
                "direct_qy_n": _number(item.direct_qy_n),
                "moment_qx_n": _number(item.moment_qx_n),
                "moment_qy_n": _number(item.moment_qy_n),
                "qx_n": _number(item.qx_n),
                "qy_n": _number(item.qy_n),
                "magnitude_n": _number(item.magnitude_n),
            }
            for item in result.fasteners
        ],
        "residuals": _residuals_mapping(result.residuals),
    }


def _optional_number(value: float | None) -> float | None:
    if value is None:
        return None
    return _number(value)


def _r1_result_mapping(run: R1AnalysisRun) -> dict[str, object]:
    result = run.result
    matrix = result.diagnostics.scaled_group_stiffness_n_per_mm
    return {
        "kind": _RESULT_KIND_R1,
        "stiffness_center": {
            "x_mm": _number(result.stiffness_center_x_mm),
            "y_mm": _number(result.stiffness_center_y_mm),
        },
        "total_stiffness_n_per_mm": _number(result.total_stiffness_n_per_mm),
        "polar_stiffness_n_mm": _number(result.polar_stiffness_n_mm),
        "reduced_load": _reduced_load_mapping(result.reduced_load),
        "fasteners": [
            {
                "fastener_id": item.fastener_id,
                "x_mm": _number(item.x_mm),
                "y_mm": _number(item.y_mm),
                "stiffness_n_per_mm": _number(item.stiffness_n_per_mm),
                "x_from_stiffness_center_mm": _number(item.x_from_stiffness_center_mm),
                "y_from_stiffness_center_mm": _number(item.y_from_stiffness_center_mm),
                "displacement_x_mm": _number(item.displacement_x_mm),
                "displacement_y_mm": _number(item.displacement_y_mm),
                "qx_n": _number(item.qx_n),
                "qy_n": _number(item.qy_n),
                "magnitude_n": _number(item.magnitude_n),
            }
            for item in result.fasteners
        ],
        "displacement": {
            "ux_at_stiffness_center_mm": _number(
                result.displacement.ux_at_stiffness_center_mm
            ),
            "uy_at_stiffness_center_mm": _number(
                result.displacement.uy_at_stiffness_center_mm
            ),
            "theta_z_rad": _optional_number(result.displacement.theta_z_rad),
        },
        "strain_energy_n_mm": _number(result.strain_energy_n_mm),
        "generalized_external_work_n_mm": _number(result.generalized_external_work_n_mm),
        "diagnostics": {
            "scaled_group_stiffness_n_per_mm": [
                [_number(matrix[0][0]), _number(matrix[0][1]), _number(matrix[0][2])],
                [_number(matrix[1][0]), _number(matrix[1][1]), _number(matrix[1][2])],
                [_number(matrix[2][0]), _number(matrix[2][1]), _number(matrix[2][2])],
            ],
            "reference_length_mm": _number(result.diagnostics.reference_length_mm),
            "numerical_rank": result.diagnostics.numerical_rank,
            "condition_number": _optional_number(result.diagnostics.condition_number),
            "condition_warning_limit": _number(result.diagnostics.condition_warning_limit),
            "is_ill_conditioned": result.diagnostics.is_ill_conditioned,
            "rotation_determined": result.diagnostics.rotation_determined,
        },
        "residuals": _residuals_mapping(result.residuals),
    }


def _result_mapping_for_run(run: R0AnalysisRun | R1AnalysisRun) -> dict[str, object]:
    if isinstance(run, R0AnalysisRun):
        return _r0_result_mapping(run)
    return _r1_result_mapping(run)


def _canonical_bundle_hash(
    application_version: str,
    identity: Mapping[str, object],
    result: Mapping[str, object],
) -> str:
    payload = {
        "application_version": application_version,
        "identity": dict(identity),
        "result": dict(result),
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def bundle_to_mapping(bundle: FrozenResultBundle) -> dict[str, object]:
    """Map an identity-checked result without rerunning physics."""

    if isinstance(bundle, FrozenR0ResultBundle):
        run: R0AnalysisRun | R1AnalysisRun = bind_r0_result(bundle.request, bundle.run).run
    elif isinstance(bundle, FrozenR1ResultBundle):
        run = bind_r1_result(bundle.request, bundle.run).run
    else:
        raise InvalidResultEnvelopeError(
            "INVALID_RESULT_KIND",
            "Result bundle type is not a supported R0 or R1 bundle.",
        )
    identity = _identity_mapping(run)
    result = _result_mapping_for_run(run)
    return {
        "format": RESULT_FORMAT_ID,
        "schema_version": RESULT_SCHEMA_VERSION,
        "application_version": run.application_version,
        "bundle_hash": _canonical_bundle_hash(run.application_version, identity, result),
        "identity": identity,
        "result": result,
    }


def dumps_result_json(bundle: FrozenResultBundle) -> str:
    """Return stable UTF-8 JSON text with exactly one trailing newline."""

    return json.dumps(
        bundle_to_mapping(bundle),
        ensure_ascii=False,
        allow_nan=False,
        indent=2,
    ) + "\n"


def _require_mapping(value: object, label: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise InvalidResultEnvelopeError("INVALID_TYPE", f"{label} must be a JSON object.")
    if not all(isinstance(key, str) for key in value):
        raise InvalidResultEnvelopeError("INVALID_TYPE", f"{label} keys must be strings.")
    return value


def _require_exact_keys(
    data: Mapping[str, object], expected: tuple[str, ...], label: str
) -> None:
    missing = [key for key in expected if key not in data]
    extra = sorted(set(data) - set(expected))
    if missing:
        raise InvalidResultEnvelopeError(
            "MISSING_FIELD", f"{label} missing required field(s): {', '.join(missing)}."
        )
    if extra:
        raise InvalidResultEnvelopeError(
            "UNKNOWN_FIELD", f"{label} contains unknown field(s): {', '.join(extra)}."
        )


def _require_string(value: object, label: str) -> str:
    if not isinstance(value, str):
        raise InvalidResultEnvelopeError("INVALID_TYPE", f"{label} must be a string.")
    if not value or value != value.strip():
        raise InvalidResultEnvelopeError(
            "INVALID_VALUE", f"{label} must be non-empty and have no surrounding whitespace."
        )
    return value


def _require_int(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvalidResultEnvelopeError("INVALID_TYPE", f"{label} must be an integer.")
    return value


def _require_bool(value: object, label: str) -> bool:
    if not isinstance(value, bool):
        raise InvalidResultEnvelopeError("INVALID_TYPE", f"{label} must be a JSON boolean.")
    return value


def _require_number(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidResultEnvelopeError("INVALID_TYPE", f"{label} must be a JSON number.")
    number = float(value)
    if not math.isfinite(number):
        raise InvalidResultEnvelopeError("INVALID_NUMBER", f"{label} must be finite.")
    return 0.0 if number == 0.0 else number


def _require_number_or_null(value: object, label: str) -> float | None:
    if value is None:
        return None
    return _require_number(value, label)


def _require_positive_number(value: object, label: str) -> float:
    number = _require_number(value, label)
    if number <= 0.0:
        raise InvalidResultEnvelopeError("INVALID_VALUE", f"{label} must be > 0.")
    return number


def _require_non_negative_number(value: object, label: str) -> float:
    number = _require_number(value, label)
    if number < 0.0:
        raise InvalidResultEnvelopeError("INVALID_VALUE", f"{label} must be >= 0.")
    return number


def _require_hash(value: object, label: str) -> str:
    digest = _require_string(value, label)
    if len(digest) != 64 or any(char not in _LOWER_HEX for char in digest):
        raise InvalidResultEnvelopeError(
            "INVALID_HASH", f"{label} must be 64 lowercase hexadecimal characters."
        )
    return digest


def _require_list(value: object, label: str) -> list[object]:
    if not isinstance(value, list):
        raise InvalidResultEnvelopeError("INVALID_TYPE", f"{label} must be a JSON array.")
    return value


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise InvalidResultEnvelopeError(
                "DUPLICATE_KEY", f"JSON object contains duplicate key {key!r}."
            )
        result[key] = value
    return result


def _reject_nonfinite_constant(token: str) -> object:
    raise InvalidResultEnvelopeError(
        "INVALID_NUMBER", f"Non-finite JSON number {token!r} is not allowed."
    )


def _parse_identity(
    identity_value: object,
) -> tuple[str, int, str, str, str]:
    identity = _require_mapping(identity_value, "identity")
    _require_exact_keys(identity, IDENTITY_KEYS, "identity")
    project_id = _require_string(identity["project_id"], "identity.project_id")
    input_revision = _require_int(identity["input_revision"], "identity.input_revision")
    if input_revision < 0:
        raise InvalidResultEnvelopeError(
            "INVALID_VALUE", "identity.input_revision must be >= 0."
        )
    input_hash = _require_hash(identity["input_hash"], "identity.input_hash")
    method_id = _require_string(identity["method_id"], "identity.method_id")
    method_revision = _require_string(identity["method_revision"], "identity.method_revision")
    return project_id, input_revision, input_hash, method_id, method_revision


def _parse_reduced_load(value: object) -> ReducedPlanarLoad:
    reduced = _require_mapping(value, "result.reduced_load")
    _require_exact_keys(reduced, REDUCED_LOAD_KEYS, "result.reduced_load")
    return ReducedPlanarLoad(
        fx_n=_require_number(reduced["fx_n"], "result.reduced_load.fx_n"),
        fy_n=_require_number(reduced["fy_n"], "result.reduced_load.fy_n"),
        mz_origin_n_mm=_require_number(
            reduced["mz_origin_n_mm"], "result.reduced_load.mz_origin_n_mm"
        ),
        mz_centroid_n_mm=_require_number(
            reduced["mz_centroid_n_mm"], "result.reduced_load.mz_centroid_n_mm"
        ),
    )


def _parse_residuals(value: object) -> EquilibriumResiduals:
    residuals = _require_mapping(value, "result.residuals")
    _require_exact_keys(residuals, RESIDUAL_KEYS, "result.residuals")
    force_scale = _require_non_negative_number(
        residuals["force_scale_n"], "result.residuals.force_scale_n"
    )
    moment_scale = _require_non_negative_number(
        residuals["moment_scale_n_mm"], "result.residuals.moment_scale_n_mm"
    )
    length_ref = _require_non_negative_number(
        residuals["length_ref_mm"], "result.residuals.length_ref_mm"
    )
    return EquilibriumResiduals(
        sum_qx_n=_require_number(residuals["sum_qx_n"], "result.residuals.sum_qx_n"),
        sum_qy_n=_require_number(residuals["sum_qy_n"], "result.residuals.sum_qy_n"),
        force_residual_fx_n=_require_number(
            residuals["force_residual_fx_n"], "result.residuals.force_residual_fx_n"
        ),
        force_residual_fy_n=_require_number(
            residuals["force_residual_fy_n"], "result.residuals.force_residual_fy_n"
        ),
        moment_residual_origin_n_mm=_require_number(
            residuals["moment_residual_origin_n_mm"],
            "result.residuals.moment_residual_origin_n_mm",
        ),
        moment_residual_centroid_n_mm=_require_number(
            residuals["moment_residual_centroid_n_mm"],
            "result.residuals.moment_residual_centroid_n_mm",
        ),
        relative_force_residual=_require_number(
            residuals["relative_force_residual"],
            "result.residuals.relative_force_residual",
        ),
        relative_moment_residual=_require_number(
            residuals["relative_moment_residual"],
            "result.residuals.relative_moment_residual",
        ),
        force_scale_n=force_scale,
        moment_scale_n_mm=moment_scale,
        length_ref_mm=length_ref,
    )


def _require_unique_fastener_ids(fastener_ids: tuple[str, ...]) -> None:
    if len(set(fastener_ids)) != len(fastener_ids):
        raise InvalidResultEnvelopeError(
            "DUPLICATE_FASTENER_ID", "result.fasteners contains duplicate fastener_id values."
        )


def _parse_r0_fastener(value: object, index: int) -> FastenerForceResult:
    label = f"result.fasteners[{index}]"
    data = _require_mapping(value, label)
    _require_exact_keys(data, R0_FASTENER_KEYS, label)
    weight = _require_positive_number(data["weight"], f"{label}.weight")
    magnitude = _require_non_negative_number(data["magnitude_n"], f"{label}.magnitude_n")
    return FastenerForceResult(
        fastener_id=_require_string(data["fastener_id"], f"{label}.fastener_id"),
        x_mm=_require_number(data["x_mm"], f"{label}.x_mm"),
        y_mm=_require_number(data["y_mm"], f"{label}.y_mm"),
        weight=weight,
        x_from_centroid_mm=_require_number(
            data["x_from_centroid_mm"], f"{label}.x_from_centroid_mm"
        ),
        y_from_centroid_mm=_require_number(
            data["y_from_centroid_mm"], f"{label}.y_from_centroid_mm"
        ),
        direct_qx_n=_require_number(data["direct_qx_n"], f"{label}.direct_qx_n"),
        direct_qy_n=_require_number(data["direct_qy_n"], f"{label}.direct_qy_n"),
        moment_qx_n=_require_number(data["moment_qx_n"], f"{label}.moment_qx_n"),
        moment_qy_n=_require_number(data["moment_qy_n"], f"{label}.moment_qy_n"),
        qx_n=_require_number(data["qx_n"], f"{label}.qx_n"),
        qy_n=_require_number(data["qy_n"], f"{label}.qy_n"),
        magnitude_n=magnitude,
    )


def _parse_r1_fastener(value: object, index: int) -> ScalarStiffnessFastenerResult:
    label = f"result.fasteners[{index}]"
    data = _require_mapping(value, label)
    _require_exact_keys(data, R1_FASTENER_KEYS, label)
    stiffness = _require_positive_number(
        data["stiffness_n_per_mm"], f"{label}.stiffness_n_per_mm"
    )
    magnitude = _require_non_negative_number(data["magnitude_n"], f"{label}.magnitude_n")
    return ScalarStiffnessFastenerResult(
        fastener_id=_require_string(data["fastener_id"], f"{label}.fastener_id"),
        x_mm=_require_number(data["x_mm"], f"{label}.x_mm"),
        y_mm=_require_number(data["y_mm"], f"{label}.y_mm"),
        stiffness_n_per_mm=stiffness,
        x_from_stiffness_center_mm=_require_number(
            data["x_from_stiffness_center_mm"], f"{label}.x_from_stiffness_center_mm"
        ),
        y_from_stiffness_center_mm=_require_number(
            data["y_from_stiffness_center_mm"], f"{label}.y_from_stiffness_center_mm"
        ),
        displacement_x_mm=_require_number(
            data["displacement_x_mm"], f"{label}.displacement_x_mm"
        ),
        displacement_y_mm=_require_number(
            data["displacement_y_mm"], f"{label}.displacement_y_mm"
        ),
        qx_n=_require_number(data["qx_n"], f"{label}.qx_n"),
        qy_n=_require_number(data["qy_n"], f"{label}.qy_n"),
        magnitude_n=magnitude,
    )


def _parse_fastener_list(
    value: object,
) -> list[object]:
    fastener_values = _require_list(value, "result.fasteners")
    if not fastener_values:
        raise InvalidResultEnvelopeError("INVALID_VALUE", "result.fasteners must not be empty.")
    return fastener_values


def _require_kind_matches_method(kind: str, method_id: str) -> None:
    if kind == _RESULT_KIND_R0 and method_id in _R0_METHOD_IDS:
        return
    if kind == _RESULT_KIND_R1 and method_id == R1_METHOD_ID:
        return
    raise InvalidResultEnvelopeError(
        "INVALID_RESULT_KIND",
        f"Result kind {kind!r} does not match method identity {method_id!r}.",
    )


def _parse_3x3_matrix(
    value: object, label: str
) -> tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]:
    rows = _require_list(value, label)
    if len(rows) != 3:
        raise InvalidResultEnvelopeError(
            "INVALID_VALUE", f"{label} must be a 3x3 array."
        )
    parsed: list[tuple[float, float, float]] = []
    for row_index, row_value in enumerate(rows):
        row_label = f"{label}[{row_index}]"
        row = _require_list(row_value, row_label)
        if len(row) != 3:
            raise InvalidResultEnvelopeError(
                "INVALID_VALUE", f"{label} must be a 3x3 array."
            )
        parsed.append(
            (
                _require_number(row[0], f"{row_label}[0]"),
                _require_number(row[1], f"{row_label}[1]"),
                _require_number(row[2], f"{row_label}[2]"),
            )
        )
    return (parsed[0], parsed[1], parsed[2])


def _r0_run_from_result(
    *,
    application_version: str,
    project_id: str,
    input_revision: int,
    input_hash: str,
    method_id: str,
    method_revision: str,
    result_data: Mapping[str, object],
) -> R0AnalysisRun:
    _require_exact_keys(result_data, R0_RESULT_KEYS, "result")
    kind = _require_string(result_data["kind"], "result.kind")
    if kind != _RESULT_KIND_R0:
        raise InvalidResultEnvelopeError(
            "INVALID_RESULT_KIND", f"Expected result kind {_RESULT_KIND_R0!r}; got {kind!r}."
        )
    _require_kind_matches_method(kind, method_id)
    centroid = _require_mapping(result_data["centroid"], "result.centroid")
    _require_exact_keys(centroid, CENTROID_KEYS, "result.centroid")
    fastener_values = _parse_fastener_list(result_data["fasteners"])
    fasteners = tuple(
        _parse_r0_fastener(value, index) for index, value in enumerate(fastener_values)
    )
    _require_unique_fastener_ids(tuple(item.fastener_id for item in fasteners))
    total_weight = _require_positive_number(result_data["total_weight"], "result.total_weight")
    j_w_mm2 = _require_non_negative_number(result_data["j_w_mm2"], "result.j_w_mm2")
    result = RigidPlanarGroupResult(
        method_id=method_id,
        method_revision=method_revision,
        fasteners=fasteners,
        centroid_x_mm=_require_number(centroid["x_mm"], "result.centroid.x_mm"),
        centroid_y_mm=_require_number(centroid["y_mm"], "result.centroid.y_mm"),
        total_weight=total_weight,
        j_w_mm2=j_w_mm2,
        reduced_load=_parse_reduced_load(result_data["reduced_load"]),
        residuals=_parse_residuals(result_data["residuals"]),
    )
    return R0AnalysisRun(
        application_version=application_version,
        project_id=project_id,
        input_revision=input_revision,
        input_hash=input_hash,
        method_id=method_id,
        method_revision=method_revision,
        result=result,
    )


def _r1_run_from_result(
    *,
    application_version: str,
    project_id: str,
    input_revision: int,
    input_hash: str,
    method_id: str,
    method_revision: str,
    result_data: Mapping[str, object],
) -> R1AnalysisRun:
    _require_exact_keys(result_data, R1_RESULT_KEYS, "result")
    kind = _require_string(result_data["kind"], "result.kind")
    if kind != _RESULT_KIND_R1:
        raise InvalidResultEnvelopeError(
            "INVALID_RESULT_KIND", f"Expected result kind {_RESULT_KIND_R1!r}; got {kind!r}."
        )
    _require_kind_matches_method(kind, method_id)
    centre = _require_mapping(result_data["stiffness_center"], "result.stiffness_center")
    _require_exact_keys(centre, STIFFNESS_CENTER_KEYS, "result.stiffness_center")
    displacement = _require_mapping(result_data["displacement"], "result.displacement")
    _require_exact_keys(displacement, DISPLACEMENT_KEYS, "result.displacement")
    diagnostics = _require_mapping(result_data["diagnostics"], "result.diagnostics")
    _require_exact_keys(diagnostics, DIAGNOSTICS_KEYS, "result.diagnostics")
    fastener_values = _parse_fastener_list(result_data["fasteners"])
    fasteners = tuple(
        _parse_r1_fastener(value, index) for index, value in enumerate(fastener_values)
    )
    _require_unique_fastener_ids(tuple(item.fastener_id for item in fasteners))
    numerical_rank = _require_int(
        diagnostics["numerical_rank"], "result.diagnostics.numerical_rank"
    )
    if numerical_rank < 0 or numerical_rank > 3:
        raise InvalidResultEnvelopeError(
            "INVALID_VALUE", "result.diagnostics.numerical_rank must be between 0 and 3."
        )
    result = ScalarStiffnessGroupResult(
        method_id=method_id,
        method_revision=method_revision,
        fasteners=fasteners,
        stiffness_center_x_mm=_require_number(
            centre["x_mm"], "result.stiffness_center.x_mm"
        ),
        stiffness_center_y_mm=_require_number(
            centre["y_mm"], "result.stiffness_center.y_mm"
        ),
        total_stiffness_n_per_mm=_require_positive_number(
            result_data["total_stiffness_n_per_mm"], "result.total_stiffness_n_per_mm"
        ),
        polar_stiffness_n_mm=_require_non_negative_number(
            result_data["polar_stiffness_n_mm"], "result.polar_stiffness_n_mm"
        ),
        reduced_load=_parse_reduced_load(result_data["reduced_load"]),
        displacement=RigidBodyDisplacement(
            ux_at_stiffness_center_mm=_require_number(
                displacement["ux_at_stiffness_center_mm"],
                "result.displacement.ux_at_stiffness_center_mm",
            ),
            uy_at_stiffness_center_mm=_require_number(
                displacement["uy_at_stiffness_center_mm"],
                "result.displacement.uy_at_stiffness_center_mm",
            ),
            theta_z_rad=_require_number_or_null(
                displacement["theta_z_rad"], "result.displacement.theta_z_rad"
            ),
        ),
        strain_energy_n_mm=_require_non_negative_number(
            result_data["strain_energy_n_mm"], "result.strain_energy_n_mm"
        ),
        generalized_external_work_n_mm=_require_number(
            result_data["generalized_external_work_n_mm"],
            "result.generalized_external_work_n_mm",
        ),
        diagnostics=R1MatrixDiagnostics(
            scaled_group_stiffness_n_per_mm=_parse_3x3_matrix(
                diagnostics["scaled_group_stiffness_n_per_mm"],
                "result.diagnostics.scaled_group_stiffness_n_per_mm",
            ),
            reference_length_mm=_require_positive_number(
                diagnostics["reference_length_mm"],
                "result.diagnostics.reference_length_mm",
            ),
            numerical_rank=numerical_rank,
            condition_number=_require_number_or_null(
                diagnostics["condition_number"], "result.diagnostics.condition_number"
            ),
            condition_warning_limit=_require_positive_number(
                diagnostics["condition_warning_limit"],
                "result.diagnostics.condition_warning_limit",
            ),
            is_ill_conditioned=_require_bool(
                diagnostics["is_ill_conditioned"],
                "result.diagnostics.is_ill_conditioned",
            ),
            rotation_determined=_require_bool(
                diagnostics["rotation_determined"],
                "result.diagnostics.rotation_determined",
            ),
        ),
        residuals=_parse_residuals(result_data["residuals"]),
    )
    return R1AnalysisRun(
        application_version=application_version,
        project_id=project_id,
        input_revision=input_revision,
        input_hash=input_hash,
        method_id=method_id,
        method_revision=method_revision,
        result=result,
    )


def _verify_bundle_hash(
    stored_bundle_hash: str,
    run: R0AnalysisRun | R1AnalysisRun,
) -> None:
    expected_bundle_hash = _canonical_bundle_hash(
        run.application_version,
        _identity_mapping(run),
        _result_mapping_for_run(run),
    )
    if stored_bundle_hash != expected_bundle_hash:
        raise ResultHashMismatchError(
            "RESULT_HASH_MISMATCH", "Stored bundle_hash does not match the result payload."
        )


def _run_from_mapping(root_value: object) -> R0AnalysisRun | R1AnalysisRun:
    root = _require_mapping(root_value, "result envelope")
    for key in ("format", "schema_version"):
        if key not in root:
            raise InvalidResultEnvelopeError(
                "MISSING_FIELD", f"result envelope missing required field: {key}."
            )
    format_id = _require_string(root["format"], "format")
    if format_id != RESULT_FORMAT_ID:
        raise InvalidResultEnvelopeError(
            "INVALID_RESULT_FORMAT",
            f"Expected result format {RESULT_FORMAT_ID!r}; got {format_id!r}.",
        )
    schema_version = _require_int(root["schema_version"], "schema_version")
    if schema_version not in {RESULT_SCHEMA_VERSION_V1, RESULT_SCHEMA_VERSION}:
        raise UnsupportedResultSchemaError(
            "UNSUPPORTED_RESULT_SCHEMA_VERSION",
            (
                f"Result schema version {schema_version} is not supported; "
                f"expected {RESULT_SCHEMA_VERSION_V1} or {RESULT_SCHEMA_VERSION}."
            ),
        )
    _require_exact_keys(root, ENVELOPE_KEYS, "result envelope")

    application_version = _require_string(root["application_version"], "application_version")
    stored_bundle_hash = _require_hash(root["bundle_hash"], "bundle_hash")
    project_id, input_revision, input_hash, method_id, method_revision = _parse_identity(
        root["identity"]
    )
    result_data = _require_mapping(root["result"], "result")
    if "kind" not in result_data:
        raise InvalidResultEnvelopeError(
            "MISSING_FIELD", "result missing required field(s): kind."
        )
    kind = _require_string(result_data["kind"], "result.kind")
    if schema_version == RESULT_SCHEMA_VERSION_V1:
        if kind != _RESULT_KIND_R0:
            raise InvalidResultEnvelopeError(
                "INVALID_RESULT_KIND",
                f"Expected result kind {_RESULT_KIND_R0!r}; got {kind!r}.",
            )
        run: R0AnalysisRun | R1AnalysisRun = _r0_run_from_result(
            application_version=application_version,
            project_id=project_id,
            input_revision=input_revision,
            input_hash=input_hash,
            method_id=method_id,
            method_revision=method_revision,
            result_data=result_data,
        )
    elif kind == _RESULT_KIND_R0:
        run = _r0_run_from_result(
            application_version=application_version,
            project_id=project_id,
            input_revision=input_revision,
            input_hash=input_hash,
            method_id=method_id,
            method_revision=method_revision,
            result_data=result_data,
        )
    elif kind == _RESULT_KIND_R1:
        run = _r1_run_from_result(
            application_version=application_version,
            project_id=project_id,
            input_revision=input_revision,
            input_hash=input_hash,
            method_id=method_id,
            method_revision=method_revision,
            result_data=result_data,
        )
    else:
        raise InvalidResultEnvelopeError(
            "INVALID_RESULT_KIND",
            (
                f"Expected result kind {_RESULT_KIND_R0!r} or {_RESULT_KIND_R1!r}; "
                f"got {kind!r}."
            ),
        )
    _verify_bundle_hash(stored_bundle_hash, run)
    return run


def loads_result_json(text: str) -> R0AnalysisRun | R1AnalysisRun:
    """Parse and validate one versioned result JSON document."""

    if text.startswith("\ufeff"):
        raise ResultJsonDecodeError("INVALID_ENCODING", "Result JSON must not contain a BOM.")
    try:
        payload: object = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_nonfinite_constant,
        )
    except json.JSONDecodeError as exc:
        raise ResultJsonDecodeError(
            "INVALID_JSON", f"Result document is not valid JSON: {exc.msg}."
        ) from exc
    return _run_from_mapping(payload)


def load_result_json(path: Path) -> R0AnalysisRun | R1AnalysisRun:
    """Load one BOM-free UTF-8 result JSON file."""

    if path.suffix.lower() != _JSON_SUFFIX:
        raise InvalidResultTargetError(
            "INVALID_RESULT_TARGET_SUFFIX", "Standalone results must use the .json suffix."
        )
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ResultJsonDecodeError(
            "RESULT_IO_ERROR", f"Cannot read result JSON: {exc.strerror}."
        ) from exc
    if raw.startswith(b"\xef\xbb\xbf"):
        raise ResultJsonDecodeError("INVALID_ENCODING", "Result JSON must not contain a BOM.")
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise ResultJsonDecodeError(
            "INVALID_ENCODING", "Result document is not valid UTF-8."
        ) from exc
    return loads_result_json(text)


def save_result_json(path: Path, bundle: FrozenResultBundle) -> None:
    """Atomically save one standalone result JSON file."""

    if path.suffix.lower() != _JSON_SUFFIX:
        raise InvalidResultTargetError(
            "INVALID_RESULT_TARGET_SUFFIX", "Standalone results must use the .json suffix."
        )
    if not path.parent.is_dir():
        raise InvalidResultTargetError(
            "INVALID_RESULT_TARGET", "Result target parent directory does not exist."
        )
    text = dumps_result_json(bundle)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
            temporary_path = Path(handle.name)
        os.replace(temporary_path, path)
    except OSError as exc:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise ResultJsonDecodeError(
            "RESULT_IO_ERROR", f"Cannot save result JSON: {exc.strerror}."
        ) from exc
