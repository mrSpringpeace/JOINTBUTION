"""Fail-closed allowable matching. Synthetic claims only; no production table."""

from __future__ import annotations

import pytest

import jointbution.core
from jointbution.core import (
    AllowableApplicability,
    AllowableBasis,
    AllowableBasisMode,
    AllowableCandidateRejection,
    AllowableDefinition,
    AllowableMatch,
    AllowableMatchRequest,
    AllowableMatchStatus,
    AllowableProperty,
    AllowableReference,
    AllowableRejectionReason,
    AllowableSubjectKind,
    AssessmentCheckSet,
    AssessmentSettings,
    AssessmentSource,
    EmbeddedAllowableSnapshot,
    FastenerAssessmentDefinition,
    FastenerKind,
    FastenerShearPlane,
    InvalidAssessmentError,
    JointConfiguration,
    JointConfigurationDerivation,
    JointConfigurationGap,
    MaterialFamily,
    MemberDefinition,
    MetalJointAssessmentInput,
    Provenance,
    Quantity,
    QuantityRange,
    ShearPlaneDefinition,
    StackLayerDefinition,
    StatisticalBasis,
    derive_joint_configuration,
    match_allowable,
)

_INCH_063_MM = 1.6001999999999998
_INCH_1875_MM = 4.762499999999999
_DEFAULT_TEMPERATURE = object()


def _quantity(value: float, unit: str) -> Quantity:
    return Quantity(
        value=value,
        unit=unit,
        provenance=Provenance.USER_PROVIDED,
        confidence=1.0,
        source="synthetic match",
    )


def _millimetres(value: float, unit: str) -> float:
    return _quantity(value, unit).convert_to("mm").value


def _range(minimum: float, maximum: float, unit: str) -> QuantityRange:
    return QuantityRange(_quantity(minimum, unit), _quantity(maximum, unit))


def _member(
    member_id: str,
    *,
    designation: str = "synthetic-alloy-A",
    condition: str = "synthetic-T",
    family: MaterialFamily = MaterialFamily.ALUMINIUM_ALLOY,
) -> MemberDefinition:
    return MemberDefinition(
        member_id=member_id,
        material_family=family,
        material_designation=designation,
        product_form="sheet",
        condition=condition,
        direction="L",
    )


def _assessment(
    members: tuple[MemberDefinition, ...],
    layers: tuple[tuple[str, str, Quantity], ...],
    *,
    diameter: Quantity | None = None,
    design_temperature: object = _DEFAULT_TEMPERATURE,
) -> MetalJointAssessmentInput:
    if design_temperature is _DEFAULT_TEMPERATURE:
        temperature: Quantity | None = _quantity(296.15, "K")
    elif design_temperature is None or isinstance(design_temperature, Quantity):
        temperature = design_temperature
    else:
        raise AssertionError("design_temperature must be a Quantity or None.")
    stack = tuple(
        StackLayerDefinition(layer_id, member_id, thickness)
        for layer_id, member_id, thickness in layers
    )
    planes = tuple(
        ShearPlaneDefinition(
            f"P{index + 1}",
            stack[index].layer_id,
            stack[index + 1].layer_id,
        )
        for index in range(len(stack) - 1)
    )
    fastener_planes = tuple(
        FastenerShearPlane(plane.shear_plane_id, False) for plane in planes
    )
    fastener = FastenerAssessmentDefinition(
        fastener_id="B1",
        kind=FastenerKind.BOLT,
        material_family=MaterialFamily.STEEL,
        material_designation="synthetic-fastener-steel",
        product_form="bar",
        condition="synthetic-HT",
        direction="L",
        diameter=diameter if diameter is not None else _quantity(4.8, "mm"),
        shear_planes=fastener_planes,
    )
    return MetalJointAssessmentInput(
        members=members,
        stack_layers=stack,
        shear_planes=planes,
        fasteners=(fastener,),
        design_temperature=temperature,
    )


