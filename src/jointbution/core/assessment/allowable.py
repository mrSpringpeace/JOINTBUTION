"""Immutable allowable claims with applicability and source provenance."""

from __future__ import annotations

import math
from dataclasses import dataclass

from jointbution.core.assessment._validation import (
    require_enum,
    require_nonblank,
    require_optional_nonblank,
    require_unique_strings,
)
from jointbution.core.assessment.enums import (
    AllowableBasis,
    AllowableProperty,
    JointConfiguration,
    StatisticalBasis,
)
from jointbution.core.assessment.source import AssessmentSource
from jointbution.core.enums import FastenerKind, MaterialFamily
from jointbution.core.errors import InvalidAssessmentError, InvalidQuantityError
from jointbution.core.quantities import Quantity

_YIELD_PROPERTIES = frozenset(
    {
        AllowableProperty.FTY,
        AllowableProperty.FCY,
        AllowableProperty.FBRY,
    }
)
_ULTIMATE_PROPERTIES = frozenset(
    {
        AllowableProperty.FTU,
        AllowableProperty.FSU,
        AllowableProperty.FBRU,
    }
)
_BEARING_PROPERTIES = frozenset(
    {
        AllowableProperty.FBRU,
        AllowableProperty.FBRY,
    }
)
_MATERIAL_STRESS_QUALIFIERS = (
    "material_family",
    "material_designation",
    "product_form",
    "condition",
    "direction",
)


@dataclass(frozen=True, slots=True)
class QuantityRange:
    """Inclusive authored bounds. Stored Quantity objects are not rewritten.

    Compatibility is checked by converting the minimum into the maximum's
    unit. The converted minimum must not exceed the maximum. Equal bounds
    remain a valid point range.
    """

    minimum: Quantity
    maximum: Quantity

    def __post_init__(self) -> None:
        if not isinstance(self.minimum, Quantity) or not isinstance(self.maximum, Quantity):
            raise InvalidAssessmentError(
                "INVALID_RANGE_MEMBER",
                "minimum and maximum must both be Quantity instances.",
            )
        try:
            converted_minimum = self.minimum.convert_to(self.maximum.unit)
        except InvalidQuantityError as exc:
            raise InvalidAssessmentError(
                "INCOMPATIBLE_RANGE_DIMENSIONS",
                "minimum and maximum must be dimensionally compatible.",
            ) from exc
        if converted_minimum.value > self.maximum.value:
            raise InvalidAssessmentError(
                "REVERSED_RANGE",
                "converted minimum must not exceed maximum.",
            )


def _require_range_dimension(
    value: QuantityRange | None,
    *,
    field: str,
    target_unit: str,
    code: str,
) -> None:
    if value is None:
        return
    try:
        value.minimum.convert_to(target_unit)
        value.maximum.convert_to(target_unit)
    except InvalidQuantityError as exc:
        raise InvalidAssessmentError(
            code,
            f"{field} bounds must be convertible to {target_unit}.",
        ) from exc


