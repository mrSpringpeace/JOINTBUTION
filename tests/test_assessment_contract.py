"""Auditable metal-assessment contract: state, provenance and source matrix."""

from __future__ import annotations

import re
from itertools import product
from pathlib import Path

import pytest

import jointbution.core
from jointbution.core import (
    AllowableApplicability,
    AllowableBasis,
    AllowableDefinition,
    AllowableProperty,
    AssessmentApplicability,
    AssessmentCheck,
    AssessmentCheckKind,
    AssessmentCompleteness,
    AssessmentEvaluation,
    AssessmentSource,
    AssessmentSummary,
    AssessmentVerdict,
    DomainError,
    FastenerKind,
    InvalidAssessmentError,
    JointConfiguration,
    MaterialFamily,
    Provenance,
    Quantity,
    QuantityRange,
    StatisticalBasis,
    summarize_assessment,
)

ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "docs" / "ASSESSMENT_SOURCE_MATRIX.md"
ZDROJE = ROOT / "docs" / "ZDROJE.md"
NTRS_RP1228 = "https://ntrs.nasa.gov/citations/19900009424"


def _quantity(
    value: float,
    unit: str,
    *,
    provenance: Provenance = Provenance.LIBRARY,
    confidence: float = 1.0,
    source: str | None = "synthetic controlled snapshot",
    warnings: tuple[str, ...] = (),
) -> Quantity:
    return Quantity(
        value=value,
        unit=unit,
        provenance=provenance,
        confidence=confidence,
        source=source,
        warnings=warnings,
    )


def _source(**overrides: object) -> AssessmentSource:
    fields: dict[str, object] = {
        "source_id": "S1-RP-1228-p21",
        "title": "NASA RP-1228 Fastener Design Manual",
        "revision": "1990",
        "locator": "printed page 21 (PDF page 25)",
        "public_url": NTRS_RP1228,
        "scope": (
            "Public fastener-group bearing, edge-distance and approximate "
            "allowable guidance; not a production material database."
        ),
        "limitations": (
            "Approximate bearing and shear allowables are not a production database.",
        ),
    }
    fields.update(overrides)
    return AssessmentSource(**fields)  # type: ignore[arg-type]


def _material_applicability(**overrides: object) -> AllowableApplicability:
    fields: dict[str, object] = {
        "material_family": MaterialFamily.ALUMINIUM_ALLOY,
        "fastener_kind": None,
        "material_designation": "synthetic-alloy-A",
        "product_form": "sheet",
        "condition": "synthetic-T",
        "direction": "L",
        "thickness_range": None,
        "diameter_range": None,
        "edge_distance_ratio": None,
        "temperature_range": None,
        "statistical_basis": StatisticalBasis.A_BASIS,
        "joint_configuration": None,
        "limitations": (),
    }
    fields.update(overrides)
    return AllowableApplicability(**fields)  # type: ignore[arg-type]


def _system_applicability(**overrides: object) -> AllowableApplicability:
    fields: dict[str, object] = {
        "material_family": None,
        "fastener_kind": FastenerKind.RIVET,
        "material_designation": None,
        "product_form": None,
        "condition": None,
        "direction": None,
        "thickness_range": None,
        "diameter_range": QuantityRange(_quantity(4.0, "mm"), _quantity(8.0, "mm")),
        "edge_distance_ratio": None,
        "temperature_range": None,
        "statistical_basis": None,
        "joint_configuration": JointConfiguration.SYMMETRIC_DOUBLE_SHEAR,
        "limitations": (
            "Cited system scope does not name parent-metal allowables.",
        ),
    }
    fields.update(overrides)
    return AllowableApplicability(**fields)  # type: ignore[arg-type]


def _controlled_source() -> AssessmentSource:
    return _source(
        source_id="controlled-synthetic-1",
        title="Synthetic controlled allowable snapshot",
        revision="test",
        locator="not a public table; contract test only",
        public_url=None,
        scope="Authorized snapshot identity for contract tests; not MMPDS.",
        limitations=("No numerical production table is stored in the repository.",),
    )


def _stress_allowable(
    property_name: AllowableProperty,
    basis: AllowableBasis,
    value: Quantity,
    *,
    allowable_id: str = "synthetic-stress-1",
    applicability: AllowableApplicability | None = None,
) -> AllowableDefinition:
    return AllowableDefinition(
        allowable_id=allowable_id,
        property=property_name,
        basis=basis,
        value=value,
        applicability=applicability if applicability is not None else _material_applicability(),
        source=_controlled_source(),
    )


def _check(**overrides: object) -> AssessmentCheck:
    fields: dict[str, object] = {
        "check_id": "shear-F1",
        "kind": AssessmentCheckKind.FASTENER_SHEAR,
        "subject_id": "F1",
        "required": True,
        "applicability": AssessmentApplicability.APPLICABLE,
        "applicability_basis": "Closed product scope: rivet in aluminium-alloy sheet.",
        "evaluation": AssessmentEvaluation.NOT_EVALUATED,
        "method_id": None,
        "method_revision": None,
        "sources": (),
        "missing_inputs": ("Fsu",),
        "warnings": (),
    }
    fields.update(overrides)
    return AssessmentCheck(**fields)  # type: ignore[arg-type]


