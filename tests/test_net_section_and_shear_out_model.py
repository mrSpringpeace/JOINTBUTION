"""Shear-out length rule, edge-normal angle and net-section inputs. Schema 8.

These tests store inputs only. They do not compute a_l, project a force,
search a net-section path, look up K_R or issue a verdict.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

import jointbution.core
import jointbution.core.assessment as assessment
from conftest import make_minimal_document, make_r1_a01_document
from jointbution.core import (
    AllowableBasisMode,
    AssessmentCheckSet,
    AssessmentSettings,
    FastenerEdgeDistance,
    InvalidAssessmentError,
    NetSectionDefinition,
    NetSectionGeometry,
    NetSectionReductionSource,
    NetSectionTensionSource,
    Quantity,
    ShearOutLengthRule,
    StatisticalBasis,
)
from jointbution.gui.presenter import (
    EditorSession,
    GuiError,
    TopologyEdgeRow,
    build_assessment_input_from_topology_state,
    reconcile_topology_planes,
    topology_editor_state_from_document,
)
from jointbution.io import (
    InvalidEnvelopeError,
    ProjectDocument,
    UnsupportedSchemaError,
    dumps_nytx,
    load_nytx,
    loads_nytx,
)
from jointbution.orchestration import (
    freeze_r0_request,
    freeze_r1_request,
    solve_r0_document,
    solve_r1_document,
)
from test_assessment_topology import (
    _fastener,
    _quantity,
    make_three_layer_assessment,
    make_two_layer_assessment,
)
from test_fastener_shear import _assess, _fsu, _load
from test_fastener_shear import _quantity as _shear_quantity
from test_gui_topology_presenter import _complete_three_layer_state, _complete_two_layer_state

SYNTHETIC = Path(__file__).resolve().parent / "fixtures" / "synthetic"


def _angle(value: float, unit: str) -> Quantity:
    return _quantity(value, unit)


def _straight(
    layer_id: str = "L1",
    *,
    gross_width: Quantity | None = None,
    holes_in_row: int | None = 2,
    tension_source: NetSectionTensionSource = NetSectionTensionSource.FASTENER_LOAD_SUM,
    reduction_source: NetSectionReductionSource = NetSectionReductionSource.ECSS_CURVE_1,
    tension_load: Quantity | None = None,
    reduction_factor: float | None = None,
    net_area: Quantity | None = None,
    tension_direction_angle: Quantity | None = None,
) -> NetSectionDefinition:
    return NetSectionDefinition(
        layer_id=layer_id,
        geometry=NetSectionGeometry.STRAIGHT_ROW,
        tension_source=tension_source,
        reduction_source=reduction_source,
        gross_width=_quantity(20.0, "mm") if gross_width is None else gross_width,
        holes_in_row=holes_in_row,
        net_area=net_area,
        tension_direction_angle=tension_direction_angle,
        tension_load=tension_load,
        reduction_factor=reduction_factor,
    )


def _staggered(
    layer_id: str = "L1",
    *,
    gross_width: Quantity | None = None,
    tension_direction_angle: Quantity | None = None,
    holes_in_row: int | None = None,
    net_area: Quantity | None = None,
) -> NetSectionDefinition:
    return NetSectionDefinition(
        layer_id=layer_id,
        geometry=NetSectionGeometry.STAGGERED_PATHS,
        tension_source=NetSectionTensionSource.FASTENER_LOAD_SUM,
        reduction_source=NetSectionReductionSource.ECSS_CURVE_2,
        gross_width=_quantity(20.0, "mm") if gross_width is None else gross_width,
        holes_in_row=holes_in_row,
        net_area=net_area,
        tension_direction_angle=(
            _quantity(0.0, "deg") if tension_direction_angle is None else tension_direction_angle
        ),
    )


def _authored(
    layer_id: str = "L1",
    *,
    net_area: Quantity | None = None,
    gross_width: Quantity | None = None,
    tension_load: Quantity | None = None,
    reduction_factor: float | None = 1.0,
    holes_in_row: int | None = None,
    tension_direction_angle: Quantity | None = None,
) -> NetSectionDefinition:
    return NetSectionDefinition(
        layer_id=layer_id,
        geometry=NetSectionGeometry.AUTHORED_NET_AREA,
        tension_source=NetSectionTensionSource.AUTHORED,
        reduction_source=NetSectionReductionSource.AUTHORED,
        gross_width=gross_width,
        holes_in_row=holes_in_row,
        net_area=_quantity(30.0, "mm**2") if net_area is None else net_area,
        tension_direction_angle=tension_direction_angle,
        tension_load=_quantity(0.0, "N") if tension_load is None else tension_load,
        reduction_factor=reduction_factor,
    )


def test_new_enums_and_net_section_record_are_exported() -> None:
    for name in (
        "ShearOutLengthRule",
        "NetSectionGeometry",
        "NetSectionTensionSource",
        "NetSectionReductionSource",
        "NetSectionDefinition",
    ):
        assert hasattr(jointbution.core, name)
        assert hasattr(assessment, name)
    assert {member.value for member in ShearOutLengthRule} == {
        "edge_minus_radius",
        "forty_degree",
    }
    assert {member.value for member in NetSectionGeometry} == {
        "straight_row",
        "staggered_paths",
        "authored_net_area",
    }
    assert NetSectionReductionSource.ECSS_CURVE_1.value == "ecss_fig_9_16_curve_1"
    assert NetSectionReductionSource.ECSS_CURVE_2.value == "ecss_fig_9_16_curve_2"
    assert NetSectionReductionSource.ECSS_CURVE_3.value == "ecss_fig_9_16_curve_3"
    assert NetSectionReductionSource.ECSS_CURVE_4.value == "ecss_fig_9_16_curve_4"


def test_shear_out_length_rule_default_forty_degree_and_three_arg_construction() -> None:
    defaulted = AssessmentSettings(
        AllowableBasisMode.SINGLE_VALUE,
        None,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
    )
    assert defaulted.shear_out_length_rule is ShearOutLengthRule.EDGE_MINUS_RADIUS
    forty = AssessmentSettings(
        AllowableBasisMode.SINGLE_VALUE,
        None,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
        ShearOutLengthRule.FORTY_DEGREE,
    )
    assert forty.shear_out_length_rule is ShearOutLengthRule.FORTY_DEGREE
    with pytest.raises(InvalidAssessmentError) as as_string:
        AssessmentSettings(
            AllowableBasisMode.SINGLE_VALUE,
            None,
            AssessmentCheckSet.PUBLIC_NASA_MIL,
            "edge_minus_radius",  # type: ignore[arg-type]
        )
    assert as_string.value.code == "INVALID_SHEAR_OUT_LENGTH_RULE"
    three = AssessmentSettings(
        AllowableBasisMode.SINGLE_VALUE,
        None,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
    )
    assert three.check_set is AssessmentCheckSet.PUBLIC_NASA_MIL
    assert three.shear_out_length_rule is ShearOutLengthRule.EDGE_MINUS_RADIUS


def test_edge_normal_angle_keeps_authored_unit_and_rejects_bad_values() -> None:
    degrees = _angle(90.0, "deg")
    radians = _angle(1.5708, "rad")
    stored_deg = FastenerEdgeDistance("L1", _quantity(8.4, "mm"), degrees)
    stored_rad = FastenerEdgeDistance("L1", _quantity(8.4, "mm"), radians)
    assert stored_deg.edge_normal_angle is degrees
    assert stored_deg.edge_normal_angle.unit == "deg"
    assert stored_rad.edge_normal_angle is radians
    assert stored_rad.edge_normal_angle.unit == "rad"
    omitted = FastenerEdgeDistance("L1", _quantity(8.4, "mm"))
    assert omitted.edge_normal_angle is None
    with pytest.raises(InvalidAssessmentError) as dimension:
        FastenerEdgeDistance("L1", _quantity(8.4, "mm"), _quantity(5.0, "mm"))
    assert dimension.value.code == "INVALID_EDGE_NORMAL_ANGLE_DIMENSION"
    with pytest.raises(InvalidAssessmentError) as invalid:
        FastenerEdgeDistance("L1", _quantity(8.4, "mm"), float("nan"))  # type: ignore[arg-type]
    assert invalid.value.code == "INVALID_EDGE_NORMAL_ANGLE"


def test_straight_row_minimal_record_and_presence_rules() -> None:
    record = _straight()
    assert record.geometry is NetSectionGeometry.STRAIGHT_ROW
    assert record.holes_in_row == 2
    assert record.net_area is None
    with pytest.raises(InvalidAssessmentError) as missing_width:
        NetSectionDefinition(
            layer_id="L1",
            geometry=NetSectionGeometry.STRAIGHT_ROW,
            tension_source=NetSectionTensionSource.FASTENER_LOAD_SUM,
            reduction_source=NetSectionReductionSource.ECSS_CURVE_1,
            holes_in_row=2,
        )
    assert missing_width.value.code == "MISSING_NET_SECTION_GROSS_WIDTH"
    with pytest.raises(InvalidAssessmentError) as missing_holes:
        NetSectionDefinition(
            layer_id="L1",
            geometry=NetSectionGeometry.STRAIGHT_ROW,
            tension_source=NetSectionTensionSource.FASTENER_LOAD_SUM,
            reduction_source=NetSectionReductionSource.ECSS_CURVE_1,
            gross_width=_quantity(20.0, "mm"),
        )
    assert missing_holes.value.code == "MISSING_NET_SECTION_HOLES_IN_ROW"
    with pytest.raises(InvalidAssessmentError) as extra_area:
        _straight(net_area=_quantity(10.0, "mm**2"))
    assert extra_area.value.code == "NET_SECTION_FIELD_NOT_APPLICABLE"
    with pytest.raises(InvalidAssessmentError) as extra_angle:
        _straight(tension_direction_angle=_quantity(0.0, "deg"))
    assert extra_angle.value.code == "NET_SECTION_FIELD_NOT_APPLICABLE"


def test_staggered_paths_minimal_record_and_presence_rules() -> None:
    record = _staggered()
    assert record.geometry is NetSectionGeometry.STAGGERED_PATHS
    assert record.holes_in_row is None
    with pytest.raises(InvalidAssessmentError) as missing_width:
        NetSectionDefinition(
            layer_id="L1",
            geometry=NetSectionGeometry.STAGGERED_PATHS,
            tension_source=NetSectionTensionSource.FASTENER_LOAD_SUM,
            reduction_source=NetSectionReductionSource.ECSS_CURVE_2,
            tension_direction_angle=_quantity(0.0, "deg"),
        )
    assert missing_width.value.code == "MISSING_NET_SECTION_GROSS_WIDTH"
    with pytest.raises(InvalidAssessmentError) as missing_angle:
        NetSectionDefinition(
            layer_id="L1",
            geometry=NetSectionGeometry.STAGGERED_PATHS,
            tension_source=NetSectionTensionSource.FASTENER_LOAD_SUM,
            reduction_source=NetSectionReductionSource.ECSS_CURVE_2,
            gross_width=_quantity(20.0, "mm"),
        )
    assert missing_angle.value.code == "MISSING_NET_SECTION_TENSION_DIRECTION_ANGLE"
    with pytest.raises(InvalidAssessmentError) as extra_holes:
        _staggered(holes_in_row=2)
    assert extra_holes.value.code == "NET_SECTION_FIELD_NOT_APPLICABLE"
    with pytest.raises(InvalidAssessmentError) as extra_area:
        _staggered(net_area=_quantity(10.0, "mm**2"))
    assert extra_area.value.code == "NET_SECTION_FIELD_NOT_APPLICABLE"


def test_authored_net_area_minimal_record_and_presence_rules() -> None:
    record = _authored()
    assert record.geometry is NetSectionGeometry.AUTHORED_NET_AREA
    assert record.gross_width is None
    assert record.net_area is not None
    with pytest.raises(InvalidAssessmentError) as missing_area:
        NetSectionDefinition(
            layer_id="L1",
            geometry=NetSectionGeometry.AUTHORED_NET_AREA,
            tension_source=NetSectionTensionSource.AUTHORED,
            reduction_source=NetSectionReductionSource.AUTHORED,
            tension_load=_quantity(0.0, "N"),
            reduction_factor=1.0,
        )
    assert missing_area.value.code == "MISSING_NET_SECTION_NET_AREA"
    with pytest.raises(InvalidAssessmentError) as extra_holes:
        _authored(holes_in_row=1)
    assert extra_holes.value.code == "NET_SECTION_FIELD_NOT_APPLICABLE"
    with pytest.raises(InvalidAssessmentError) as extra_angle:
        _authored(tension_direction_angle=_quantity(10.0, "deg"))
    assert extra_angle.value.code == "NET_SECTION_FIELD_NOT_APPLICABLE"
    optional_width = _authored(gross_width=_quantity(20.0, "mm"))
    assert optional_width.gross_width is not None
    assert optional_width.gross_width.unit == "mm"


def test_tension_and_reduction_presence_rules() -> None:
    # The load cases may state it, so its absence is a gap of the check only.
    assert _straight(tension_source=NetSectionTensionSource.AUTHORED).tension_load is None
    with pytest.raises(InvalidAssessmentError) as extra_load:
        _straight(tension_load=_quantity(10.0, "N"))
    assert extra_load.value.code == "NET_SECTION_FIELD_NOT_APPLICABLE"
    with pytest.raises(InvalidAssessmentError) as missing_factor:
        _straight(reduction_source=NetSectionReductionSource.AUTHORED)
    assert missing_factor.value.code == "MISSING_NET_SECTION_REDUCTION_FACTOR"
    with pytest.raises(InvalidAssessmentError) as extra_factor:
        _straight(reduction_factor=1.0)
    assert extra_factor.value.code == "NET_SECTION_FIELD_NOT_APPLICABLE"


def test_holes_reduction_tension_and_imperial_width_value_rules() -> None:
    with pytest.raises(InvalidAssessmentError) as as_bool:
        _straight(holes_in_row=True)  # type: ignore[arg-type]
    assert as_bool.value.code == "INVALID_HOLES_IN_ROW"
    with pytest.raises(InvalidAssessmentError) as zero:
        _straight(holes_in_row=0)
    assert zero.value.code == "INVALID_HOLES_IN_ROW"
    accepted = _authored(reduction_factor=1.0)
    assert accepted.reduction_factor == 1.0
    with pytest.raises(InvalidAssessmentError) as zero_kr:
        _authored(reduction_factor=0.0)
    assert zero_kr.value.code == "INVALID_REDUCTION_FACTOR"
    with pytest.raises(InvalidAssessmentError) as above:
        _authored(reduction_factor=1.01)
    assert above.value.code == "INVALID_REDUCTION_FACTOR"
    with pytest.raises(InvalidAssessmentError) as as_int:
        _authored(reduction_factor=1)  # type: ignore[arg-type]
    assert as_int.value.code == "INVALID_REDUCTION_FACTOR"
    zero_tension = _authored(tension_load=_quantity(0.0, "N"))
    assert zero_tension.tension_load is not None
    assert zero_tension.tension_load.value == 0.0
    with pytest.raises(InvalidAssessmentError) as negative:
        _authored(tension_load=_quantity(-1.0, "N"))
    assert negative.value.code == "INVALID_NET_SECTION_TENSION"
    width = _quantity(2.0, "in")
    imperial = _straight(gross_width=width, holes_in_row=1)
    assert imperial.gross_width is width
    assert imperial.gross_width.unit == "in"
    assert imperial.gross_width.value == 2.0


def test_input_rejects_unknown_and_duplicate_net_section_layers() -> None:
    base = make_two_layer_assessment()
    with pytest.raises(InvalidAssessmentError) as unknown:
        replace(base, net_sections=(_straight("L9"),))
    assert unknown.value.code == "UNKNOWN_NET_SECTION_LAYER"
    with pytest.raises(InvalidAssessmentError) as duplicate:
        replace(base, net_sections=(_straight("L1"), _straight("L1")))
    assert duplicate.value.code == "DUPLICATE_NET_SECTION_LAYER"
    allowed_gap = replace(base, net_sections=(_straight("L1"),))
    assert [item.layer_id for item in allowed_gap.net_sections] == ["L1"]


def test_authored_net_area_must_lie_below_gross_width_times_thickness() -> None:
    base = make_two_layer_assessment()
    too_large = _authored(
        "L1",
        gross_width=_quantity(20.0, "mm"),
        net_area=_quantity(40.0, "mm**2"),
    )
    with pytest.raises(InvalidAssessmentError) as equal:
        replace(base, net_sections=(too_large,))
    assert equal.value.code == "NET_AREA_NOT_BELOW_GROSS"
    just_below = _authored(
        "L1",
        gross_width=_quantity(20.0, "mm"),
        net_area=_quantity(39.9, "mm**2"),
    )
    accepted = replace(base, net_sections=(just_below,))
    assert accepted.net_sections[0].net_area is not None
    assert accepted.net_sections[0].net_area.value == 39.9


def test_straight_row_holes_must_fit_inside_gross_width() -> None:
    fastener = _fastener("AF1", diameter=_quantity(4.8, "mm"))
    base = make_two_layer_assessment(fasteners=(fastener,))
    tight = _straight("L1", gross_width=_quantity(9.6, "mm"), holes_in_row=2)
    with pytest.raises(InvalidAssessmentError) as equal:
        replace(base, net_sections=(tight,))
    assert equal.value.code == "NET_SECTION_HOLES_EXCEED_WIDTH"
    wider = _straight("L1", gross_width=_quantity(9.7, "mm"), holes_in_row=2)
    accepted = replace(base, net_sections=(wider,))
    assert accepted.net_sections[0].gross_width is not None
    assert accepted.net_sections[0].gross_width.value == 9.7


def _schema8_document() -> ProjectDocument:
    degrees = _angle(90.0, "deg")
    radians = _angle(1.5708, "rad")
    width_in = _quantity(2.0, "in")
    area_in2 = _quantity(0.04, "in**2")
    load_lbf = _quantity(100.0, "lbf")
    assessment_input = make_three_layer_assessment()
    fastener = replace(
        assessment_input.fasteners[0],
        edge_distances=(
            FastenerEdgeDistance("L1", _quantity(8.4, "mm"), degrees),
            FastenerEdgeDistance("L2", _quantity(0.35, "in"), radians),
        ),
    )
    net_sections = (
        _straight("L1", gross_width=_quantity(20.0, "mm"), holes_in_row=1),
        _staggered("L2", gross_width=width_in, tension_direction_angle=_angle(45.0, "deg")),
        _authored(
            "L3",
            gross_width=_quantity(25.0, "mm"),
            net_area=area_in2,
            tension_load=load_lbf,
            reduction_factor=0.75,
        ),
    )
    filled = replace(
        assessment_input,
        fasteners=(fastener,),
        net_sections=net_sections,
    )
    return replace(
        make_minimal_document(),
        assessment_settings=AssessmentSettings(
            AllowableBasisMode.SINGLE_VALUE,
            None,
            AssessmentCheckSet.PUBLIC_NASA_MIL,
            ShearOutLengthRule.FORTY_DEGREE,
        ),
        assessment_input=filled,
    )


def test_schema8_round_trip_is_byte_stable_with_si_and_imperial_fields() -> None:
    document = _schema8_document()
    serialized = dumps_nytx(document)
    restored = loads_nytx(serialized)
    assert restored == document
    assert dumps_nytx(restored) == serialized
    payload = json.loads(serialized)
    assert payload["schema_version"] == 12
    assert list(payload["assessment_settings"]) == [
        "allowable_basis_mode",
        "required_statistical_basis",
        "check_set",
        "shear_out_length_rule",
    ]
    assert payload["assessment_settings"]["shear_out_length_rule"] == "forty_degree"
    assessment_keys = list(payload["assessment_input"])
    assert assessment_keys[-3:] == ["net_sections", "heel_axes", "preloaded_joint"]
    assert assessment_keys[-4] == "design_temperature"
    edge = payload["assessment_input"]["fasteners"][0]["edge_distances"][0]
    assert list(edge) == ["layer_id", "edge_distance", "edge_normal_angle"]
    assert edge["edge_normal_angle"]["unit"] == "deg"
    second_edge = payload["assessment_input"]["fasteners"][0]["edge_distances"][1]
    assert second_edge["edge_normal_angle"]["unit"] == "rad"
    assert second_edge["edge_distance"]["unit"] == "in"
    sections = payload["assessment_input"]["net_sections"]
    assert [item["geometry"] for item in sections] == [
        "straight_row",
        "staggered_paths",
        "authored_net_area",
    ]
    assert list(sections[0]) == [
        "layer_id",
        "geometry",
        "tension_source",
        "reduction_source",
        "gross_width",
        "holes_in_row",
        "net_area",
        "tension_direction_angle",
        "tension_load",
        "reduction_factor",
    ]
    assert sections[1]["gross_width"]["unit"] == "in"
    assert sections[2]["net_area"]["unit"] == "in**2"
    assert sections[2]["tension_load"]["unit"] == "lbf"
    assert sections[2]["reduction_factor"] == 0.75
    assert restored.assessment_input is not None
    assert restored.assessment_input.fasteners[0].edge_distances[0].edge_normal_angle is not None
    assert restored.assessment_input.fasteners[0].edge_distances[0].edge_normal_angle.unit == "deg"
    assert restored.assessment_input.fasteners[0].edge_distances[1].edge_normal_angle is not None
    assert restored.assessment_input.fasteners[0].edge_distances[1].edge_normal_angle.unit == "rad"
    assert restored.assessment_input.net_sections[1].gross_width is not None
    assert restored.assessment_input.net_sections[1].gross_width.unit == "in"
    assert restored.assessment_input.net_sections[2].net_area is not None
    assert restored.assessment_input.net_sections[2].net_area.unit == "in**2"


def test_schema7_fixture_migrates_and_reserializes_as_minimal() -> None:
    loaded = load_nytx(SYNTHETIC / "schema7_valid.nytx")
    assert loaded.assessment_settings.shear_out_length_rule is (
        ShearOutLengthRule.EDGE_MINUS_RADIUS
    )
    assert loaded.assessment_input is None
    assert dumps_nytx(loaded) == (SYNTHETIC / "minimal_valid.nytx").read_text(encoding="utf-8")


def _as_schema7(document: ProjectDocument) -> dict[str, object]:
    payload = json.loads(dumps_nytx(document))
    payload["schema_version"] = 7
    payload.pop("load_cases", None)
    payload.pop("load_combinations", None)
    del payload["assessment_settings"]["shear_out_length_rule"]
    assessment_input = payload["assessment_input"]
    if isinstance(assessment_input, dict):
        del assessment_input["net_sections"]
        del assessment_input["heel_axes"]
        del assessment_input["preloaded_joint"]
        for fastener in assessment_input["fasteners"]:
            for key in (
                "hole_diameter",
                "thread_tensile_area",
                "preload_max",
                "joint_load_fraction",
                "preload",
            ):
                del fastener[key]
        for fastener in assessment_input["fasteners"]:
            for edge in fastener["edge_distances"]:
                if isinstance(edge, dict):
                    del edge["edge_normal_angle"]
    return payload


def test_schema7_rejects_each_new_key() -> None:
    empty = json.loads((SYNTHETIC / "schema7_valid.nytx").read_text(encoding="utf-8"))
    empty["assessment_settings"]["shear_out_length_rule"] = "edge_minus_radius"
    with pytest.raises(InvalidEnvelopeError) as settings_key:
        loads_nytx(json.dumps(empty))
    assert settings_key.value.code == "UNKNOWN_FIELD"

    historical = _as_schema7(_schema8_document())
    migrated = loads_nytx(json.dumps(historical))
    assert migrated.assessment_settings.shear_out_length_rule is (
        ShearOutLengthRule.EDGE_MINUS_RADIUS
    )
    assert migrated.assessment_input is not None
    assert migrated.assessment_input.net_sections == ()
    assert migrated.assessment_input.fasteners[0].edge_distances[0].edge_normal_angle is None

    with_rule = json.loads(json.dumps(historical))
    with_rule["assessment_settings"]["shear_out_length_rule"] = "forty_degree"
    with pytest.raises(InvalidEnvelopeError) as rule_key:
        loads_nytx(json.dumps(with_rule))
    assert rule_key.value.code == "UNKNOWN_FIELD"

    with_angle = json.loads(json.dumps(historical))
    with_angle["assessment_input"]["fasteners"][0]["edge_distances"][0]["edge_normal_angle"] = None
    with pytest.raises(InvalidEnvelopeError) as angle_key:
        loads_nytx(json.dumps(with_angle))
    assert angle_key.value.code == "UNKNOWN_FIELD"

    with_sections = json.loads(json.dumps(historical))
    with_sections["assessment_input"]["net_sections"] = []
    with pytest.raises(InvalidEnvelopeError) as sections_key:
        loads_nytx(json.dumps(with_sections))
    assert sections_key.value.code == "UNKNOWN_FIELD"


@pytest.mark.parametrize(
    "name",
    [
        "schema1_valid.nytx",
        "schema2_valid.nytx",
        "schema3_valid.nytx",
        "schema4_valid.nytx",
        "schema5_valid.nytx",
        "schema6_valid.nytx",
    ],
)
def test_schemas_1_to_6_still_load(name: str) -> None:
    loaded = load_nytx(SYNTHETIC / name)
    assert loaded.assessment_settings.shear_out_length_rule is (
        ShearOutLengthRule.EDGE_MINUS_RADIUS
    )
    if loaded.assessment_input is not None:
        assert loaded.assessment_input.net_sections == ()
        for fastener in loaded.assessment_input.fasteners:
            for edge in fastener.edge_distances:
                assert edge.edge_normal_angle is None


def test_future_schema_13_is_rejected_first() -> None:
    payload = json.loads((SYNTHETIC / "future_schema.nytx").read_text(encoding="utf-8"))
    assert payload["schema_version"] == 13
    payload["assessment_settings"] = {"unexpected": True}
    with pytest.raises(UnsupportedSchemaError) as exc_info:
        loads_nytx(json.dumps(payload))
    assert exc_info.value.code == "UNSUPPORTED_SCHEMA_VERSION"


def test_topology_edit_keeps_edge_normal_and_surviving_net_section() -> None:
    session = EditorSession()
    session.replace_assessment_topology(_complete_three_layer_state(session))
    assessment_input = session.document.assessment_input
    assert assessment_input is not None
    angle = _angle(90.0, "deg")
    edge_l1 = FastenerEdgeDistance("L001", _quantity(4.0, "mm"), angle)
    edge_l2 = FastenerEdgeDistance("L002", _quantity(0.25, "in"))
    edge_l3 = FastenerEdgeDistance("L003", _quantity(5.0, "mm"), _angle(0.0, "deg"))
    kept = _straight("L001", gross_width=_quantity(40.0, "mm"), holes_in_row=1)
    dropped = _staggered("L003", gross_width=_quantity(40.0, "mm"))
    session._document = replace(
        session.document,
        assessment_input=replace(
            assessment_input,
            fasteners=tuple(
                replace(item, edge_distances=(edge_l1, edge_l2, edge_l3))
                for item in assessment_input.fasteners
            ),
            net_sections=(kept, dropped),
        ),
    )
    revision = session.document.input_revision
    current = session.document
    session.replace_assessment_topology(topology_editor_state_from_document(current))
    assert session.document is current
    assert session.document.input_revision == revision
    preserved = session.document.assessment_input
    assert preserved is not None
    assert preserved.fasteners[0].edge_distances[0] is edge_l1
    assert preserved.fasteners[0].edge_distances[0].edge_normal_angle is angle
    assert [item.layer_id for item in preserved.net_sections] == ["L001", "L003"]

    state = topology_editor_state_from_document(session.document)
    fastener_id = state.fasteners[0].fastener_id
    edited_edges = tuple(
        TopologyEdgeRow(
            row.fastener_id,
            row.layer_id,
            9.0,
            row.edge_normal_deg,
        )
        if row.fastener_id == fastener_id and row.layer_id == "L001"
        else row
        for row in state.edges
    )
    rebuilt = build_assessment_input_from_topology_state(
        replace(state, edges=edited_edges),
        session.document.assessment_input,
    )
    edited_record = rebuilt.fasteners[0].edge_distances[0]
    assert edited_record.edge_distance.value == 9.0
    assert edited_record.edge_distance.unit == "mm"
    assert edited_record.edge_normal_angle is angle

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
    assert [item.layer_id for item in updated.net_sections] == ["L001"]
    assert updated.net_sections[0] is kept
    for fastener in updated.fasteners:
        assert [item.layer_id for item in fastener.edge_distances] == ["L001", "L002"]
        assert fastener.edge_distances[0].edge_normal_angle is angle


def test_straight_row_holes_exceeding_width_is_a_domain_gui_error() -> None:
    session = EditorSession()
    state = _complete_two_layer_state(session)
    slim = replace(
        state,
        fasteners=tuple(replace(item, diameter_mm=4.8) for item in state.fasteners),
    )
    session.replace_assessment_topology(slim)
    assessment_input = session.document.assessment_input
    assert assessment_input is not None
    row = _straight("L001", gross_width=_quantity(9.7, "mm"), holes_in_row=2)
    previous = replace(assessment_input, net_sections=(row,))
    session._document = replace(session.document, assessment_input=previous)
    rebuilt = build_assessment_input_from_topology_state(
        topology_editor_state_from_document(session.document),
        previous,
    )
    assert rebuilt.net_sections == (row,)
    fatter = replace(
        slim,
        fasteners=tuple(replace(item, diameter_mm=5.0) for item in slim.fasteners),
    )
    with pytest.raises(GuiError) as exc_info:
        build_assessment_input_from_topology_state(fatter, previous)
    assert exc_info.value.code == "NET_SECTION_HOLES_EXCEED_WIDTH"


def test_set_shear_out_length_rule_revision_and_policy_keeps_the_rule() -> None:
    session = EditorSession()
    revision = session.document.input_revision
    session.set_shear_out_length_rule(ShearOutLengthRule.FORTY_DEGREE)
    assert session.document.input_revision == revision + 1
    assert session.document.assessment_settings.shear_out_length_rule is (
        ShearOutLengthRule.FORTY_DEGREE
    )
    frozen = session.document
    session.set_shear_out_length_rule(ShearOutLengthRule.FORTY_DEGREE)
    assert session.document is frozen
    assert session.document.input_revision == revision + 1
    session.set_assessment_policy(
        AllowableBasisMode.STATISTICAL_BASIS,
        StatisticalBasis.B_BASIS,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
    )
    kept = session.document.assessment_settings
    assert kept.shear_out_length_rule is ShearOutLengthRule.FORTY_DEGREE
    assert kept.check_set is AssessmentCheckSet.PUBLIC_NASA_MIL
    session.set_assessment_settings(
        AllowableBasisMode.SINGLE_VALUE,
        None,
    )
    assert session.document.assessment_settings.shear_out_length_rule is (
        ShearOutLengthRule.FORTY_DEGREE
    )


def test_r0_r1_hash_and_fastener_shear_ignore_schema8_fields() -> None:
    plain = make_two_layer_assessment()
    edged = replace(
        plain,
        fasteners=(
            replace(
                plain.fasteners[0],
                edge_distances=(
                    FastenerEdgeDistance(
                        "L1",
                        _shear_quantity(8.4, "mm"),
                        _angle(90.0, "deg"),
                    ),
                ),
            ),
        ),
        net_sections=(_straight("L1", holes_in_row=1),),
    )
    fsu = _fsu("fsu-si", _shear_quantity(345.0, "MPa"))
    load = _load("AF1", 1000.0)
    assert _assess(plain, (fsu,), (load,)) == _assess(edged, (fsu,), (load,))
    cases = (
        (make_minimal_document(), freeze_r0_request, solve_r0_document),
        (make_r1_a01_document(), freeze_r1_request, solve_r1_document),
    )
    forty = AssessmentSettings(
        AllowableBasisMode.SINGLE_VALUE,
        None,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
        ShearOutLengthRule.FORTY_DEGREE,
    )
    for base, freeze, solve in cases:
        without = replace(base, assessment_input=plain)
        with_fields = replace(
            base,
            assessment_settings=forty,
            assessment_input=edged,
        )
        assert freeze(without).input_hash == freeze(with_fields).input_hash
        left = solve(without)
        right = solve(with_fields)
        assert left.input_hash == right.input_hash
        assert left.result == right.result
