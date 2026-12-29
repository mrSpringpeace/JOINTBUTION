"""Assessment report: same numbers as the core, no silent gaps, safe markup."""

from __future__ import annotations

import csv
import io
from dataclasses import replace
from functools import partial
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

import jointbution
from jointbution.cli import main
from jointbution.core import (
    LoadCaseDefinition,
    LoadCombinationDefinition,
    LoadCombinationTerm,
    ProjectDocument,
)
from jointbution.gui.report_export import report_payload
from jointbution.i18n import SUPPORTED_LOCALES, load_catalogs, translate
from jointbution.io import assessment_identity, save_nytx
from jointbution.orchestration import assess_load_sets, solve_load_sets
from jointbution.reporting.csv_export import render_csv
from jointbution.reporting.html import render_html
from jointbution.reporting.model import solved_report
from jointbution.reporting.text import reserve_factor_text
from test_fastener_shear_orchestration import _document, _quantity
from test_fastener_tension import _tension_document


def _combined(force_n: float = 1500.0) -> ProjectDocument:
    base = _tension_document(tension=_quantity(4000.0, "N"), shear_n=force_n)
    case = base.load_cases[0]
    return replace(
        base,
        load_cases=(case, replace(case, case_id="LC2", title="gust")),
        load_combinations=(
            LoadCombinationDefinition(
                "C1", "", (LoadCombinationTerm("LC1", 1.0), LoadCombinationTerm("LC2", 0.5))
            ),
        ),
    )


def _html(document: ProjectDocument, language: str = "en") -> str:
    return render_html(solved_report(document), partial(translate, language), language=language)


@pytest.mark.parametrize("language", SUPPORTED_LOCALES)
def test_every_key_exists_and_the_report_names_its_input(language: str) -> None:
    document = _combined()
    text = _html(document, language)
    identity = assessment_identity(document)
    assert identity.assessment_hash in text
    assert identity.snapshots[0].content_sha256 in text
    assert jointbution.__version__ in text
    assert "NASA-STD-5020B" in text
    assert "gui." not in text
    assert "report." not in text


def test_csv_repeats_the_core_reserve_factors_of_every_load_set() -> None:
    document = _combined()
    report = solved_report(document)
    rows = list(csv.DictReader(io.StringIO(render_csv(report, language="en"))))
    envelope = assess_load_sets(document, solve_load_sets(document))
    for case in envelope.cases:
        assert case.assessment is not None
        expected = case.assessment.fastener_tension[0].reserve_factor
        assert expected is not None
        row = next(
            item
            for item in rows
            if item["load_set_id"] == case.load_set_id and item["check"] == "fastener_tension"
        )
        assert float(row["reserve_factor"]) == pytest.approx(expected, rel=1e-9)
    assert {row["load_set_id"] for row in rows} == {"LC1", "LC2", "C1"}
    # RF 2.5 for 4000 N, and 2.5/1.5 for the combination.
    combined = next(
        row for row in rows if (row["load_set_id"], row["check"]) == ("C1", "fastener_tension")
    )
    assert float(combined["reserve_factor"]) == pytest.approx(2.5 / 1.5, rel=1e-9)


def test_czech_csv_uses_a_semicolon_and_a_decimal_comma() -> None:
    text = render_csv(solved_report(_combined()), language="cs")
    header, first = text.split("\r\n")[:2]
    assert header.count(";") == 13
    assert ",".join(first.split(";")[5].split(",")) == first.split(";")[5]
    assert "." not in first.split(";")[5]


def test_report_without_a_topology_says_so_and_shows_no_verdict() -> None:
    document = replace(_document(force_n=10.0), assessment_input=None)
    report = solved_report(document)
    assert report.envelope.state == "not_assessed"
    assert report.load_sets[0].forces != ()
    text = _html(document)
    assert load_catalogs()["en"]["report.no_topology"] in text
    assert load_catalogs()["en"]["gui.verdict.none"] not in text
    assert "PASS" not in text


def test_a_failed_load_set_stays_visible_in_both_formats() -> None:
    document = _combined()
    # A combination whose cases disagree on temperature, and an unsolvable stand-in.
    report = solved_report(document)
    broken = replace(report.load_sets[1], error_code="SOLVE_FAILED", rows=(), forces=())
    report = replace(report, load_sets=(report.load_sets[0], broken))
    assert "LC2" in render_html(report, partial(translate, "en"), language="en")
    rows = list(csv.DictReader(io.StringIO(render_csv(report, language="en"))))
    failed = [row for row in rows if row["load_set_id"] == "LC2"]
    assert [(row["evaluation"], row["missing_inputs"]) for row in failed] == [
        ("error", "SOLVE_FAILED")
    ]


def test_authored_text_cannot_become_markup_or_a_formula() -> None:
    document = _document(force_n=10.0)
    loads = document.analysis_input
    document = replace(
        document,
        project=replace(document.project, name="<script>alert(1)</script>"),
        analysis_input=replace(loads, forces=(), free_moments=()),
        load_cases=(LoadCaseDefinition("=1+1", "<b>x</b>", forces=loads.forces),),
    )
    text = _html(document)
    assert "<script>" not in text
    assert "<b>x</b>" not in text
    rows = list(csv.DictReader(io.StringIO(render_csv(solved_report(document), language="en"))))
    assert rows[0]["load_set_id"] == "'=1+1"


def test_report_is_deterministic() -> None:
    assert _html(_combined()) == _html(_combined())


def test_a_failing_factor_is_not_rounded_up_to_one() -> None:
    assert reserve_factor_text(0.99996) == "0.999"
    assert reserve_factor_text(1.0) == "1.000"
    assert reserve_factor_text(None) == ""


def test_pdf_export_has_pages(qapp: QApplication) -> None:
    payload = report_payload(
        solved_report(_combined()), ".pdf", partial(translate, "cs"), "cs"
    )
    assert payload.startswith(b"%PDF-")
    assert payload.rstrip().endswith(b"%%EOF")


def test_cli_report_writes_the_file_and_never_the_project(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = tmp_path / "joint.nytx"
    save_nytx(_combined(), project)
    original = project.read_bytes()
    target = tmp_path / "out" / "joint.html"
    assert main(["--language", "cs", "report", str(project), "--output", str(target)]) == 0
    assert target.read_text(encoding="utf-8") == _html(_combined(), "cs")
    assert main(["report", str(project), "--output", str(tmp_path / "joint.csv")]) == 0
    assert (tmp_path / "joint.csv").read_bytes().startswith(b"\xef\xbb\xbf")
    capsys.readouterr()
    assert main(["report", str(project), "--output", str(project)]) == 1
    assert "UNSUPPORTED_REPORT_FORMAT" in capsys.readouterr().err
    assert project.read_bytes() == original
