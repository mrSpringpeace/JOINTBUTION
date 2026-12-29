"""Domain quantity and closed enumeration contracts."""

import math

import pytest

from jointbution.core import (
    FastenerKind,
    InvalidQuantityError,
    MaterialFamily,
    Provenance,
    Quantity,
)


def _labeled(value: float, unit: str) -> Quantity:
    return Quantity(
        value=value,
        unit=unit,
        provenance=Provenance.USER_PROVIDED,
        confidence=0.75,
        source="synthetic handbook",
        warnings=("rounded input",),
    )


def test_fastener_kind_allows_only_declared_members() -> None:
    assert {member.value for member in FastenerKind} == {"rivet", "stud", "bolt"}
    with pytest.raises(ValueError):
        FastenerKind("washer")


def test_material_family_allows_only_declared_members() -> None:
    assert {member.value for member in MaterialFamily} == {"aluminium_alloy", "steel"}
    with pytest.raises(ValueError):
        MaterialFamily("titanium")


@pytest.mark.parametrize(
    ("source_value", "source_unit", "target_unit"),
    [
        (1.0, "N", "lbf"),
        (25.4, "mm", "in"),
        (1.0, "MPa", "psi"),
    ],
)
def test_quantity_converts_and_preserves_metadata(
    source_value: float,
    source_unit: str,
    target_unit: str,
) -> None:
    original = _labeled(source_value, source_unit)
    converted = original.convert_to(target_unit)
    restored = converted.convert_to(source_unit)
    assert converted.unit == target_unit
    assert converted.value != pytest.approx(0.0)
    assert restored.value == pytest.approx(source_value, rel=1e-12)
    assert restored.unit == source_unit
    assert restored.provenance == original.provenance
    assert restored.confidence == original.confidence
    assert restored.source == original.source
    assert restored.warnings == original.warnings


@pytest.mark.parametrize("unit", ["foobarunit", "not-a-unit"])
def test_invalid_unit_is_a_loud_error(unit: str) -> None:
    with pytest.raises(InvalidQuantityError) as exc_info:
        _labeled(1.0, unit)
    assert exc_info.value.code == "INVALID_UNIT"


def test_nan_and_infinity_are_loud_errors() -> None:
    for invalid in (math.nan, math.inf, -math.inf):
        with pytest.raises(InvalidQuantityError) as exc_info:
            _labeled(invalid, "N")
        assert exc_info.value.code == "NON_FINITE_VALUE"


@pytest.mark.parametrize("confidence", [-0.01, 1.01, math.nan, math.inf])
def test_confidence_outside_unit_interval_is_a_loud_error(confidence: float) -> None:
    with pytest.raises(InvalidQuantityError) as exc_info:
        Quantity(
            value=1.0,
            unit="N",
            provenance=Provenance.USER_PROVIDED,
            confidence=confidence,
        )
    assert exc_info.value.code in {"CONFIDENCE_OUT_OF_RANGE", "NON_FINITE_VALUE"}


def test_dimensionality_mismatch_is_a_loud_error() -> None:
    with pytest.raises(InvalidQuantityError) as exc_info:
        _labeled(1.0, "N").convert_to("mm")
    assert exc_info.value.code == "INVALID_CONVERSION"


def test_boolean_magnitude_is_rejected() -> None:
    with pytest.raises(InvalidQuantityError) as exc_info:
        Quantity(
            value=True,
            unit="N",
            provenance=Provenance.USER_PROVIDED,
            confidence=1.0,
        )
    assert exc_info.value.code == "INVALID_VALUE_TYPE"


def test_blank_source_is_not_treated_as_missing() -> None:
    with pytest.raises(InvalidQuantityError) as exc_info:
        Quantity(
            value=1.0,
            unit="N",
            provenance=Provenance.USER_PROVIDED,
            confidence=1.0,
            source="",
        )
    assert exc_info.value.code == "INVALID_SOURCE"


@pytest.mark.parametrize("source", [" leading", "trailing "])
def test_source_rejects_invisible_edge_whitespace(source: str) -> None:
    with pytest.raises(InvalidQuantityError) as exc_info:
        Quantity(
            value=1.0,
            unit="N",
            provenance=Provenance.USER_PROVIDED,
            confidence=1.0,
            source=source,
        )
    assert exc_info.value.code == "INVALID_SOURCE"


def test_warning_rejects_invisible_edge_whitespace() -> None:
    with pytest.raises(InvalidQuantityError) as exc_info:
        Quantity(
            value=1.0,
            unit="N",
            provenance=Provenance.USER_PROVIDED,
            confidence=1.0,
            warnings=(" trailing ",),
        )
    assert exc_info.value.code == "INVALID_WARNINGS"
