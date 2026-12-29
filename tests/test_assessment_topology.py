"""Metal-joint topology records, stack planes and embedded snapshots."""

from __future__ import annotations

from dataclasses import replace

import pytest

import jointbution.core
from conftest import make_minimal_document
from jointbution.core import (
    AllowableApplicability,
    AllowableBasis,
    AllowableDefinition,
    AllowableProperty,
    AssessmentSource,
    EmbeddedAllowableSnapshot,
    FastenerAssessmentDefinition,
    FastenerKind,
    FastenerShearPlane,
    InvalidAssessmentError,
    InvalidProjectError,
    JointConfiguration,
    MaterialFamily,
    MemberDefinition,
    MetalJointAssessmentInput,
    Provenance,
    Quantity,
    QuantityRange,
    ShearPlaneDefinition,
    StackLayerDefinition,
    StatisticalBasis,
)
from jointbution.core.assessment import (
    FastenerAssessmentDefinition as PackageFastener,
)
from jointbution.core.assessment import (
    MetalJointAssessmentInput as PackageInput,
)


def _quantity(
    value: float,
    unit: str,
    *,
    provenance: Provenance = Provenance.USER_PROVIDED,
    confidence: float = 1.0,
    source: str | None = "synthetic topology",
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


def _member(
    member_id: str,
    family: MaterialFamily = MaterialFamily.ALUMINIUM_ALLOY,
    *,
    designation: str = "synthetic-alloy-A",
) -> MemberDefinition:
    return MemberDefinition(
        member_id=member_id,
        material_family=family,
        material_designation=designation,
        product_form="sheet",
        condition="synthetic-T",
        direction="L",
    )


def _layer(
    layer_id: str,
    member_id: str,
    thickness: Quantity | None = None,
) -> StackLayerDefinition:
    return StackLayerDefinition(
        layer_id=layer_id,
        member_id=member_id,
        thickness=thickness if thickness is not None else _quantity(2.0, "mm"),
    )


def _plane(
    shear_plane_id: str,
    first_layer_id: str,
    second_layer_id: str,
) -> ShearPlaneDefinition:
    return ShearPlaneDefinition(
        shear_plane_id=shear_plane_id,
        first_layer_id=first_layer_id,
        second_layer_id=second_layer_id,
    )


def _fastener_plane(shear_plane_id: str, thread: bool = False) -> FastenerShearPlane:
    return FastenerShearPlane(
        shear_plane_id=shear_plane_id,
        thread_in_shear_plane=thread,
    )


def _fastener(
    fastener_id: str,
    *,
    kind: FastenerKind = FastenerKind.BOLT,
    family: MaterialFamily = MaterialFamily.STEEL,
    diameter: Quantity | None = None,
    shear_planes: tuple[FastenerShearPlane, ...] | None = None,
    thread_minor_area: Quantity | None = None,
) -> FastenerAssessmentDefinition:
    return FastenerAssessmentDefinition(
        fastener_id=fastener_id,
        kind=kind,
        material_family=family,
        material_designation="synthetic-fastener-steel",
        product_form="bar",
        condition="synthetic-HT",
        direction="L",
        diameter=diameter if diameter is not None else _quantity(6.0, "mm"),
        shear_planes=shear_planes if shear_planes is not None else (_fastener_plane("P1"),),
        thread_minor_area=thread_minor_area,
    )


def make_two_layer_assessment(
    *,
    fasteners: tuple[FastenerAssessmentDefinition, ...] | None = None,
    design_temperature: Quantity | None = None,
) -> MetalJointAssessmentInput:
    return MetalJointAssessmentInput(
        members=(
            _member("M1"),
            _member("M2", MaterialFamily.STEEL, designation="synthetic-steel-A"),
        ),
        stack_layers=(_layer("L1", "M1"), _layer("L2", "M2", _quantity(3.0, "mm"))),
        shear_planes=(_plane("P1", "L1", "L2"),),
        fasteners=fasteners if fasteners is not None else (_fastener("AF1"),),
        design_temperature=design_temperature,
    )


def make_three_layer_assessment(
    *,
    fastener_kind: FastenerKind = FastenerKind.BOLT,
    thread_states: tuple[bool, bool] = (False, True),
) -> MetalJointAssessmentInput:
    return MetalJointAssessmentInput(
        members=(
            _member("M1"),
            _member("M2", MaterialFamily.STEEL, designation="synthetic-steel-A"),
        ),
        stack_layers=(
            _layer("L1", "M1"),
            _layer("L2", "M2", _quantity(4.0, "mm")),
            _layer("L3", "M1", _quantity(2.5, "mm")),
        ),
        shear_planes=(_plane("P1", "L1", "L2"), _plane("P2", "L2", "L3")),
        fasteners=(
            _fastener(
                "AF1",
                kind=fastener_kind,
                shear_planes=(
                    _fastener_plane("P1", thread_states[0]),
                    _fastener_plane("P2", thread_states[1]),
                ),
            ),
        ),
        design_temperature=None,
    )


def make_synthetic_source() -> AssessmentSource:
    return AssessmentSource(
        source_id="synthetic-source-1",
        title="Synthetic controlled allowable snapshot",
        revision="test",
        locator="contract test only; not a public table",
        public_url=None,
        scope="Authorized snapshot identity for topology tests; not MMPDS.",
        limitations=("No numerical production table is stored in the repository.",),
    )


def make_synthetic_allowable(
    allowable_id: str,
    *,
    value: Quantity | None = None,
    property_name: AllowableProperty = AllowableProperty.FSU,
    basis: AllowableBasis = AllowableBasis.ULTIMATE,
) -> AllowableDefinition:
    return AllowableDefinition(
        allowable_id=allowable_id,
        property=property_name,
        basis=basis,
        value=value
        if value is not None
        else _quantity(241.0, "MPa", provenance=Provenance.LIBRARY, source="synthetic Fsu"),
        applicability=AllowableApplicability(
            material_family=MaterialFamily.STEEL,
            fastener_kind=FastenerKind.BOLT,
            material_designation="synthetic-fastener-steel",
            product_form="bar",
            condition="synthetic-HT",
            direction="L",
            thickness_range=QuantityRange(_quantity(1.0, "mm"), _quantity(10.0, "mm")),
            diameter_range=None,
            edge_distance_ratio=None,
            temperature_range=QuantityRange(_quantity(219.15, "K"), _quantity(366.15, "K")),
            statistical_basis=StatisticalBasis.A_BASIS,
            joint_configuration=JointConfiguration.SINGLE_SHEAR,
            limitations=("Synthetic applicability window for contract tests.",),
        ),
        source=make_synthetic_source(),
    )


def make_synthetic_snapshot(
    snapshot_id: str = "snap-1",
    *,
    allowables: tuple[AllowableDefinition, ...] | None = None,
    library_revision: str = "r1",
) -> EmbeddedAllowableSnapshot:
    return EmbeddedAllowableSnapshot(
        snapshot_id=snapshot_id,
        library_id="synthetic-controlled-library",
        library_revision=library_revision,
        allowables=allowables if allowables is not None else (make_synthetic_allowable("all-1"),),
    )


def test_public_topology_records_are_exported() -> None:
    for name in (
        "MemberDefinition",
        "StackLayerDefinition",
        "ShearPlaneDefinition",
        "FastenerShearPlane",
        "FastenerAssessmentDefinition",
        "MetalJointAssessmentInput",
        "EmbeddedAllowableSnapshot",
    ):
        assert hasattr(jointbution.core, name)
    assert PackageFastener is FastenerAssessmentDefinition
    assert PackageInput is MetalJointAssessmentInput


def test_member_rejects_blank_ids_and_unknown_family() -> None:
    with pytest.raises(InvalidAssessmentError) as blank:
        _member(" ")
    assert blank.value.code == "INVALID_MEMBER_ID"
    with pytest.raises(InvalidAssessmentError) as padded:
        _member(" M1")
    assert padded.value.code == "INVALID_MEMBER_ID"
    with pytest.raises(InvalidAssessmentError) as family:
        MemberDefinition(
            member_id="M1",
            material_family="composite",  # type: ignore[arg-type]
            material_designation="synthetic-alloy-A",
            product_form="sheet",
            condition="synthetic-T",
            direction="L",
        )
    assert family.value.code == "INVALID_MATERIAL_FAMILY"


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("material_designation", "", "INVALID_MATERIAL_DESIGNATION"),
        ("product_form", " sheet", "INVALID_PRODUCT_FORM"),
        ("condition", " ", "INVALID_CONDITION"),
        ("direction", "L ", "INVALID_DIRECTION"),
    ],
)
def test_member_rejects_blank_qualifiers(field: str, value: str, code: str) -> None:
    kwargs = {
        "member_id": "M1",
        "material_family": MaterialFamily.ALUMINIUM_ALLOY,
        "material_designation": "synthetic-alloy-A",
        "product_form": "sheet",
        "condition": "synthetic-T",
        "direction": "L",
        field: value,
    }
    with pytest.raises(InvalidAssessmentError) as exc_info:
        MemberDefinition(**kwargs)
    assert exc_info.value.code == code


