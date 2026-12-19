from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QGraphicsDropShadowEffect,
    QGraphicsScene,
    QStackedLayout,
    QVBoxLayout,
    QWidget,
)


# @arch mix-browser.cached-shadow-canvas component | en: Renders and caches the antialiased shadow of a rounded surface. | zh: 绘制并缓存圆角表面的抗锯齿阴影。
class _ShadowCanvas(QWidget):
    def __init__(
        self,
        parent: QWidget,
        *,
        panel_inset: int,
        panel_radius: float,
        blur_radius: float,
        color: QColor,
        offset: tuple[float, float],
        resize_delay_ms: int,
    ) -> None:
        super().__init__(parent)
        self._panel_inset = panel_inset
        self._panel_radius = panel_radius
        self._blur_radius = blur_radius
        self._color = QColor(color)
        self._offset = offset
        self._cache = QPixmap()
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents,
            True,
        )

        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(resize_delay_ms)
        self._resize_timer.timeout.connect(self._render_shadow)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._render_shadow()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._resize_timer.start()

    def paintEvent(self, _event) -> None:
        if self._cache.isNull():
            return
        painter = QPainter(self)
        device_pixel_ratio = self._cache.devicePixelRatio()
        if (
            self._cache.width()
            == max(1, round(self.width() * device_pixel_ratio))
            and self._cache.height()
            == max(1, round(self.height() * device_pixel_ratio))
        ):
            painter.drawPixmap(0, 0, self._cache)
            painter.end()
            return
        self._paint_stretched_cache(painter, device_pixel_ratio)
        painter.end()

    def _paint_stretched_cache(
        self,
        painter: QPainter,
        device_pixel_ratio: float,
    ) -> None:
        """Draw the cached shadow stretched to the current widget size.

        Only the straight middle sections change length while the window is
        animating; the rounded corner/shadow caps keep their shape. Handling
        the cache as nine slices keeps the shadow aligned with the surface
        without re-rendering the blur on every frame.
        """
        cache = self._cache
        cache_width = cache.width()
        cache_height = cache.height()
        target_width = self.width()
        target_height = self.height()
        if target_width <= 0 or target_height <= 0:
            return
        cap = max(
            1.0,
            self._panel_inset
            + self._panel_radius
            + self._blur_radius
            + max(abs(self._offset[0]), abs(self._offset[1]))
            + 2.0,
        )
        cap_device = min(
            max(1, round(cap * device_pixel_ratio)),
            cache_width // 2,
            cache_height // 2,
        )
        if cap_device <= 0:
            return
        cap_logical = cap_device / device_pixel_ratio
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        if (
            target_width <= 2 * cap_logical
            or target_height <= 2 * cap_logical
        ):
            painter.drawPixmap(
                QRectF(0, 0, target_width, target_height),
                cache,
                QRectF(0, 0, cache_width, cache_height),
            )
            return
        source_x = (
            0.0,
            float(cap_device),
            float(cache_width - cap_device),
        )
        source_width = (
            float(cap_device),
            float(cache_width - 2 * cap_device),
            float(cap_device),
        )
        target_x = (
            0.0,
            cap_logical,
            target_width - cap_logical,
        )
        target_widths = (
            cap_logical,
            target_width - 2 * cap_logical,
            cap_logical,
        )
        source_y = (
            0.0,
            float(cap_device),
            float(cache_height - cap_device),
        )
        source_height = (
            float(cap_device),
            float(cache_height - 2 * cap_device),
            float(cap_device),
        )
        target_y = (
            0.0,
            cap_logical,
            target_height - cap_logical,
        )
        target_heights = (
            cap_logical,
            target_height - 2 * cap_logical,
            cap_logical,
        )
        for column in range(3):
            for row in range(3):
                if (
                    source_width[column] <= 0
                    or source_height[row] <= 0
                    or target_widths[column] <= 0
                    or target_heights[row] <= 0
                ):
                    continue
                painter.drawPixmap(
                    QRectF(
                        target_x[column],
                        target_y[row],
                        target_widths[column],
                        target_heights[row],
                    ),
                    cache,
                    QRectF(
                        source_x[column],
                        source_y[row],
                        source_width[column],
                        source_height[row],
                    ),
                )

    def _render_shadow(self) -> None:
        width = self.width()
        height = self.height()
        inset = self._panel_inset
        if width <= inset * 2 or height <= inset * 2:
            self._cache = QPixmap()
            self.update()
            return

        device_pixel_ratio = self.devicePixelRatioF()
        cache = QPixmap(
            max(1, round(width * device_pixel_ratio)),
            max(1, round(height * device_pixel_ratio)),
        )
        cache.setDevicePixelRatio(device_pixel_ratio)
        cache.fill(Qt.GlobalColor.transparent)

        scene = QGraphicsScene()
        scene.setItemIndexMethod(QGraphicsScene.ItemIndexMethod.NoIndex)
        scene_rect = QRectF(0, 0, width, height)
        scene.setSceneRect(scene_rect)
        panel_rect = scene_rect.adjusted(inset, inset, -inset, -inset)
        panel_path = QPainterPath()
        panel_path.addRoundedRect(
            panel_rect,
            self._panel_radius,
            self._panel_radius,
        )
        panel = scene.addPath(
            panel_path,
            QPen(Qt.PenStyle.NoPen),
            QBrush(Qt.GlobalColor.white),
        )
        shadow = QGraphicsDropShadowEffect()
        shadow.setBlurRadius(self._blur_radius)
        shadow.setColor(self._color)
        shadow.setOffset(*self._offset)
        panel.setGraphicsEffect(shadow)

        painter = QPainter(cache)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        scene.render(
            painter,
            scene_rect,
            scene_rect,
            Qt.AspectRatioMode.IgnoreAspectRatio,
        )
        painter.end()

        # The scene's white panel is only a source for the drop shadow. Keep
        # the cached image shadow-only so a temporarily stale cache cannot
        # paint square corners outside the rounded content surface while the
        # window height is animating; the content widget paints the panel.
        painter = QPainter(cache)
        painter.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_DestinationOut
        )
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 255))
        painter.drawPath(panel_path)
        painter.end()

        self._cache = cache
        self.update()


