"""Discriminant tests: physically fatal mutations must not match R0.

These cases keep a ratchet against reversing the moment-shear sign, using
the unweighted centroid, allocating the couple in proportion to weight,
or taking magnitudes before the vector sum.
"""

from __future__ import annotations

import math

from tests.conftest import (
    R0_ANALYTIC_ABS,
    R0_ANALYTIC_REL,
    r0_by_id,
    r0_fastener,
    r0_force,
    r0_moment,
    r0_solve,
    r0_square_points,
)

from jointbution.core import FastenerPoint

_A_MM = 20.0
_F_N = 10000.0
_M_N_MM = 32000.0


def _approx_equal(left: float, right: float) -> bool:
    scale = max(abs(left), abs(right), R0_ANALYTIC_ABS)
    return abs(left - right) <= max(R0_ANALYTIC_ABS, R0_ANALYTIC_REL * scale)


def _unweighted_centroid(
    fasteners: tuple[FastenerPoint, ...],
) -> tuple[float, float]:
    count = float(len(fasteners))
    return (
        sum(point.x_mm for point in fasteners) / count,
        sum(point.y_mm for point in fasteners) / count,
    )


def _mutated_moment_components(
    fasteners: tuple[FastenerPoint, ...],
    mz_n_mm: float,
    *,
    reverse_sign: bool,
    unweighted_center: bool,
) -> dict[str, tuple[float, float]]:
    if unweighted_center:
        centroid_x_mm, centroid_y_mm = _unweighted_centroid(fasteners)
    else:
        total_weight = sum(point.weight for point in fasteners)
        centroid_x_mm = (
            sum(point.weight * point.x_mm for point in fasteners) / total_weight
        )
        centroid_y_mm = (
            sum(point.weight * point.y_mm for point in fasteners) / total_weight
        )
    polar = 0.0
    offsets: list[tuple[str, float, float, float]] = []
    for point in fasteners:
        offset_x = point.x_mm - centroid_x_mm
        offset_y = point.y_mm - centroid_y_mm
        polar += point.weight * (offset_x * offset_x + offset_y * offset_y)
        offsets.append((point.fastener_id, point.weight, offset_x, offset_y))
    # Correct R0: Qx = -share Y, Qy = +share X. Reversed sign is a clockwise couple.
    moment_sign = -1.0 if reverse_sign else 1.0
    mutated: dict[str, tuple[float, float]] = {}
    for fastener_id, weight, offset_x, offset_y in offsets:
        share = weight * mz_n_mm / polar
        mutated[fastener_id] = (
            -moment_sign * share * offset_y,
            moment_sign * share * offset_x,
        )
    return mutated


def _weight_proportional_couple(
    fasteners: tuple[FastenerPoint, ...],
    mz_n_mm: float,
) -> dict[str, float]:
    """Wrong 1-D couple: |Qy| shares M/a in proportion to weight.

    For points at x = ±a this equilibrates about the origin, not about the
    weighted centroid, and yields a 1:3 force ratio instead of equal
    opposite forces.
    """

    a_mm = abs(fasteners[0].x_mm)
    total_weight = sum(point.weight for point in fasteners)
    mutated: dict[str, float] = {}
    for point in fasteners:
        side = 1.0 if point.x_mm > 0.0 else -1.0
        mutated[point.fastener_id] = (
            side * (point.weight / total_weight) * mz_n_mm / a_mm
        )
    return mutated


def test_reversed_moment_sign_disagrees_with_square_pure_moment() -> None:
    fasteners = r0_square_points(_A_MM)
    result = r0_solve(fasteners, free_moments=(r0_moment(_M_N_MM),))
    mutated = _mutated_moment_components(
        fasteners,
        _M_N_MM,
        reverse_sign=True,
        unweighted_center=False,
    )
    by_id = r0_by_id(result)
    for fastener_id, x_mm, y_mm in (
        ("NE", _A_MM, _A_MM),
        ("NW", -_A_MM, _A_MM),
        ("SW", -_A_MM, -_A_MM),
        ("SE", _A_MM, -_A_MM),
    ):
        expected_qx = -_M_N_MM * y_mm / (8.0 * _A_MM * _A_MM)
        expected_qy = _M_N_MM * x_mm / (8.0 * _A_MM * _A_MM)
        item = by_id[fastener_id]
        assert _approx_equal(item.qx_n, expected_qx)
        assert _approx_equal(item.qy_n, expected_qy)
        mutated_qx, mutated_qy = mutated[fastener_id]
        assert not _approx_equal(item.qx_n, mutated_qx)
        assert not _approx_equal(expected_qx, mutated_qx)
        assert not _approx_equal(item.qy_n, mutated_qy)