def _two_layer(
    *,
    m1_thickness: Quantity | None = None,
    diameter: Quantity | None = None,
    design_temperature: object = _DEFAULT_TEMPERATURE,
) -> MetalJointAssessmentInput:
    return _assessment(
        (_member("M1"), _member("M2", designation="synthetic-alloy-B")),
        (
            ("L1", "M1", m1_thickness if m1_thickness is not None else _quantity(1.6, "mm")),
            ("L2", "M2", _quantity(2.0, "mm")),
        ),
        diameter=diameter,
        design_temperature=design_temperature,
    )


def _source() -> AssessmentSource:
    return AssessmentSource(
        source_id="synthetic-source-1",
        title="Synthetic controlled allowable snapshot",
        revision="test",
        locator="contract test only; not a public table",
        public_url=None,
        scope="Matcher contract identity only; not a production allowable.",
        limitations=("No numerical production table is stored.",),
    )


def _claim(
    allowable_id: str,
    *,
    property_name: AllowableProperty,
    basis: AllowableBasis,
    value: Quantity,
    family: MaterialFamily | None,
    fastener_kind: FastenerKind | None,
    designation: str | None,
    product_form: str | None,
    condition: str | None,
    direction: str | None,
    thickness: QuantityRange | None,
    diameter: QuantityRange | None,
    temperature: QuantityRange | None,
    statistical: StatisticalBasis | None,
    joint: JointConfiguration | None,
) -> AllowableDefinition:
    return AllowableDefinition(
        allowable_id=allowable_id,
        property=property_name,
        basis=basis,
        value=value,
        applicability=AllowableApplicability(
            material_family=family,
            fastener_kind=fastener_kind,
            material_designation=designation,
            product_form=product_form,
            condition=condition,
            direction=direction,
            thickness_range=thickness,
            diameter_range=diameter,
            edge_distance_ratio=None,
            temperature_range=temperature,
            statistical_basis=statistical,
            joint_configuration=joint,
        ),
        source=_source(),
    )


def _member_fbru(allowable_id: str, **overrides: object) -> AllowableDefinition:
    fields: dict[str, object] = {
        "property_name": AllowableProperty.FBRU,
        "basis": AllowableBasis.ULTIMATE,
        "value": _quantity(400.0, "MPa"),
        "family": MaterialFamily.ALUMINIUM_ALLOY,
        "fastener_kind": None,
        "designation": "synthetic-alloy-A",
        "product_form": "sheet",
        "condition": "synthetic-T",
        "direction": "L",
        "thickness": _range(1.6, 3.2, "mm"),
        "diameter": None,
        "temperature": _range(219.15, 366.15, "K"),
        "statistical": None,
        "joint": None,
    }
    fields.update(overrides)
    return _claim(allowable_id, **fields)  # type: ignore[arg-type]


def _fastener_fsu(allowable_id: str, **overrides: object) -> AllowableDefinition:
    fields: dict[str, object] = {
        "property_name": AllowableProperty.FSU,
        "basis": AllowableBasis.ULTIMATE,
        "value": _quantity(241.0, "MPa"),
        "family": MaterialFamily.STEEL,
        "fastener_kind": FastenerKind.BOLT,
        "designation": "synthetic-fastener-steel",
        "product_form": "bar",
        "condition": "synthetic-HT",
        "direction": "L",
        "thickness": None,
        "diameter": None,
        "temperature": _range(219.15, 366.15, "K"),
        "statistical": None,
        "joint": None,
    }
    fields.update(overrides)
    return _claim(allowable_id, **fields)  # type: ignore[arg-type]