def test_thickness_and_diameter_preserve_quantity_and_reject_non_positive() -> None:
    thickness = _quantity(
        0.08,
        "in",
        provenance=Provenance.IMPORTED_LEGACY,
        confidence=0.6,
        source="synthetic imperial thickness",
        warnings=("authored inch thickness",),
    )
    layer = _layer("L1", "M1", thickness)
    assert layer.thickness is thickness
    assert layer.thickness.unit == "in"
    assert layer.thickness.source == "synthetic imperial thickness"
    with pytest.raises(InvalidAssessmentError) as zero:
        _layer("L1", "M1", _quantity(0.0, "mm"))
    assert zero.value.code == "NON_POSITIVE_THICKNESS"
    with pytest.raises(InvalidAssessmentError) as force:
        _layer("L1", "M1", _quantity(2.0, "N"))
    assert force.value.code == "INVALID_THICKNESS_DIMENSION"
    with pytest.raises(InvalidAssessmentError) as not_quantity:
        StackLayerDefinition("L1", "M1", 2.0)  # type: ignore[arg-type]
    assert not_quantity.value.code == "INVALID_THICKNESS"

    diameter = _quantity(
        0.25,
        "in",
        provenance=Provenance.LIBRARY,
        confidence=0.9,
        source="synthetic imperial diameter",
        warnings=("authored inch diameter",),
    )
    fastener = _fastener("AF1", diameter=diameter)
    assert fastener.diameter is diameter
    with pytest.raises(InvalidAssessmentError) as negative:
        _fastener("AF1", diameter=_quantity(-1.0, "mm"))
    assert negative.value.code == "NON_POSITIVE_DIAMETER"
    with pytest.raises(InvalidAssessmentError) as dimension:
        _fastener("AF1", diameter=_quantity(6.0, "MPa"))
    assert dimension.value.code == "INVALID_DIAMETER_DIMENSION"


