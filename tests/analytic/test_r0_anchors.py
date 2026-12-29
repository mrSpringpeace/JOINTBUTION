"""Analytic anchors for method R0.

Expected values are the closed-form results from
``docs/FYZIKA_A_METODY.md`` sections 2-3 and the cases in
``docs/VALIDACE_A_PLAN.md`` section 2. They are not a second copy of the
solver implementation.
"""

from __future__ import annotations

import math
from dataclasses import FrozenInstanceError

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
    r0_square_points,
)

from jointbution.core import (
    R0_METHOD_ID,
    R0_METHOD_REVISION,
    LoadedMechanismError,
    RigidPlanarGroupInput,
    solve_rigid_planar_group,
)

_A_MM = 20.0
_F_N = 10000.0
_M_N_MM = 32000.0


def _approx(value: float) -> object:
    return pytest.approx(value, rel=R0_ANALYTIC_REL, abs=R0_ANALYTIC_ABS)


def test_result_is_immutable_and_cites_r0() -> None:
    result = r0_solve(
        r0_square_points(_A_MM),
        forces=(r0_force(_F_N, 0.0, 0.0, 0.0),),
    )
    assert result.method_id == R0_METHOD_ID == "r0"
    assert result.method_revision == R0_METHOD_REVISION == "0.1"
    assert isinstance(result.fasteners, tuple)
    with pytest.raises(FrozenInstanceError):
        result.centroid_x_mm = 0.0  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        result.fasteners[0].qx_n = 0.0  # type: ignore[misc]


def test_a01_equal_square_concentric_force() -> None:
    fasteners = r0_square_points(_A_MM)
    result = r0_solve(fasteners, forces=(r0_force(_F_N, 0.0, 0.0, 0.0),))
    assert result.centroid_x_mm == _approx(0.0)
    assert result.centroid_y_mm == _approx(0.0)
    assert result.total_weight == _approx(4.0)
    assert [item.fastener_id for item in result.fasteners] == ["NE", "NW", "SW", "SE"]
    for item in result.fasteners:
        assert item.qx_n == _approx(2500.0)
        assert item.qy_n == _approx(0.0)
        assert item.direct_qx_n == _approx(2500.0)
        assert item.direct_qy_n == _approx(0.0)
        assert item.moment_qx_n == _approx(0.0)
        assert item.moment_qy_n == _approx(0.0)
        assert item.magnitude_n == _approx(2500.0)
    assert result.residuals.force_residual_fx_n == _approx(0.0)
    assert result.residuals.force_residual_fy_n == _approx(0.0)
    assert result.residuals.moment_residual_origin_n_mm == _approx(0.0)
    assert_r0_equilibrium(result)


def test_a02_equal_square_pure_moment() -> None:
    fasteners = r0_square_points(_A_MM)
    result = r0_solve(fasteners, free_moments=(r0_moment(_M_N_MM),))
    by_id = r0_by_id(result)
    # Qx = -M y / (8 a^2), Qy = M x / (8 a^2); |Q| = |M| / (4 sqrt(2) a)
    expected_magnitude = abs(_M_N_MM) / (4.0 * math.sqrt(2.0) * _A_MM)
    for fastener_id, x_mm, y_mm in (
        ("NE", _A_MM, _A_MM),
        ("NW", -_A_MM, _A_MM),
        ("SW", -_A_MM, -_A_MM),
        ("SE", _A_MM, -_A_MM),
    ):
        item = by_id[fastener_id]
        expected_qx = -_M_N_MM * y_mm / (8.0 * _A_MM * _A_MM)
        expected_qy = _M_N_MM * x_mm / (8.0 * _A_MM * _A_MM)
        assert item.direct_qx_n == _approx(0.0)
        assert item.direct_qy_n == _approx(0.0)
        assert item.qx_n == _approx(expected_qx)
        assert item.qy_n == _approx(expected_qy)
        assert item.moment_qx_n == _approx(expected_qx)
        assert item.moment_qy_n == _approx(expected_qy)
        assert item.magnitude_n == _approx(expected_magnitude)
    assert by_id["NE"].qx_n < 0.0
    assert by_id["NE"].qy_n > 0.0
    assert by_id["NW"].qx_n < 0.0
    assert by_id["NW"].qy_n < 0.0
    assert by_id["SW"].qx_n > 0.0
    assert by_id["SW"].qy_n < 0.0
    assert by_id["SE"].qx_n > 0.0
    assert by_id["SE"].qy_n > 0.0
    assert result.residuals.moment_residual_centroid_n_mm == _approx(0.0)
    assert_r0_equilibrium(result)


