"""Named in-plane load cases and user combinations.

A case owns its own forces, free moments and an optional design temperature.
A combination is ``sum(k_i * LC_i)`` with the user's factors. Those factors
are combination factors, not safety factors, and the loads are already the
ultimate loads the user wants analysed. The axial block (authored fastener
tensions and Fz, Mx, My) is separate from the in-plane loads. When both parts
of that block are absent the case has not stated its axial load.

A case may also state the tension in the net section of a layer. It belongs to
the case, because it changes with the load; the section geometry does not.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from jointbution.core.definition.rigid_planar import (
    FreeMomentDefinition,
    PlanarForceDefinition,
)
from jointbution.core.errors import InvalidProjectError, InvalidQuantityError
from jointbution.core.loads.axial import (
    FastenerTensionDefinition,
    OutOfPlaneLoadDefinition,
)
from jointbution.core.quantities import Quantity


def _require_id(field: str, value: object) -> str:
    if not isinstance(value, str) or value.strip() == "" or value != value.strip():
        raise InvalidProjectError(
            "INVALID_ID",
            f"{field} must be a non-empty string without edge whitespace.",
        )
    return value


def _require_title(field: str, value: object) -> str:
    if not isinstance(value, str):
        raise InvalidProjectError(
            "INVALID_TITLE",
            f"{field} must be a string. An empty title is allowed.",
        )
    return value


def _require_tuple(field: str, value: object) -> tuple[object, ...]:
    if not isinstance(value, tuple):
        raise InvalidProjectError("INVALID_COLLECTION", f"{field} must be a tuple.")
    return value


def _require_design_temperature(value: object) -> Quantity | None:
    """Accept only a kelvin-convertible temperature strictly above zero.

    ``None`` means the case does not override the project temperature.
    The stored Quantity is not rewritten.
    """

    if value is None:
        return None
    if not isinstance(value, Quantity):
        raise InvalidProjectError(
            "INVALID_DESIGN_TEMPERATURE",
            "design_temperature must be a Quantity or None.",
        )
    try:
        converted = value.convert_to("K")
    except InvalidQuantityError as exc:
        raise InvalidProjectError(
            "INVALID_TEMPERATURE_DIMENSION",
            "design_temperature must be convertible to kelvin.",
        ) from exc
    if converted.value <= 0.0:
        raise InvalidProjectError(
            "NON_POSITIVE_TEMPERATURE",
            "design_temperature must be finite and strictly positive.",
        )
    return value


def _require_factor(value: object) -> float:
    """Reject bool, int, zero and non-finite factors.

    JSON ``1`` is an int and JSON ``true`` is a bool. Neither is a
    combination factor. ``1.0`` is a factor. A negative finite factor is
    allowed because the user may reverse a case.
    """

    if isinstance(value, bool) or type(value) is not float:
        raise InvalidProjectError(
            "INVALID_COMBINATION_FACTOR",
            "factor must be a finite non-zero float; bool and int are rejected.",
        )
    if not math.isfinite(value) or value == 0.0:
        raise InvalidProjectError(
            "INVALID_COMBINATION_FACTOR",
            "factor must be a finite non-zero float.",
        )
    return value


@dataclass(frozen=True, slots=True)
class NetSectionTensionDefinition:
    """Ultimate tension carried by one layer's net section in one load case.

    Positive is tension, negative is compression. The sign lets a combination
    add the cases exactly, also with a negative factor.
    """

    layer_id: str
    tension: Quantity

    def __post_init__(self) -> None:
        object.__setattr__(self, "layer_id", _require_id("layer_id", self.layer_id))
        if not isinstance(self.tension, Quantity):
            raise InvalidProjectError(
                "INVALID_NET_SECTION_TENSION",
                "tension must be a Quantity convertible to newtons.",
            )
        try:
            self.tension.convert_to("N")
        except InvalidQuantityError as exc:
            raise InvalidProjectError(
                "INVALID_NET_SECTION_TENSION_DIMENSION",
                "tension must be convertible to newtons.",
            ) from exc


@dataclass(frozen=True, slots=True)
class LoadCaseDefinition:
    """One named in-plane load case. Load ids are unique inside the case."""

    case_id: str
    title: str
    forces: tuple[PlanarForceDefinition, ...] = ()
    free_moments: tuple[FreeMomentDefinition, ...] = ()
    design_temperature: Quantity | None = None
    fastener_tensions: tuple[FastenerTensionDefinition, ...] = ()
    out_of_plane: OutOfPlaneLoadDefinition | None = None
    net_section_tensions: tuple[NetSectionTensionDefinition, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "case_id", _require_id("case_id", self.case_id))
        object.__setattr__(self, "title", _require_title("title", self.title))
        forces = _require_tuple("forces", self.forces)
        free_moments = _require_tuple("free_moments", self.free_moments)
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
        load_ids = [item.load_id for item in self.forces] + [
            item.load_id for item in self.free_moments
        ]
        if len(load_ids) != len(set(load_ids)):
            raise InvalidProjectError(
                "DUPLICATE_LOAD_ID",
                "Load IDs must be unique across forces and free moments in one load case.",
            )
        tensions = _require_tuple("fastener_tensions", self.fastener_tensions)
        if not all(isinstance(item, FastenerTensionDefinition) for item in tensions):
            raise InvalidProjectError(
                "INVALID_COLLECTION_ITEM",
                "Every fastener_tensions item must be a FastenerTensionDefinition.",
            )
        tension_ids = [item.fastener_id for item in self.fastener_tensions]
        if len(tension_ids) != len(set(tension_ids)):
            raise InvalidProjectError(
                "DUPLICATE_FASTENER_TENSION",
                "A load case must state at most one tension per fastener.",
            )
        sections = _require_tuple("net_section_tensions", self.net_section_tensions)
        if not all(isinstance(item, NetSectionTensionDefinition) for item in sections):
            raise InvalidProjectError(
                "INVALID_COLLECTION_ITEM",
                "Every net_section_tensions item must be a NetSectionTensionDefinition.",
            )
        layer_ids = [item.layer_id for item in self.net_section_tensions]
        if len(layer_ids) != len(set(layer_ids)):
            raise InvalidProjectError(
                "DUPLICATE_NET_SECTION_TENSION",
                "A load case must state at most one section tension per layer.",
            )
        if self.out_of_plane is not None and not isinstance(
            self.out_of_plane, OutOfPlaneLoadDefinition
        ):
            raise InvalidProjectError(
                "INVALID_OUT_OF_PLANE_LOAD",
                "out_of_plane must be an OutOfPlaneLoadDefinition or None.",
            )
        object.__setattr__(
            self,
            "design_temperature",
            _require_design_temperature(self.design_temperature),
        )

    @property
    def states_axial_load(self) -> bool:
        return self.out_of_plane is not None or bool(self.fastener_tensions)


@dataclass(frozen=True, slots=True)
class LoadCombinationTerm:
    """One ``factor * case`` term. The factor is not a safety factor."""

    case_id: str
    factor: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "case_id", _require_id("case_id", self.case_id))
        object.__setattr__(self, "factor", _require_factor(self.factor))


@dataclass(frozen=True, slots=True)
class LoadCombinationDefinition:
    """A sum of load cases. Terms name cases, never other combinations."""

    combination_id: str
    title: str
    terms: tuple[LoadCombinationTerm, ...]
    design_temperature: Quantity | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "combination_id",
            _require_id("combination_id", self.combination_id),
        )
        object.__setattr__(self, "title", _require_title("title", self.title))
        terms = _require_tuple("terms", self.terms)
        if not terms:
            raise InvalidProjectError(
                "INVALID_COMBINATION",
                "terms must contain at least one LoadCombinationTerm.",
            )
        if not all(isinstance(item, LoadCombinationTerm) for item in terms):
            raise InvalidProjectError(
                "INVALID_COLLECTION_ITEM",
                "Every terms item must be a LoadCombinationTerm.",
            )
        seen: set[str] = set()
        for term in self.terms:
            if term.case_id in seen:
                raise InvalidProjectError(
                    "DUPLICATE_COMBINATION_CASE",
                    f"combination {self.combination_id!r} repeats case {term.case_id!r}.",
                )
            seen.add(term.case_id)
        object.__setattr__(
            self,
            "design_temperature",
            _require_design_temperature(self.design_temperature),
        )