def _evaluated_check(
    check_id: str,
    kind: AssessmentCheckKind,
    evaluation: AssessmentEvaluation,
    *,
    required: bool = True,
    subject_id: str = "F1",
) -> AssessmentCheck:
    return _check(
        check_id=check_id,
        kind=kind,
        subject_id=subject_id,
        required=required,
        applicability=AssessmentApplicability.APPLICABLE,
        evaluation=evaluation,
        method_id="contract_test_method",
        method_revision="test",
        sources=(_source(),),
        missing_inputs=(),
    )


def test_assessment_enum_values_are_closed() -> None:
    assert {member.value for member in AssessmentCheckKind} == {
        "fastener_shear",
        "member_bearing",
        "net_section_tension",
        "edge_shear_out",
        "fastener_tension",
        "fastener_interaction",
        "joint_separation",
        "joint_slip",
        "bolt_yield",
        "under_head_crushing",
        "bolt_tightening",
    }
    assert {member.value for member in AssessmentApplicability} == {
        "applicable",
        "not_applicable",
        "out_of_scope",
        "undetermined",
    }
    assert {member.value for member in AssessmentEvaluation} == {
        "not_evaluated",
        "pass",
        "fail",
    }
    assert {member.value for member in AssessmentCompleteness} == {
        "complete",
        "incomplete",
    }
    assert {member.value for member in AssessmentVerdict} == {
        "pass",
        "fail",
        "not_evaluated",
        "not_applicable",
    }
    assert {member.value for member in AllowableProperty} == {
        "Fty",
        "Ftu",
        "Fcy",
        "Fsu",
        "Fbry",
        "Fbru",
        "system_capacity",
        "fastener_tension_capacity",
    }
    assert {member.value for member in AllowableBasis} == {"yield", "ultimate", "system"}
    assert {member.value for member in StatisticalBasis} == {"a_basis", "b_basis", "s_basis"}
    assert {member.value for member in JointConfiguration} == {
        "single_shear",
        "symmetric_double_shear",
    }
    with pytest.raises(ValueError):
        AssessmentCheckKind("bolt_bending")
    with pytest.raises(ValueError):
        AssessmentApplicability("maybe")
    with pytest.raises(ValueError):
        AssessmentEvaluation("warning")
    with pytest.raises(ValueError):
        AssessmentVerdict("incomplete")
    with pytest.raises(ValueError):
        AllowableProperty("Rm")
    with pytest.raises(ValueError):
        AllowableBasis("design")


def test_assessment_contracts_are_exported_from_core() -> None:
    assert jointbution.core.AssessmentCheck is AssessmentCheck
    assert jointbution.core.AssessmentSource is AssessmentSource
    assert jointbution.core.summarize_assessment is summarize_assessment
    assert issubclass(InvalidAssessmentError, DomainError)


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("source_id", "", "INVALID_SOURCE_ID"),
        ("source_id", " leading", "INVALID_SOURCE_ID"),
        ("title", " ", "INVALID_TITLE"),
        ("title", "title ", "INVALID_TITLE"),
        ("revision", "", "INVALID_REVISION"),
        ("locator", "\tpage", "INVALID_LOCATOR"),
        ("scope", "", "INVALID_SCOPE"),
    ],
)
def test_source_rejects_blank_and_edge_whitespace(field: str, value: str, code: str) -> None:
    with pytest.raises(InvalidAssessmentError) as exc_info:
        _source(**{field: value})
    assert exc_info.value.code == code


@pytest.mark.parametrize(
    "url",
    [
        "http://ntrs.nasa.gov/citations/19900009424",
        "https://",
        "https:///ntrs.nasa.gov",
        "ntrs.nasa.gov/citations/19900009424",
        " https://ntrs.nasa.gov/citations/19900009424",
        "https://ntrs.nasa.gov/citations/19900009424 ",
        "https://ntrs.nasa.gov/citations/19900009424 path",
    ],
)
def test_source_rejects_non_https_or_non_absolute_url(url: str) -> None:
    with pytest.raises(InvalidAssessmentError) as exc_info:
        _source(public_url=url)
    assert exc_info.value.code == "INVALID_PUBLIC_URL"


def test_source_allows_none_public_url_for_controlled_snapshot() -> None:
    source = _controlled_source()
    assert source.public_url is None
    assert source.title == "Synthetic controlled allowable snapshot"
    assert source.revision == "test"
    assert source.locator.startswith("not a public table")
    assert source.scope != ""


def test_source_rejects_invalid_limitations() -> None:
    with pytest.raises(InvalidAssessmentError) as exc_info:
        _source(limitations=["not a tuple"])
    assert exc_info.value.code == "INVALID_LIMITATIONS"
    with pytest.raises(InvalidAssessmentError) as exc_info:
        _source(limitations=(" ",))
    assert exc_info.value.code == "INVALID_LIMITATIONS"
    with pytest.raises(InvalidAssessmentError) as exc_info:
        _source(limitations=("edge ",))
    assert exc_info.value.code == "INVALID_LIMITATIONS"
    with pytest.raises(InvalidAssessmentError) as exc_info:
        _source(limitations=("once", "once"))
    assert exc_info.value.code == "DUPLICATE_LIMITATION"


