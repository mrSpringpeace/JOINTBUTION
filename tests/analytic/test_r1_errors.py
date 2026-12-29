"""Loud R1 input, mechanism, and implementation-boundary checks."""

from __future__ import annotations

import inspect
import math

import pytest
from tests.conftest import r0_force, r0_moment, r1_fastener, r1_solve

from jointbution.core import (
    DomainError,
    InvalidScalarStiffnessGroupError,
    R1LoadedMechanismError,
    R1NumericalError,
    ScalarStiffnessFastener,
    ScalarStiffnessGroupInput,
    solve_scalar_stiffness_group,
)
from jointbution.core.physics import r1 as r1_module


def test_a08_one_location_with_free_moment_is_loaded_mechanism() -> None:
    with pytest.raises(R1LoadedMechanismError) as exc_info:
        r1_solve(
            (r1_fastener("only", 0.0, 0.0, 1000.0),),
            free_moments=(r0_moment(1.0),),
        )
    assert exc_info.value.code == "LOADED_MECHANISM"
    assert isinstance(exc_info.value, DomainError)


@pytest.mark.parametrize("stiffness", [0.0, -1.0])
def test_a12_non_positive_stiffness_is_rejected(stiffness: float) -> None:
    with pytest.raises(InvalidScalarStiffnessGroupError) as exc_info:
        ScalarStiffnessFastener("A", 0.0, 0.0, stiffness)
    assert exc_info.value.code == "NON_POSITIVE_STIFFNESS"


@pytest.mark.parametrize("stiffness", [math.nan, math.inf, -math.inf])
def test_a12_non_finite_stiffness_is_rejected(stiffness: float) -> None:
    with pytest.raises(InvalidScalarStiffnessGroupError) as exc_info:
        ScalarStiffnessFastener("A", 0.0, 0.0, stiffness)
    assert exc_info.value.code == "NON_FINITE_VALUE"


def test_a12_boolean_stiffness_is_rejected() -> None:
    with pytest.raises(InvalidScalarStiffnessGroupError) as exc_info:
        ScalarStiffnessFastener("A", 0.0, 0.0, True)
    assert exc_info.value.code == "INVALID_VALUE_TYPE"


@pytest.mark.parametrize("field", ["x_mm", "y_mm"])
@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_a12_non_finite_coordinate_is_rejected(field: str, value: float) -> None:
    values = {
        "fastener_id": "A",
        "x_mm": 0.0,
        "y_mm": 0.0,
        "stiffness_n_per_mm": 1.0,
        field: value,
    }
    with pytest.raises(InvalidScalarStiffnessGroupError) as exc_info:
        ScalarStiffnessFastener(**values)  # type: ignore[arg-type]
    assert exc_info.value.code == "NON_FINITE_VALUE"


@pytest.mark.parametrize("fastener_id", ["", " ", " A", "A "])
def test_a12_invalid_fastener_id_is_rejected(fastener_id: str) -> None:
    with pytest.raises(InvalidScalarStiffnessGroupError) as exc_info:
        ScalarStiffnessFastener(fastener_id, 0.0, 0.0, 1.0)
    assert exc_info.value.code == "EMPTY_FASTENER_ID"


def test_a12_non_string_fastener_id_is_rejected() -> None:
    with pytest.raises(InvalidScalarStiffnessGroupError) as exc_info:
        ScalarStiffnessFastener(1, 0.0, 0.0, 1.0)  # type: ignore[arg-type]
    assert exc_info.value.code == "INVALID_FASTENER_ID_TYPE"


def test_a12_empty_group_is_rejected() -> None:
    with pytest.raises(InvalidScalarStiffnessGroupError) as exc_info:
        ScalarStiffnessGroupInput(fasteners=())
    assert exc_info.value.code == "EMPTY_GROUP"


def test_a12_duplicate_ids_are_rejected_even_at_different_positions() -> None:
    with pytest.raises(InvalidScalarStiffnessGroupError) as exc_info:
        ScalarStiffnessGroupInput(
            fasteners=(
                r1_fastener("A", 0.0, 0.0),
                r1_fastener("A", 10.0, 0.0),
            )
        )
    assert exc_info.value.code == "DUPLICATE_FASTENER_ID"


def test_a12_coincident_distinct_ids_are_preserved() -> None:
    result = r1_solve(
        (
            r1_fastener("A", 3.0, 4.0, 100.0),
            r1_fastener("B", 3.0, 4.0, 300.0),
        ),
        forces=(r0_force(400.0, 0.0, 3.0, 4.0),),
    )

    assert [row.fastener_id for row in result.fasteners] == ["A", "B"]
    assert [row.qx_n for row in result.fasteners] == pytest.approx([100.0, 300.0])
    assert result.displacement.theta_z_rad is None


def test_a12_non_tuple_and_wrong_entry_types_are_rejected() -> None:
    with pytest.raises(InvalidScalarStiffnessGroupError) as list_error:
        ScalarStiffnessGroupInput(fasteners=[r1_fastener("A", 0.0, 0.0)])  # type: ignore[arg-type]
    assert list_error.value.code == "INVALID_COLLECTION_TYPE"

    with pytest.raises(InvalidScalarStiffnessGroupError) as entry_error:
        ScalarStiffnessGroupInput(fasteners=(object(),))  # type: ignore[arg-type]
    assert entry_error.value.code == "INVALID_COLLECTION_TYPE"


def test_wrong_request_type_is_rejected_by_named_domain_error() -> None:
    with pytest.raises(InvalidScalarStiffnessGroupError) as exc_info:
        solve_scalar_stiffness_group(object())  # type: ignore[arg-type]
    assert exc_info.value.code == "INVALID_REQUEST_TYPE"


def test_finite_inputs_that_overflow_assembly_raise_named_numerical_error() -> None:
    request = ScalarStiffnessGroupInput(
        fasteners=(
            r1_fastener("A", -1.0e308, 0.0, 1.0e308),
            r1_fastener("B", 1.0e308, 0.0, 1.0e308),
        )
    )
    with pytest.raises(R1NumericalError) as exc_info:
        solve_scalar_stiffness_group(request)
    assert exc_info.value.code == "NON_FINITE_ASSEMBLY"


def test_solver_source_has_no_inverse_pseudoinverse_rounding_or_residual_patch() -> None:
    source = inspect.getsource(r1_module)
    assert "linalg.inv(" not in source
    assert "pinv(" not in source
    assert "round(" not in source
    assert "force_residual_fx_n = 0" not in source
    assert "moment_residual_origin_n_mm = 0" not in source