@dataclass(frozen=True, slots=True)
class AllowableApplicability:
    """Claimed window of use. Missing qualifiers stay None; they are not inferred.

    ``diameter_range``, when present, is a fastener diameter window; stored
    Quantity objects are not rewritten. ``edge_distance_ratio``, when
    present, is the dimensionless edge-distance ratio e/D of a bearing
    claim. It is stored as authored. ``statistical_basis`` None is a
    single-value claim, not an inferred A or B basis. ``joint_configuration``
    None means this claim states no joint configuration, as with a
    parent-material coupon. It does not mean the claim covers every
    configuration.
    """

    material_family: MaterialFamily | None
    fastener_kind: FastenerKind | None
    material_designation: str | None
    product_form: str | None
    condition: str | None
    direction: str | None
    thickness_range: QuantityRange | None
    diameter_range: QuantityRange | None
    edge_distance_ratio: Quantity | None
    temperature_range: QuantityRange | None
    statistical_basis: StatisticalBasis | None
    joint_configuration: JointConfiguration | None
    limitations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.material_family is not None and not isinstance(
            self.material_family, MaterialFamily
        ):
            raise InvalidAssessmentError(
                "INVALID_MATERIAL_FAMILY",
                "material_family must be None or a MaterialFamily member.",
            )
        if self.fastener_kind is not None and not isinstance(self.fastener_kind, FastenerKind):
            raise InvalidAssessmentError(
                "INVALID_FASTENER_KIND",
                "fastener_kind must be None or a FastenerKind member.",
            )
        object.__setattr__(
            self,
            "material_designation",
            require_optional_nonblank(
                self.material_designation,
                field="material_designation",
                code="INVALID_MATERIAL_DESIGNATION",
            ),
        )
        object.__setattr__(
            self,
            "product_form",
            require_optional_nonblank(
                self.product_form,
                field="product_form",
                code="INVALID_PRODUCT_FORM",
            ),
        )
        object.__setattr__(
            self,
            "condition",
            require_optional_nonblank(
                self.condition,
                field="condition",
                code="INVALID_CONDITION",
            ),
        )
        object.__setattr__(
            self,
            "direction",
            require_optional_nonblank(
                self.direction,
                field="direction",
                code="INVALID_DIRECTION",
            ),
        )
        if self.thickness_range is not None and not isinstance(
            self.thickness_range, QuantityRange
        ):
            raise InvalidAssessmentError(
                "INVALID_THICKNESS_RANGE",
                "thickness_range must be None or a QuantityRange.",
            )
        if self.diameter_range is not None and not isinstance(self.diameter_range, QuantityRange):
            raise InvalidAssessmentError(
                "INVALID_DIAMETER_RANGE",
                "diameter_range must be None or a QuantityRange.",
            )
        if self.temperature_range is not None and not isinstance(
            self.temperature_range, QuantityRange
        ):
            raise InvalidAssessmentError(
                "INVALID_TEMPERATURE_RANGE",
                "temperature_range must be None or a QuantityRange.",
            )
        _require_range_dimension(
            self.thickness_range,
            field="thickness_range",
            target_unit="mm",
            code="INVALID_THICKNESS_DIMENSION",
        )
        _require_range_dimension(
            self.diameter_range,
            field="diameter_range",
            target_unit="mm",
            code="INVALID_DIAMETER_DIMENSION",
        )
        _require_positive_diameter_minimum(self.diameter_range)
        _require_edge_distance_ratio(self.edge_distance_ratio)
        _require_range_dimension(
            self.temperature_range,
            field="temperature_range",
            target_unit="K",
            code="INVALID_TEMPERATURE_DIMENSION",
        )
        if self.statistical_basis is not None and not isinstance(
            self.statistical_basis, StatisticalBasis
        ):
            raise InvalidAssessmentError(
                "INVALID_STATISTICAL_BASIS",
                "statistical_basis must be None or a StatisticalBasis member.",
            )
        if self.joint_configuration is not None and not isinstance(
            self.joint_configuration, JointConfiguration
        ):
            raise InvalidAssessmentError(
                "INVALID_JOINT_CONFIGURATION",
                "joint_configuration must be None or a JointConfiguration member.",
            )
        object.__setattr__(
            self,
            "limitations",
            require_unique_strings(
                self.limitations,
                field="limitations",
                type_code="INVALID_LIMITATIONS",
                duplicate_code="DUPLICATE_LIMITATION",
            ),
        )


def _required_basis(property_name: AllowableProperty) -> AllowableBasis:
    if property_name in _YIELD_PROPERTIES:
        return AllowableBasis.YIELD
    if property_name in _ULTIMATE_PROPERTIES:
        return AllowableBasis.ULTIMATE
    return AllowableBasis.SYSTEM


def _require_positive_convertible(
    value: object,
    *,
    target_unit: str,
    dimension_code: str,
) -> Quantity:
    if not isinstance(value, Quantity):
        raise InvalidAssessmentError(
            "INVALID_ALLOWABLE_VALUE",
            f"value must be a Quantity, not {type(value).__name__}.",
        )
    try:
        converted = value.convert_to(target_unit)
    except InvalidQuantityError as exc:
        raise InvalidAssessmentError(
            dimension_code,
            f"value must be finite, strictly positive and convertible to {target_unit}.",
        ) from exc
    if converted.value <= 0.0:
        raise InvalidAssessmentError(
            "NON_POSITIVE_ALLOWABLE",
            "value must be finite and strictly positive; zero is not missing.",
        )
    return value


def _require_edge_distance_ratio(value: object) -> None:
    """Keep an authored e/D. The stored Quantity is not rewritten.

    MIL-HDBK-5J §1.4.7 tabulates bearing at stated edge-distance ratios.
    A ratio below 1.0 cannot describe a hole whose edge stays inside the
    part. Applicability accepts the number; the property decides whether
    the claim may state it.
    """

    if value is None:
        return
    if not isinstance(value, Quantity):
        raise InvalidAssessmentError(
            "INVALID_EDGE_DISTANCE_RATIO",
            "edge_distance_ratio must be None or a Quantity.",
        )
    try:
        converted = value.convert_to("dimensionless")
    except InvalidQuantityError as exc:
        raise InvalidAssessmentError(
            "INVALID_EDGE_DISTANCE_RATIO_DIMENSION",
            "edge_distance_ratio must be a finite dimensionless ratio.",
        ) from exc
    if not math.isfinite(converted.value) or converted.value < 1.0:
        raise InvalidAssessmentError(
            "INVALID_EDGE_DISTANCE_RATIO",
            "edge_distance_ratio must be finite and at least 1.0.",
        )


