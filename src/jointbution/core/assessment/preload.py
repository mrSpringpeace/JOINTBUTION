"""Authored bolt preload and its bounds.

Two ways to the initial preload:

* ``nominal_preload``: a mean preload with its scatter. NASA-STD-5020B
  section 4.3.1, Eq. 3 and 4: ``Ppi-max = cmax*(1 + G)*Ppi-nom`` and
  ``Ppi-min = cmin*(1 - G)*Ppi-nom``. ``c`` is the torque tolerance and ``G``
  the preload variation. Eq. 5, which divides ``G`` by the root of the number
  of bolts, is not used because every bolt is assessed alone.
* ``tightening_torque``: ECSS-E-HB-32-23A Rev.1 section 6.3.2, the
  experimental coefficient method, Eq. 6.3.12 to 6.3.15 with the thread angle
  of metric and unified threads. The handbook asks for this method instead of
  Eq. 6.3.17 and 6.3.18 when preload is critical. Friction therefore enters
  as stated minimum and maximum values, not as one scatter.

Both then follow NASA Eq. 1 and 2: the thermal gain raises the maximum;
relaxation, creep and the thermal loss lower the minimum. Relaxation is a
fraction of the minimum initial preload. A blank loss is missing, never zero.
A minimum below zero means that no clamping is left and is reported as zero.

The scatter names what stands behind it. NASA Table 3 allows an untested
scatter of at least 25 percent for a lubricated and 35 percent for a dry
fastener; a smaller untested value is treated as missing.

``smallest_bearing_area`` is the smaller of the areas under the head and under
the nut. ``faying_friction`` is the lowest friction of all contact surfaces.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from jointbution.core.assessment._validation import require_enum
from jointbution.core.enums import Provenance
from jointbution.core.errors import InvalidAssessmentError, InvalidQuantityError
from jointbution.core.quantities import Quantity


class PreloadMethod(StrEnum):
    """How the initial preload is stated."""

    NOMINAL_PRELOAD = "nominal_preload"
    TIGHTENING_TORQUE = "tightening_torque"


class FayingSurface(StrEnum):
    """What stands behind the friction of the clamped surfaces.

    NASA-STD-5020B section 4.4.6 limits an untested coefficient.
    """

    TESTED = "tested"
    CLEAN_BARE_METAL = "clean_bare_metal"
    OTHER = "other"


class ScatterBasis(StrEnum):
    """What stands behind the preload scatter, NASA-STD-5020B Table 3."""

    TESTED = "tested"
    LUBRICATED = "lubricated"
    DRY = "dry"


UNTESTED_SCATTER_MINIMUM = {ScatterBasis.LUBRICATED: 0.25, ScatterBasis.DRY: 0.35}
SCATTER_TOO_SMALL = "preload_scatter_below_untested_minimum"

UNTESTED_FRICTION_LIMIT = {
    FayingSurface.CLEAN_BARE_METAL: 0.20,
    FayingSurface.OTHER: 0.10,
}

# What is left of a preload below this share is rounding, not clamping.
_REL_TOL = 1.0e-9

# Half of the 60 degree flank angle of metric and unified threads.
_THREAD_HALF_ANGLE = math.radians(30.0)

# (field, unit, zero allowed)
_COMMON_QUANTITIES = (
    ("creep_loss", "N", True),
    ("thermal_gain", "N", True),
    ("thermal_loss", "N", True),
    ("required_clamp", "N", True),
    ("smallest_bearing_area", "mm**2", False),
)
_TORQUE_QUANTITIES = (
    ("torque", "N*mm", False),
    ("thread_pitch", "mm", False),
    ("pitch_diameter", "mm", False),
    ("under_head_diameter", "mm", False),
    ("prevailing_torque_min", "N*mm", True),
    ("prevailing_torque_max", "N*mm", True),
)
_TORQUE_FRICTIONS = (
    "thread_friction_min",
    "thread_friction_max",
    "under_head_friction_min",
    "under_head_friction_max",
)
_TORQUE_FIELDS = tuple(item[0] for item in _TORQUE_QUANTITIES) + _TORQUE_FRICTIONS
_NOMINAL_FIELDS = ("nominal_preload", "preload_scatter", "scatter_basis")
_ORDERED_PAIRS = (
    ("thread_friction_min", "thread_friction_max"),
    ("under_head_friction_min", "under_head_friction_max"),
    ("prevailing_torque_min", "prevailing_torque_max"),
)


def _check_quantity(field: str, value: object, unit: str, zero_allowed: bool) -> None:
    if value is None:
        return
    if not isinstance(value, Quantity):
        raise InvalidAssessmentError(
            "INVALID_PRELOAD_INPUT", f"{field} must be a Quantity or None."
        )
    try:
        magnitude = value.convert_to(unit).value
    except InvalidQuantityError as exc:
        raise InvalidAssessmentError(
            "INVALID_PRELOAD_DIMENSION",
            f"{field} must be finite and convertible to {unit}.",
        ) from exc
    if magnitude < 0.0 or (magnitude == 0.0 and not zero_allowed):
        raise InvalidAssessmentError(
            "PRELOAD_INPUT_OUT_OF_RANGE",
            f"{field} must be {'zero or positive' if zero_allowed else 'positive'}.",
        )


def _check_number(field: str, value: object, *, zero_allowed: bool) -> None:
    """A dimensionless input below one. Percentages are therefore rejected."""

    if value is None:
        return
    if type(value) is not float or not 0.0 <= value < 1.0 or (value == 0.0 and not zero_allowed):
        raise InvalidAssessmentError(
            "PRELOAD_INPUT_OUT_OF_RANGE",
            f"{field} must be a float from 0 to 1, for example 0.25 for 25 percent.",
        )


def preload_fields_not_used(method: PreloadMethod) -> tuple[str, ...]:
    """Fields that belong to the other way of stating the preload."""

    return _TORQUE_FIELDS if method is PreloadMethod.NOMINAL_PRELOAD else _NOMINAL_FIELDS


@dataclass(frozen=True, slots=True)
class BoltPreloadDefinition:
    """Preload of one threaded fastener. ``None`` is a value nobody stated."""

    method: PreloadMethod
    torque_tolerance: float | None = None
    nominal_preload: Quantity | None = None
    preload_scatter: float | None = None
    torque: Quantity | None = None
    thread_pitch: Quantity | None = None
    pitch_diameter: Quantity | None = None
    under_head_diameter: Quantity | None = None
    thread_friction_min: float | None = None
    thread_friction_max: float | None = None
    under_head_friction_min: float | None = None
    under_head_friction_max: float | None = None
    prevailing_torque_min: Quantity | None = None
    prevailing_torque_max: Quantity | None = None
    relaxation_fraction: float | None = None
    creep_loss: Quantity | None = None
    thermal_gain: Quantity | None = None
    thermal_loss: Quantity | None = None
    required_clamp: Quantity | None = None
    smallest_bearing_area: Quantity | None = None
    faying_friction: float | None = None
    faying_surface: FayingSurface = FayingSurface.OTHER
    scatter_basis: ScatterBasis | None = None

    def __post_init__(self) -> None:
        require_enum(
            self.method, PreloadMethod, field="method", code="INVALID_PRELOAD_METHOD"
        )
        require_enum(
            self.faying_surface,
            FayingSurface,
            field="faying_surface",
            code="INVALID_FAYING_SURFACE",
        )
        if self.scatter_basis is not None:
            require_enum(
                self.scatter_basis,
                ScatterBasis,
                field="scatter_basis",
                code="INVALID_SCATTER_BASIS",
            )
        _check_quantity("nominal_preload", self.nominal_preload, "N", False)
        for field, unit, zero_allowed in _COMMON_QUANTITIES + _TORQUE_QUANTITIES:
            _check_quantity(field, getattr(self, field), unit, zero_allowed)
        for field in ("torque_tolerance", "preload_scatter", "relaxation_fraction"):
            _check_number(field, getattr(self, field), zero_allowed=True)
        for field in (*_TORQUE_FRICTIONS, "faying_friction"):
            _check_number(field, getattr(self, field), zero_allowed=False)
        for field in preload_fields_not_used(self.method):
            if getattr(self, field) is not None:
                raise InvalidAssessmentError(
                    "PRELOAD_INPUT_OF_OTHER_METHOD",
                    f"{field} is not used by preload method {self.method.value}.",
                )
        for low_field, high_field in _ORDERED_PAIRS:
            low, high = getattr(self, low_field), getattr(self, high_field)
            if low is None or high is None:
                continue
            if isinstance(low, Quantity):
                low, high = low.convert_to("N*mm").value, high.convert_to("N*mm").value
            if low > high:
                raise InvalidAssessmentError(
                    "PRELOAD_BOUNDS_REVERSED",
                    f"{low_field} must not be greater than {high_field}.",
                )


@dataclass(frozen=True, slots=True)
class PreloadBounds:
    """Preload after Eq. 1 and 2. Each bound names what it still needs."""

    initial_maximum: Quantity | None
    maximum: Quantity | None
    minimum: Quantity | None
    missing_maximum: tuple[str, ...]
    missing_minimum: tuple[str, ...]


def _missing(preload: BoltPreloadDefinition, fields: Iterable[str]) -> tuple[str, ...]:
    return tuple(sorted(field for field in fields if getattr(preload, field) is None))


def _stated[T](value: T | None, field: str) -> T:
    if value is None:
        raise InvalidAssessmentError("MISSING_PRELOAD_INPUT", f"{field} is not stated.")
    return value


def _magnitude(value: Quantity | None, unit: str, field: str) -> float:
    return _stated(value, field).convert_to(unit).value


def _thread_lever(preload: BoltPreloadDefinition, friction: float) -> float:
    """Torque in the thread per newton of preload, in mm."""

    pitch_diameter = _magnitude(preload.pitch_diameter, "mm", "pitch_diameter")
    helix = _magnitude(preload.thread_pitch, "mm", "thread_pitch") / (math.pi * pitch_diameter)
    return pitch_diameter / 2.0 * (helix + friction / math.cos(_THREAD_HALF_ANGLE))


def _head_lever(preload: BoltPreloadDefinition, friction: float) -> float:
    """Friction torque under the head per newton of preload, in mm."""

    radius = _magnitude(preload.under_head_diameter, "mm", "under_head_diameter") / 2.0
    return radius * friction


def _torque_per_force(preload: BoltPreloadDefinition, *, largest: bool) -> float:
    """Denominator of Eq. 6.3.14 or 6.3.15 in mm, without prevailing torque."""

    thread = preload.thread_friction_max if largest else preload.thread_friction_min
    head = preload.under_head_friction_max if largest else preload.under_head_friction_min
    return _thread_lever(preload, _stated(thread, "thread_friction")) + _head_lever(
        preload, _stated(head, "under_head_friction")
    )


_TIGHTENING_NEEDS = (
    "torque",
    "torque_tolerance",
    "thread_pitch",
    "pitch_diameter",
    "under_head_diameter",
    "thread_friction_min",
    "thread_friction_max",
    "under_head_friction_min",
    "prevailing_torque_min",
    "prevailing_torque_max",
)


@dataclass(frozen=True, slots=True)
class TighteningCondition:
    """Preload in N and the torque in N*mm that the shank carries with it."""

    name: str
    force_n: float
    shank_torque_nmm: float


def tightening_conditions(
    preload: BoltPreloadDefinition,
) -> tuple[tuple[TighteningCondition, ...], tuple[str, ...]]:
    """Corners that bound the equivalent stress of tightening, or what is missing.

    With the largest torque ``M`` the head holds ``h*F`` and the shank carries
    ``M - h*F``. The equivalent stress is a norm of these two, so along thread
    friction and along prevailing torque it is convex and peaks at an end of
    the interval. Less friction under the head raises both parts. High thread
    friction can govern although its preload is lower.
    """

    missing = _missing(preload, _TIGHTENING_NEEDS)
    if missing:
        return (), missing
    applied = _magnitude(preload.torque, "N*mm", "torque") * (
        1.0 + _stated(preload.torque_tolerance, "torque_tolerance")
    )
    head = _head_lever(preload, _stated(preload.under_head_friction_min, "under_head_friction"))
    found: list[TighteningCondition] = []
    for thread_name, friction in (
        ("min_thread_friction", preload.thread_friction_min),
        ("max_thread_friction", preload.thread_friction_max),
    ):
        lever = _thread_lever(preload, _stated(friction, "thread_friction")) + head
        for torque_name, prevailing in (
            ("min_prevailing_torque", preload.prevailing_torque_min),
            ("max_prevailing_torque", preload.prevailing_torque_max),
        ):
            held = _magnitude(prevailing, "N*mm", "prevailing_torque")
            force = max(0.0, applied - held) / lever
            found.append(
                TighteningCondition(
                    f"{thread_name}_{torque_name}", force, applied - head * force
                )
            )
    return tuple(found), ()


def _initial_preload(preload: BoltPreloadDefinition, *, largest: bool) -> float:
    """Initial preload in newtons. Every input it reads is present."""

    torque_tolerance = _stated(preload.torque_tolerance, "torque_tolerance")
    tolerance = 1.0 + torque_tolerance if largest else 1.0 - torque_tolerance
    if preload.method is PreloadMethod.NOMINAL_PRELOAD:
        variation = _stated(preload.preload_scatter, "preload_scatter")
        scatter = 1.0 + variation if largest else 1.0 - variation
        return tolerance * scatter * _magnitude(preload.nominal_preload, "N", "nominal_preload")
    prevailing = preload.prevailing_torque_min if largest else preload.prevailing_torque_max
    # The largest preload needs the smallest friction, and the other way round.
    clamping = tolerance * _magnitude(preload.torque, "N*mm", "torque") - _magnitude(
        prevailing, "N*mm", "prevailing_torque"
    )
    return max(0.0, clamping) / _torque_per_force(preload, largest=not largest)


def _needed(preload: BoltPreloadDefinition, *, largest: bool) -> tuple[str, ...]:
    if preload.method is PreloadMethod.NOMINAL_PRELOAD:
        return ("torque_tolerance", *_NOMINAL_FIELDS)
    friction, prevailing = ("min", "min") if largest else ("max", "max")
    return (
        "torque_tolerance",
        "torque",
        "thread_pitch",
        "pitch_diameter",
        "under_head_diameter",
        f"thread_friction_{friction}",
        f"under_head_friction_{friction}",
        f"prevailing_torque_{prevailing}",
    )


def _confidence(preload: BoltPreloadDefinition) -> float:
    fields = _COMMON_QUANTITIES + _TORQUE_QUANTITIES
    values = [preload.nominal_preload, *(getattr(preload, item[0]) for item in fields)]
    return min((item.confidence for item in values if item is not None), default=1.0)


def preload_bounds(preload: BoltPreloadDefinition) -> PreloadBounds:
    """``Pp-max`` and ``Pp-min`` of NASA-STD-5020B Eq. 1 and 2."""

    source = (
        "NASA-STD-5020B Eq. 1 to 4"
        if preload.method is PreloadMethod.NOMINAL_PRELOAD
        else "ECSS-E-HB-32-23A Rev.1 Eq. 6.3.12 to 6.3.15; NASA-STD-5020B Eq. 1 and 2"
    )
    confidence = _confidence(preload)

    def newtons(value: float, name: str) -> Quantity:
        return Quantity(value, "N", Provenance.DERIVED, confidence, f"{source}; {name}")

    unsupported: tuple[str, ...] = ()
    scatter, basis = preload.preload_scatter, preload.scatter_basis
    if scatter is not None and basis is not None:
        if scatter < UNTESTED_SCATTER_MINIMUM.get(basis, 0.0):
            unsupported = (SCATTER_TOO_SMALL,)
    missing_initial = (*_missing(preload, _needed(preload, largest=True)), *unsupported)
    initial = None if missing_initial else _initial_preload(preload, largest=True)
    missing_maximum = tuple(
        sorted((*missing_initial, *_missing(preload, ("thermal_gain",))))
    )
    maximum = None
    if initial is not None and preload.thermal_gain is not None:
        maximum = initial + preload.thermal_gain.convert_to("N").value
    losses = ("relaxation_fraction", "creep_loss", "thermal_loss")
    missing_minimum = (
        *_missing(preload, (*_needed(preload, largest=False), *losses)),
        *unsupported,
    )
    minimum = None
    if not missing_minimum:
        kept = 1.0 - _stated(preload.relaxation_fraction, "relaxation_fraction")
        first = _initial_preload(preload, largest=False)
        minimum = (
            first * kept
            - _magnitude(preload.creep_loss, "N", "creep_loss")
            - _magnitude(preload.thermal_loss, "N", "thermal_loss")
        )
        if minimum <= first * _REL_TOL:
            minimum = 0.0
    return PreloadBounds(
        initial_maximum=None if initial is None else newtons(initial, "maximum initial preload"),
        maximum=None if maximum is None else newtons(maximum, "maximum preload"),
        minimum=None if minimum is None else newtons(minimum, "minimum preload"),
        missing_maximum=missing_maximum,
        missing_minimum=missing_minimum,
    )


@dataclass(frozen=True, slots=True)
class PreloadedJointSettings:
    """Project factors and the checks the author requires for preloaded bolts.

    Authored loads are ultimate. ``ultimate_to_limit_ratio`` is what divides
    them to get the limit load. No factor has a default: without it the check
    stays incomplete. A check that is not required is reported as not assessed.
    """

    ultimate_to_limit_ratio: float | None = None
    fitting_factor: float | None = None
    separation_factor: float | None = None
    slip_factor: float | None = None
    yield_factor: float | None = None
    require_separation: bool = True
    require_slip: bool = True
    require_yield: bool = True
    require_crushing: bool = True
    require_tightening: bool = True

    def __post_init__(self) -> None:
        for field in (
            "ultimate_to_limit_ratio",
            "fitting_factor",
            "separation_factor",
            "slip_factor",
            "yield_factor",
        ):
            value = getattr(self, field)
            if value is not None and (
                type(value) is not float or not math.isfinite(value) or value < 1.0
            ):
                raise InvalidAssessmentError(
                    "INVALID_PRELOADED_JOINT_FACTOR",
                    f"{field} must be a finite float of at least 1.",
                )
        for field in (
            "require_separation",
            "require_slip",
            "require_yield",
            "require_crushing",
            "require_tightening",
        ):
            if type(getattr(self, field)) is not bool:
                raise InvalidAssessmentError(
                    "INVALID_PRELOADED_JOINT_SETTING", f"{field} must be a bool."
                )


DEFAULT_PRELOADED_JOINT_SETTINGS = PreloadedJointSettings()
