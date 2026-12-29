"""Authored fastener tension and its distribution from Fz, Mx and My.

Sign convention: +z points out of the joint plane. A positive ``fz`` pulls
the attached part away and puts fasteners in tension. ``mx`` and ``my`` are
right-hand moments. The author reduces the out-of-plane load to the centroid
of the fastener group, so ``fz`` acts at that centroid.

Distribution source: NASA RP-1228, *Fastener Design Manual*, 1990, printed
page 18 (PDF page 22), NTRS 19900009424. The direct load is shared equally
and the moment is reacted in proportion to the distance from the heel line:
``T_i = Fz/n + M * r_i / sum(r_j**2)`` over the fasteners on the lifted side.
The page is public guidance, not a project requirement.

Validity: equal fasteners, a plate that stays plane and heels about one
straight line, no prying. Prying must be added by the author.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from jointbution.core.enums import Provenance
from jointbution.core.errors import InvalidProjectError, InvalidQuantityError
from jointbution.core.quantities import Quantity

RP1228_TRACE = "NASA RP-1228 (1990) printed page 18, heel-line bolt tension"

# A moment is reacted by a heel axis only when it turns about that axis.
# The tolerance absorbs rounding of cos and sin, not a real misalignment.
_ALIGNMENT_TOLERANCE = 1.0e-6
# Opposite cases may cancel to a rounding residue. It is not a moment.
_CANCELLATION_TOLERANCE = 1.0e-12

MISSING_AXIAL_LOAD = "axial_load"
MISSING_HEEL_AXIS = "heel_axis"
AMBIGUOUS_HEEL_AXIS = "heel_axis_ambiguous"
HEEL_AXIS_WITHOUT_FASTENERS = "heel_axis_without_tension_fasteners"
REVERSED_FASTENER_TENSION = "reversed_fastener_tension"

COMPRESSION_IGNORED = "OUT_OF_PLANE_COMPRESSION_IGNORED"
HEEL_AXIS_FAR_AWAY = "HEEL_AXIS_FAR_FROM_FASTENERS"
RP1228_DISTRIBUTION = "RP1228_HEEL_LINE_DISTRIBUTION"


def _require_id(field: str, value: object) -> str:
    if not isinstance(value, str) or value.strip() == "" or value != value.strip():
        raise InvalidProjectError(
            "INVALID_ID",
            f"{field} must be a non-empty string without edge whitespace.",
        )
    return value


def _require_quantity(field: str, value: object, unit: str) -> Quantity:
    if not isinstance(value, Quantity):
        raise InvalidProjectError("INVALID_AXIAL_VALUE", f"{field} must be a Quantity.")
    try:
        value.convert_to(unit)
    except InvalidQuantityError as exc:
        raise InvalidProjectError(
            "INVALID_AXIAL_DIMENSION",
            f"{field} must be finite and convertible to {unit}.",
        ) from exc
    return value


@dataclass(frozen=True, slots=True)
class FastenerTensionDefinition:
    """Authored ultimate tension of one fastener. Zero is a stated load."""

    fastener_id: str
    tension: Quantity

    def __post_init__(self) -> None:
        _require_id("fastener_id", self.fastener_id)
        _require_quantity("tension", self.tension, "N")
        if self.tension.value < 0.0:
            raise InvalidProjectError(
                "NEGATIVE_FASTENER_TENSION",
                "tension must not be negative; a fastener does not carry compression.",
            )


@dataclass(frozen=True, slots=True)
class OutOfPlaneLoadDefinition:
    """Ultimate Fz, Mx and My reduced to the centroid of the fastener group."""

    fz: Quantity
    mx: Quantity
    my: Quantity

    def __post_init__(self) -> None:
        _require_quantity("fz", self.fz, "N")
        _require_quantity("mx", self.mx, "N*mm")
        _require_quantity("my", self.my, "N*mm")


@dataclass(frozen=True, slots=True)
class HeelAxisDefinition:
    """Directed line about which the part may heel.

    Seen from +z, the lifted side lies to the left of the direction. The
    angle is measured from +X counter-clockwise. A load that lifts the other
    side needs a second axis with its own position and opposite direction.
    """

    axis_id: str
    x: Quantity
    y: Quantity
    direction_angle: Quantity

    def __post_init__(self) -> None:
        _require_id("axis_id", self.axis_id)
        _require_quantity("x", self.x, "mm")
        _require_quantity("y", self.y, "mm")
        _require_quantity("direction_angle", self.direction_angle, "rad")


@dataclass(frozen=True, slots=True)
class AxialLoadTerm:
    """One case's axial block multiplied by its combination factor."""

    factor: float
    fastener_tensions: tuple[FastenerTensionDefinition, ...]
    out_of_plane: OutOfPlaneLoadDefinition | None


