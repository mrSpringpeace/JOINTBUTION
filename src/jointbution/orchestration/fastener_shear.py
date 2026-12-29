"""Bind a frozen force bundle to the pure fastener-shear assessment.

The shear arithmetic stays in ``core.assessment``. This module only checks
that the bundle still belongs to the document and turns each published
resultant into a load the core function can accept.
"""

from __future__ import annotations

from jointbution.core import (
    FastenerShearAssessment,
    FastenerShearLoad,
    InvalidAssessmentError,
    ProjectDocument,
    Provenance,
    Quantity,
    assess_fastener_shear,
)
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


def _loads_from_bundle(
    bundle: FrozenR0ResultBundle | FrozenR1ResultBundle,
) -> tuple[FastenerShearLoad, ...]:
    """One ultimate resultant per result fastener, in newtons.

    ``magnitude_n`` is already the solver's canonical resultant. Confidence
    is 1 because this quantity repeats that derived number; it is not a
    statistical reduction of a material allowable.
    """

    request = bundle.request
    source = (
        f"{request.method_id} revision {request.method_revision}; "
        f"input_hash {request.input_hash}"
    )

    def load(fastener_id: str, magnitude_n: float) -> FastenerShearLoad:
        return FastenerShearLoad(
            fastener_id=fastener_id,
            resultant=Quantity(
                value=magnitude_n,
                unit="N",
                provenance=Provenance.DERIVED,
                confidence=1.0,
                source=source,
            ),
        )

    # R0 and R1 publish different result records. Both expose fastener_id and
    # magnitude_n; the branches stay separate so those records are not merged.
    if isinstance(bundle, FrozenR0ResultBundle):
        return tuple(
            load(item.fastener_id, item.magnitude_n) for item in bundle.run.result.fasteners
        )
    return tuple(load(item.fastener_id, item.magnitude_n) for item in bundle.run.result.fasteners)


def assess_fastener_shear_bundle(
    document: ProjectDocument,
    bundle: FrozenR0ResultBundle | FrozenR1ResultBundle,
) -> FastenerShearAssessment:
    """Assess the document's fasteners with the bundle's ultimate resultants.

    A document without ``assessment_input`` is ``MISSING_ASSESSMENT_INPUT``
    before any identity comparison. The core function then requires the
    bundle fasteners to be exactly the assessment fasteners.
    """

    if document.assessment_input is None:
        raise InvalidAssessmentError(
            "MISSING_ASSESSMENT_INPUT",
            "fastener shear assessment requires document.assessment_input.",
        )
    current_bundle = _require_current_bundle(document, bundle)
    return assess_fastener_shear(
        document.assessment_input,
        document.assessment_settings,
        document.embedded_library_snapshots,
        _loads_from_bundle(current_bundle),
    )
