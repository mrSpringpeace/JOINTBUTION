"""SI and imperial constructions of the same R0 case via Quantity."""

from __future__ import annotations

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

from jointbution.core import Provenance, Quantity


def _approx(value: float) -> object:
    return pytest.approx(value, rel=R0_ANALYTIC_REL, abs=R0_ANALYTIC_ABS)


def _quantity(value: float, unit: str) -> Quantity:
    return Quantity(
        value=value,
        unit=unit,
        provenance=Provenance.USER_PROVIDED,
        confidence=1.0,
        source="synthetic R0 unit invariance",
    )


def _round_trip(value: float, source_unit: str, display_unit: str) -> float:
    return (
        _quantity(value, source_unit)
        .convert_to(display_unit)
        .convert_to(source_unit)
        .value
    )


def test_si_imperial_round_trip_through_quantity_preserves_forces() -> None:
    a_mm = 25.4
    fx_n = 10000.0
    fy_n = -2500.0
    mz_n_mm = 80000.0
    fasteners = r0_square_points(a_mm)
    si_result = r0_solve(
        fasteners,
        forces=(r0_force(fx_n, fy_n, 0.0, 0.0),),
        free_moments=(r0_moment(mz_n_mm),),
    )

    a_mm_rt = _round_trip(a_mm, "mm", "in")
    fx_n_rt = _round_trip(fx_n, "N", "lbf")
    fy_n_rt = _round_trip(fy_n, "N", "lbf")
    mz_n_mm_rt = _round_trip(mz_n_mm, "N*mm", "lbf*in")
    restored = r0_solve(
        r0_square_points(a_mm_rt),
        forces=(r0_force(fx_n_rt, fy_n_rt, 0.0, 0.0),),
        free_moments=(r0_moment(mz_n_mm_rt),),
    )
    si_by_id = r0_by_id(si_result)
    for item in restored.fasteners:
        match = si_by_id[item.fastener_id]
        assert item.qx_n == _approx(match.qx_n)
        assert item.qy_n == _approx(match.qy_n)
        assert item.magnitude_n == _approx(match.magnitude_n)
    assert_r0_equilibrium(si_result)
    assert_r0_equilibrium(restored)


def test_imperial_constructed_case_matches_si_after_canonical_conversion() -> None:
    """1 in square, 2248.0894306 lbf along x, converted to N and mm."""

    a_in = 1.0
    fx_lbf = 2248.0894306
    a_mm = _quantity(a_in, "in").convert_to("mm").value
    fx_n = _quantity(fx_lbf, "lbf").convert_to("N").value
    from_imperial = r0_solve(
        (
            r0_fastener("NE", a_mm, a_mm),
            r0_fastener("NW", -a_mm, a_mm),
            r0_fastener("SW", -a_mm, -a_mm),
            r0_fastener("SE", a_mm, -a_mm),
        ),
        forces=(r0_force(fx_n, 0.0, 0.0, 0.0),),
    )
    from_si = r0_solve(
        r0_square_points(25.4),
        forces=(r0_force(_quantity(fx_lbf, "lbf").convert_to("N").value, 0.0, 0.0, 0.0),),
    )
    imperial_by_id = r0_by_id(from_imperial)
    for item in from_si.fasteners:
        match = imperial_by_id[item.fastener_id]
        assert item.qx_n == _approx(match.qx_n)
        assert item.qy_n == _approx(match.qy_n)
        assert item.qx_n == _approx(fx_n / 4.0)
    assert_r0_equilibrium(from_imperial)
    assert_r0_equilibrium(from_si)
