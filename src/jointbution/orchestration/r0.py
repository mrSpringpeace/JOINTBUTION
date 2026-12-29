"""Validate, freeze and solve a complete authored R0 project."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, replace

from jointbution import __version__ as APPLICATION_VERSION
from jointbution.core import (
    LEGACY_R0_METHOD_ID,
    LEGACY_R0_METHOD_REVISION,
    R0_METHOD_ID,
    R0_METHOD_REVISION,
    DomainError,
    FastenerPoint,
    FreeMoment,
    PlanarForce,
    ProjectDocument,
    RigidPlanarGroupInput,
    RigidPlanarGroupResult,
    solve_rigid_planar_group,
)
from jointbution.orchestration.canonical import (
    canonical_forces,
    canonical_free_moments,
    canonical_quantity,
)
from jointbution.orchestration.errors import ResultIdentityError


class R0OrchestrationError(DomainError):
    """The authored project cannot be frozen for the selected R0 method."""


class R0ResultIdentityError(ResultIdentityError):
    """A derived result does not belong to the supplied frozen request."""


@dataclass(frozen=True, slots=True)
class FrozenR0Request:
    """Canonical, deterministic and immutable request for the R0 solver."""

    project_id: str
    input_revision: int
    input_hash: str
    method_id: str
    method_revision: str
    fasteners: tuple[FastenerPoint, ...]
    forces: tuple[PlanarForce, ...]
    free_moments: tuple[FreeMoment, ...]


@dataclass(frozen=True, slots=True)
class R0AnalysisRun:
    """One deterministic R0 result tied to its frozen input identity."""

    application_version: str
    project_id: str
    input_revision: int
    input_hash: str
    method_id: str
    method_revision: str
    result: RigidPlanarGroupResult


@dataclass(frozen=True, slots=True)
class FrozenR0ResultBundle:
    """A frozen request and its identity-matched derived result."""

    request: FrozenR0Request
    run: R0AnalysisRun


_SUPPORTED_R0_METHODS = frozenset(
    {
        (R0_METHOD_ID, R0_METHOD_REVISION),
        (LEGACY_R0_METHOD_ID, LEGACY_R0_METHOD_REVISION),
    }
)


def _require_supported_method(document: ProjectDocument) -> None:
    settings = document.analysis_settings
    identity = (settings.method_id, settings.method_revision)
    if identity not in _SUPPORTED_R0_METHODS:
        raise R0OrchestrationError(
            "UNSUPPORTED_METHOD",
            (
                f"Unsupported method {settings.method_id!r} revision "
                f"{settings.method_revision!r}; expected {R0_METHOD_ID!r} "
                f"revision {R0_METHOD_REVISION!r} or {LEGACY_R0_METHOD_ID!r} "
                f"revision {LEGACY_R0_METHOD_REVISION!r}."
            ),
        )
    if identity == (LEGACY_R0_METHOD_ID, LEGACY_R0_METHOD_REVISION):
        if document.legacy_import is None:
            raise R0OrchestrationError(
                "MISSING_LEGACY_IMPORT",
                (
                    "Method legacy_spoj_sample_area_v1 revision 0.1 requires a "
                    "legacy_import snapshot; an authored project cannot claim "
                    "that method identity."
                ),
            )


def _build_canonical_request(
    document: ProjectDocument,
) -> tuple[
    tuple[FastenerPoint, ...],
    tuple[PlanarForce, ...],
    tuple[FreeMoment, ...],
    dict[str, object],
]:
    _require_supported_method(document)
    fasteners: list[FastenerPoint] = []
    hash_fasteners: list[dict[str, object]] = []

    for fastener_def in sorted(
        document.analysis_input.fasteners,
        key=lambda item: item.fastener_id,
    ):
        x = canonical_quantity(
            fastener_def.x,
            "mm",
            f"fastener {fastener_def.fastener_id}.x",
            R0OrchestrationError,
        )
        y = canonical_quantity(
            fastener_def.y,
            "mm",
            f"fastener {fastener_def.fastener_id}.y",
            R0OrchestrationError,
        )
        weight = canonical_quantity(
            fastener_def.relative_weight,
            "dimensionless",
            f"fastener {fastener_def.fastener_id}.relative_weight",
            R0OrchestrationError,
        )
        fasteners.append(
            FastenerPoint(
                fastener_id=fastener_def.fastener_id,
                x_mm=x.value,
                y_mm=y.value,
                weight=weight.value,
            )
        )
        hash_fasteners.append(
            {
                "fastener_id": fastener_def.fastener_id,
                "x": x.hash_mapping,
                "y": y.hash_mapping,
                "relative_weight": weight.hash_mapping,
            }
        )

    forces, hash_forces = canonical_forces(
        document.analysis_input.forces,
        R0OrchestrationError,
    )
    free_moments, hash_moments = canonical_free_moments(
        document.analysis_input.free_moments,
        R0OrchestrationError,
    )
    hash_payload: dict[str, object] = {
        "method_id": document.analysis_settings.method_id,
        "method_revision": document.analysis_settings.method_revision,
        "fasteners": hash_fasteners,
        "forces": hash_forces,
        "free_moments": hash_moments,
    }
    return tuple(fasteners), forces, free_moments, hash_payload


def validate_r0_document(document: ProjectDocument) -> None:
    """Validate method support and all unit dimensions without running physics."""

    _build_canonical_request(document)


def freeze_r0_request(document: ProjectDocument) -> FrozenR0Request:
    """Convert authored quantities to canonical solver values and compute identity."""

    fasteners, forces, free_moments, hash_payload = _build_canonical_request(document)
    canonical_json = json.dumps(
        hash_payload,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return FrozenR0Request(
        project_id=document.project.project_id,
        input_revision=document.input_revision,
        input_hash=hashlib.sha256(canonical_json).hexdigest(),
        method_id=document.analysis_settings.method_id,
        method_revision=document.analysis_settings.method_revision,
        fasteners=fasteners,
        forces=forces,
        free_moments=free_moments,
    )


def solve_r0_request(request: FrozenR0Request) -> R0AnalysisRun:
    """Run the pure R0 solver for an already frozen request."""

    result = solve_rigid_planar_group(
        RigidPlanarGroupInput(
            fasteners=request.fasteners,
            forces=request.forces,
            free_moments=request.free_moments,
        )
    )
    # The closed-form R0 solver always stamps r0/0.1. A legacy compatibility
    # request reuses those numbers under its own method identity.
    if result.method_id != request.method_id or result.method_revision != request.method_revision:
        result = replace(
            result,
            method_id=request.method_id,
            method_revision=request.method_revision,
        )
    return R0AnalysisRun(
        application_version=APPLICATION_VERSION,
        project_id=request.project_id,
        input_revision=request.input_revision,
        input_hash=request.input_hash,
        method_id=request.method_id,
        method_revision=request.method_revision,
        result=result,
    )


def bind_r0_result(
    request: FrozenR0Request,
    run: R0AnalysisRun,
) -> FrozenR0ResultBundle:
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
        raise R0ResultIdentityError(
            "RESULT_IDENTITY_MISMATCH",
            "Result identity does not match request field(s): " + ", ".join(mismatches) + ".",
        )
    if (
        run.result.method_id != run.method_id
        or run.result.method_revision != run.method_revision
    ):
        raise R0ResultIdentityError(
            "RESULT_IDENTITY_MISMATCH",
            "Result payload method identity does not match the analysis run.",
        )
    return FrozenR0ResultBundle(request=request, run=run)


def solve_r0_document(document: ProjectDocument) -> R0AnalysisRun:
    """Freeze and solve a complete authored project."""

    return solve_r0_request(freeze_r0_request(document))


def solve_r0_bundle(document: ProjectDocument) -> FrozenR0ResultBundle:
    """Freeze once, solve once, and return an identity-checked result bundle."""

    request = freeze_r0_request(document)
    return bind_r0_result(request, solve_r0_request(request))
