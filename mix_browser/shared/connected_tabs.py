from __future__ import annotations

from PySide6.QtCore import (
    QEvent,
    QEasingCurve,
    QPropertyAnimation,
    QRectF,
    QSize,
    QObject,
    QTimer,
    Signal,
    Qt,
)
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QScrollArea,
    QStackedLayout,
    QTabBar,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

DYNAMIC_TAB_DIALOG_MAXIMUM_HEIGHT = 640


# @arch mix-browser.configure-tab-page-layout utility | en: Keeps tab page widgets and child layouts at their natural height and aligned to the top | zh: 让标签页控件及子布局保持自然高度并靠上排列
def configure_tab_page_layout(page: QWidget) -> None:
    page_layout = page.layout()
    if page_layout is None:
        return
    for index in range(page_layout.count()):
        item = page_layout.itemAt(index)
        widget = item.widget()
        child_layout = item.layout()
        if widget is not None:
            page_layout.setAlignment(widget, Qt.AlignmentFlag.AlignTop)
        elif child_layout is not None:
            page_layout.setAlignment(child_layout, Qt.AlignmentFlag.AlignTop)


# @arch mix-browser.tab-page-height-for-width utility | en: Measures a tab page from its items' wrapped heights at the available content width | zh: 按标签页可用内容宽度和各项换行后的高度测量页面
def tab_page_height_for_width(page: QWidget, available_width: int) -> int:
    page_layout = page.layout()
    if page_layout is None:
        return page.sizeHint().height()
    page_layout.activate()
    margins = page_layout.contentsMargins()
    content_width = max(
        0,
        available_width - margins.left() - margins.right(),
    )
    natural_height = margins.top() + margins.bottom()
    item_heights: list[int] = []
    for index in range(page_layout.count()):
        item = page_layout.itemAt(index)
        if (
            isinstance(page_layout, QVBoxLayout)
            and page_layout.stretch(index) > 0
            and item.spacerItem() is not None
        ):
            continue
        item_heights.append(_tab_item_height_for_width(item, content_width))
    natural_height += sum(item_heights)
    natural_height += page_layout.spacing() * max(0, len(item_heights) - 1)
    return natural_height


def _fixed_widget_height(widget: QWidget) -> int:
    """Return the height a non-stretching widget settles to in a layout.

    The stylesheet can impose a minimum height that is larger than the
    widget's sizeHint (for example the tab strip's fixed 26 px height), so
    using sizeHint alone undercounts the surrounding dialog chrome.
    """
    return max(
        0,
        widget.minimumSizeHint().height(),
        widget.minimumSize().height(),
        min(widget.sizeHint().height(), widget.maximumSize().height()),
    )


def _tab_item_height_for_width(item, available_width: int) -> int:
    widget = item.widget()
    if isinstance(widget, QScrollArea) and widget.widget() is not None:
        content = widget.widget()
        content_height = tab_page_height_for_width(content, available_width)
        frame = 2 * widget.frameWidth()
        return content_height + frame
    if item.hasHeightForWidth():
        return item.heightForWidth(max(0, available_width))
    return item.sizeHint().height()


# @arch mix-browser.connected-tab-bar component | en: Draws a full-width baseline with a gap beneath the active tab | zh: 绘制全宽分界线，并在当前标签下方留出缺口
class ConnectedTabBar(QTabBar):
    _BASE_LINE_COLOR = QColor("#d7dfe6")

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setDrawBase(False)
        self.setExpanding(False)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)

        painter = QPainter(self)
        painter.setPen(self._BASE_LINE_COLOR)
        baseline_y = self.height() - 1
        selected_index = self.currentIndex()
        if selected_index < 0:
            painter.drawLine(0, baseline_y, self.width() - 1, baseline_y)
            painter.end()
            return

        selected_rect = self.tabRect(selected_index)
        left_end = selected_rect.left() - 1
        right_start = selected_rect.right() + 1
        if left_end >= 0:
            painter.drawLine(0, baseline_y, left_end, baseline_y)
        if right_start < self.width():
            painter.drawLine(
                right_start,
                baseline_y,
                self.width() - 1,
                baseline_y,
            )
        painter.end()


