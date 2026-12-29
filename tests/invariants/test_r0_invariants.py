"""Structural invariances of the R0 closed-form solution."""

from __future__ import annotations

import math

import pytest
from tests.conftest import (
    R0_ANALYTIC_ABS,
    R0_ANALYTIC_REL,
    assert_r0_equilibrium,
    r0_by_id,
    r0_fastener,
    r0_force,
    r0_moment,
    r0_solve,
)


def _approx(value: float) -> object:
    return pytest.approx(value, rel=R0_ANALYTIC_REL, abs=R0_ANALYTIC_ABS)


def _asymmetric_fasteners():
    return (
        r0_fastener("A", 0.0, 0.0, 1.0),
        r0_fastener("B", 30.0, 0.0, 2.0),
        r0_fastener("C", 10.0, 25.0, 1.5),
    )


def _mixed_forces():
    return (r0_force(1200.0, -400.0, 5.0, 8.0),)


def _mixed_moments():
    return (r0_moment(9000.0),)


def test_permutation_of_points_preserves_forces_by_id() -> None:
    fasteners = _asymmetric_fasteners()
    forces = _mixed_forces()
    moments = _mixed_moments()
    original = r0_solve(fasteners, forces=forces, free_moments=moments)
    permuted = r0_solve(
        (fasteners[2], fasteners[0], fasteners[1]),
        forces=forces,
        free_moments=moments,
    )
    assert [item.fastener_id for item in permuted.fasteners] == ["C", "A", "B"]
    original_by_id = r0_by_id(original)
    for item in permuted.fasteners:
        match = original_by_id[item.fastener_id]
        assert item.qx_n == _approx(match.qx_n)
        assert item.qy_n == _approx(match.qy_n)
        assert item.magnitude_n == _approx(match.magnitude_n)
    assert_r0_equilibrium(permuted)


def test_common_translation_preserves_transferred_forces() -> None:
    fasteners = _asymmetric_fasteners()
    forces = _mixed_forces()
    moments = _mixed_moments()
    original = r0_solve(fasteners, forces=forces, free_moments=moments)
    dx_mm = 12.5
    dy_mm = -7.25
    shifted_fasteners = tuple(
        r0_fastener(
            point.fastener_id,
            point.x_mm + dx_mm,
            point.y_mm + dy_mm,
            point.weight,
        )
        for point in fasteners
    )
    shifted_forces = tuple(
        r0_force(force.fx_n, force.fy_n, force.x_mm + dx_mm, force.y_mm + dy_mm)
        for force in forces
    )
    shifted = r0_solve(shifted_fasteners, forces=shifted_forces, free_moments=moments)
    original_by_id = r0_by_id(original)
    for item in shifted.fasteners:
        match = original_by_id[item.fastener_id]
        assert item.qx_n == _approx(match.qx_n)
        assert item.qy_n == _approx(match.qy_n)
        assert item.magnitude_n == _approx(match.magnitude_n)
    assert shifted.centroid_x_mm == _approx(original.centroid_x_mm + dx_mm)
    assert shifted.centroid_y_mm == _approx(original.centroid_y_mm + dy_mm)
    assert_r0_equilibrium(shifted)


def test_common_rotation_rotates_forces_and_preserves_magnitudes() -> None:
    fasteners = _asymmetric_fasteners()
    forces = _mixed_forces()
    moments = _mixed_moments()
    original = r0_solve(fasteners, forces=forces, free_moments=moments)
    angle_rad = math.radians(37.0)
    cos_a = math.cos(angle_rad)
    sin_a = math.sin(angle_rad)

    def _rotate(x_mm: float, y_mm: float) -> tuple[float, float]:
        return (x_mm * cos_a - y_mm * sin_a, x_mm * sin_a + y_mm * cos_a)

    rotated_fasteners = tuple(
        r0_fastener(point.fastener_id, *_rotate(point.x_mm, point.y_mm), point.weight)
        for point in fasteners
    )
    rotated_forces = tuple(
        r0_force(
            *_rotate(force.fx_n, force.fy_n),
            *_rotate(force.x_mm, force.y_mm),
        )
        for force in forces
    )
    rotated = r0_solve(rotated_fasteners, forces=rotated_forces, free_moments=moments)
    original_by_id = r0_by_id(original)
    for item in rotated.fasteners:
        match = original_by_id[item.fastener_id]
        expected_qx, expected_qy = _rotate(match.qx_n, match.qy_n)
        assert item.qx_n == _approx(expected_qx)
        assert item.qy_n == _approx(expected_qy)
        assert item.magnitude_n == _approx(match.magnitude_n)
    assert_r0_equilibrium(rotated)


def test_uniform_positive_weight_scale_preserves_forces() -> None:
    fasteners = _asymmetric_fasteners()
    forces = _mixed_forces()
    moments = _mixed_moments()
    original = r0_solve(fasteners, forces=forces, free_moments=moments)
    scale = 2.5
    scaled_fasteners = tuple(
        r0_fastener(
            point.fastener_id,
            point.x_mm,
            point.y_mm,
            point.weight * scale,
        )
        for point in fasteners
    )
    scaled = r0_solve(scaled_fasteners, forces=forces, free_moments=moments)
    original_by_id = r0_by_id(original)
    for item in scaled.fasteners:
        match = original_by_id[item.fastener_id]
        assert item.qx_n == _approx(match.qx_n)
        assert item.qy_n == _approx(match.qy_n)
        assert item.weight == _approx(match.weight * scale)
    assert scaled.total_weight == _approx(original.total_weight * scale)
    assert_r0_equilibrium(scaled)


def test_load_homogeneity() -> None:
    fasteners = _asymmetric_fasteners()
    forces = _mixed_forces()
    moments = _mixed_moments()
    original = r0_solve(fasteners, forces=forces, free_moments=moments)
    factor = -0.5
    scaled = r0_solve(
        fasteners,
        forces=tuple(
            r0_force(
                force.fx_n * factor,
                force.fy_n * factor,
                force.x_mm,
                force.y_mm,
            )
            for force in forces
        ),
        free_moments=tuple(r0_moment(moment.mz_n_mm * factor) for moment in moments),
    )
    original_by_id = r0_by_id(original)
    for item in scaled.fasteners:
        match = original_by_id[item.fastener_id]
        assert item.qx_n == _approx(match.qx_n * factor)
        assert item.qy_n == _approx(match.qy_n * factor)
    assert_r0_equilibrium(scaled)


def test_load_superposition() -> None:
    fasteners = _asymmetric_fasteners()
    force_only = r0_solve(fasteners, forces=_mixed_forces())
    moment_only = r0_solve(fasteners, free_moments=_mixed_moments())
    combined = r0_solve(
        fasteners,
        forces=_mixed_forces(),
        free_moments=_mixed_moments(),
    )
    force_by_id = r0_by_id(force_only)
    moment_by_id = r0_by_id(moment_only)
    for item in combined.fasteners:
        expected_qx = force_by_id[item.fastener_id].qx_n + moment_by_id[item.fastener_id].qx_n
        expected_qy = force_by_id[item.fastener_id].qy_n + moment_by_id[item.fastener_id].qy_n
        assert item.qx_n == _approx(expected_qx)
        assert item.qy_n == _approx(expected_qy)
        assert item.direct_qx_n == _approx(
            force_by_id[item.fastener_id].direct_qx_n
            + moment_by_id[item.fastener_id].direct_qx_n
        )
        assert item.moment_qy_n == _approx(
            force_by_id[item.fastener_id].moment_qy_n
            + moment_by_id[item.fastener_id].moment_qy_n
        )
    assert_r0_equilibrium(combined)