def test_unweighted_centroid_disagrees_with_unequal_pair_moment() -> None:
    fasteners = (
        r0_fastener("L", -_A_MM, 0.0, 1.0),
        r0_fastener("R", _A_MM, 0.0, 3.0),
    )
    result = r0_solve(fasteners, free_moments=(r0_moment(_M_N_MM),))
    mutated = _mutated_moment_components(
        fasteners,
        _M_N_MM,
        reverse_sign=False,
        unweighted_center=True,
    )
    expected_qy = _M_N_MM / (2.0 * _A_MM)
    by_id = r0_by_id(result)
    assert _approx_equal(by_id["L"].qy_n, -expected_qy)
    assert _approx_equal(by_id["R"].qy_n, expected_qy)
    assert not _approx_equal(by_id["L"].qy_n, mutated["L"][1])
    assert not _approx_equal(by_id["R"].qy_n, mutated["R"][1])
    # Unweighted-centre mutation is weight-proportional in this layout.
    assert not _approx_equal(mutated["L"][1], -expected_qy)
    assert not _approx_equal(mutated["R"][1], expected_qy)


def test_weight_proportional_couple_disagrees_with_unequal_pair_moment() -> None:
    fasteners = (
        r0_fastener("L", -_A_MM, 0.0, 1.0),
        r0_fastener("R", _A_MM, 0.0, 3.0),
    )
    result = r0_solve(fasteners, free_moments=(r0_moment(_M_N_MM),))
    mutated = _weight_proportional_couple(fasteners, _M_N_MM)
    by_id = r0_by_id(result)
    expected_qy = _M_N_MM / (2.0 * _A_MM)
    assert _approx_equal(by_id["L"].qy_n, -expected_qy)
    assert _approx_equal(by_id["R"].qy_n, expected_qy)
    assert not _approx_equal(by_id["L"].qy_n, mutated["L"])
    assert not _approx_equal(by_id["R"].qy_n, mutated["R"])
    assert abs(mutated["R"] / mutated["L"] - (-3.0)) < 1e-12


def test_magnitude_before_vector_sum_disagrees_with_mixed_load() -> None:
    fasteners = r0_square_points(_A_MM)
    result = r0_solve(
        fasteners,
        forces=(r0_force(_F_N, 0.0, 0.0, 0.0),),
        free_moments=(r0_moment(_M_N_MM),),
    )
    by_id = r0_by_id(result)
    item = by_id["NE"]
    expected_direct_qx = _F_N / 4.0
    expected_moment_qx = -_M_N_MM * _A_MM / (8.0 * _A_MM * _A_MM)
    expected_moment_qy = _M_N_MM * _A_MM / (8.0 * _A_MM * _A_MM)
    expected_qx = expected_direct_qx + expected_moment_qx
    expected_qy = expected_moment_qy
    expected_magnitude = math.hypot(expected_qx, expected_qy)
    mutated_magnitude = math.hypot(expected_direct_qx, 0.0) + math.hypot(
        expected_moment_qx,
        expected_moment_qy,
    )
    assert _approx_equal(item.qx_n, expected_qx)
    assert _approx_equal(item.qy_n, expected_qy)
    assert _approx_equal(item.magnitude_n, expected_magnitude)
    assert not _approx_equal(item.magnitude_n, mutated_magnitude)
    assert mutated_magnitude > item.magnitude_n
    # Components are not collinear, so the triangle inequality is strict.
    assert abs(expected_moment_qy) > R0_ANALYTIC_ABS