def test_thread_flag_requires_real_bool() -> None:
    with pytest.raises(InvalidAssessmentError) as integer:
        FastenerShearPlane("P1", 1)  # type: ignore[arg-type]
    assert integer.value.code == "INVALID_REQUIRED"
    with pytest.raises(InvalidAssessmentError) as zero:
        FastenerShearPlane("P1", 0)  # type: ignore[arg-type]
    assert zero.value.code == "INVALID_REQUIRED"
    plane = FastenerShearPlane("P1", False)
    assert plane.thread_in_shear_plane is False


def test_rivet_forbids_thread_in_any_plane() -> None:
    with pytest.raises(InvalidAssessmentError) as exc_info:
        _fastener(
            "AF1",
            kind=FastenerKind.RIVET,
            family=MaterialFamily.ALUMINIUM_ALLOY,
            shear_planes=(_fastener_plane("P1", True),),
        )
    assert exc_info.value.code == "THREADED_RIVET_FORBIDDEN"
    rivet = _fastener(
        "AF1",
        kind=FastenerKind.RIVET,
        family=MaterialFamily.ALUMINIUM_ALLOY,
        shear_planes=(_fastener_plane("P1", False),),
    )
    assert rivet.kind is FastenerKind.RIVET
    assert rivet.shear_planes[0].thread_in_shear_plane is False


def test_unknown_fastener_kind_is_rejected() -> None:
    with pytest.raises(InvalidAssessmentError) as exc_info:
        FastenerAssessmentDefinition(
            fastener_id="AF1",
            kind="nail",  # type: ignore[arg-type]
            material_family=MaterialFamily.STEEL,
            material_designation="synthetic-fastener-steel",
            product_form="bar",
            condition="synthetic-HT",
            direction="L",
            diameter=_quantity(6.0, "mm"),
            shear_planes=(_fastener_plane("P1"),),
        )
    assert exc_info.value.code == "INVALID_FASTENER_KIND"