# @arch mix-browser.connected-tabs-surface component | en: Paints a continuous border around the connected tab content surface | zh: 为关联标签页内容区域绘制连续边框
class ConnectedTabsSurface(QFrame):
    _BORDER_COLOR = QColor("#d7dfe6")
    _BACKGROUND_COLOR = QColor("#ffffff")
    _BOTTOM_CORNER_RADIUS = 7.0
    _CONTENT_HORIZONTAL_INSET = 12
    _BOTTOM_CONTENT_INSET = int(_BOTTOM_CORNER_RADIUS) + 1

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("applicationConnectedTabsSurface")

    def sizeHint(self) -> QSize:
        layout = self.layout()
        return layout.sizeHint() if layout is not None else super().sizeHint()

    def minimumSizeHint(self) -> QSize:
        layout = self.layout()
        return (
            layout.minimumSize()
            if layout is not None
            else super().minimumSizeHint()
        )

    def paintEvent(self, event) -> None:
        del event
        bounds = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if bounds.width() <= 0 or bounds.height() <= 0:
            return
        radius = min(
            self._BOTTOM_CORNER_RADIUS,
            bounds.width() / 2,
            bounds.height() / 2,
        )

        fill_path = QPainterPath()
        fill_path.moveTo(bounds.left(), bounds.top())
        fill_path.lineTo(bounds.left(), bounds.bottom() - radius)
        fill_path.quadTo(
            bounds.left(),
            bounds.bottom(),
            bounds.left() + radius,
            bounds.bottom(),
        )
        fill_path.lineTo(bounds.right() - radius, bounds.bottom())
        fill_path.quadTo(
            bounds.right(),
            bounds.bottom(),
            bounds.right(),
            bounds.bottom() - radius,
        )
        fill_path.lineTo(bounds.right(), bounds.top())
        fill_path.closeSubpath()

        border_path = QPainterPath()
        border_path.moveTo(bounds.left(), bounds.top())
        border_path.lineTo(bounds.left(), bounds.bottom() - radius)
        border_path.quadTo(
            bounds.left(),
            bounds.bottom(),
            bounds.left() + radius,
            bounds.bottom(),
        )
        border_path.lineTo(bounds.right() - radius, bounds.bottom())
        border_path.quadTo(
            bounds.right(),
            bounds.bottom(),
            bounds.right(),
            bounds.bottom() - radius,
        )
        border_path.lineTo(bounds.right(), bounds.top())

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._BACKGROUND_COLOR)
        painter.drawPath(fill_path)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(self._BORDER_COLOR, 1.0))
        painter.drawPath(border_path)
        painter.end()


# @arch mix-browser.connected-tab-page-stack-layout utility | en: Reports stacked-page size hints from the active page only | zh: 仅按当前标签页报告页面堆栈的尺寸提示
class ConnectedTabPageStackLayout(QStackedLayout):
    """Ignore hidden pages when the window derives its size or minimum size.

    QStackedLayout measures every managed page for minimum size and
    height-for-width, which makes a window with a tall hidden page unable to
    shrink after switching to a short page. The stack widget override alone
    does not prevent the layout from requesting that hidden-page height.
    """

    def sizeHint(self) -> QSize:
        page = self.currentWidget()
        return page.sizeHint() if page is not None else super().sizeHint()

    def minimumSize(self) -> QSize:
        page = self.currentWidget()
        return (
            page.minimumSizeHint()
            if page is not None
            else super().minimumSize()
        )

    def hasHeightForWidth(self) -> bool:
        page = self.currentWidget()
        return page.hasHeightForWidth() if page is not None else False

    def heightForWidth(self, width: int) -> int:
        page = self.currentWidget()
        if page is None:
            return super().heightForWidth(width)
        if page.hasHeightForWidth():
            return page.heightForWidth(width)
        return page.sizeHint().height()