def _system_claim(allowable_id: str, **overrides: object) -> AllowableDefinition:
    fields: dict[str, object] = {
        "property_name": AllowableProperty.SYSTEM_CAPACITY,
        "basis": AllowableBasis.SYSTEM,
        "value": _quantity(10000.0, "N"),
        "family": None,
        "fastener_kind": FastenerKind.BOLT,
        "designation": None,
        "product_form": None,
        "condition": None,
        "direction": None,
        "thickness": None,
        "diameter": _range(4.0, 5.0, "mm"),
        "temperature": _range(219.15, 366.15, "K"),
        "statistical": None,
        "joint": JointConfiguration.SINGLE_SHEAR,
    }
    fields.update(overrides)
    return _claim(allowable_id, **fields)  # type: ignore[arg-type]


def _single() -> AssessmentSettings:
    return AssessmentSettings(
        AllowableBasisMode.SINGLE_VALUE,
        None,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
    )


def _statistical(basis: StatisticalBasis) -> AssessmentSettings:
    return AssessmentSettings(
        AllowableBasisMode.STATISTICAL_BASIS,
        basis,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
    )


def _snapshot(
    snapshot_id: str,
    allowables: tuple[AllowableDefinition, ...],
    *,
    library_id: str = "synthetic-controlled-library",
    library_revision: str = "r1",
) -> EmbeddedAllowableSnapshot:
    return EmbeddedAllowableSnapshot(
        snapshot_id=snapshot_id,
        library_id=library_id,
        library_revision=library_revision,
        allowables=allowables,
    )


def _layer(
    layer_id: str,
    property_name: AllowableProperty = AllowableProperty.FBRU,
) -> AllowableMatchRequest:
    return AllowableMatchRequest(AllowableSubjectKind.MEMBER_LAYER, layer_id, property_name)


def _fastener(
    property_name: AllowableProperty,
    fastener_id: str = "B1",
) -> AllowableMatchRequest:
    return AllowableMatchRequest(AllowableSubjectKind.FASTENER, fastener_id, property_name)


def _match_one(
    request: AllowableMatchRequest,
    assessment: MetalJointAssessmentInput,
    allowable: AllowableDefinition,
    settings: AssessmentSettings | None = None,
) -> AllowableMatch:
    return match_allowable(
        request,
        assessment,
        settings if settings is not None else _single(),
        (_snapshot("snap-1", (allowable,)),),
    )


def test_public_matcher_is_exported_from_core() -> None:
    assert jointbution.core.match_allowable is match_allowable
    assert jointbution.core.derive_joint_configuration is derive_joint_configuration
    assert jointbution.core.AllowableMatch is AllowableMatch
    assert jointbution.core.AllowableSubjectKind.MEMBER_LAYER.value == "member_layer"
    assert jointbution.core.AllowableMatchStatus.MISSING_PROJECT_INPUT.value == (
        "missing_project_input"
    )


def test_quantity_conversion_reproduces_boundary_magnitudes() -> None:
    assert _millimetres(0.063, "in") == _INCH_063_MM
    assert _millimetres(0.1875, "in") == _INCH_1875_MM


def test_inclusive_exact_thickness_has_no_tolerance() -> None:
    assessment = _two_layer()
    matched = _match_one(_layer("L1"), assessment, _member_fbru("fbru-metric"))
    assert matched.status is AllowableMatchStatus.MATCHED
    assert matched.matched == (AllowableReference("snap-1", "fbru-metric"),)
    assert matched.rejections == ()

    above = _match_one(
        _layer("L1"),
        assessment,
        _member_fbru("fbru-above", thickness=_range(1.61, 3.2, "mm")),
    )
    assert above.status is AllowableMatchStatus.NO_MATCH
    assert above.rejections[0].reasons == (AllowableRejectionReason.THICKNESS_OUT_OF_RANGE,)

    imperial_claim = _member_fbru("fbru-inch", thickness=_range(0.063, 0.125, "in"))
    short = _match_one(_layer("L1"), assessment, imperial_claim)
    assert short.status is AllowableMatchStatus.NO_MATCH
    assert short.rejections[0].reasons == (AllowableRejectionReason.THICKNESS_OUT_OF_RANGE,)

    imperial_layer = _two_layer(m1_thickness=_quantity(0.063, "in"))
    fitted = _match_one(_layer("L1"), imperial_layer, imperial_claim)
    assert fitted.status is AllowableMatchStatus.MATCHED
    assert fitted.matched == (AllowableReference("snap-1", "fbru-inch"),)
    assert imperial_layer.stack_layers[0].thickness.unit == "in"
    assert imperial_layer.stack_layers[0].thickness.value == 0.063


