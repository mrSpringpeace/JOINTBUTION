"""Structural invariants of the linear R1 scalar-stiffness method."""

from __future__ import annotations

import math

import pytest
from tests.conftest import r0_force, r0_moment, r1_by_id, r1_fastener, r1_solve

from jointbution.core import (
    PlanarForce,
    ScalarStiffnessFastener,
    ScalarStiffnessGroupResult,
)

REL = 1.0e-9
ABS = 1.0e-8


def _points(scale: float = 1.0) -> tuple[ScalarStiffnessFastener, ...]:
    return (
        r1_fastener("A", -12.0, 5.0, 100.0 * scale),
        r1_fastener("B", 7.0, -9.0, 350.0 * scale),
        r1_fastener("C", 18.0, 14.0, 80.0 * scale),
    )


def _forces() -> tuple[PlanarForce, ...]:
    return (
        r0_force(2700.0, -1300.0, 20.0, -4.0),
        r0_force(-250.0, 600.0, -3.0, 8.0),
    )


def _assert_same_forces(
    left: ScalarStiffnessGroupResult,
    right: ScalarStiffnessGroupResult,
) -> None:
    left_rows = r1_by_id(left)
    right_rows = r1_by_id(right)
    assert left_rows.keys() == right_rows.keys()
    for fastener_id in left_rows:
        assert left_rows[fastener_id].qx_n == pytest.approx(
            right_rows[fastener_id].qx_n,
            rel=REL,
            abs=ABS,
        )
        assert left_rows[fastener_id].qy_n == pytest.approx(
            right_rows[fastener_id].qy_n,
            rel=REL,
            abs=ABS,
        )


def test_permutation_preserves_physics_by_identity() -> None:
    points = _points()
    original = r1_solve(points, _forces(), (r0_moment(900.0),))
    permuted = r1_solve((points[2], points[0], points[1]), _forces(), (r0_moment(900.0),))

    _assert_same_forces(original, permuted)
    assert permuted.displacement.ux_at_stiffness_center_mm == pytest.approx(
        original.displacement.ux_at_stiffness_center_mm,
        rel=REL,
        abs=ABS,
    )
    assert permuted.displacement.uy_at_stiffness_center_mm == pytest.approx(
        original.displacement.uy_at_stiffness_center_mm,
        rel=REL,
        abs=ABS,
    )
    assert permuted.displacement.theta_z_rad == pytest.approx(
        original.displacement.theta_z_rad,
        rel=REL,
        abs=ABS,
    )


def test_rigid_translation_of_geometry_and_load_points_preserves_response() -> None:
    dx_mm = 2.0e7
    dy_mm = -3.0e7
    original = r1_solve(_points(), _forces(), (r0_moment(900.0),))
    translated_points = tuple(
        r1_fastener(
            point.fastener_id,
            point.x_mm + dx_mm,
            point.y_mm + dy_mm,
            point.stiffness_n_per_mm,
        )
        for point in _points()
    )
    translated_forces = tuple(
        r0_force(
            force.fx_n,
            force.fy_n,
            force.x_mm + dx_mm,
            force.y_mm + dy_mm,
        )
        for force in _forces()
    )
    translated = r1_solve(translated_points, translated_forces, (r0_moment(900.0),))

    _assert_same_forces(original, translated)
    assert translated.displacement.ux_at_stiffness_center_mm == pytest.approx(
        original.displacement.ux_at_stiffness_center_mm,
        rel=REL,
        abs=ABS,
    )
    assert translated.displacement.theta_z_rad == pytest.approx(
        original.displacement.theta_z_rad,
        rel=REL,
        abs=ABS,
    )


def test_rigid_rotation_rotates_connector_forces_and_preserves_magnitudes() -> None:
    angle_rad = 0.713
    cosine = math.cos(angle_rad)
    sine = math.sin(angle_rad)

    def rotate(x_value: float, y_value: float) -> tuple[float, float]:
        return (
            cosine * x_value - sine * y_value,
            sine * x_value + cosine * y_value,
        )

    original = r1_solve(_points(), _forces(), (r0_moment(900.0),))
    rotated_points = tuple(
        r1_fastener(
            point.fastener_id,
            *rotate(point.x_mm, point.y_mm),
            point.stiffness_n_per_mm,
        )
        for point in _points()
    )
    rotated_forces = tuple(
        r0_force(
            *rotate(force.fx_n, force.fy_n),
            *rotate(force.x_mm, force.y_mm),
        )
        for force in _forces()
    )
    rotated = r1_solve(rotated_points, rotated_forces, (r0_moment(900.0),))
    original_rows = r1_by_id(original)
    rotated_rows = r1_by_id(rotated)

    for fastener_id, row in original_rows.items():
        expected_qx, expected_qy = rotate(row.qx_n, row.qy_n)
        assert rotated_rows[fastener_id].qx_n == pytest.approx(expected_qx, rel=REL, abs=ABS)
        assert rotated_rows[fastener_id].qy_n == pytest.approx(expected_qy, rel=REL, abs=ABS)
        assert rotated_rows[fastener_id].magnitude_n == pytest.approx(
            row.magnitude_n,
            rel=REL,
            abs=ABS,
        )


