"""Combined ultimate shear and tension of a threaded fastener.

Source: NASA-STD-5020B, section 4.4.4, Eq. 20 and Eq. 22 (PDF page 33),
without the bolt bending term:

* full-diameter body in the shear plane: ``Rs**2.5 + Rt**1.5 <= 1``;
* threads in the shear plane: ``Rs**1.2 + Rt**2 <= 1``.

``Rs`` is the shear load of one plane over its allowable and ``Rt`` is the
applied tension over ``Ptu-allow``. The section permits leaving preload out
of this criterion at ultimate; preload is assessed by the tension check.

The left side is not a reserve factor. The reserve factor is the load
multiplier ``lam`` that makes ``(lam*Rs)**a + (lam*Rt)**b`` equal to one,
with shear and tension growing together.

Validity: the standard asks for bending when shear crosses a gap, a
non-load-carrying spacer or a clearance. This method does not include it and
says so in every result.
"""

from __future__ import annotations

from dataclasses import dataclass

from jointbution.core.assessment.check import AssessmentCheck
from jointbution.core.assessment.enums import (
    AssessmentApplicability,
    AssessmentCheckKind,
    AssessmentEvaluation,
)
from jointbution.core.assessment.fastener_shear import FastenerShearResult
from jointbution.core.assessment.fastener_tension import FastenerTensionResult
from jointbution.core.assessment.source import AssessmentSource
from jointbution.core.assessment.topology import (
    FastenerAssessmentDefinition,
    MetalJointAssessmentInput,
)
from jointbution.core.enums import FastenerKind
from jointbution.core.errors import InvalidAssessmentError

FASTENER_INTERACTION_METHOD_ID = "nasa_std_5020b_shear_tension_interaction"
FASTENER_INTERACTION_METHOD_REVISION = "1"

SHANK_EXPONENTS = (2.5, 1.5)
THREAD_EXPONENTS = (1.2, 2.0)

_BENDING_NOT_INCLUDED = "BOLT_BENDING_NOT_INCLUDED"
# NASA-STD-5020B printed page 33: with clearances between the bolt and the
# joint, non-negligible bending should be considered. It is not computed here.
_HOLE_CLEARANCE_BENDING = "HOLE_CLEARANCE_BENDING_NOT_ASSESSED"
_ZERO_COMBINED_LOAD = "ZERO_COMBINED_LOAD"

NASA_STD_5020B_INTERACTION_SOURCE = AssessmentSource(
    source_id="NASA-STD-5020B-4.4.4",
    title=(
        "NASA-STD-5020B Requirements for Threaded Fastening Systems in "
        "Spaceflight Hardware"
    ),
    revision="B",
    locator="section 4.4.4, Eq. 20 and Eq. 22 (PDF page 33)",
    public_url="https://standards.nasa.gov/standard/NASA/NASA-STD-5020",
    scope="Ultimate interaction of simultaneous shear and tension in a threaded fastener.",
    limitations=(
        "The bolt bending term is omitted; gaps, spacers and clearances need it.",
        "Preload is left out of this criterion, as the section permits at ultimate.",
        "The reserve factor scales shear and tension together.",
    ),
)


def interaction_load_multiplier(
    shear_ratio: float,
    tension_ratio: float,
    shear_exponent: float,
    tension_exponent: float,
) -> float | None:
    """Root of ``(lam*Rs)**a + (lam*Rt)**b = 1``. ``None`` means no load.

    The left side rises strictly with ``lam``. It is zero at zero and at
    least one at ``min(1/Rs, 1/Rt)``, so bisection between them cannot miss
    the only root. It stops when no number lies between the bounds.
    """

    if shear_ratio < 0.0 or tension_ratio < 0.0:
        raise InvalidAssessmentError(
            "NEGATIVE_LOAD_RATIO",
            "interaction load ratios must not be negative.",
        )
    if shear_ratio == 0.0 and tension_ratio == 0.0:
        return None
    if tension_ratio == 0.0:
        return 1.0 / shear_ratio
    if shear_ratio == 0.0:
        return 1.0 / tension_ratio
    low = 0.0
    high = min(1.0 / shear_ratio, 1.0 / tension_ratio)
    while True:
        middle = 0.5 * (low + high)
        if middle <= low or middle >= high:
            # The lower bound still satisfies the criterion.
            return low
        value = (middle * shear_ratio) ** shear_exponent + (
            middle * tension_ratio
        ) ** tension_exponent
        if value <= 1.0:
            low = middle
        else:
            high = middle


