"""Analytical anchors A01-A11 and A13 for the R1 scalar-stiffness method."""

from __future__ import annotations

import math

import pytest
from tests.conftest import (
    R1_ANALYTIC_ABS,
    R1_ANALYTIC_REL,
    assert_r1_equilibrium,
    r0_fastener,
    r0_force,
    r0_moment,
    r0_solve,
    r1_by_id,
    r1_fastener,
    r1_solve,
    r1_square_points,
)


def _close(expected: float) -> pytest.approx:
    return pytest.approx(expected, rel=R1_ANALYTIC_REL, abs=R1_ANALYTIC_ABS)


def test_a01_equal_square_direct_force_displacement_energy_and_matrix() -> None:
    result = r1_solve(
        r1_square_points(10.0, 1000.0),
        forces=(r0_force(10000.0, 0.0, 0.0, 0.0),),
    )

    assert result.stiffness_center_x_mm == _close(0.0)
    assert result.stiffness_center_y_mm == _close(0.0)
    assert result.displacement.ux_at_stiffness_center_mm == _close(2.5)
    assert result.displacement.uy_at_stiffness_center_mm == _close(0.0)
    assert result.displacement.theta_z_rad == _close(0.0)
    assert result.strain_energy_n_mm == _close(12500.0)
    assert result.generalized_external_work_n_mm == _close(25000.0)
    assert result.diagnostics.reference_length_mm == _close(math.sqrt(200.0))
    assert result.diagnostics.condition_number == _close(1.0)
    assert result.diagnostics.numerical_rank == 3
    matrix = result.diagnostics.scaled_group_stiffness_n_per_mm
    for row_index in range(3):
        for column_index in range(3):
            expected = 4000.0 if row_index == column_index else 0.0
            assert matrix[row_index][column_index] == _close(expected)
    for row in result.fasteners:
        assert row.qx_n == _close(2500.0)
        assert row.qy_n == _close(0.0)
        assert row.displacement_x_mm == _close(2.5)
    assert_r1_equilibrium(result)


def test_a02_equal_square_pure_moment_has_correct_rotational_signs() -> None:
    result = r1_solve(
        r1_square_points(10.0, 1000.0),
        free_moments=(r0_moment(40000.0),),
    )
    by_id = r1_by_id(result)

    assert result.displacement.theta_z_rad == _close(0.05)
    assert result.strain_energy_n_mm == _close(1000.0)
    assert result.generalized_external_work_n_mm == _close(2000.0)
    assert by_id["NE"].qx_n == _close(-500.0)
    assert by_id["NE"].qy_n == _close(500.0)
    assert by_id["NW"].qx_n == _close(-500.0)
    assert by_id["NW"].qy_n == _close(-500.0)
    for row in result.fasteners:
        assert row.magnitude_n == _close(707.1067811865476)
    assert_r1_equilibrium(result)


def test_a03_unequal_pair_direct_force_follows_stiffness() -> None:
    a_mm = 10.0
    stiffness = 200.0
    force_n = 8000.0
    result = r1_solve(
        (
            r1_fastener("soft", -a_mm, 0.0, stiffness),
            r1_fastener("stiff", a_mm, 0.0, 3.0 * stiffness),
        ),
        forces=(r0_force(force_n, 0.0, a_mm / 2.0, 0.0),),
    )
    by_id = r1_by_id(result)

    assert result.stiffness_center_x_mm == _close(a_mm / 2.0)
    assert result.displacement.theta_z_rad == _close(0.0)
    assert by_id["soft"].qx_n == _close(force_n / 4.0)
    assert by_id["stiff"].qx_n == _close(3.0 * force_n / 4.0)
    assert_r1_equilibrium(result)


def test_a04_unequal_pair_pure_moment_uses_stiffness_centre() -> None:
    a_mm = 10.0
    stiffness = 200.0
    moment_n_mm = 6000.0
    result = r1_solve(
        (
            r1_fastener("soft", -a_mm, 0.0, stiffness),
            r1_fastener("stiff", a_mm, 0.0, 3.0 * stiffness),
        ),
        free_moments=(r0_moment(moment_n_mm),),
    )
    by_id = r1_by_id(result)

    assert by_id["soft"].qx_n == _close(0.0)
    assert by_id["stiff"].qx_n == _close(0.0)
    assert by_id["soft"].qy_n == _close(-moment_n_mm / (2.0 * a_mm))
    assert by_id["stiff"].qy_n == _close(moment_n_mm / (2.0 * a_mm))
    assert result.displacement.theta_z_rad == _close(
        moment_n_mm / (3.0 * stiffness * a_mm**2)
    )
    assert_r1_equilibrium(result)


