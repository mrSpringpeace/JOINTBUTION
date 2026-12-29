"""Explicit method dispatcher for authored project documents.

Dispatch is a closed pair-wise match on ``(method_id, method_revision)``.
There is no plugin registry, decorator registration, or reflective lookup.
Unknown combinations fail with ``UNSUPPORTED_METHOD`` before a solver runs.
"""

from __future__ import annotations

from jointbution.core import (
    LEGACY_R0_METHOD_ID,
    LEGACY_R0_METHOD_REVISION,
    R0_METHOD_ID,
    R0_METHOD_REVISION,
    R1_METHOD_ID,
    R1_METHOD_REVISION,
    ProjectDocument,
)
from jointbution.orchestration.errors import ResultIdentityError, UnsupportedMethodError
from jointbution.orchestration.r0 import (
    FrozenR0Request,
    FrozenR0ResultBundle,
    R0AnalysisRun,
    bind_r0_result,
    freeze_r0_request,
    solve_r0_request,
    validate_r0_document,
)
from jointbution.orchestration.r1 import (
    FrozenR1Request,
    FrozenR1ResultBundle,
    R1AnalysisRun,
    bind_r1_result,
    freeze_r1_request,
    solve_r1_request,
    validate_r1_document,
)

FrozenRequest = FrozenR0Request | FrozenR1Request
AnalysisRun = R0AnalysisRun | R1AnalysisRun
FrozenResultBundle = FrozenR0ResultBundle | FrozenR1ResultBundle

_R0_METHODS = frozenset(
    {
        (R0_METHOD_ID, R0_METHOD_REVISION),
        (LEGACY_R0_METHOD_ID, LEGACY_R0_METHOD_REVISION),
    }
)
_R1_METHODS = frozenset({(R1_METHOD_ID, R1_METHOD_REVISION)})


def _method_identity(document: ProjectDocument) -> tuple[str, str]:
    settings = document.analysis_settings
    return (settings.method_id, settings.method_revision)


def _require_supported_identity(document: ProjectDocument) -> str:
    identity = _method_identity(document)
    if identity in _R0_METHODS:
        return "r0"
    if identity in _R1_METHODS:
        return "r1"
    settings = document.analysis_settings
    raise UnsupportedMethodError(
        "UNSUPPORTED_METHOD",
        (
            f"Unsupported method {settings.method_id!r} revision "
            f"{settings.method_revision!r}; expected {R0_METHOD_ID!r} revision "
            f"{R0_METHOD_REVISION!r}, {LEGACY_R0_METHOD_ID!r} revision "
            f"{LEGACY_R0_METHOD_REVISION!r}, or {R1_METHOD_ID!r} revision "
            f"{R1_METHOD_REVISION!r}."
        ),
    )


def validate_document(document: ProjectDocument) -> None:
    """Validate the document for its declared supported method without physics."""

    family = _require_supported_identity(document)
    if family == "r0":
        validate_r0_document(document)
        return
    validate_r1_document(document)


def freeze_request(document: ProjectDocument) -> FrozenRequest:
    """Freeze a document into the method-specific canonical request."""

    family = _require_supported_identity(document)
    if family == "r0":
        return freeze_r0_request(document)
    return freeze_r1_request(document)


def solve_request(request: FrozenRequest) -> AnalysisRun:
    """Run the solver that matches the frozen request type."""

    if isinstance(request, FrozenR0Request):
        return solve_r0_request(request)
    if isinstance(request, FrozenR1Request):
        return solve_r1_request(request)
    raise UnsupportedMethodError(
        "UNSUPPORTED_METHOD",
        "Frozen request type is not a supported R0 or R1 request.",
    )


def bind_result(request: FrozenRequest, run: AnalysisRun) -> FrozenResultBundle:
    """Bind a derived run to its request without rerunning physics."""

    if isinstance(request, FrozenR0Request) and isinstance(run, R0AnalysisRun):
        return bind_r0_result(request, run)
    if isinstance(request, FrozenR1Request) and isinstance(run, R1AnalysisRun):
        return bind_r1_result(request, run)
    raise ResultIdentityError(
        "RESULT_IDENTITY_MISMATCH",
        "Result type does not match the frozen request method.",
    )


def solve_document(document: ProjectDocument) -> AnalysisRun:
    """Freeze and solve a document through the common dispatcher."""

    return solve_request(freeze_request(document))


def solve_bundle(document: ProjectDocument) -> FrozenResultBundle:
    """Freeze once, solve once, and return an identity-checked result bundle."""

    request = freeze_request(document)
    return bind_result(request, solve_request(request))
