"""Immutable planar forces and free moments in canonical N, mm, N·mm."""

from __future__ import annotations

import math
from dataclasses import dataclass

from jointbution.core.errors import DomainError


class InvalidLoadError(DomainError):
    """A planar force or free moment is wrongly typed or non-finite."""


def _require_finite_number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise InvalidLoadError(
            "INVALID_VALUE_TYPE",
            f"{field} must be a finite number, not {type(value).__name__}.",
        )
    number = float(value)
    if not math.isfinite(number):
        raise InvalidLoadError(
            "NON_FINITE_VALUE",
            f"{field} must be a finite number; got {value!r}.",
        )
    return number


@dataclass(frozen=True, slots=True)
class PlanarForce:
    """A concentrated in-plane force acting at a stated application point.

    Components ``fx_n`` and ``fy_n`` are newtons. Application coordinates
    ``x_mm`` and ``y_mm`` are millimetres. The line of action is the line
    through that point in the direction of the force vector.
    """

    fx_n: float
    fy_n: float
    x_mm: float
    y_mm: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "fx_n", _require_finite_number(self.fx_n, "fx_n"))
        object.__setattr__(self, "fy_n", _require_finite_number(self.fy_n, "fy_n"))
        object.__setattr__(self, "x_mm", _require_finite_number(self.x_mm, "x_mm"))
        object.__setattr__(self, "y_mm", _require_finite_number(self.y_mm, "y_mm"))


@dataclass(frozen=True, slots=True)
class FreeMoment:
    """A free in-plane couple, newton-millimetres, independent of a point.

    Positive ``mz_n_mm`` rotates counterclockwise when looking along +z.
    """

    mz_n_mm: float

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "mz_n_mm",
            _require_finite_number(self.mz_n_mm, "mz_n_mm"),
        )