def test_a05_nonsymmetric_r1_forces_match_independent_r0_closed_form() -> None:
    points = (
        ("A", -13.0, 4.0, 120.0),
        ("B", 8.0, -9.0, 350.0),
        ("C", 19.0, 11.0, 75.0),
    )
    forces = (
        r0_force(3200.0, -1700.0, 24.0, -6.0),
        r0_force(-400.0, 900.0, -7.0, 3.0),
    )
    moments = (r0_moment(1250.0),)
    r1_result = r1_solve(
        tuple(r1_fastener(*point) for point in points),
        forces=forces,
        free_moments=moments,
    )
    r0_result = r0_solve(
        tuple(r0_fastener(*point) for point in points),
        forces=forces,
        free_moments=moments,
    )
    r1_rows = r1_by_id(r1_result)
    r0_rows = {row.fastener_id: row for row in r0_result.fasteners}

    for fastener_id in r1_rows:
        assert r1_rows[fastener_id].qx_n == _close(r0_rows[fastener_id].qx_n)
        assert r1_rows[fastener_id].qy_n == _close(r0_rows[fastener_id].qy_n)
    assert_r1_equilibrium(r1_result)


def test_a06_equivalent_force_system_does_not_double_count_eccentricity() -> None:
    points = r1_square_points(12.0, 700.0)
    force_at_point = r1_solve(
        points,
        forces=(r0_force(100.0, 200.0, 10.0, -5.0),),
    )
    force_plus_couple = r1_solve(
        points,
        forces=(r0_force(100.0, 200.0, 0.0, 0.0),),
        free_moments=(r0_moment(2500.0),),
    )

    assert force_at_point.fasteners == force_plus_couple.fasteners
    assert force_at_point.displacement == force_plus_couple.displacement


def test_a07_one_location_force_has_undetermined_rotation_without_fake_stiffness() -> None:
    result = r1_solve(
        (r1_fastener("only", 4.0, -3.0, 500.0),),
        forces=(r0_force(1000.0, -500.0, 4.0, -3.0),),
    )
    row = result.fasteners[0]

    assert row.qx_n == _close(1000.0)
    assert row.qy_n == _close(-500.0)
    assert result.displacement.theta_z_rad is None
    assert result.diagnostics.rotation_determined is False
    assert result.diagnostics.numerical_rank == 2
    assert result.diagnostics.condition_number is None
    assert result.diagnostics.scaled_group_stiffness_n_per_mm[2][2] == 0.0
    assert_r1_equilibrium(result)


def test_a09_two_collinear_locations_are_stable() -> None:
    result = r1_solve(
        (
            r1_fastener("left", -10.0, 0.0, 500.0),
            r1_fastener("right", 10.0, 0.0, 500.0),
        ),
        free_moments=(r0_moment(10000.0),),
    )

    assert result.diagnostics.rotation_determined is True
    assert result.diagnostics.numerical_rank == 3
    assert result.displacement.theta_z_rad == _close(0.1)
    assert_r1_equilibrium(result)


def test_a10_unloaded_stable_group_has_zero_response() -> None:
    result = r1_solve(r1_square_points(5.0, 200.0))

    assert result.displacement.ux_at_stiffness_center_mm == 0.0
    assert result.displacement.uy_at_stiffness_center_mm == 0.0
    assert result.displacement.theta_z_rad == 0.0
    assert result.strain_energy_n_mm == 0.0
    assert result.generalized_external_work_n_mm == 0.0
    assert all(row.magnitude_n == 0.0 for row in result.fasteners)
    assert_r1_equilibrium(result)


def test_a11_centre_connector_carries_no_pure_moment_force() -> None:
    result = r1_solve(
        (
            r1_fastener("left", -10.0, 0.0, 1000.0),
            r1_fastener("centre", 0.0, 0.0, 1000.0),
            r1_fastener("right", 10.0, 0.0, 1000.0),
        ),
        free_moments=(r0_moment(20000.0),),
    )

    assert r1_by_id(result)["centre"].magnitude_n == _close(0.0)
    assert_r1_equilibrium(result)


def test_a13_distant_origin_and_large_stiffness_ratio_warn_but_solve() -> None:
    def solve_at(offset: float):
        return r1_solve(
            (
                r1_fastener("stiff", offset, offset, 1.0e12),
                r1_fastener("x", offset + 100.0, offset, 1.0),
                r1_fastener("y", offset, offset + 100.0, 1.0),
            ),
            forces=(r0_force(1000.0, -500.0, offset + 50.0, offset + 25.0),),
            free_moments=(r0_moment(10000.0),),
        )

    near = solve_at(0.0)
    far = solve_at(1.0e9)
    near_rows = r1_by_id(near)
    far_rows = r1_by_id(far)

    assert near.diagnostics.condition_number is not None
    assert near.diagnostics.condition_number > 1.0e8
    assert near.diagnostics.is_ill_conditioned is True
    assert far.diagnostics.is_ill_conditioned is True
    for fastener_id in near_rows:
        assert far_rows[fastener_id].qx_n == pytest.approx(
            near_rows[fastener_id].qx_n,
            rel=1.0e-9,
            abs=1.0e-8,
        )
        assert far_rows[fastener_id].qy_n == pytest.approx(
            near_rows[fastener_id].qy_n,
            rel=1.0e-9,
            abs=1.0e-8,
        )
