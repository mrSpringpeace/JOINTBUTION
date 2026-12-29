"""Allowable-library JSON. The snapshot hash rule is the project-file rule.

The file is one library, not a project. ``content_sha256`` is the lowercase
SHA-256 of the compact UTF-8 JSON of ``library_id``, ``library_revision``
and canonical allowables. Version 2 writes the schema-6 allowable mapping.
Version 1 is verified over the schema-4/5 applicability key set, then
migrated with ``edge_distance_ratio = None``. Key order inside a claim
does not enter the digest. The helper implementations live in
``project_json`` so a second serializer cannot drift from the
embedded-snapshot hash.
"""

from __future__ import annotations

import json
from pathlib import Path

from jointbution.core.assessment import AllowableDefinition, EmbeddedAllowableSnapshot
from jointbution.core.errors import DomainError
from jointbution.io.errors import (
    InvalidEnvelopeError,
    InvalidTargetError,
    NytxJsonError,
    UnsupportedSchemaError,
)
from jointbution.io.project_json import (
    APPLICABILITY_KEYS_V4_V5,
    _allowable_from_mapping,
    _allowable_to_mapping,
    _allowable_to_schema45_mapping,
    _read_utf8,
    _require_content_sha256,
    _require_exact_keys,
    _require_list,
    _require_mapping,
    _require_str,
    _snapshot_content_sha256,
)

LIBRARY_FORMAT_ID = "jointbution.allowable_library"
LIBRARY_SCHEMA_VERSION = 2
LIBRARY_SCHEMA_VERSION_V1 = 1
_SUPPORTED_LIBRARY_SCHEMA_VERSIONS = frozenset(
    {
        LIBRARY_SCHEMA_VERSION_V1,
        LIBRARY_SCHEMA_VERSION,
    }
)
_LIBRARY_KEYS = (
    "format",
    "schema_version",
    "library_id",
    "library_revision",
    "content_sha256",
    "allowables",
)
_JSON_SUFFIX = ".json"


def _library_hash_payload(
    library_id: str,
    library_revision: str,
    allowables: tuple[AllowableDefinition, ...],
    *,
    schema_version: int,
) -> dict[str, object]:
    if schema_version == LIBRARY_SCHEMA_VERSION_V1:
        mapped = [_allowable_to_schema45_mapping(item) for item in allowables]
    else:
        mapped = [_allowable_to_mapping(item) for item in allowables]
    return {
        "library_id": library_id,
        "library_revision": library_revision,
        "allowables": mapped,
    }


def dumps_allowable_library(
    library_id: str,
    library_revision: str,
    allowables: tuple[AllowableDefinition, ...],
) -> str:
    """Serialize one library to indent-2 UTF-8 JSON. Does not write a file."""

    allowable_mappings = [_allowable_to_mapping(item) for item in allowables]
    digest = _snapshot_content_sha256(
        _library_hash_payload(
            library_id,
            library_revision,
            allowables,
            schema_version=LIBRARY_SCHEMA_VERSION,
        )
    )
    envelope = {
        "format": LIBRARY_FORMAT_ID,
        "schema_version": LIBRARY_SCHEMA_VERSION,
        "library_id": library_id,
        "library_revision": library_revision,
        "content_sha256": digest,
        "allowables": allowable_mappings,
    }
    return (
        json.dumps(
            envelope,
            ensure_ascii=False,
            allow_nan=False,
            indent=2,
        )
        + "\n"
    )


def loads_allowable_library(text: str, *, snapshot_id: str) -> EmbeddedAllowableSnapshot:
    """Parse one library file and bind it to a caller-supplied snapshot id.

    Schema version is checked before exact keys, so an unsupported version
    is not reported as an unknown field. The digest is recomputed from the
    canonical allowable mapping, not from the authored key order.
    """

    try:
        parsed: object = json.loads(text)
    except json.JSONDecodeError as exc:
        raise NytxJsonError("INVALID_JSON", f"Document is not valid JSON: {exc.msg}.") from exc
    data = _require_mapping(parsed, "library")
    if "format" not in data or data["format"] != LIBRARY_FORMAT_ID:
        raise InvalidEnvelopeError(
            "INVALID_FORMAT",
            f"Unsupported format {data.get('format')!r}; expected {LIBRARY_FORMAT_ID!r}.",
        )
    raw_schema_version = data.get("schema_version", None)
    if isinstance(raw_schema_version, bool) or not isinstance(raw_schema_version, int):
        raise UnsupportedSchemaError(
            "UNSUPPORTED_SCHEMA_VERSION",
            (
                f"Schema version {raw_schema_version!r} is not supported; "
                f"this build reads allowable library schemas "
                f"{LIBRARY_SCHEMA_VERSION_V1} and {LIBRARY_SCHEMA_VERSION}."
            ),
        )
    schema_version = raw_schema_version
    if schema_version not in _SUPPORTED_LIBRARY_SCHEMA_VERSIONS:
        raise UnsupportedSchemaError(
            "UNSUPPORTED_SCHEMA_VERSION",
            (
                f"Schema version {schema_version!r} is not supported; "
                f"this build reads allowable library schemas "
                f"{LIBRARY_SCHEMA_VERSION_V1} and {LIBRARY_SCHEMA_VERSION}."
            ),
        )
    _require_exact_keys(data, _LIBRARY_KEYS, "library")
    library_id = _require_str(data["library_id"], "library_id")
    library_revision = _require_str(data["library_revision"], "library_revision")
    digest = _require_content_sha256(data["content_sha256"], "content_sha256")
    allowable_values = _require_list(data["allowables"], "allowables")
    applicability_keys = (
        APPLICABILITY_KEYS_V4_V5
        if schema_version == LIBRARY_SCHEMA_VERSION_V1
        else None
    )
    parsed_allowables: list[AllowableDefinition] = []
    for index, item in enumerate(allowable_values):
        if applicability_keys is None:
            parsed_allowables.append(
                _allowable_from_mapping(item, f"allowables[{index}]")
            )
        else:
            parsed_allowables.append(
                _allowable_from_mapping(
                    item,
                    f"allowables[{index}]",
                    applicability_keys=applicability_keys,
                )
            )
    allowables = tuple(parsed_allowables)
    expected = _snapshot_content_sha256(
        _library_hash_payload(
            library_id,
            library_revision,
            allowables,
            schema_version=schema_version,
        )
    )
    if digest != expected:
        raise InvalidEnvelopeError(
            "LIBRARY_HASH_MISMATCH",
            "content_sha256 does not match the frozen library content.",
        )
    try:
        return EmbeddedAllowableSnapshot(
            snapshot_id=snapshot_id,
            library_id=library_id,
            library_revision=library_revision,
            allowables=allowables,
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def load_allowable_library(path: Path, *, snapshot_id: str) -> EmbeddedAllowableSnapshot:
    """Load a strict UTF-8 ``.json`` library. The suffix check is case-insensitive."""

    if path.suffix.lower() != _JSON_SUFFIX:
        raise InvalidTargetError(
            "INVALID_LIBRARY_SUFFIX",
            f"Refusing library suffix {path.suffix!r}; only {_JSON_SUFFIX} is allowed.",
        )
    return loads_allowable_library(_read_utf8(path), snapshot_id=snapshot_id)