def test_quantity_range_preserves_authored_quantity_objects() -> None:
    minimum = _quantity(
        1.0,
        "in",
        provenance=Provenance.USER_PROVIDED,
        confidence=0.5,
        source="synthetic range minimum",
        warnings=("authored imperial minimum",),
    )
    maximum = _quantity(
        50.0,
        "mm",
        provenance=Provenance.LIBRARY,
        confidence=0.8,
        source="synthetic range maximum",
        warnings=("authored SI maximum",),
    )
    span = QuantityRange(minimum, maximum)
    assert span.minimum is minimum
    assert span.maximum is maximum
    assert span.minimum.unit == "in"
    assert span.maximum.unit == "mm"
    assert span.minimum.source == "synthetic range minimum"
    assert span.maximum.warnings == ("authored SI maximum",)
    equal = QuantityRange(_quantity(1.0, "in"), _quantity(25.4, "mm"))
    assert equal.minimum.unit == "in"
    assert equal.maximum.value == 25.4


def test_quantity_range_rejects_wrong_type_incompatible_and_reversed() -> None:
    with pytest.raises(InvalidAssessmentError) as exc_info:
        QuantityRange(1.0, _quantity(2.0, "mm"))  # type: ignore[arg-type]
    assert exc_info.value.code == "INVALID_RANGE_MEMBER"
    with pytest.raises(InvalidAssessmentError) as exc_info:
        QuantityRange(_quantity(10.0, "mm"), _quantity(5.0, "N"))
    assert exc_info.value.code == "INCOMPATIBLE_RANGE_DIMENSIONS"
    with pytest.raises(InvalidAssessmentError) as exc_info:
        QuantityRange(_quantity(2.0, "in"), _quantity(25.4, "mm"))
    assert exc_info.value.code == "REVERSED_RANGE"


@pytest.mark.parametrize(
    ("property_name", "basis"),
    [
        (AllowableProperty.FTY, AllowableBasis.ULTIMATE),
        (AllowableProperty.FTY, AllowableBasis.SYSTEM),
        (AllowableProperty.FTU, AllowableBasis.YIELD),
        (AllowableProperty.FCY, AllowableBasis.ULTIMATE),
        (AllowableProperty.FSU, AllowableBasis.YIELD),
        (AllowableProperty.FBRY, AllowableBasis.ULTIMATE),
        (AllowableProperty.FBRU, AllowableBasis.YIELD),
        (AllowableProperty.SYSTEM_CAPACITY, AllowableBasis.YIELD),
        (AllowableProperty.SYSTEM_CAPACITY, AllowableBasis.ULTIMATE),
    ],
)
def test_allowable_property_basis_mismatch_is_loud(
    property_name: AllowableProperty,
    basis: AllowableBasis,
) -> None:
    value = _quantity(100.0, "MPa")
    applicability = (
        _system_applicability()
        if property_name is AllowableProperty.SYSTEM_CAPACITY
        else _material_applicability()
    )
    with pytest.raises(InvalidAssessmentError) as exc_info:
        AllowableDefinition(
            allowable_id="mismatch-1",
            property=property_name,
            basis=basis,
            value=value,
            applicability=applicability,
            source=_controlled_source(),
        )
    assert exc_info.value.code == "PROPERTY_BASIS_MISMATCH"


@pytest.mark.parametrize(
    ("value", "code"),
    [
        (_quantity(0.0, "MPa"), "NON_POSITIVE_ALLOWABLE"),
        (_quantity(-10.0, "MPa"), "NON_POSITIVE_ALLOWABLE"),
        (_quantity(100.0, "N"), "INVALID_STRESS_DIMENSION"),
    ],
)
def test_stress_allowable_rejects_non_positive_and_non_stress(
    value: Quantity,
    code: str,
) -> None:
    with pytest.raises(InvalidAssessmentError) as exc_info:
        _stress_allowable(AllowableProperty.FTU, AllowableBasis.ULTIMATE, value)
    assert exc_info.value.code == code


def test_system_capacity_rejects_non_force_and_missing_fastener_kind() -> None:
    with pytest.raises(InvalidAssessmentError) as exc_info:
        AllowableDefinition(
            allowable_id="sys-bad-unit",
            property=AllowableProperty.SYSTEM_CAPACITY,
            basis=AllowableBasis.SYSTEM,
            value=_quantity(100.0, "MPa"),
            applicability=_system_applicability(),
            source=_controlled_source(),
        )
    assert exc_info.value.code == "INVALID_FORCE_DIMENSION"
    with pytest.raises(InvalidAssessmentError) as exc_info:
        AllowableDefinition(
            allowable_id="sys-zero",
            property=AllowableProperty.SYSTEM_CAPACITY,
            basis=AllowableBasis.SYSTEM,
            value=_quantity(0.0, "N"),
            applicability=_system_applicability(),
            source=_controlled_source(),
        )
    assert exc_info.value.code == "NON_POSITIVE_ALLOWABLE"
    with pytest.raises(InvalidAssessmentError) as exc_info:
        AllowableDefinition(
            allowable_id="sys-no-kind",
            property=AllowableProperty.SYSTEM_CAPACITY,
            basis=AllowableBasis.SYSTEM,
            value=_quantity(1000.0, "N"),
            applicability=_system_applicability(fastener_kind=None),
            source=_controlled_source(),
        )
    assert exc_info.value.code == "MISSING_SYSTEM_FASTENER_KIND"


