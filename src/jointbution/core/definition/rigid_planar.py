"""Authored planar fastener-group inputs before conversion to solver units."""

from __future__ import annotations

from dataclasses import dataclass

from jointbution.core.errors import InvalidProjectError
from jointbution.core.quantities import Quantity


def _require_id(field: str, value: object) -> str:
    if not isinstance(value, str) or value.strip() == "" or value != value.strip():
        raise InvalidProjectError(
            "INVALID_ID",
            f"{field} must be a non-empty string without edge whitespace.",
        )
    return value


def _require_quantity(field: str, value: object) -> Quantity:
    if not isinstance(value, Quantity):
        raise InvalidProjectError(
            "INVALID_QUANTITY_TYPE",
            f"{field} must be a Quantity.",
        )
    return value


def _require_optional_quantity(field: str, value: object) -> Quantity | None:
    if value is None:
        return None
    return _require_quantity(field, value)


@dataclass(frozen=True, slots=True)
class RigidPlanarFastenerDefinition:
    """One authored fastener point with coordinates, R0 weight and optional R1 k.

    ``relative_weight`` is the dimensionless R0 share. ``scalar_stiffness`` is
    the isotropic physical connector stiffness used by R1; it is not a relative
    weight, allowable, modulus, diameter-derived estimate or strength property.
    A document may store both fields so the method can be switched without
    losing authored data. Method-specific orchestration decides which field is
    physical. ``None`` means R1 stiffness was not authored.
    """

    fastener_id: str
    x: Quantity
    y: Quantity
    relative_weight: Quantity
    scalar_stiffness: Quantity | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "fastener_id", _require_id("fastener_id", self.fastener_id))
        object.__setattr__(self, "x", _require_quantity("x", self.x))
        object.__setattr__(self, "y", _require_quantity("y", self.y))
        object.__setattr__(
            self,
            "relative_weight",
            _require_quantity("relative_weight", self.relative_weight),
        )
        object.__setattr__(
            self,
            "scalar_stiffness",
            _require_optional_quantity("scalar_stiffness", self.scalar_stiffness),
        )


@dataclass(frozen=True, slots=True)
class PlanarForceDefinition:
    """One identified in-plane force and its identified application point."""

    load_id: str
    fx: Quantity
    fy: Quantity
    x: Quantity
    y: Quantity

    def __post_init__(self) -> None:
        object.__setattr__(self, "load_id", _require_id("load_id", self.load_id))
        for field in ("fx", "fy", "x", "y"):
            object.__setattr__(self, field, _require_quantity(field, getattr(self, field)))


@dataclass(frozen=True, slots=True)
class FreeMomentDefinition:
    """One identified free moment about the positive z axis."""

    load_id: str
    mz: Quantity

    def __post_init__(self) -> None:
        object.__setattr__(self, "load_id", _require_id("load_id", self.load_id))
        object.__setattr__(self, "mz", _require_quantity("mz", self.mz))


def _require_tuple(field: str, value: object) -> tuple[object, ...]:
    if not isinstance(value, tuple):
        raise InvalidProjectError("INVALID_COLLECTION", f"{field} must be a tuple.")
    return value


@dataclass(frozen=True, slots=True)
class RigidPlanarDefinition:
    """Complete authored input for one planar fastener-group project."""

    fasteners: tuple[RigidPlanarFastenerDefinition, ...]
    forces: tuple[PlanarForceDefinition, ...] = ()
    free_moments: tuple[FreeMomentDefinition, ...] = ()

    def __post_init__(self) -> None:
        fasteners = _require_tuple("fasteners", self.fasteners)
        forces = _require_tuple("forces", self.forces)
        free_moments = _require_tuple("free_moments", self.free_moments)
        if not fasteners:
            raise InvalidProjectError(
                "EMPTY_FASTENER_GROUP",
                "analysis_input.fasteners must contain at least one fastener.",
            )
        if not all(isinstance(item, RigidPlanarFastenerDefinition) for item in fasteners):
            raise InvalidProjectError(
                "INVALID_COLLECTION_ITEM",
                "Every fasteners item must be a RigidPlanarFastenerDefinition.",
            )
        if not all(isinstance(item, PlanarForceDefinition) for item in forces):
            raise InvalidProjectError(
                "INVALID_COLLECTION_ITEM",
                "Every forces item must be a PlanarForceDefinition.",
            )
        if not all(isinstance(item, FreeMomentDefinition) for item in free_moments):
            raise InvalidProjectError(
                "INVALID_COLLECTION_ITEM",
                "Every free_moments item must be a FreeMomentDefinition.",
            )
        fastener_ids = [item.fastener_id for item in self.fasteners]
        if len(fastener_ids) != len(set(fastener_ids)):
            raise InvalidProjectError("DUPLICATE_FASTENER_ID", "Fastener IDs must be unique.")
        load_ids = [item.load_id for item in self.forces] + [
            item.load_id for item in self.free_moments
        ]
        if len(load_ids) != len(set(load_ids)):
            raise InvalidProjectError(
                "DUPLICATE_LOAD_ID",
                "Load IDs must be unique across forces and free moments.",
            )
