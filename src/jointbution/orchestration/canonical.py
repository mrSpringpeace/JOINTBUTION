"""Small canonicalization helpers shared by method-specific freeze paths.

Helpers convert authored quantities to canonical solver values and to the
hash token used by SHA-256 identity. They do not select a method and do not
run physics.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from jointbution.core.definition import FreeMomentDefinition, PlanarForceDefinition
from jointbution.core.errors import DomainError, InvalidQuantityError
from jointbution.core.loads import FreeMoment, PlanarForce
from jointbution.core.quantities import Quantity


@dataclass(frozen=True, slots=True)
class CanonicalQuantity:
    value: float
    hash_mapping: dict[str, object]


def hash_number(value: float, error_cls: type[DomainError]) -> str:
    """Return a finite decimal token. Signed zero becomes ``\"0\"``."""

    if not math.isfinite(value):
        raise error_cls("NON_FINITE_VALUE", "Canonical values must be finite.")
    if value == 0.0:
        return "0"
    return format(value, ".15g")


def canonical_quantity(
    quantity: Quantity,
    target_unit: str,
    label: str,
    error_cls: type[DomainError],
) -> CanonicalQuantity:
    """Convert one quantity to ``target_unit`` and build its hash mapping."""

    if not math.isfinite(quantity.value):
        raise error_cls("NON_FINITE_VALUE", f"{label} must be a finite number.")
    try:
        converted = quantity.convert_to(target_unit)
    except InvalidQuantityError as exc:
        if exc.code == "NON_FINITE_VALUE":
            raise error_cls("NON_FINITE_VALUE", f"{label} must be a finite number.") from exc
        raise error_cls(
            "INVALID_DIMENSION",
            f"{label} must be convertible to {target_unit!r}: {exc}",
        ) from exc
    value_token = hash_number(converted.value, error_cls)
    canonical_value = float(value_token)
    mapping: dict[str, object] = {
        "value": value_token,
        "provenance": quantity.provenance.value,
        "confidence": hash_number(quantity.confidence, error_cls),
        "source": quantity.source,
        "warnings": list(quantity.warnings),
    }
    return CanonicalQuantity(value=canonical_value, hash_mapping=mapping)


def canonical_forces(
    force_defs: tuple[PlanarForceDefinition, ...],
    error_cls: type[DomainError],
) -> tuple[tuple[PlanarForce, ...], list[dict[str, object]]]:
    """Sort forces by load ID and convert them to canonical N and mm."""

    forces: list[PlanarForce] = []
    hash_forces: list[dict[str, object]] = []
    for force_def in sorted(force_defs, key=lambda item: item.load_id):
        fx = canonical_quantity(force_def.fx, "N", f"force {force_def.load_id}.fx", error_cls)
        fy = canonical_quantity(force_def.fy, "N", f"force {force_def.load_id}.fy", error_cls)
        x = canonical_quantity(force_def.x, "mm", f"force {force_def.load_id}.x", error_cls)
        y = canonical_quantity(force_def.y, "mm", f"force {force_def.load_id}.y", error_cls)
        forces.append(PlanarForce(fx_n=fx.value, fy_n=fy.value, x_mm=x.value, y_mm=y.value))
        hash_forces.append(
            {
                "load_id": force_def.load_id,
                "fx": fx.hash_mapping,
                "fy": fy.hash_mapping,
                "x": x.hash_mapping,
                "y": y.hash_mapping,
            }
        )
    return tuple(forces), hash_forces


def canonical_free_moments(
    moment_defs: tuple[FreeMomentDefinition, ...],
    error_cls: type[DomainError],
) -> tuple[tuple[FreeMoment, ...], list[dict[str, object]]]:
    """Sort free moments by load ID and convert them to canonical N·mm."""

    free_moments: list[FreeMoment] = []
    hash_moments: list[dict[str, object]] = []
    for moment_def in sorted(moment_defs, key=lambda item: item.load_id):
        mz = canonical_quantity(
            moment_def.mz,
            "N*mm",
            f"moment {moment_def.load_id}.mz",
            error_cls,
        )
        free_moments.append(FreeMoment(mz_n_mm=mz.value))
        hash_moments.append({"load_id": moment_def.load_id, "mz": mz.hash_mapping})
    return tuple(free_moments), hash_moments
