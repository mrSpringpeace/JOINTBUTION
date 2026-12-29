"""QGraphicsView rendering of authored geometry and already computed results.

The canvas never derives fastener forces. Arrows are drawn from components
supplied by the caller. Scene y is inverted so +Y is up. Theme colors are a
display preference: recoloring must not change zoom or authored scene data.

The drawing fills the view until the user zooms or drags it. From then on a
resize or an edit keeps their view; ``fit_to_view`` or a double click returns
to the fitted one. Labels have a fixed size on screen, so they are anchored
to a model point and shifted in pixels, never in millimetres. The scale comes
from ``canvas_scale``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QLineF, QMarginsF, QPointF, QRect, QRectF, QSizeF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QResizeEvent,
    QTransform,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QWidget,
)

from jointbution.gui.canvas_scale import (
    RULER_BOTTOM_PX,
    RULER_LEFT_PX,
    draw_scale,
    drawn_size,
    grid_step,
    millimetres,
    tick_values,
)
from jointbution.gui.theme import GREY_COLORS, ThemeColors

# Least room around the model bounds, in screen pixels. Longer labels get more.
_FIT_MARGIN_PX = 26.0
_LABEL_GAP_PX = 4.0

# Sizes of the load symbols as a part of the longer side of the model bounds.
# The shortest arrow still reaches out of the fastener symbol (0.03).
_ARROW_LEAST = 0.08
_ARROW_MOST = 0.22
_ARROW_HEAD = 0.035
_MOMENT_LEAST = 0.07
_MOMENT_MOST = 0.12
_MOMENT_STEP = 0.02
# A fastener force below this part of the largest one is rounding noise of the solver.
_NOISE = 1.0e-9


@dataclass(frozen=True, slots=True)
class CanvasFastener:
    fastener_id: str
    x_mm: float
    y_mm: float


@dataclass(frozen=True, slots=True)
class CanvasForce:
    load_id: str
    fx_n: float
    fy_n: float
    x_mm: float
    y_mm: float


@dataclass(frozen=True, slots=True)
class CanvasMoment:
    load_id: str
    mz_n_mm: float


@dataclass(frozen=True, slots=True)
class CanvasResultArrow:
    fastener_id: str
    x_mm: float
    y_mm: float
    qx_n: float
    qy_n: float


def _scene_point(x_mm: float, y_mm: float) -> QPointF:
    return QPointF(x_mm, -y_mm)


class JointCanvas(QGraphicsView):
    """Equal-aspect pannable canvas. Zoom and pan do not edit the document."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("canvas")
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        # The scale stays in place, so a drag must repaint more than the moved strip.
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self._colors = GREY_COLORS
        self._user_view = False
        self.setBackgroundBrush(QColor(self._colors.canvas_background))
        self._fasteners: tuple[CanvasFastener, ...] = ()
        self._forces: tuple[CanvasForce, ...] = ()
        self._results: tuple[CanvasResultArrow, ...] = ()
        self._moments: tuple[CanvasMoment, ...] = ()
        self._label_font = QFont("Segoe UI", 8)
        self._arrow_bounds = QRectF()
        self._room = self._least_room()
        self._show_coordinates = False

    def apply_theme(self, colors: ThemeColors) -> None:
        """Recolor the current scene without touching zoom or project data.

        Labels follow the same resolved appearance as the rest of the window.
        """

        self._colors = colors
        self.setBackgroundBrush(QColor(colors.canvas_background))
        self._rebuild(preserve_view=True)

    def set_scene_data(
        self,
        fasteners: tuple[CanvasFastener, ...],
        forces: tuple[CanvasForce, ...],
        results: tuple[CanvasResultArrow, ...],
        moments: tuple[CanvasMoment, ...] = (),
    ) -> None:
        self._fasteners = fasteners
        self._forces = forces
        self._results = results
        self._moments = moments
        self._rebuild(preserve_view=self._user_view)

    def set_show_coordinates(self, shown: bool) -> None:
        """Write X and Y in mm under the name of every fastener and load."""

        self._show_coordinates = shown
        self._rebuild(preserve_view=self._user_view)

    def fit_to_view(self) -> None:
        """Show the whole joint and follow later resizes again."""

        self._user_view = False
        self._fit()

    def _fit(self) -> None:
        rect = self._scene.sceneRect()
        room = self._room
        width = self.viewport().width() - room.left() - room.right()
        height = self.viewport().height() - room.top() - room.bottom()
        if rect.isEmpty() or width <= 0.0 or height <= 0.0:
            return
        factor = min(width / rect.width(), height / rect.height())
        self.setTransform(QTransform.fromScale(factor, factor))
        self._reserve_room()
        self.centerOn(self.sceneRect().center())

    def _reserve_room(self) -> None:
        """Extend the visible area by the room for the scale and the labels."""

        factor = self.transform().m11()
        # One pixel less than the fit leaves free, so no scroll bar appears.
        self.setSceneRect(
            self._scene.sceneRect().adjusted(
                -(self._room.left() - 1.0) / factor,
                -(self._room.top() - 1.0) / factor,
                (self._room.right() - 1.0) / factor,
                (self._room.bottom() - 1.0) / factor,
            )
        )

    @staticmethod
    def _least_room() -> QMarginsF:
        return QMarginsF(
            RULER_LEFT_PX + _FIT_MARGIN_PX,
            _FIT_MARGIN_PX,
            _FIT_MARGIN_PX,
            RULER_BOTTOM_PX + _FIT_MARGIN_PX,
        )

    def view_point(self, x_mm: float, y_mm: float) -> QPointF:
        """Model point in viewport pixels, not rounded."""

        return self.viewportTransform().map(_scene_point(x_mm, y_mm))

    def fastener_radius_mm(self) -> float:
        """Radius of the drawn symbol. It is not the hole or shank size."""

        bounds = self.bounding_rect_mm()
        return max(1.6, 0.03 * max(bounds.width(), bounds.height()))

    def drawBackground(self, painter: QPainter, rect: QRectF | QRect) -> None:
        super().drawBackground(painter, rect)
        area = QRectF(rect)
        step = grid_step(self.transform().m11())
        pen = QPen(QColor(self._colors.grid))
        pen.setWidthF(0.0)
        painter.setPen(pen)
        for x in tick_values(area.left(), area.right(), step):
            painter.drawLine(QLineF(x, area.top(), x, area.bottom()))
        for y in tick_values(area.top(), area.bottom(), step):
            painter.drawLine(QLineF(area.left(), y, area.right(), y))

    def drawForeground(self, painter: QPainter, rect: QRectF | QRect) -> None:
        super().drawForeground(painter, rect)
        pixels_per_mm = self.transform().m11()
        view = QRectF(self.viewport().rect())
        inverse, _ = self.viewportTransform().inverted()
        seen = inverse.mapRect(view)
        painter.save()
        painter.resetTransform()
        draw_scale(
            painter,
            view,
            QRectF(seen.left(), -seen.bottom(), seen.width(), seen.height()),
            grid_step(pixels_per_mm),
            self.view_point,
            self._colors,
            self._label_font,
        )
        painter.restore()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if not self._user_view:
            self._fit()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        self.fit_to_view()
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._user_view = True
        super().mouseMoveEvent(event)

    def bounding_rect_mm(self) -> QRectF:
        """Axis-aligned bounds in model millimetres, including force points."""

        xs = [0.0]
        ys = [0.0]
        for fastener in self._fasteners:
            xs.append(fastener.x_mm)
            ys.append(fastener.y_mm)
        for force in self._forces:
            xs.append(force.x_mm)
            ys.append(force.y_mm)
        for result in self._results:
            xs.append(result.x_mm)
            ys.append(result.y_mm)
        min_x = min(xs)
        max_x = max(xs)
        min_y = min(ys)
        max_y = max(ys)
        span = max(max_x - min_x, max_y - min_y, 1.0)
        pad = max(5.0, 0.08 * span)
        width = (max_x - min_x) + 2.0 * pad
        height = (max_y - min_y) + 2.0 * pad
        return QRectF(min_x - pad, min_y - pad, width, height)

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta == 0:
            event.ignore()
            return
        factor = 1.12 if delta > 0 else (1.0 / 1.12)
        self._user_view = True
        self.scale(factor, factor)
        event.accept()

    def _rebuild(self, *, preserve_view: bool) -> None:
        view_transform = self.transform()
        horizontal = self.horizontalScrollBar().value()
        vertical = self.verticalScrollBar().value()
        self._scene.clear()
        bounds = self.bounding_rect_mm()
        self._arrow_bounds = QRectF()
        self._room = self._least_room()
        self._draw_axes(bounds)
        max_load = self._max_arrow_magnitude()
        extent = max(bounds.width(), bounds.height())
        for force in self._forces:
            self._draw_arrow(
                force.x_mm,
                force.y_mm,
                force.fx_n,
                force.fy_n,
                QColor(self._colors.force),
                max_load,
                extent,
            )
        self._draw_moments(extent)
        for result in self._results:
            if math.hypot(result.qx_n, result.qy_n) < _NOISE * max_load:
                continue
            self._draw_arrow(
                result.x_mm,
                result.y_mm,
                result.qx_n,
                result.qy_n,
                QColor(self._colors.result),
                max_load,
                extent,
            )
        radius = self.fastener_radius_mm()
        for fastener in self._fasteners:
            self._draw_fastener(fastener, radius)
        for force in self._forces:
            self._label_force(force, radius)
        scene_rect = QRectF(
            bounds.left(),
            -bounds.bottom(),
            bounds.width(),
            bounds.height(),
        )
        # Arrows may leave the bounds of their points.
        self._scene.setSceneRect(scene_rect.united(self._arrow_bounds))
        if preserve_view:
            self.setTransform(view_transform)
            self._reserve_room()
            self.horizontalScrollBar().setValue(horizontal)
            self.verticalScrollBar().setValue(vertical)
            return
        self._fit()

    def _max_arrow_magnitude(self) -> float:
        magnitudes: list[float] = [0.0]
        for force in self._forces:
            magnitudes.append(math.hypot(force.fx_n, force.fy_n))
        for result in self._results:
            magnitudes.append(math.hypot(result.qx_n, result.qy_n))
        finite = [value for value in magnitudes if math.isfinite(value)]
        return max(finite) if finite else 0.0

    def _draw_axes(self, bounds: QRectF) -> None:
        pen = QPen(QColor(self._colors.axis))
        pen.setWidthF(0.0)
        x0 = bounds.left()
        x1 = bounds.right()
        y0 = bounds.top()
        y1 = bounds.bottom()
        self._scene.addLine(x0, 0.0, x1, 0.0, pen)
        self._scene.addLine(0.0, -y0, 0.0, -y1, pen)
        # Beside the axis ends: X below its line, Y right of its line.
        self._add_label(x1, 0.0, "+X", dx_px=-20.0, dy_px=3.0, color=self._colors.axis)
        self._add_label(0.0, -y1, "+Y", dx_px=5.0, dy_px=-2.0, color=self._colors.axis)

    def _draw_fastener(self, fastener: CanvasFastener, radius: float) -> None:
        point = _scene_point(fastener.x_mm, fastener.y_mm)
        color = QColor(self._colors.fastener)
        pen = QPen(color, 1.6)
        pen.setCosmetic(True)
        self._scene.addEllipse(
            point.x() - radius,
            point.y() - radius,
            2.0 * radius,
            2.0 * radius,
            pen,
        )
        # A cross marks the axis even when the hole is small on screen.
        self._scene.addLine(point.x() - radius, point.y(), point.x() + radius, point.y(), pen)
        self._scene.addLine(point.x(), point.y() - radius, point.x(), point.y() + radius, pen)
        self._add_label(
            point.x() + radius,
            point.y() + radius,
            self._label_text(fastener.fastener_id, fastener.x_mm, fastener.y_mm),
            dx_px=2.0,
            dy_px=-2.0,
        )

    def _label_text(self, name: str, x_mm: float, y_mm: float) -> str:
        if not self._show_coordinates:
            return name
        return f"{name}\n[{millimetres(x_mm)}; {millimetres(y_mm)}]"

    def _label_force(self, force: CanvasForce, radius: float) -> None:
        """Name a load behind the start of its arrow, where the load acts.

        A zero load has no arrow and no name.
        """

        magnitude = math.hypot(force.fx_n, force.fy_n)
        if magnitude == 0.0 or not math.isfinite(magnitude):
            return
        point = _scene_point(force.x_mm, force.y_mm)
        text = self._label_text(force.load_id, force.x_mm, force.y_mm)
        size = self._text_size(text)
        on_fastener = any(
            math.hypot(item.x_mm - force.x_mm, item.y_mm - force.y_mm) < radius
            for item in self._fasteners
        )
        if on_fastener:
            # The fastener has its name below right. The load goes above the symbol,
            # to the side that its arrow does not point to.
            on_right = force.fx_n < 0.0
            self._add_label(
                point.x() + (radius if on_right else -radius),
                point.y() - radius,
                text,
                dx_px=2.0 if on_right else -size.width() - 2.0,
                dy_px=-size.height(),
                color=self._colors.force,
            )
            return
        # Away from the arrow, in scene directions (+y is down).
        away_x = -force.fx_n / magnitude
        away_y = force.fy_n / magnitude
        self._add_label(
            point.x(),
            point.y(),
            text,
            dx_px=away_x * (0.5 * size.width() + _LABEL_GAP_PX) - 0.5 * size.width(),
            dy_px=away_y * (0.5 * size.height() + _LABEL_GAP_PX) - 0.5 * size.height(),
            color=self._colors.force,
        )

    def _text_size(self, text: str) -> QSizeF:
        item = QGraphicsSimpleTextItem(text)
        item.setFont(self._label_font)
        return item.boundingRect().size()

    def _draw_arrow(
        self,
        x_mm: float,
        y_mm: float,
        vx: float,
        vy: float,
        color: QColor,
        max_magnitude: float,
        extent: float,
    ) -> None:
        magnitude = math.hypot(vx, vy)
        if magnitude == 0.0 or not math.isfinite(magnitude) or max_magnitude <= 0.0:
            return
        if not math.isfinite(x_mm) or not math.isfinite(y_mm):
            return
        length = drawn_size(magnitude, max_magnitude, _ARROW_LEAST * extent, _ARROW_MOST * extent)
        if length == 0.0:
            return
        ux = vx / magnitude
        uy = vy / magnitude
        start = _scene_point(x_mm, y_mm)
        end = _scene_point(x_mm + ux * length, y_mm + uy * length)
        self._arrow_bounds = self._arrow_bounds.united(QRectF(start, end).normalized())
        pen = QPen(color, 2.0)
        pen.setCosmetic(True)
        self._scene.addLine(QLineF(start, end), pen)
        dx_scene = end.x() - start.x()
        dy_scene = end.y() - start.y()
        heading = math.atan2(dy_scene, dx_scene)
        self._draw_head(end, heading, _ARROW_HEAD * extent, color)

    def _draw_head(self, end: QPointF, heading: float, head: float, color: QColor) -> None:
        """Arrow head with its tip at ``end``. The heading is a scene angle in radians."""

        pen = QPen(color, 2.0)
        pen.setCosmetic(True)
        left = QPointF(
            end.x() - head * math.cos(heading - 0.4),
            end.y() - head * math.sin(heading - 0.4),
        )
        right = QPointF(
            end.x() - head * math.cos(heading + 0.4),
            end.y() - head * math.sin(heading + 0.4),
        )
        self._scene.addPolygon(QPolygonF([end, left, right]), pen, color)

    def _draw_moments(self, extent: float) -> None:
        """Arc arrows around the origin; positive Mz turns counter-clockwise.

        A free moment has no point of action, so the origin is only a place to draw
        it. Several moments get separate radii, the largest moment outside.
        """

        shown = sorted(
            (item for item in self._moments if item.mz_n_mm != 0.0 and math.isfinite(item.mz_n_mm)),
            key=lambda item: abs(item.mz_n_mm),
        )
        if not shown:
            return
        color = QColor(self._colors.force)
        pen = QPen(color, 2.0)
        pen.setCosmetic(True)
        head = _ARROW_HEAD * extent
        largest = abs(shown[-1].mz_n_mm)
        radius = 0.0
        for item in shown:
            size = drawn_size(
                abs(item.mz_n_mm), largest, _MOMENT_LEAST * extent, _MOMENT_MOST * extent
            )
            radius = max(size, radius + _MOMENT_STEP * extent) if radius else size
            turn = 1.0 if item.mz_n_mm > 0.0 else -1.0
            # Qt measures arc angles counter-clockwise on screen. The gap is at +X.
            start_deg = 45.0 * turn
            sweep_deg = 270.0 * turn
            circle = QRectF(-radius, -radius, 2.0 * radius, 2.0 * radius)
            path = QPainterPath()
            path.arcMoveTo(circle, start_deg)
            path.arcTo(circle, start_deg, sweep_deg)
            self._scene.addPath(path, pen)
            self._arrow_bounds = self._arrow_bounds.united(circle)
            # The arc ends 45 degrees below or above +X, heading back to the gap.
            along = QPointF(math.sqrt(0.5), -turn * math.sqrt(0.5))
            tip = path.currentPosition() + along * head
            self._draw_head(tip, math.atan2(along.y(), along.x()), head, color)
        corner = -radius * math.sqrt(0.5)
        for index, item in enumerate(shown):
            size_px = self._text_size(item.load_id)
            self._add_label(
                corner,
                corner,
                item.load_id,
                dx_px=-size_px.width() - 2.0,
                dy_px=-size_px.height() * (index + 1),
                color=self._colors.force,
            )

    def _add_label(
        self,
        x_scene: float,
        y_scene: float,
        text: str,
        *,
        dx_px: float,
        dy_px: float,
        color: str | None = None,
    ) -> None:
        """Put text at a scene point, shifted by screen pixels."""

        item = QGraphicsSimpleTextItem(text)
        item.setFont(self._label_font)
        item.setBrush(QColor(color or self._colors.fastener))
        item.setPos(x_scene, y_scene)
        item.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
        item.setTransform(QTransform.fromTranslate(dx_px, dy_px))
        self._scene.addItem(item)
        size = item.boundingRect().size()
        self._room = QMarginsF(
            max(self._room.left(), RULER_LEFT_PX - dx_px),
            max(self._room.top(), -dy_px),
            max(self._room.right(), dx_px + size.width()),
            max(self._room.bottom(), RULER_BOTTOM_PX + dy_px + size.height()),
        )
