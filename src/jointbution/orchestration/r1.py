"""Validate, freeze and solve a complete authored R1 project."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from jointbution import __version__ as APPLICATION_VERSION
from jointbution.core import (
    R1_METHOD_ID,
    R1_METHOD_REVISION,
    DomainError,
    FreeMoment,
    PlanarForce,
    ProjectDocument,
    Quantity,
    ScalarStiffnessFastener,
    ScalarStiffnessGroupInput,
    ScalarStiffnessGroupResult,
    solve_scalar_stiffness_group,
)
from jointbution.orchestration.canonical import (
    canonical_forces,
    canonical_free_moments,
    canonical_quantity,
)
from jointbution.orchestration.errors import ResultIdentityError


class R1OrchestrationError(DomainError):
    """The authored project cannot be frozen for the selected R1 method."""


class R1ResultIdentityError(ResultIdentityError):
    """A derived result does not belong to the supplied frozen request."""


@dataclass(frozen=True, slots=True)
class FrozenR1Request:
    """Canonical, deterministic and immutable request for the R1 solver."""

    project_id: str
    input_revision: int
    input_hash: str
    method_id: str
    method_revision: str
    fasteners: tuple[ScalarStiffnessFastener, ...]
    forces: tuple[PlanarForce, ...]
    free_moments: tuple[FreeMoment, ...]


@dataclass(frozen=True, slots=True)
class R1AnalysisRun:
    """One deterministic R1 result tied to its frozen input identity."""

    application_version: str
    project_id: str
    input_revision: int
    input_hash: str
    method_id: str
    method_revision: str
    result: ScalarStiffnessGroupResult


@dataclass(frozen=True, slots=True)
class FrozenR1ResultBundle:
    """A frozen request and its identity-matched derived result."""

    request: FrozenR1Request
    run: R1AnalysisRun


_SUPPORTED_R1_METHODS = frozenset({(R1_METHOD_ID, R1_METHOD_REVISION)})


def _require_supported_method(document: ProjectDocument) -> None:
    settings = document.analysis_settings
    identity = (settings.method_id, settings.method_revision)
    if identity not in _SUPPORTED_R1_METHODS:
        raise R1OrchestrationError(
            "UNSUPPORTED_METHOD",
            (
                f"Unsupported method {settings.method_id!r} revision "
                f"{settings.method_revision!r}; expected {R1_METHOD_ID!r} "
                f"revision {R1_METHOD_REVISION!r}."
            ),
        )


def _canonical_stiffness(
    fastener_id: str,
    stiffness: Quantity | None,
) -> tuple[float, dict[str, object]]:
    if stiffness is None:
        raise R1OrchestrationError(
            "MISSING_STIFFNESS",
            (
                f"fastener {fastener_id}.scalar_stiffness is required for "
                f"{R1_METHOD_ID!r}; relative_weight is not a substitute."
            ),
        )
    label = f"fastener {fastener_id}.scalar_stiffness"
    canonical = canonical_quantity(stiffness, "N/mm", label, R1OrchestrationError)
    if canonical.value <= 0.0:
        raise R1OrchestrationError(
            "NON_POSITIVE_STIFFNESS",
            f"{label} must be finite and strictly positive after conversion to 'N/mm'.",
        )
    return canonical.value, canonical.hash_mapping


def _build_canonical_request(
    document: ProjectDocument,
) -> tuple[
    tuple[ScalarStiffnessFastener, ...],
    tuple[PlanarForce, ...],
    tuple[FreeMoment, ...],
    dict[str, object],
]:
    _require_supported_method(document)
    fasteners: list[ScalarStiffnessFastener] = []
    hash_fasteners: list[dict[str, object]] = []

    for fastener_def in sorted(
        document.analysis_input.fasteners,
        key=lambda item: item.fastener_id,
    ):
        x = canonical_quantity(
            fastener_def.x,
            "mm",
            f"fastener {fastener_def.fastener_id}.x",
            R1OrchestrationError,
        )
        y = canonical_quantity(
            fastener_def.y,
            "mm",
            f"fastener {fastener_def.fastener_id}.y",
            R1OrchestrationError,
        )
        stiffness_n_per_mm, stiffness_hash = _canonical_stiffness(
            fastener_def.fastener_id,
            fastener_def.scalar_stiffness,
        )
        fasteners.append(
            ScalarStiffnessFastener(
                fastener_id=fastener_def.fastener_id,
                x_mm=x.value,
                y_mm=y.value,
                stiffness_n_per_mm=stiffness_n_per_mm,
            )
        )
        hash_fasteners.append(
            {
                "fastener_id": fastener_def.fastener_id,
                "x": x.hash_mapping,
                "y": y.hash_mapping,
                "scalar_stiffness": stiffness_hash,
            }
        )

    forces, hash_forces = canonical_forces(
        document.analysis_input.forces,
        R1OrchestrationError,
    )
    free_moments, hash_moments = canonical_free_moments(
        document.analysis_input.free_moments,
        R1OrchestrationError,
    )
    hash_payload: dict[str, object] = {
        "method_id": document.analysis_settings.method_id,
        "method_revision": document.analysis_settings.method_revision,
        "fasteners": hash_fasteners,
        "forces": hash_forces,
        "free_moments": hash_moments,
    }
    return tuple(fasteners), forces, free_moments, hash_payload


def validate_r1_document(document: ProjectDocument) -> None:
    """Validate method support and all R1 unit dimensions without running physics."""

    _build_canonical_request(document)


def freeze_r1_request(document: ProjectDocument) -> FrozenR1Request:
    """Convert authored quantities to canonical solver values and compute identity."""

    fasteners, forces, free_moments, hash_payload = _build_canonical_request(document)
    canonical_json = json.dumps(
        hash_payload,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return FrozenR1Request(
        project_id=document.project.project_id,
        input_revision=document.input_revision,
        input_hash=hashlib.sha256(canonical_json).hexdigest(),
        method_id=document.analysis_settings.method_id,
        method_revision=document.analysis_settings.method_revision,
        fasteners=fasteners,
        forces=forces,
        free_moments=free_moments,
    )


def solve_r1_request(request: FrozenR1Request) -> R1AnalysisRun:
    """Run the pure R1 solver for an already frozen request."""

    result = solve_scalar_stiffness_group(
        ScalarStiffnessGroupInput(
            fasteners=request.fasteners,
            forces=request.forces,
            free_moments=request.free_moments,
        )
    )
    return R1AnalysisRun(
        application_version=APPLICATION_VERSION,
        project_id=request.project_id,
        input_revision=request.input_revision,
        input_hash=request.input_hash,
        method_id=request.method_id,
        method_revision=request.method_revision,
        result=result,
    )


def bind_r1_result(
    request: FrozenR1Request,
    run: R1AnalysisRun,
) -> FrozenR1ResultBundle:
    """Bind an existing result to its exact request or reject it as stale/foreign."""

    mismatches = tuple(
        field
        for field in (
            "project_id",
            "input_revision",
            "input_hash",
            "method_id",
            "method_revision",
        )
        if getattr(request, field) != getattr(run, field)
    )
    if mismatches:
        raise R1ResultIdentityError(
            "RESULT_IDENTITY_MISMATCH",
            "Result identity does not match request field(s): " + ", ".join(mismatches) + ".",
        )
    if (
        run.result.method_id != run.method_id
        or run.result.method_revision != run.method_revision
    ):
        raise R1ResultIdentityError(
            "RESULT_IDENTITY_MISMATCH",
            "Result payload method identity does not match the analysis run.",
        )
    return FrozenR1ResultBundle(request=request, run=run)


def solve_r1_document(document: ProjectDocument) -> R1AnalysisRun:
    """Freeze and solve a complete authored R1 project."""

    return solve_r1_request(freeze_r1_request(document))


def solve_r1_bundle(document: ProjectDocument) -> FrozenR1ResultBundle:
    """Freeze once, solve once, and return an identity-checked result bundle."""

    request = freeze_r1_request(document)
    return bind_r1_result(request, solve_r1_request(request))