@pytest.mark.parametrize(
    "field",
    [
        "material_family",
        "material_designation",
        "product_form",
        "condition",
        "direction",
    ],
)
def test_material_stress_allowable_requires_explicit_qualifiers(field: str) -> None:
    with pytest.raises(InvalidAssessmentError) as exc_info:
        _stress_allowable(
            AllowableProperty.FBRU,
            AllowableBasis.ULTIMATE,
            _quantity(100.0, "MPa"),
            applicability=_material_applicability(**{field: None}),
        )
    assert exc_info.value.code == "MISSING_MATERIAL_QUALIFIER"


def test_material_stress_allowable_accepts_single_value_without_basis() -> None:
    allowable = _stress_allowable(
        AllowableProperty.FBRU,
        AllowableBasis.ULTIMATE,
        _quantity(80.0, "ksi"),
        applicability=_material_applicability(statistical_basis=None),
    )
    assert allowable.applicability.statistical_basis is None
    kept = _material_applicability(statistical_basis=StatisticalBasis.S_BASIS)
    assert kept.statistical_basis is StatisticalBasis.S_BASIS
    with pytest.raises(InvalidAssessmentError) as exc_info:
        _stress_allowable(
            AllowableProperty.FBRU,
            AllowableBasis.ULTIMATE,
            _quantity(80.0, "ksi"),
            applicability=_material_applicability(statistical_basis=None, direction=None),
        )
    assert exc_info.value.code == "MISSING_MATERIAL_QUALIFIER"


def test_applicability_rejects_basis_and_configuration_strings() -> None:
    with pytest.raises(InvalidAssessmentError) as basis:
        _material_applicability(statistical_basis="a_basis")
    assert basis.value.code == "INVALID_STATISTICAL_BASIS"
    with pytest.raises(InvalidAssessmentError) as historical:
        _material_applicability(statistical_basis="A-basis")
    assert historical.value.code == "INVALID_STATISTICAL_BASIS"
    with pytest.raises(InvalidAssessmentError) as configuration:
        _material_applicability(joint_configuration="single_shear")
    assert configuration.value.code == "INVALID_JOINT_CONFIGURATION"


def test_diameter_range_dimension_sign_and_authored_unit() -> None:
    stress_range = QuantityRange(_quantity(100.0, "MPa"), _quantity(200.0, "MPa"))
    with pytest.raises(InvalidAssessmentError) as dimension:
        _material_applicability(diameter_range=stress_range)
    assert dimension.value.code == "INVALID_DIAMETER_DIMENSION"
    with pytest.raises(InvalidAssessmentError) as wrong_type:
        _material_applicability(diameter_range="6 mm")
    assert wrong_type.value.code == "INVALID_DIAMETER_RANGE"
    zero = QuantityRange(_quantity(0.0, "mm"), _quantity(1.0, "mm"))
    with pytest.raises(InvalidAssessmentError) as non_positive:
        _material_applicability(diameter_range=zero)
    assert non_positive.value.code == "NON_POSITIVE_DIAMETER_RANGE"

    minimum = _quantity(
        0.125,
        "in",
        provenance=Provenance.USER_PROVIDED,
        confidence=0.8,
        source="synthetic imperial diameter",
        warnings=("authored inch diameter",),
    )
    maximum = _quantity(
        0.25,
        "in",
        provenance=Provenance.USER_PROVIDED,
        confidence=0.8,
        source="synthetic imperial diameter",
    )
    span = QuantityRange(minimum, maximum)
    applicability = _system_applicability(diameter_range=span)
    assert applicability.diameter_range is span
    assert span.minimum is minimum
    assert span.minimum.unit == "in"
    assert span.minimum.source == "synthetic imperial diameter"
    assert span.minimum.warnings == ("authored inch diameter",)
    assert span.maximum.unit == "in"

    material = _stress_allowable(
        AllowableProperty.FSU,
        AllowableBasis.ULTIMATE,
        _quantity(200.0, "MPa"),
    )
    assert material.applicability.diameter_range is None


def test_system_capacity_requires_diameter_range_and_joint_configuration() -> None:
    force = _quantity(1000.0, "N")
    with pytest.raises(InvalidAssessmentError) as missing_diameter:
        AllowableDefinition(
            allowable_id="sys-no-diameter",
            property=AllowableProperty.SYSTEM_CAPACITY,
            basis=AllowableBasis.SYSTEM,
            value=force,
            applicability=_system_applicability(diameter_range=None),
            source=_controlled_source(),
        )
    assert missing_diameter.value.code == "MISSING_SYSTEM_DIAMETER_RANGE"
    with pytest.raises(InvalidAssessmentError) as missing_configuration:
        AllowableDefinition(
            allowable_id="sys-no-configuration",
            property=AllowableProperty.SYSTEM_CAPACITY,
            basis=AllowableBasis.SYSTEM,
            value=force,
            applicability=_system_applicability(joint_configuration=None),
            source=_controlled_source(),
        )
    assert missing_configuration.value.code == "MISSING_SYSTEM_JOINT_CONFIGURATION"
    with pytest.raises(InvalidAssessmentError) as kind_before_diameter:
        AllowableDefinition(
            allowable_id="sys-no-kind",
            property=AllowableProperty.SYSTEM_CAPACITY,
            basis=AllowableBasis.SYSTEM,
            value=force,
            applicability=_system_applicability(fastener_kind=None, diameter_range=None),
            source=_controlled_source(),
        )
    assert kind_before_diameter.value.code == "MISSING_SYSTEM_FASTENER_KIND"


