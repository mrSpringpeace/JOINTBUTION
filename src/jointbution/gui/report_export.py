"""File content of an exported report. Only the PDF needs Qt."""

from __future__ import annotations

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMarginsF
from PySide6.QtGui import QPageLayout, QPageSize, QPdfWriter, QTextDocument

from jointbution.reporting.csv_export import render_csv
from jointbution.reporting.html import render_html
from jointbution.reporting.model import AssessmentReport
from jointbution.reporting.text import Translator


def _pdf(html: str) -> bytes:
    """A4 landscape, so the check table with its details fits the width."""

    content = QByteArray()
    buffer = QBuffer(content)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    writer = QPdfWriter(buffer)
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageOrientation(QPageLayout.Orientation.Landscape)
    # ``print_`` adds its own margin of 2 cm and the page numbers.
    writer.setPageMargins(QMarginsF(0.0, 0.0, 0.0, 0.0), QPageLayout.Unit.Millimeter)
    document = QTextDocument()
    document.setHtml(html)
    document.print_(writer)
    del writer
    buffer.close()
    return bytes(content.data())


def report_payload(
    report: AssessmentReport, suffix: str, tr: Translator, language: str
) -> bytes:
    kind = suffix.lower()
    if kind == ".csv":
        # The byte-order mark tells a spreadsheet that the file is UTF-8.
        return render_csv(report, language=language).encode("utf-8-sig")
    html = render_html(report, tr, language=language)
    if kind == ".pdf":
        return _pdf(html)
    return html.encode("utf-8")