def test_two_layer_stack_has_one_plane_three_layer_has_two() -> None:
    two = make_two_layer_assessment()
    assert len(two.stack_layers) == 2
    assert len(two.shear_planes) == 1
    assert two.shear_planes[0].first_layer_id == "L1"
    assert two.shear_planes[0].second_layer_id == "L2"
    three = make_three_layer_assessment()
    assert len(three.stack_layers) == 3
    assert len(three.shear_planes) == 2
    assert [plane.shear_plane_id for plane in three.shear_planes] == ["P1", "P2"]
    assert three.fasteners[0].shear_planes[0].shear_plane_id == "P1"
    assert three.fasteners[0].shear_planes[1].shear_plane_id == "P2"


def test_missing_reversed_repeated_and_non_adjacent_planes_fail() -> None:
    base_members = (
        _member("M1"),
        _member("M2", MaterialFamily.STEEL, designation="synthetic-steel-A"),
    )
    layers = (
        _layer("L1", "M1"),
        _layer("L2", "M2"),
        _layer("L3", "M1"),
    )
    fastener = _fastener(
        "AF1",
        shear_planes=(_fastener_plane("P1"), _fastener_plane("P2")),
    )
    with pytest.raises(InvalidAssessmentError) as missing:
        MetalJointAssessmentInput(
            members=base_members,
            stack_layers=layers,
            shear_planes=(_plane("P1", "L1", "L2"),),
            fasteners=(fastener,),
            design_temperature=None,
        )
    assert missing.value.code == "SHEAR_PLANE_STACK_MISMATCH"
    with pytest.raises(InvalidAssessmentError) as reversed_plane:
        MetalJointAssessmentInput(
            members=base_members,
            stack_layers=layers,
            shear_planes=(_plane("P1", "L2", "L1"), _plane("P2", "L2", "L3")),
            fasteners=(fastener,),
            design_temperature=None,
        )
    assert reversed_plane.value.code == "SHEAR_PLANE_STACK_MISMATCH"
    with pytest.raises(InvalidAssessmentError) as repeated:
        MetalJointAssessmentInput(
            members=base_members,
            stack_layers=layers,
            shear_planes=(_plane("P1", "L1", "L2"), _plane("P2", "L1", "L2")),
            fasteners=(fastener,),
            design_temperature=None,
        )
    assert repeated.value.code == "SHEAR_PLANE_STACK_MISMATCH"
    with pytest.raises(InvalidAssessmentError) as skipped:
        MetalJointAssessmentInput(
            members=base_members,
            stack_layers=layers,
            shear_planes=(_plane("P1", "L1", "L2"), _plane("P2", "L1", "L3")),
            fasteners=(fastener,),
            design_temperature=None,
        )
    assert skipped.value.code == "SHEAR_PLANE_STACK_MISMATCH"


def test_fastener_must_enumerate_declared_planes_in_stack_order() -> None:
    with pytest.raises(InvalidAssessmentError) as wrong_order:
        MetalJointAssessmentInput(
            members=(
                _member("M1"),
                _member("M2", MaterialFamily.STEEL, designation="synthetic-steel-A"),
            ),
            stack_layers=(
                _layer("L1", "M1"),
                _layer("L2", "M2"),
                _layer("L3", "M1"),
            ),
            shear_planes=(_plane("P1", "L1", "L2"), _plane("P2", "L2", "L3")),
            fasteners=(
                _fastener(
                    "AF1",
                    shear_planes=(_fastener_plane("P2"), _fastener_plane("P1")),
                ),
            ),
            design_temperature=None,
        )
    assert wrong_order.value.code == "FASTENER_SHEAR_PLANE_MISMATCH"
    with pytest.raises(InvalidAssessmentError) as omitted:
        make_two_layer_assessment(
            fasteners=(
                _fastener(
                    "AF1",
                    kind=FastenerKind.BOLT,
                    shear_planes=(),
                ),
            )
        )
    assert omitted.value.code == "FASTENER_SHEAR_PLANE_MISMATCH"


def test_bolt_and_stud_keep_explicit_per_plane_thread_state() -> None:
    bolt = make_three_layer_assessment(
        fastener_kind=FastenerKind.BOLT,
        thread_states=(False, True),
    )
    stud = make_three_layer_assessment(
        fastener_kind=FastenerKind.STUD,
        thread_states=(True, False),
    )
    assert bolt.fasteners[0].kind is FastenerKind.BOLT
    assert [item.thread_in_shear_plane for item in bolt.fasteners[0].shear_planes] == [
        False,
        True,
    ]
    assert stud.fasteners[0].kind is FastenerKind.STUD
    assert [item.thread_in_shear_plane for item in stud.fasteners[0].shear_planes] == [
        True,
        False,
    ]


