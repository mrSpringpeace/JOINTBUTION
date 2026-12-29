"""Load-case model: ids, factors, and the single source of authored loads."""

from __future__ import annotations

import json
import math
from dataclasses import replace
from pathlib import Path

import pytest

from conftest import make_minimal_document, user_quantity
from jointbution.core import (
    FreeMomentDefinition,
    InvalidProjectError,
    LoadCaseDefinition,
    LoadCombinationDefinition,
    LoadCombinationTerm,
    PlanarForceDefinition,
)
from jointbution.io import (
    InvalidEnvelopeError,
    UnsupportedSchemaError,
    dumps_nytx,
    load_nytx,
    loads_nytx,
)

SYNTHETIC = Path(__file__).resolve().parent / "fixtures" / "synthetic"
SYNTHETIC_SCHEMA8 = SYNTHETIC / "schema8_valid.nytx"


def _force(load_id: str, fx_n: float, fy_n: float = 0.0) -> PlanarForceDefinition:
    return PlanarForceDefinition(
        load_id=load_id,
        fx=user_quantity(fx_n, "N"),
        fy=user_quantity(fy_n, "N"),
        x=user_quantity(0.0, "mm"),
        y=user_quantity(0.0, "mm"),
    )


def _with_cases(
    cases: tuple[LoadCaseDefinition, ...],
    combinations: tuple[LoadCombinationDefinition, ...] = (),
):
    document = make_minimal_document()
    return replace(
        document,
        analysis_input=replace(document.analysis_input, forces=(), free_moments=()),
        load_cases=cases,
        load_combinations=combinations,
    )


def test_duplicate_ids_across_cases_and_combinations_are_rejected() -> None:
    force = _force("L1", 1000.0)
    first = LoadCaseDefinition("LC1", "", forces=(force,))
    repeated = LoadCaseDefinition("LC1", "again", forces=(force,))
    with pytest.raises(InvalidProjectError) as duplicate_cases:
        _with_cases((first, repeated))
    assert duplicate_cases.value.code == "DUPLICATE_LOAD_SET_ID"

    combination = LoadCombinationDefinition(
        "LC1",
        "",
        terms=(LoadCombinationTerm("LC1", 1.0),),
    )
    with pytest.raises(InvalidProjectError) as duplicate_sets:
        _with_cases((first,), (combination,))
    assert duplicate_sets.value.code == "DUPLICATE_LOAD_SET_ID"


def test_same_load_id_in_different_cases_is_allowed() -> None:
    force = _force("L1", 1000.0)
    document = _with_cases(
        (
            LoadCaseDefinition("LC1", "", forces=(force,)),
            LoadCaseDefinition("LC2", "", forces=(force,)),
        )
    )
    assert document.load_cases[0].forces[0].load_id == "L1"
    assert document.load_cases[1].forces[0].load_id == "L1"


def test_unknown_case_and_combination_of_a_combination_are_rejected() -> None:
    force = _force("L1", 1000.0)
    case = LoadCaseDefinition("LC1", "", forces=(force,))
    combination = LoadCombinationDefinition(
        "C1",
        "",
        terms=(LoadCombinationTerm("LC1", 1.0),),
    )
    missing = LoadCombinationDefinition(
        "C2",
        "",
        terms=(LoadCombinationTerm("LC9", 1.0),),
    )
    with pytest.raises(InvalidProjectError) as unknown:
        _with_cases((case,), (missing,))
    assert unknown.value.code == "UNKNOWN_COMBINATION_CASE"
    refers_to_combination = LoadCombinationDefinition(
        "C2",
        "",
        terms=(LoadCombinationTerm("C1", 1.5),),
    )
    with pytest.raises(InvalidProjectError) as nested:
        _with_cases((case,), (combination, refers_to_combination))
    assert nested.value.code == "UNKNOWN_COMBINATION_CASE"