def test_a03_unequal_pair_force_through_weighted_centroid() -> None:
    a_mm = _A_MM
    fasteners = (
        r0_fastener("L", -a_mm, 0.0, 1.0),
        r0_fastener("R", a_mm, 0.0, 3.0),
    )
    centroid_x_mm = a_mm / 2.0
    result = r0_solve(
        fasteners,
        forces=(r0_force(_F_N, 0.0, centroid_x_mm, 0.0),),
    )
    assert result.centroid_x_mm == _approx(centroid_x_mm)
    assert result.centroid_y_mm == _approx(0.0)
    by_id = r0_by_id(result)
    assert by_id["L"].qx_n == _approx(_F_N / 4.0)
    assert by_id["L"].qy_n == _approx(0.0)
    assert by_id["R"].qx_n == _approx(3.0 * _F_N / 4.0)
    assert by_id["R"].qy_n == _approx(0.0)
    assert by_id["L"].moment_qx_n == _approx(0.0)
    assert by_id["R"].moment_qx_n == _approx(0.0)
    assert_r0_equilibrium(result)


def test_a04_unequal_pair_pure_moment_is_not_weight_proportional() -> None:
    a_mm = _A_MM
    fasteners = (
        r0_fastener("L", -a_mm, 0.0, 1.0),
        r0_fastener("R", a_mm, 0.0, 3.0),
    )
    result = r0_solve(fasteners, free_moments=(r0_moment(_M_N_MM),))
    by_id = r0_by_id(result)
    expected_qy = _M_N_MM / (2.0 * a_mm)
    assert by_id["L"].qx_n == _approx(0.0)
    assert by_id["R"].qx_n == _approx(0.0)
    assert by_id["L"].qy_n == _approx(-expected_qy)
    assert by_id["R"].qy_n == _approx(expected_qy)
    # Weight-proportional moment share would be 1:3, not equal-and-opposite.
    assert by_id["L"].qy_n != _approx(-expected_qy / 2.0)
    assert by_id["R"].qy_n != _approx(3.0 * expected_qy / 2.0)
    assert abs(by_id["L"].qy_n) == _approx(abs(by_id["R"].qy_n))
    assert_r0_equilibrium(result)


def test_a06_statically_equivalent_loads_give_the_same_fastener_forces() -> None:
    fasteners = (
        r0_fastener("A", 0.0, 0.0, 1.0),
        r0_fastener("B", 40.0, 0.0, 2.0),
        r0_fastener("C", 10.0, 30.0, 1.5),
    )
    force_a = r0_force(800.0, 100.0, 12.0, -4.0)
    force_b = r0_force(-200.0, 350.0, -6.0, 18.0)
    couple = r0_moment(4500.0)
    distributed = r0_solve(fasteners, forces=(force_a, force_b), free_moments=(couple,))
    fx_n = force_a.fx_n + force_b.fx_n
    fy_n = force_a.fy_n + force_b.fy_n
    mz_origin_n_mm = (
        force_a.x_mm * force_a.fy_n
        - force_a.y_mm * force_a.fx_n
        + force_b.x_mm * force_b.fy_n
        - force_b.y_mm * force_b.fx_n
        + couple.mz_n_mm
    )
    reduced = r0_solve(
        fasteners,
        forces=(r0_force(fx_n, fy_n, 0.0, 0.0),),
        free_moments=(r0_moment(mz_origin_n_mm),),
    )
    assert distributed.reduced_load.fx_n == _approx(reduced.reduced_load.fx_n)
    assert distributed.reduced_load.fy_n == _approx(reduced.reduced_load.fy_n)
    assert distributed.reduced_load.mz_origin_n_mm == _approx(
        reduced.reduced_load.mz_origin_n_mm
    )
    for left, right in zip(distributed.fasteners, reduced.fasteners, strict=True):
        assert left.fastener_id == right.fastener_id
        assert left.qx_n == _approx(right.qx_n)
        assert left.qy_n == _approx(right.qy_n)
        assert left.magnitude_n == _approx(right.magnitude_n)
    assert_r0_equilibrium(distributed)
    assert_r0_equilibrium(reduced)