@dataclass(frozen=True, slots=True)
class InteractionPlaneResult:
    """Load ratios and load multiplier of one shear plane."""

    shear_plane_id: str
    thread_in_shear_plane: bool
    shear_ratio: float
    tension_ratio: float
    reserve_factor: float | None


@dataclass(frozen=True, slots=True)
class FastenerInteractionResult:
    """One fastener's interaction check. The lowest plane multiplier governs."""

    fastener_id: str
    check: AssessmentCheck
    planes: tuple[InteractionPlaneResult, ...] = ()
    governing_shear_plane_id: str | None = None
    reserve_factor: float | None = None

    def __post_init__(self) -> None:
        if (
            self.check.kind is not AssessmentCheckKind.FASTENER_INTERACTION
            or self.check.subject_id != self.fastener_id
        ):
            raise InvalidAssessmentError(
                "INCONSISTENT_FASTENER_INTERACTION",
                "the check must be the interaction check of this fastener.",
            )
        factors = [
            item.reserve_factor for item in self.planes if item.reserve_factor is not None
        ]
        if self.reserve_factor != (min(factors) if factors else None):
            raise InvalidAssessmentError(
                "INCONSISTENT_FASTENER_INTERACTION",
                "reserve_factor must be the smallest plane multiplier.",
            )
        if self.reserve_factor is not None:
            expected = (
                AssessmentEvaluation.PASS
                if self.reserve_factor >= 1.0
                else AssessmentEvaluation.FAIL
            )
            if self.check.evaluation is not expected:
                raise InvalidAssessmentError(
                    "INCONSISTENT_FASTENER_INTERACTION",
                    "the evaluation must follow the reserve factor.",
                )


def _check(
    fastener_id: str,
    applicability: AssessmentApplicability,
    basis: str,
    evaluation: AssessmentEvaluation,
    missing: tuple[str, ...] = (),
    sources: tuple[AssessmentSource, ...] = (),
    warnings: tuple[str, ...] = (),
) -> AssessmentCheck:
    evaluated = evaluation is not AssessmentEvaluation.NOT_EVALUATED
    return AssessmentCheck(
        check_id=f"fastener_interaction:{fastener_id}",
        kind=AssessmentCheckKind.FASTENER_INTERACTION,
        subject_id=fastener_id,
        required=True,
        applicability=applicability,
        applicability_basis=basis,
        evaluation=evaluation,
        method_id=FASTENER_INTERACTION_METHOD_ID if evaluated else None,
        method_revision=FASTENER_INTERACTION_METHOD_REVISION if evaluated else None,
        sources=sources,
        missing_inputs=missing,
        warnings=warnings,
    )


def _plane_result(
    shear: FastenerShearResult,
    index: int,
    tension_ratio: float,
) -> InteractionPlaneResult | None:
    plane = shear.planes[index]
    if plane.plane_load is None or plane.allowable_load is None:
        return None
    shear_ratio = (
        plane.plane_load.convert_to("N").value / plane.allowable_load.convert_to("N").value
    )
    shear_exponent, tension_exponent = (
        THREAD_EXPONENTS if plane.thread_in_shear_plane else SHANK_EXPONENTS
    )
    return InteractionPlaneResult(
        plane.shear_plane_id,
        plane.thread_in_shear_plane,
        shear_ratio,
        tension_ratio,
        interaction_load_multiplier(
            shear_ratio, tension_ratio, shear_exponent, tension_exponent
        ),
    )