def test_combination_factor_rejects_bool_int_zero_and_non_finite() -> None:
    for value in (True, 1, 0.0, math.nan, math.inf):
        with pytest.raises(InvalidProjectError) as exc:
            LoadCombinationTerm("LC1", value)
        assert exc.value.code == "INVALID_COMBINATION_FACTOR"
    assert LoadCombinationTerm("LC1", 1.0).factor == 1.0
    assert LoadCombinationTerm("LC1", -1.5).factor == -1.5


def test_loads_in_analysis_input_and_cases_are_rejected() -> None:
    document = make_minimal_document()
    case = LoadCaseDefinition("LC1", "", forces=document.analysis_input.forces)
    with pytest.raises(InvalidProjectError) as exc:
        replace(document, load_cases=(case,))
    assert exc.value.code == "LOADS_OUTSIDE_LOAD_CASES"


def test_duplicate_load_id_inside_one_case_is_rejected() -> None:
    with pytest.raises(InvalidProjectError) as exc:
        LoadCaseDefinition(
            "LC1",
            "",
            forces=(_force("L1", 1.0),),
            free_moments=(FreeMomentDefinition("L1", user_quantity(1.0, "N*mm")),),
        )
    assert exc.value.code == "DUPLICATE_LOAD_ID"


def test_empty_terms_and_repeated_term_case_are_rejected() -> None:
    with pytest.raises(InvalidProjectError) as empty:
        LoadCombinationDefinition("C1", "", terms=())
    assert empty.value.code == "INVALID_COMBINATION"
    with pytest.raises(InvalidProjectError) as repeated:
        LoadCombinationDefinition(
            "C1",
            "",
            terms=(
                LoadCombinationTerm("LC1", 1.0),
                LoadCombinationTerm("LC1", 2.0),
            ),
        )
    assert repeated.value.code == "DUPLICATE_COMBINATION_CASE"


def test_title_and_temperature_contracts() -> None:
    force = _force("L1", 1.0)
    blank = LoadCaseDefinition("LC1", "   ", forces=(force,))
    assert blank.title == "   "
    with pytest.raises(InvalidProjectError) as title:
        LoadCaseDefinition("LC1", None, forces=(force,))  # type: ignore[arg-type]
    assert title.value.code == "INVALID_TITLE"
    hot = user_quantity(373.15, "K")
    stored = LoadCaseDefinition("LC1", "", forces=(force,), design_temperature=hot)
    assert stored.design_temperature is hot
    with pytest.raises(InvalidProjectError) as cold:
        LoadCaseDefinition(
            "LC1",
            "",
            forces=(force,),
            design_temperature=user_quantity(0.0, "K"),
        )
    assert cold.value.code == "NON_POSITIVE_TEMPERATURE"


def test_schema9_round_trip_and_json_factor_type() -> None:
    force = _force("L1", 10000.0)
    moment = FreeMomentDefinition("M1", user_quantity(250.0, "N*mm"))
    hot = user_quantity(373.15, "K")
    case = LoadCaseDefinition(
        "LC1",
        "",
        forces=(force,),
        free_moments=(moment,),
        design_temperature=hot,
    )
    other = LoadCaseDefinition("LC2", "wind", forces=(_force("L2", 0.0, 8000.0),))
    combination = LoadCombinationDefinition(
        "C1",
        "governing",
        terms=(
            LoadCombinationTerm("LC1", 1.0),
            LoadCombinationTerm("LC2", 1.5),
        ),
        design_temperature=None,
    )
    document = _with_cases((case, other), (combination,))
    text = dumps_nytx(document)
    payload = json.loads(text)
    assert payload["schema_version"] == 12
    assert list(payload).index("load_cases") == list(payload).index("analysis_input") + 1
    assert list(payload).index("load_combinations") == list(payload).index("load_cases") + 1
    assert payload["analysis_input"]["forces"] == []
    assert payload["load_cases"][0]["design_temperature"]["unit"] == "K"
    assert payload["load_combinations"][0]["terms"][1]["factor"] == 1.5
    assert isinstance(payload["load_combinations"][0]["terms"][1]["factor"], float)
    assert loads_nytx(text) == document

    payload["load_combinations"][0]["terms"][0]["factor"] = 1
    with pytest.raises(InvalidEnvelopeError) as integer_factor:
        loads_nytx(json.dumps(payload))
    assert integer_factor.value.code == "INVALID_COMBINATION_FACTOR"
    payload["load_combinations"][0]["terms"][0]["factor"] = True
    with pytest.raises(InvalidEnvelopeError) as boolean_factor:
        loads_nytx(json.dumps(payload))
    assert boolean_factor.value.code == "INVALID_COMBINATION_FACTOR"


