"""Framework-neutral catalogs, placeholder validation, and translation.

Catalogs are UTF-8 JSON loaded through ``importlib.resources``. The supported
locale set is closed (``en``, ``cs``); the process locale is never read.
Unknown locales, missing keys, and argument mismatches raise named errors
instead of returning the key.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from functools import cache
from importlib import resources
from types import MappingProxyType

SUPPORTED_LOCALES: tuple[str, ...] = ("en", "cs")
DEFAULT_LOCALE = "en"

_CATALOG_PACKAGE = "jointbution.i18n"
_SIMPLE_PLACEHOLDER_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class I18nError(Exception):
    """Localization contract failure. Missing text is never replaced by the key."""


class UnknownLocaleError(I18nError):
    """Locale is not in the closed supported set."""


class MissingMessageKeyError(I18nError):
    """The catalog has no string for the requested key."""


class MissingTranslationArgumentError(I18nError):
    """A named placeholder was not supplied to ``translate()``."""


class UnexpectedTranslationArgumentError(I18nError):
    """``translate()`` received a name that the template does not use."""


class InvalidCatalogError(I18nError):
    """Catalog content, placeholders, or key sets violate the i18n contract."""


def _named_placeholders(template: str) -> frozenset[str]:
    """Return simple named placeholders; reject positional and structured fields.

    Allowed: ``{path}``, ``{code}``. Rejected: ``{}``, ``{0}``, ``{name.attr}``,
    ``{name[0]}``, conversions, and format specs.
    """

    names: set[str] = set()
    index = 0
    length = len(template)
    while index < length:
        char = template[index]
        if char == "{":
            if index + 1 < length and template[index + 1] == "{":
                index += 2
                continue
            closing = template.find("}", index + 1)
            if closing < 0:
                raise InvalidCatalogError(f"Unterminated placeholder in {template!r}.")
            inner = template[index + 1 : closing]
            if _SIMPLE_PLACEHOLDER_NAME.fullmatch(inner) is None:
                raise InvalidCatalogError(
                    f"Placeholder {{{inner}}} is not a simple named placeholder."
                )
            names.add(inner)
            index = closing + 1
            continue
        if char == "}":
            if index + 1 < length and template[index + 1] == "}":
                index += 2
                continue
            raise InvalidCatalogError(f"Unmatched closing brace in {template!r}.")
        index += 1
    return frozenset(names)


def _as_string_catalog(locale: str, catalog: Mapping[str, object]) -> dict[str, str]:
    if not isinstance(catalog, Mapping):
        raise InvalidCatalogError(f"Catalog {locale!r} is not a mapping.")
    messages: dict[str, str] = {}
    for key, template in catalog.items():
        if not isinstance(key, str) or key == "":
            raise InvalidCatalogError(f"Catalog {locale!r} has a non-string or empty key.")
        if not isinstance(template, str):
            raise InvalidCatalogError(f"Catalog {locale!r} key {key!r} is not a string.")
        messages[key] = template
    return messages


def validate_catalogs(catalogs: Mapping[str, Mapping[str, str]]) -> None:
    """Reject locale, key, value, and placeholder disagreements between catalogs."""

    locale_names = frozenset(catalogs)
    supported = frozenset(SUPPORTED_LOCALES)
    unknown = locale_names - supported
    if unknown:
        raise UnknownLocaleError(
            f"Locale(s) {tuple(sorted(unknown))} are not supported; "
            f"expected {SUPPORTED_LOCALES}."
        )
    missing_locales = supported - locale_names
    if missing_locales:
        raise InvalidCatalogError(
            "Missing catalog(s) for: " + ", ".join(sorted(missing_locales)) + "."
        )

    placeholders_by_locale: dict[str, dict[str, frozenset[str]]] = {}
    for locale in SUPPORTED_LOCALES:
        messages = _as_string_catalog(locale, catalogs[locale])
        parsed: dict[str, frozenset[str]] = {}
        for key, template in messages.items():
            parsed[key] = _named_placeholders(template)
        placeholders_by_locale[locale] = parsed

    reference_keys = frozenset(placeholders_by_locale[DEFAULT_LOCALE])
    for locale in SUPPORTED_LOCALES:
        if locale == DEFAULT_LOCALE:
            continue
        keys = frozenset(placeholders_by_locale[locale])
        missing_keys = reference_keys - keys
        extra_keys = keys - reference_keys
        if missing_keys or extra_keys:
            raise InvalidCatalogError(
                f"Catalog {locale!r} keys do not match {DEFAULT_LOCALE!r}: "
                f"missing={sorted(missing_keys)} extra={sorted(extra_keys)}."
            )
        for key in reference_keys:
            expected = placeholders_by_locale[DEFAULT_LOCALE][key]
            actual = placeholders_by_locale[locale][key]
            if actual != expected:
                raise InvalidCatalogError(
                    f"Catalog {locale!r} key {key!r} placeholders {sorted(actual)} "
                    f"do not match {DEFAULT_LOCALE!r} {sorted(expected)}."
                )


def _load_catalog_file(locale: str) -> dict[str, str]:
    resource = resources.files(_CATALOG_PACKAGE).joinpath("locales", f"{locale}.json")
    try:
        raw = resource.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise InvalidCatalogError(
            f"Catalog file for locale {locale!r} is not valid UTF-8."
        ) from exc
    except (FileNotFoundError, OSError, ModuleNotFoundError) as exc:
        raise InvalidCatalogError(
            f"Catalog file for locale {locale!r} is not available as package data."
        ) from exc
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise InvalidCatalogError(
            f"Catalog file for locale {locale!r} is not valid UTF-8 JSON."
        ) from exc
    if not isinstance(payload, dict):
        raise InvalidCatalogError(f"Catalog file for locale {locale!r} must be a JSON object.")
    return _as_string_catalog(locale, payload)


@cache
def load_catalogs() -> Mapping[str, Mapping[str, str]]:
    """Load, validate, and freeze the shipped ``en`` and ``cs`` catalogs."""

    loaded = {locale: _load_catalog_file(locale) for locale in SUPPORTED_LOCALES}
    validate_catalogs(loaded)
    return MappingProxyType(
        {locale: MappingProxyType(messages) for locale, messages in loaded.items()}
    )


def translate(locale: str, key: str, **values: object) -> str:
    """Return the catalog string for ``key`` in ``locale`` with named substitutions."""

    if locale not in SUPPORTED_LOCALES:
        raise UnknownLocaleError(
            f"Locale {locale!r} is not supported; expected {SUPPORTED_LOCALES}."
        )
    catalog = load_catalogs()[locale]
    if key not in catalog:
        raise MissingMessageKeyError(f"Locale {locale!r} has no message key {key!r}.")
    template = catalog[key]
    required = _named_placeholders(template)
    provided = frozenset(values)
    missing = required - provided
    extra = provided - required
    if missing:
        raise MissingTranslationArgumentError(
            f"Locale {locale!r} key {key!r} is missing argument(s) {sorted(missing)}."
        )
    if extra:
        raise UnexpectedTranslationArgumentError(
            f"Locale {locale!r} key {key!r} received unexpected argument(s) {sorted(extra)}."
        )
    return template.format(**values)