def test_aluminium_and_steel_members_and_fasteners_are_accepted() -> None:
    aluminium = _member("M1", MaterialFamily.ALUMINIUM_ALLOY)
    steel = _member("M2", MaterialFamily.STEEL, designation="synthetic-steel-A")
    rivet = _fastener(
        "AF1",
        kind=FastenerKind.RIVET,
        family=MaterialFamily.ALUMINIUM_ALLOY,
    )
    bolt = _fastener("AF2", kind=FastenerKind.BOLT, family=MaterialFamily.STEEL)
    joint = MetalJointAssessmentInput(
        members=(aluminium, steel),
        stack_layers=(_layer("L1", "M1"), _layer("L2", "M2")),
        shear_planes=(_plane("P1", "L1", "L2"),),
        fasteners=(rivet, bolt),
        design_temperature=None,
    )
    assert joint.members[0].material_family is MaterialFamily.ALUMINIUM_ALLOY
    assert joint.members[1].material_family is MaterialFamily.STEEL
    assert joint.fasteners[0].kind is FastenerKind.RIVET
    assert joint.fasteners[1].kind is FastenerKind.BOLT


def test_duplicate_ids_and_wrong_tuple_types_fail() -> None:
    with pytest.raises(InvalidAssessmentError) as members:
        MetalJointAssessmentInput(
            members=(_member("M1"), _member("M1")),
            stack_layers=(_layer("L1", "M1"), _layer("L2", "M1")),
            shear_planes=(_plane("P1", "L1", "L2"),),
            fasteners=(_fastener("AF1"),),
            design_temperature=None,
        )
    assert members.value.code == "DUPLICATE_MEMBER_ID"
    with pytest.raises(InvalidAssessmentError) as layers:
        MetalJointAssessmentInput(
            members=(_member("M1"), _member("M2", MaterialFamily.STEEL, designation="s")),
            stack_layers=(_layer("L1", "M1"), _layer("L1", "M2")),
            shear_planes=(_plane("P1", "L1", "L2"),),
            fasteners=(_fastener("AF1"),),
            design_temperature=None,
        )
    assert layers.value.code == "DUPLICATE_LAYER_ID"
    with pytest.raises(InvalidAssessmentError) as not_tuple:
        MetalJointAssessmentInput(
            members=[_member("M1"), _member("M2", MaterialFamily.STEEL, designation="s")],  # type: ignore[arg-type]
            stack_layers=(_layer("L1", "M1"), _layer("L2", "M2")),
            shear_planes=(_plane("P1", "L1", "L2"),),
            fasteners=(_fastener("AF1"),),
            design_temperature=None,
        )
    assert not_tuple.value.code == "INVALID_MEMBERS"


def test_unused_and_unknown_members_and_insufficient_stack_fail() -> None:
    with pytest.raises(InvalidAssessmentError) as unknown:
        MetalJointAssessmentInput(
            members=(_member("M1"), _member("M2", MaterialFamily.STEEL, designation="s")),
            stack_layers=(_layer("L1", "M1"), _layer("L2", "M9")),
            shear_planes=(_plane("P1", "L1", "L2"),),
            fasteners=(_fastener("AF1"),),
            design_temperature=None,
        )
    assert unknown.value.code == "UNKNOWN_LAYER_MEMBER"
    with pytest.raises(InvalidAssessmentError) as unused:
        MetalJointAssessmentInput(
            members=(
                _member("M1"),
                _member("M2", MaterialFamily.STEEL, designation="s"),
                _member("M3"),
            ),
            stack_layers=(_layer("L1", "M1"), _layer("L2", "M2")),
            shear_planes=(_plane("P1", "L1", "L2"),),
            fasteners=(_fastener("AF1"),),
            design_temperature=None,
        )
    assert unused.value.code == "UNUSED_MEMBER"
    with pytest.raises(InvalidAssessmentError) as one_layer:
        MetalJointAssessmentInput(
            members=(_member("M1"), _member("M2", MaterialFamily.STEEL, designation="s")),
            stack_layers=(_layer("L1", "M1"),),
            shear_planes=(),
            fasteners=(_fastener("AF1"),),
            design_temperature=None,
        )
    assert one_layer.value.code == "INSUFFICIENT_STACK_LAYERS"
    with pytest.raises(InvalidAssessmentError) as one_member:
        MetalJointAssessmentInput(
            members=(_member("M1"),),
            stack_layers=(_layer("L1", "M1"), _layer("L2", "M1")),
            shear_planes=(_plane("P1", "L1", "L2"),),
            fasteners=(_fastener("AF1"),),
            design_temperature=None,
        )
    assert one_member.value.code == "INSUFFICIENT_MEMBERS"