def test_a07_single_point_force_through_location_returns_the_whole_force() -> None:
    point = r0_fastener("ONLY", 12.0, -8.0, 2.5)
    applied = r0_force(400.0, -150.0, 12.0, -8.0)
    result = r0_solve((point,), forces=(applied,))
    item = result.fasteners[0]
    assert item.qx_n == _approx(400.0)
    assert item.qy_n == _approx(-150.0)
    assert item.direct_qx_n == _approx(400.0)
    assert item.direct_qy_n == _approx(-150.0)
    assert item.moment_qx_n == 0.0
    assert item.moment_qy_n == 0.0
    assert result.j_w_mm2 == 0.0
    assert result.reduced_load.mz_centroid_n_mm == _approx(0.0)
    assert_r0_equilibrium(result)


def test_a07_single_point_accepts_force_whose_line_of_action_passes_through() -> None:
    point = r0_fastener("ONLY", 0.0, 0.0, 1.0)
    # Force (10, 0) applied at (5, 0) has its line of action through the origin.
    result = r0_solve((point,), forces=(r0_force(10.0, 0.0, 5.0, 0.0),))
    assert result.fasteners[0].qx_n == _approx(10.0)
    assert result.fasteners[0].qy_n == _approx(0.0)
    assert result.reduced_load.mz_centroid_n_mm == _approx(0.0)
    assert_r0_equilibrium(result)


def test_single_point_large_global_coordinates_do_not_create_false_moment() -> None:
    point = r0_fastener("ONLY", -124224812698855.88, -8375517236298.75, 1.0)
    applied = r0_force(
        -533831099484.85474,
        -538266916918.03143,
        point.x_mm,
        point.y_mm,
    )
    result = r0_solve((point,), forces=(applied,))
    assert result.reduced_load.mz_centroid_n_mm == 0.0
    assert result.fasteners[0].qx_n == applied.fx_n
    assert result.fasteners[0].qy_n == applied.fy_n
    assert_r0_equilibrium(result)


def test_a08_single_point_rejects_a_free_moment() -> None:
    point = r0_fastener("ONLY", 4.0, 1.0, 1.0)
    with pytest.raises(LoadedMechanismError) as exc_info:
        r0_solve((point,), free_moments=(r0_moment(1.0),))
    assert exc_info.value.code == "LOADED_MECHANISM"


def test_a08_single_point_rejects_an_eccentric_force() -> None:
    point = r0_fastener("ONLY", 0.0, 0.0, 1.0)
    with pytest.raises(LoadedMechanismError) as exc_info:
        r0_solve((point,), forces=(r0_force(10.0, 0.0, 0.0, 5.0),))
    assert exc_info.value.code == "LOADED_MECHANISM"


def test_a09_collinear_distinct_points_are_stable() -> None:
    fasteners = (
        r0_fastener("A", 0.0, 0.0, 1.0),
        r0_fastener("B", 10.0, 0.0, 1.0),
        r0_fastener("C", 25.0, 0.0, 2.0),
    )
    result = r0_solve(
        fasteners,
        forces=(r0_force(300.0, -80.0, 4.0, 6.0),),
        free_moments=(r0_moment(1200.0),),
    )
    assert result.j_w_mm2 > 0.0
    assert len(result.fasteners) == 3
    assert_r0_equilibrium(result)


