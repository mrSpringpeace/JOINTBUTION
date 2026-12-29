"""Lossless .nytx round-trip and save-path safety."""

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest

from jointbution.core import (
    AllowableApplicability,
    AllowableBasis,
    AllowableBasisMode,
    AllowableDefinition,
    AllowableProperty,
    AssessmentCheckSet,
    AssessmentSettings,
    EmbeddedAllowableSnapshot,
    FastenerKind,
    JointConfiguration,
    LoadCaseDefinition,
    MaterialFamily,
    Provenance,
    Quantity,
    QuantityRange,
    StatisticalBasis,
)
from jointbution.io import (
    InvalidEnvelopeError,
    InvalidTargetError,
    NytxJsonError,
    ProjectDocument,
    UnsupportedSchemaError,
    dumps_nytx,
    load_nytx,
    loads_nytx,
    quantity_from_mapping,
    quantity_to_mapping,
    save_nytx,
)

SYNTHETIC = Path(__file__).resolve().parent / "fixtures" / "synthetic"


def test_minimal_fixture_matches_canonical_serializer(
    minimal_document: ProjectDocument,
) -> None:
    path = SYNTHETIC / "minimal_valid.nytx"
    loaded = load_nytx(path)
    assert dumps_nytx(loaded) == path.read_text(encoding="utf-8")
    # Schema 9 stores the in-memory loads of a case-less document as LC1.
    as_case = replace(
        minimal_document,
        analysis_input=replace(minimal_document.analysis_input, forces=(), free_moments=()),
        load_cases=(
            LoadCaseDefinition(
                case_id="LC1",
                title="",
                forces=minimal_document.analysis_input.forces,
                free_moments=minimal_document.analysis_input.free_moments,
            ),
        ),
    )
    assert dumps_nytx(loaded) == dumps_nytx(as_case)


def test_save_load_is_value_preserving_and_second_save_is_byte_identical(
    minimal_document: ProjectDocument,
    tmp_path: Path,
) -> None:
    path = tmp_path / "synthetic.nytx"
    save_nytx(minimal_document, path)
    first = path.read_bytes()
    loaded = load_nytx(path)
    assert loaded == minimal_document
    save_nytx(loaded, path)
    second = path.read_bytes()
    assert first == second
    assert second.endswith(b"\n")
    assert b"\r\n" not in second
    second.decode("utf-8")
    assert not list(tmp_path.glob("*.tmp"))


def test_quantity_json_round_trip_keeps_metadata() -> None:
    original = Quantity(
        value=12.5,
        unit="mm",
        provenance=Provenance.USER_PROVIDED,
        confidence=0.8,
        source="synthetic handbook table",
        warnings=("rounded input",),
    )
    restored = quantity_from_mapping(quantity_to_mapping(original))
    assert restored == original


def test_save_refuses_nyt_suffix_and_does_not_change_existing_bytes(
    minimal_document: ProjectDocument,
    tmp_path: Path,
) -> None:
    target = tmp_path / "legacy.nyt"
    original = b"synthetic-legacy-bytes"
    target.write_bytes(original)
    with pytest.raises(InvalidTargetError) as exc_info:
        save_nytx(minimal_document, target)
    assert exc_info.value.code == "NYT_OVERWRITE_REFUSED"
    assert target.read_bytes() == original


@pytest.mark.parametrize("name", ["model.joint", "model.JOINT", "model.nytx"])
def test_current_and_former_suffix_hold_the_same_content(
    minimal_document: ProjectDocument,
    tmp_path: Path,
    name: str,
) -> None:
    target = tmp_path / name
    save_nytx(minimal_document, target)
    assert target.read_text(encoding="utf-8") == dumps_nytx(minimal_document)
    assert load_nytx(target) == minimal_document


def test_save_refuses_non_nytx_suffix(
    minimal_document: ProjectDocument,
    tmp_path: Path,
) -> None:
    with pytest.raises(InvalidTargetError) as exc_info:
        save_nytx(minimal_document, tmp_path / "model.json")
    assert exc_info.value.code == "INVALID_TARGET_SUFFIX"


def test_save_nytx_does_not_touch_sibling_nyt(
    minimal_document: ProjectDocument,
    tmp_path: Path,
) -> None:
    nyt = tmp_path / "model.nyt"
    nyt.write_bytes(b"synthetic-legacy-bytes")
    save_nytx(minimal_document, tmp_path / "model.nytx")
    assert nyt.read_bytes() == b"synthetic-legacy-bytes"
    assert (tmp_path / "model.nytx").is_file()


def test_future_schema_is_rejected() -> None:
    with pytest.raises(UnsupportedSchemaError) as exc_info:
        load_nytx(SYNTHETIC / "future_schema.nytx")
    assert exc_info.value.code == "UNSUPPORTED_SCHEMA_VERSION"


def test_future_schema_with_new_envelope_field_is_still_reported_as_future() -> None:
    payload = json.loads((SYNTHETIC / "future_schema.nytx").read_text(encoding="utf-8"))
    payload["future_field"] = {"synthetic": True}
    with pytest.raises(UnsupportedSchemaError) as exc_info:
        loads_nytx(json.dumps(payload))
    assert exc_info.value.code == "UNSUPPORTED_SCHEMA_VERSION"


def test_wrong_format_is_rejected() -> None:
    with pytest.raises(InvalidEnvelopeError) as exc_info:
        load_nytx(SYNTHETIC / "wrong_format.nytx")
    assert exc_info.value.code == "INVALID_FORMAT"


def test_invalid_json_is_rejected() -> None:
    with pytest.raises(NytxJsonError) as exc_info:
        load_nytx(SYNTHETIC / "invalid_json.nytx")
    assert exc_info.value.code == "INVALID_JSON"


def test_missing_and_unknown_fields_are_rejected(minimal_document: ProjectDocument) -> None:
    text = dumps_nytx(minimal_document)
    parsed = loads_nytx(text)
    assert parsed.project.project_id == "synthetic-project-0001"
    with pytest.raises(InvalidEnvelopeError) as exc_info:
        loads_nytx(text.replace('"legacy_import": null', '"legacy_import": null,\n  "extra": 1'))
    assert exc_info.value.code == "UNKNOWN_FIELD"
    missing = json.loads(text)
    del missing["legacy_import"]
    with pytest.raises(InvalidEnvelopeError) as exc_info:
        loads_nytx(json.dumps(missing))
    assert exc_info.value.code == "MISSING_FIELD"


def test_optional_project_text_rejects_edge_whitespace(
    minimal_document: ProjectDocument,
) -> None:
    text = dumps_nytx(minimal_document).replace(
        '"part_designation": null',
        '"part_designation": " trailing "',
    )
    with pytest.raises(InvalidEnvelopeError) as exc_info:
        loads_nytx(text)
    assert exc_info.value.code == "INVALID_FIELD_WHITESPACE"