def test_design_temperature_is_optional_and_must_convert_to_kelvin() -> None:
    temperature = _quantity(
        70.0,
        "degF",
        provenance=Provenance.USER_PROVIDED,
        confidence=0.8,
        source="synthetic design temperature",
        warnings=("authored degF",),
    )
    joint = make_two_layer_assessment(design_temperature=temperature)
    assert joint.design_temperature is temperature
    missing = make_two_layer_assessment(design_temperature=None)
    assert missing.design_temperature is None
    with pytest.raises(InvalidAssessmentError) as zero:
        make_two_layer_assessment(design_temperature=_quantity(0.0, "K"))
    assert zero.value.code == "NON_POSITIVE_TEMPERATURE"
    with pytest.raises(InvalidAssessmentError) as dimension:
        make_two_layer_assessment(design_temperature=_quantity(20.0, "mm"))
    assert dimension.value.code == "INVALID_TEMPERATURE_DIMENSION"


def test_snapshot_requires_allowable_and_unique_ids() -> None:
    snapshot = make_synthetic_snapshot()
    assert len(snapshot.allowables) == 1
    with pytest.raises(InvalidAssessmentError) as empty:
        EmbeddedAllowableSnapshot(
            snapshot_id="snap-1",
            library_id="synthetic-controlled-library",
            library_revision="r1",
            allowables=(),
        )
    assert empty.value.code == "EMPTY_ALLOWABLES"
    with pytest.raises(InvalidAssessmentError) as duplicate:
        EmbeddedAllowableSnapshot(
            snapshot_id="snap-1",
            library_id="synthetic-controlled-library",
            library_revision="r1",
            allowables=(
                make_synthetic_allowable("all-1"),
                make_synthetic_allowable("all-1", value=_quantity(200.0, "MPa")),
            ),
        )
    assert duplicate.value.code == "DUPLICATE_ALLOWABLE_ID"
    with pytest.raises(InvalidAssessmentError) as not_tuple:
        EmbeddedAllowableSnapshot(
            snapshot_id="snap-1",
            library_id="synthetic-controlled-library",
            library_revision="r1",
            allowables=[make_synthetic_allowable("all-1")],  # type: ignore[arg-type]
        )
    assert not_tuple.value.code == "INVALID_ALLOWABLES"


def test_project_rejects_duplicate_snapshot_and_cross_snapshot_allowable_ids() -> None:
    document = make_minimal_document()
    with pytest.raises(InvalidAssessmentError) as snapshot_ids:
        replace(
            document,
            embedded_library_snapshots=(
                make_synthetic_snapshot("snap-1"),
                make_synthetic_snapshot("snap-1", allowables=(make_synthetic_allowable("all-2"),)),
            ),
        )
    assert snapshot_ids.value.code == "DUPLICATE_SNAPSHOT_ID"
    with pytest.raises(InvalidAssessmentError) as allowable_ids:
        replace(
            document,
            embedded_library_snapshots=(
                make_synthetic_snapshot("snap-1", allowables=(make_synthetic_allowable("all-1"),)),
                make_synthetic_snapshot("snap-2", allowables=(make_synthetic_allowable("all-1"),)),
            ),
        )
    assert allowable_ids.value.code == "DUPLICATE_ALLOWABLE_ID"
    with pytest.raises(InvalidProjectError) as wrong_type:
        replace(document, assessment_input="not-topology")  # type: ignore[arg-type]
    assert wrong_type.value.code == "INVALID_ASSESSMENT_INPUT_TYPE"
    with pytest.raises(InvalidProjectError) as snapshots_type:
        replace(document, embedded_library_snapshots=[])  # type: ignore[arg-type]
    assert snapshots_type.value.code == "INVALID_EMBEDDED_SNAPSHOTS_TYPE"


