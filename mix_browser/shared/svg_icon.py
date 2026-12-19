from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication


_SUPERSAMPLE_FACTOR = 8


# @arch mix-browser.svg-icon utility | en: Rasterizes shared SVG icons into cached target sizes while preserving their aspect ratios | zh: 在保持原始宽高比的前提下将共享 SVG 图标栅格化并缓存目标尺寸
def svg_icon(
    path: Path,
    *,
    sizes: tuple[int, ...] = (12, 16, 18, 20, 24, 32, 48, 64, 96, 128),
) -> QIcon:
    """Return an SVG icon rendered without changing its aspect ratio."""
    if QApplication.instance() is None:
        return QIcon()
    device_pixel_ratios = tuple(
        sorted(
            {
                max(1.0, round(screen.devicePixelRatio(), 2))
                for screen in QApplication.screens()
            }
            or {1.0}
        )
    )
    return _cached_svg_icon(
        str(path.resolve()),
        tuple(sorted(set(sizes))),
        device_pixel_ratios,
    )


def svg_pixmap(
    path: Path,
    logical_size: int,
    *,
    device_pixel_ratio: float | None = None,
    fit_canvas: bool = True,
    supersample_factor: int = _SUPERSAMPLE_FACTOR,
) -> QPixmap:
    """Render one SVG pixmap at an exact logical size and device ratio."""
    if QApplication.instance() is None or logical_size <= 0:
        return QPixmap()
    if device_pixel_ratio is None:
        device_pixel_ratio = max(
            1.0,
            round(QApplication.primaryScreen().devicePixelRatio(), 2)
            if QApplication.primaryScreen() is not None
            else 1.0,
        )
    renderer = QSvgRenderer(str(path.resolve()))
    source_size = renderer.defaultSize()
    if not renderer.isValid() or source_size.isEmpty():
        return QPixmap()
    return _render_svg_pixmap(
        renderer,
        source_size,
        logical_size,
        device_pixel_ratio,
        fit_canvas=fit_canvas,
        supersample_factor=max(1, int(supersample_factor)),
    )


@lru_cache(maxsize=24)
def _cached_svg_icon(
    path: str,
    sizes: tuple[int, ...],
    device_pixel_ratios: tuple[float, ...],
) -> QIcon:
    icon = QIcon()
    renderer = QSvgRenderer(path)
    if not renderer.isValid():
        return icon

    source_size = renderer.defaultSize()
    if source_size.isEmpty():
        return icon

    for device_pixel_ratio in device_pixel_ratios:
        for logical_size in sizes:
            if logical_size <= 0:
                continue
            icon.addPixmap(
                _render_svg_pixmap(
                    renderer,
                    source_size,
                    logical_size,
                    device_pixel_ratio,
                    fit_canvas=True,
                    supersample_factor=_SUPERSAMPLE_FACTOR,
                )
            )
    return icon


def _render_svg_pixmap(
    renderer: QSvgRenderer,
    source_size: QSize,
    logical_size: int,
    device_pixel_ratio: float,
    *,
    fit_canvas: bool,
    supersample_factor: int,
) -> QPixmap:
    target_physical_size = max(1, round(logical_size * device_pixel_ratio))
    target_size = source_size.scaled(
        QSize(target_physical_size, target_physical_size),
        Qt.AspectRatioMode.KeepAspectRatio,
    )
    final_size = (
        QSize(target_physical_size, target_physical_size)
        if fit_canvas
        else target_size
    )
    supersampled_size = QSize(
        final_size.width() * supersample_factor,
        final_size.height() * supersample_factor,
    )
    canvas_size = supersampled_size
    content_size = (
        target_size.scaled(
            canvas_size,
            Qt.AspectRatioMode.KeepAspectRatio,
        )
        if fit_canvas
        else canvas_size
    )
    image = QImage(
        canvas_size,
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    renderer.render(painter, _centered_rect(canvas_size, content_size))
    painter.end()
    final_image = (
        image
        if supersample_factor == 1
        else image.scaled(
            final_size,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    )
    pixmap = QPixmap.fromImage(final_image)
    pixmap.setDevicePixelRatio(device_pixel_ratio)
    return pixmap


def _centered_rect(canvas_size: QSize, content_size: QSize) -> QRect:
    return QRect(
        (canvas_size.width() - content_size.width()) // 2,
        (canvas_size.height() - content_size.height()) // 2,
        content_size.width(),
        content_size.height(),
    )