def test_schema_version_zero_is_rejected(minimal_document: ProjectDocument) -> None:
    text = dumps_nytx(minimal_document).replace(
        '"schema_version": 12',
        '"schema_version": 0',
    )
    with pytest.raises(UnsupportedSchemaError) as exc_info:
        loads_nytx(text)
    assert exc_info.value.code == "UNSUPPORTED_SCHEMA_VERSION"


def test_negative_input_revision_is_rejected(minimal_document: ProjectDocument) -> None:
    text = dumps_nytx(minimal_document).replace('"input_revision": 0', '"input_revision": -1')
    with pytest.raises(InvalidEnvelopeError) as exc_info:
        loads_nytx(text)
    assert exc_info.value.code == "INVALID_INPUT_REVISION"


def test_analysis_input_rejects_unknown_field(minimal_document: ProjectDocument) -> None:
    payload = json.loads(dumps_nytx(minimal_document))
    payload["analysis_input"]["extra"] = None
    with pytest.raises(InvalidEnvelopeError) as exc_info:
        loads_nytx(json.dumps(payload))
    assert exc_info.value.code == "UNKNOWN_FIELD"


def test_null_legacy_import_round_trip_stays_none(
    minimal_document: ProjectDocument,
) -> None:
    assert minimal_document.legacy_import is None
    restored = loads_nytx(dumps_nytx(minimal_document))
    assert restored.legacy_import is None
    assert restored == minimal_document


def test_analysis_input_domain_errors_are_mapped_to_envelope_errors(
    minimal_document: ProjectDocument,
) -> None:
    payload = json.loads(dumps_nytx(minimal_document))
    payload["analysis_input"]["fasteners"][0]["fastener_id"] = " "
    with pytest.raises(InvalidEnvelopeError) as blank:
        loads_nytx(json.dumps(payload))
    assert blank.value.code == "INVALID_ID"

    payload = json.loads(dumps_nytx(minimal_document))
    payload["analysis_input"]["fasteners"] = []
    with pytest.raises(InvalidEnvelopeError) as empty:
        loads_nytx(json.dumps(payload))
    assert empty.value.code == "EMPTY_FASTENER_GROUP"


def test_schema3_round_trip_is_byte_stable_with_null_assessment(
    minimal_document: ProjectDocument,
) -> None:
    path = SYNTHETIC / "minimal_valid.nytx"
    text = path.read_text(encoding="utf-8")
    payload = json.loads(text)
    assert payload["schema_version"] == 12
    assert payload["application_version"] == "2.42"
    assert payload["assessment_input"] is None
    assert payload["embedded_library_snapshots"] == []
    assert list(payload) == [
        "format",
        "schema_version",
        "application_version",
        "project",
        "input_revision",
        "embedded_library_snapshots",
        "analysis_settings",
        "assessment_settings",
        "analysis_input",
        "load_cases",
        "load_combinations",
        "assessment_input",
        "legacy_import",
    ]
    assert list(payload["assessment_settings"]) == [
        "allowable_basis_mode",
        "required_statistical_basis",
        "check_set",
        "shear_out_length_rule",
    ]
    assert payload["assessment_settings"] == {
        "allowable_basis_mode": "single_value",
        "required_statistical_basis": None,
        "check_set": "public_nasa_mil",
        "shear_out_length_rule": "edge_minus_radius",
    }
    for item in payload["analysis_input"]["fasteners"]:
        assert list(item) == ["fastener_id", "x", "y", "relative_weight", "scalar_stiffness"]
        assert item["scalar_stiffness"] is None
        assert "scalar_stiffness" in item
    loaded = load_nytx(path)
    assert loaded.assessment_input is None
    assert loaded.embedded_library_snapshots == ()
    assert all(item.scalar_stiffness is None for item in loaded.analysis_input.fasteners)
    assert dumps_nytx(loaded) == text
    assert loaded.load_cases[0].case_id == "LC1"
    assert loaded.analysis_input.forces == ()
    assert loaded.analysis_input.free_moments == ()
    assert minimal_document.load_cases == ()
    assert len(minimal_document.analysis_input.forces) == 1
    legacy_text = dumps_nytx(minimal_document)
    assert legacy_text != text
    assert '"load_cases": []' in legacy_text
    from jointbution.orchestration import document_for_load_set, freeze_r0_request

    schema8_force = json.loads((SYNTHETIC / "schema8_valid.nytx").read_text(encoding="utf-8"))
    assert schema8_force["analysis_input"]["forces"][0]["fx"]["value"] == 10000.0
    derived = document_for_load_set(loaded, "LC1")
    assert derived.analysis_input.forces[0].fx.value == 10000.0
    pinned = "45d63b375a137f5aefed2f30f6a513128b4ab11d7e2647068eb839b691f82e5a"
    assert freeze_r0_request(derived).input_hash == pinned
    assert freeze_r0_request(minimal_document).input_hash == pinned


def test_schema1_loads_with_none_assessment_and_serializes_as_schema3() -> None:
    from jointbution.orchestration import solve_r0_document

    schema1_path = SYNTHETIC / "schema1_valid.nytx"
    schema1_payload = json.loads(schema1_path.read_text(encoding="utf-8"))
    assert schema1_payload["schema_version"] == 1
    assert "assessment_input" not in schema1_payload
    for item in schema1_payload["analysis_input"]["fasteners"]:
        assert list(item) == ["fastener_id", "x", "y", "relative_weight"]
        assert "scalar_stiffness" not in item
    loaded = load_nytx(schema1_path)
    assert loaded.assessment_input is None
    assert loaded.embedded_library_snapshots == ()
    assert all(item.scalar_stiffness is None for item in loaded.analysis_input.fasteners)
    serialized = dumps_nytx(loaded)
    restored = loads_nytx(serialized)
    assert '"schema_version": 12' in serialized
    assert loaded.assessment_settings == AssessmentSettings(
        AllowableBasisMode.SINGLE_VALUE,
        None,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
    )
    assert restored == loaded
    canonical = load_nytx(SYNTHETIC / "minimal_valid.nytx")
    assert serialized == dumps_nytx(canonical)
    from jointbution.orchestration import document_for_load_set

    schema1_case = document_for_load_set(loaded, "LC1")
    canonical_case = document_for_load_set(canonical, "LC1")
    schema1_run = solve_r0_document(schema1_case)
    schema3_run = solve_r0_document(canonical_case)
    assert schema1_run.result == schema3_run.result
    assert schema1_run.input_hash == schema3_run.input_hash
    assert schema1_run.input_hash == (
        "45d63b375a137f5aefed2f30f6a513128b4ab11d7e2647068eb839b691f82e5a"
    )


def test_schema2_fastener_extra_and_missing_keys_fail(minimal_document: ProjectDocument) -> None:
    payload = json.loads(dumps_nytx(minimal_document))
    payload["analysis_input"]["fasteners"][0]["extra"] = None
    with pytest.raises(InvalidEnvelopeError) as extra:
        loads_nytx(json.dumps(payload))
    assert extra.value.code == "UNKNOWN_FIELD"
    payload = json.loads(dumps_nytx(minimal_document))
    del payload["analysis_input"]["fasteners"][0]["scalar_stiffness"]
    with pytest.raises(InvalidEnvelopeError) as missing:
        loads_nytx(json.dumps(payload))
    assert missing.value.code == "MISSING_FIELD"


