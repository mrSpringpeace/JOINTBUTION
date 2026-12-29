"""The manuals name what the program has and the PDFs belong to the present texts."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
VALUE_CALL = re.compile(
    r"\b(val|rf)\((\"[^\"]+\"|[a-z0-9]+), \"([^\"]+)\"(?:, case: \"([^\"]+)\")?"
)
ALIAS = re.compile(r"#let ([a-z0-9]+) = \"([a-z0-9_]+)\"")


@pytest.fixture(scope="module")
def builder() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "build_manuals", ROOT / "tools" / "build_manuals.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def data(builder: ModuleType) -> dict[str, dict[str, dict[str, dict[str, float]]]]:
    return builder.facts()  # type: ignore[no-any-return]


def test_every_label_in_the_texts_is_in_the_catalog(builder: ModuleType, data: dict) -> None:
    used = builder.used_labels()
    assert len(used) > 80
    assert used <= set(data["labels"])


def test_every_number_in_the_texts_comes_from_a_run(data: dict) -> None:
    found = 0
    for path in sorted((ROOT / "manuals" / "src").glob("*.typ")):
        text = path.read_text(encoding="utf-8")
        aliases = dict(ALIAS.findall(text))
        for kind, run, quantity, case in VALUE_CALL.findall(text):
            name = run.strip('"') if run.startswith('"') else aliases.get(run)
            if name is None:  # The definition of the function in style.typ.
                continue
            sets = data["runs"][name]
            key = f"{quantity}.reserve_factor" if kind == "rf" else quantity
            assert key in (sets[case] if case else next(iter(sets.values()))), (path.name, key)
            found += 1
    assert found > 60


def test_the_pdfs_were_built_from_the_present_texts_and_numbers(
    builder: ModuleType, data: dict
) -> None:
    # Failing here means: run tools/build_manuals.py and look at the pages.
    manifest = json.loads((ROOT / "assets" / "manifest.json").read_text(encoding="utf-8"))
    digest = builder.source_digest(data)
    for name in builder.MANUALS.values():
        record = manifest[f"manuals/{name}"]
        assert record["sources_sha256"] == digest, name
        pdf = (ROOT / "manuals" / name).read_bytes()
        assert record["sha256"] == hashlib.sha256(pdf).hexdigest(), name


def test_comments_in_the_code_cite_chapters_the_theory_manual_has() -> None:
    text = (ROOT / "manuals" / "src" / "theory_manual.typ").read_text(encoding="utf-8")
    chapters = set(re.findall(r"^= (.+?)(?: <\w+>)?$", text, re.MULTILINE))
    cited = set()
    for folder in ("src", "tests"):
        for path in (ROOT / folder).rglob("*.py"):
            code = re.sub(r"\s*\n\s*#?\s*", " ", path.read_text(encoding="utf-8"))
            cited.update(re.findall(r"Theory Manual, chapter ([A-Z][a-z]+(?: [a-z]+)?)", code))
    assert cited
    for name in cited:
        assert any(name.startswith(chapter) for chapter in chapters), name