@dataclass(frozen=True, slots=True)
class FastenerPosition:
    """Fastener centre in the joint plane, in millimetres."""

    fastener_id: str
    x_mm: float
    y_mm: float


@dataclass(frozen=True, slots=True)
class FastenerAxialLoad:
    """Ultimate applied tension of one fastener, or the reason it is unknown."""

    fastener_id: str
    tension: Quantity | None
    heel_axis_id: str | None = None
    missing: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if (self.tension is None) != bool(self.missing):
            raise InvalidProjectError(
                "INCONSISTENT_AXIAL_LOAD",
                "a fastener axial load states either a tension or what is missing.",
            )


def _weighted_sum(values: list[float]) -> float:
    total = math.fsum(values)
    scale = math.fsum(abs(value) for value in values)
    return 0.0 if abs(total) <= _CANCELLATION_TOLERANCE * scale else total


def _authored_sum_n(terms: tuple[AxialLoadTerm, ...], fastener_id: str) -> float | None:
    """Sum of factor times authored tension, or None when a case omits it.

    A case that states Fz, Mx and My has described its axial load, so an
    unlisted fastener adds no further tension there. A case with neither
    block has said nothing, and nothing is not zero.
    """

    parts: list[float] = []
    for term in terms:
        listed = next(
            (item for item in term.fastener_tensions if item.fastener_id == fastener_id),
            None,
        )
        if listed is not None:
            parts.append(term.factor * listed.tension.convert_to("N").value)
        elif term.out_of_plane is None:
            return None
    return _weighted_sum(parts)


def _reverses_authored_tension(terms: tuple[AxialLoadTerm, ...]) -> bool:
    """True when a negative factor multiplies an authored fastener tension.

    An authored tension is already the one-sided result of a moment or a
    pull. The reversed load would lift other fasteners, and their tension
    cannot be read from it. Subtracting it would only remove load.
    """

    return any(
        term.factor < 0.0 and item.tension.value > 0.0
        for term in terms
        for item in term.fastener_tensions
    )


def _is_far_from_fasteners(
    arms: dict[str, float],
    positions: tuple[FastenerPosition, ...],
) -> bool:
    """Plausibility of the authored line, not a rule of the cited method.

    A distant line gives long arms and therefore small tensions. It is
    usually a wrong unit or sign. The limit is one group size away. A single
    fastener has no group size, so it is not judged.
    """

    size = max(
        math.hypot(one.x_mm - other.x_mm, one.y_mm - other.y_mm)
        for one in positions
        for other in positions
    )
    return size > 0.0 and min(abs(arm) for arm in arms.values()) > size


def _lowest_confidence(
    terms: tuple[AxialLoadTerm, ...],
    fastener_id: str,
    axis: HeelAxisDefinition | None,
) -> float:
    """A derived tension is no more certain than its least certain input."""

    values = [1.0]
    for term in terms:
        values.extend(
            item.tension.confidence
            for item in term.fastener_tensions
            if item.fastener_id == fastener_id
        )
        block = term.out_of_plane
        if block is not None:
            values.extend((block.fz.confidence, block.mx.confidence, block.my.confidence))
    if axis is not None:
        values.extend(
            (axis.x.confidence, axis.y.confidence, axis.direction_angle.confidence)
        )
    return min(values)


def _select_heel_axis(
    axes: tuple[HeelAxisDefinition, ...],
    mx_nmm: float,
    my_nmm: float,
) -> tuple[HeelAxisDefinition | None, float, str | None]:
    """The one axis the moment turns about, and the moment about it."""

    magnitude = math.hypot(mx_nmm, my_nmm)
    fitting: list[tuple[HeelAxisDefinition, float]] = []
    for axis in axes:
        angle = axis.direction_angle.convert_to("rad").value
        along = mx_nmm * math.cos(angle) + my_nmm * math.sin(angle)
        across = -mx_nmm * math.sin(angle) + my_nmm * math.cos(angle)
        if along > 0.0 and abs(across) <= _ALIGNMENT_TOLERANCE * magnitude:
            fitting.append((axis, along))
    if not fitting:
        return None, 0.0, MISSING_HEEL_AXIS
    if len(fitting) > 1:
        return None, 0.0, AMBIGUOUS_HEEL_AXIS
    return fitting[0][0], fitting[0][1], None