def test_schema1_fastener_extra_and_missing_keys_fail() -> None:
    payload = json.loads((SYNTHETIC / "schema1_valid.nytx").read_text(encoding="utf-8"))
    payload["analysis_input"]["fasteners"][0]["scalar_stiffness"] = None
    with pytest.raises(InvalidEnvelopeError) as extra:
        loads_nytx(json.dumps(payload))
    assert extra.value.code == "UNKNOWN_FIELD"
    payload = json.loads((SYNTHETIC / "schema1_valid.nytx").read_text(encoding="utf-8"))
    del payload["analysis_input"]["fasteners"][0]["relative_weight"]
    with pytest.raises(InvalidEnvelopeError) as missing:
        loads_nytx(json.dumps(payload))
    assert missing.value.code == "MISSING_FIELD"


def test_schema2_migrates_to_null_assessment_and_empty_snapshots() -> None:
    from jointbution.orchestration import solve_r0_document

    path = SYNTHETIC / "schema2_valid.nytx"
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 2
    assert "assessment_input" not in payload
    assert payload["embedded_library_snapshots"] == []
    loaded = load_nytx(path)
    assert loaded.assessment_input is None
    assert loaded.embedded_library_snapshots == ()
    assert loaded.assessment_settings == AssessmentSettings(
        AllowableBasisMode.SINGLE_VALUE,
        None,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
    )
    serialized = dumps_nytx(loaded)
    assert json.loads(serialized)["schema_version"] == 12
    canonical = load_nytx(SYNTHETIC / "minimal_valid.nytx")
    assert serialized == dumps_nytx(canonical)
    assert loaded == canonical
    from jointbution.orchestration import document_for_load_set

    assert solve_r0_document(document_for_load_set(loaded, "LC1")).input_hash == (
        solve_r0_document(document_for_load_set(canonical, "LC1")).input_hash
    )


def test_schema2_nonempty_snapshots_are_rejected_not_interpreted() -> None:
    payload = json.loads((SYNTHETIC / "schema2_valid.nytx").read_text(encoding="utf-8"))
    payload["embedded_library_snapshots"] = [
        {
            "snapshot_id": "looks-like-schema3",
            "library_id": "synthetic-controlled-library",
            "library_revision": "r1",
            "content_sha256": "0" * 64,
            "allowables": [],
        }
    ]
    with pytest.raises(InvalidEnvelopeError) as exc_info:
        loads_nytx(json.dumps(payload))
    assert exc_info.value.code == "UNSUPPORTED_EMBEDDED_SNAPSHOTS"


def test_schema2_assessment_input_key_is_unknown() -> None:
    payload = json.loads((SYNTHETIC / "schema2_valid.nytx").read_text(encoding="utf-8"))
    payload["assessment_input"] = None
    with pytest.raises(InvalidEnvelopeError) as extra:
        loads_nytx(json.dumps(payload))
    assert extra.value.code == "UNKNOWN_FIELD"


def test_schema3_missing_assessment_input_is_rejected(
    minimal_document: ProjectDocument,
) -> None:
    payload = json.loads(dumps_nytx(minimal_document))
    del payload["assessment_input"]
    with pytest.raises(InvalidEnvelopeError) as missing:
        loads_nytx(json.dumps(payload))
    assert missing.value.code == "MISSING_FIELD"


def test_legacy_diameter_is_not_copied_into_assessment_input() -> None:
    from jointbution.io.legacy_nyt import convert_legacy_nyt, parse_legacy_nyt_bytes

    payload = "\n".join(
        [
            "Synthetic legacy joint",
            "2",
            "4 0 0 900 70000 1",
            "2 300 65000 3 320 200000 X",
            "6 20 10 1000 200000 2",
            "5 350 70000 4 360 210000 N",
            "1",
            "1000 5 6 30",
            "250",
            "",
        ]
    )
    snapshot = parse_legacy_nyt_bytes(payload.encode("utf-8"))
    document = convert_legacy_nyt(
        snapshot,
        project_id="synthetic-legacy-topology",
    ).document
    assert document.assessment_input is None
    assert document.embedded_library_snapshots == ()
    assert document.legacy_import is not None
    assert document.legacy_import.fasteners[0].diameter_mm == 4.0
    assert document.legacy_import.fasteners[0].shear_plane_count == 1.0
    envelope = json.loads(dumps_nytx(document))
    assert envelope["schema_version"] == 12
    assert envelope["assessment_input"] is None
    assert envelope["embedded_library_snapshots"] == []
    restored = loads_nytx(dumps_nytx(document))
    assert restored.assessment_input is None
    assert restored.legacy_import is not None
    assert restored.legacy_import.fasteners[0].diameter_mm == 4.0


def _topology_document(minimal_document: ProjectDocument) -> ProjectDocument:
    from test_assessment_topology import (
        _quantity,
        make_synthetic_allowable,
        make_synthetic_snapshot,
        make_three_layer_assessment,
        make_two_layer_assessment,
    )

    thickness = _quantity(
        0.125,
        "in",
        provenance=Provenance.USER_PROVIDED,
        confidence=0.7,
        source="synthetic imperial thickness",
        warnings=("authored inch thickness",),
    )
    diameter = _quantity(
        0.25,
        "in",
        provenance=Provenance.LIBRARY,
        confidence=0.9,
        source="synthetic imperial diameter",
        warnings=("authored inch diameter",),
    )
    assessment = make_two_layer_assessment()
    layers = (
        replace(assessment.stack_layers[0], thickness=thickness),
        assessment.stack_layers[1],
    )
    fasteners = (replace(assessment.fasteners[0], diameter=diameter),)
    assessment = replace(assessment, stack_layers=layers, fasteners=fasteners)
    second = make_synthetic_allowable(
        "all-2",
        value=_quantity(
            35.0,
            "ksi",
            provenance=Provenance.LIBRARY,
            source="synthetic imperial Fsu",
            warnings=("authored ksi Fsu",),
        ),
    )
    snapshots = (
        make_synthetic_snapshot(
            "snap-1",
            allowables=(make_synthetic_allowable("all-1"), second),
        ),
        make_synthetic_snapshot(
            "snap-2",
            allowables=(
                make_synthetic_allowable(
                    "all-3",
                    property_name=AllowableProperty.FTY,
                    basis=AllowableBasis.YIELD,
                    value=_quantity(
                        276.0,
                        "MPa",
                        provenance=Provenance.LIBRARY,
                        source="synthetic Fty",
                    ),
                ),
            ),
            library_revision="r2",
        ),
    )
    assert make_three_layer_assessment().fasteners[0].kind is FastenerKind.BOLT
    return replace(
        minimal_document,
        assessment_input=assessment,
        embedded_library_snapshots=snapshots,
    )


