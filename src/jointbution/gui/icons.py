"""Line icons drawn with QPainter on a 24 x 24 grid. No image files.

Several pixmap scales keep an icon sharp when Windows zooms the display.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

_SCALES = (1.0, 1.5, 2.0, 3.0)
_GRID = 24.0

ICON_NAMES = (
    "new",
    "open",
    "save",
    "undo",
    "redo",
    "report",
    "project",
    "fasteners",
    "loads",
    "members",
    "allowables",
    "fit",
    "coordinates",
)


def _line(painter: QPainter, *points: tuple[float, float]) -> None:
    painter.drawPolyline(QPolygonF([QPointF(x, y) for x, y in points]))


def _polygon(painter: QPainter, tint: QColor, *points: tuple[float, float]) -> None:
    painter.setBrush(tint)
    painter.drawPolygon(QPolygonF([QPointF(x, y) for x, y in points]))
    painter.setBrush(Qt.BrushStyle.NoBrush)


def _curved_arrow(painter: QPainter, mirrored: bool) -> None:
    if mirrored:
        painter.translate(_GRID, 0.0)
        painter.scale(-1.0, 1.0)
    path = QPainterPath(QPointF(5.0, 9.0))
    path.lineTo(14.0, 9.0)
    path.cubicTo(21.0, 9.0, 21.0, 18.5, 14.0, 18.5)
    path.lineTo(9.0, 18.5)
    painter.drawPath(path)
    _line(painter, (8.8, 5.0), (4.8, 9.0), (8.8, 13.0))


def _draw(painter: QPainter, name: str, tint: QColor) -> None:
    if name == "new":
        _polygon(painter, tint, (6, 3.5), (14, 3.5), (18, 7.5), (18, 20.5), (6, 20.5))
        _line(painter, (14, 3.5), (14, 7.5), (18, 7.5))
    elif name == "open":
        _line(painter, (4, 18), (4, 6), (9.5, 6), (11.5, 8.5), (18.5, 8.5), (18.5, 11))
        _polygon(painter, tint, (4, 18.5), (7, 11), (21, 11), (18, 18.5))
    elif name == "save":
        _polygon(painter, tint, (4, 4), (16.5, 4), (20, 7.5), (20, 20), (4, 20))
        painter.drawRect(QRectF(8, 4, 7, 5))
        painter.drawRect(QRectF(7.5, 13, 9, 7))
    elif name == "undo":
        _curved_arrow(painter, mirrored=False)
    elif name == "redo":
        _curved_arrow(painter, mirrored=True)
    elif name == "report":
        _polygon(painter, tint, (5, 3.5), (19, 3.5), (19, 20.5), (5, 20.5))
        for y in (8.0, 12.0, 16.0):
            _line(painter, (8, y), (16, y))
    elif name == "project":
        painter.setBrush(tint)
        painter.drawRoundedRect(QRectF(3.5, 5, 17, 14), 1.5, 1.5)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        _line(painter, (3.5, 9), (20.5, 9))
        _line(painter, (7, 13), (17, 13))
        _line(painter, (7, 16), (13, 16))
    elif name == "fasteners":
        for x in (7.0, 17.0):
            for y in (7.0, 17.0):
                painter.setBrush(tint)
                painter.drawEllipse(QPointF(x, y), 3.2, 3.2)
                painter.setBrush(Qt.BrushStyle.NoBrush)
    elif name == "loads":
        _line(painter, (4, 20), (18.5, 5.5))
        _line(painter, (12, 5), (19, 5), (19, 12))
    elif name == "members":
        _polygon(painter, tint, (3, 9), (15, 9), (15, 12), (3, 12))
        _polygon(painter, tint, (9, 12), (21, 12), (21, 15), (9, 15))
        _line(painter, (12, 5), (12, 19))
        _line(painter, (9.5, 5), (14.5, 5))
        _line(painter, (9.5, 19), (14.5, 19))
    elif name == "allowables":
        _line(painter, (4, 4), (4, 20), (20.5, 20))
        path = QPainterPath(QPointF(4.0, 20.0))
        path.lineTo(8.0, 9.0)
        path.cubicTo(10.0, 5.5, 16.0, 5.0, 19.0, 8.0)
        painter.drawPath(path)
    elif name == "fit":
        _line(painter, (4, 9), (4, 4), (9, 4))
        _line(painter, (15, 4), (20, 4), (20, 9))
        _line(painter, (20, 15), (20, 20), (15, 20))
        _line(painter, (9, 20), (4, 20), (4, 15))
    elif name == "coordinates":
        _line(painter, (4, 4), (4, 20), (20, 20))
        painter.setBrush(tint)
        painter.drawEllipse(QPointF(15.5, 8.5), 2.6, 2.6)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        _line(painter, (7, 8.5), (10, 8.5))
        _line(painter, (15.5, 14), (15.5, 17))
    else:
        raise ValueError(f"Unknown icon {name!r}.")


def _pixmap(name: str, color: str, size: int, scale: float) -> QPixmap:
    pixmap = QPixmap(round(size * scale), round(size * scale))
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.scale(size / _GRID, size / _GRID)
    pen = QPen(QColor(color))
    pen.setWidthF(1.6)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    tint = QColor(color)
    tint.setAlphaF(0.16)
    _draw(painter, name, tint)
    painter.end()
    return pixmap


def line_icon(name: str, *, color: str, checked_color: str, disabled_color: str) -> QIcon:
    """Icon with its own colors for the checked and the disabled state."""

    icon = QIcon()
    for scale in _SCALES:
        for mode, state, shade in (
            (QIcon.Mode.Normal, QIcon.State.Off, color),
            (QIcon.Mode.Normal, QIcon.State.On, checked_color),
            (QIcon.Mode.Disabled, QIcon.State.Off, disabled_color),
        ):
            icon.addPixmap(_pixmap(name, shade, 24, scale), mode, state)
    return icon
