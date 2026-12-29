"""Catalog agreement, named placeholders, and package-data availability."""

from __future__ import annotations

import json
from importlib import resources
from pathlib import Path

import pytest

import jointbution.i18n.service as i18n_service
from jointbution.i18n import (
    InvalidCatalogError,
    MissingMessageKeyError,
    MissingTranslationArgumentError,
    UnexpectedTranslationArgumentError,
    UnknownLocaleError,
    load_catalogs,
    translate,
    validate_catalogs,
)


def test_shipped_catalogs_agree_on_keys_and_placeholders() -> None:
    catalogs = load_catalogs()
    validate_catalogs(catalogs)
    assert set(catalogs) == {"en", "cs"}
    assert set(catalogs["en"]) == set(catalogs["cs"])
    assert catalogs["en"]["cli.validate.ok"] == "OK"
    assert catalogs["cs"]["cli.validate.ok"] == "V pořádku"
    assert catalogs["en"]["cli.import_nyt.ok"] != catalogs["cs"]["cli.import_nyt.ok"]
    unwritable_en = catalogs["en"]["cli.import_nyt.error.unwritable_target"]
    unwritable_cs = catalogs["cs"]["cli.import_nyt.error.unwritable_target"]
    assert unwritable_en != unwritable_cs
    for locale in ("en", "cs"):
        template = catalogs[locale]["cli.import_nyt.ok"]
        assert "{fastener_count}" in template
        assert "{force_count}" in template
        assert "{moment_count}" in template


def test_catalogs_reject_missing_key() -> None:
    with pytest.raises(InvalidCatalogError):
        validate_catalogs(
            {
                "en": {"cli.validate.ok": "OK", "cli.extra": "extra"},
                "cs": {"cli.validate.ok": "V pořádku"},
            }
        )


def test_catalogs_reject_extra_key() -> None:
    with pytest.raises(InvalidCatalogError):
        validate_catalogs(
            {
                "en": {"cli.validate.ok": "OK"},
                "cs": {"cli.validate.ok": "V pořádku", "cli.extra": "navíc"},
            }
        )


def test_catalogs_reject_placeholder_mismatch() -> None:
    with pytest.raises(InvalidCatalogError):
        validate_catalogs(
            {
                "en": {"cli.error.file_not_found": "Project file {path} does not exist."},
                "cs": {"cli.error.file_not_found": "Projektový soubor neexistuje."},
            }
        )


@pytest.mark.parametrize(
    "template",
    ["value {}", "value {0}", "value {name.attr}", "value {name[0]}"],
)
def test_catalogs_reject_non_simple_placeholders(template: str) -> None:
    with pytest.raises(InvalidCatalogError):
        validate_catalogs({"en": {"k": template}, "cs": {"k": template}})


def test_translate_rejects_unknown_locale() -> None:
    with pytest.raises(UnknownLocaleError):
        translate("de", "cli.validate.ok")


def test_translate_rejects_missing_key() -> None:
    with pytest.raises(MissingMessageKeyError):
        translate("en", "cli.does.not.exist")


def test_translate_rejects_missing_argument() -> None:
    with pytest.raises(MissingTranslationArgumentError):
        translate("en", "cli.error.file_not_found")


def test_translate_rejects_unexpected_argument() -> None:
    with pytest.raises(UnexpectedTranslationArgumentError):
        translate("en", "cli.validate.ok", extra="x")


def test_translate_rejects_extra_argument_when_placeholder_is_present() -> None:
    with pytest.raises(UnexpectedTranslationArgumentError):
        translate("en", "cli.error.file_not_found", path="missing.nytx", extra="x")


def test_translate_fills_named_placeholders() -> None:
    assert (
        translate("en", "cli.error.file_not_found", path="missing.nytx")
        == "Project file missing.nytx does not exist."
    )
    assert (
        translate("cs", "cli.error.file_not_found", path="missing.nytx")
        == "Projektový soubor missing.nytx neexistuje."
    )


def test_catalogs_are_available_as_package_data() -> None:
    package = resources.files("jointbution.i18n")
    for name in ("en.json", "cs.json"):
        target = package.joinpath("locales", name)
        assert target.is_file(), name
        payload = json.loads(target.read_text(encoding="utf-8"))
        assert isinstance(payload, dict)
        assert payload