def test_member_layer_uses_layer_thickness_not_member_sum() -> None:
    fork = _assessment(
        (_member("M1"), _member("M2", designation="synthetic-alloy-B")),
        (
            ("L1", "M1", _quantity(1.6, "mm")),
            ("L2", "M2", _quantity(2.0, "mm")),
            ("L3", "M1", _quantity(1.6, "mm")),
        ),
    )
    claim = _member_fbru("fbru-layer", thickness=_range(1.6, 2.0, "mm"))
    for layer_id in ("L1", "L3"):
        result = _match_one(_layer(layer_id), fork, claim)
        assert result.status is AllowableMatchStatus.MATCHED
        assert result.matched == (AllowableReference("snap-1", "fbru-layer"),)


def test_none_qualifier_is_fail_closed_and_not_a_wildcard() -> None:
    assessment = _two_layer()
    not_applicable = _match_one(
        _layer("L1"),
        assessment,
        _member_fbru("fbru-bolt", fastener_kind=FastenerKind.BOLT),
    )
    assert not_applicable.status is AllowableMatchStatus.NO_MATCH
    assert not_applicable.rejections[0].reasons == (
        AllowableRejectionReason.QUALIFIER_NOT_APPLICABLE_TO_SUBJECT,
    )

    unspecified = _match_one(
        _fastener(AllowableProperty.FSU),
        assessment,
        _fastener_fsu("fsu-open", fastener_kind=None),
    )
    assert unspecified.status is AllowableMatchStatus.NO_MATCH
    assert unspecified.rejections[0].reasons == (AllowableRejectionReason.QUALIFIER_UNSPECIFIED,)

    mismatch = _match_one(
        _layer("L1"),
        assessment,
        _member_fbru("fbru-other", designation="synthetic-alloy-B"),
    )
    assert mismatch.status is AllowableMatchStatus.NO_MATCH
    assert mismatch.rejections[0].reasons == (AllowableRejectionReason.QUALIFIER_MISMATCH,)

    thickness_on_fastener = _match_one(
        _fastener(AllowableProperty.FSU),
        assessment,
        _fastener_fsu("fsu-thick", thickness=_range(1.0, 10.0, "mm")),
    )
    assert thickness_on_fastener.rejections[0].reasons == (
        AllowableRejectionReason.QUALIFIER_NOT_APPLICABLE_TO_SUBJECT,
    )
    fitted = _match_one(
        _fastener(AllowableProperty.FSU),
        assessment,
        _fastener_fsu("fsu-fit"),
    )
    assert fitted.status is AllowableMatchStatus.MATCHED


def test_one_claim_records_every_failing_reason() -> None:
    assessment = _two_layer(design_temperature=_quantity(400.0, "K"))
    claim = _member_fbru(
        "fbru-gaps",
        designation="synthetic-alloy-B",
        thickness=_range(2.0, 3.0, "mm"),
    )
    result = _match_one(_layer("L1"), assessment, claim)
    assert result.status is AllowableMatchStatus.NO_MATCH
    assert result.rejections[0].reasons == (
        AllowableRejectionReason.QUALIFIER_MISMATCH,
        AllowableRejectionReason.THICKNESS_OUT_OF_RANGE,
        AllowableRejectionReason.TEMPERATURE_OUT_OF_RANGE,
    )


