"""Immutable semantic snapshot of a legacy ``.nyt`` import.

The snapshot is import evidence, not a byte archive. It stores no path,
filename, timestamp, username, original bytes or source-file hash.

Relative weight used later is ``n * d^2``. That mapping is the one verified
compatibility relationship; it is not connector stiffness and not an
allowable. Ultimate values and moduli remain preserved raw numbers.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from jointbution.core.errors import DomainError

LEGACY_R0_METHOD_ID = "legacy_spoj_sample_area_v1"
LEGACY_R0_METHOD_REVISION = "0.1"
LEGACY_NYT_FORMAT_ID = "legacy.spoj.nyt"
LEGACY_NYT_MAPPING_REVISION = 1
LEGACY_NYT_ENCODINGS = frozenset({"cp1250", "cp852", "utf-8"})


class InvalidLegacySnapshotError(DomainError):
    """A legacy snapshot field is missing, mistyped, or non-finite."""


def _require_non_empty_id(field: str, value: object) -> str:
    if not isinstance(value, str) or value.strip() == "" or value != value.strip():
        raise InvalidLegacySnapshotError(
            "INVALID_ID",
            f"{field} must be a non-empty string without edge whitespace.",
        )
    return value


def _require_finite(field: str, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise InvalidLegacySnapshotError(
            "INVALID_VALUE_TYPE",
            f"{field} must be a finite number, not {type(value).__name__}.",
        )
    number = float(value)
    if not math.isfinite(number):
        raise InvalidLegacySnapshotError(
            "NON_FINITE_VALUE",
            f"{field} must be a finite number.",
        )
    return number


def _require_str(field: str, value: object) -> str:
    if not isinstance(value, str):
        raise InvalidLegacySnapshotError(
            "INVALID_VALUE_TYPE",
            f"{field} must be a string, not {type(value).__name__}.",
        )
    return value


def _require_tuple(field: str, value: object) -> tuple[object, ...]:
    if not isinstance(value, tuple):
        raise InvalidLegacySnapshotError(
            "INVALID_COLLECTION",
            f"{field} must be a tuple.",
        )
    return value


@dataclass(frozen=True, slots=True)
class LegacyNytFastenerRecord:
    """All 13 printed fastener fields plus the generated identity."""

    fastener_id: str
    diameter_mm: float
    x_mm: float
    y_mm: float
    fastener_ultimate_mpa: float
    fastener_modulus_mpa: float
    shear_plane_count: float
    member_1_total_thickness_mm: float
    member_1_ultimate_mpa: float
    member_1_modulus_mpa: float
    member_2_thickness_mm: float
    member_2_ultimate_mpa: float
    member_2_modulus_mpa: float
    raw_flag: str

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "fastener_id",
            _require_non_empty_id("fastener_id", self.fastener_id),
        )
        object.__setattr__(self, "diameter_mm", _require_finite("diameter_mm", self.diameter_mm))
        object.__setattr__(self, "x_mm", _require_finite("x_mm", self.x_mm))
        object.__setattr__(self, "y_mm", _require_finite("y_mm", self.y_mm))
        object.__setattr__(
            self,
            "fastener_ultimate_mpa",
            _require_finite("fastener_ultimate_mpa", self.fastener_ultimate_mpa),
        )
        object.__setattr__(
            self,
            "fastener_modulus_mpa",
            _require_finite("fastener_modulus_mpa", self.fastener_modulus_mpa),
        )
        object.__setattr__(
            self,
            "shear_plane_count",
            _require_finite("shear_plane_count", self.shear_plane_count),
        )
        object.__setattr__(
            self,
            "member_1_total_thickness_mm",
            _require_finite("member_1_total_thickness_mm", self.member_1_total_thickness_mm),
        )
        object.__setattr__(
            self,
            "member_1_ultimate_mpa",
            _require_finite("member_1_ultimate_mpa", self.member_1_ultimate_mpa),
        )
        object.__setattr__(
            self,
            "member_1_modulus_mpa",
            _require_finite("member_1_modulus_mpa", self.member_1_modulus_mpa),
        )
        object.__setattr__(
            self,
            "member_2_thickness_mm",
            _require_finite("member_2_thickness_mm", self.member_2_thickness_mm),
        )
        object.__setattr__(
            self,
            "member_2_ultimate_mpa",
            _require_finite("member_2_ultimate_mpa", self.member_2_ultimate_mpa),
        )
        object.__setattr__(
            self,
            "member_2_modulus_mpa",
            _require_finite("member_2_modulus_mpa", self.member_2_modulus_mpa),
        )
        if (
            not isinstance(self.raw_flag, str)
            or self.raw_flag == ""
            or any(character.isspace() for character in self.raw_flag)
        ):
            raise InvalidLegacySnapshotError(
                "INVALID_RAW_FLAG",
                "raw_flag must be a non-empty exact token without whitespace.",
            )
        if self.diameter_mm <= 0.0:
            raise InvalidLegacySnapshotError(
                "NONPOSITIVE_DIAMETER",
                "diameter_mm must be greater than zero.",
            )
        if self.shear_plane_count <= 0.0:
            raise InvalidLegacySnapshotError(
                "NONPOSITIVE_SHEAR_PLANE_COUNT",
                "shear_plane_count must be greater than zero.",
            )


@dataclass(frozen=True, slots=True)
class LegacyNytForceRecord:
    """One printed force line plus the generated load identity."""

    load_id: str
    magnitude_n: float
    application_x_mm: float
    application_y_mm: float
    angle_deg: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "load_id", _require_non_empty_id("load_id", self.load_id))
        object.__setattr__(self, "magnitude_n", _require_finite("magnitude_n", self.magnitude_n))
        object.__setattr__(
            self,
            "application_x_mm",
            _require_finite("application_x_mm", self.application_x_mm),
        )
        object.__setattr__(
            self,
            "application_y_mm",
            _require_finite("application_y_mm", self.application_y_mm),
        )
        object.__setattr__(self, "angle_deg", _require_finite("angle_deg", self.angle_deg))
        if self.magnitude_n < 0.0:
            raise InvalidLegacySnapshotError(
                "NEGATIVE_FORCE_MAGNITUDE",
                "magnitude_n must be greater than or equal to zero.",
            )


@dataclass(frozen=True, slots=True)
class LegacyNytSnapshot:
    """Lossless semantic contents of one decoded legacy ``.nyt`` file."""

    format_id: str
    mapping_revision: int
    encoding: str
    title: str
    fasteners: tuple[LegacyNytFastenerRecord, ...]
    forces: tuple[LegacyNytForceRecord, ...]
    free_moment_n_mm: float

    def __post_init__(self) -> None:
        format_id = _require_str("format_id", self.format_id)
        if format_id != LEGACY_NYT_FORMAT_ID:
            raise InvalidLegacySnapshotError(
                "INVALID_LEGACY_FORMAT",
                f"format_id must be {LEGACY_NYT_FORMAT_ID!r}.",
            )
        if isinstance(self.mapping_revision, bool) or not isinstance(self.mapping_revision, int):
            raise InvalidLegacySnapshotError(
                "INVALID_VALUE_TYPE",
                "mapping_revision must be an integer.",
            )
        if self.mapping_revision != LEGACY_NYT_MAPPING_REVISION:
            raise InvalidLegacySnapshotError(
                "UNSUPPORTED_LEGACY_MAPPING",
                (
                    f"mapping_revision {self.mapping_revision} is not supported; "
                    f"expected {LEGACY_NYT_MAPPING_REVISION}."
                ),
            )
        encoding = _require_str("encoding", self.encoding)
        if encoding not in LEGACY_NYT_ENCODINGS:
            raise InvalidLegacySnapshotError(
                "UNSUPPORTED_ENCODING",
                "encoding must be one of cp1250, cp852, utf-8.",
            )
        title = _require_str("title", self.title)
        if title != title.strip():
            raise InvalidLegacySnapshotError(
                "INVALID_FIELD_WHITESPACE",
                "title must not include leading or trailing whitespace.",
            )
        fasteners = _require_tuple("fasteners", self.fasteners)
        forces = _require_tuple("forces", self.forces)
        if not fasteners:
            raise InvalidLegacySnapshotError(
                "EMPTY_FASTENER_GROUP",
                "fasteners must contain at least one record.",
            )
        typed_fasteners: list[LegacyNytFastenerRecord] = []
        for item in fasteners:
            if not isinstance(item, LegacyNytFastenerRecord):
                raise InvalidLegacySnapshotError(
                    "INVALID_COLLECTION_ITEM",
                    "Every fasteners item must be a LegacyNytFastenerRecord.",
                )
            typed_fasteners.append(item)
        typed_forces: list[LegacyNytForceRecord] = []
        for item in forces:
            if not isinstance(item, LegacyNytForceRecord):
                raise InvalidLegacySnapshotError(
                    "INVALID_COLLECTION_ITEM",
                    "Every forces item must be a LegacyNytForceRecord.",
                )
            typed_forces.append(item)
        expected_fastener_ids = tuple(
            f"F{position:03d}" for position in range(1, len(typed_fasteners) + 1)
        )
        actual_fastener_ids = tuple(item.fastener_id for item in typed_fasteners)
        if actual_fastener_ids != expected_fastener_ids:
            raise InvalidLegacySnapshotError(
                "INVALID_GENERATED_ID",
                "Snapshot fastener IDs must be F001, F002, ... in file order.",
            )
        expected_load_ids = tuple(
            f"L{position:03d}" for position in range(1, len(typed_forces) + 1)
        )
        actual_load_ids = tuple(item.load_id for item in typed_forces)
        if actual_load_ids != expected_load_ids:
            raise InvalidLegacySnapshotError(
                "INVALID_GENERATED_ID",
                "Snapshot force IDs must be L001, L002, ... in file order.",
            )
        object.__setattr__(self, "format_id", format_id)
        object.__setattr__(self, "encoding", encoding)
        object.__setattr__(self, "title", title)
        object.__setattr__(self, "fasteners", tuple(typed_fasteners))
        object.__setattr__(self, "forces", tuple(typed_forces))
        object.__setattr__(
            self,
            "free_moment_n_mm",
            _require_finite("free_moment_n_mm", self.free_moment_n_mm),
        )
