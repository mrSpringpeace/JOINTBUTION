"""ECSS Figure 9-16 reduction factor ``K_R`` for net-section tension.

Harness digitization of 2026-10-27 of ECSS-E-HB-32-23A Rev.1 (6 February
2023) section 9.3.3.2, Figure 9-16. Only the solid, measured portions of
the four curves are stored. Dashed extrapolations drawn on the figure are
not used. The reading accuracy of the digitization is about ±0.01.

Section 9.5.2 reads curve 1 at a hole fraction of 0.12 as approximately
0.9. This table returns 0.883 there. Linear interpolation is in the hole
fraction ``Σd/W``. A fraction outside the first and last stored abscissa
of that curve has no factor.

The four curves are the alloy groups named on the figure:

1. Al-Cu naturally aged sheet and plate.
2. Al-Cu / Al-Zn artificially aged sheet and plate.
3. Al-Cu naturally aged extruded bar.
4. Al-Cu artificially aged extruded bar.
"""

from __future__ import annotations

import math

from jointbution.core.assessment.enums import NetSectionReductionSource
from jointbution.core.errors import InvalidAssessmentError

# Abscissa is Σd/W. Ordinate is K_R. Points are the solid curve only.
_CURVE_1: tuple[tuple[float, float], ...] = (
    (0.05, 0.914),
    (0.06, 0.905),
    (0.08, 0.893),
    (0.10, 0.886),
    (0.12, 0.883),
    (0.15, 0.882),
    (0.20, 0.888),
    (0.25, 0.902),
    (0.30, 0.918),
    (0.35, 0.934),
    (0.40, 0.951),
    (0.45, 0.967),
)
_CURVE_2: tuple[tuple[float, float], ...] = (
    (0.05, 0.975),
    (0.06, 0.975),
    (0.08, 0.975),
    (0.10, 0.975),
    (0.12, 0.975),
    (0.15, 0.975),
    (0.20, 0.975),
    (0.25, 0.975),
    (0.30, 0.973),
    (0.35, 0.973),
    (0.40, 0.972),
    (0.45, 0.973),
)
_CURVE_3: tuple[tuple[float, float], ...] = (
    (0.05, 0.844),
    (0.06, 0.828),
    (0.08, 0.806),
    (0.10, 0.793),
    (0.12, 0.787),
    (0.15, 0.785),
    (0.20, 0.798),
    (0.25, 0.812),
    (0.30, 0.826),
    (0.35, 0.839),
    (0.40, 0.854),
    (0.45, 0.867),
    (0.50, 0.881),
    (0.55, 0.895),
    (0.60, 0.911),
)
_CURVE_4: tuple[tuple[float, float], ...] = (
    (0.05, 0.940),
    (0.06, 0.932),
    (0.08, 0.925),
    (0.10, 0.925),
    (0.12, 0.928),
    (0.15, 0.933),
    (0.20, 0.942),
    (0.25, 0.950),
    (0.30, 0.958),
    (0.35, 0.966),
    (0.40, 0.972),
    (0.45, 0.980),
)


def _table(curve: NetSectionReductionSource) -> tuple[tuple[float, float], ...]:
    if curve is NetSectionReductionSource.ECSS_CURVE_1:
        return _CURVE_1
    if curve is NetSectionReductionSource.ECSS_CURVE_2:
        return _CURVE_2
    if curve is NetSectionReductionSource.ECSS_CURVE_3:
        return _CURVE_3
    if curve is NetSectionReductionSource.ECSS_CURVE_4:
        return _CURVE_4
    raise InvalidAssessmentError(
        "INVALID_REDUCTION_CURVE",
        "ecss_reduction_factor reads one of the four Figure 9-16 curves; "
        "an authored factor is not a curve.",
    )


def ecss_reduction_factor(
    curve: NetSectionReductionSource,
    hole_fraction: float,
) -> float | None:
    """Return ``K_R`` on one Figure 9-16 curve, or None outside its range.

    ``hole_fraction`` is ``Σd/W``. An authored reduction source is
    ``INVALID_REDUCTION_CURVE``; that choice stores its own factor and does
    not read the figure. A fraction equal to a stored abscissa returns that
    stored ordinate. Between two stored abscissae the ordinate is the
    linear interpolation. Below the first or above the last stored abscissa
    of the selected curve the result is None.
    """

    if not isinstance(curve, NetSectionReductionSource):
        raise InvalidAssessmentError(
            "INVALID_REDUCTION_CURVE",
            "curve must be a NetSectionReductionSource member.",
        )
    if curve is NetSectionReductionSource.AUTHORED:
        raise InvalidAssessmentError(
            "INVALID_REDUCTION_CURVE",
            "ecss_reduction_factor reads one of the four Figure 9-16 curves; "
            "an authored factor is not a curve.",
        )
    if isinstance(hole_fraction, bool) or not isinstance(hole_fraction, float):
        raise InvalidAssessmentError(
            "INVALID_HOLE_FRACTION",
            "hole_fraction must be a finite float; bool and int are rejected.",
        )
    if not math.isfinite(hole_fraction):
        raise InvalidAssessmentError(
            "INVALID_HOLE_FRACTION",
            "hole_fraction must be finite.",
        )
    table = _table(curve)
    first = table[0][0]
    last = table[-1][0]
    if hole_fraction < first or hole_fraction > last:
        return None
    for index, (abscissa, value) in enumerate(table):
        if hole_fraction == abscissa:
            return value
        if index == len(table) - 1:
            break
        next_abscissa, next_value = table[index + 1]
        if hole_fraction < next_abscissa:
            weight = (hole_fraction - abscissa) / (next_abscissa - abscissa)
            return value + weight * (next_value - value)
    return table[-1][1]