def test_missing_design_temperature_is_not_room_temperature() -> None:
    claim = _member_fbru("fbru-temp")
    inside = _match_one(_layer("L1"), _two_layer(), claim)
    assert inside.status is AllowableMatchStatus.MATCHED

    missing = _match_one(
        _layer("L1"),
        _two_layer(design_temperature=None),
        claim,
    )
    assert missing.status is AllowableMatchStatus.MISSING_PROJECT_INPUT
    assert missing.matched == ()
    assert missing.rejections[0].reasons == (
        AllowableRejectionReason.MISSING_DESIGN_TEMPERATURE,
    )

    open_window = _member_fbru("fbru-open", temperature=None)
    for temperature in (_quantity(296.15, "K"), None):
        result = _match_one(
            _layer("L1"),
            _two_layer(design_temperature=temperature),
            open_window,
        )
        assert result.status is AllowableMatchStatus.NO_MATCH
        assert result.rejections[0].reasons == (AllowableRejectionReason.QUALIFIER_UNSPECIFIED,)

    hot = _match_one(
        _layer("L1"),
        _two_layer(design_temperature=_quantity(400.0, "K")),
        claim,
    )
    assert hot.status is AllowableMatchStatus.NO_MATCH
    assert hot.rejections[0].reasons == (AllowableRejectionReason.TEMPERATURE_OUT_OF_RANGE,)


def test_missing_temperature_status_requires_exactly_that_reason() -> None:
    assessment = _two_layer(design_temperature=None)
    plain = _member_fbru("fbru-temp")
    renamed = _member_fbru("fbru-renamed", designation="synthetic-alloy-B")
    mixed = match_allowable(
        _layer("L1"),
        assessment,
        _single(),
        (_snapshot("snap-1", (plain, renamed)),),
    )
    assert mixed.status is AllowableMatchStatus.MISSING_PROJECT_INPUT
    assert mixed.matched == ()
    assert mixed.rejections[1].reasons == (
        AllowableRejectionReason.QUALIFIER_MISMATCH,
        AllowableRejectionReason.MISSING_DESIGN_TEMPERATURE,
    )

    only_mixed = _match_one(_layer("L1"), assessment, renamed)
    assert only_mixed.status is AllowableMatchStatus.NO_MATCH


def test_single_value_keeps_both_bases_and_statistical_mode_selects_one() -> None:
    assessment = _two_layer()
    claim_a = _member_fbru(
        "fbru-a",
        value=_quantity(80.0, "ksi"),
        statistical=StatisticalBasis.A_BASIS,
    )
    claim_b = _member_fbru(
        "fbru-b",
        value=_quantity(85.0, "ksi"),
        statistical=StatisticalBasis.B_BASIS,
    )
    snapshots = (
        _snapshot("snap-a", (claim_a,), library_revision="rA"),
        _snapshot(
            "snap-b",
            (claim_b,),
            library_id="synthetic-controlled-library-b",
            library_revision="rB",
        ),
    )
    ambiguous = match_allowable(_layer("L1"), assessment, _single(), snapshots)
    assert ambiguous.status is AllowableMatchStatus.AMBIGUOUS
    assert ambiguous.matched == (
        AllowableReference("snap-a", "fbru-a"),
        AllowableReference("snap-b", "fbru-b"),
    )
    assert ambiguous.rejections == ()

    selected = match_allowable(
        _layer("L1"),
        assessment,
        _statistical(StatisticalBasis.B_BASIS),
        snapshots,
    )
    assert selected.status is AllowableMatchStatus.MATCHED
    assert selected.matched == (AllowableReference("snap-b", "fbru-b"),)
    assert selected.rejections == (
        AllowableCandidateRejection(
            AllowableReference("snap-a", "fbru-a"),
            (AllowableRejectionReason.STATISTICAL_BASIS_MISMATCH,),
        ),
    )

    plain = _member_fbru("fbru-plain", statistical=None)
    single_plain = _match_one(_layer("L1"), assessment, plain, _single())
    assert single_plain.status is AllowableMatchStatus.MATCHED
    basis_plain = _match_one(
        _layer("L1"),
        assessment,
        plain,
        _statistical(StatisticalBasis.B_BASIS),
    )
    assert basis_plain.status is AllowableMatchStatus.NO_MATCH
    assert basis_plain.rejections[0].reasons == (
        AllowableRejectionReason.STATISTICAL_BASIS_MISMATCH,
    )