def test_equivalent_si_and_imperial_allowables_keep_authored_objects() -> None:
    si_stress = _quantity(
        100.0,
        "MPa",
        provenance=Provenance.LIBRARY,
        confidence=0.9,
        source="synthetic SI stress",
        warnings=("not a production table",),
    )
    imperial_stress = _quantity(
        25.0,
        "ksi",
        provenance=Provenance.USER_PROVIDED,
        confidence=0.7,
        source="synthetic imperial stress",
    )
    si_def = _stress_allowable(AllowableProperty.FSU, AllowableBasis.ULTIMATE, si_stress)
    imperial_def = _stress_allowable(
        AllowableProperty.FTY,
        AllowableBasis.YIELD,
        imperial_stress,
        allowable_id="synthetic-fty-imperial",
    )
    assert si_def.value is si_stress
    assert imperial_def.value is imperial_stress
    assert si_def.value.unit == "MPa"
    assert imperial_def.value.unit == "ksi"
    assert si_def.value.value == 100.0
    assert imperial_def.value.value == 25.0
    assert si_def.value.convert_to("ksi").value > 0.0
    assert imperial_def.value.convert_to("MPa").value > 0.0
    equivalent_imperial = _quantity(
        si_stress.convert_to("ksi").value,
        "ksi",
        provenance=si_stress.provenance,
        confidence=si_stress.confidence,
        source="synthetic SI stress expressed in ksi",
    )
    equivalent_def = _stress_allowable(
        AllowableProperty.FSU,
        AllowableBasis.ULTIMATE,
        equivalent_imperial,
        allowable_id="synthetic-fsu-equivalent-ksi",
    )
    assert equivalent_def.value is equivalent_imperial
    assert equivalent_def.value.convert_to("MPa").value == pytest.approx(100.0, rel=1e-12)
    force_si = _quantity(1000.0, "N", source="synthetic SI force")
    force_imperial = _quantity(200.0, "lbf", source="synthetic imperial force")
    sys_si = AllowableDefinition(
        allowable_id="sys-si",
        property=AllowableProperty.SYSTEM_CAPACITY,
        basis=AllowableBasis.SYSTEM,
        value=force_si,
        applicability=_system_applicability(),
        source=_controlled_source(),
    )
    sys_imp = AllowableDefinition(
        allowable_id="sys-imp",
        property=AllowableProperty.SYSTEM_CAPACITY,
        basis=AllowableBasis.SYSTEM,
        value=force_imperial,
        applicability=_system_applicability(fastener_kind=FastenerKind.BOLT),
        source=_controlled_source(),
    )
    assert sys_si.value is force_si
    assert sys_imp.value is force_imperial
    assert sys_si.value.convert_to("lbf").value != pytest.approx(0.0)
    assert sys_imp.value.unit == "lbf"


def test_thickness_range_on_allowable_stays_optional_and_unconverted() -> None:
    minimum = _quantity(0.04, "in")
    maximum = _quantity(3.0, "mm")
    span = QuantityRange(minimum, maximum)
    allowable = _stress_allowable(
        AllowableProperty.FCY,
        AllowableBasis.YIELD,
        _quantity(150.0, "MPa"),
        applicability=_material_applicability(thickness_range=span),
    )
    assert allowable.applicability.thickness_range is span
    assert span.minimum is minimum
    assert allowable.applicability.temperature_range is None


def test_applicability_rejects_wrong_thickness_and_temperature_dimensions() -> None:
    stress_range = QuantityRange(_quantity(100.0, "MPa"), _quantity(200.0, "MPa"))
    with pytest.raises(InvalidAssessmentError) as exc_info:
        _material_applicability(thickness_range=stress_range)
    assert exc_info.value.code == "INVALID_THICKNESS_DIMENSION"

    length_range = QuantityRange(_quantity(1.0, "mm"), _quantity(2.0, "mm"))
    with pytest.raises(InvalidAssessmentError) as exc_info:
        _material_applicability(temperature_range=length_range)
    assert exc_info.value.code == "INVALID_TEMPERATURE_DIMENSION"


def test_temperature_range_accepts_si_and_preserves_authored_objects() -> None:
    minimum = _quantity(-40.0, "degC")
    maximum = _quantity(358.15, "K")
    temperature_range = QuantityRange(minimum, maximum)
    applicability = _material_applicability(temperature_range=temperature_range)
    assert applicability.temperature_range is temperature_range
    assert temperature_range.minimum is minimum
    assert temperature_range.maximum is maximum


