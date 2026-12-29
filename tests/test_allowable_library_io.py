"""Allowable-library JSON and the import rule that embeds one snapshot."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

import jointbution.io
import jointbution.orchestration
from conftest import make_minimal_document
from jointbution.core import (
    AllowableApplicability,
    AllowableBasis,
    AllowableDefinition,
    AllowableProperty,
    AssessmentSource,
    FastenerKind,
    InvalidAssessmentError,
    MaterialFamily,
    Provenance,
    Quantity,
    QuantityRange,
    StatisticalBasis,
)
from jointbution.io import (
    LIBRARY_FORMAT_ID,
    LIBRARY_SCHEMA_VERSION,
    InvalidEnvelopeError,
    InvalidTargetError,
    NytxJsonError,
    UnsupportedSchemaError,
    dumps_allowable_library,
    dumps_nytx,
    load_allowable_library,
    loads_allowable_library,
)
from jointbution.orchestration import (
    embed_allowable_snapshot,
    freeze_r0_request,
    solve_r0_document,
)


def _quantity(value: float, unit: str) -> Quantity:
    return Quantity(
        value=value,
        unit=unit,
        provenance=Provenance.LIBRARY,
        confidence=1.0,
        source="synthetic library",
    )


def _allowable(allowable_id: str = "all-1") -> AllowableDefinition:
    return AllowableDefinition(
        allowable_id=allowable_id,
        property=AllowableProperty.FSU,
        basis=AllowableBasis.ULTIMATE,
        value=_quantity(100.0, "MPa"),
        applicability=AllowableApplicability(
            material_family=MaterialFamily.STEEL,
            fastener_kind=FastenerKind.BOLT,
            material_designation="synthetic-fastener-steel",
            product_form="bar",
            condition="synthetic-HT",
            direction="L",
            thickness_range=None,
            diameter_range=None,
            edge_distance_ratio=None,
            temperature_range=QuantityRange(_quantity(219.15, "K"), _quantity(366.15, "K")),
            statistical_basis=StatisticalBasis.A_BASIS,
            joint_configuration=None,
            limitations=("Synthetic library window.",),
        ),
        source=AssessmentSource(
            source_id="synthetic-source-1",
            title="Synthetic controlled allowable snapshot",
            revision="test",
            locator="contract test only; not a public table",
            public_url=None,
            scope="Library contract identity only; not a production allowable.",
            limitations=("No numerical production table is stored.",),
        ),
    )


def _reverse_keys(value: object) -> object:
    if isinstance(value, dict):
        return {key: _reverse_keys(item) for key, item in reversed(list(value.items()))}
    if isinstance(value, list):
        return [_reverse_keys(item) for item in value]
    return value


def test_library_symbols_are_exported() -> None:
    assert jointbution.io.load_allowable_library is load_allowable_library
    assert jointbution.io.LIBRARY_FORMAT_ID == "jointbution.allowable_library"
    assert jointbution.io.LIBRARY_SCHEMA_VERSION == 2
    assert jointbution.orchestration.embed_allowable_snapshot is embed_allowable_snapshot
    assert LIBRARY_FORMAT_ID == "jointbution.allowable_library"
    assert LIBRARY_SCHEMA_VERSION == 2


def test_library_round_trip_matches_embedded_snapshot_hash() -> None:
    allowable = _allowable()
    text = dumps_allowable_library("synthetic-controlled-library", "r1", (allowable,))
    assert text.endswith("\n")
    loaded = loads_allowable_library(text, snapshot_id="snap-1")
    assert loaded.allowables == (allowable,)
    assert loaded.snapshot_id == "snap-1"
    assert loaded.library_id == "synthetic-controlled-library"
    assert loaded.library_revision == "r1"

    document = embed_allowable_snapshot(make_minimal_document(), loaded)
    embedded = json.loads(dumps_nytx(document))["embedded_library_snapshots"][0]
    library = json.loads(text)
    assert embedded["content_sha256"] == library["content_sha256"]
    assert len(library["content_sha256"]) == 64
    assert list(library) == [
        "format",
        "schema_version",
        "library_id",
        "library_revision",
        "content_sha256",
        "allowables",
    ]


def test_reordered_allowable_keys_keep_the_same_digest() -> None:
    text = dumps_allowable_library("synthetic-controlled-library", "r1", (_allowable(),))
    payload = json.loads(text)
    payload["allowables"] = [_reverse_keys(item) for item in payload["allowables"]]
    reloaded = loads_allowable_library(json.dumps(payload), snapshot_id="snap-1")
    assert reloaded.allowables == loads_allowable_library(text, snapshot_id="snap-1").allowables
    library = json.loads(text)
    document = embed_allowable_snapshot(make_minimal_document(), reloaded)
    embedded_hash = json.loads(dumps_nytx(document))["embedded_library_snapshots"][0][
        "content_sha256"
    ]
    assert embedded_hash == library["content_sha256"]


def test_library_rejects_bad_hash_keys_format_schema_and_suffix(tmp_path: Path) -> None:
    text = dumps_allowable_library("synthetic-controlled-library", "r1", (_allowable(),))
    changed = json.loads(text)
    changed["allowables"][0]["value"]["value"] = 101.0
    with pytest.raises(InvalidEnvelopeError) as mismatch:
        loads_allowable_library(json.dumps(changed), snapshot_id="snap-1")
    assert mismatch.value.code == "LIBRARY_HASH_MISMATCH"

    missing_hash = json.loads(text)
    del missing_hash["content_sha256"]
    with pytest.raises(InvalidEnvelopeError) as missing:
        loads_allowable_library(json.dumps(missing_hash), snapshot_id="snap-1")
    assert missing.value.code == "MISSING_FIELD"

    wrong_format = json.loads(text)
    wrong_format["format"] = "jointbution.project"
    with pytest.raises(InvalidEnvelopeError) as format_error:
        loads_allowable_library(json.dumps(wrong_format), snapshot_id="snap-1")
    assert format_error.value.code == "INVALID_FORMAT"

    future = json.loads(text)
    future["schema_version"] = 3
    future["unexpected"] = True
    with pytest.raises(UnsupportedSchemaError) as schema_error:
        loads_allowable_library(json.dumps(future), snapshot_id="snap-1")
    assert schema_error.value.code == "UNSUPPORTED_SCHEMA_VERSION"
    assert "UNKNOWN_FIELD" not in str(schema_error.value)

    with pytest.raises(NytxJsonError) as invalid_json:
        loads_allowable_library("{", snapshot_id="snap-1")
    assert invalid_json.value.code == "INVALID_JSON"

    with pytest.raises(InvalidEnvelopeError) as blank_id:
        loads_allowable_library(text, snapshot_id=" ")
    assert blank_id.value.code == "INVALID_SNAPSHOT_ID"

    text_path = tmp_path / "library.txt"
    text_path.write_text(text, encoding="utf-8")
    with pytest.raises(InvalidTargetError) as suffix:
        load_allowable_library(text_path, snapshot_id="snap-1")
    assert suffix.value.code == "INVALID_LIBRARY_SUFFIX"

    upper = tmp_path / "library.JSON"
    upper.write_text(text, encoding="utf-8")
    assert load_allowable_library(upper, snapshot_id="snap-1").allowables == (_allowable(),)


def test_embed_increments_revision_and_refuses_duplicate_library_identity() -> None:
    allowable = _allowable("all-1")
    other = _allowable("all-2")
    first = loads_allowable_library(
        dumps_allowable_library("synthetic-controlled-library", "r1", (allowable,)),
        snapshot_id="snap-1",
    )
    second_revision = loads_allowable_library(
        dumps_allowable_library("synthetic-controlled-library", "r2", (other,)),
        snapshot_id="snap-2",
    )
    reused_id = loads_allowable_library(
        dumps_allowable_library("synthetic-other-library", "r9", (allowable,)),
        snapshot_id="snap-9",
    )
    reused_snapshot = loads_allowable_library(
        dumps_allowable_library("synthetic-other-library", "r9", (other,)),
        snapshot_id="snap-1",
    )
    base = replace(make_minimal_document(), input_revision=4)
    original_snapshots = base.embedded_library_snapshots
    before_hash = freeze_r0_request(base).input_hash
    before_result = solve_r0_document(base).result

    embedded = embed_allowable_snapshot(base, first)
    assert embedded.input_revision == 5
    assert embedded.embedded_library_snapshots == (first,)
    assert base.input_revision == 4
    assert base.embedded_library_snapshots is original_snapshots
    assert freeze_r0_request(embedded).input_hash == before_hash
    assert solve_r0_document(embedded).result == before_result

    direct = replace(
        make_minimal_document(),
        embedded_library_snapshots=(first, second_revision),
    )
    assert direct.embedded_library_snapshots[1].library_revision == "r2"

    with pytest.raises(InvalidAssessmentError) as duplicate_library:
        embed_allowable_snapshot(embedded, second_revision)
    assert duplicate_library.value.code == "DUPLICATE_LIBRARY_ID"
    assert embedded.embedded_library_snapshots == (first,)
    assert embedded.input_revision == 5

    with pytest.raises(InvalidAssessmentError) as duplicate_allowable:
        embed_allowable_snapshot(embedded, reused_id)
    assert duplicate_allowable.value.code == "DUPLICATE_ALLOWABLE_ID"
    assert embedded.input_revision == 5

    with pytest.raises(InvalidAssessmentError) as duplicate_snapshot:
        embed_allowable_snapshot(embedded, reused_snapshot)
    assert duplicate_snapshot.value.code == "DUPLICATE_SNAPSHOT_ID"
