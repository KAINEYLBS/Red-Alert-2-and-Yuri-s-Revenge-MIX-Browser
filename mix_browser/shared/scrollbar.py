"""Shared rounded scrollbars with native scrolling behavior."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QContextMenuEvent, QPainter
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QAbstractSlider,
    QScrollBar,
    QStyle,
    QStyleOptionSlider,
)

from mix_browser.shared.popup_controls import RoundedMenu


STANDARD_WHEEL_SCROLL_STEP = 12
_SHAPE_AWARE_SCROLLBARS_PROPERTY = "_ra2ayrmbShapeAwareScrollbarsInstalled"
_STANDARD_WHEEL_STEP_POLICY_PROPERTY = (
    "_ra2ayrmbStandardWheelStepPolicyInstalled"
)


def configure_standard_wheel_scrollbar(
    scrollbar: QScrollBar,
) -> None:  # @arch mix-browser.standard-wheel-scrollbar utility | en: Applies the shared twelve-pixel wheel step to an application scrollbar. | zh: 为应用滚动条设置统一的 12 像素滚轮步长。
    if not scrollbar.property(_STANDARD_WHEEL_STEP_POLICY_PROPERTY):
        scrollbar.rangeChanged.connect(
            lambda *_args, target=scrollbar: target.setSingleStep(
                STANDARD_WHEEL_SCROLL_STEP
            )
        )
        scrollbar.setProperty(_STANDARD_WHEEL_STEP_POLICY_PROPERTY, True)
    scrollbar.setSingleStep(STANDARD_WHEEL_SCROLL_STEP)


class RoundedScrollBar(QScrollBar):  # @arch mix-browser.rounded-scrollbar component | en: Keeps native scrollbar interaction while drawing a rounded handle and shared context menu. | zh: 保留原生滚动交互，并绘制圆角滑块与统一右键菜单。
    """Keep native scrollbar interaction while drawing a rounded slider."""

    _HANDLE_COLOR = QColor("#b8c4c6")
    _HANDLE_HOVER_COLOR = QColor("#94a6a8")
    _HANDLE_PRESSED_COLOR = QColor("#71898c")
    _HANDLE_DISABLED_COLOR = QColor("#d5ddde")

    def __init__(
        self,
        orientation: Qt.Orientation,
        parent: QAbstractScrollArea,
    ) -> None:
        super().__init__(orientation, parent)
        self.setMouseTracking(True)

    def paintEvent(self, event) -> None:
        del event
        if self.maximum() <= self.minimum():
            return

        option = QStyleOptionSlider()
        self.initStyleOption(option)
        handle_rect = self.style().subControlRect(
            QStyle.ComplexControl.CC_ScrollBar,
            option,
            QStyle.SubControl.SC_ScrollBarSlider,
            self,
        )
        if not handle_rect.isValid():
            return

        handle_rect = handle_rect.adjusted(1, 1, -1, -1)
        if not handle_rect.isValid():
            return

        if not self.isEnabled():
            handle_color = self._HANDLE_DISABLED_COLOR
        elif self.isSliderDown():
            handle_color = self._HANDLE_PRESSED_COLOR
        elif self.underMouse():
            handle_color = self._HANDLE_HOVER_COLOR
        else:
            handle_color = self._HANDLE_COLOR

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(handle_color)
        radius = min(handle_rect.width(), handle_rect.height()) / 2
        painter.drawRoundedRect(handle_rect, radius, radius)
        painter.end()

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        vertical = self.orientation() == Qt.Orientation.Vertical
        start_label = self.tr("Top") if vertical else self.tr("Left edge")
        end_label = self.tr("Bottom") if vertical else self.tr("Right edge")
        page_start_label = (
            self.tr("Page up") if vertical else self.tr("Page left")
        )
        page_end_label = (
            self.tr("Page down") if vertical else self.tr("Page right")
        )
        step_start_label = (
            self.tr("Scroll up") if vertical else self.tr("Scroll left")
        )
        step_end_label = (
            self.tr("Scroll down") if vertical else self.tr("Scroll right")
        )
        menu = RoundedMenu(parent=self.window())
        scroll_here = menu.addAction(self.tr("Scroll here"))
        menu.addSeparator()
        start = menu.addAction(start_label)
        end = menu.addAction(end_label)
        menu.addSeparator()
        page_start = menu.addAction(page_start_label)
        page_end = menu.addAction(page_end_label)
        menu.addSeparator()
        step_start = menu.addAction(step_start_label)
        step_end = menu.addAction(step_end_label)

        scroll_here.triggered.connect(
            lambda: self._scroll_to_position(event.pos())
        )
        start.triggered.connect(lambda: self.setValue(self.minimum()))
        end.triggered.connect(lambda: self.setValue(self.maximum()))
        page_start.triggered.connect(
            lambda: self.triggerAction(
                QAbstractSlider.SliderAction.SliderPageStepSub
            )
        )
        page_end.triggered.connect(
            lambda: self.triggerAction(
                QAbstractSlider.SliderAction.SliderPageStepAdd
            )
        )
        step_start.triggered.connect(
            lambda: self.triggerAction(
                QAbstractSlider.SliderAction.SliderSingleStepSub
            )
        )
        step_end.triggered.connect(
            lambda: self.triggerAction(
                QAbstractSlider.SliderAction.SliderSingleStepAdd
            )
        )
        menu.exec(event.globalPos())
        menu.deleteLater()
        event.accept()

    def _scroll_to_position(self, position) -> None:
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        groove = self.style().subControlRect(
            QStyle.ComplexControl.CC_ScrollBar,
            option,
            QStyle.SubControl.SC_ScrollBarGroove,
            self,
        )
        slider = self.style().subControlRect(
            QStyle.ComplexControl.CC_ScrollBar,
            option,
            QStyle.SubControl.SC_ScrollBarSlider,
            self,
        )
        if self.orientation() == Qt.Orientation.Vertical:
            offset = position.y() - groove.top() - slider.height() // 2
            span = max(1, groove.height() - slider.height())
        else:
            offset = position.x() - groove.left() - slider.width() // 2
            span = max(1, groove.width() - slider.width())
        self.setValue(
            QStyle.sliderValueFromPosition(
                self.minimum(),
                self.maximum(),
                max(0, min(span, offset)),
                span,
                option.upsideDown,
            )
        )


def install_shape_aware_scrollbars(
    scroll_area: QAbstractScrollArea,
) -> None:  # @arch mix-browser.install-rounded-scrollbars utility | en: Installs shared rounded scrollbars with the standard wheel step. | zh: 为滚动区域安装统一圆角滚动条和滚轮步长。
    if scroll_area.property(_SHAPE_AWARE_SCROLLBARS_PROPERTY):
        configure_standard_wheel_scrollbar(scroll_area.verticalScrollBar())
        configure_standard_wheel_scrollbar(scroll_area.horizontalScrollBar())
        return
    vertical = RoundedScrollBar(Qt.Orientation.Vertical, scroll_area)
    horizontal = RoundedScrollBar(Qt.Orientation.Horizontal, scroll_area)
    configure_standard_wheel_scrollbar(vertical)
    configure_standard_wheel_scrollbar(horizontal)
    scroll_area.setVerticalScrollBar(vertical)
    scroll_area.setHorizontalScrollBar(horizontal)
    scroll_area.setProperty(_SHAPE_AWARE_SCROLLBARS_PROPERTY, True)

