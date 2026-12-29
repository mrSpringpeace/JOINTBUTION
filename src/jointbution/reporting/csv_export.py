"""Check rows of every load set as CSV for a spreadsheet.

The Czech file uses a semicolon and a decimal comma, as Czech spreadsheets
expect. Codes are not translated, so the columns can be filtered.
"""

from __future__ import annotations

import csv
import io

from jointbution.reporting.model import AssessmentReport

_COLUMNS = (
    "load_set_id",
    "check",
    "subject",
    "demand_n",
    "capacity_n",
    "reserve_factor",
    "evaluation",
    "applicability",
    "missing_inputs",
    "warnings",
    "method_id",
    "assessment_hash",
    "required",
    "applicability_basis",
)


def _text(value: str | None) -> str:
    """Keep a spreadsheet from running an authored ID as a formula."""

    if value is None:
        return ""
    return f"'{value}" if value.startswith(("=", "+", "-", "@", "\t", "\r")) else value


def render_csv(report: AssessmentReport, *, language: str) -> str:
    czech = language == "cs"

    def number(value: float | None) -> str:
        if value is None:
            return ""
        text = format(value, ".10g")
        return text.replace(".", ",") if czech else text

    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";" if czech else ",", lineterminator="\r\n")
    writer.writerow(_COLUMNS)
    digest = report.identity.assessment_hash
    for load_set in report.load_sets:
        if load_set.error_code is not None:
            # A failed set must stay visible; an absent row would read as a pass.
            failed = [_text(load_set.load_set_id), "", "", "", "", "", "error", ""]
            writer.writerow([*failed, _text(load_set.error_code), "", "", digest, "", ""])
        for row in load_set.rows:
            writer.writerow(
                [
                    _text(load_set.load_set_id),
                    row.kind.value,
                    _text(row.subject),
                    number(row.demand_n),
                    number(row.capacity_n),
                    number(row.reserve_factor),
                    row.evaluation.value,
                    row.applicability.value,
                    " ".join(row.missing_inputs),
                    " ".join(row.warnings),
                    row.method_id or "",
                    digest,
                    "yes" if row.required else "no",
                    row.applicability_basis,
                ]
            )
    return buffer.getvalue()
