"""Field checks shared by assessment records. No I/O and no inference."""

from __future__ import annotations

from enum import StrEnum

from jointbution.core.errors import InvalidAssessmentError, InvalidQuantityError
from jointbution.core.quantities import Quantity


def require_nonblank(value: object, *, field: str, code: str) -> str:
    if not isinstance(value, str):
        raise InvalidAssessmentError(
            code,
            f"{field} must be a string, not {type(value).__name__}.",
        )
    if value.strip() == "" or value != value.strip():
        raise InvalidAssessmentError(
            code,
            f"{field} must be a non-empty string without leading or trailing "
            "whitespace.",
        )
    return value


def require_optional_nonblank(value: object, *, field: str, code: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise InvalidAssessmentError(
            code,
            f"{field} must be None or a string, not {type(value).__name__}.",
        )
    if value.strip() == "" or value != value.strip():
        raise InvalidAssessmentError(
            code,
            f"{field} must be None or a non-empty string without leading or "
            "trailing whitespace; blank is not missing.",
        )
    return value


def require_https_url(value: object, *, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise InvalidAssessmentError(
            "INVALID_PUBLIC_URL",
            f"{field} must be None or an absolute https:// URL string, not "
            f"{type(value).__name__}.",
        )
    if value.strip() == "" or value != value.strip():
        raise InvalidAssessmentError(
            "INVALID_PUBLIC_URL",
            f"{field} must be None or an absolute https:// URL without leading "
            "or trailing whitespace; blank is not missing.",
        )
    if any(character.isspace() for character in value):
        raise InvalidAssessmentError(
            "INVALID_PUBLIC_URL",
            f"{field} must not contain internal whitespace.",
        )
    prefix = "https://"
    if not value.startswith(prefix):
        raise InvalidAssessmentError(
            "INVALID_PUBLIC_URL",
            f"{field} must be an absolute https:// URL when present.",
        )
    host = value[len(prefix) :].split("/", 1)[0]
    if host == "":
        raise InvalidAssessmentError(
            "INVALID_PUBLIC_URL",
            f"{field} must include a host after https://.",
        )
    return value


def require_unique_strings(
    value: object,
    *,
    field: str,
    type_code: str,
    duplicate_code: str,
) -> tuple[str, ...]:
    if not isinstance(value, tuple):
        raise InvalidAssessmentError(
            type_code,
            f"{field} must be a tuple of strings, not {type(value).__name__}.",
        )
    seen: set[str] = set()
    items: list[str] = []
    for item in value:
        if not isinstance(item, str) or item.strip() == "" or item != item.strip():
            raise InvalidAssessmentError(
                type_code,
                f"each {field} item must be a non-empty string without leading "
                "or trailing whitespace.",
            )
        if item in seen:
            raise InvalidAssessmentError(
                duplicate_code,
                f"{field} item {item!r} is duplicated; items must be unique "
                "and stay in the authored order.",
            )
        seen.add(item)
        items.append(item)
    return tuple(items)


def require_enum[E: StrEnum](
    value: object,
    enum_type: type[E],
    *,
    field: str,
    code: str,
) -> E:
    if not isinstance(value, enum_type):
        raise InvalidAssessmentError(
            code,
            f"{field} must be a {enum_type.__name__} member.",
        )
    return value


def require_bool(value: object, *, field: str) -> bool:
    if not isinstance(value, bool):
        raise InvalidAssessmentError(
            "INVALID_REQUIRED",
            f"{field} must be a bool, not {type(value).__name__}.",
        )
    return value


def require_tuple_of[T](
    value: object,
    item_type: type[T],
    *,
    field: str,
    type_code: str,
) -> tuple[T, ...]:
    if not isinstance(value, tuple):
        raise InvalidAssessmentError(
            type_code,
            f"{field} must be a tuple of {item_type.__name__}, not {type(value).__name__}.",
        )
    items: list[T] = []
    for item in value:
        if not isinstance(item, item_type):
            raise InvalidAssessmentError(
                type_code,
                f"each {field} item must be a {item_type.__name__}.",
            )
        items.append(item)
    return tuple(items)


def require_unique_ids(
    identifiers: tuple[str, ...],
    *,
    field: str,
    duplicate_code: str,
) -> None:
    seen: set[str] = set()
    for ident in identifiers:
        if ident in seen:
            raise InvalidAssessmentError(
                duplicate_code,
                f"{field} {ident!r} is duplicated; items must be unique "
                "and stay in the authored order.",
            )
        seen.add(ident)


def require_positive_convertible_quantity(
    value: object,
    *,
    field: str,
    target_unit: str,
    type_code: str,
    dimension_code: str,
    non_positive_code: str,
) -> Quantity:
    """Validate convertibility without rewriting the stored Quantity."""

    if not isinstance(value, Quantity):
        raise InvalidAssessmentError(
            type_code,
            f"{field} must be a Quantity, not {type(value).__name__}.",
        )
    try:
        converted = value.convert_to(target_unit)
    except InvalidQuantityError as exc:
        raise InvalidAssessmentError(
            dimension_code,
            f"{field} must be finite, strictly positive and convertible to {target_unit}.",
        ) from exc
    if converted.value <= 0.0:
        raise InvalidAssessmentError(
            non_positive_code,
            f"{field} must be finite and strictly positive; zero is not missing.",
        )
    return value