def _has_hole_clearance(fastener: FastenerAssessmentDefinition) -> bool:
    hole = fastener.hole_diameter
    return hole is not None and (
        hole.convert_to("mm").value > fastener.diameter.convert_to("mm").value
    )


def _assess_one(
    fastener: FastenerAssessmentDefinition,
    shear: FastenerShearResult | None,
    tension: FastenerTensionResult,
) -> FastenerInteractionResult:
    tension_n = None if tension.tension is None else tension.tension.convert_to("N").value
    fastener_id = fastener.fastener_id
    if fastener.kind is FastenerKind.RIVET:
        no_tension = tension_n == 0.0
        return FastenerInteractionResult(
            fastener_id,
            _check(
                fastener_id,
                (
                    AssessmentApplicability.NOT_APPLICABLE
                    if no_tension
                    else AssessmentApplicability.APPLICABLE
                ),
                "rivet_without_tension" if no_tension else "rivet_in_tension",
                AssessmentEvaluation.NOT_EVALUATED,
                missing=() if no_tension else ("rivet_tension_method",),
            ),
        )
    missing: list[str] = []
    planes: list[InteractionPlaneResult] = []
    if tension_n is None or tension.tension_capacity is None:
        missing.append("fastener_tension_result")
    if shear is None or not shear.planes:
        missing.append("fastener_shear_result")
    elif tension_n is not None and tension.tension_capacity is not None:
        ratio = tension_n / tension.tension_capacity.convert_to("N").value
        for index in range(len(shear.planes)):
            plane = _plane_result(shear, index, ratio)
            if plane is None:
                missing.append("fastener_shear_result")
                break
            planes.append(plane)
    if missing:
        return FastenerInteractionResult(
            fastener_id,
            _check(
                fastener_id,
                AssessmentApplicability.APPLICABLE,
                "threaded_fastener",
                AssessmentEvaluation.NOT_EVALUATED,
                missing=tuple(missing),
            ),
        )
    loaded = [item for item in planes if item.reserve_factor is not None]
    governing = min(loaded, key=lambda item: item.reserve_factor or 0.0) if loaded else None
    reserve_factor = None if governing is None else governing.reserve_factor
    passed = reserve_factor is None or reserve_factor >= 1.0
    warnings = [_BENDING_NOT_INCLUDED]
    if _has_hole_clearance(fastener):
        warnings.append(_HOLE_CLEARANCE_BENDING)
    if governing is None:
        warnings.append(_ZERO_COMBINED_LOAD)
    return FastenerInteractionResult(
        fastener_id,
        _check(
            fastener_id,
            AssessmentApplicability.APPLICABLE,
            "threaded_fastener",
            AssessmentEvaluation.PASS if passed else AssessmentEvaluation.FAIL,
            sources=(NASA_STD_5020B_INTERACTION_SOURCE,),
            warnings=tuple(warnings),
        ),
        planes=tuple(planes),
        governing_shear_plane_id=None if governing is None else governing.shear_plane_id,
        reserve_factor=reserve_factor,
    )


def assess_fastener_interaction(
    assessment: MetalJointAssessmentInput,
    shear_results: tuple[FastenerShearResult, ...],
    tension_results: tuple[FastenerTensionResult, ...],
) -> tuple[FastenerInteractionResult, ...]:
    """Combine shear and tension of the same load set, fastener by fastener."""

    shear_by_id = {item.fastener_id: item for item in shear_results}
    tension_by_id = {item.fastener_id: item for item in tension_results}
    return tuple(
        _assess_one(
            fastener,
            shear_by_id.get(fastener.fastener_id),
            tension_by_id[fastener.fastener_id],
        )
        for fastener in assessment.fasteners
    )
