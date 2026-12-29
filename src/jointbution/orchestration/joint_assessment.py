"""Bind a frozen force bundle to the pure joint assessment.

The strength arithmetic stays in ``core.assessment``. This module only
checks that the bundle still belongs to the document and turns each
published resultant into a load the core function can accept.
``assess_fastener_shear_bundle`` stays available for the shear-only view.
"""

from __future__ import annotations

from jointbution.core import (
    FastenerShearLoad,
    InvalidAssessmentError,
    InvalidProjectError,
    JointAssessment,
    ProjectDocument,
    Provenance,
    Quantity,
    assess_joint,
)
from jointbution.core.loads import FastenerAxialLoad
from jointbution.orchestration.dispatch import freeze_request
from jointbution.orchestration.errors import ResultIdentityError
from jointbution.orchestration.r0 import FrozenR0ResultBundle
from jointbution.orchestration.r1 import FrozenR1ResultBundle


def _require_current_bundle(
    document: ProjectDocument,
    bundle: object,
) -> FrozenR0ResultBundle | FrozenR1ResultBundle:
    """Reject a bundle whose request is not the document frozen now.

    The comparison names the disagreeing fields and does not echo the hash.
    A bundle from another group, an edited revision, or a different method
    is ``STALE_RESULT`` and is not assessed.
    """

    if not isinstance(bundle, FrozenR0ResultBundle | FrozenR1ResultBundle):
        raise ResultIdentityError(
            "STALE_RESULT",
            "bundle is not a frozen R0 or R1 result of the current document.",
        )
    current = freeze_request(document)
    request = bundle.request
    pairs = (
        ("project_id", request.project_id, current.project_id),
        ("input_revision", request.input_revision, current.input_revision),
        ("input_hash", request.input_hash, current.input_hash),
        ("method_id", request.method_id, current.method_id),
        ("method_revision", request.method_revision, current.method_revision),
    )
    mismatched = [name for name, left, right in pairs if left != right]
    if mismatched:
        fields = ", ".join(mismatched)
        raise ResultIdentityError(
            "STALE_RESULT",
            f"bundle request does not match the current document: {fields}.",
        )
    return bundle


def _derived(value: float, unit: str, source: str) -> Quantity:
    return Quantity(
        value=value,
        unit=unit,
        provenance=Provenance.DERIVED,
        confidence=1.0,
        source=source,
    )


def _load_from_record(
    fastener_id: str,
    magnitude_n: float,
    qx_n: float,
    qy_n: float,
    x_mm: float,
    y_mm: float,
    source: str,
) -> FastenerShearLoad:
    """Repeat one published fastener record. Components may be negative."""

    return FastenerShearLoad(
        fastener_id=fastener_id,
        resultant=_derived(magnitude_n, "N", source),
        qx=_derived(qx_n, "N", source),
        qy=_derived(qy_n, "N", source),
        x=_derived(x_mm, "mm", source),
        y=_derived(y_mm, "mm", source),
    )


def _loads_from_bundle(
    bundle: FrozenR0ResultBundle | FrozenR1ResultBundle,
) -> tuple[FastenerShearLoad, ...]:
    """One ultimate resultant per result fastener, with its components and position.

    ``magnitude_n``, ``qx_n``, ``qy_n``, ``x_mm`` and ``y_mm`` are already the
    solver's canonical numbers. Confidence is 1 because each quantity repeats
    that derived number; it is not a statistical reduction of a material
    allowable. The source text is the same on every component.
    """

    request = bundle.request
    source = (
        f"{request.method_id} revision {request.method_revision}; "
        f"input_hash {request.input_hash}"
    )

    # R0 and R1 publish different result records. Both expose the same five
    # numbers; the branches stay separate so those records are not merged.
    if isinstance(bundle, FrozenR0ResultBundle):
        return tuple(
            _load_from_record(
                item.fastener_id,
                item.magnitude_n,
                item.qx_n,
                item.qy_n,
                item.x_mm,
                item.y_mm,
                source,
            )
            for item in bundle.run.result.fasteners
        )
    return tuple(
        _load_from_record(
            item.fastener_id,
            item.magnitude_n,
            item.qx_n,
            item.qy_n,
            item.x_mm,
            item.y_mm,
            source,
        )
        for item in bundle.run.result.fasteners
    )


def assess_joint_bundle(
    document: ProjectDocument,
    bundle: FrozenR0ResultBundle | FrozenR1ResultBundle,
    axial_loads: tuple[FastenerAxialLoad, ...] | None,
) -> JointAssessment:
    """Assess the document with the check set stored on it.

    A document without ``assessment_input`` is ``MISSING_ASSESSMENT_INPUT``
    before any identity comparison. The core function then requires the
    bundle fasteners to be exactly the assessment fasteners. ``axial_loads``
    belongs to the same load set as the bundle; ``None`` means the project
    states no axial load. The argument has no default, because the derived
    document no longer holds the axial loads and leaving them out would pass.
    ``document`` must be one load set, as ``document_for_load_set`` returns
    it: named cases carry data that this function cannot see, and a document
    without loads is not a zero load.
    """

    if document.assessment_input is None:
        raise InvalidAssessmentError(
            "MISSING_ASSESSMENT_INPUT",
            "joint assessment requires document.assessment_input.",
        )
    if document.load_cases:
        raise InvalidProjectError(
            "LOAD_SET_NOT_SELECTED",
            "joint assessment takes one load set; derive it with document_for_load_set.",
        )
    if not document.analysis_input.forces and not document.analysis_input.free_moments:
        raise InvalidProjectError(
            "EMPTY_LOAD_SET",
            "a document without forces and free moments has no assessed load.",
        )
    current_bundle = _require_current_bundle(document, bundle)
    return assess_joint(
        document.assessment_input,
        document.assessment_settings,
        document.embedded_library_snapshots,
        _loads_from_bundle(current_bundle),
        axial_loads,
    )
