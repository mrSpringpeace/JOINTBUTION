"""Labeled physical quantities.

A module boundary must not pass a bare physical float. Canonical numeric
units later in the solver are N, mm, MPa and N·mm; this type keeps the
user-facing unit, provenance and confidence with the magnitude.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import pint
from pint.errors import DimensionalityError, PintError

from jointbution.core.enums import Provenance
from jointbution.core.errors import InvalidQuantityError

_UNIT_REGISTRY: pint.UnitRegistry[float] = pint.UnitRegistry()


def _require_finite_number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise InvalidQuantityError(
            "INVALID_VALUE_TYPE",
            f"{field} must be a finite JSON number, not {type(value).__name__}.",
        )
    number = float(value)
    if not math.isfinite(number):
        raise InvalidQuantityError(
            "NON_FINITE_VALUE",
            f"{field} must be a finite number; got {value!r}.",
        )
    return number


def _require_unit(unit: str) -> str:
    if not isinstance(unit, str) or unit.strip() == "" or unit != unit.strip():
        raise InvalidQuantityError(
            "INVALID_UNIT",
            "unit must be a non-empty string without leading or trailing whitespace.",
        )
    try:
        _UNIT_REGISTRY.parse_units(unit)
    except (PintError, TypeError, ValueError) as exc:
        raise InvalidQuantityError(
            "INVALID_UNIT",
            f"Unit {unit!r} is not recognized.",
        ) from exc
    return unit


def _require_confidence(value: object) -> float:
    confidence = _require_finite_number(value, "confidence")
    if confidence < 0.0 or confidence > 1.0:
        raise InvalidQuantityError(
            "CONFIDENCE_OUT_OF_RANGE",
            "confidence must be between 0.0 and 1.0 inclusive.",
        )
    return confidence


def _require_source(source: str | None) -> str | None:
    if source is None:
        return None
    if not isinstance(source, str) or source.strip() == "":
        raise InvalidQuantityError(
            "INVALID_SOURCE",
            "source must be None or a non-empty string; blank is not missing.",
        )
    if source != source.strip():
        raise InvalidQuantityError(
            "INVALID_SOURCE",
            "source must not include leading or trailing whitespace.",
        )
    return source


def _require_warnings(warnings: tuple[str, ...]) -> tuple[str, ...]:
    if not isinstance(warnings, tuple):
        raise InvalidQuantityError(
            "INVALID_WARNINGS",
            "warnings must be a tuple of strings.",
        )
    for item in warnings:
        if not isinstance(item, str) or item.strip() == "":
            raise InvalidQuantityError(
                "INVALID_WARNINGS",
                "each warning must be a non-empty string.",
            )
        if item != item.strip():
            raise InvalidQuantityError(
                "INVALID_WARNINGS",
                "warning text must not include leading or trailing whitespace.",
            )
    return warnings


@dataclass(frozen=True, slots=True)
class Quantity:
    """Immutable magnitude with unit, origin, confidence and optional source."""

    value: float
    unit: str
    provenance: Provenance
    confidence: float
    source: str | None = None
    warnings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", _require_finite_number(self.value, "value"))
        object.__setattr__(self, "unit", _require_unit(self.unit))
        if not isinstance(self.provenance, Provenance):
            raise InvalidQuantityError(
                "INVALID_PROVENANCE",
                "provenance must be a Provenance enumeration member.",
            )
        object.__setattr__(self, "confidence", _require_confidence(self.confidence))
        object.__setattr__(self, "source", _require_source(self.source))
        object.__setattr__(self, "warnings", _require_warnings(self.warnings))

    def convert_to(self, target_unit: str) -> Quantity:
        """Return the same labeled quantity expressed in ``target_unit``."""

        parsed_target = _require_unit(target_unit)
        try:
            converted = _UNIT_REGISTRY.Quantity(self.value, self.unit).to(parsed_target)
        except DimensionalityError as exc:
            raise InvalidQuantityError(
                "INVALID_CONVERSION",
                f"Cannot convert from {self.unit!r} to {parsed_target!r}.",
            ) from exc
        return Quantity(
            value=float(converted.magnitude),
            unit=parsed_target,
            provenance=self.provenance,
            confidence=self.confidence,
            source=self.source,
            warnings=self.warnings,
        )