def test_evaluated_check_requires_applicable_method_and_source() -> None:
    with pytest.raises(InvalidAssessmentError) as exc_info:
        _check(
            evaluation=AssessmentEvaluation.PASS,
            applicability=AssessmentApplicability.NOT_APPLICABLE,
            method_id="contract_test_method",
            method_revision="test",
            sources=(_source(),),
            missing_inputs=(),
        )
    assert exc_info.value.code == "EVALUATION_REQUIRES_APPLICABLE"
    with pytest.raises(InvalidAssessmentError) as exc_info:
        _check(
            evaluation=AssessmentEvaluation.FAIL,
            missing_inputs=(),
            sources=(_source(),),
        )
    assert exc_info.value.code == "EVALUATION_REQUIRES_METHOD"
    with pytest.raises(InvalidAssessmentError) as exc_info:
        _check(
            evaluation=AssessmentEvaluation.PASS,
            method_id="contract_test_method",
            method_revision="test",
            sources=(),
            missing_inputs=(),
        )
    assert exc_info.value.code == "EVALUATION_REQUIRES_SOURCE"
    with pytest.raises(InvalidAssessmentError) as exc_info:
        _check(
            evaluation=AssessmentEvaluation.PASS,
            method_id="contract_test_method",
            method_revision=None,
            sources=(_source(),),
            missing_inputs=(),
        )
    assert exc_info.value.code == "INCOMPLETE_METHOD_IDENTITY"
    with pytest.raises(InvalidAssessmentError) as exc_info:
        _check(
            evaluation=AssessmentEvaluation.FAIL,
            method_id="contract_test_method",
            method_revision="test",
            sources=(_source(),),
            missing_inputs=("Fsu",),
        )
    assert exc_info.value.code == "EVALUATION_FORBIDS_MISSING_INPUTS"


def test_non_applicable_and_silent_states_are_rejected() -> None:
    with pytest.raises(InvalidAssessmentError) as exc_info:
        _check(
            applicability=AssessmentApplicability.OUT_OF_SCOPE,
            evaluation=AssessmentEvaluation.PASS,
            method_id="contract_test_method",
            method_revision="test",
            sources=(_source(),),
            missing_inputs=(),
        )
    assert exc_info.value.code == "EVALUATION_REQUIRES_APPLICABLE"
    with pytest.raises(InvalidAssessmentError) as exc_info:
        _check(
            evaluation=AssessmentEvaluation.NOT_EVALUATED,
            missing_inputs=(),
        )
    assert exc_info.value.code == "APPLICABLE_NOT_EVALUATED_REQUIRES_MISSING_INPUT"
    with pytest.raises(InvalidAssessmentError) as exc_info:
        _check(
            applicability=AssessmentApplicability.UNDETERMINED,
            missing_inputs=(),
        )
    assert exc_info.value.code == "UNDETERMINED_REQUIRES_MISSING_INPUT"
    with pytest.raises(InvalidAssessmentError) as exc_info:
        _check(
            applicability=AssessmentApplicability.NOT_APPLICABLE,
            missing_inputs=("Fbru",),
        )
    assert exc_info.value.code == "NOT_APPLICABLE_FORBIDS_MISSING_INPUTS"
    with pytest.raises(InvalidAssessmentError) as exc_info:
        _check(
            evaluation=AssessmentEvaluation.NOT_EVALUATED,
            method_id="contract_test_method",
            method_revision="test",
            missing_inputs=("Fsu",),
        )
    assert exc_info.value.code == "UNEVALUATED_FORBIDS_METHOD"


def test_check_may_cite_sources_before_evaluation_without_becoming_pass() -> None:
    check = _check(
        evaluation=AssessmentEvaluation.NOT_EVALUATED,
        sources=(_source(),),
        missing_inputs=("Fbru",),
    )
    assert check.evaluation is AssessmentEvaluation.NOT_EVALUATED
    summary = summarize_assessment((check,))
    assert summary.verdict is AssessmentVerdict.NOT_EVALUATED
    assert summary.completeness is AssessmentCompleteness.INCOMPLETE
    assert summary.passed_check_ids == ()


def test_s08_missing_bearing_keep_assessment_incomplete_and_not_pass() -> None:
    shear = _evaluated_check(
        "S08-shear",
        AssessmentCheckKind.FASTENER_SHEAR,
        AssessmentEvaluation.PASS,
    )
    bearing = _check(
        check_id="S08-bearing",
        kind=AssessmentCheckKind.MEMBER_BEARING,
        subject_id="P1",
        required=True,
        applicability=AssessmentApplicability.APPLICABLE,
        applicability_basis="Member bearing is inside closed metal-joint scope.",
        evaluation=AssessmentEvaluation.NOT_EVALUATED,
        sources=(_source(),),
        missing_inputs=("Fbru",),
    )
    summary = summarize_assessment((shear, bearing))
    assert summary.completeness is AssessmentCompleteness.INCOMPLETE
    assert summary.verdict is AssessmentVerdict.NOT_EVALUATED
    assert summary.verdict is not AssessmentVerdict.PASS
    assert summary.required_check_ids == ("S08-shear", "S08-bearing")
    assert summary.passed_check_ids == ("S08-shear",)
    assert summary.incomplete_check_ids == ("S08-bearing",)
    assert summary.failed_check_ids == ()


def test_required_fail_and_missing_required_check_are_fail_and_incomplete() -> None:
    failed = _evaluated_check(
        "fail-shear",
        AssessmentCheckKind.FASTENER_SHEAR,
        AssessmentEvaluation.FAIL,
    )
    missing = _check(
        check_id="missing-net",
        kind=AssessmentCheckKind.NET_SECTION_TENSION,
        subject_id="cut-1",
        required=True,
        applicability=AssessmentApplicability.APPLICABLE,
        applicability_basis="Declared straight net section remains required.",
        evaluation=AssessmentEvaluation.NOT_EVALUATED,
        missing_inputs=("net_section_method",),
    )
    summary = summarize_assessment((failed, missing))
    assert summary.completeness is AssessmentCompleteness.INCOMPLETE
    assert summary.verdict is AssessmentVerdict.FAIL
    assert summary.failed_check_ids == ("fail-shear",)
    assert summary.incomplete_check_ids == ("missing-net",)
    assert summary.passed_check_ids == ()


