"""Millimetre scale drawn over the joint canvas, in screen pixels.

The scale along the bottom and left edge stays in place while the drawing moves
under it. Coordinates are model millimetres; nothing here changes them.
"""

from __future__ import annotations

import math
from collections.abc import Callable

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen

from jointbution.gui.theme import ThemeColors

RULER_LEFT_PX = 40.0
RULER_BOTTOM_PX = 20.0

_MIN_TICK_PX = 56.0


def grid_step(pixels_per_mm: float) -> float:
    """Smallest 1, 2 or 5 times a power of ten that leaves room for the numbers."""

    raw = _MIN_TICK_PX / pixels_per_mm
    decade = 10.0 ** math.floor(math.log10(raw))
    return next(size * decade for size in (1.0, 2.0, 5.0, 10.0) if size * decade >= raw)


def drawn_size(value: float, largest: float, least: float, most: float) -> float:
    """Size of a load symbol between ``least`` and ``most``.

    The largest value gets ``most`` and a value near zero gets ``least``, evenly in
    between. So a small load stays visible beside a large one and a larger load is
    never drawn smaller. The size is not proportional to the value; the numbers are
    in the tables. Zero has no size.
    """

    if value <= 0.0 or largest <= 0.0 or not math.isfinite(value / largest):
        return 0.0
    return least + (most - least) * min(value / largest, 1.0)


def tick_values(first: float, last: float, step: float) -> list[float]:
    """Multiples of ``step`` from ``first`` to ``last``."""

    return [
        round(index * step, 12)
        for index in range(math.ceil(first / step), math.floor(last / step) + 1)
    ]


def millimetres(value: float) -> str:
    """At most three decimals and no trailing zeros."""

    text = f"{value:.3f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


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
