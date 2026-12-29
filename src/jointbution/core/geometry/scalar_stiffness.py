"""Immutable connector location with physical scalar in-plane stiffness."""

from __future__ import annotations

import math
from dataclasses import dataclass

from jointbution.core.errors import DomainError


class InvalidScalarStiffnessGroupError(DomainError):
    """An R1 connector identity, coordinate, stiffness, or collection is invalid."""


def _require_finite_number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise InvalidScalarStiffnessGroupError(
            "INVALID_VALUE_TYPE",
            f"{field} must be a finite number, not {type(value).__name__}.",
        )
    number = float(value)
    if not math.isfinite(number):
        raise InvalidScalarStiffnessGroupError(
            "NON_FINITE_VALUE",
            f"{field} must be a finite number; got {value!r}.",
        )
    return number


def _require_fastener_id(fastener_id: object) -> str:
    if not isinstance(fastener_id, str):
        raise InvalidScalarStiffnessGroupError(
            "INVALID_FASTENER_ID_TYPE",
            f"fastener_id must be a string, not {type(fastener_id).__name__}.",
        )
    if fastener_id.strip() == "" or fastener_id != fastener_id.strip():
        raise InvalidScalarStiffnessGroupError(
            "EMPTY_FASTENER_ID",
            "fastener_id must be a non-empty string without leading or trailing whitespace.",
        )
    return fastener_id


@dataclass(frozen=True, slots=True)
class ScalarStiffnessFastener:
    """One R1 connector in canonical mm and N/mm.

    ``stiffness_n_per_mm`` is the isotropic physical connector stiffness between
    the two rigid members. It is not an allowable load or an R0 relative weight.
    """

    fastener_id: str
    x_mm: float
    y_mm: float
    stiffness_n_per_mm: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "fastener_id", _require_fastener_id(self.fastener_id))
        object.__setattr__(self, "x_mm", _require_finite_number(self.x_mm, "x_mm"))
        object.__setattr__(self, "y_mm", _require_finite_number(self.y_mm, "y_mm"))
        stiffness = _require_finite_number(
            self.stiffness_n_per_mm,
            "stiffness_n_per_mm",
        )
        if stiffness <= 0.0:
            raise InvalidScalarStiffnessGroupError(
                "NON_POSITIVE_STIFFNESS",
                "stiffness_n_per_mm must be finite and strictly positive; "
                f"got {stiffness!r}.",
            )
        object.__setattr__(self, "stiffness_n_per_mm", stiffness)
