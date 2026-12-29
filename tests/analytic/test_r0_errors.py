"""Loud domain errors for R0 inputs."""

from __future__ import annotations

import math

import pytest
from tests.conftest import r0_fastener, r0_moment

from jointbution.core import (
    DomainError,
    FastenerPoint,
    FreeMoment,
    InvalidGeometryError,
    InvalidLoadError,
    InvalidRigidGroupError,
    PlanarForce,
    RigidPlanarGroupInput,
)


def _valid_point() -> FastenerPoint:
    return r0_fastener("A", 1.0, 2.0, 1.0)


@pytest.mark.parametrize("weight", [-1.0, 0.0])
def test_non_positive_weight_is_a_loud_error(weight: float) -> None:
    with pytest.raises(InvalidGeometryError) as exc_info:
        FastenerPoint(fastener_id="A", x_mm=0.0, y_mm=0.0, weight=weight)
    assert exc_info.value.code == "NON_POSITIVE_WEIGHT"
    assert isinstance(exc_info.value, DomainError)


@pytest.mark.parametrize("weight", [math.nan, math.inf, -math.inf])
def test_non_finite_weight_is_a_loud_error(weight: float) -> None:
    with pytest.raises(InvalidGeometryError) as exc_info:
        FastenerPoint(fastener_id="A", x_mm=0.0, y_mm=0.0, weight=weight)
    assert exc_info.value.code == "NON_FINITE_VALUE"


def test_boolean_weight_is_rejected() -> None:
    with pytest.raises(InvalidGeometryError) as exc_info:
        FastenerPoint(fastener_id="A", x_mm=0.0, y_mm=0.0, weight=True)
    assert exc_info.value.code == "INVALID_VALUE_TYPE"


@pytest.mark.parametrize("field", ["x_mm", "y_mm"])
@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_non_finite_coordinates_are_loud_errors(field: str, value: float) -> None:
    kwargs = {"fastener_id": "A", "x_mm": 0.0, "y_mm": 0.0, "weight": 1.0, field: value}
    with pytest.raises(InvalidGeometryError) as exc_info:
        FastenerPoint(**kwargs)
    assert exc_info.value.code == "NON_FINITE_VALUE"


@pytest.mark.parametrize("field", ["fx_n", "fy_n", "x_mm", "y_mm"])
@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_non_finite_force_fields_are_loud_errors(field: str, value: float) -> None:
    kwargs = {"fx_n": 1.0, "fy_n": 0.0, "x_mm": 0.0, "y_mm": 0.0, field: value}
    with pytest.raises(InvalidLoadError) as exc_info:
        PlanarForce(**kwargs)
    assert exc_info.value.code == "NON_FINITE_VALUE"


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_non_finite_free_moment_is_a_loud_error(value: float) -> None:
    with pytest.raises(InvalidLoadError) as exc_info:
        FreeMoment(mz_n_mm=value)
    assert exc_info.value.code == "NON_FINITE_VALUE"


def test_boolean_force_component_is_rejected() -> None:
    with pytest.raises(InvalidLoadError) as exc_info:
        PlanarForce(fx_n=True, fy_n=0.0, x_mm=0.0, y_mm=0.0)
    assert exc_info.value.code == "INVALID_VALUE_TYPE"


@pytest.mark.parametrize("fastener_id", ["", "   "])
def test_empty_fastener_id_is_a_loud_error(fastener_id: str) -> None:
    with pytest.raises(InvalidGeometryError) as exc_info:
        FastenerPoint(fastener_id=fastener_id, x_mm=0.0, y_mm=0.0, weight=1.0)
    assert exc_info.value.code == "EMPTY_FASTENER_ID"


@pytest.mark.parametrize("fastener_id", [" A", "A "])
def test_padded_fastener_id_is_a_loud_error(fastener_id: str) -> None:
    with pytest.raises(InvalidGeometryError) as exc_info:
        FastenerPoint(fastener_id=fastener_id, x_mm=0.0, y_mm=0.0, weight=1.0)
    assert exc_info.value.code == "EMPTY_FASTENER_ID"


def test_non_string_fastener_id_is_a_loud_error() -> None:
    with pytest.raises(InvalidGeometryError) as exc_info:
        FastenerPoint(fastener_id=1, x_mm=0.0, y_mm=0.0, weight=1.0)  # type: ignore[arg-type]
    assert exc_info.value.code == "INVALID_FASTENER_ID_TYPE"


def test_duplicate_fastener_ids_are_a_loud_error() -> None:
    with pytest.raises(InvalidRigidGroupError) as exc_info:
        RigidPlanarGroupInput(
            fasteners=(
                r0_fastener("A", 0.0, 0.0),
                r0_fastener("A", 10.0, 0.0),
            )
        )
    assert exc_info.value.code == "DUPLICATE_FASTENER_ID"


def test_empty_group_is_a_loud_error() -> None:
    with pytest.raises(InvalidRigidGroupError) as exc_info:
        RigidPlanarGroupInput(fasteners=())
    assert exc_info.value.code == "EMPTY_GROUP"


def test_list_of_fasteners_is_rejected() -> None:
    with pytest.raises(InvalidRigidGroupError) as exc_info:
        RigidPlanarGroupInput(fasteners=[_valid_point()])  # type: ignore[arg-type]
    assert exc_info.value.code == "INVALID_COLLECTION_TYPE"


def test_wrong_entry_type_in_forces_is_rejected() -> None:
    with pytest.raises(InvalidRigidGroupError) as exc_info:
        RigidPlanarGroupInput(
            fasteners=(_valid_point(),),
            forces=(r0_moment(1.0),),  # type: ignore[arg-type]
        )
    assert exc_info.value.code == "INVALID_COLLECTION_TYPE"


def test_non_tuple_free_moments_are_rejected() -> None:
    with pytest.raises(InvalidRigidGroupError) as exc_info:
        RigidPlanarGroupInput(
            fasteners=(_valid_point(),),
            free_moments=[r0_moment(1.0)],  # type: ignore[arg-type]
        )
    assert exc_info.value.code == "INVALID_COLLECTION_TYPE"