def _lever_arms_mm(
    axis: HeelAxisDefinition,
    positions: tuple[FastenerPosition, ...],
) -> dict[str, float]:
    """Signed distance from the heel line. Positive is the lifted side."""

    angle = axis.direction_angle.convert_to("rad").value
    x0 = axis.x.convert_to("mm").value
    y0 = axis.y.convert_to("mm").value
    return {
        item.fastener_id: -(item.x_mm - x0) * math.sin(angle)
        + (item.y_mm - y0) * math.cos(angle)
        for item in positions
    }


def distribute_axial_loads(
    terms: tuple[AxialLoadTerm, ...],
    positions: tuple[FastenerPosition, ...],
    heel_axes: tuple[HeelAxisDefinition, ...],
) -> tuple[FastenerAxialLoad, ...]:
    """Ultimate tension of every fastener for one simultaneous load set.

    Forces and moments are summed before they are distributed, because the
    heel side depends on the sign of the resulting moment. An authored
    fastener tension under a negative factor leaves the whole set incomplete.
    """

    reversal = REVERSED_FASTENER_TENSION if _reverses_authored_tension(terms) else None
    loads = [item for item in terms if item.out_of_plane is not None]
    fz_n = _weighted_sum(
        [
            item.factor * item.out_of_plane.fz.convert_to("N").value
            for item in loads
            if item.out_of_plane is not None
        ]
    )
    mx_nmm = _weighted_sum(
        [
            item.factor * item.out_of_plane.mx.convert_to("N*mm").value
            for item in loads
            if item.out_of_plane is not None
        ]
    )
    my_nmm = _weighted_sum(
        [
            item.factor * item.out_of_plane.my.convert_to("N*mm").value
            for item in loads
            if item.out_of_plane is not None
        ]
    )
    warnings: list[str] = []
    # Compression closes the joint through contact. Crediting it would
    # reduce bolt tension on an unproven contact distribution.
    if fz_n < 0.0:
        warnings.append(COMPRESSION_IGNORED)
        fz_n = 0.0
    axis: HeelAxisDefinition | None = None
    moment_nmm = 0.0
    gap: str | None = None
    arms: dict[str, float] = {}
    square_sum = 0.0
    if mx_nmm != 0.0 or my_nmm != 0.0:
        axis, moment_nmm, gap = _select_heel_axis(heel_axes, mx_nmm, my_nmm)
        if axis is not None:
            arms = _lever_arms_mm(axis, positions)
            square_sum = math.fsum(arm * arm for arm in arms.values() if arm > 0.0)
            if square_sum == 0.0:
                gap = HEEL_AXIS_WITHOUT_FASTENERS
            elif _is_far_from_fasteners(arms, positions):
                warnings.append(HEEL_AXIS_FAR_AWAY)
    if fz_n != 0.0 or moment_nmm != 0.0:
        warnings.append(RP1228_DISTRIBUTION)

    results: list[FastenerAxialLoad] = []
    for position in positions:
        authored_n = _authored_sum_n(terms, position.fastener_id)
        missing = tuple(
            code
            for code in (MISSING_AXIAL_LOAD if authored_n is None else None, reversal, gap)
            if code is not None
        )
        if missing or authored_n is None:
            results.append(FastenerAxialLoad(position.fastener_id, None, missing=missing))
            continue
        arm = max(0.0, arms.get(position.fastener_id, 0.0))
        moment_part_n = 0.0 if square_sum == 0.0 else moment_nmm * arm / square_sum
        results.append(
            FastenerAxialLoad(
                fastener_id=position.fastener_id,
                tension=Quantity(
                    value=authored_n + fz_n / len(positions) + moment_part_n,
                    unit="N",
                    provenance=Provenance.DERIVED,
                    confidence=_lowest_confidence(terms, position.fastener_id, axis),
                    source=f"authored fastener tension plus {RP1228_TRACE}",
                ),
                heel_axis_id=None if axis is None else axis.axis_id,
                warnings=tuple(warnings),
            )
        )
    return tuple(results)
