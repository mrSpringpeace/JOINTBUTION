"""Closed enumerations for the stage-A domain contract."""

from enum import StrEnum


class FastenerKind(StrEnum):
    """Mechanical fastener families in the current product scope."""

    RIVET = "rivet"
    STUD = "stud"
    BOLT = "bolt"


class MaterialFamily(StrEnum):
    """Supported connected-part and fastener material families."""

    ALUMINIUM_ALLOY = "aluminium_alloy"
    STEEL = "steel"


class Provenance(StrEnum):
    """Origin of a numeric value. Estimated data must not look derived."""

    USER_PROVIDED = "user_provided"
    IMPORTED_LEGACY = "imported_legacy"
    LIBRARY = "library"
    DERIVED = "derived"
    ESTIMATED = "estimated"


class UnitSystem(StrEnum):
    """User-facing unit system. SI and imperial are equal-status inputs."""

    SI = "si"
    IMPERIAL = "imperial"