def test_joint_configuration_derivation_is_exact() -> None:
    two = derive_joint_configuration(_two_layer())
    assert two.configuration is JointConfiguration.SINGLE_SHEAR
    assert two.gap is None

    symmetric = _assessment(
        (_member("M1"), _member("M2", designation="synthetic-alloy-B")),
        (
            ("L1", "M1", _quantity(1.6, "mm")),
            ("L2", "M2", _quantity(2.0, "mm")),
            ("L3", "M1", _quantity(1.6, "mm")),
        ),
    )
    derived = derive_joint_configuration(symmetric)
    assert derived.configuration is JointConfiguration.SYMMETRIC_DOUBLE_SHEAR
    assert derived.gap is None

    unequal = _assessment(
        (_member("M1"), _member("M2", designation="synthetic-alloy-B")),
        (
            ("L1", "M1", _quantity(1.6, "mm")),
            ("L2", "M2", _quantity(2.0, "mm")),
            ("L3", "M1", _quantity(2.0, "mm")),
        ),
    )
    assert derive_joint_configuration(unequal).gap is (
        JointConfigurationGap.ASYMMETRIC_OUTER_LAYERS
    )

    imperial_outer = _assessment(
        (_member("M1"), _member("M2", designation="synthetic-alloy-B")),
        (
            ("L1", "M1", _quantity(1.6, "mm")),
            ("L2", "M2", _quantity(2.0, "mm")),
            ("L3", "M1", _quantity(0.063, "in")),
        ),
    )
    assert _millimetres(1.6, "mm") != _millimetres(0.063, "in")
    assert derive_joint_configuration(imperial_outer).gap is (
        JointConfigurationGap.ASYMMETRIC_OUTER_LAYERS
    )

    condition = _assessment(
        (
            _member("M1", condition="synthetic-T"),
            _member("M2", designation="synthetic-alloy-B"),
            _member("M3", condition="synthetic-T2"),
        ),
        (
            ("L1", "M1", _quantity(1.6, "mm")),
            ("L2", "M2", _quantity(2.0, "mm")),
            ("L3", "M3", _quantity(1.6, "mm")),
        ),
    )
    assert derive_joint_configuration(condition).gap is (
        JointConfigurationGap.ASYMMETRIC_OUTER_LAYERS
    )

    shared = _assessment(
        (_member("M1"), _member("M2")),
        (
            ("L1", "M1", _quantity(1.6, "mm")),
            ("L2", "M1", _quantity(2.0, "mm")),
            ("L3", "M2", _quantity(1.6, "mm")),
        ),
    )
    assert derive_joint_configuration(shared).gap is (
        JointConfigurationGap.MIDDLE_LAYER_SHARES_OUTER_MEMBER
    )

    four = _assessment(
        (_member("M1"), _member("M2", designation="synthetic-alloy-B")),
        (
            ("L1", "M1", _quantity(1.6, "mm")),
            ("L2", "M2", _quantity(2.0, "mm")),
            ("L3", "M1", _quantity(1.6, "mm")),
            ("L4", "M2", _quantity(2.0, "mm")),
        ),
    )
    assert derive_joint_configuration(four).gap is JointConfigurationGap.UNSUPPORTED_LAYER_COUNT