# @arch mix-browser.connected-tab-page-stack component | en: Sizes the tab content stack from its active page | zh: 根据当前标签页调整内容堆栈的尺寸
class ConnectedTabPageStack(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._stack_layout = ConnectedTabPageStackLayout(self)

    def addWidget(self, page: QWidget) -> int:
        return self._stack_layout.addWidget(page)

    def removeWidget(self, page: QWidget) -> None:
        self._stack_layout.removeWidget(page)

    def indexOf(self, page: QWidget) -> int:
        return self._stack_layout.indexOf(page)

    def currentIndex(self) -> int:
        return self._stack_layout.currentIndex()

    def setCurrentIndex(self, index: int) -> None:
        self._stack_layout.setCurrentIndex(index)

    def currentWidget(self) -> QWidget | None:
        return self._stack_layout.currentWidget()

    def setCurrentWidget(self, page: QWidget) -> None:
        self._stack_layout.setCurrentWidget(page)

    def widget(self, index: int) -> QWidget | None:
        return self._stack_layout.widget(index)

    def count(self) -> int:
        return self._stack_layout.count()

    def sizeHint(self) -> QSize:
        page = self.currentWidget()
        return page.sizeHint() if page is not None else super().sizeHint()

    def minimumSizeHint(self) -> QSize:
        page = self.currentWidget()
        return (
            page.minimumSizeHint()
            if page is not None
            else super().minimumSizeHint()
        )


# @arch mix-browser.connected-tabs component | en: Hosts a full-width tab bar above its selected page | zh: 在当前页面上方承载全宽标签栏
class ConnectedTabWidget(QWidget):
    currentChanged = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("applicationConnectedTabsPanel")

        self._tab_strip = QFrame(self)
        self._tab_strip.setObjectName("applicationConnectedTabsStrip")
        tab_layout = QHBoxLayout(self._tab_strip)
        tab_layout.setContentsMargins(0, 0, 0, 0)
        tab_layout.setSpacing(0)

        self._tab_bar = ConnectedTabBar(self._tab_strip)
        self._tab_bar.setObjectName("applicationConnectedTabBar")
        self._tab_bar.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )
        tab_layout.addWidget(self._tab_bar, 1)

        self._content_surface = ConnectedTabsSurface(self)
        surface_layout = QVBoxLayout(self._content_surface)
        surface_layout.setContentsMargins(
            1,
            0,
            1,
            ConnectedTabsSurface._BOTTOM_CONTENT_INSET,
        )
        surface_layout.setSpacing(0)

        self._page_stack = ConnectedTabPageStack(self._content_surface)
        self._page_stack.setObjectName("applicationConnectedTabsStack")
        surface_layout.addWidget(self._page_stack)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(1, 0, 1, 1)
        layout.setSpacing(0)
        layout.addWidget(self._tab_strip)
        layout.addWidget(self._content_surface, 1)
        self._tab_bar.currentChanged.connect(self._page_stack.setCurrentIndex)
        self._tab_bar.currentChanged.connect(self.currentChanged)

    def sizeHint(self) -> QSize:
        layout = self.layout()
        return layout.sizeHint() if layout is not None else super().sizeHint()

    def minimumSizeHint(self) -> QSize:
        layout = self.layout()
        return (
            layout.minimumSize()
            if layout is not None
            else super().minimumSizeHint()
        )

    def addTab(self, page: QWidget, title: str) -> int:
        content = page
        if isinstance(page, QScrollArea) and page.widget() is not None:
            content = page.widget()
        content_layout = content.layout()
        if content_layout is not None:
            bottom_inset = 8
            top_inset = (
                bottom_inset + ConnectedTabsSurface._BOTTOM_CONTENT_INSET
            )
            content_layout.setContentsMargins(
                ConnectedTabsSurface._CONTENT_HORIZONTAL_INSET,
                top_inset,
                ConnectedTabsSurface._CONTENT_HORIZONTAL_INSET,
                bottom_inset,
            )
        index = self._page_stack.addWidget(page)
        self._tab_bar.addTab(title)
        return index

    def setCurrentWidget(self, page: QWidget) -> None:
        index = self._page_stack.indexOf(page)
        if index >= 0:
            self._tab_bar.setCurrentIndex(index)

    def setCurrentIndex(self, index: int) -> None:
        self._tab_bar.setCurrentIndex(index)

    def currentIndex(self) -> int:
        return self._tab_bar.currentIndex()

    def currentWidget(self) -> QWidget | None:
        return self._page_stack.currentWidget()

    def widget(self, index: int) -> QWidget | None:
        return self._page_stack.widget(index)

    def count(self) -> int:
        return self._page_stack.count()

    def tabBar(self) -> QTabBar:
        return self._tab_bar