def test_gui_action_and_status_strings_differ_between_locales() -> None:
    catalogs = load_catalogs()
    assert catalogs["en"]["gui.action.new"] != catalogs["cs"]["gui.action.new"]
    assert catalogs["en"]["gui.action.run"] != catalogs["cs"]["gui.action.run"]
    assert catalogs["en"]["gui.action.exit"] != catalogs["cs"]["gui.action.exit"]
    assert catalogs["en"]["gui.menu.settings"] != catalogs["cs"]["gui.menu.settings"]
    assert catalogs["cs"]["gui.menu.theme"] == "Motiv"
    assert catalogs["cs"]["gui.action.theme_system"] == "Podle systému"
    assert catalogs["cs"]["gui.action.theme_light"] == "Světlý"
    assert catalogs["cs"]["gui.action.theme_dark"] == "Tmavý"
    assert catalogs["en"]["gui.status.ready"] != catalogs["cs"]["gui.status.ready"]
    assert catalogs["en"]["gui.status.accepted"] != catalogs["cs"]["gui.status.accepted"]
    assert catalogs["en"]["gui.column.x_mm"] == catalogs["cs"]["gui.column.x_mm"]
    assert catalogs["en"]["gui.column.id"] == catalogs["cs"]["gui.column.id"]
    assert catalogs["en"]["gui.column.qx_n"] == "Fx [N]"
    assert catalogs["en"]["gui.column.qy_n"] == "Fy [N]"
    assert catalogs["en"]["gui.column.q_mag"] == "|F| [N]"
    assert catalogs["cs"]["gui.column.qx_n"] == "Fx [N]"
    assert catalogs["cs"]["gui.column.qy_n"] == "Fy [N]"
    assert catalogs["cs"]["gui.column.q_mag"] == "|F| [N]"
    assert catalogs["en"]["gui.column.stiffness"] == "k [N/mm]"
    assert catalogs["cs"]["gui.column.stiffness"] == "k [N/mm]"
    assert catalogs["en"]["gui.method.r0"] != catalogs["cs"]["gui.method.r0"]
    assert catalogs["en"]["gui.method.r1"] != catalogs["cs"]["gui.method.r1"]
    assert catalogs["en"]["gui.method.legacy"] != catalogs["cs"]["gui.method.legacy"]
    assert catalogs["en"]["gui.label.analysis_method"] != catalogs["cs"][
        "gui.label.analysis_method"
    ]
    assert "Weight" in catalogs["en"]["gui.column.stiffness_tooltip"]
    assert "váhy" in catalogs["cs"]["gui.column.stiffness_tooltip"]
    assert "gui.window.title" not in catalogs["en"]
    assert "{code}" in catalogs["en"]["gui.status.error"]
    assert "{detail}" in catalogs["cs"]["gui.status.error"]


def test_legacy_import_catalog_keys_and_warning_texts() -> None:
    catalogs = load_catalogs()
    warning_codes = (
        "LIMITED_LEGACY_COMPATIBILITY",
        "LEGACY_VALUES_NOT_ALLOWABLES",
        "UNINTERPRETED_LEGACY_FLAG",
        "LEGACY_NONPOSITIVE_PRESERVED_VALUE",
    )
    for code in warning_codes:
        key = f"gui.import.warning.{code}"
        assert catalogs["en"][key] != ""
        assert catalogs["cs"][key] != ""
        assert catalogs["en"][key] != catalogs["cs"][key]
    assert catalogs["en"]["gui.action.import_nyt"] == "Import .nyt…"
    assert catalogs["cs"]["gui.action.import_nyt"] == "Importovat .nyt…"
    assert catalogs["en"]["gui.status.imported"] == "Imported"
    assert catalogs["cs"]["gui.status.imported"] == "Importováno"
    assert catalogs["en"]["gui.filter.nyt"] == "Legacy NYT (*.nyt)"
    assert catalogs["cs"]["gui.filter.nyt"] != catalogs["en"]["gui.filter.nyt"]
    assert catalogs["en"]["gui.error.legacy_import_failed"] != catalogs["cs"][
        "gui.error.legacy_import_failed"
    ]
    for locale in ("en", "cs"):
        assert "{encoding}" in catalogs[locale]["gui.import.report.encoding"]
        assert "{fastener_count}" in catalogs[locale]["gui.import.report.fasteners"]
        assert "{force_count}" in catalogs[locale]["gui.import.report.forces"]
        assert "{free_moment_count}" in catalogs[locale]["gui.import.report.free_moments"]
        assert "{method_id}" in catalogs[locale]["gui.import.report.method"]
        assert "{method_revision}" in catalogs[locale]["gui.import.report.method"]
        assert "{code}" in catalogs[locale]["gui.import.report.message"]
        assert "{explanation}" in catalogs[locale]["gui.import.report.message"]
        assert "{count}" in catalogs[locale]["gui.import.report.message_counted"]


def test_catalog_file_rejects_invalid_utf8_as_named_i18n_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    locales = tmp_path / "locales"
    locales.mkdir()
    (locales / "en.json").write_bytes(b"\xff")
    monkeypatch.setattr(i18n_service.resources, "files", lambda _package: tmp_path)

    with pytest.raises(InvalidCatalogError, match="not valid UTF-8"):
        i18n_service._load_catalog_file("en")
