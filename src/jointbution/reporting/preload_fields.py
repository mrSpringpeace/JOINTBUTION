"""Order and display units of the preload inputs. The window and the report share it."""

from __future__ import annotations

# None marks a dimensionless number.
PRELOAD_FIELDS: tuple[tuple[str, str | None], ...] = (
    ("nominal_preload", "N"),
    ("preload_scatter", None),
    ("torque", "N*m"),
    ("torque_tolerance", None),
    ("prevailing_torque_min", "N*m"),
    ("prevailing_torque_max", "N*m"),
    ("thread_pitch", "mm"),
    ("pitch_diameter", "mm"),
    ("under_head_diameter", "mm"),
    ("thread_friction_min", None),
    ("thread_friction_max", None),
    ("under_head_friction_min", None),
    ("under_head_friction_max", None),
    ("relaxation_fraction", None),
    ("creep_loss", "N"),
    ("thermal_gain", "N"),
    ("thermal_loss", "N"),
    ("required_clamp", "N"),
    ("smallest_bearing_area", "mm**2"),
    ("faying_friction", None),
)
FACTOR_FIELDS = (
    "ultimate_to_limit_ratio",
    "fitting_factor",
    "separation_factor",
    "slip_factor",
    "yield_factor",
)
REQUIREMENT_FIELDS = (
    "require_separation",
    "require_slip",
    "require_yield",
    "require_crushing",
    "require_tightening",
)
