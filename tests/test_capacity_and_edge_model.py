"""Capacity claims, bearing e/D claims and authored edge distances."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest

from conftest import make_minimal_document, make_r1_a01_document
from jointbution.core import (
    AllowableApplicability,
    AllowableBasis,
    AllowableBasisMode,
    AllowableDefinition,
    AllowableMatchRequest,
    AllowableMatchStatus,
    AllowableProperty,
    AllowableReference,
    AllowableSubjectKind,
    AssessmentCheckSet,
    AssessmentSettings,
    AssessmentSource,
    EmbeddedAllowableSnapshot,
    FastenerAssessmentDefinition,
    FastenerEdgeDistance,
    FastenerKind,
    FastenerShearPlane,
    InvalidAssessmentError,
    JointConfiguration,
    MaterialFamily,
    MemberDefinition,
    MetalJointAssessmentInput,
    Provenance,
    Quantity,
    QuantityRange,
    ShearPlaneDefinition,
    StackLayerDefinition,
    match_allowable,
)
from jointbution.gui.presenter import (
    EditorSession,
    build_assessment_input_from_topology_state,
    reconcile_topology_planes,
    topology_editor_state_from_document,
)
from jointbution.io import (
    InvalidEnvelopeError,
    ProjectDocument,
    UnsupportedSchemaError,
    dumps_allowable_library,
    dumps_nytx,
    load_nytx,
    loads_allowable_library,
    loads_nytx,
)
from jointbution.orchestration import (
    freeze_r0_request,
    freeze_r1_request,
    solve_r0_document,
    solve_r1_document,
)
from test_fastener_shear import _assess, _fastener, _fsu, _load, _two_layer
from test_fastener_shear import _quantity as _shear_quantity
from test_gui_topology_presenter import _complete_three_layer_state

SYNTHETIC = Path(__file__).resolve().parent / "fixtures" / "synthetic"


def _quantity(value: float, unit: str) -> Quantity:
    return Quantity(
        value=value,
        unit=unit,
        provenance=Provenance.USER_PROVIDED,
        confidence=1.0,
        source="synthetic capacity",
    )


def _point(value: float, unit: str) -> QuantityRange:
    return QuantityRange(_quantity(value, unit), _quantity(value, unit))


def _source() -> AssessmentSource:
    return AssessmentSource(
        source_id="synthetic-capacity-source",
        title="Synthetic capacity and edge-distance claims",
        revision="test",
        locator="contract test only; not a public table",
        public_url=None,
        scope="Persistence identity only; not a production allowable.",
        limitations=("No numerical production table is stored.",),
    )


def _capacity_applicability(**overrides: object) -> AllowableApplicability:
    fields: dict[str, object] = {
        "material_family": None,
        "fastener_kind": FastenerKind.RIVET,
        "material_designation": None,
        "product_form": None,
        "condition": None,
        "direction": None,
        "thickness_range": _point(1.0, "mm"),
        "diameter_range": _point(4.0, "mm"),
        "edge_distance_ratio": None,
        "temperature_range": None,
        "statistical_basis": None,
        "joint_configuration": JointConfiguration.SINGLE_SHEAR,
    }
    fields.update(overrides)
    return AllowableApplicability(**fields)  # type: ignore[arg-type]


def _system_capacity(
    allowable_id: str = "capacity-1",
    *,
    value: Quantity | None = None,
    **applicability_overrides: object,
) -> AllowableDefinition:
    return AllowableDefinition(
        allowable_id=allowable_id,
        property=AllowableProperty.SYSTEM_CAPACITY,
        basis=AllowableBasis.SYSTEM,
        value=value if value is not None else _quantity(2500.0, "N"),
        applicability=_capacity_applicability(**applicability_overrides),
        source=_source(),
    )


def _material_applicability(
    *,
    edge_distance_ratio: Quantity | None,
    family: MaterialFamily = MaterialFamily.ALUMINIUM_ALLOY,
    designation: str = "synthetic-alloy-A",
    product_form: str = "sheet",
    condition: str = "synthetic-T",
    direction: str = "L",
    thickness: QuantityRange | None = None,
    temperature: QuantityRange | None = None,
) -> AllowableApplicability:
    return AllowableApplicability(
        material_family=family,
        fastener_kind=None,
        material_designation=designation,
        product_form=product_form,
        condition=condition,
        direction=direction,
        thickness_range=thickness,
        diameter_range=None,
        edge_distance_ratio=edge_distance_ratio,
        temperature_range=temperature,
        statistical_basis=None,
        joint_configuration=None,
    )


def _bolt(
    diameter: Quantity,
    edges: tuple[FastenerEdgeDistance, ...],
) -> FastenerAssessmentDefinition:
    return FastenerAssessmentDefinition(
        fastener_id="B1",
        kind=FastenerKind.BOLT,
        material_family=MaterialFamily.STEEL,
        material_designation="synthetic-fastener-steel",
        product_form="bar",
        condition="synthetic-HT",
        direction="L",
        diameter=diameter,
        shear_planes=(FastenerShearPlane("P1", False),),
        edge_distances=edges,
    )


def _joint(
    fasteners: tuple[FastenerAssessmentDefinition, ...],
    *,
    first_thickness: Quantity | None = None,
) -> MetalJointAssessmentInput:
    return MetalJointAssessmentInput(
        members=(
            MemberDefinition(
                member_id="M1",
                material_family=MaterialFamily.ALUMINIUM_ALLOY,
                material_designation="synthetic-alloy-A",
                product_form="sheet",
                condition="synthetic-T",
                direction="L",
            ),
            MemberDefinition(
                member_id="M2",
                material_family=MaterialFamily.STEEL,
                material_designation="synthetic-alloy-B",
                product_form="sheet",
                condition="synthetic-T",
                direction="L",
            ),
        ),
        stack_layers=(
            StackLayerDefinition(
                "L1",
                "M1",
                first_thickness if first_thickness is not None else _quantity(1.0, "mm"),
            ),
            StackLayerDefinition("L2", "M2", _quantity(2.0, "mm")),
        ),
        shear_planes=(ShearPlaneDefinition("P1", "L1", "L2"),),
        fasteners=fasteners,
        design_temperature=_quantity(296.15, "K"),
    )


def _temperature() -> QuantityRange:
    return QuantityRange(_quantity(219.15, "K"), _quantity(366.15, "K"))


def _settings() -> AssessmentSettings:
    return AssessmentSettings(
        AllowableBasisMode.SINGLE_VALUE,
        None,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
    )


def _content_sha256(library_id: object, library_revision: object, allowables: object) -> str:
    payload = {
        "library_id": library_id,
        "library_revision": library_revision,
        "allowables": allowables,
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _downgrade(document: ProjectDocument, schema_version: int) -> dict[str, object]:
    payload = json.loads(dumps_nytx(document))
    payload["schema_version"] = schema_version
    if schema_version <= 11 and isinstance(payload["assessment_input"], dict):
        del payload["assessment_input"]["preloaded_joint"]
        for fastener in payload["assessment_input"]["fasteners"]:
            del fastener["preload"]
    if schema_version <= 10:
        for case in payload.get("load_cases", []):
            del case["net_section_tensions"]
    if schema_version <= 9:
        for case in payload.get("load_cases", []):
            del case["fastener_tensions"]
            del case["out_of_plane"]
        if isinstance(payload["assessment_input"], dict):
            del payload["assessment_input"]["heel_axes"]
            for fastener in payload["assessment_input"]["fasteners"]:
                for key in (
                    "hole_diameter",
                    "thread_tensile_area",
                    "preload_max",
                    "joint_load_fraction",
                ):
                    del fastener[key]
    if schema_version <= 8:
        payload.pop("load_cases", None)
        payload.pop("load_combinations", None)
    if schema_version <= 7:
        del payload["assessment_settings"]["shear_out_length_rule"]
    if schema_version <= 6:
        del payload["assessment_settings"]["check_set"]
    assessment = payload["assessment_input"]
    if isinstance(assessment, dict):
        if schema_version <= 7:
            del assessment["net_sections"]
        for fastener in assessment["fasteners"]:
            if "edge_distances" in fastener and schema_version <= 7:
                for edge in fastener["edge_distances"]:
                    if isinstance(edge, dict):
                        edge.pop("edge_normal_angle", None)
            if schema_version <= 5:
                del fastener["edge_distances"]
            if schema_version <= 4:
                del fastener["thread_minor_area"]
    for snapshot in payload["embedded_library_snapshots"]:
        for allowable in snapshot["allowables"]:
            if schema_version <= 5:
                del allowable["applicability"]["edge_distance_ratio"]
        snapshot["content_sha256"] = _content_sha256(
            snapshot["library_id"],
            snapshot["library_revision"],
            snapshot["allowables"],
        )
    return payload


def test_edge_distance_ratio_is_optional_only_on_bearing_claims() -> None:
    low = _quantity(1.5, "dimensionless")
    high = _quantity(2.0, "dimensionless")
    fbru_low = AllowableDefinition(
        allowable_id="fbru-1.5",
        property=AllowableProperty.FBRU,
        basis=AllowableBasis.ULTIMATE,
        value=_quantity(400.0, "MPa"),
        applicability=_material_applicability(edge_distance_ratio=low),
        source=_source(),
    )
    fbru_high = AllowableDefinition(
        allowable_id="fbru-2.0",
        property=AllowableProperty.FBRU,
        basis=AllowableBasis.ULTIMATE,
        value=_quantity(58.0, "ksi"),
        applicability=_material_applicability(edge_distance_ratio=high),
        source=_source(),
    )
    assert fbru_low.applicability.edge_distance_ratio is low
    assert fbru_high.applicability.edge_distance_ratio is high
    assert low.unit == "dimensionless"
    assert high.value == 2.0
    omitted = AllowableDefinition(
        allowable_id="fbru-plain",
        property=AllowableProperty.FBRU,
        basis=AllowableBasis.ULTIMATE,
        value=_quantity(400.0, "MPa"),
        applicability=_material_applicability(edge_distance_ratio=None),
        source=_source(),
    )
    assert omitted.applicability.edge_distance_ratio is None

    stated = _quantity(1.5, "dimensionless")
    with pytest.raises(InvalidAssessmentError) as not_bearing:
        AllowableDefinition(
            allowable_id="fsu-ed",
            property=AllowableProperty.FSU,
            basis=AllowableBasis.ULTIMATE,
            value=_quantity(241.0, "MPa"),
            applicability=_material_applicability(
                edge_distance_ratio=stated,
                family=MaterialFamily.STEEL,
                designation="synthetic-fastener-steel",
                product_form="bar",
                condition="synthetic-HT",
            ),
            source=_source(),
        )
    assert not_bearing.value.code == "EDGE_DISTANCE_RATIO_NOT_APPLICABLE"

    with pytest.raises(InvalidAssessmentError) as below_one:
        _material_applicability(edge_distance_ratio=_quantity(0.9, "dimensionless"))
    assert below_one.value.code == "INVALID_EDGE_DISTANCE_RATIO"

    with pytest.raises(InvalidAssessmentError) as length:
        _material_applicability(edge_distance_ratio=_quantity(1.5, "mm"))
    assert length.value.code == "INVALID_EDGE_DISTANCE_RATIO_DIMENSION"


def test_edge_distance_must_clear_the_hole_and_keeps_authored_inches() -> None:
    diameter = _quantity(4.8, "mm")
    accepted = _quantity(2.5, "mm")
    fastener = _bolt(diameter, (FastenerEdgeDistance("L1", accepted),))
    assert fastener.edge_distances[0].edge_distance is accepted
    assert _joint((fastener,)).fasteners[0].edge_distances[0].layer_id == "L1"

    with pytest.raises(InvalidAssessmentError) as equal_radius:
        _bolt(diameter, (FastenerEdgeDistance("L1", _quantity(2.4, "mm")),))
    assert equal_radius.value.code == "EDGE_DISTANCE_NOT_BEYOND_HOLE"

    with pytest.raises(InvalidAssessmentError) as duplicate:
        _bolt(
            diameter,
            (
                FastenerEdgeDistance("L1", _quantity(3.0, "mm")),
                FastenerEdgeDistance("L1", _quantity(4.0, "mm")),
            ),
        )
    assert duplicate.value.code == "DUPLICATE_EDGE_DISTANCE_LAYER"

    unknown = _bolt(diameter, (FastenerEdgeDistance("L9", _quantity(3.0, "mm")),))
    with pytest.raises(InvalidAssessmentError) as missing_layer:
        _joint((unknown,))
    assert missing_layer.value.code == "UNKNOWN_EDGE_DISTANCE_LAYER"

    authored = _quantity(0.25, "in")
    imperial = _bolt(diameter, (FastenerEdgeDistance("L1", authored),))
    assert imperial.edge_distances[0].edge_distance is authored
    assert authored.unit == "in"
    assert authored.value == 0.25


def test_matcher_keeps_both_bearing_ratios() -> None:
    rivet = FastenerAssessmentDefinition(
        fastener_id="B1",
        kind=FastenerKind.RIVET,
        material_family=MaterialFamily.STEEL,
        material_designation="synthetic-fastener-steel",
        product_form="bar",
        condition="synthetic-HT",
        direction="L",
        diameter=_quantity(4.0, "mm"),
        shear_planes=(FastenerShearPlane("P1", False),),
    )
    assessment = _joint((rivet,), first_thickness=_quantity(1.0, "mm"))
    ratios = (1.5, 2.0)
    bearing_claims = tuple(
        AllowableDefinition(
            allowable_id=f"fbru-{ratio:.1f}",
            property=AllowableProperty.FBRU,
            basis=AllowableBasis.ULTIMATE,
            value=_quantity(400.0, "MPa"),
            applicability=_material_applicability(
                edge_distance_ratio=_quantity(ratio, "dimensionless"),
                thickness=QuantityRange(_quantity(0.5, "mm"), _quantity(3.0, "mm")),
                temperature=_temperature(),
            ),
            source=_source(),
        )
        for ratio in ratios
    )
    bearing_match = match_allowable(
        AllowableMatchRequest(
            AllowableSubjectKind.MEMBER_LAYER,
            "L1",
            AllowableProperty.FBRU,
        ),
        assessment,
        _settings(),
        (
            EmbeddedAllowableSnapshot(
                snapshot_id="snap-1",
                library_id="synthetic-controlled-library",
                library_revision="r1",
                allowables=bearing_claims,
            ),
        ),
    )
    assert bearing_match.status is AllowableMatchStatus.AMBIGUOUS
    assert bearing_match.matched == (
        AllowableReference("snap-1", "fbru-1.5"),
        AllowableReference("snap-1", "fbru-2.0"),
    )
    assert bearing_match.rejections == ()

    with pytest.raises(InvalidAssessmentError) as member_capacity:
        match_allowable(
            AllowableMatchRequest(
                AllowableSubjectKind.MEMBER_LAYER,
                "L1",
                AllowableProperty.SYSTEM_CAPACITY,
            ),
            assessment,
            _settings(),
            (
                EmbeddedAllowableSnapshot(
                    snapshot_id="snap-1",
                    library_id="synthetic-controlled-library",
                    library_revision="r1",
                    allowables=(_system_capacity(),),
                ),
            ),
        )
    assert member_capacity.value.code == "UNSUPPORTED_SUBJECT_PROPERTY"


def _authored_schema6_document() -> tuple[ProjectDocument, Quantity, Quantity]:
    edge_mm = _quantity(2.5, "mm")
    edge_in = _quantity(0.25, "in")
    lower = _quantity(0.04, "in")
    upper = _quantity(0.04, "in")
    ratio = _quantity(2.0, "dimensionless")
    fastener = _bolt(
        _quantity(4.8, "mm"),
        (FastenerEdgeDistance("L1", edge_mm), FastenerEdgeDistance("L2", edge_in)),
    )
    capacity = _system_capacity(
        "capacity-in",
        value=_quantity(500.0, "lbf"),
        thickness_range=QuantityRange(lower, upper),
        diameter_range=_point(4.8, "mm"),
        temperature_range=_temperature(),
    )
    bearing = AllowableDefinition(
        allowable_id="fbru-ed",
        property=AllowableProperty.FBRU,
        basis=AllowableBasis.ULTIMATE,
        value=_quantity(58.0, "ksi"),
        applicability=_material_applicability(
            edge_distance_ratio=ratio,
            thickness=QuantityRange(_quantity(0.5, "mm"), _quantity(3.0, "mm")),
            temperature=_temperature(),
        ),
        source=_source(),
    )
    document = replace(
        make_minimal_document(),
        assessment_input=_joint((fastener,)),
        embedded_library_snapshots=(
            EmbeddedAllowableSnapshot(
                snapshot_id="snap-1",
                library_id="synthetic-controlled-library",
                library_revision="r1",
                allowables=(capacity, bearing),
            ),
        ),
    )
    return document, edge_in, ratio


def test_schema6_round_trip_keeps_si_and_imperial_fields() -> None:
    document, edge_in, ratio = _authored_schema6_document()
    serialized = dumps_nytx(document)
    restored = loads_nytx(serialized)
    assert restored == document
    assert dumps_nytx(restored) == serialized
    assert restored.assessment_input is not None
    edges = restored.assessment_input.fasteners[0].edge_distances
    assert edges[0].edge_distance.unit == "mm"
    assert edges[0].edge_distance.value == 2.5
    assert edges[1].edge_distance.unit == "in"
    assert edges[1].edge_distance.value == edge_in.value
    assert edges[1].edge_distance.source == "synthetic capacity"
    claims = restored.embedded_library_snapshots[0].allowables
    stored_thickness = claims[0].applicability.thickness_range
    assert stored_thickness is not None
    assert stored_thickness.minimum.unit == "in"
    assert stored_thickness.minimum.value == 0.04
    assert claims[0].value.unit == "lbf"
    stored_ratio = claims[1].applicability.edge_distance_ratio
    assert stored_ratio is not None
    assert stored_ratio.unit == "dimensionless"
    assert stored_ratio.value == ratio.value
    payload = json.loads(serialized)
    assert payload["schema_version"] == 12
    applicability = payload["embedded_library_snapshots"][0]["allowables"][1]["applicability"]
    applicability_keys = list(applicability)
    assert applicability_keys.index("edge_distance_ratio") == (
        applicability_keys.index("diameter_range") + 1
    )
    fastener = payload["assessment_input"]["fasteners"][0]
    fastener_keys = list(fastener)
    assert fastener_keys.index("edge_distances") == fastener_keys.index("thread_minor_area") + 1
    assert fastener["edge_distances"][1]["edge_distance"]["unit"] == "in"


def test_schemas_3_to_5_load_verify_their_own_hash_and_reject_new_keys() -> None:
    for name in (
        "schema3_valid.nytx",
        "schema3_snapshot_valid.nytx",
        "schema4_valid.nytx",
        "schema5_valid.nytx",
    ):
        loaded = load_nytx(SYNTHETIC / name)
        if loaded.assessment_input is not None:
            for fastener in loaded.assessment_input.fasteners:
                assert fastener.edge_distances == ()
        for snapshot in loaded.embedded_library_snapshots:
            for allowable in snapshot.allowables:
                assert allowable.applicability.edge_distance_ratio is None

    assert dumps_nytx(load_nytx(SYNTHETIC / "schema5_valid.nytx")) == (
        SYNTHETIC / "minimal_valid.nytx"
    ).read_text(encoding="utf-8")

    document, _edge_in, _ratio = _authored_schema6_document()
    for schema_version in (4, 5):
        historical = _downgrade(document, schema_version)
        migrated = loads_nytx(json.dumps(historical))
        assert migrated.assessment_input is not None
        assert migrated.assessment_input.fasteners[0].edge_distances == ()
        assert migrated.assessment_input.fasteners[0].thread_minor_area is None
        for allowable in migrated.embedded_library_snapshots[0].allowables:
            assert allowable.applicability.edge_distance_ratio is None

        extra_ratio = json.loads(json.dumps(historical))
        extra_ratio["embedded_library_snapshots"][0]["allowables"][1]["applicability"][
            "edge_distance_ratio"
        ] = None
        with pytest.raises(InvalidEnvelopeError) as ratio_key:
            loads_nytx(json.dumps(extra_ratio))
        assert ratio_key.value.code == "UNKNOWN_FIELD"

        extra_edges = json.loads(json.dumps(historical))
        extra_edges["assessment_input"]["fasteners"][0]["edge_distances"] = []
        with pytest.raises(InvalidEnvelopeError) as edge_key:
            loads_nytx(json.dumps(extra_edges))
        assert edge_key.value.code == "UNKNOWN_FIELD"

    schema5 = _downgrade(document, 5)
    tampered = json.loads(json.dumps(schema5))
    tampered["embedded_library_snapshots"][0]["allowables"][0]["value"]["value"] = 501.0
    with pytest.raises(InvalidEnvelopeError) as mismatch:
        loads_nytx(json.dumps(tampered))
    assert mismatch.value.code == "EMBEDDED_SNAPSHOT_HASH_MISMATCH"

    schema3 = json.loads((SYNTHETIC / "schema3_snapshot_valid.nytx").read_text(encoding="utf-8"))
    schema3["embedded_library_snapshots"][0]["allowables"][0]["applicability"][
        "edge_distance_ratio"
    ] = None
    with pytest.raises(InvalidEnvelopeError) as schema3_ratio:
        loads_nytx(json.dumps(schema3))
    assert schema3_ratio.value.code == "UNKNOWN_FIELD"
    schema3_edges = json.loads(
        (SYNTHETIC / "schema3_snapshot_valid.nytx").read_text(encoding="utf-8")
    )
    schema3_edges["assessment_input"]["fasteners"][0]["edge_distances"] = []
    with pytest.raises(InvalidEnvelopeError) as schema3_edges_error:
        loads_nytx(json.dumps(schema3_edges))
    assert schema3_edges_error.value.code == "UNKNOWN_FIELD"

    future = json.loads((SYNTHETIC / "future_schema.nytx").read_text(encoding="utf-8"))
    assert future["schema_version"] == 13
    future["unexpected"] = True
    with pytest.raises(UnsupportedSchemaError) as future_error:
        loads_nytx(json.dumps(future))
    assert future_error.value.code == "UNSUPPORTED_SCHEMA_VERSION"


def test_library_v1_migrates_to_v2_and_rejects_edge_distance_ratio() -> None:
    ratio = _quantity(1.5, "dimensionless")
    bearing = AllowableDefinition(
        allowable_id="fbru-ed",
        property=AllowableProperty.FBRU,
        basis=AllowableBasis.ULTIMATE,
        value=_quantity(400.0, "MPa"),
        applicability=_material_applicability(edge_distance_ratio=ratio),
        source=_source(),
    )
    capacity = _system_capacity()
    current = dumps_allowable_library(
        "synthetic-controlled-library",
        "r1",
        (capacity, bearing),
    )
    assert json.loads(current)["schema_version"] == 2
    loaded_current = loads_allowable_library(current, snapshot_id="snap-1")
    assert loaded_current.allowables == (capacity, bearing)
    assert dumps_allowable_library(
        "synthetic-controlled-library",
        "r1",
        loaded_current.allowables,
    ) == current

    plain = AllowableDefinition(
        allowable_id="fbru-plain",
        property=AllowableProperty.FBRU,
        basis=AllowableBasis.ULTIMATE,
        value=_quantity(400.0, "MPa"),
        applicability=_material_applicability(edge_distance_ratio=None),
        source=_source(),
    )
    version_two = dumps_allowable_library("synthetic-controlled-library", "r1", (plain,))
    version_one = json.loads(version_two)
    version_one["schema_version"] = 1
    for allowable in version_one["allowables"]:
        del allowable["applicability"]["edge_distance_ratio"]
    version_one["content_sha256"] = _content_sha256(
        version_one["library_id"],
        version_one["library_revision"],
        version_one["allowables"],
    )
    migrated = loads_allowable_library(json.dumps(version_one), snapshot_id="snap-1")
    assert migrated.allowables == (plain,)
    assert migrated.allowables[0].applicability.edge_distance_ratio is None
    assert dumps_allowable_library(
        "synthetic-controlled-library",
        "r1",
        migrated.allowables,
    ) == version_two

    poisoned = json.loads(version_two)
    poisoned["schema_version"] = 1
    with pytest.raises(InvalidEnvelopeError) as rejected:
        loads_allowable_library(json.dumps(poisoned), snapshot_id="snap-1")
    assert rejected.value.code == "UNKNOWN_FIELD"


def test_topology_edit_keeps_surviving_edge_distances_and_equal_apply_is_noop() -> None:
    session = EditorSession()
    session.replace_assessment_topology(_complete_three_layer_state(session))
    assessment = session.document.assessment_input
    assert assessment is not None
    edge_l1 = FastenerEdgeDistance("L001", _quantity(4.0, "mm"))
    edge_l2 = FastenerEdgeDistance("L002", _quantity(0.25, "in"))
    edge_l3 = FastenerEdgeDistance("L003", _quantity(5.0, "mm"))
    session._document = replace(
        session.document,
        assessment_input=replace(
            assessment,
            fasteners=tuple(
                replace(item, edge_distances=(edge_l1, edge_l2, edge_l3))
                for item in assessment.fasteners
            ),
        ),
    )
    revision = session.document.input_revision
    current = session.document
    session.replace_assessment_topology(topology_editor_state_from_document(current))
    assert session.document is current
    assert session.document.input_revision == revision
    preserved = session.document.assessment_input
    assert preserved is not None
    assert preserved.fasteners[0].edge_distances[1].edge_distance is edge_l2.edge_distance

    state = topology_editor_state_from_document(session.document)
    reduced = reconcile_topology_planes(
        replace(
            state,
            stack_layers=tuple(layer for layer in state.stack_layers if layer.layer_id != "L003"),
        )
    )
    session.replace_assessment_topology(reduced)
    assert session.document.input_revision == revision + 1
    updated = session.document.assessment_input
    assert updated is not None
    assert [layer.layer_id for layer in updated.stack_layers] == ["L001", "L002"]
    for fastener in updated.fasteners:
        assert [item.layer_id for item in fastener.edge_distances] == ["L001", "L002"]
        assert fastener.edge_distances[0] is edge_l1
        assert fastener.edge_distances[1] is edge_l2
        assert fastener.edge_distances[1].edge_distance.unit == "in"
        assert fastener.edge_distances[1].edge_distance.value == 0.25
    rebuilt = build_assessment_input_from_topology_state(
        topology_editor_state_from_document(session.document),
        session.document.assessment_input,
    )
    assert rebuilt == session.document.assessment_input


def test_r0_r1_hash_and_fastener_shear_ignore_the_new_fields() -> None:
    plain_fastener = _fastener("B1")
    edged_fastener = replace(
        plain_fastener,
        edge_distances=(FastenerEdgeDistance("L1", _shear_quantity(2.5, "mm")),),
    )
    plain = _two_layer((plain_fastener,))
    edged = _two_layer((edged_fastener,))
    fsu = _fsu("fsu-si", _shear_quantity(345.0, "MPa"))
    load = _load("B1", 1000.0)
    ratio = _quantity(1.5, "dimensionless")
    bearing = AllowableDefinition(
        allowable_id="fbru-ed",
        property=AllowableProperty.FBRU,
        basis=AllowableBasis.ULTIMATE,
        value=_quantity(400.0, "MPa"),
        applicability=_material_applicability(edge_distance_ratio=ratio),
        source=_source(),
    )
    with_capacity = (fsu, _system_capacity(), bearing)
    assert _assess(plain, (fsu,), (load,)) == _assess(edged, with_capacity, (load,))

    snapshot = EmbeddedAllowableSnapshot(
        snapshot_id="snap-capacity",
        library_id="synthetic-controlled-library",
        library_revision="r1",
        allowables=(_system_capacity(), bearing),
    )
    cases = (
        (make_minimal_document(), freeze_r0_request, solve_r0_document),
        (make_r1_a01_document(), freeze_r1_request, solve_r1_document),
    )
    for base, freeze, solve in cases:
        without = replace(base, assessment_input=plain)
        with_fields = replace(
            base,
            assessment_input=edged,
            embedded_library_snapshots=(snapshot,),
        )
        assert freeze(without).input_hash == freeze(with_fields).input_hash
        left = solve(without)
        right = solve(with_fields)
        assert left.input_hash == right.input_hash
        assert left.result == right.result