def test_out_of_scope_is_incomplete_and_explicit_not_applicable_can_resolve() -> None:
    out = _check(
        check_id="edge-oos",
        kind=AssessmentCheckKind.EDGE_SHEAR_OUT,
        subject_id="edge-1",
        required=True,
        applicability=AssessmentApplicability.OUT_OF_SCOPE,
        applicability_basis="Curved free edge is outside the supported straight-edge method.",
        evaluation=AssessmentEvaluation.NOT_EVALUATED,
        missing_inputs=("supported_straight_edge_geometry",),
    )
    summary_out = summarize_assessment((out,))
    assert summary_out.completeness is AssessmentCompleteness.INCOMPLETE
    assert summary_out.verdict is AssessmentVerdict.NOT_EVALUATED
    assert summary_out.incomplete_check_ids == ("edge-oos",)

    not_applicable = _check(
        check_id="net-na",
        kind=AssessmentCheckKind.NET_SECTION_TENSION,
        subject_id="cut-none",
        required=True,
        applicability=AssessmentApplicability.NOT_APPLICABLE,
        applicability_basis="No tensile member cut is present in this shear-only joint.",
        evaluation=AssessmentEvaluation.NOT_EVALUATED,
        missing_inputs=(),
    )
    passed = _evaluated_check(
        "shear-pass",
        AssessmentCheckKind.FASTENER_SHEAR,
        AssessmentEvaluation.PASS,
    )
    mixed = summarize_assessment((not_applicable, passed))
    assert mixed.completeness is AssessmentCompleteness.COMPLETE
    assert mixed.verdict is AssessmentVerdict.PASS
    assert mixed.not_applicable_check_ids == ("net-na",)
    assert mixed.passed_check_ids == ("shear-pass",)

    only_na = summarize_assessment((not_applicable,))
    assert only_na.completeness is AssessmentCompleteness.COMPLETE
    assert only_na.verdict is AssessmentVerdict.NOT_APPLICABLE
    assert only_na.not_applicable_check_ids == ("net-na",)
    assert only_na.passed_check_ids == ()


def test_empty_duplicate_and_no_required_sets_fail_loudly() -> None:
    with pytest.raises(InvalidAssessmentError) as exc_info:
        summarize_assessment(())
    assert exc_info.value.code == "EMPTY_ASSESSMENT"
    with pytest.raises(InvalidAssessmentError) as exc_info:
        summarize_assessment([_check()] )  # type: ignore[arg-type]
    assert exc_info.value.code == "INVALID_CHECKS"
    first = _check(check_id="dup")
    second = _check(
        check_id="dup",
        kind=AssessmentCheckKind.MEMBER_BEARING,
        subject_id="P1",
        missing_inputs=("Fbru",),
    )
    with pytest.raises(InvalidAssessmentError) as exc_info:
        summarize_assessment((first, second))
    assert exc_info.value.code == "DUPLICATE_CHECK_ID"
    optional_only = _evaluated_check(
        "optional-pass",
        AssessmentCheckKind.FASTENER_SHEAR,
        AssessmentEvaluation.PASS,
        required=False,
    )
    with pytest.raises(InvalidAssessmentError) as exc_info:
        summarize_assessment((optional_only,))
    assert exc_info.value.code == "NO_REQUIRED_CHECKS"


def test_optional_records_do_not_control_required_summary() -> None:
    required_na = _check(
        check_id="required-na",
        kind=AssessmentCheckKind.NET_SECTION_TENSION,
        subject_id="cut-none",
        required=True,
        applicability=AssessmentApplicability.NOT_APPLICABLE,
        applicability_basis="No tensile cut in this configuration.",
        evaluation=AssessmentEvaluation.NOT_EVALUATED,
        missing_inputs=(),
    )
    optional_fail = _evaluated_check(
        "optional-fail",
        AssessmentCheckKind.FASTENER_SHEAR,
        AssessmentEvaluation.FAIL,
        required=False,
    )
    optional_pass = _evaluated_check(
        "optional-pass",
        AssessmentCheckKind.MEMBER_BEARING,
        AssessmentEvaluation.PASS,
        required=False,
        subject_id="P-optional",
    )
    summary = summarize_assessment((optional_fail, required_na, optional_pass))
    assert summary.required_check_ids == ("required-na",)
    assert summary.failed_check_ids == ()
    assert summary.passed_check_ids == ()
    assert summary.not_applicable_check_ids == ("required-na",)
    assert summary.verdict is AssessmentVerdict.NOT_APPLICABLE
    assert summary.completeness is AssessmentCompleteness.COMPLETE

    required_incomplete = _check(
        check_id="required-undetermined",
        kind=AssessmentCheckKind.MEMBER_BEARING,
        subject_id="P1",
        required=True,
        applicability=AssessmentApplicability.UNDETERMINED,
        applicability_basis="Connected-part family has not been stated.",
        evaluation=AssessmentEvaluation.NOT_EVALUATED,
        missing_inputs=("material_family",),
    )
    hidden = summarize_assessment((optional_pass, required_incomplete))
    assert hidden.verdict is AssessmentVerdict.NOT_EVALUATED
    assert hidden.completeness is AssessmentCompleteness.INCOMPLETE
    assert hidden.passed_check_ids == ()
    assert hidden.incomplete_check_ids == ("required-undetermined",)