def test_stated_configuration_follows_the_derived_stack() -> None:
    mismatch = _match_one(
        _layer("L1"),
        _two_layer(),
        _member_fbru("fbru-double", joint=JointConfiguration.SYMMETRIC_DOUBLE_SHEAR),
    )
    assert mismatch.status is AllowableMatchStatus.NO_MATCH
    assert mismatch.rejections[0].reasons == (
        AllowableRejectionReason.JOINT_CONFIGURATION_MISMATCH,
    )

    asymmetric = _assessment(
        (_member("M1"), _member("M2", designation="synthetic-alloy-B")),
        (
            ("L1", "M1", _quantity(1.6, "mm")),
            ("L2", "M2", _quantity(2.0, "mm")),
            ("L3", "M1", _quantity(2.0, "mm")),
        ),
    )
    undetermined = _match_one(
        _layer("L1"),
        asymmetric,
        _member_fbru("fbru-stated", joint=JointConfiguration.SYMMETRIC_DOUBLE_SHEAR),
    )
    assert undetermined.status is AllowableMatchStatus.NO_MATCH
    assert undetermined.rejections[0].reasons == (
        AllowableRejectionReason.JOINT_CONFIGURATION_UNDETERMINED,
    )
    open_claim = _match_one(
        _layer("L1"),
        asymmetric,
        _member_fbru("fbru-open", joint=None),
    )
    assert open_claim.status is AllowableMatchStatus.MATCHED


def test_system_capacity_matches_fastener_diameter_and_every_layer() -> None:
    metric = _match_one(
        _fastener(AllowableProperty.SYSTEM_CAPACITY),
        _two_layer(),
        _system_claim("system-metric"),
    )
    assert metric.status is AllowableMatchStatus.MATCHED
    assert metric.matched == (AllowableReference("snap-1", "system-metric"),)

    imperial = _match_one(
        _fastener(AllowableProperty.SYSTEM_CAPACITY),
        _two_layer(diameter=_quantity(0.1875, "in")),
        _system_claim("system-inch"),
    )
    assert _millimetres(0.1875, "in") == _INCH_1875_MM
    assert imperial.status is AllowableMatchStatus.MATCHED

    wide = _match_one(
        _fastener(AllowableProperty.SYSTEM_CAPACITY),
        _two_layer(),
        _system_claim("system-wide", diameter=_range(5.0, 6.0, "mm")),
    )
    assert wide.status is AllowableMatchStatus.NO_MATCH
    assert wide.rejections[0].reasons == (AllowableRejectionReason.DIAMETER_OUT_OF_RANGE,)

    thin = _match_one(
        _fastener(AllowableProperty.SYSTEM_CAPACITY),
        _two_layer(),
        _system_claim("system-thin", thickness=_range(1.0, 1.8, "mm")),
    )
    assert thin.status is AllowableMatchStatus.NO_MATCH
    assert thin.rejections[0].reasons == (AllowableRejectionReason.THICKNESS_OUT_OF_RANGE,)

    with pytest.raises(InvalidAssessmentError) as unsupported:
        match_allowable(
            AllowableMatchRequest(
                AllowableSubjectKind.MEMBER_LAYER,
                "L1",
                AllowableProperty.SYSTEM_CAPACITY,
            ),
            _two_layer(),
            _single(),
            (),
        )
    assert unsupported.value.code == "UNSUPPORTED_SUBJECT_PROPERTY"

    with pytest.raises(InvalidAssessmentError) as unknown_layer:
        match_allowable(_layer("missing-layer"), _two_layer(), _single(), ())
    assert unknown_layer.value.code == "UNKNOWN_MATCH_SUBJECT"
    with pytest.raises(InvalidAssessmentError) as unknown_fastener:
        match_allowable(
            _fastener(AllowableProperty.FSU, "missing-fastener"),
            _two_layer(),
            _single(),
            (),
        )
    assert unknown_fastener.value.code == "UNKNOWN_MATCH_SUBJECT"