def test_schema3_topology_and_snapshots_round_trip_byte_stably(
    minimal_document: ProjectDocument,
) -> None:
    from test_assessment_topology import make_synthetic_source

    document = _topology_document(minimal_document)
    assert document.assessment_input is not None
    assert document.assessment_input.design_temperature is None
    assert document.assessment_input.members[0].material_family is MaterialFamily.ALUMINIUM_ALLOY
    assert document.assessment_input.members[1].material_family is MaterialFamily.STEEL
    serialized = dumps_nytx(document)
    payload = json.loads(serialized)
    assert payload["schema_version"] == 12
    assert payload["assessment_input"]["design_temperature"] is None
    snapshot = payload["embedded_library_snapshots"][0]
    assert list(snapshot) == [
        "snapshot_id",
        "library_id",
        "library_revision",
        "content_sha256",
        "allowables",
    ]
    digest = snapshot["content_sha256"]
    assert len(digest) == 64
    assert digest == digest.lower()
    allowable = snapshot["allowables"][0]
    assert list(allowable) == [
        "allowable_id",
        "property",
        "basis",
        "value",
        "applicability",
        "source",
    ]
    assert list(allowable["applicability"]) == [
        "material_family",
        "fastener_kind",
        "material_designation",
        "product_form",
        "condition",
        "direction",
        "thickness_range",
        "diameter_range",
        "edge_distance_ratio",
        "temperature_range",
        "statistical_basis",
        "joint_configuration",
        "limitations",
    ]
    assert list(allowable["applicability"]["thickness_range"]) == ["minimum", "maximum"]
    assert list(allowable["source"]) == [
        "source_id",
        "title",
        "revision",
        "locator",
        "public_url",
        "scope",
        "limitations",
    ]
    restored = loads_nytx(serialized)
    assert restored == document
    assert dumps_nytx(restored) == serialized
    thickness = restored.assessment_input.stack_layers[0].thickness
    assert thickness.unit == "in"
    assert thickness.source == "synthetic imperial thickness"
    assert thickness.warnings == ("authored inch thickness",)
    diameter = restored.assessment_input.fasteners[0].diameter
    assert diameter.unit == "in"
    assert diameter.source == "synthetic imperial diameter"
    second = restored.embedded_library_snapshots[0].allowables[1]
    assert second.value.unit == "ksi"
    assert second.applicability.limitations == (
        "Synthetic applicability window for contract tests.",
    )
    assert second.source == make_synthetic_source()
    assert restored.assessment_input.design_temperature is None


def test_snapshot_hash_mismatch_and_malformed_hash_fail(
    minimal_document: ProjectDocument,
) -> None:
    document = _topology_document(minimal_document)
    payload = json.loads(dumps_nytx(document))
    payload["embedded_library_snapshots"][0]["library_revision"] = "tampered"
    with pytest.raises(InvalidEnvelopeError) as mismatch:
        loads_nytx(json.dumps(payload))
    assert mismatch.value.code == "EMBEDDED_SNAPSHOT_HASH_MISMATCH"
    payload = json.loads(dumps_nytx(document))
    payload["embedded_library_snapshots"][0]["content_sha256"] = "abc"
    with pytest.raises(InvalidEnvelopeError) as malformed:
        loads_nytx(json.dumps(payload))
    assert malformed.value.code == "INVALID_CONTENT_SHA256"
    payload = json.loads(dumps_nytx(document))
    payload["embedded_library_snapshots"][0]["content_sha256"] = payload[
        "embedded_library_snapshots"
    ][0]["content_sha256"].upper()
    with pytest.raises(InvalidEnvelopeError) as uppercase:
        loads_nytx(json.dumps(payload))
    assert uppercase.value.code == "INVALID_CONTENT_SHA256"


def test_snapshot_hash_uses_canonical_record_key_order(
    minimal_document: ProjectDocument,
) -> None:
    document = _topology_document(minimal_document)
    payload = json.loads(dumps_nytx(document))
    snapshot = payload["embedded_library_snapshots"][0]
    allowable = snapshot["allowables"][0]
    snapshot["allowables"][0] = {
        "source": allowable["source"],
        "applicability": allowable["applicability"],
        "value": allowable["value"],
        "basis": allowable["basis"],
        "property": allowable["property"],
        "allowable_id": allowable["allowable_id"],
    }
    restored = loads_nytx(json.dumps(payload))
    assert restored == document
    assert dumps_nytx(restored) == dumps_nytx(document)


def test_duplicate_snapshot_and_allowable_ids_fail_in_schema3(
    minimal_document: ProjectDocument,
) -> None:
    from test_assessment_topology import make_synthetic_allowable, make_synthetic_snapshot

    first = json.loads(
        dumps_nytx(
            replace(
                minimal_document,
                embedded_library_snapshots=(
                    make_synthetic_snapshot(
                        "snap-1",
                        allowables=(make_synthetic_allowable("all-1"),),
                    ),
                ),
            )
        )
    )
    second = json.loads(
        dumps_nytx(
            replace(
                minimal_document,
                embedded_library_snapshots=(
                    make_synthetic_snapshot(
                        "snap-2",
                        allowables=(make_synthetic_allowable("all-2"),),
                    ),
                ),
            )
        )
    )
    duplicate_snapshot = json.loads(json.dumps(first))
    duplicate_snapshot["embedded_library_snapshots"].append(
        {
            **second["embedded_library_snapshots"][0],
            "snapshot_id": "snap-1",
        }
    )
    with pytest.raises(InvalidEnvelopeError) as snapshot_ids:
        loads_nytx(json.dumps(duplicate_snapshot))
    assert snapshot_ids.value.code == "DUPLICATE_SNAPSHOT_ID"

    duplicate_allowable = json.loads(json.dumps(first))
    other = json.loads(
        dumps_nytx(
            replace(
                minimal_document,
                embedded_library_snapshots=(
                    make_synthetic_snapshot(
                        "snap-2",
                        allowables=(make_synthetic_allowable("all-1"),),
                    ),
                ),
            )
        )
    )
    duplicate_allowable["embedded_library_snapshots"].append(
        other["embedded_library_snapshots"][0]
    )
    with pytest.raises(InvalidEnvelopeError) as allowable_ids:
        loads_nytx(json.dumps(duplicate_allowable))
    assert allowable_ids.value.code == "DUPLICATE_ALLOWABLE_ID"


