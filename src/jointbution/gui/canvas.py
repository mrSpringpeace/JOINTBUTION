"""QGraphicsView rendering of authored geometry and already computed results.

The canvas never derives fastener forces. Arrows are drawn from components
supplied by the caller. Scene y is inverted so +Y is up. Theme colors are a
display preference: recoloring must not change zoom or authored scene data.

The drawing fills the view until the user zooms or drags it. From then on a
resize or an edit keeps their view; ``fit_to_view`` or a double click returns
to the fitted one. Labels have a fixed size on screen, so they are anchored
to a model point and shifted in pixels, never in millimetres.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QMouseEvent,
    QPainter,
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

from jointbution.gui.theme import GREY_COLORS, ThemeColors

# Room for labels that stick out of the model bounds, in screen pixels.
_FIT_MARGIN_PX = 26.0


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
        self._colors = GREY_COLORS
        self._user_view = False
        self.setBackgroundBrush(QColor(self._colors.canvas_background))
        self._fasteners: tuple[CanvasFastener, ...] = ()
        self._forces: tuple[CanvasForce, ...] = ()
        self._results: tuple[CanvasResultArrow, ...] = ()
        self._label_font = QFont("Segoe UI", 8)
        self._arrow_bounds = QRectF()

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
    ) -> None:
        self._fasteners = fasteners
        self._forces = forces
        self._results = results
        self._rebuild(preserve_view=self._user_view)

    def fit_to_view(self) -> None:
        """Show the whole joint and follow later resizes again."""

        self._user_view = False
        self._fit()

    def _fit(self) -> None:
        rect = self._scene.sceneRect()
        width = self.viewport().width() - 2.0 * _FIT_MARGIN_PX
        height = self.viewport().height() - 2.0 * _FIT_MARGIN_PX
        if rect.isEmpty() or width <= 0.0 or height <= 0.0:
            return
        factor = min(width / rect.width(), height / rect.height())
        self.setTransform(QTransform.fromScale(factor, factor))
        self.centerOn(rect.center())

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
        self._draw_grid(bounds)
        self._draw_axes(bounds)
        max_load = self._max_arrow_magnitude()
        arrow_span = max(bounds.width(), bounds.height()) * 0.22
        for force in self._forces:
            self._draw_arrow(
                force.x_mm,
                force.y_mm,
                force.fx_n,
                force.fy_n,
                QColor(self._colors.force),
                max_load,
                arrow_span,
            )
        for result in self._results:
            self._draw_arrow(
                result.x_mm,
                result.y_mm,
                result.qx_n,
                result.qy_n,
                QColor(self._colors.result),
                max_load,
                arrow_span,
            )
        radius = max(1.6, 0.03 * max(bounds.width(), bounds.height()))
        for fastener in self._fasteners:
            self._draw_fastener(fastener, radius)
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
        self._add_label(x1, 0.0, "+X", dx_px=-20.0, dy_px=3.0)
        self._add_label(0.0, -y1, "+Y", dx_px=5.0, dy_px=-2.0)

    def _draw_grid(self, bounds: QRectF) -> None:
        """Lines at a round spacing of about a tenth of the drawing."""

        raw = max(bounds.width(), bounds.height()) / 10.0
        decade = 10.0 ** math.floor(math.log10(raw))
        step = next(size * decade for size in (1.0, 2.0, 5.0, 10.0) if size * decade >= raw)
        pen = QPen(QColor(self._colors.grid))
        pen.setWidthF(0.0)
        for index in range(math.ceil(bounds.left() / step), math.floor(bounds.right() / step) + 1):
            self._scene.addLine(index * step, -bounds.top(), index * step, -bounds.bottom(), pen)
        for index in range(math.ceil(bounds.top() / step), math.floor(bounds.bottom() / step) + 1):
            self._scene.addLine(bounds.left(), -index * step, bounds.right(), -index * step, pen)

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
            point.x() + radius, point.y() + radius, fastener.fastener_id, dx_px=2.0, dy_px=-2.0
        )

    def _draw_arrow(
        self,
        x_mm: float,
        y_mm: float,
        vx: float,
        vy: float,
        color: QColor,
        max_magnitude: float,
        arrow_span: float,
    ) -> None:
        magnitude = math.hypot(vx, vy)
        if magnitude == 0.0 or not math.isfinite(magnitude) or max_magnitude <= 0.0:
            return
        if not math.isfinite(x_mm) or not math.isfinite(y_mm):
            return
        length = arrow_span * (magnitude / max_magnitude)
        if length == 0.0 or not math.isfinite(length):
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
        # Never longer than the arrow, so a small force keeps its direction.
        head = min(0.16 * arrow_span, 0.6 * length)
        left = QPointF(
            end.x() - head * math.cos(heading - 0.4),
            end.y() - head * math.sin(heading - 0.4),
        )
        right = QPointF(
            end.x() - head * math.cos(heading + 0.4),
            end.y() - head * math.sin(heading + 0.4),
        )
        self._scene.addPolygon(QPolygonF([end, left, right]), pen, color)

    def _add_label(
        self,
        x_scene: float,
        y_scene: float,
        text: str,
        *,
        dx_px: float,
        dy_px: float,
    ) -> None:
        """Put text at a scene point, shifted by screen pixels."""

        item = QGraphicsSimpleTextItem(text)
        item.setFont(self._label_font)
        brush = self._colors.axis if text in {"+X", "+Y"} else self._colors.fastener
        item.setBrush(QColor(brush))
        item.setPos(x_scene, y_scene)
        item.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
        item.setTransform(QTransform.fromTranslate(dx_px, dy_px))
        self._scene.addItem(item)
