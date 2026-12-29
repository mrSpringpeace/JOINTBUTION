"""Scale and dimensions drawn over the joint canvas, in screen pixels.

The scale along the bottom and left edge stays in place while the drawing moves
under it. The dimensions give the spacing of the fasteners: a chain between
neighbouring rows and the total. Coordinates are model millimetres; nothing here
changes them.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from itertools import pairwise

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QPolygonF

from jointbution.gui.theme import ThemeColors

RULER_LEFT_PX = 40.0
RULER_BOTTOM_PX = 20.0
# Room for two rows of dimensions beside the fasteners.
DIMENSION_ROOM_PX = 62.0

_MIN_TICK_PX = 56.0
_FIRST_ROW_PX = 30.0
_ROW_PX = 20.0
_ARROW_PX = 7.0
# Coordinates closer than this are one row; it only absorbs rounding noise.
_SAME_ROW_MM = 1.0e-6


def grid_step(pixels_per_mm: float) -> float:
    """Smallest 1, 2 or 5 times a power of ten that leaves room for the numbers."""

    raw = _MIN_TICK_PX / pixels_per_mm
    decade = 10.0 ** math.floor(math.log10(raw))
    return next(size * decade for size in (1.0, 2.0, 5.0, 10.0) if size * decade >= raw)


def tick_values(first: float, last: float, step: float) -> list[float]:
    """Multiples of ``step`` from ``first`` to ``last``."""

    return [
        round(index * step, 12)
        for index in range(math.ceil(first / step), math.floor(last / step) + 1)
    ]


def rows(coordinates: list[float]) -> list[float]:
    """Distinct coordinates in ascending order."""

    distinct: list[float] = []
    for value in sorted(coordinates):
        if not distinct or value - distinct[-1] > _SAME_ROW_MM:
            distinct.append(value)
    return distinct


def millimetres(value: float) -> str:
    """At most three decimals and no trailing zeros."""

    text = f"{value:.3f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def dimension_rows(
    coordinates: list[float],
    pixels_per_mm: float,
    text_width: Callable[[str], float],
) -> list[list[tuple[float, float, str]]]:
    """Spans to draw, nearest row first: the chain, then the total.

    The chain is left out when one of its numbers does not fit between its
    arrows. The total always stays, and zooming in brings the chain back.
    """

    places = rows(coordinates)
    if len(places) < 2:
        return []
    total = [(places[0], places[-1], millimetres(places[-1] - places[0]))]
    if len(places) == 2:
        return [total]
    chain = [(start, end, millimetres(end - start)) for start, end in pairwise(places)]
    fits = all(
        (end - start) * pixels_per_mm >= text_width(text) + 2.0 * _ARROW_PX
        for start, end, text in chain
    )
    return [chain, total] if fits else [total]


def draw_dimensions(
    painter: QPainter,
    points: list[QPointF],
    radius_px: float,
    pixels_per_mm: float,
    to_view: Callable[[float, float], QPointF],
    colors: ThemeColors,
    font: QFont,
) -> None:
    """Dimension the fastener points (model mm) below and left of the group."""

    if not points:
        return
    metrics = QFontMetricsF(font)
    painter.setFont(font)
    lowest = min(point.y() for point in points)
    leftmost = min(point.x() for point in points)
    corner = to_view(leftmost, lowest)
    first_row = radius_px + _FIRST_ROW_PX

    horizontal = dimension_rows(
        [point.x() for point in points], pixels_per_mm, metrics.horizontalAdvance
    )
    # Extension lines first, so that the numbers stay on top of them.
    if horizontal:
        last_line = corner.y() + first_row + (len(horizontal) - 1) * _ROW_PX
        for value in _extension_places(horizontal):
            foot = min(p.y() for p in points if abs(p.x() - value) <= _SAME_ROW_MM)
            top = to_view(value, foot)
            _draw_extension(
                painter,
                QPointF(top.x(), top.y() + radius_px + 3.0),
                QPointF(top.x(), last_line + 4.0),
                colors,
            )
    for index, spans in enumerate(horizontal):
        line_y = corner.y() + first_row + index * _ROW_PX
        for start, end, text in spans:
            _draw_span(
                painter,
                QPointF(to_view(start, lowest).x(), line_y),
                QPointF(to_view(end, lowest).x(), line_y),
                text,
                colors,
            )

    vertical = dimension_rows(
        [point.y() for point in points], pixels_per_mm, metrics.horizontalAdvance
    )
    if vertical:
        last_line = corner.x() - first_row - (len(vertical) - 1) * _ROW_PX
        for value in _extension_places(vertical):
            foot = min(p.x() for p in points if abs(p.y() - value) <= _SAME_ROW_MM)
            side = to_view(foot, value)
            _draw_extension(
                painter,
                QPointF(side.x() - radius_px - 3.0, side.y()),
                QPointF(last_line - 4.0, side.y()),
                colors,
            )
    for index, spans in enumerate(vertical):
        line_x = corner.x() - first_row - index * _ROW_PX
        for start, end, text in spans:
            _draw_span(
                painter,
                QPointF(line_x, to_view(leftmost, start).y()),
                QPointF(line_x, to_view(leftmost, end).y()),
                text,
                colors,
            )


def _extension_places(drawn: list[list[tuple[float, float, str]]]) -> list[float]:
    return rows([value for spans in drawn for start, end, _ in spans for value in (start, end)])


def _draw_extension(painter: QPainter, start: QPointF, end: QPointF, colors: ThemeColors) -> None:
    painter.setPen(QPen(QColor(colors.border_strong), 1.0))
    painter.drawLine(QLineF(start, end))


def _draw_span(
    painter: QPainter, start: QPointF, end: QPointF, text: str, colors: ThemeColors
) -> None:
    """One dimension line with inner arrows; the number stands above its middle."""

    length = QLineF(start, end).length()
    painter.save()
    painter.translate(start)
    # Text of a vertical dimension reads from the right-hand side of the drawing.
    painter.rotate(-90.0 if abs(end.y() - start.y()) > abs(end.x() - start.x()) else 0.0)
    color = QColor(colors.secondary_text)
    painter.setPen(QPen(color, 1.0))
    painter.drawLine(QLineF(0.0, 0.0, length, 0.0))
    painter.setBrush(color)
    head = min(_ARROW_PX, 0.5 * length)
    for tip, direction in ((0.0, 1.0), (length, -1.0)):
        back = tip + direction * head
        painter.drawPolygon(
            QPolygonF([QPointF(tip, 0.0), QPointF(back, -0.3 * head), QPointF(back, 0.3 * head)])
        )
    metrics = QFontMetricsF(painter.font())
    width = metrics.horizontalAdvance(text)
    # The number stays readable where it crosses an axis or an arrow.
    painter.fillRect(
        QRectF(
            0.5 * (length - width) - 2.0, -2.0 - metrics.ascent(), width + 4.0, metrics.ascent()
        ),
        QColor(colors.canvas_background),
    )
    painter.setPen(QPen(color, 1.0))
    painter.drawText(QPointF(0.5 * (length - width), -3.0), text)
    painter.restore()


def draw_scale(
    painter: QPainter,
    view: QRectF,
    model: QRectF,
    step: float,
    to_view: Callable[[float, float], QPointF],
    colors: ThemeColors,
    font: QFont,
) -> None:
    """Numbers in mm along the bottom and left edge of the view.

    ``model`` holds the visible millimetres with its top at the smallest y.
    """

    bottom = view.bottom() - RULER_BOTTOM_PX
    left = view.left() + RULER_LEFT_PX
    painter.fillRect(
        QRectF(view.left(), bottom, view.width(), RULER_BOTTOM_PX),
        QColor(colors.canvas_background),
    )
    painter.fillRect(
        QRectF(view.left(), view.top(), RULER_LEFT_PX, view.height()),
        QColor(colors.canvas_background),
    )
    painter.setFont(font)
    painter.setPen(QPen(QColor(colors.axis), 1.0))
    painter.drawLine(QLineF(left, bottom, view.right(), bottom))
    painter.drawLine(QLineF(left, view.top(), left, bottom))
    metrics = QFontMetricsF(font)
    for value in tick_values(model.left(), model.right(), step):
        x = to_view(value, 0.0).x()
        half = 0.5 * metrics.horizontalAdvance(millimetres(value))
        if x - half < left or x + half > view.right():
            continue
        painter.drawLine(QLineF(x, bottom, x, bottom + 4.0))
        painter.drawText(QPointF(x - half, bottom + 5.0 + metrics.ascent()), millimetres(value))
    for value in tick_values(model.top(), model.bottom(), step):
        y = to_view(0.0, value).y()
        half = 0.5 * metrics.height()
        if y - half < view.top() or y + half > bottom:
            continue
        painter.drawLine(QLineF(left - 4.0, y, left, y))
        painter.drawText(
            QRectF(view.left(), y - half, RULER_LEFT_PX - 6.0, metrics.height()),
            int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            millimetres(value),
        )
    painter.drawText(
        QRectF(view.left(), bottom, RULER_LEFT_PX - 6.0, RULER_BOTTOM_PX),
        int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
        "mm",
    )