def _rehash_snapshot(snapshot: dict[str, object]) -> None:
    payload = {
        "library_id": snapshot["library_id"],
        "library_revision": snapshot["library_revision"],
        "allowables": snapshot["allowables"],
    }
    snapshot["content_sha256"] = hashlib.sha256(
        json.dumps(
            payload,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def test_exact_keys_are_required_on_new_schema3_mappings(
    minimal_document: ProjectDocument,
) -> None:
    document = _topology_document(minimal_document)
    payload = json.loads(dumps_nytx(document))
    payload["assessment_input"]["extra"] = None
    with pytest.raises(InvalidEnvelopeError) as extra_input:
        loads_nytx(json.dumps(payload))
    assert extra_input.value.code == "UNKNOWN_FIELD"

    payload = json.loads(dumps_nytx(document))
    del payload["assessment_input"]["members"]
    with pytest.raises(InvalidEnvelopeError) as missing_members:
        loads_nytx(json.dumps(payload))
    assert missing_members.value.code == "MISSING_FIELD"

    payload = json.loads(dumps_nytx(document))
    payload["assessment_input"]["members"][0]["extra"] = None
    with pytest.raises(InvalidEnvelopeError) as extra_member:
        loads_nytx(json.dumps(payload))
    assert extra_member.value.code == "UNKNOWN_FIELD"

    payload = json.loads(dumps_nytx(document))
    del payload["assessment_input"]["stack_layers"][0]["thickness"]
    with pytest.raises(InvalidEnvelopeError) as missing_thickness:
        loads_nytx(json.dumps(payload))
    assert missing_thickness.value.code == "MISSING_FIELD"

    payload = json.loads(dumps_nytx(document))
    payload["assessment_input"]["shear_planes"][0]["extra"] = 1
    with pytest.raises(InvalidEnvelopeError) as extra_plane:
        loads_nytx(json.dumps(payload))
    assert extra_plane.value.code == "UNKNOWN_FIELD"

    payload = json.loads(dumps_nytx(document))
    del payload["assessment_input"]["fasteners"][0]["diameter"]
    with pytest.raises(InvalidEnvelopeError) as missing_diameter:
        loads_nytx(json.dumps(payload))
    assert missing_diameter.value.code == "MISSING_FIELD"

    payload = json.loads(dumps_nytx(document))
    payload["assessment_input"]["fasteners"][0]["shear_planes"][0]["extra"] = False
    with pytest.raises(InvalidEnvelopeError) as extra_fastener_plane:
        loads_nytx(json.dumps(payload))
    assert extra_fastener_plane.value.code == "UNKNOWN_FIELD"

    payload = json.loads(dumps_nytx(document))
    payload["embedded_library_snapshots"][0]["extra"] = None
    with pytest.raises(InvalidEnvelopeError) as extra_snapshot:
        loads_nytx(json.dumps(payload))
    assert extra_snapshot.value.code == "UNKNOWN_FIELD"

    payload = json.loads(dumps_nytx(document))
    del payload["embedded_library_snapshots"][0]["allowables"][0]["source"]
    _rehash_snapshot(payload["embedded_library_snapshots"][0])
    with pytest.raises(InvalidEnvelopeError) as missing_source:
        loads_nytx(json.dumps(payload))
    assert missing_source.value.code == "MISSING_FIELD"

    payload = json.loads(dumps_nytx(document))
    payload["embedded_library_snapshots"][0]["allowables"][0]["applicability"]["extra"] = None
    _rehash_snapshot(payload["embedded_library_snapshots"][0])
    with pytest.raises(InvalidEnvelopeError) as extra_applicability:
        loads_nytx(json.dumps(payload))
    assert extra_applicability.value.code == "UNKNOWN_FIELD"

    payload = json.loads(dumps_nytx(document))
    payload["embedded_library_snapshots"][0]["allowables"][0]["applicability"][
        "thickness_range"
    ]["extra"] = None
    _rehash_snapshot(payload["embedded_library_snapshots"][0])
    with pytest.raises(InvalidEnvelopeError) as extra_range:
        loads_nytx(json.dumps(payload))
    assert extra_range.value.code == "UNKNOWN_FIELD"


def test_schema3_rejects_composite_and_unknown_kind_in_json(
    minimal_document: ProjectDocument,
) -> None:
    document = _topology_document(minimal_document)
    payload = json.loads(dumps_nytx(document))
    payload["assessment_input"]["members"][0]["material_family"] = "composite"
    with pytest.raises(InvalidEnvelopeError) as composite:
        loads_nytx(json.dumps(payload))
    assert composite.value.code == "UNKNOWN_ENUM_VALUE"
    payload = json.loads(dumps_nytx(document))
    payload["assessment_input"]["fasteners"][0]["kind"] = "nail"
    with pytest.raises(InvalidEnvelopeError) as kind:
        loads_nytx(json.dumps(payload))
    assert kind.value.code == "UNKNOWN_ENUM_VALUE"
    payload = json.loads(dumps_nytx(document))
    payload["assessment_input"]["fasteners"][0]["shear_planes"][0][
        "thread_in_shear_plane"
    ] = 1
    with pytest.raises(InvalidEnvelopeError) as flag:
        loads_nytx(json.dumps(payload))
    assert flag.value.code == "INVALID_TYPE"


def test_future_schema_is_rejected_before_new_field_validation() -> None:
    payload = json.loads((SYNTHETIC / "future_schema.nytx").read_text(encoding="utf-8"))
    assert payload["schema_version"] == 13
    payload["assessment_input"] = {"unexpected": True}
    with pytest.raises(UnsupportedSchemaError) as exc_info:
        loads_nytx(json.dumps(payload))
    assert exc_info.value.code == "UNSUPPORTED_SCHEMA_VERSION"


_SCHEMA3_SNAPSHOT = SYNTHETIC / "schema3_snapshot_valid.nytx"
_SCHEMA3_SNAPSHOT_DIGEST = "9292883029472268f9e3d74a6864281732349295946aa1ecc8e1fe99b7d0dc2c"
# Schema-6 rewrite of the schema-3 snapshot. The schema-3 digest above stays
# the hash checked before migration.
_SCHEMA4_SNAPSHOT_DIGEST = "1c1ea5faf17d40cdd68fbace191dd2ac954f18f41e5915f0f39fcdf7699ee950"


def _default_settings() -> AssessmentSettings:
    return AssessmentSettings(
        AllowableBasisMode.SINGLE_VALUE,
        None,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
    )


def test_schema6_fixture_migrates_to_public_set_and_reserializes() -> None:
    loaded = load_nytx(SYNTHETIC / "schema6_valid.nytx")
    assert loaded.assessment_settings.check_set is AssessmentCheckSet.PUBLIC_NASA_MIL
    assert dumps_nytx(loaded) == (SYNTHETIC / "minimal_valid.nytx").read_text(encoding="utf-8")
    for name in ("schema4_valid.nytx", "schema5_valid.nytx", "schema6_valid.nytx"):
        payload = json.loads((SYNTHETIC / name).read_text(encoding="utf-8"))
        payload["assessment_settings"]["check_set"] = "public_nasa_mil"
        with pytest.raises(InvalidEnvelopeError) as extra:
            loads_nytx(json.dumps(payload))
        assert extra.value.code == "UNKNOWN_FIELD"


def test_schema3_plain_fixture_serializes_as_regenerated_minimal() -> None:
    migrated = dumps_nytx(load_nytx(SYNTHETIC / "schema3_valid.nytx"))
    assert migrated == (SYNTHETIC / "minimal_valid.nytx").read_text(encoding="utf-8")
    loaded = loads_nytx(migrated)
    assert loaded.assessment_settings == _default_settings()


def test_schema3_snapshot_reference_migrates_and_reserializes_as_schema4() -> None:
    raw = json.loads(_SCHEMA3_SNAPSHOT.read_text(encoding="utf-8"))
    stored = raw["embedded_library_snapshots"][0]
    assert stored["content_sha256"] == _SCHEMA3_SNAPSHOT_DIGEST
    loaded = load_nytx(_SCHEMA3_SNAPSHOT)
    assert loaded.assessment_settings == _default_settings()
    assert loaded.assessment_input is not None
    snapshot = loaded.embedded_library_snapshots[0]
    all_1, all_2 = snapshot.allowables
    assert all_1.applicability.statistical_basis is StatisticalBasis.B_BASIS
    assert all_1.applicability.joint_configuration is JointConfiguration.SINGLE_SHEAR
    assert all_1.applicability.diameter_range is None
    assert all_2.applicability.statistical_basis is StatisticalBasis.A_BASIS
    assert all_2.applicability.joint_configuration is JointConfiguration.SYMMETRIC_DOUBLE_SHEAR
    assert all_2.applicability.diameter_range is None
    assert all_2.value.value == 80.0
    assert all_2.value.unit == "ksi"
    assert all_2.value.source == "synthetic imperial Fbru"
    assert all_2.value.warnings == ("authored ksi Fbru",)
    serialized = dumps_nytx(loaded)
    payload = json.loads(serialized)
    assert payload["schema_version"] == 12
    # Schema 9 writes thread_minor_area, edge_distances and net_sections,
    # and the load-case lists. Schema 8 wrote the same inner keys.
    # Schema 3 had neither fastener key nor net_sections; migration stores
    # null, an empty list and an empty net_sections list and does not
    # rewrite the other fastener fields.
    written_assessment = payload["assessment_input"]
    original_assessment = raw["assessment_input"]
    assert list(written_assessment) == [
        *list(original_assessment),
        "net_sections",
        "heel_axes",
        "preloaded_joint",
    ]
    for key in ("members", "stack_layers", "shear_planes", "design_temperature"):
        assert written_assessment[key] == original_assessment[key]
    assert written_assessment["net_sections"] == []
    assert written_assessment["heel_axes"] == []
    # Schema 10 keys migrate to null. No old project gains a preload or a hole.
    tension_keys = (
        "hole_diameter",
        "thread_tensile_area",
        "preload_max",
        "joint_load_fraction",
        "preload",
    )
    written_fasteners = written_assessment["fasteners"]
    original_fasteners = original_assessment["fasteners"]
    assert len(written_fasteners) == len(original_fasteners)
    for written_fastener, original_fastener in zip(
        written_fasteners,
        original_fasteners,
        strict=True,
    ):
        diameter_index = list(original_fastener).index("diameter")
        assert list(written_fastener) == [
            *list(original_fastener)[: diameter_index + 1],
            "thread_minor_area",
            "edge_distances",
            *list(original_fastener)[diameter_index + 1 :],
            *tension_keys,
        ]
        assert all(written_fastener[key] is None for key in tension_keys)
        assert written_fastener["thread_minor_area"] is None
        assert written_fastener["edge_distances"] == []
        without_new_keys = {
            key: value
            for key, value in written_fastener.items()
            if key not in {"thread_minor_area", "edge_distances", *tension_keys}
        }
        assert without_new_keys == original_fastener
    digest = payload["embedded_library_snapshots"][0]["content_sha256"]
    assert digest == _SCHEMA4_SNAPSHOT_DIGEST
    assert digest != _SCHEMA3_SNAPSHOT_DIGEST
    assert dumps_nytx(loads_nytx(serialized)) == serialized


def test_schema3_hash_is_checked_in_schema3_form() -> None:
    original = load_nytx(_SCHEMA3_SNAPSHOT)
    payload = json.loads(_SCHEMA3_SNAPSHOT.read_text(encoding="utf-8"))
    allowable = payload["embedded_library_snapshots"][0]["allowables"][1]
    applicability = allowable["applicability"]
    payload["embedded_library_snapshots"][0]["allowables"][1] = {
        "source": allowable["source"],
        "applicability": {
            "limitations": applicability["limitations"],
            "joint_configuration": applicability["joint_configuration"],
            "statistical_basis": applicability["statistical_basis"],
            "temperature_range": applicability["temperature_range"],
            "thickness_range": applicability["thickness_range"],
            "direction": applicability["direction"],
            "condition": applicability["condition"],
            "product_form": applicability["product_form"],
            "material_designation": applicability["material_designation"],
            "fastener_kind": applicability["fastener_kind"],
            "material_family": applicability["material_family"],
        },
        "value": allowable["value"],
        "basis": allowable["basis"],
        "property": allowable["property"],
        "allowable_id": allowable["allowable_id"],
    }
    assert loads_nytx(json.dumps(payload)) == original

    changed = json.loads(_SCHEMA3_SNAPSHOT.read_text(encoding="utf-8"))
    changed["embedded_library_snapshots"][0]["allowables"][1]["value"]["value"] = 81.0
    with pytest.raises(InvalidEnvelopeError) as exc_info:
        loads_nytx(json.dumps(changed))
    assert exc_info.value.code == "EMBEDDED_SNAPSHOT_HASH_MISMATCH"


def test_schema3_unmappable_text_and_system_capacity_are_not_dropped() -> None:
    original = json.loads(_SCHEMA3_SNAPSHOT.read_text(encoding="utf-8"))
    for text in ("A", "a_basis"):
        mutated = json.loads(json.dumps(original))
        applicability = mutated["embedded_library_snapshots"][0]["allowables"][0]["applicability"]
        applicability["statistical_basis"] = text
        _rehash_snapshot(mutated["embedded_library_snapshots"][0])
        with pytest.raises(InvalidEnvelopeError) as exc_info:
            loads_nytx(json.dumps(mutated))
        assert exc_info.value.code == "UNMAPPABLE_STATISTICAL_BASIS"

    mutated = json.loads(json.dumps(original))
    applicability = mutated["embedded_library_snapshots"][0]["allowables"][0]["applicability"]
    applicability["joint_configuration"] = "synthetic single-shear lap"
    _rehash_snapshot(mutated["embedded_library_snapshots"][0])
    with pytest.raises(InvalidEnvelopeError) as exc_info:
        loads_nytx(json.dumps(mutated))
    assert exc_info.value.code == "UNMAPPABLE_JOINT_CONFIGURATION"

    mutated = json.loads(json.dumps(original))
    allowable = mutated["embedded_library_snapshots"][0]["allowables"][0]
    allowable["property"] = "system_capacity"
    allowable["basis"] = "system"
    allowable["value"] = {
        "value": 4500.0,
        "unit": "N",
        "provenance": "library",
        "confidence": 1.0,
        "source": "synthetic system capacity",
        "warnings": [],
    }
    _rehash_snapshot(mutated["embedded_library_snapshots"][0])
    with pytest.raises(InvalidEnvelopeError) as exc_info:
        loads_nytx(json.dumps(mutated))
    assert exc_info.value.code == "MISSING_SYSTEM_DIAMETER_RANGE"


def _schema4_claim_document(minimal_document: ProjectDocument) -> ProjectDocument:
    from test_assessment_topology import make_synthetic_source

    minimum = Quantity(
        value=0.125,
        unit="in",
        provenance=Provenance.USER_PROVIDED,
        confidence=0.8,
        source="synthetic imperial diameter",
        warnings=("authored inch diameter",),
    )
    maximum = Quantity(
        value=0.25,
        unit="in",
        provenance=Provenance.USER_PROVIDED,
        confidence=0.8,
        source="synthetic imperial diameter",
    )
    diameter = QuantityRange(minimum, maximum)
    source = make_synthetic_source()
    system = AllowableDefinition(
        allowable_id="sys-1",
        property=AllowableProperty.SYSTEM_CAPACITY,
        basis=AllowableBasis.SYSTEM,
        value=Quantity(
            value=2500.0,
            unit="lbf",
            provenance=Provenance.LIBRARY,
            confidence=1.0,
            source="synthetic imperial capacity",
        ),
        applicability=AllowableApplicability(
            material_family=None,
            fastener_kind=FastenerKind.BOLT,
            material_designation=None,
            product_form=None,
            condition=None,
            direction=None,
            thickness_range=None,
            diameter_range=diameter,
            edge_distance_ratio=None,
            temperature_range=None,
            statistical_basis=None,
            joint_configuration=JointConfiguration.SYMMETRIC_DOUBLE_SHEAR,
        ),
        source=source,
    )
    single_value = AllowableDefinition(
        allowable_id="fsu-1",
        property=AllowableProperty.FSU,
        basis=AllowableBasis.ULTIMATE,
        value=Quantity(
            value=241.0,
            unit="MPa",
            provenance=Provenance.LIBRARY,
            confidence=1.0,
            source="synthetic Fsu",
        ),
        applicability=AllowableApplicability(
            material_family=MaterialFamily.STEEL,
            fastener_kind=None,
            material_designation="synthetic-fastener-steel",
            product_form="bar",
            condition="synthetic-HT",
            direction="L",
            thickness_range=None,
            diameter_range=None,
            edge_distance_ratio=None,
            temperature_range=None,
            statistical_basis=None,
            joint_configuration=None,
        ),
        source=source,
    )
    return replace(
        minimal_document,
        assessment_settings=AssessmentSettings(
            AllowableBasisMode.STATISTICAL_BASIS,
            StatisticalBasis.B_BASIS,
            AssessmentCheckSet.PUBLIC_NASA_MIL,
        ),
        embedded_library_snapshots=(
            EmbeddedAllowableSnapshot(
                snapshot_id="snap-1",
                library_id="synthetic-controlled-library",
                library_revision="r1",
                allowables=(system, single_value),
            ),
        ),
    )


def test_schema4_settings_and_claims_round_trip_byte_stably(
    minimal_document: ProjectDocument,
) -> None:
    document = _schema4_claim_document(minimal_document)
    serialized = dumps_nytx(document)
    restored = loads_nytx(serialized)
    assert restored == document
    assert dumps_nytx(restored) == serialized
    assert restored.assessment_settings.allowable_basis_mode is AllowableBasisMode.STATISTICAL_BASIS
    assert restored.assessment_settings.required_statistical_basis is StatisticalBasis.B_BASIS
    system, single_value = restored.embedded_library_snapshots[0].allowables
    assert system.applicability.diameter_range is not None
    assert system.applicability.diameter_range.minimum.unit == "in"
    assert system.applicability.diameter_range.minimum.warnings == ("authored inch diameter",)
    assert system.value.unit == "lbf"
    assert single_value.applicability.statistical_basis is None
    assert single_value.applicability.joint_configuration is None
    assert single_value.applicability.diameter_range is None


def test_schema4_exact_keys_reject_missing_and_extra_settings_and_applicability(
    minimal_document: ProjectDocument,
) -> None:
    document = _schema4_claim_document(minimal_document)
    payload = json.loads(dumps_nytx(document))
    del payload["assessment_settings"]
    with pytest.raises(InvalidEnvelopeError) as missing_settings:
        loads_nytx(json.dumps(payload))
    assert missing_settings.value.code == "MISSING_FIELD"

    payload = json.loads(dumps_nytx(document))
    payload["assessment_settings"]["extra"] = None
    with pytest.raises(InvalidEnvelopeError) as extra_settings:
        loads_nytx(json.dumps(payload))
    assert extra_settings.value.code == "UNKNOWN_FIELD"

    payload = json.loads(dumps_nytx(document))
    del payload["assessment_settings"]["required_statistical_basis"]
    with pytest.raises(InvalidEnvelopeError) as missing_basis:
        loads_nytx(json.dumps(payload))
    assert missing_basis.value.code == "MISSING_FIELD"

    payload = json.loads(dumps_nytx(document))
    applicability = payload["embedded_library_snapshots"][0]["allowables"][0]["applicability"]
    del applicability["diameter_range"]
    _rehash_snapshot(payload["embedded_library_snapshots"][0])
    with pytest.raises(InvalidEnvelopeError) as missing_diameter:
        loads_nytx(json.dumps(payload))
    assert missing_diameter.value.code == "MISSING_FIELD"

    payload = json.loads(dumps_nytx(document))
    applicability = payload["embedded_library_snapshots"][0]["allowables"][1]["applicability"]
    applicability["extra"] = None
    _rehash_snapshot(payload["embedded_library_snapshots"][0])
    with pytest.raises(InvalidEnvelopeError) as extra_applicability:
        loads_nytx(json.dumps(payload))
    assert extra_applicability.value.code == "UNKNOWN_FIELD"

    payload = json.loads(dumps_nytx(document))
    applicability = payload["embedded_library_snapshots"][0]["allowables"][1]["applicability"]
    applicability["statistical_basis"] = "A-basis"
    _rehash_snapshot(payload["embedded_library_snapshots"][0])
    with pytest.raises(InvalidEnvelopeError) as historical_basis:
        loads_nytx(json.dumps(payload))
    assert historical_basis.value.code == "UNKNOWN_ENUM_VALUE"

    schema3 = json.loads((SYNTHETIC / "schema3_valid.nytx").read_text(encoding="utf-8"))
    schema3["assessment_settings"] = {
        "allowable_basis_mode": "single_value",
        "required_statistical_basis": None,
    }
    with pytest.raises(InvalidEnvelopeError) as schema3_settings:
        loads_nytx(json.dumps(schema3))
    assert schema3_settings.value.code == "UNKNOWN_FIELD"


def test_schema5_thread_minor_area_round_trip_keeps_si_and_imperial_metadata(
    minimal_document: ProjectDocument,
) -> None:
    from test_assessment_topology import _fastener, _quantity, make_two_layer_assessment

    si_area = _quantity(
        14.2,
        "mm^2",
        provenance=Provenance.USER_PROVIDED,
        confidence=0.8,
        source="synthetic Am",
        warnings=("authored area",),
    )
    imperial_area = _quantity(
        0.02,
        "in**2",
        provenance=Provenance.LIBRARY,
        confidence=0.6,
        source="synthetic imperial Am",
        warnings=("inch area",),
    )
    assessment = make_two_layer_assessment(
        fasteners=(
            _fastener("AF1", thread_minor_area=si_area),
            _fastener("AF2", diameter=_quantity(0.25, "in"), thread_minor_area=imperial_area),
        )
    )
    document = replace(minimal_document, assessment_input=assessment)
    serialized = dumps_nytx(document)
    restored = loads_nytx(serialized)
    assert dumps_nytx(restored) == serialized
    assert restored.assessment_input is not None
    si_restored = restored.assessment_input.fasteners[0].thread_minor_area
    imperial_restored = restored.assessment_input.fasteners[1].thread_minor_area
    assert si_restored == si_area
    assert imperial_restored == imperial_area
    assert si_restored is not None and imperial_restored is not None
    assert si_restored.unit == "mm^2"
    assert si_restored.value == 14.2
    assert imperial_restored.unit == "in**2"
    assert imperial_restored.value == 0.02
    payload = json.loads(serialized)
    fastener = payload["assessment_input"]["fasteners"][0]
    assert list(fastener).index("thread_minor_area") == list(fastener).index("diameter") + 1
    assert fastener["thread_minor_area"]["unit"] == "mm^2"

    omitted = replace(minimal_document, assessment_input=make_two_layer_assessment())
    omitted_text = dumps_nytx(omitted)
    assert '"thread_minor_area": null' in omitted_text
    omitted_loaded = loads_nytx(omitted_text)
    assert omitted_loaded.assessment_input is not None
    assert omitted_loaded.assessment_input.fasteners[0].thread_minor_area is None
    assert dumps_nytx(omitted_loaded) == omitted_text


def test_schema5_rejects_missing_and_extra_thread_minor_area_key(
    minimal_document: ProjectDocument,
) -> None:
    document = _topology_document(minimal_document)
    payload = json.loads(dumps_nytx(document))
    del payload["assessment_input"]["fasteners"][0]["thread_minor_area"]
    with pytest.raises(InvalidEnvelopeError) as missing:
        loads_nytx(json.dumps(payload))
    assert missing.value.code == "MISSING_FIELD"
    payload = json.loads(dumps_nytx(document))
    payload["assessment_input"]["fasteners"][0]["extra_area"] = None
    with pytest.raises(InvalidEnvelopeError) as extra:
        loads_nytx(json.dumps(payload))
    assert extra.value.code == "UNKNOWN_FIELD"


def _schema4_payload_without_thread_area(document: ProjectDocument) -> dict[str, object]:
    payload = json.loads(dumps_nytx(document))
    payload["schema_version"] = 4
    payload.pop("load_cases", None)
    payload.pop("load_combinations", None)
    del payload["assessment_settings"]["check_set"]
    del payload["assessment_settings"]["shear_out_length_rule"]
    del payload["assessment_input"]["net_sections"]
    del payload["assessment_input"]["heel_axes"]
    del payload["assessment_input"]["preloaded_joint"]
    fasteners = payload["assessment_input"]["fasteners"]
    for fastener in fasteners:
        for key in (
            "hole_diameter",
            "thread_tensile_area",
            "preload_max",
            "joint_load_fraction",
            "preload",
        ):
            del fastener[key]
        del fastener["thread_minor_area"]
        del fastener["edge_distances"]
    for snapshot in payload["embedded_library_snapshots"]:
        for allowable in snapshot["allowables"]:
            del allowable["applicability"]["edge_distance_ratio"]
        _rehash_snapshot(snapshot)
    return payload


def test_schema3_and_schema4_reject_thread_minor_area_and_migrate_to_none(
    minimal_document: ProjectDocument,
) -> None:
    schema4 = _schema4_payload_without_thread_area(_topology_document(minimal_document))
    loaded = loads_nytx(json.dumps(schema4))
    assert loaded.assessment_input is not None
    assert loaded.assessment_input.fasteners[0].thread_minor_area is None
    rejected = json.loads(json.dumps(schema4))
    rejected["assessment_input"]["fasteners"][0]["thread_minor_area"] = None
    with pytest.raises(InvalidEnvelopeError) as schema4_key:
        loads_nytx(json.dumps(rejected))
    assert schema4_key.value.code == "UNKNOWN_FIELD"

    schema3 = json.loads((SYNTHETIC / "schema3_snapshot_valid.nytx").read_text(encoding="utf-8"))
    migrated = load_nytx(SYNTHETIC / "schema3_snapshot_valid.nytx")
    assert migrated.assessment_input is not None
    assert migrated.assessment_input.fasteners[0].thread_minor_area is None
    schema3["assessment_input"]["fasteners"][0]["thread_minor_area"] = None
    with pytest.raises(InvalidEnvelopeError) as schema3_key:
        loads_nytx(json.dumps(schema3))
    assert schema3_key.value.code == "UNKNOWN_FIELD"


def test_schema4_valid_fixture_serializes_as_regenerated_minimal() -> None:
    source = (SYNTHETIC / "schema4_valid.nytx").read_bytes()
    assert b'"schema_version": 4' in source
    assert b'"application_version": "1.40"' in source
    migrated = dumps_nytx(load_nytx(SYNTHETIC / "schema4_valid.nytx"))
    assert migrated == (SYNTHETIC / "minimal_valid.nytx").read_text(encoding="utf-8")


def test_r0_and_r1_hash_and_result_ignore_thread_minor_area_alone(
    minimal_document: ProjectDocument,
) -> None:
    from conftest import make_r1_a01_document
    from jointbution.orchestration import (
        freeze_r0_request,
        freeze_r1_request,
        solve_r0_document,
        solve_r1_document,
    )
    from test_assessment_topology import _quantity, make_two_layer_assessment

    plain = make_two_layer_assessment()
    stated = replace(
        plain,
        fasteners=(
            replace(
                plain.fasteners[0],
                thread_minor_area=_quantity(14.2, "mm^2"),
            ),
        ),
    )
    cases = (
        (minimal_document, freeze_r0_request, solve_r0_document),
        (make_r1_a01_document(), freeze_r1_request, solve_r1_document),
    )
    for base, freeze, solve in cases:
        without_area = replace(base, assessment_input=plain)
        with_area = replace(base, assessment_input=stated)
        assert freeze(without_area).input_hash == freeze(with_area).input_hash
        left = solve(without_area)
        right = solve(with_area)
        assert left.input_hash == right.input_hash
        assert left.result == right.result
