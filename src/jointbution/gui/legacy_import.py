"""Qt-free desktop workflow for importing a legacy ``.nyt`` file to ``.nytx``.

This module does not parse legacy lines or reproduce mapping equations.
Byte decoding, grammar and conversion stay in ``import_legacy_nyt``; atomic
``.nytx`` writing stays in ``save_nytx``. Source bytes are never rewritten.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from jointbution.core.project import ProjectDocument
from jointbution.i18n import MissingMessageKeyError
from jointbution.io.legacy_nyt import (
    LegacyNytImportReport,
    LegacyNytImportResult,
    import_legacy_nyt,
)
from jointbution.io.project_json import save_nytx

LEGACY_IMPORT_ENCODINGS: tuple[str, ...] = ("cp1250", "cp852", "utf-8")
IDENTICAL_SOURCE_TARGET = "IDENTICAL_SOURCE_TARGET"

_WARNING_KEY_PREFIX = "gui.import.warning."
_UNKNOWN_WARNING_KEY = "gui.import.warning.unknown"


class LegacyImportWorkflowError(Exception):
    """Workflow-level refusal raised before the importer or saver is called."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class LegacyImportRequest:
    """Explicit import request. Encoding is never guessed from the path."""

    source: Path
    target: Path
    project_id: str
    encoding: str
    project_name: str | None = None


@dataclass(frozen=True, slots=True)
class LegacyImportMessageCount:
    """One grouped warning code and how many times it occurred."""

    code: str
    count: int


@dataclass(frozen=True, slots=True)
class LegacyImportSummary:
    """Path-free import summary for the desktop report.

    Counts and method identity only. No path, title, raw line, bytes, hash,
    field, record ID or exception text.
    """

    encoding: str
    fastener_count: int
    force_count: int
    free_moment_count: int
    method_id: str
    method_revision: str
    message_counts: tuple[LegacyImportMessageCount, ...]


@dataclass(frozen=True, slots=True)
class LegacyImportOutcome:
    """Imported document, original adapter report, and sanitized summary."""

    document: ProjectDocument
    report: LegacyNytImportReport
    summary: LegacyImportSummary


def _same_resolved_path(left: Path, right: Path) -> bool:
    return os.path.normcase(str(left.resolve())) == os.path.normcase(str(right.resolve()))


def _summarize(imported: LegacyNytImportResult) -> LegacyImportSummary:
    counts: dict[str, int] = {}
    order: list[str] = []
    for message in imported.report.messages:
        code = message.code
        if code not in counts:
            order.append(code)
            counts[code] = 0
        counts[code] += 1
    return LegacyImportSummary(
        encoding=imported.report.encoding,
        fastener_count=imported.report.fastener_count,
        force_count=imported.report.force_count,
        free_moment_count=len(imported.document.analysis_input.free_moments),
        method_id=imported.report.method_id,
        method_revision=imported.report.method_revision,
        message_counts=tuple(
            LegacyImportMessageCount(code=code, count=counts[code]) for code in order
        ),
    )


def run_legacy_import(request: LegacyImportRequest) -> LegacyImportOutcome:
    """Import in memory, then atomically save only the ``.nytx`` target.

    Identical resolved source and target are refused before any read or write
    so a ``.nyt`` path cannot be used as the save destination by accident.
    """

    source = Path(request.source)
    target = Path(request.target)
    if _same_resolved_path(source, target):
        raise LegacyImportWorkflowError(
            IDENTICAL_SOURCE_TARGET,
            "Source and target resolve to the same path.",
        )
    imported = import_legacy_nyt(
        source,
        project_id=request.project_id,
        project_name=request.project_name,
        encoding=request.encoding,
    )
    save_nytx(imported.document, target)
    return LegacyImportOutcome(
        document=imported.document,
        report=imported.report,
        summary=_summarize(imported),
    )


def _warning_explanation(code: str, translate_message: Callable[..., str]) -> str:
    try:
        return translate_message(_WARNING_KEY_PREFIX + code)
    except MissingMessageKeyError:
        return translate_message(_UNKNOWN_WARNING_KEY)


def format_legacy_import_report(
    summary: LegacyImportSummary,
    translate_message: Callable[..., str],
) -> str:
    """Build localized report text from a sanitized summary only."""

    lines = [
        translate_message("gui.import.report.encoding", encoding=summary.encoding),
        translate_message(
            "gui.import.report.fasteners",
            fastener_count=summary.fastener_count,
        ),
        translate_message("gui.import.report.forces", force_count=summary.force_count),
        translate_message(
            "gui.import.report.free_moments",
            free_moment_count=summary.free_moment_count,
        ),
        translate_message(
            "gui.import.report.method",
            method_id=summary.method_id,
            method_revision=summary.method_revision,
        ),
        "",
    ]
    for item in summary.message_counts:
        explanation = _warning_explanation(item.code, translate_message)
        if item.count == 1:
            lines.append(
                translate_message(
                    "gui.import.report.message",
                    code=item.code,
                    explanation=explanation,
                )
            )
        else:
            lines.append(
                translate_message(
                    "gui.import.report.message_counted",
                    code=item.code,
                    count=item.count,
                    explanation=explanation,
                )
            )
    return "\n".join(lines).rstrip()