def test_assessment_fastener_ids_need_not_match_distribution_ids() -> None:
    document = replace(
        make_minimal_document(),
        assessment_input=make_two_layer_assessment(fasteners=(_fastener("AF-orphan"),)),
        embedded_library_snapshots=(make_synthetic_snapshot(),),
    )
    analysis_ids = {item.fastener_id for item in document.analysis_input.fasteners}
    assessment_ids = {item.fastener_id for item in document.assessment_input.fasteners}
    assert document.assessment_input is not None
    assert analysis_ids == {"F1", "F2", "F3", "F4"}
    assert assessment_ids == {"AF-orphan"}
    assert analysis_ids.isdisjoint(assessment_ids)


def test_thread_minor_area_is_authored_and_must_lie_inside_the_shank() -> None:
    diameter = _quantity(
        4.8,
        "mm",
        provenance=Provenance.USER_PROVIDED,
        confidence=1.0,
        source="synthetic 4.8 mm shank",
    )
    area = _quantity(
        14.2,
        "mm^2",
        provenance=Provenance.LIBRARY,
        confidence=0.75,
        source="synthetic Am",
        warnings=("authored minor area",),
    )
    accepted = _fastener("AF1", diameter=diameter, thread_minor_area=area)
    assert accepted.thread_minor_area is area
    assert accepted.thread_minor_area is not None
    assert accepted.thread_minor_area.unit == "mm^2"
    assert accepted.thread_minor_area.value == 14.2
    assert accepted.thread_minor_area.provenance is Provenance.LIBRARY
    assert accepted.thread_minor_area.confidence == 0.75
    assert accepted.thread_minor_area.source == "synthetic Am"
    assert accepted.thread_minor_area.warnings == ("authored minor area",)

    imperial = _quantity(0.0352, "in**2", source="synthetic imperial Am")
    with pytest.raises(InvalidAssessmentError) as above_shank:
        _fastener("AF1", diameter=diameter, thread_minor_area=imperial)
    assert above_shank.value.code == "THREAD_AREA_NOT_BELOW_SHANK_AREA"
    equal_shank = _quantity(18.09557368467721, "mm^2")
    with pytest.raises(InvalidAssessmentError) as equal_area:
        _fastener("AF1", diameter=diameter, thread_minor_area=equal_shank)
    assert equal_area.value.code == "THREAD_AREA_NOT_BELOW_SHANK_AREA"
    with pytest.raises(InvalidAssessmentError) as zero:
        _fastener("AF1", diameter=diameter, thread_minor_area=_quantity(0.0, "mm^2"))
    assert zero.value.code == "NON_POSITIVE_THREAD_MINOR_AREA"
    with pytest.raises(InvalidAssessmentError) as length:
        _fastener("AF1", diameter=diameter, thread_minor_area=_quantity(5.0, "mm"))
    assert length.value.code == "INVALID_THREAD_AREA_DIMENSION"
    with pytest.raises(InvalidAssessmentError) as bare_float:
        FastenerAssessmentDefinition(
            fastener_id="AF1",
            kind=FastenerKind.BOLT,
            material_family=MaterialFamily.STEEL,
            material_designation="synthetic-fastener-steel",
            product_form="bar",
            condition="synthetic-HT",
            direction="L",
            diameter=diameter,
            shear_planes=(_fastener_plane("P1"),),
            thread_minor_area=14.2,  # type: ignore[arg-type]
        )
    assert bare_float.value.code == "INVALID_THREAD_MINOR_AREA"
    with pytest.raises(InvalidAssessmentError) as rivet_area:
        _fastener(
            "AF1",
            kind=FastenerKind.RIVET,
            family=MaterialFamily.ALUMINIUM_ALLOY,
            diameter=diameter,
            shear_planes=(_fastener_plane("P1", False),),
            thread_minor_area=_quantity(1.0, "mm^2"),
        )
    assert rivet_area.value.code == "THREAD_AREA_ON_RIVET"

    threaded_without_area = _fastener(
        "AF1",
        diameter=diameter,
        shear_planes=(_fastener_plane("P1", True),),
    )
    assert threaded_without_area.thread_minor_area is None
    assert threaded_without_area.shear_planes[0].thread_in_shear_plane is True
    stud = _fastener(
        "AF1",
        kind=FastenerKind.STUD,
        diameter=diameter,
        shear_planes=(_fastener_plane("P1", False),),
        thread_minor_area=area,
    )
    assert stud.thread_minor_area is area
    assert stud.shear_planes[0].thread_in_shear_plane is False
