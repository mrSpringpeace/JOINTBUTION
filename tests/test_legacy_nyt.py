"""Read-only legacy .nyt import: grammar, encodings, snapshot, conversion, privacy."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import replace
from pathlib import Path

import pytest

from jointbution.core import (
    LEGACY_R0_METHOD_ID,
    LEGACY_R0_METHOD_REVISION,
    InvalidLegacySnapshotError,
    Provenance,
    UnitSystem,
)
from jointbution.io import (
    InvalidEnvelopeError,
    LegacyNytBomError,
    LegacyNytConversionError,
    LegacyNytError,
    LegacyNytNulError,
    LegacyNytParseError,
    LegacyNytSizeError,
    LegacyNytSuffixError,
    convert_legacy_nyt,
    dumps_nytx,
    import_legacy_nyt,
    load_legacy_nyt_snapshot,
    loads_nytx,
    parse_legacy_nyt_bytes,
)
from jointbution.io.result_json import dumps_result_json
from jointbution.orchestration import freeze_r0_request, solve_r0_bundle, validate_r0_document

SANITY_LINES = (
    "Synthetic legacy joint",
    "2",
    "4 0 0 900 70000 1",
    "2 300 65000 3 320 200000 X",
    "6 20 10 1000 200000 2",
    "5 350 70000 4 360 210000 N",
    "1",
    "1000 5 6 30",
    "250",
)
CZECH_TITLE = "Příliš žluťoučký"
EXPECTED_FX = 866.0254037844387
EXPECTED_FY = 499.99999999999994
SENTINEL_NAME = "SENTINEL_LEAK_FILE_NAME_XYZ.nyt"
SENTINEL_USER = "SENTINEL_USERNAME_ABC"
ROOT = Path(__file__).resolve().parents[1]


def _join(lines: tuple[str, ...] | list[str], newline: str = "\n") -> str:
    return newline.join(lines) + newline


def _sanity_text(newline: str = "\n") -> str:
    return _join(SANITY_LINES, newline)


def _sanity_bytes(encoding: str = "utf-8", newline: str = "\n") -> bytes:
    return _sanity_text(newline).encode(encoding)


def _with_title(title: str, encoding: str) -> bytes:
    lines = (title, *SANITY_LINES[1:])
    return _join(lines).encode(encoding)


def _replace_line(index: int, text: str) -> bytes:
    lines = list(SANITY_LINES)
    lines[index] = text
    return _join(lines).encode("utf-8")


def _parse_utf8(data: bytes | None = None):
    payload = _sanity_bytes("utf-8") if data is None else data
    return parse_legacy_nyt_bytes(payload, encoding="utf-8")


def _collect_strings(value: object) -> list[str]:
    found: list[str] = []
    if isinstance(value, str):
        found.append(value)
        return found
    if isinstance(value, dict):
        for key, item in value.items():
            found.extend(_collect_strings(key))
            found.extend(_collect_strings(item))
        return found
    if isinstance(value, list | tuple | set):
        for item in value:
            found.extend(_collect_strings(item))
        return found
    if hasattr(value, "__dataclass_fields__"):
        for name in value.__dataclass_fields__:
            found.extend(_collect_strings(getattr(value, name)))
    return found


def test_synthetic_sanity_parses_counts_weights_and_force_components() -> None:
    snapshot = _parse_utf8()
    assert len(snapshot.fasteners) == 2
    assert len(snapshot.forces) == 1
    assert snapshot.free_moment_n_mm == 250.0
    assert snapshot.title == "Synthetic legacy joint"
    first, second = snapshot.fasteners
    assert first.fastener_id == "F001"
    assert first.diameter_mm == 4.0
    assert first.x_mm == 0.0
    assert first.y_mm == 0.0
    assert first.fastener_ultimate_mpa == 900.0
    assert first.fastener_modulus_mpa == 70000.0
    assert first.shear_plane_count == 1.0
    assert first.member_1_total_thickness_mm == 2.0
    assert first.member_1_ultimate_mpa == 300.0
    assert first.member_1_modulus_mpa == 65000.0
    assert first.member_2_thickness_mm == 3.0
    assert first.member_2_ultimate_mpa == 320.0
    assert first.member_2_modulus_mpa == 200000.0
    assert first.raw_flag == "X"
    assert second.fastener_id == "F002"
    assert second.diameter_mm == 6.0
    assert second.x_mm == 20.0
    assert second.y_mm == 10.0
    assert second.fastener_ultimate_mpa == 1000.0
    assert second.fastener_modulus_mpa == 200000.0
    assert second.shear_plane_count == 2.0
    assert second.member_1_total_thickness_mm == 5.0
    assert second.member_1_ultimate_mpa == 350.0
    assert second.member_1_modulus_mpa == 70000.0
    assert second.member_2_thickness_mm == 4.0
    assert second.member_2_ultimate_mpa == 360.0
    assert second.member_2_modulus_mpa == 210000.0
    assert second.raw_flag == "N"
    force = snapshot.forces[0]
    assert force.load_id == "L001"
    assert force.magnitude_n == 1000.0
    assert force.application_x_mm == 5.0
    assert force.application_y_mm == 6.0
    assert force.angle_deg == 30.0

    imported = convert_legacy_nyt(snapshot, project_id="synthetic-legacy-0007")
    weights = [item.relative_weight.value for item in imported.document.analysis_input.fasteners]
    assert weights == [16.0, 72.0]
    converted_force = imported.document.analysis_input.forces[0]
    assert converted_force.fx.value == EXPECTED_FX
    assert converted_force.fy.value == EXPECTED_FY
    assert converted_force.fx.value == 1000.0 * math.cos(math.radians(30.0))
    assert converted_force.fy.value == 1000.0 * math.sin(math.radians(30.0))
    assert imported.document.analysis_input.free_moments[0].load_id == "M001"
    assert imported.document.analysis_input.free_moments[0].mz.value == 250.0


def test_shifted_fastener_tokens_cannot_satisfy_exact_fields() -> None:
    snapshot = _parse_utf8()
    first = snapshot.fasteners[0]
    assert (first.diameter_mm, first.x_mm, first.y_mm) == (4.0, 0.0, 0.0)
    assert first.raw_flag == "X"
    # Pulling the next line's first token onto the geometry line is a one-token shift.
    shifted = _replace_line(2, "4 0 0 900 70000 1 2")
    with pytest.raises(LegacyNytParseError) as exc_info:
        parse_legacy_nyt_bytes(shifted, encoding="utf-8")
    assert exc_info.value.code == "WRONG_TOKEN_COUNT"
    assert exc_info.value.line == 3
    assert exc_info.value.field == "fastener_geometry"


@pytest.mark.parametrize("encoding", ["cp1250", "cp852", "utf-8"])
def test_explicit_encodings_decode_czech_title(encoding: str) -> None:
    data = _with_title(CZECH_TITLE, encoding)
    snapshot = parse_legacy_nyt_bytes(data, encoding=encoding)
    assert snapshot.title == CZECH_TITLE
    assert snapshot.encoding == encoding


def test_wrong_explicit_single_byte_encoding_is_not_reported_as_correct_text() -> None:
    data = _with_title(CZECH_TITLE, "cp1250")
    correct = parse_legacy_nyt_bytes(data, encoding="cp1250")
    assert correct.title == CZECH_TITLE
    wrong = parse_legacy_nyt_bytes(data, encoding="cp852")
    assert wrong.title != CZECH_TITLE
    other = _with_title(CZECH_TITLE, "cp852")
    assert parse_legacy_nyt_bytes(other, encoding="cp852").title == CZECH_TITLE
    assert parse_legacy_nyt_bytes(other, encoding="cp1250").title != CZECH_TITLE


def test_utf8_and_newline_variants_match() -> None:
    lf = parse_legacy_nyt_bytes(_sanity_bytes("utf-8", "\n"), encoding="utf-8")
    crlf = parse_legacy_nyt_bytes(_sanity_bytes("utf-8", "\r\n"), encoding="utf-8")
    assert lf == crlf
    assert lf.fasteners[0].raw_flag == "X"


def test_utf8_bom_and_nul_fail_by_named_errors() -> None:
    body = _sanity_bytes("utf-8")
    with pytest.raises(LegacyNytBomError) as bom:
        parse_legacy_nyt_bytes(b"\xef\xbb\xbf" + body, encoding="utf-8")
    assert bom.value.code == "UTF8_BOM"
    with pytest.raises(LegacyNytNulError) as nul:
        parse_legacy_nyt_bytes(body[:10] + b"\x00" + body[10:], encoding="utf-8")
    assert nul.value.code == "NUL_IN_FILE"


def test_payload_over_10_mib_is_rejected() -> None:
    with pytest.raises(LegacyNytSizeError) as exc_info:
        parse_legacy_nyt_bytes(b"x" * (10 * 1024 * 1024 + 1), encoding="utf-8")
    assert exc_info.value.code == "FILE_TOO_LARGE"


@pytest.mark.parametrize("count", range(9))
def test_each_truncation_boundary_is_a_named_parse_error(count: int) -> None:
    data = _join(SANITY_LINES[:count]).encode("utf-8")
    with pytest.raises(LegacyNytParseError) as exc_info:
        parse_legacy_nyt_bytes(data, encoding="utf-8")
    assert exc_info.value.code in {"MISSING_LINE", "BLANK_LINE", "WRONG_TOKEN_COUNT"}
    assert exc_info.value.field
    assert exc_info.value.line is not None


def test_extra_nonblank_line_and_blank_structural_line_fail() -> None:
    extra = _join([*SANITY_LINES, "1"]).encode("utf-8")
    with pytest.raises(LegacyNytParseError) as extra_exc:
        parse_legacy_nyt_bytes(extra, encoding="utf-8")
    assert extra_exc.value.code == "EXTRA_LINE"
    assert extra_exc.value.line == 10
    blank = list(SANITY_LINES)
    blank[2] = ""
    with pytest.raises(LegacyNytParseError) as blank_exc:
        parse_legacy_nyt_bytes(_join(blank).encode("utf-8"), encoding="utf-8")
    assert blank_exc.value.code == "BLANK_LINE"
    assert blank_exc.value.line == 3


@pytest.mark.parametrize(
    ("line_index", "text", "field"),
    [
        (1, "2 2", "fastener_count"),
        (2, "4 0 0 900 70000", "fastener_geometry"),
        (2, "4 0 0 900 70000 1 8", "fastener_geometry"),
        (3, "2 300 65000 3 320 200000", "fastener_members"),
        (3, "2 300 65000 3 320 200000 X Y", "fastener_members"),
        (6, "1 0", "force_count"),
        (7, "1000 5 6", "force"),
        (7, "1000 5 6 30 1", "force"),
        (8, "250 0", "free_moment_n_mm"),
    ],
)
def test_wrong_token_counts_are_named_parse_errors(line_index: int, text: str, field: str) -> None:
    with pytest.raises(LegacyNytParseError) as exc_info:
        parse_legacy_nyt_bytes(_replace_line(line_index, text), encoding="utf-8")
    assert exc_info.value.code == "WRONG_TOKEN_COUNT"
    assert exc_info.value.field == field
    assert exc_info.value.line == line_index + 1


def test_comma_nan_infinity_non_ascii_and_count_errors() -> None:
    cases = [
        (_replace_line(2, "4,5 0 0 900 70000 1"), "COMMA_DECIMAL", LegacyNytParseError),
        (_replace_line(2, "NaN 0 0 900 70000 1"), "NON_FINITE_NUMBER", LegacyNytParseError),
        (_replace_line(2, "Infinity 0 0 900 70000 1"), "NON_FINITE_NUMBER", LegacyNytParseError),
        (_replace_line(2, "inf 0 0 900 70000 1"), "NON_FINITE_NUMBER", LegacyNytParseError),
        (_replace_line(2, "\uff14 0 0 900 70000 1"), "NON_ASCII_TOKEN", LegacyNytParseError),
        (_replace_line(1, "2.5"), "INVALID_INTEGER", LegacyNytParseError),
        (_replace_line(1, "-1"), "NEGATIVE_COUNT", LegacyNytParseError),
        (_replace_line(6, "-2"), "NEGATIVE_COUNT", LegacyNytParseError),
        (_replace_line(2, "0 0 0 900 70000 1"), "NONPOSITIVE_DIAMETER", LegacyNytParseError),
        (_replace_line(2, "-4 0 0 900 70000 1"), "NONPOSITIVE_DIAMETER", LegacyNytParseError),
        (
            _replace_line(2, "4 0 0 900 70000 0"),
            "NONPOSITIVE_SHEAR_PLANE_COUNT",
            LegacyNytParseError,
        ),
        (_replace_line(7, "-1000 5 6 30"), "NEGATIVE_FORCE_MAGNITUDE", LegacyNytParseError),
    ]
    for data, code, error_type in cases:
        with pytest.raises(error_type) as exc_info:
            parse_legacy_nyt_bytes(data, encoding="utf-8")
        assert exc_info.value.code == code
        assert isinstance(exc_info.value, LegacyNytError)


def test_negative_preserved_fields_parse_warn_and_are_not_used_as_weight() -> None:
    data = _replace_line(3, "-2 -300 -65000 -3 -320 -200000 Q")
    snapshot = parse_legacy_nyt_bytes(data, encoding="utf-8")
    assert snapshot.fasteners[0].member_1_total_thickness_mm == -2.0
    assert snapshot.fasteners[0].fastener_ultimate_mpa == 900.0
    imported = convert_legacy_nyt(snapshot, project_id="synthetic-legacy-0007")
    first = imported.document.analysis_input.fasteners[0]
    assert first.relative_weight.value == 16.0
    warning_fields = {
        message.field
        for message in imported.report.messages
        if message.code == "LEGACY_NONPOSITIVE_PRESERVED_VALUE"
    }
    assert "member_1_total_thickness_mm" in warning_fields
    assert "member_1_ultimate_mpa" in warning_fields
    assert "member_1_modulus_mpa" in warning_fields
    assert first.relative_weight.warnings == ("LEGACY_WEIGHT_N_D2_NOT_STIFFNESS",)


def test_raw_flag_whitespace_is_rejected_unknown_tokens_are_kept() -> None:
    first = _parse_utf8().fasteners[0]
    for flag in (" ", "\t", "X Y", "\n"):
        with pytest.raises(InvalidLegacySnapshotError) as exc_info:
            replace(first, raw_flag=flag)
        assert exc_info.value.code == "INVALID_RAW_FLAG"
    kept = replace(first, raw_flag="Q?")
    assert kept.raw_flag == "Q?"
    imported = convert_legacy_nyt(_parse_utf8(), project_id="synthetic-legacy-0007")
    payload = json.loads(dumps_nytx(imported.document))
    payload["legacy_import"]["fasteners"][0]["raw_flag"] = " "
    with pytest.raises(InvalidEnvelopeError) as json_exc:
        loads_nytx(json.dumps(payload))
    assert json_exc.value.code == "INVALID_RAW_FLAG"


def test_snapshot_identities_must_be_generated_in_file_order() -> None:
    snapshot = _parse_utf8()
    arbitrary = replace(snapshot.fasteners[0], fastener_id="ARBITRARY")
    with pytest.raises(InvalidLegacySnapshotError) as fastener_exc:
        replace(snapshot, fasteners=(arbitrary, *snapshot.fasteners[1:]))
    assert fastener_exc.value.code == "INVALID_GENERATED_ID"
    with pytest.raises(InvalidLegacySnapshotError) as order_exc:
        replace(
            snapshot,
            fasteners=(
                replace(snapshot.fasteners[0], fastener_id="F002"),
                replace(snapshot.fasteners[1], fastener_id="F001"),
            ),
        )
    assert order_exc.value.code == "INVALID_GENERATED_ID"
    with pytest.raises(InvalidLegacySnapshotError) as force_exc:
        replace(snapshot, forces=(replace(snapshot.forces[0], load_id="ARBITRARY"),))
    assert force_exc.value.code == "INVALID_GENERATED_ID"
    imported = convert_legacy_nyt(snapshot, project_id="synthetic-legacy-0007")
    payload = json.loads(dumps_nytx(imported.document))
    payload["legacy_import"]["fasteners"][0]["fastener_id"] = "ARBITRARY"
    with pytest.raises(InvalidEnvelopeError) as json_fastener:
        loads_nytx(json.dumps(payload))
    assert json_fastener.value.code == "INVALID_GENERATED_ID"
    payload = json.loads(dumps_nytx(imported.document))
    payload["legacy_import"]["forces"][0]["load_id"] = "ARBITRARY"
    with pytest.raises(InvalidEnvelopeError) as json_force:
        loads_nytx(json.dumps(payload))
    assert json_force.value.code == "INVALID_GENERATED_ID"


def test_unknown_flags_survive_round_trip_and_are_not_booleans() -> None:
    snapshot = _parse_utf8()
    assert snapshot.fasteners[0].raw_flag == "X"
    assert snapshot.fasteners[1].raw_flag == "N"
    imported = convert_legacy_nyt(snapshot, project_id="synthetic-legacy-0007")
    text = dumps_nytx(imported.document)
    restored = loads_nytx(text)
    assert restored.legacy_import is not None
    assert restored.legacy_import.fasteners[0].raw_flag == "X"
    assert restored.legacy_import.fasteners[1].raw_flag == "N"
    assert restored.legacy_import.fasteners[0].raw_flag != "N"
    payload = json.loads(text)
    assert payload["legacy_import"]["fasteners"][0]["raw_flag"] == "X"
    assert payload["legacy_import"]["fasteners"][0]["raw_flag"] is not True
    assert payload["legacy_import"]["fasteners"][0]["raw_flag"] is not False
    assert payload["legacy_import"]["fasteners"][0]["raw_flag"] is not None
    boolean_payload = json.loads(text)
    boolean_payload["legacy_import"]["fasteners"][0]["raw_flag"] = True
    with pytest.raises(InvalidEnvelopeError) as boolean_flag:
        loads_nytx(json.dumps(boolean_payload))
    assert boolean_flag.value.code == "INVALID_TYPE"
    null_payload = json.loads(text)
    null_payload["legacy_import"]["fasteners"][0]["raw_flag"] = None
    with pytest.raises(InvalidEnvelopeError) as null_flag:
        loads_nytx(json.dumps(null_payload))
    assert null_flag.value.code == "INVALID_TYPE"
    replaced_payload = json.loads(text)
    replaced_payload["legacy_import"]["fasteners"][0]["raw_flag"] = "N"
    replaced = loads_nytx(json.dumps(replaced_payload))
    assert replaced.legacy_import is not None
    assert replaced.legacy_import.fasteners[0].raw_flag != snapshot.fasteners[0].raw_flag
    codes = [message.code for message in imported.report.messages]
    assert codes.count("UNINTERPRETED_LEGACY_FLAG") == 2


def test_snapshot_round_trip_preserves_numeric_fields_and_ids() -> None:
    imported = convert_legacy_nyt(_parse_utf8(), project_id="synthetic-legacy-0007")
    restored = loads_nytx(dumps_nytx(imported.document))
    assert restored == imported.document
    assert restored.legacy_import == imported.document.legacy_import
    assert restored.legacy_import is not None
    assert [item.fastener_id for item in restored.legacy_import.fasteners] == ["F001", "F002"]
    assert [item.load_id for item in restored.legacy_import.forces] == ["L001"]


def test_legacy_import_missing_and_extra_nested_fields_fail() -> None:
    imported = convert_legacy_nyt(_parse_utf8(), project_id="synthetic-legacy-0007")
    payload = json.loads(dumps_nytx(imported.document))
    del payload["legacy_import"]["title"]
    with pytest.raises(InvalidEnvelopeError) as missing:
        loads_nytx(json.dumps(payload))
    assert missing.value.code == "MISSING_FIELD"
    payload = json.loads(dumps_nytx(imported.document))
    payload["legacy_import"]["extra"] = 1
    with pytest.raises(InvalidEnvelopeError) as extra:
        loads_nytx(json.dumps(payload))
    assert extra.value.code == "UNKNOWN_FIELD"
    payload = json.loads(dumps_nytx(imported.document))
    payload["legacy_import"]["fasteners"][0]["extra"] = 0
    with pytest.raises(InvalidEnvelopeError) as nested:
        loads_nytx(json.dumps(payload))
    assert nested.value.code == "UNKNOWN_FIELD"


def test_import_does_not_store_path_bytes_hash_timestamp_or_username(tmp_path: Path) -> None:
    source = tmp_path / SENTINEL_NAME
    payload = _sanity_bytes("utf-8")
    source.write_bytes(payload)
    imported = import_legacy_nyt(source, project_id="synthetic-legacy-0007")
    serialized = dumps_nytx(imported.document)
    digest = hashlib.sha256(payload).hexdigest()
    combined = "\n".join(
        [
            serialized,
            *_collect_strings(imported.document),
            *_collect_strings(imported.report),
        ]
    )
    assert SENTINEL_NAME not in combined
    assert SENTINEL_USER not in combined
    assert str(source) not in combined
    assert str(tmp_path) not in combined
    assert digest not in combined
    assert source.name not in serialized
    assert "timestamp" not in serialized.casefold()


def test_path_loader_rejects_non_nyt_suffix(tmp_path: Path) -> None:
    path = tmp_path / "synthetic.nytx"
    path.write_bytes(_sanity_bytes("utf-8"))
    with pytest.raises(LegacyNytSuffixError) as exc_info:
        load_legacy_nyt_snapshot(path, encoding="utf-8")
    assert exc_info.value.code == "INVALID_SOURCE_SUFFIX"
    assert path.read_bytes() == _sanity_bytes("utf-8")


def test_blank_title_without_name_is_conversion_error() -> None:
    lines = ("", *SANITY_LINES[1:])
    snapshot = parse_legacy_nyt_bytes(_join(lines).encode("utf-8"), encoding="utf-8")
    assert snapshot.title == ""
    with pytest.raises(LegacyNytConversionError) as exc_info:
        convert_legacy_nyt(snapshot, project_id="synthetic-legacy-0007")
    assert exc_info.value.code == "EMPTY_PROJECT_NAME"
    imported = convert_legacy_nyt(
        snapshot,
        project_id="synthetic-legacy-0007",
        project_name="Explicit synthetic name",
    )
    assert imported.document.project.name == "Explicit synthetic name"


@pytest.mark.parametrize(
    ("angle", "fx_sign", "fy_sign"),
    [
        (0.0, 1, 0),
        (90.0, 0, 1),
        (180.0, -1, 0),
        (-90.0, 0, -1),
    ],
)
def test_force_component_signs_for_cardinal_angles(
    angle: float,
    fx_sign: int,
    fy_sign: int,
) -> None:
    lines = list(SANITY_LINES)
    lines[7] = f"1000 5 6 {angle:g}"
    imported = convert_legacy_nyt(
        parse_legacy_nyt_bytes(_join(lines).encode("utf-8"), encoding="utf-8"),
        project_id="synthetic-legacy-0007",
    )
    force = imported.document.analysis_input.forces[0]
    expected_fx = 1000.0 * math.cos(math.radians(angle))
    expected_fy = 1000.0 * math.sin(math.radians(angle))
    assert force.fx.value == pytest.approx(expected_fx, abs=1e-12)
    assert force.fy.value == pytest.approx(expected_fy, abs=1e-12)
    if fx_sign == 0:
        assert abs(force.fx.value) < 1e-12
    else:
        assert math.copysign(1.0, force.fx.value) == fx_sign
    if fy_sign == 0:
        assert abs(force.fy.value) < 1e-12
    else:
        assert math.copysign(1.0, force.fy.value) == fy_sign


def test_free_moment_sign_is_preserved() -> None:
    snapshot = parse_legacy_nyt_bytes(_replace_line(8, "-250"), encoding="utf-8")
    imported = convert_legacy_nyt(snapshot, project_id="synthetic-legacy-0007")
    assert imported.document.analysis_input.free_moments[0].mz.value == -250.0
    assert snapshot.free_moment_n_mm == -250.0


def test_preserved_strength_modulus_thickness_do_not_change_physics_hash() -> None:
    base = convert_legacy_nyt(_parse_utf8(), project_id="synthetic-legacy-0007")
    base_hash = freeze_r0_request(base.document).input_hash
    first = base.document.legacy_import.fasteners[0] if base.document.legacy_import else None
    assert first is not None
    snapshot = base.document.legacy_import
    assert snapshot is not None
    preserved = {
        "fastener_ultimate_mpa": first.fastener_ultimate_mpa + 10.0,
        "fastener_modulus_mpa": first.fastener_modulus_mpa + 10.0,
        "member_1_total_thickness_mm": first.member_1_total_thickness_mm + 1.0,
        "member_1_ultimate_mpa": first.member_1_ultimate_mpa + 10.0,
        "member_1_modulus_mpa": first.member_1_modulus_mpa + 10.0,
        "member_2_thickness_mm": first.member_2_thickness_mm + 1.0,
        "member_2_ultimate_mpa": first.member_2_ultimate_mpa + 10.0,
        "member_2_modulus_mpa": first.member_2_modulus_mpa + 10.0,
    }
    for field, value in preserved.items():
        changed_fastener = replace(first, **{field: value})
        changed_snapshot = replace(snapshot, fasteners=(changed_fastener, *snapshot.fasteners[1:]))
        changed = convert_legacy_nyt(changed_snapshot, project_id="synthetic-legacy-0007")
        assert freeze_r0_request(changed.document).input_hash == base_hash
        base_run = solve_r0_bundle(base.document)
        changed_run = solve_r0_bundle(changed.document)
        paired = zip(base_run.run.result.fasteners, changed_run.run.result.fasteners, strict=True)
        for left, right in paired:
            assert left.qx_n == right.qx_n
            assert left.qy_n == right.qy_n

    diameter = replace(
        snapshot,
        fasteners=(replace(first, diameter_mm=5.0), *snapshot.fasteners[1:]),
    )
    planes = replace(
        snapshot,
        fasteners=(replace(first, shear_plane_count=3.0), *snapshot.fasteners[1:]),
    )
    diameter_hash = freeze_r0_request(
        convert_legacy_nyt(diameter, project_id="synthetic-legacy-0007").document
    ).input_hash
    planes_hash = freeze_r0_request(
        convert_legacy_nyt(planes, project_id="synthetic-legacy-0007").document
    ).input_hash
    assert diameter_hash != base_hash
    assert planes_hash != base_hash


def test_imported_project_validates_freezes_and_keeps_legacy_method_identity() -> None:
    imported = convert_legacy_nyt(_parse_utf8(), project_id="synthetic-legacy-0007")
    document = imported.document
    assert document.project.unit_system is UnitSystem.SI
    assert document.input_revision == 0
    assert document.analysis_settings.method_id == LEGACY_R0_METHOD_ID
    assert document.analysis_settings.method_revision == LEGACY_R0_METHOD_REVISION
    for fastener in document.analysis_input.fasteners:
        assert fastener.x.provenance is Provenance.IMPORTED_LEGACY
        assert fastener.x.confidence == 1.0
        assert fastener.x.source == "legacy_nyt:x"
        assert fastener.relative_weight.warnings == ("LEGACY_WEIGHT_N_D2_NOT_STIFFNESS",)
    validate_r0_document(document)
    bundle = solve_r0_bundle(document)
    assert bundle.run.method_id == LEGACY_R0_METHOD_ID
    assert bundle.run.method_revision == LEGACY_R0_METHOD_REVISION
    assert bundle.run.result.method_id == LEGACY_R0_METHOD_ID
    payload = json.loads(dumps_result_json(bundle))
    assert payload["identity"]["method_id"] == LEGACY_R0_METHOD_ID
    assert payload["identity"]["method_revision"] == LEGACY_R0_METHOD_REVISION


def test_import_report_has_stable_limitation_warnings() -> None:
    imported = convert_legacy_nyt(_parse_utf8(), project_id="synthetic-legacy-0007")
    codes = [message.code for message in imported.report.messages]
    assert codes[0] == "LIMITED_LEGACY_COMPATIBILITY"
    assert codes[1] == "LEGACY_VALUES_NOT_ALLOWABLES"
    assert "UNINTERPRETED_LEGACY_FLAG" in codes
    for message in imported.report.messages:
        assert message.severity in {"warning", "info"}
        limited = message.code == "LIMITED_LEGACY_COMPATIBILITY"
        assert "compatible" not in message.code.casefold() or limited
        assert message.code != "FULL_LEGACY_COMPATIBILITY"
        assert SENTINEL_NAME not in (message.field or "")
        assert SENTINEL_NAME not in (message.record_id or "")
    assert imported.report.method_id == LEGACY_R0_METHOD_ID
    assert imported.report.encoding == "utf-8"


def test_no_legacy_nyt_or_out_fixtures_in_source_or_tests() -> None:
    found: list[str] = []
    for base in (ROOT / "src" / "jointbution", ROOT / "tests"):
        for path in base.rglob("*"):
            if path.is_file() and path.suffix.lower() in {".nyt", ".out"}:
                found.append(path.relative_to(ROOT).as_posix())
    assert found == []
