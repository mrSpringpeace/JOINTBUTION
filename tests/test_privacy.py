"""Privacy scrub of the intended tree and negative detection cases."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _write_empty_denylist(scrub: ModuleType, path: Path) -> None:
    path.write_text(
        json.dumps(
            {
                "algorithm": scrub.DENYLIST_ALGORITHM,
                "hashes": [],
                "path_hashes": [],
            }
        ),
        encoding="utf-8",
    )


def _load_scrub() -> ModuleType:
    path = ROOT / "tools" / "scrub_repository.py"
    spec = importlib.util.spec_from_file_location("scrub_repository", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["scrub_repository"] = module
    spec.loader.exec_module(module)
    return module


def _kinds(findings: list[Any], kind: str) -> list[Any]:
    return [item for item in findings if item.kind == kind]


def test_repository_tree_is_clean() -> None:
    scrub = _load_scrub()
    findings = scrub.scan_tree(ROOT)
    assert findings == []


def test_http_urls_are_not_reported_as_windows_paths(tmp_path: Path) -> None:
    scrub = _load_scrub()
    sample = tmp_path / "links.md"
    sample.write_text(
        "see https://example.com/handbook and http://localhost/docs\n",
        encoding="utf-8",
    )
    assert scrub.scan_tree(tmp_path) == []


def test_workspace_pytest_basetemp_is_not_part_of_intended_tree(tmp_path: Path) -> None:
    scrub = _load_scrub()
    generated = tmp_path / ".pytest_basetemp_task" / "case"
    generated.mkdir(parents=True)
    (generated / "temporary.nytx").write_text("synthetic temporary output", encoding="utf-8")
    assert scrub.scan_tree(tmp_path) == []


def test_project_files_are_allowed_only_as_fixtures_and_examples(tmp_path: Path) -> None:
    scrub = _load_scrub()
    examples = tmp_path / "src" / "jointbution" / "examples"
    for folder in (examples, examples / "deeper", tmp_path / "examples"):
        folder.mkdir(parents=True)
        (folder / "one.joint").write_text("{}", encoding="utf-8")
    (examples / "old.nyt").write_text("{}", encoding="utf-8")
    (examples / "old.nytx").write_text("{}", encoding="utf-8")
    findings = _kinds(scrub.scan_tree(tmp_path), "PROTECTED_SOURCE")
    assert sorted(item.relative_path.replace("\\", "/") for item in findings) == [
        "examples/one.joint",
        "src/jointbution/examples/deeper/one.joint",
        "src/jointbution/examples/old.nyt",
        "src/jointbution/examples/old.nytx",
    ]


def test_detects_windows_absolute_path(tmp_path: Path) -> None:
    scrub = _load_scrub()
    payload = "C:" + chr(92) + "Users" + chr(92) + "nobody" + chr(92) + "notes.txt"
    sample = tmp_path / "leaky.md"
    sample.write_text("path=" + payload + "\n", encoding="utf-8")
    findings = scrub.scan_tree(tmp_path)
    assert _kinds(findings, "WINDOWS_PATH")


def test_detects_email_address(tmp_path: Path) -> None:
    scrub = _load_scrub()
    payload = "qa.synthetic" + chr(64) + "invalid.example"
    sample = tmp_path / "leaky.md"
    sample.write_text("contact=" + payload + "\n", encoding="utf-8")
    findings = scrub.scan_tree(tmp_path)
    assert _kinds(findings, "EMAIL")


def test_only_the_license_texts_may_hold_addresses(tmp_path: Path) -> None:
    scrub = _load_scrub()
    address = "author.synthetic" + chr(64) + "invalid.example"
    local_path = "C:" + chr(92) + "Users" + chr(92) + "nobody"
    (tmp_path / "docs").mkdir()
    for name in ("THIRD_PARTY_LICENSES.txt", "docs/THIRD_PARTY_LICENSES.txt"):
        (tmp_path / name).write_text(f"{address}\n{local_path}\n", encoding="utf-8")
    findings = scrub.scan_tree(tmp_path)
    assert [item.relative_path for item in _kinds(findings, "EMAIL")] == [
        "docs/THIRD_PARTY_LICENSES.txt"
    ]
    assert len(_kinds(findings, "WINDOWS_PATH")) == 2


def test_only_an_unchanged_listed_image_is_accepted(tmp_path: Path) -> None:
    scrub = _load_scrub()
    assets = tmp_path / "assets"
    assets.mkdir()
    image = b"\x89PNG synthetic image"
    record = {
        "sha256": hashlib.sha256(image).hexdigest(),
        "source": "synthetic",
        "license": "Apache-2.0",
    }
    names = (
        "listed.png",
        "listed.ico",
        "changed.png",
        "no_license.png",
        "unlisted.png",
        "unlisted.ico",
        "listed.pdf",
        "unlisted.pdf",
        "listed.zip",
    )
    for name in names:
        (assets / name).write_bytes(image)
    (assets / "changed.png").write_bytes(image + b"!")
    (tmp_path / "listed.png").write_bytes(image)
    manifest = {
        "assets/listed.png": record,
        "assets/listed.ico": record,
        "assets/changed.png": record,
        "assets/no_license.png": {**record, "license": ""},
        "assets/listed.pdf": record,
        "assets/listed.zip": record,
    }
    (assets / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    refused = [item.relative_path for item in _kinds(scrub.scan_tree(tmp_path), "BINARY")]
    assert refused == [
        "assets/changed.png",
        "assets/listed.zip",
        "assets/no_license.png",
        "assets/unlisted.ico",
        "assets/unlisted.pdf",
        "assets/unlisted.png",
        "listed.png",
    ]
    (assets / "manifest.json").unlink()
    refused = [item.relative_path for item in _kinds(scrub.scan_tree(tmp_path), "BINARY")]
    assert "assets/listed.png" in refused


def test_detects_protected_local_source_reference(tmp_path: Path) -> None:
    scrub = _load_scrub()
    token = "syntheticprotectedsourcepack"
    denylist = tmp_path / "denylist.json"
    denylist.write_text(
        json.dumps(
            {
                "algorithm": "sha256-nfkc-casefold",
                "hashes": [scrub.hash_token(token)],
                "path_hashes": [scrub.hash_token("protected-materials")],
            }
        ),
        encoding="utf-8",
    )
    notes = tmp_path / "notes.md"
    notes.write_text("source=" + token + "\n", encoding="utf-8")
    abs_nyt = "C:" + chr(92) + "protected-source" + chr(92) + "legacy.nyt"
    notes.write_text(notes.read_text(encoding="utf-8") + "ref=" + abs_nyt + "\n", encoding="utf-8")
    notes.write_text(
        notes.read_text(encoding="utf-8") + "link=../protected-materials/sample.txt\n",
        encoding="utf-8",
    )
    findings = scrub.scan_tree(tmp_path, denylist_path=denylist)
    protected = _kinds(findings, "PROTECTED_SOURCE")
    assert protected
    assert any("denylist" in item.detail.casefold() for item in protected)
    assert any("absolute path" in item.detail.casefold() for item in protected)
    assert any("protected local source directory" in item.detail.casefold() for item in protected)


def _scan_with_names(tmp_path: Path, names: tuple[str, ...], text: str) -> list[Any]:
    scrub = _load_scrub()
    denylist = tmp_path / "denylist.json"
    denylist.write_text(
        json.dumps(
            {
                "algorithm": scrub.DENYLIST_ALGORITHM,
                "hashes": [scrub.hash_token(name) for name in names],
                "path_hashes": [],
            }
        ),
        encoding="utf-8",
    )
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "notes.md").write_text(text, encoding="utf-8")
    findings: list[Any] = scrub.scan_tree(tree, denylist_path=denylist)
    return findings


@pytest.mark.parametrize(
    "text",
    [
        "Made by Zkouska.",
        "Zkouska_2024",
        "zkouska-projekt",
        "ZkouskaProjekt",
        "zkouska42",
        "someone (at) x.zkouska.test",
        "pan \u010cern\u00fd dnes",
        "pan C\u030cerny\u0301 dnes",
        "firma Alfa  Beta, dnes",
        "AB-12.345",
    ],
)
def test_listed_name_is_found_wherever_it_stands(tmp_path: Path, text: str) -> None:
    names = ("Zkouska", "\u010cern\u00fd", "Alfa Beta", "ab-12.345")
    assert _kinds(_scan_with_names(tmp_path, names, text), "PROTECTED_SOURCE")


@pytest.mark.parametrize("text", ["zkouskami", "alfa, beta", "alfa", "ab-12", "cerny"])
def test_other_words_are_not_reported(tmp_path: Path, text: str) -> None:
    names = ("Zkouska", "\u010cern\u00fd", "Alfa Beta", "ab-12.345")
    assert _scan_with_names(tmp_path, names, text) == []


def test_listed_name_in_the_name_of_an_unread_file_is_found(tmp_path: Path) -> None:
    scrub = _load_scrub()
    denylist = tmp_path / "denylist.json"
    denylist.write_text(
        json.dumps(
            {
                "algorithm": scrub.DENYLIST_ALGORITHM,
                "hashes": [scrub.hash_token("zkouska")],
                "path_hashes": [],
            }
        ),
        encoding="utf-8",
    )
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "Zkouska_vykres.dat").write_text("synthetic\n", encoding="utf-8")
    assert _kinds(scrub.scan_tree(tree, denylist_path=denylist), "PROTECTED_SOURCE")


def test_missing_denylist_fails_closed(tmp_path: Path) -> None:
    scrub = _load_scrub()
    missing = tmp_path / "missing-denylist.json"
    try:
        scrub.scan_tree(tmp_path, denylist_path=missing)
    except scrub.ScrubConfigError:
        return
    raise AssertionError("expected ScrubConfigError for a missing denylist")


def test_scrub_cli_requires_external_denylist(tmp_path: Path) -> None:
    scrub = _load_scrub()
    assert scrub.main([str(tmp_path)]) == 2


def test_scrub_cli_returns_nonzero_on_findings(tmp_path: Path) -> None:
    scrub = _load_scrub()
    denylist = tmp_path / "denylist.json"
    _write_empty_denylist(scrub, denylist)
    sample = tmp_path / "leaky.md"
    sample.write_text(
        "contact=" + "qa.synthetic" + chr(64) + "invalid.example" + "\n",
        encoding="utf-8",
    )
    assert scrub.main([str(tmp_path), "--denylist", str(denylist)]) == 1


def test_scrub_cli_accepts_clean_tree_with_external_denylist(tmp_path: Path) -> None:
    scrub = _load_scrub()
    denylist = tmp_path / "denylist.json"
    _write_empty_denylist(scrub, denylist)
    (tmp_path / "clean.md").write_text("synthetic text\n", encoding="utf-8")
    assert scrub.main([str(tmp_path), "--denylist", str(denylist)]) == 0


def test_public_release_scan_refuses_the_internal_rivet_method(tmp_path: Path) -> None:
    scrub = _load_scrub()
    marker = "company" + "_" + "rivet"
    (tmp_path / "clean.py").write_text("value = 1\n", encoding="utf-8")
    assert scrub.scan_internal_only(tmp_path) == []
    (tmp_path / "method.py").write_text(f"import {marker}\n", encoding="utf-8")
    (tmp_path / f"{marker}_table.json").write_text("{}\n", encoding="utf-8")
    found = scrub.scan_internal_only(tmp_path)
    assert [item.relative_path for item in found] == [f"{marker}_table.json", "method.py"]
    denylist = tmp_path.parent / "empty_denylist.json"
    _write_empty_denylist(scrub, denylist)
    arguments = [str(tmp_path), "--denylist", str(denylist)]
    # The internal repository may hold the method; a public copy may not.
    assert scrub.main(arguments) == 0
    assert scrub.main([*arguments, "--public-release"]) != 0
