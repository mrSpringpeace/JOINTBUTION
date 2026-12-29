"""The license file must name every library that ships, in the pinned version."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LICENSES = ROOT / "THIRD_PARTY_LICENSES.txt"
SHIPPED = (
    "numpy",
    "pint",
    "flexcache",
    "flexparser",
    "platformdirs",
    "typing_extensions",
)


def test_shipped_libraries_are_listed_in_the_pinned_version() -> None:
    lock = (ROOT / "requirements-lock.txt").read_text(encoding="utf-8").lower()
    pins = dict(re.findall(r"^([\w.-]+)==([\w.]+)", lock, flags=re.MULTILINE))
    listed = LICENSES.read_text(encoding="utf-8").split("=" * 78)[0].lower().splitlines()
    for name in SHIPPED:
        assert any(line.startswith(name) and pins[name] in line for line in listed), name
    assert any(line.startswith("qt ") and pins["pyside6"] in line for line in listed)
    assert any(line.startswith("pyside6 ") and pins["pyside6"] in line for line in listed)


def test_license_texts_are_included() -> None:
    text = LICENSES.read_text(encoding="utf-8")
    assert "GNU LESSER GENERAL PUBLIC LICENSE\n                       Version 3" in text
    assert "GNU GENERAL PUBLIC LICENSE\n                       Version 3" in text
    assert "Apache License" in (ROOT / "LICENSE").read_text(encoding="utf-8")
