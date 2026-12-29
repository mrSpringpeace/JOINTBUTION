"""CLI report v4 with several load sets and the GUI first-case path."""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

from jointbution.core import (
    LoadCaseDefinition,
    LoadCombinationDefinition,
    LoadCombinationTerm,
    PlanarForceDefinition,
    ProjectDocument,
    Provenance,
    Quantity,
)
from jointbution.gui.presenter import EditorSession, ForceRow
from jointbution.io import load_nytx, save_nytx
from test_fastener_shear_orchestration import _document


def _force(load_id: str, fx_n: float, fy_n: float) -> PlanarForceDefinition:
    def quantity(value: float, unit: str) -> Quantity:
        return Quantity(value=value, unit=unit, provenance=Provenance.USER_PROVIDED, confidence=1.0)

    return PlanarForceDefinition(
        load_id=load_id,
        fx=quantity(fx_n, "N"),
        fy=quantity(fy_n, "N"),
        x=quantity(0.0, "mm"),
        y=quantity(0.0, "mm"),
    )


def _two_cases_and_a_combination() -> ProjectDocument:
    base = _document()
    return replace(
        base,
        analysis_input=replace(base.analysis_input, forces=(), free_moments=()),
        load_cases=(
            LoadCaseDefinition("LC1", "", forces=(_force("L1", 1000.0, 0.0),)),
            LoadCaseDefinition("LC2", "", forces=(_force("L1", 0.0, 2000.0),)),
        ),
        load_combinations=(
            LoadCombinationDefinition(
                "C1",
                "",
                terms=(LoadCombinationTerm("LC1", 1.0), LoadCombinationTerm("LC2", 1.5)),
            ),
        ),
    )


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "jointbution", *args],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def test_assess_report_v5_lists_every_load_set_and_the_envelope(tmp_path: Path) -> None:
    path = tmp_path / "cases.nytx"
    save_nytx(_two_cases_and_a_combination(), path)
    completed = _run("assess", str(path))
    assert completed.returncode == 0, completed.stderr
    report = json.loads(completed.stdout)
    assert report["report_version"] == 6
    assert [item["load_set_id"] for item in report["load_sets"]] == ["LC1", "LC2", "C1"]
    assert [item["kind"] for item in report["load_sets"]] == ["case", "case", "combination"]
    assert [item["load_set_id"] for item in report["cases"]] == ["LC1", "LC2", "C1"]
    rows = report["envelope"]["rows"]
    shear = next(row for row in rows if row["check_id"].startswith("fastener_shear:"))
    # C1 carries 1000 N and 3000 N at once: the largest simultaneous resultant governs.
    assert shear["governing_load_set_id"] == "C1"
    per_case = {
        case["load_set_id"]: next(
            check for check in case["checks"] if check["check_id"] == shear["check_id"]
        )
        for case in report["cases"]
    }
    assert shear["min_reserve_factor"] == per_case["C1"]["governing_reserve_factor"]


def test_solve_prints_one_result_for_one_set_and_a_list_for_several(tmp_path: Path) -> None:
    single = tmp_path / "single.nytx"
    save_nytx(_document(), single)
    one = _run("solve", str(single))
    assert one.returncode == 0, one.stderr
    assert isinstance(json.loads(one.stdout), dict)

    several = tmp_path / "several.nytx"
    save_nytx(_two_cases_and_a_combination(), several)
    many = _run("solve", str(several))
    assert many.returncode == 0, many.stderr
    payload = json.loads(many.stdout)
    assert [item["load_set_id"] for item in payload] == ["LC1", "LC2", "C1"]
    assert all(item["error_code"] is None for item in payload)


def test_gui_force_edit_creates_lc1_and_keeps_other_sets_on_save(tmp_path: Path) -> None:
    session = EditorSession(_document())
    assert session.document.load_cases == ()
    session.replace_forces([ForceRow("L1", 500.0, 0.0, 0.0, 0.0)])
    document = session.document
    assert [case.case_id for case in document.load_cases] == ["LC1"]
    assert document.analysis_input.forces == ()
    assert document.load_cases[0].forces[0].fx.convert_to("N").value == 500.0

    with_others = _two_cases_and_a_combination()
    session = EditorSession(with_others)
    session.replace_forces([ForceRow("L1", 750.0, 0.0, 0.0, 0.0)])
    path = tmp_path / "edited.nytx"
    save_nytx(session.document, path)
    reloaded = load_nytx(path)
    assert [case.case_id for case in reloaded.load_cases] == ["LC1", "LC2"]
    assert reloaded.load_cases[0].forces[0].fx.convert_to("N").value == 750.0
    assert reloaded.load_cases[1] == with_others.load_cases[1]
    assert reloaded.load_combinations == with_others.load_combinations