def test_common_stiffness_factor_preserves_forces_and_inversely_scales_motion() -> None:
    base = r1_solve(_points(), _forces(), (r0_moment(900.0),))
    scaled = r1_solve(_points(10.0), _forces(), (r0_moment(900.0),))

    _assert_same_forces(base, scaled)
    assert scaled.displacement.ux_at_stiffness_center_mm == pytest.approx(
        base.displacement.ux_at_stiffness_center_mm / 10.0,
        rel=REL,
        abs=ABS,
    )
    assert scaled.displacement.uy_at_stiffness_center_mm == pytest.approx(
        base.displacement.uy_at_stiffness_center_mm / 10.0,
        rel=REL,
        abs=ABS,
    )
    assert base.displacement.theta_z_rad is not None
    assert scaled.displacement.theta_z_rad == pytest.approx(
        base.displacement.theta_z_rad / 10.0,
        rel=REL,
        abs=ABS,
    )
    assert scaled.strain_energy_n_mm == pytest.approx(
        base.strain_energy_n_mm / 10.0,
        rel=REL,
        abs=ABS,
    )


def test_load_homogeneity_and_superposition_hold_by_connector_component() -> None:
    points = _points()
    case_a = r1_solve(points, (r0_force(1000.0, 0.0, 2.0, 3.0),))
    case_b = r1_solve(points, (r0_force(0.0, -400.0, -6.0, 5.0),), (r0_moment(700.0),))
    combined = r1_solve(
        points,
        (
            r0_force(1000.0, 0.0, 2.0, 3.0),
            r0_force(0.0, -400.0, -6.0, 5.0),
        ),
        (r0_moment(700.0),),
    )
    doubled = r1_solve(
        points,
        (
            r0_force(2000.0, 0.0, 2.0, 3.0),
            r0_force(0.0, -800.0, -6.0, 5.0),
        ),
        (r0_moment(1400.0),),
    )
    rows_a = r1_by_id(case_a)
    rows_b = r1_by_id(case_b)
    rows_combined = r1_by_id(combined)
    rows_doubled = r1_by_id(doubled)

    for fastener_id in rows_combined:
        assert rows_combined[fastener_id].qx_n == pytest.approx(
            rows_a[fastener_id].qx_n + rows_b[fastener_id].qx_n,
            rel=REL,
            abs=ABS,
        )
        assert rows_combined[fastener_id].qy_n == pytest.approx(
            rows_a[fastener_id].qy_n + rows_b[fastener_id].qy_n,
            rel=REL,
            abs=ABS,
        )
        assert rows_doubled[fastener_id].qx_n == pytest.approx(
            2.0 * rows_combined[fastener_id].qx_n,
            rel=REL,
            abs=ABS,
        )
        assert rows_doubled[fastener_id].qy_n == pytest.approx(
            2.0 * rows_combined[fastener_id].qy_n,
            rel=REL,
            abs=ABS,
        )


@pytest.mark.parametrize(
    ("force", "moment"),
    [
        (r0_force(1000.0, 0.0, 0.0, 0.0), 0.0),
        (r0_force(-300.0, 700.0, 11.0, -4.0), 500.0),
        (r0_force(0.0, 0.0, 0.0, 0.0), -2500.0),
    ],
)
def test_energy_is_nonnegative_and_external_work_is_twice_energy(
    force: PlanarForce,
    moment: float,
) -> None:
    result = r1_solve(_points(), (force,), (r0_moment(moment),))

    assert result.strain_energy_n_mm >= 0.0
    assert result.generalized_external_work_n_mm == pytest.approx(
        2.0 * result.strain_energy_n_mm,
        rel=1.0e-10,
        abs=1.0e-8,
    )
