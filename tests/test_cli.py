"""CLI version and validate commands."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

SYNTHETIC = Path(__file__).resolve().parent / "fixtures" / "synthetic"
_SANITY_NYT = "\n".join(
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


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "jointbution", *args],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _run_bytes(*args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, "-m", "jointbution", *args],
        check=False,
        capture_output=True,
    )


def test_version_prints_authoritative_value() -> None:
    from jointbution import __version__

    result = _run("--version")
    assert result.returncode == 0
    assert result.stdout.strip() == __version__
    assert result.stdout.strip() == "2.42"
    assert result.stdout.count("\n") == 1


def test_validate_accepts_synthetic_project() -> None:
    result = _run("validate", str(SYNTHETIC / "minimal_valid.nytx"))
    assert result.returncode == 0
    assert result.stdout.strip() == "OK"
    assert result.stderr == ""


def test_validate_rejects_invalid_json() -> None:
    result = _run("validate", str(SYNTHETIC / "invalid_json.nytx"))
    assert result.returncode == 2
    assert "INVALID_JSON:" in result.stderr


def test_validate_rejects_wrong_format() -> None:
    result = _run("validate", str(SYNTHETIC / "wrong_format.nytx"))
    assert result.returncode == 3
    assert "INVALID_FORMAT:" in result.stderr


def test_validate_rejects_future_schema() -> None:
    result = _run("validate", str(SYNTHETIC / "future_schema.nytx"))
    assert result.returncode == 4
    assert "UNSUPPORTED_SCHEMA_VERSION:" in result.stderr


def test_validate_missing_file(tmp_path: Path) -> None:
    result = _run("validate", str(tmp_path / "missing.nytx"))
    assert result.returncode == 1
    assert "FILE_NOT_FOUND:" in result.stderr


def test_solve_prints_deterministic_structured_result() -> None:
    path = SYNTHETIC / "minimal_valid.nytx"
    first = _run("solve", str(path))
    second = _run("solve", str(path))
    assert first.returncode == 0
    assert first.stderr == ""
    assert first.stdout == second.stdout
    assert first.stdout.endswith("\n")
    payload = json.loads(first.stdout)
    assert list(payload) == [
        "format",
        "schema_version",
        "application_version",
        "bundle_hash",
        "identity",
        "result",
    ]
    assert payload["format"] == "jointbution.result"
    assert payload["schema_version"] == 2
    assert len(payload["bundle_hash"]) == 64
    identity = payload["identity"]
    assert identity["project_id"] == "synthetic-project-0001"
    assert identity["input_revision"] == 0
    assert len(identity["input_hash"]) == 64
    assert identity["method_id"] == "r0"
    assert identity["method_revision"] == "0.1"
    result_payload = payload["result"]
    assert [item["fastener_id"] for item in result_payload["fasteners"]] == [
        "F1",
        "F2",
        "F3",
        "F4",
    ]
    assert [item["qx_n"] for item in result_payload["fasteners"]] == [2500.0] * 4
    assert all(item["qy_n"] == 0.0 for item in result_payload["fasteners"])
    assert str(path) not in first.stdout
    assert "-0.0" not in first.stdout


def test_solve_unknown_method_returns_exit_five(tmp_path: Path) -> None:
    payload = json.loads((SYNTHETIC / "minimal_valid.nytx").read_text(encoding="utf-8"))
    payload["analysis_settings"]["method_revision"] = "9.9"
    path = tmp_path / "unsupported.nytx"
    path.write_text(json.dumps(payload), encoding="utf-8")
    result = _run("solve", str(path))
    assert result.returncode == 5
    assert result.stdout == ""
    assert "UNSUPPORTED_METHOD:" in result.stderr
    assert "Traceback" not in result.stderr


def test_validate_language_cs_prints_czech_ok() -> None:
    result = _run("--language", "cs", "validate", str(SYNTHETIC / "minimal_valid.nytx"))
    assert result.returncode == 0
    assert result.stdout.strip() == "V pořádku"
    assert result.stdout.strip() != "OK"
    assert result.stderr == ""


def test_validate_language_en_matches_default_ok() -> None:
    default = _run("validate", str(SYNTHETIC / "minimal_valid.nytx"))
    english = _run("--language", "en", "validate", str(SYNTHETIC / "minimal_valid.nytx"))
    assert default.returncode == 0
    assert english.returncode == 0
    assert default.stdout == english.stdout
    assert default.stdout.strip() == "OK"


def test_help_uses_explicit_czech_catalog() -> None:
    result = _run("--language", "cs", "--help")
    assert result.returncode == 0
    assert "Bezobslužné nástroje JOINTBUTION." in result.stdout
    assert "Jazyk uživatelského rozhraní." in result.stdout
    assert "JOINTBUTION headless tools." not in result.stdout


def test_unknown_language_is_rejected_by_parser() -> None:
    result = _run("--language", "de", "validate", str(SYNTHETIC / "minimal_valid.nytx"))
    assert result.returncode == 2
    assert result.stdout == ""
    assert "invalid choice" in result.stderr


def test_validate_missing_file_keeps_error_code_in_both_languages(tmp_path: Path) -> None:
    missing = str(tmp_path / "missing.nytx")
    english = _run("validate", missing)
    czech = _run("--language", "cs", "validate", missing)
    assert english.returncode == 1
    assert czech.returncode == 1
    english_code, english_human = english.stderr.split(":", 1)
    czech_code, czech_human = czech.stderr.split(":", 1)
    assert english_code == "FILE_NOT_FOUND"
    assert czech_code == "FILE_NOT_FOUND"
    assert english.stderr.startswith("FILE_NOT_FOUND:")
    assert czech.stderr.startswith("FILE_NOT_FOUND:")
    assert "does not exist" in english_human
    assert "neexistuje" in czech_human
    assert "FILE_NOT_FOUND" not in czech_human
    assert english.stderr != czech.stderr


def test_solve_language_does_not_change_json_or_input_hash() -> None:
    path = str(SYNTHETIC / "minimal_valid.nytx")
    default = _run_bytes("solve", path)
    english = _run_bytes("--language", "en", "solve", path)
    czech = _run_bytes("--language", "cs", "solve", path)
    assert default.returncode == 0
    assert english.returncode == 0
    assert czech.returncode == 0
    assert default.stdout == english.stdout
    assert english.stdout == czech.stdout
    payload_en = json.loads(english.stdout.decode("utf-8"))
    payload_cs = json.loads(czech.stdout.decode("utf-8"))
    assert payload_en["identity"]["input_hash"] == payload_cs["identity"]["input_hash"]
    assert len(payload_en["identity"]["input_hash"]) == 64
    assert payload_en["bundle_hash"] == payload_cs["bundle_hash"]


def test_import_nyt_writes_nytx_and_does_not_change_source(tmp_path: Path) -> None:
    source = tmp_path / "SENTINEL_LEAK_FILE_NAME_XYZ.nyt"
    original = _SANITY_NYT.encode("utf-8")
    source.write_bytes(original)
    target = tmp_path / "imported.nytx"
    result = _run(
        "import-nyt",
        str(source),
        "--output",
        str(target),
        "--project-id",
        "synthetic-legacy-0007",
        "--encoding",
        "utf-8",
    )
    assert result.returncode == 0
    assert result.stderr == ""
    assert source.read_bytes() == original
    assert target.is_file()
    assert target.suffix == ".nytx"
    assert "Imported 2 fasteners, 1 forces and 1 free moments." in result.stdout
    assert "Synthetic legacy joint" not in result.stdout
    assert "SENTINEL_LEAK_FILE_NAME_XYZ.nyt" not in result.stdout
    assert "SENTINEL_LEAK_FILE_NAME_XYZ.nyt" not in result.stderr
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["analysis_settings"]["method_id"] == "legacy_spoj_sample_area_v1"
    assert payload["analysis_settings"]["method_revision"] == "0.1"
    assert payload["legacy_import"]["fasteners"][0]["raw_flag"] == "X"


def test_import_nyt_language_changes_summary_not_saved_bytes(tmp_path: Path) -> None:
    source = tmp_path / "synthetic.nyt"
    source.write_bytes(_SANITY_NYT.encode("utf-8"))
    english_target = tmp_path / "en.nytx"
    czech_target = tmp_path / "cs.nytx"
    english = _run(
        "import-nyt",
        str(source),
        "--output",
        str(english_target),
        "--project-id",
        "synthetic-legacy-0007",
        "--encoding",
        "utf-8",
    )
    czech = _run(
        "--language",
        "cs",
        "import-nyt",
        str(source),
        "--output",
        str(czech_target),
        "--project-id",
        "synthetic-legacy-0007",
        "--encoding",
        "utf-8",
    )
    assert english.returncode == 0
    assert czech.returncode == 0
    assert english.stdout != czech.stdout
    assert "Imported" in english.stdout
    assert "Importováno" in czech.stdout
    assert english_target.read_bytes() == czech_target.read_bytes()
    assert b"legacy_spoj_sample_area_v1" in english_target.read_bytes()
    assert b"cli.import_nyt.ok" not in english_target.read_bytes()


def test_import_nyt_rejects_nyt_output_same_path_and_bad_suffix(tmp_path: Path) -> None:
    source = tmp_path / "synthetic.nyt"
    original = _SANITY_NYT.encode("utf-8")
    source.write_bytes(original)
    nyt_target = tmp_path / "other.nyt"
    nyt_target.write_bytes(b"keep-target")
    nyt_out = _run(
        "import-nyt",
        str(source),
        "--output",
        str(nyt_target),
        "--project-id",
        "synthetic-legacy-0007",
        "--encoding",
        "utf-8",
    )
    assert nyt_out.returncode != 0
    assert source.read_bytes() == original
    assert nyt_target.read_bytes() == b"keep-target"
    assert "NYT_OVERWRITE_REFUSED" in nyt_out.stderr

    same = _run(
        "import-nyt",
        str(source),
        "--output",
        str(source),
        "--project-id",
        "synthetic-legacy-0007",
        "--encoding",
        "utf-8",
    )
    assert same.returncode != 0
    assert source.read_bytes() == original
    assert "IDENTICAL_SOURCE_TARGET" in same.stderr
    assert "synthetic.nyt" not in same.stderr

    json_target = tmp_path / "model.json"
    json_target.write_bytes(b"keep-json")
    bad_suffix = _run(
        "import-nyt",
        str(source),
        "--output",
        str(json_target),
        "--project-id",
        "synthetic-legacy-0007",
        "--encoding",
        "utf-8",
    )
    assert bad_suffix.returncode != 0
    assert source.read_bytes() == original
    assert json_target.read_bytes() == b"keep-json"
    assert "INVALID_TARGET_SUFFIX" in bad_suffix.stderr


def test_import_nyt_unwritable_target_is_coded_and_path_free(tmp_path: Path) -> None:
    source = tmp_path / "synthetic.nyt"
    original = _SANITY_NYT.encode("utf-8")
    source.write_bytes(original)
    sentinel = "SENTINEL_PARENT_FILE_XYZ"
    parent = tmp_path / sentinel
    parent.write_bytes(b"not-a-directory")
    target = parent / "imported.nytx"
    result = _run(
        "import-nyt",
        str(source),
        "--output",
        str(target),
        "--project-id",
        "synthetic-legacy-0007",
        "--encoding",
        "utf-8",
    )
    czech = _run(
        "--language",
        "cs",
        "import-nyt",
        str(source),
        "--output",
        str(target),
        "--project-id",
        "synthetic-legacy-0007",
        "--encoding",
        "utf-8",
    )
    assert result.returncode != 0
    assert czech.returncode != 0
    assert result.stdout == ""
    assert result.stderr.startswith("UNWRITABLE_TARGET:")
    assert czech.stderr.startswith("UNWRITABLE_TARGET:")
    assert "Cannot write the target file." in result.stderr
    assert "Cílový soubor nelze zapsat." in czech.stderr
    assert "Traceback" not in result.stderr
    assert "Traceback" not in czech.stderr
    assert sentinel not in result.stderr
    assert sentinel not in czech.stderr
    assert str(target) not in result.stderr
    assert str(parent) not in result.stderr
    assert source.read_bytes() == original
    assert not target.exists()


def test_import_nyt_then_solve_keeps_legacy_method(tmp_path: Path) -> None:
    source = tmp_path / "synthetic.nyt"
    source.write_text(_SANITY_NYT, encoding="utf-8")
    target = tmp_path / "imported.nytx"
    imported = _run(
        "import-nyt",
        str(source),
        "--output",
        str(target),
        "--project-id",
        "synthetic-legacy-0007",
        "--encoding",
        "utf-8",
    )
    assert imported.returncode == 0
    solved = _run("solve", str(target))
    assert solved.returncode == 0
    payload = json.loads(solved.stdout)
    assert payload["identity"]["method_id"] == "legacy_spoj_sample_area_v1"
    assert payload["identity"]["method_revision"] == "0.1"


def test_validate_and_solve_route_r1_scalar_stiffness(tmp_path: Path) -> None:
    from conftest import make_r1_a01_document
    from jointbution.io.project_json import dumps_nytx

    path = tmp_path / "r1-a01.nytx"
    path.write_text(dumps_nytx(make_r1_a01_document()), encoding="utf-8")
    validated = _run("validate", str(path))
    assert validated.returncode == 0
    assert validated.stdout.strip() == "OK"
    solved = _run("solve", str(path))
    assert solved.returncode == 0
    assert solved.stderr == ""
    payload = json.loads(solved.stdout)
    assert payload["schema_version"] == 2
    assert payload["identity"]["method_id"] == "r1_scalar_stiffness"
    assert payload["identity"]["method_revision"] == "0.1"
    assert payload["result"]["kind"] == "scalar_stiffness_group"
    assert payload["result"]["displacement"]["ux_at_stiffness_center_mm"] == 2.5
    assert [item["qx_n"] for item in payload["result"]["fasteners"]] == [2500.0] * 4


def test_validate_rejects_wrong_quantity_dimension(tmp_path: Path) -> None:
    payload = json.loads((SYNTHETIC / "minimal_valid.nytx").read_text(encoding="utf-8"))
    payload["analysis_input"]["fasteners"][0]["x"]["unit"] = "N"
    path = tmp_path / "wrong-dimension.nytx"
    path.write_text(json.dumps(payload), encoding="utf-8")
    result = _run("validate", str(path))
    assert result.returncode == 1
    assert result.stdout == ""
    assert "INVALID_DIMENSION:" in result.stderr


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _synthetic_library_text() -> str:
    from jointbution.io import dumps_allowable_library
    from test_allowable_library_io import _allowable

    return dumps_allowable_library(
        "synthetic-controlled-library",
        "r1",
        (_allowable(),),
    )


def test_import_library_embeds_snapshot_without_changing_inputs(tmp_path: Path) -> None:
    from jointbution.io import load_nytx

    source = tmp_path / "SENTINEL_LEAK_FILE_NAME_XYZ.nytx"
    library = tmp_path / "SENTINEL_LIBRARY_LEAK_XYZ.json"
    source.write_bytes((SYNTHETIC / "minimal_valid.nytx").read_bytes())
    library.write_text(_synthetic_library_text(), encoding="utf-8")
    source_hash = _sha256(source)
    library_hash = _sha256(library)
    target = tmp_path / "imported.nytx"
    result = _run(
        "import-library",
        str(source),
        str(library),
        "--output",
        str(target),
        "--snapshot-id",
        "synthetic-snapshot",
    )
    assert result.returncode == 0
    assert result.stderr == ""
    assert _sha256(source) == source_hash
    assert _sha256(library) == library_hash
    assert "SENTINEL_LEAK_FILE_NAME_XYZ" not in result.stdout
    assert "SENTINEL_LIBRARY_LEAK_XYZ" not in result.stdout
    assert "Embedded 1 allowables from library synthetic-controlled-library revision r1." in (
        result.stdout
    )
    document = load_nytx(target)
    assert document.input_revision == 1
    snapshot = document.embedded_library_snapshots[0]
    assert snapshot.snapshot_id == "synthetic-snapshot"
    assert snapshot.library_id == "synthetic-controlled-library"
    assert snapshot.library_revision == "r1"
    assert len(snapshot.allowables) == 1


def test_import_library_language_changes_summary_not_saved_bytes(tmp_path: Path) -> None:
    source = tmp_path / "SENTINEL_LEAK_FILE_NAME_XYZ.nytx"
    library = tmp_path / "SENTINEL_LIBRARY_LEAK_XYZ.json"
    source.write_bytes((SYNTHETIC / "minimal_valid.nytx").read_bytes())
    library.write_text(_synthetic_library_text(), encoding="utf-8")
    english_target = tmp_path / "en.nytx"
    czech_target = tmp_path / "cs.nytx"
    english = _run(
        "import-library",
        str(source),
        str(library),
        "--output",
        str(english_target),
        "--snapshot-id",
        "synthetic-snapshot",
    )
    czech = _run(
        "--language",
        "cs",
        "import-library",
        str(source),
        str(library),
        "--output",
        str(czech_target),
        "--snapshot-id",
        "synthetic-snapshot",
    )
    assert english.returncode == 0
    assert czech.returncode == 0
    assert english.stdout != czech.stdout
    assert "Embedded" in english.stdout
    assert "Vloženo" in czech.stdout
    assert "SENTINEL_LEAK_FILE_NAME_XYZ" not in english.stdout
    assert "SENTINEL_LEAK_FILE_NAME_XYZ" not in czech.stdout
    assert "SENTINEL_LIBRARY_LEAK_XYZ" not in english.stdout
    assert "SENTINEL_LIBRARY_LEAK_XYZ" not in czech.stdout
    assert english_target.read_bytes() == czech_target.read_bytes()


def test_import_library_rejects_identical_target_and_hash_mismatch(tmp_path: Path) -> None:
    source = tmp_path / "SENTINEL_LEAK_FILE_NAME_XYZ.nytx"
    library = tmp_path / "library.json"
    original = (SYNTHETIC / "minimal_valid.nytx").read_bytes()
    source.write_bytes(original)
    library.write_text(_synthetic_library_text(), encoding="utf-8")
    same = _run(
        "import-library",
        str(source),
        str(library),
        "--output",
        str(source),
        "--snapshot-id",
        "synthetic-snapshot",
    )
    assert same.returncode != 0
    assert "IDENTICAL_SOURCE_TARGET" in same.stderr
    assert "SENTINEL_LEAK_FILE_NAME_XYZ" not in same.stderr
    assert source.read_bytes() == original

    payload = json.loads(library.read_text(encoding="utf-8"))
    payload["allowables"][0]["value"]["value"] = 101.0
    library.write_text(json.dumps(payload), encoding="utf-8")
    source_hash = _sha256(source)
    library_hash = _sha256(library)
    target = tmp_path / "rejected.nytx"
    rejected = _run(
        "import-library",
        str(source),
        str(library),
        "--output",
        str(target),
        "--snapshot-id",
        "synthetic-snapshot",
    )
    assert rejected.returncode != 0
    assert rejected.stdout == ""
    assert "LIBRARY_HASH_MISMATCH" in rejected.stderr
    assert "SENTINEL_LEAK_FILE_NAME_XYZ" not in rejected.stderr
    assert not target.exists()
    assert _sha256(source) == source_hash
    assert _sha256(library) == library_hash
