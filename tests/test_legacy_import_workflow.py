"""Qt-free desktop legacy-import workflow: encodings, identity, privacy, errors."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

import jointbution.gui.legacy_import as legacy_import_module
from jointbution.core import LEGACY_R0_METHOD_ID, LEGACY_R0_METHOD_REVISION, Provenance
from jointbution.gui.legacy_import import (
    IDENTICAL_SOURCE_TARGET,
    LegacyImportMessageCount,
    LegacyImportRequest,
    LegacyImportSummary,
    LegacyImportWorkflowError,
    format_legacy_import_report,
    run_legacy_import,
)
from jointbution.i18n import translate
from jointbution.io import SCHEMA_VERSION, load_nytx
from jointbution.io.errors import (
    InvalidTargetError,
    LegacyNytConversionError,
    LegacyNytDecodeError,
    LegacyNytParseError,
    LegacyNytSuffixError,
)
from test_legacy_nyt import (
    CZECH_TITLE,
    SANITY_LINES,
    SENTINEL_NAME,
    SENTINEL_USER,
    _collect_strings,
    _join,
    _sanity_bytes,
    _with_title,
)

PROJECT_ID = "synthetic-legacy-0011"
EXPECTED_MESSAGE_COUNTS = (
    LegacyImportMessageCount("LIMITED_LEGACY_COMPATIBILITY", 1),
    LegacyImportMessageCount("LEGACY_VALUES_NOT_ALLOWABLES", 1),
    LegacyImportMessageCount("UNINTERPRETED_LEGACY_FLAG", 2),
)
SENTINEL_TITLE = "SENTINEL_LEGACY_TITLE_QZX"
SENTINEL_TOKEN = "SENTINEL_RAW_TOKEN_QQQ"


def _en(key: str, **values: object) -> str:
    return translate("en", key, **values)


def _request(
    source: Path,
    target: Path,
    *,
    encoding: str = "utf-8",
    project_id: str = PROJECT_ID,
    project_name: str | None = None,
) -> LegacyImportRequest:
    return LegacyImportRequest(
        source=source,
        target=target,
        project_id=project_id,
        encoding=encoding,
        project_name=project_name,
    )


@pytest.mark.parametrize("encoding", ["cp1250", "cp852", "utf-8"])
def test_workflow_imports_each_encoding_and_preserves_source_bytes(
    tmp_path: Path, encoding: str
) -> None:
    source = tmp_path / f"synthetic-{encoding}.nyt"
    payload = _with_title(CZECH_TITLE, encoding)
    source.write_bytes(payload)
    target = tmp_path / f"imported-{encoding}.nytx"
    outcome = run_legacy_import(_request(source, target, encoding=encoding))
    assert source.read_bytes() == payload
    assert source.exists()
    assert source.is_file()
    assert target.is_file()
    loaded = load_nytx(target)
    envelope = json.loads(target.read_text(encoding="utf-8"))
    assert envelope["schema_version"] == SCHEMA_VERSION == 12
    assert loaded == outcome.document
    assert len(loaded.analysis_input.fasteners) == 2
    assert len(loaded.analysis_input.forces) == 1
    assert len(loaded.analysis_input.free_moments) == 1
    assert loaded.analysis_settings.method_id == LEGACY_R0_METHOD_ID
    assert loaded.analysis_settings.method_revision == LEGACY_R0_METHOD_REVISION
    assert outcome.summary.encoding == encoding
    assert outcome.summary.fastener_count == 2
    assert outcome.summary.force_count == 1
    assert outcome.summary.free_moment_count == 1
    assert outcome.summary.method_id == LEGACY_R0_METHOD_ID
    assert outcome.summary.method_revision == LEGACY_R0_METHOD_REVISION
    assert outcome.summary.message_counts == EXPECTED_MESSAGE_COUNTS


def test_identical_source_target_fails_before_importer_or_save(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "same.nyt"
    original = _sanity_bytes("utf-8")
    source.write_bytes(original)

    def boom(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("importer or saver must not run for identical paths")

    monkeypatch.setattr(legacy_import_module, "import_legacy_nyt", boom)
    monkeypatch.setattr(legacy_import_module, "save_nytx", boom)
    with pytest.raises(LegacyImportWorkflowError) as exc_info:
        run_legacy_import(_request(source, source))
    assert exc_info.value.code == IDENTICAL_SOURCE_TARGET
    assert str(source) not in str(exc_info.value)
    assert source.read_bytes() == original

    dotted = source.parent / "." / source.name
    with pytest.raises(LegacyImportWorkflowError) as dotted_info:
        run_legacy_import(_request(source, dotted))
    assert dotted_info.value.code == IDENTICAL_SOURCE_TARGET
    assert source.read_bytes() == original


def test_wrong_suffix_decode_parse_conversion_and_unwritable_keep_named_errors(
    tmp_path: Path,
) -> None:
    payload = _sanity_bytes("utf-8")
    nyt_source = tmp_path / "synthetic.nyt"
    nyt_source.write_bytes(payload)

    wrong_source = tmp_path / "synthetic.nytx"
    wrong_source.write_bytes(payload)
    with pytest.raises(LegacyNytSuffixError) as suffix_info:
        run_legacy_import(_request(wrong_source, tmp_path / "from-nytx.nytx"))
    assert suffix_info.value.code == "INVALID_SOURCE_SUFFIX"
    assert wrong_source.read_bytes() == payload
    assert nyt_source.read_bytes() == payload
    assert not (tmp_path / "from-nytx.nytx").exists()

    json_target = tmp_path / "model.json"
    json_target.write_bytes(b"keep-json")
    with pytest.raises(InvalidTargetError) as target_info:
        run_legacy_import(_request(nyt_source, json_target))
    assert target_info.value.code == "INVALID_TARGET_SUFFIX"
    assert nyt_source.read_bytes() == payload
    assert json_target.read_bytes() == b"keep-json"

    encoded = _with_title(CZECH_TITLE, "cp1250")
    decode_source = tmp_path / "cp1250.nyt"
    decode_source.write_bytes(encoded)
    with pytest.raises(LegacyNytDecodeError) as decode_info:
        run_legacy_import(_request(decode_source, tmp_path / "decoded.nytx", encoding="utf-8"))
    assert decode_info.value.code == "INVALID_ENCODING"
    assert decode_source.read_bytes() == encoded
    assert not (tmp_path / "decoded.nytx").exists()

    parse_source = tmp_path / "broken.nyt"
    parse_payload = f"{SENTINEL_TOKEN}\nnot-a-count\n".encode()
    parse_source.write_bytes(parse_payload)
    with pytest.raises(LegacyNytParseError) as parse_info:
        run_legacy_import(_request(parse_source, tmp_path / "parsed.nytx"))
    assert parse_info.value.code != ""
    assert parse_source.read_bytes() == parse_payload
    assert not (tmp_path / "parsed.nytx").exists()

    blank_title = _join(("", *SANITY_LINES[1:])).encode("utf-8")
    conversion_source = tmp_path / "blank-title.nyt"
    conversion_source.write_bytes(blank_title)
    with pytest.raises(LegacyNytConversionError) as conversion_info:
        run_legacy_import(_request(conversion_source, tmp_path / "converted.nytx"))
    assert conversion_info.value.code == "EMPTY_PROJECT_NAME"
    assert conversion_source.read_bytes() == blank_title
    assert not (tmp_path / "converted.nytx").exists()

    parent = tmp_path / "SENTINEL_PARENT_FILE_XYZ"
    parent.write_bytes(b"not-a-directory")
    unwritable = parent / "imported.nytx"
    with pytest.raises(OSError):
        run_legacy_import(_request(nyt_source, unwritable))
    assert nyt_source.read_bytes() == payload
    assert parent.read_bytes() == b"not-a-directory"


def test_summary_and_report_are_path_free_and_group_repeated_flags(tmp_path: Path) -> None:
    source = tmp_path / SENTINEL_NAME
    payload = _with_title(SENTINEL_TITLE, "utf-8")
    source.write_bytes(payload)
    target = tmp_path / "SENTINEL_TARGET_FILE_XYZ.nytx"
    outcome = run_legacy_import(_request(source, target, project_name="Imported synthetic"))
    digest = hashlib.sha256(payload).hexdigest()
    report_text = format_legacy_import_report(outcome.summary, _en)
    combined = "\n".join(
        [
            *_collect_strings(outcome.summary),
            report_text,
        ]
    )
    assert SENTINEL_NAME not in combined
    assert SENTINEL_TITLE not in combined
    assert SENTINEL_USER not in combined
    assert SENTINEL_TOKEN not in combined
    assert str(source) not in combined
    assert str(target) not in combined
    assert target.name not in combined
    assert digest not in combined
    assert "raw_flag" not in combined
    assert "F001" not in combined
    assert "L001" not in combined
    assert set(LegacyImportSummary.__dataclass_fields__) == {
        "encoding",
        "fastener_count",
        "force_count",
        "free_moment_count",
        "method_id",
        "method_revision",
        "message_counts",
    }
    assert set(LegacyImportMessageCount.__dataclass_fields__) == {"code", "count"}
    assert outcome.summary.message_counts == EXPECTED_MESSAGE_COUNTS
    assert outcome.summary.message_counts[2].code == "UNINTERPRETED_LEGACY_FLAG"
    assert outcome.summary.message_counts[2].count == 2
    assert "UNINTERPRETED_LEGACY_FLAG (2)" in report_text
    assert "Encoding: utf-8" in report_text
    assert "Fasteners: 2" in report_text
    assert "Forces: 1" in report_text
    assert "Free moments: 1" in report_text
    assert f"Method: {LEGACY_R0_METHOD_ID} {LEGACY_R0_METHOD_REVISION}" in report_text
    unknown = LegacyImportSummary(
        encoding="utf-8",
        fastener_count=0,
        force_count=0,
        free_moment_count=0,
        method_id=LEGACY_R0_METHOD_ID,
        method_revision=LEGACY_R0_METHOD_REVISION,
        message_counts=(LegacyImportMessageCount("FUTURE_WARNING_CODE", 1),),
    )
    unknown_text = format_legacy_import_report(unknown, _en)
    assert "FUTURE_WARNING_CODE" in unknown_text
    assert "No localized explanation is available for this code." in unknown_text
    assert source.read_bytes() == payload


def test_explicit_project_name_is_stored_and_source_is_not_deleted(tmp_path: Path) -> None:
    source = tmp_path / "named.nyt"
    payload = _sanity_bytes("utf-8")
    source.write_bytes(payload)
    target = tmp_path / "named.nytx"
    outcome = run_legacy_import(
        _request(source, target, project_name="Named imported joint")
    )
    assert source.exists()
    assert source.read_bytes() == payload
    assert outcome.document.project.name == "Named imported joint"
    assert outcome.document.project.project_id == PROJECT_ID
    for fastener in outcome.document.analysis_input.fasteners:
        assert fastener.x.provenance is Provenance.IMPORTED_LEGACY
    assert outcome.document.legacy_import is not None
