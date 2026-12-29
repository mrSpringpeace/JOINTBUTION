"""Figure 9-16 reduction factor. Harness digitization of 2026-10-27.

ECSS-E-HB-32-23A Rev.1 section 9.3.3.2. Only the solid curve portions are
stored. The expected table is written out here so a changed ordinate fails.
"""

from __future__ import annotations

import pytest

from jointbution.core import (
    InvalidAssessmentError,
    NetSectionReductionSource,
    ecss_reduction_factor,
)

_CURVE_1 = (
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
_CURVE_2 = (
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
_CURVE_3 = (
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
_CURVE_4 = (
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
_TABLES = (
    (NetSectionReductionSource.ECSS_CURVE_1, _CURVE_1),
    (NetSectionReductionSource.ECSS_CURVE_2, _CURVE_2),
    (NetSectionReductionSource.ECSS_CURVE_3, _CURVE_3),
    (NetSectionReductionSource.ECSS_CURVE_4, _CURVE_4),
)


def test_every_stored_point_is_returned_exactly() -> None:
    for curve, points in _TABLES:
        for abscissa, value in points:
            assert ecss_reduction_factor(curve, abscissa) == value


def test_interpolation_is_linear_and_stops_at_the_solid_curve() -> None:
    weight = (0.135 - 0.12) / (0.15 - 0.12)
    hand = 0.883 + weight * (0.882 - 0.883)
    assert ecss_reduction_factor(NetSectionReductionSource.ECSS_CURVE_1, 0.135) == hand
    assert hand == 0.8825
    assert ecss_reduction_factor(NetSectionReductionSource.ECSS_CURVE_1, 0.049) is None
    assert ecss_reduction_factor(NetSectionReductionSource.ECSS_CURVE_1, 0.451) is None
    assert ecss_reduction_factor(NetSectionReductionSource.ECSS_CURVE_3, 0.60) == 0.911
    assert ecss_reduction_factor(NetSectionReductionSource.ECSS_CURVE_3, 0.61) is None
    assert ecss_reduction_factor(NetSectionReductionSource.ECSS_CURVE_1, 0.05) == 0.914
    assert ecss_reduction_factor(NetSectionReductionSource.ECSS_CURVE_1, 0.45) == 0.967
    assert ecss_reduction_factor(NetSectionReductionSource.ECSS_CURVE_2, 0.46) is None


def test_an_authored_factor_is_not_a_curve() -> None:
    with pytest.raises(InvalidAssessmentError) as authored:
        ecss_reduction_factor(NetSectionReductionSource.AUTHORED, 0.12)
    assert authored.value.code == "INVALID_REDUCTION_CURVE"
    with pytest.raises(InvalidAssessmentError) as boolean:
        ecss_reduction_factor(
            NetSectionReductionSource.ECSS_CURVE_1,
            True,  # type: ignore[arg-type]
        )
    assert boolean.value.code == "INVALID_HOLE_FRACTION"
    with pytest.raises(InvalidAssessmentError) as integer:
        ecss_reduction_factor(
            NetSectionReductionSource.ECSS_CURVE_1,
            1,  # type: ignore[arg-type]
        )
    assert integer.value.code == "INVALID_HOLE_FRACTION"