# @arch mix-browser.cached-shadow-surface component | en: Hosts a rounded surface with a cached shadow independent of its content. | zh: 承载圆角内容区域，并以缓存绘制与内容分离的阴影。
class CachedShadowSurface(QWidget):
    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        content_margins: tuple[int, int, int, int] = (12, 12, 12, 12),
        panel_inset: int = 12,
        panel_radius: float = 9,
        blur_radius: float = 20,
        color: QColor | None = None,
        offset: tuple[float, float] = (0, 4),
        resize_delay_ms: int = 70,
    ) -> None:
        super().__init__(parent)
        self._content_layout = QVBoxLayout()
        self._content_layout.setContentsMargins(*content_margins)
        self._content_layout.setSpacing(0)
        self._content_widget: QWidget | None = None

        stack = QStackedLayout(self)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setStackingMode(QStackedLayout.StackingMode.StackAll)
        stack.addWidget(
            _ShadowCanvas(
                self,
                panel_inset=panel_inset,
                panel_radius=panel_radius,
                blur_radius=blur_radius,
                color=(
                    color
                    if color is not None
                    else QColor(0, 0, 0, 45)
                ),
                offset=offset,
                resize_delay_ms=resize_delay_ms,
            )
        )

        content_layer = QWidget(self)
        content_layer.setAttribute(
            Qt.WidgetAttribute.WA_TranslucentBackground,
            True,
        )
        content_layer.setLayout(self._content_layout)
        stack.addWidget(content_layer)
        stack.setCurrentWidget(content_layer)

    def panel_global_geometry(self) -> QRect:
        panel = self._content_widget
        if panel is None:
            return QRect()
        return QRect(panel.mapToGlobal(QPoint(0, 0)), panel.size())

    def set_content_widget(self, widget: QWidget) -> None:
        if self._content_widget is not None:
            raise RuntimeError("CachedShadowSurface already has content.")
        self._content_widget = widget
        self._content_layout.addWidget(widget)