def test_a09_coincident_points_with_moment_are_a_mechanism() -> None:
    fasteners = (
        r0_fastener("A", 5.0, -3.0, 1.0),
        r0_fastener("B", 5.0, -3.0, 4.0),
    )
    with pytest.raises(LoadedMechanismError) as exc_info:
        r0_solve(fasteners, free_moments=(r0_moment(20.0),))
    assert exc_info.value.code == "LOADED_MECHANISM"


def test_large_coincident_points_cannot_invent_rotational_stiffness() -> None:
    x_mm = 2118883313569248.0
    fasteners = (
        r0_fastener("A", x_mm, 0.0, 6.107337163044295),
        r0_fastener("B", x_mm, 0.0, 5.85391976940883),
        r0_fastener("C", x_mm, 0.0, 1.6679904155225753),
    )
    with pytest.raises(LoadedMechanismError) as exc_info:
        r0_solve(fasteners, free_moments=(r0_moment(100.0),))
    assert exc_info.value.code == "LOADED_MECHANISM"


def test_coincident_points_share_a_concentric_force_by_weight() -> None:
    fasteners = (
        r0_fastener("A", 5.0, -3.0, 1.0),
        r0_fastener("B", 5.0, -3.0, 3.0),
    )
    result = r0_solve(fasteners, forces=(r0_force(400.0, 0.0, 5.0, -3.0),))
    by_id = r0_by_id(result)
    assert by_id["A"].qx_n == _approx(100.0)
    assert by_id["B"].qx_n == _approx(300.0)
    assert result.j_w_mm2 == 0.0
    assert_r0_equilibrium(result)


def test_a10_zero_load_returns_exact_zeros_and_finite_residuals() -> None:
    result = r0_solve(r0_square_points(_A_MM))
    for item in result.fasteners:
        assert item.qx_n == 0.0
        assert item.qy_n == 0.0
        assert item.direct_qx_n == 0.0
        assert item.direct_qy_n == 0.0
        assert item.moment_qx_n == 0.0
        assert item.moment_qy_n == 0.0
        assert item.magnitude_n == 0.0
    residuals = result.residuals
    assert residuals.sum_qx_n == 0.0
    assert residuals.sum_qy_n == 0.0
    assert residuals.force_residual_fx_n == 0.0
    assert residuals.force_residual_fy_n == 0.0
    assert residuals.moment_residual_origin_n_mm == 0.0
    assert residuals.moment_residual_centroid_n_mm == 0.0
    assert residuals.relative_force_residual == 0.0
    assert residuals.relative_moment_residual == 0.0
    assert math.isfinite(residuals.relative_force_residual)
    assert math.isfinite(residuals.relative_moment_residual)
    assert math.isfinite(residuals.force_scale_n)
    assert math.isfinite(residuals.moment_scale_n_mm)
    assert_r0_equilibrium(result)


def test_a11_fastener_at_centroid_carries_no_moment_component() -> None:
    a_mm = _A_MM
    fasteners = (
        r0_fastener("L", -a_mm, 0.0, 1.0),
        r0_fastener("C", a_mm / 2.0, 0.0, 1.0),
        r0_fastener("R", a_mm, 0.0, 3.0),
    )
    result = r0_solve(fasteners, free_moments=(r0_moment(_M_N_MM),))
    center = r0_by_id(result)["C"]
    assert result.centroid_x_mm == _approx(a_mm / 2.0)
    assert center.x_from_centroid_mm == _approx(0.0)
    assert center.moment_qx_n == _approx(0.0)
    assert center.moment_qy_n == _approx(0.0)
    assert center.qx_n == _approx(0.0)
    assert center.qy_n == _approx(0.0)
    assert_r0_equilibrium(result)


def test_input_record_is_frozen() -> None:
    request = RigidPlanarGroupInput(
        fasteners=r0_square_points(_A_MM),
        forces=(r0_force(1.0, 0.0, 0.0, 0.0),),
    )
    with pytest.raises(FrozenInstanceError):
        request.forces = ()  # type: ignore[misc]
    solve_rigid_planar_group(request)