def test_summary_preserves_required_input_order() -> None:
    failed = _evaluated_check(
        "c-fail",
        AssessmentCheckKind.FASTENER_SHEAR,
        AssessmentEvaluation.FAIL,
    )
    passed = _evaluated_check(
        "a-pass",
        AssessmentCheckKind.MEMBER_BEARING,
        AssessmentEvaluation.PASS,
        subject_id="P1",
    )
    incomplete = _check(
        check_id="b-missing",
        kind=AssessmentCheckKind.NET_SECTION_TENSION,
        subject_id="cut-1",
        missing_inputs=("A_net",),
    )
    not_applicable = _check(
        check_id="d-na",
        kind=AssessmentCheckKind.EDGE_SHEAR_OUT,
        subject_id="edge-none",
        applicability=AssessmentApplicability.NOT_APPLICABLE,
        applicability_basis="No free edge in the declared path.",
        missing_inputs=(),
    )
    summary = summarize_assessment((failed, passed, incomplete, not_applicable))
    assert summary.required_check_ids == ("c-fail", "a-pass", "b-missing", "d-na")
    assert summary.failed_check_ids == ("c-fail",)
    assert summary.passed_check_ids == ("a-pass",)
    assert summary.incomplete_check_ids == ("b-missing",)
    assert summary.not_applicable_check_ids == ("d-na",)
    assert summary.verdict is AssessmentVerdict.FAIL
    assert summary.completeness is AssessmentCompleteness.INCOMPLETE


def test_unknown_enum_string_is_rejected_on_check_construction() -> None:
    with pytest.raises(InvalidAssessmentError) as exc_info:
        _check(kind="fastener_shear")
    assert exc_info.value.code == "INVALID_KIND"
    with pytest.raises(InvalidAssessmentError) as exc_info:
        _check(required=1)
    assert exc_info.value.code == "INVALID_REQUIRED"


@pytest.mark.skipif(not MATRIX.exists(), reason="working documents are not in the public tree")
def test_source_matrix_covers_every_closed_scope_row_and_status() -> None:
    text = MATRIX.read_text(encoding="utf-8")
    kinds = (
        "fastener_shear",
        "member_bearing",
        "net_section_tension",
        "edge_shear_out",
    )
    fasteners = ("rivet", "stud", "bolt")
    materials = ("aluminium_alloy", "steel")
    headings = [
        f"### `{kind}` / `{fastener}` / `{material}`"
        for kind, fastener, material in product(kinds, fasteners, materials)
    ]
    assert len(headings) == 24
    for heading in headings:
        assert heading in text
    statuses = re.findall(
        r"^- Production status: `"
        r"(PUBLIC_GUIDANCE|LIMITED_CANDIDATE|CONTROLLED_DATA_REQUIRED|SOURCE_GAP)`$",
        text,
        flags=re.MULTILINE,
    )
    assert len(statuses) == 24
    assert statuses.count("CONTROLLED_DATA_REQUIRED") == 12
    assert statuses.count("SOURCE_GAP") == 12
    for label in (
        "PUBLIC_GUIDANCE",
        "LIMITED_CANDIDATE",
        "CONTROLLED_DATA_REQUIRED",
        "SOURCE_GAP",
    ):
        assert f"`{label}`" in text
    assert "tištěná strana 21" in text
    assert "tištěná strana 26" in text
    assert "tištěná strana 29" in text
    assert "4-57" in text
    assert "4-19" in text
    assert "4-58" in text
    assert "4-9" in text
    assert "4-37" in text
    assert NTRS_RP1228 in text
    assert "https://www.mmpds.org/" in text
    assert "AC 43.13-1B" in text
    assert "Change 1" in text
    assert "nikdy tiše" in text
    assert "MMPDS-" not in text
    assert not re.search(r"\b\d+(\.\d+)?\s*(ksi|MPa|psi)\b", text)
    windows_root_prefix = "C:" + chr(92)
    assert windows_root_prefix not in text
    fyzika = (ROOT / "docs" / "FYZIKA_A_METODY.md").read_text(encoding="utf-8")
    assert "ASSESSMENT_SOURCE_MATRIX.md" in fyzika
    zdroje = ZDROJE.read_text(encoding="utf-8")
    assert "ASSESSMENT_SOURCE_MATRIX.md" in zdroje
    assert "AC 43.13-1B" in zdroje
    assert "nikdy tiše" in zdroje


def test_assessment_package_has_no_protected_path_or_formula() -> None:
    assessment_dir = ROOT / "src" / "jointbution" / "core" / "assessment"
    windows_user_prefix = "C:" + chr(92) + "Users"
    local_tmp_fragment = ".tmp" + chr(92)
    forbidden = (
        "RF =",
        "MS =",
        "tau_s",
        windows_user_prefix,
        local_tmp_fragment,
        "MMPDS-",
        "solve_rigid_planar_group",
    )
    for path in sorted(assessment_dir.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        for snippet in forbidden:
            assert snippet not in source
    assert not hasattr(AssessmentSummary, "reserve_factor")
    assert not hasattr(AssessmentCheck, "utilization")