# @arch mix-browser.connected-tab-dialog-size-hints component | en: Reports the active connected-tab layout size for dynamic dialogs | zh: 为动态标签页弹窗报告当前页面对应的布局尺寸
class ConnectedTabDialogSizeHintMixin:
    _uses_connected_tab_height_controller = True

    def sizeHint(self) -> QSize:
        layout = self.layout()
        return layout.sizeHint() if layout is not None else super().sizeHint()

    def minimumSizeHint(self) -> QSize:
        layout = self.layout()
        return (
            layout.minimumSize()
            if layout is not None
            else super().minimumSizeHint()
        )


# @arch mix-browser.connected-tab-height-controller component | en: Fits a connected-tab dialog to the active page while keeping its top edge anchored | zh: 让关联标签页弹窗适配当前页面，同时固定窗口顶部锚点
class ConnectedTabHeightController(QObject):
    """Resize a dialog to its current page while keeping its top edge fixed."""

    def __init__(
        self,
        dialog: QWidget,
        tabs: ConnectedTabWidget,
        *,
        maximum_height: int,
        minimum_height: int | None = None,
    ) -> None:
        super().__init__(dialog)
        self._dialog = dialog
        self._tabs = tabs
        self._maximum_height = max(1, int(maximum_height))
        self._minimum_height = max(
            1,
            int(minimum_height)
            if minimum_height is not None
            else int(dialog.minimumHeight()),
        )
        self._height_animation = QPropertyAnimation(dialog, b"size", self)
        self._height_animation.setDuration(200)
        self._height_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._height_animation.finished.connect(self._restore_scroll_bars_after_animation)
        self._scroll_bar_policies: dict[
            QScrollArea,
            tuple[Qt.ScrollBarPolicy, Qt.ScrollBarPolicy],
        ] = {}
        dialog.installEventFilter(self)
        self._tabs.currentChanged.connect(self._schedule_update)

    def initialize(self) -> None:
        """Apply the initial page height synchronously before the dialog is shown."""
        self._sync_layouts()
        self._resize_to_current_page()

    def eventFilter(self, watched, event) -> bool:
        dialog = getattr(self, "_dialog", None)
        if (
            dialog is not None
            and watched is dialog
            and event.type() == QEvent.Type.Show
        ):
            self._hide_scroll_bars_temporarily()
            QTimer.singleShot(0, self._resize_to_current_page)
        return super().eventFilter(watched, event)

    def _schedule_update(self, index: int) -> None:
        del index
        # A tab can be selected while the dialog is still being constructed.  A
        # synchronous resize there prevents the first show from animating.
        if not self._dialog.isVisible():
            self._sync_layouts()
            self._resize_to_current_page()
            return
        self._hide_scroll_bars_temporarily()
        QTimer.singleShot(0, self._animate_to_current_page)

    def _sync_layouts(self) -> None:
        self._dialog.ensurePolished()
        current = self._tabs.currentWidget()
        if current is not None:
            current.ensurePolished()
            current_layout = current.layout()
            if current_layout is not None:
                current_layout.invalidate()
                current_layout.activate()
            current.updateGeometry()

        # Refresh the active page first so ancestor layouts do not use the
        # previous page's cached size hint when the dialog is resized.
        for widget in (
            self._tabs._page_stack,
            self._tabs._content_surface,
            self._tabs,
            self._dialog,
        ):
            widget.updateGeometry()
            layout = widget.layout()
            if layout is not None:
                layout.invalidate()
                layout.activate()

    def _page_natural_height(self) -> int | None:
        page = self._tabs.currentWidget()
        if page is None:
            return None

        if isinstance(page, QScrollArea):
            content = page.widget()
            if content is None:
                return page.sizeHint().height()
            available_width = self._scroll_area_content_width(page)
            # Measure at the current viewport width. Reserving a scrollbar
            # here overestimates the height of pages that wrap onto fewer
            # lines at the full width, leaving a blank strip above the tab
            # surface bottom. A scrollbar that is actually needed appears
            # only after the height is capped.
            return tab_page_height_for_width(content, available_width)

        available_width = max(0, page.width() or self._fallback_page_width())
        return tab_page_height_for_width(page, available_width)

    def _fallback_page_width(self) -> int:
        surface_layout = self._tabs._content_surface.layout()
        surface_margins = surface_layout.contentsMargins() if surface_layout else None
        outer_margins = self._tabs.layout().contentsMargins() if self._tabs.layout() else None
        width = self._tabs.width()
        if outer_margins is not None:
            width -= outer_margins.left() + outer_margins.right()
        if surface_margins is not None:
            width -= surface_margins.left() + surface_margins.right()
        return max(0, width - 2)

    def _scroll_area_content_width(self, scroll_area: QScrollArea) -> int:
        width = 0 if not self._dialog.isVisible() else scroll_area.viewport().width()
        if width <= 0:
            width = self._fallback_page_width()
        return max(0, width)

    def _fixed_window_height(self) -> int:
        return self._estimated_fixed_window_height()

    def _estimated_fixed_window_height(self) -> int:
        dialog_layout = self._dialog.layout()
        if dialog_layout is None:
            return 0
        margins = dialog_layout.contentsMargins()
        fixed_height = margins.top() + margins.bottom()
        fixed_height += dialog_layout.spacing() * max(0, dialog_layout.count() - 1)
        for index in range(dialog_layout.count()):
            item = dialog_layout.itemAt(index)
            widget = item.widget()
            if widget is self._tabs:
                tab_layout = self._tabs.layout()
                surface_layout = self._tabs._content_surface.layout()
                tab_margins = tab_layout.contentsMargins() if tab_layout else None
                surface_margins = (
                    surface_layout.contentsMargins()
                    if surface_layout
                    else None
                )
                fixed_height += (
                    (tab_margins.top() + tab_margins.bottom())
                    if tab_margins
                    else 0
                )
                fixed_height += _fixed_widget_height(self._tabs._tab_strip)
                fixed_height += (
                    (surface_margins.top() + surface_margins.bottom())
                    if surface_margins
                    else 0
                )
            elif widget is not None:
                fixed_height += _fixed_widget_height(widget)
        return fixed_height

    def _target_height(self) -> int | None:
        natural_height = self._page_natural_height()
        if natural_height is None:
            return None
        return min(
            self._maximum_height,
            max(
                self._minimum_window_height(),
                self._fixed_window_height() + natural_height,
            ),
        )

    def _minimum_window_height(self) -> int:
        minimum_height = max(
            self._minimum_height,
            self._dialog.minimumSizeHint().height(),
        )
        dialog_layout = self._dialog.layout()
        if dialog_layout is not None:
            minimum_height = max(
                minimum_height,
                dialog_layout.minimumSize().height(),
            )
        return min(self._maximum_height, minimum_height)

    def _resize_to_current_page(self) -> None:
        self._sync_layouts()
        minimum_height = self._minimum_window_height()
        if self._dialog.minimumHeight() != minimum_height:
            self._dialog.setMinimumHeight(minimum_height)
        target = self._target_height()
        if target is None:
            return
        self._height_animation.stop()
        self._dialog.resize(self._dialog.width(), target)
        self._restore_scroll_bar_policies()
        self._schedule_geometry_settlement()

    def _animate_to_current_page(self) -> None:
        self._sync_layouts()
        minimum_height = self._minimum_window_height()
        if self._dialog.minimumHeight() != minimum_height:
            self._dialog.setMinimumHeight(minimum_height)
        target = self._target_height()
        if target is None:
            return
        self._height_animation.stop()
        # A target equal to the minimum height is still a valid animation
        # endpoint; skipping it would make short pages snap while others animate.
        if target == self._dialog.height():
            self._restore_scroll_bar_policies()
            self._schedule_geometry_settlement()
            return
        self._show_required_scroll_bar_for_current_page()
        self._height_animation.setStartValue(self._dialog.size())
        self._height_animation.setEndValue(QSize(self._dialog.width(), target))
        self._height_animation.start()

    def _hide_scroll_bars_temporarily(self) -> None:
        if self._scroll_bar_policies:
            return
        self._scroll_bar_policies = {
            scroll_area: (
                scroll_area.verticalScrollBarPolicy(),
                scroll_area.horizontalScrollBarPolicy(),
            )
            for scroll_area in self._dialog.findChildren(QScrollArea)
        }
        for scroll_area in self._scroll_bar_policies:
            scroll_area.setVerticalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            )
            scroll_area.setHorizontalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            )

    def _restore_scroll_bars_after_animation(self) -> None:
        self._restore_scroll_bar_policies()
        self._schedule_geometry_settlement()

    def _schedule_geometry_settlement(self) -> None:
        QTimer.singleShot(0, self._settle_geometry_to_current_page)

    def _settle_geometry_to_current_page(self) -> None:
        if not self._dialog.isVisible():
            return
        self._sync_layouts()
        minimum_height = self._minimum_window_height()
        if self._dialog.minimumHeight() != minimum_height:
            self._dialog.setMinimumHeight(minimum_height)
        target = self._target_height()
        if target is None:
            return
        geometry = self._dialog.geometry()
        if geometry.height() != target:
            self._dialog.setGeometry(
                geometry.x(),
                geometry.y(),
                geometry.width(),
                target,
            )

    def _show_required_scroll_bar_for_current_page(self) -> None:
        """Keep a scroll bar that will exist after the animation visible during it.

        The resize animation temporarily disables scroll bars to avoid
        them flashing while a page is still being fitted. If the current page
        will need its vertical scroll bar at the final height, restore it
        before animating so the content width does not jump at the end.
        """
        page = self._tabs.currentWidget()
        if not isinstance(page, QScrollArea):
            return
        policies = self._scroll_bar_policies.get(page)
        if policies is None:
            return
        vertical_policy = policies[0]
        if vertical_policy == Qt.ScrollBarPolicy.ScrollBarAlwaysOff:
            return
        if vertical_policy == Qt.ScrollBarPolicy.ScrollBarAsNeeded:
            natural_height = self._page_natural_height()
            target_height = self._target_height()
            if natural_height is None or target_height is None:
                return
            viewport_height = (
                target_height
                - self._fixed_window_height()
                - 2 * page.frameWidth()
            )
            if natural_height <= viewport_height:
                return
        self._restore_scroll_area_policies(page)

    def _restore_scroll_area_policies(self, scroll_area: QScrollArea) -> None:
        policies = self._scroll_bar_policies.pop(scroll_area, None)
        if policies is None:
            return
        vertical, horizontal = policies
        scroll_area.setVerticalScrollBarPolicy(vertical)
        scroll_area.setHorizontalScrollBarPolicy(horizontal)

    def _restore_scroll_bar_policies(self) -> None:
        for scroll_area in tuple(self._scroll_bar_policies):
            self._restore_scroll_area_policies(scroll_area)
