"""Immutable fastener location with a positive relative weight."""

from __future__ import annotations

import math
from dataclasses import dataclass

from jointbution.core.errors import DomainError


class InvalidGeometryError(DomainError):
    """A fastener identity, location or relative weight is invalid."""


def _require_finite_number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise InvalidGeometryError(
            "INVALID_VALUE_TYPE",
            f"{field} must be a finite number, not {type(value).__name__}.",
        )
    number = float(value)
    if not math.isfinite(number):
        raise InvalidGeometryError(
            "NON_FINITE_VALUE",
            f"{field} must be a finite number; got {value!r}.",
        )
    return number


def _require_fastener_id(fastener_id: object) -> str:
    if not isinstance(fastener_id, str):
        raise InvalidGeometryError(
            "INVALID_FASTENER_ID_TYPE",
            f"fastener_id must be a string, not {type(fastener_id).__name__}.",
        )
    if fastener_id.strip() == "" or fastener_id != fastener_id.strip():
        raise InvalidGeometryError(
            "EMPTY_FASTENER_ID",
            "fastener_id must be a non-empty string without leading or trailing whitespace.",
        )
    return fastener_id


@dataclass(frozen=True, slots=True)
class FastenerPoint:
    """One fastener location and its positive relative weight.

    Coordinates ``x_mm`` and ``y_mm`` are millimetres in the joint x-y plane.
    ``weight`` is a dimensionless relative share. It is not a physical
    stiffness in N/mm and does not determine a displacement.
    """

    fastener_id: str
    x_mm: float
    y_mm: float
    weight: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "fastener_id", _require_fastener_id(self.fastener_id))
        object.__setattr__(self, "x_mm", _require_finite_number(self.x_mm, "x_mm"))
        object.__setattr__(self, "y_mm", _require_finite_number(self.y_mm, "y_mm"))
        weight = _require_finite_number(self.weight, "weight")
        if weight <= 0.0:
            raise InvalidGeometryError(
                "NON_POSITIVE_WEIGHT",
                f"weight must be finite and strictly positive; got {weight!r}.",
            )
        object.__setattr__(self, "weight", weight)