def test_other_properties_are_omitted_and_match_status_is_consistent() -> None:
    assessment = _two_layer()
    fbru = _member_fbru("fbru-fit")
    ftu = _member_fbru(
        "ftu-other",
        property_name=AllowableProperty.FTU,
        basis=AllowableBasis.ULTIMATE,
    )
    wrong = _member_fbru("fbru-wrong", designation="synthetic-alloy-B")
    snapshots = (
        _snapshot("snap-1", (ftu, fbru)),
        _snapshot("snap-2", (wrong,), library_id="synthetic-other", library_revision="r2"),
    )
    settings = _single()
    snapshot_identity = id(snapshots)
    result = match_allowable(_layer("L1"), assessment, settings, snapshots)
    assert result.status is AllowableMatchStatus.MATCHED
    assert result.matched == (AllowableReference("snap-1", "fbru-fit"),)
    assert result.rejections == (
        AllowableCandidateRejection(
            AllowableReference("snap-2", "fbru-wrong"),
            (AllowableRejectionReason.QUALIFIER_MISMATCH,),
        ),
    )
    assert all(item.reference.allowable_id != "ftu-other" for item in result.rejections)
    assert id(snapshots) == snapshot_identity
    assert assessment.stack_layers[0].thickness.value == 1.6
    assert settings.allowable_basis_mode is AllowableBasisMode.SINGLE_VALUE

    empty = match_allowable(_layer("L1", AllowableProperty.FCY), assessment, settings, snapshots)
    assert empty.status is AllowableMatchStatus.NO_MATCH
    assert empty.matched == ()
    assert empty.rejections == ()

    request = _layer("L1")
    reference = AllowableReference("snap-1", "fbru-fit")
    with pytest.raises(InvalidAssessmentError) as none_matched:
        AllowableMatch(request, AllowableMatchStatus.MATCHED, (), ())
    assert none_matched.value.code == "INCONSISTENT_MATCH_STATUS"
    with pytest.raises(InvalidAssessmentError) as two_matched:
        AllowableMatch(
            request,
            AllowableMatchStatus.MATCHED,
            (reference, AllowableReference("snap-2", "fbru-wrong")),
            (),
        )
    assert two_matched.value.code == "INCONSISTENT_MATCH_STATUS"


def test_records_reject_wrong_types_and_inconsistent_derivation() -> None:
    assessment = _two_layer()
    with pytest.raises(InvalidAssessmentError) as bad_request:
        match_allowable(object(), assessment, _single(), ())  # type: ignore[arg-type]
    assert bad_request.value.code == "INVALID_MATCH_REQUEST"
    with pytest.raises(InvalidAssessmentError) as bad_subject:
        AllowableMatchRequest(AllowableSubjectKind.MEMBER_LAYER, " L1", AllowableProperty.FBRU)
    assert bad_subject.value.code == "INVALID_SUBJECT_ID"
    with pytest.raises(InvalidAssessmentError) as bad_assessment:
        derive_joint_configuration(object())  # type: ignore[arg-type]
    assert bad_assessment.value.code == "INVALID_ASSESSMENT_INPUT"
    with pytest.raises(InvalidAssessmentError) as both:
        JointConfigurationDerivation(
            JointConfiguration.SINGLE_SHEAR,
            JointConfigurationGap.UNSUPPORTED_LAYER_COUNT,
        )
    assert both.value.code == "INCONSISTENT_CONFIGURATION_DERIVATION"
    with pytest.raises(InvalidAssessmentError) as empty_reasons:
        AllowableCandidateRejection(AllowableReference("snap-1", "fbru-fit"), ())
    assert empty_reasons.value.code == "EMPTY_REJECTION_REASONS"
    with pytest.raises(InvalidAssessmentError) as unordered:
        AllowableCandidateRejection(
            AllowableReference("snap-1", "fbru-fit"),
            (
                AllowableRejectionReason.THICKNESS_OUT_OF_RANGE,
                AllowableRejectionReason.QUALIFIER_MISMATCH,
            ),
        )
    assert unordered.value.code == "REJECTION_REASONS_OUT_OF_ORDER"