def test_schema8_fixture_migrates_loads_and_empty_lists_do_not() -> None:
    migrated = load_nytx(SYNTHETIC_SCHEMA8)
    assert migrated.load_cases[0].case_id == "LC1"
    assert migrated.load_cases[0].title == ""
    assert migrated.load_cases[0].design_temperature is None
    assert migrated.analysis_input.forces == ()
    assert migrated.load_cases[0].forces[0].fx.value == 10000.0
    assert migrated.load_combinations == ()
    minimal = (SYNTHETIC / "minimal_valid.nytx").read_text(encoding="utf-8")
    assert dumps_nytx(migrated) == minimal

    empty = json.loads(SYNTHETIC_SCHEMA8.read_text(encoding="utf-8"))
    empty["analysis_input"]["forces"] = []
    empty["analysis_input"]["free_moments"] = []
    loaded_empty = loads_nytx(json.dumps(empty))
    assert loaded_empty.load_cases == ()
    assert loaded_empty.analysis_input.forces == ()


def test_schema8_new_keys_and_schema9_loads_outside_cases_are_rejected() -> None:
    historical = json.loads(SYNTHETIC_SCHEMA8.read_text(encoding="utf-8"))
    historical["load_cases"] = []
    with pytest.raises(InvalidEnvelopeError) as unknown:
        loads_nytx(json.dumps(historical))
    assert unknown.value.code == "UNKNOWN_FIELD"

    current = json.loads(dumps_nytx(load_nytx(SYNTHETIC_SCHEMA8)))
    current["analysis_input"]["forces"] = historical["analysis_input"]["forces"]
    with pytest.raises(InvalidEnvelopeError) as outside:
        loads_nytx(json.dumps(current))
    assert outside.value.code == "LOADS_OUTSIDE_LOAD_CASES"


def test_future_schema_13_is_rejected_before_field_validation() -> None:
    payload = json.loads((SYNTHETIC / "future_schema.nytx").read_text(encoding="utf-8"))
    assert payload["schema_version"] == 13
    payload["load_cases"] = []
    with pytest.raises(UnsupportedSchemaError) as exc:
        loads_nytx(json.dumps(payload))
    assert exc.value.code == "UNSUPPORTED_SCHEMA_VERSION"


def test_schema10_fixture_migrates_section_tension_to_missing() -> None:
    migrated = load_nytx(SYNTHETIC / "schema10_valid.nytx")
    assert migrated.load_cases[0].net_section_tensions == ()
    minimal = (SYNTHETIC / "minimal_valid.nytx").read_text(encoding="utf-8")
    assert dumps_nytx(migrated) == minimal


def test_schema11_fixture_is_written_as_the_current_minimal_file() -> None:
    old = (SYNTHETIC / "schema11_valid.nytx").read_text(encoding="utf-8")
    assert json.loads(old)["schema_version"] == 11
    minimal = (SYNTHETIC / "minimal_valid.nytx").read_text(encoding="utf-8")
    assert dumps_nytx(load_nytx(SYNTHETIC / "schema11_valid.nytx")) == minimal


def test_schema9_fixture_migrates_axial_fields_to_missing() -> None:
    migrated = load_nytx(SYNTHETIC / "schema9_valid.nytx")
    assert migrated.load_cases[0].fastener_tensions == ()
    assert migrated.load_cases[0].out_of_plane is None
    minimal = (SYNTHETIC / "minimal_valid.nytx").read_text(encoding="utf-8")
    assert dumps_nytx(migrated) == minimal