def _require_positive_diameter_minimum(value: QuantityRange | None) -> None:
    """A stated diameter window must contain a strictly positive length.

    Zero is not a missing diameter. The stored Quantity is not rewritten.
    """

    if value is None:
        return
    converted_minimum = value.minimum.convert_to("mm")
    if converted_minimum.value <= 0.0:
        raise InvalidAssessmentError(
            "NON_POSITIVE_DIAMETER_RANGE",
            "diameter_range minimum converted to mm must be strictly positive.",
        )


def _require_material_stress_qualifiers(applicability: AllowableApplicability) -> None:
    missing = [
        name
        for name in _MATERIAL_STRESS_QUALIFIERS
        if getattr(applicability, name) is None
    ]
    if missing:
        raise InvalidAssessmentError(
            "MISSING_MATERIAL_QUALIFIER",
            "material stress allowables require explicit material family, "
            "designation, product form, condition and direction; "
            f"missing {', '.join(missing)}.",
        )


@dataclass(frozen=True, slots=True)
class AllowableDefinition:
    """One sourced allowable claim. The stored Quantity is not converted.

    A material-stress claim may omit ``statistical_basis``; that is a
    single-value claim, not an inferred A or B basis. ``system_capacity``
    additionally requires a diameter window and a joint configuration.
    ``fastener_tension_capacity`` is a rated fastener load in newtons and
    requires a fastener kind and a diameter window.
    ``edge_distance_ratio`` may be stated only on ``Fbru`` and ``Fbry``.
    """

    allowable_id: str
    property: AllowableProperty
    basis: AllowableBasis
    value: Quantity
    applicability: AllowableApplicability
    source: AssessmentSource

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "allowable_id",
            require_nonblank(
                self.allowable_id,
                field="allowable_id",
                code="INVALID_ALLOWABLE_ID",
            ),
        )
        property_name = require_enum(
            self.property,
            AllowableProperty,
            field="property",
            code="INVALID_PROPERTY",
        )
        basis = require_enum(
            self.basis,
            AllowableBasis,
            field="basis",
            code="INVALID_BASIS",
        )
        expected_basis = _required_basis(property_name)
        if basis is not expected_basis:
            raise InvalidAssessmentError(
                "PROPERTY_BASIS_MISMATCH",
                f"{property_name.value} requires basis {expected_basis.value}.",
            )
        if not isinstance(self.applicability, AllowableApplicability):
            raise InvalidAssessmentError(
                "INVALID_ALLOWABLE_APPLICABILITY",
                "applicability must be an AllowableApplicability.",
            )
        if not isinstance(self.source, AssessmentSource):
            raise InvalidAssessmentError(
                "INVALID_ALLOWABLE_SOURCE",
                "source must be an AssessmentSource.",
            )
        if (
            self.applicability.edge_distance_ratio is not None
            and property_name not in _BEARING_PROPERTIES
        ):
            raise InvalidAssessmentError(
                "EDGE_DISTANCE_RATIO_NOT_APPLICABLE",
                "edge_distance_ratio may be stated only for Fbru and Fbry.",
            )
        if property_name is AllowableProperty.SYSTEM_CAPACITY:
            object.__setattr__(
                self,
                "value",
                _require_positive_convertible(
                    self.value,
                    target_unit="N",
                    dimension_code="INVALID_FORCE_DIMENSION",
                ),
            )
            if self.applicability.fastener_kind is None:
                raise InvalidAssessmentError(
                    "MISSING_SYSTEM_FASTENER_KIND",
                    "system_capacity requires an explicit fastener kind.",
                )
            if self.applicability.diameter_range is None:
                raise InvalidAssessmentError(
                    "MISSING_SYSTEM_DIAMETER_RANGE",
                    "system_capacity requires an explicit diameter range.",
                )
            if self.applicability.joint_configuration is None:
                raise InvalidAssessmentError(
                    "MISSING_SYSTEM_JOINT_CONFIGURATION",
                    "system_capacity requires an explicit joint configuration.",
                )
            return
        if property_name is AllowableProperty.TENSION_CAPACITY:
            object.__setattr__(
                self,
                "value",
                _require_positive_convertible(
                    self.value,
                    target_unit="N",
                    dimension_code="INVALID_FORCE_DIMENSION",
                ),
            )
            if self.applicability.fastener_kind is None:
                raise InvalidAssessmentError(
                    "MISSING_TENSION_FASTENER_KIND",
                    "fastener_tension_capacity requires an explicit fastener kind.",
                )
            if self.applicability.diameter_range is None:
                raise InvalidAssessmentError(
                    "MISSING_TENSION_DIAMETER_RANGE",
                    "fastener_tension_capacity requires an explicit diameter range.",
                )
            return
        object.__setattr__(
            self,
            "value",
            _require_positive_convertible(
                self.value,
                target_unit="MPa",
                dimension_code="INVALID_STRESS_DIMENSION",
            ),
        )
        _require_material_stress_qualifiers(self.applicability)
