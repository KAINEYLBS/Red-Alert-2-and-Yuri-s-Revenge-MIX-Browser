"""Shared presentation helpers for checkable item selection."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING

from PySide6.QtCore import (
    QAbstractItemModel,
    QCoreApplication,
    QEvent,
    QModelIndex,
    QPersistentModelIndex,
    QPoint,
    QPointF,
    QObject,
    QRect,
    QRectF,
    Qt,
)
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QPushButton,
    QStyledItemDelegate,
    QStyle,
    QStyleOptionViewItem,
    QWidget,
)

if TYPE_CHECKING:
    from mix_browser.shared.interaction_help import InteractionHelpCatalog


def _check_state(index: QModelIndex) -> Qt.CheckState:
    raw_state = index.data(Qt.ItemDataRole.CheckStateRole)
    try:
        return Qt.CheckState(raw_state)
    except (TypeError, ValueError):
        return Qt.CheckState.Unchecked


class CheckableItemDragController(QObject):  # @arch mix-browser.checkable-item-drag-controller component | en: Toggles each enabled checkable item crossed during a left-button drag exactly once. | zh: 按住鼠标左键拖动时，对经过的每个可用复选项仅切换一次。
    def __init__(
        self,
        view: QAbstractItemView,
        *,
        row_wide: bool,
        checkable_column: int | None = None,
    ) -> None:
        super().__init__(view)
        self.row_wide = row_wide
        self.checkable_column = checkable_column
        self._drag_start: QPersistentModelIndex | None = None
        self._drag_last_position: QPoint | None = None
        self._drag_visited: set[QPersistentModelIndex] = set()
        view.viewport().installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:
        view = self.parent()
        if (
            not isinstance(view, QAbstractItemView)
            or watched is not view.viewport()
        ):
            return super().eventFilter(watched, event)

        if event.type() == QEvent.Type.MouseButtonPress:
            if event.button() == Qt.MouseButton.LeftButton:
                self._clear_drag_toggle()
                position = event.position().toPoint()
                index = view.indexAt(position)
                if self._is_drag_toggle_target(view, index, position):
                    self._drag_start = QPersistentModelIndex(index)
                    self._drag_last_position = position
        elif (
            event.type() == QEvent.Type.MouseMove
            and self._drag_start is not None
        ):
            if event.buttons() & Qt.MouseButton.LeftButton:
                self._apply_drag_toggles(
                    view,
                    event.position().toPoint(),
                )
            else:
                self._clear_drag_toggle()
        elif (
            event.type() == QEvent.Type.MouseButtonRelease
            and self._drag_start is not None
        ):
            if event.button() == Qt.MouseButton.LeftButton:
                self._apply_drag_toggles(
                    view,
                    event.position().toPoint(),
                )
                self._clear_drag_toggle()
                return True
            self._clear_drag_toggle()

        return super().eventFilter(watched, event)

    def _apply_drag_toggles(
        self,
        view: QAbstractItemView,
        position: QPoint,
    ) -> None:
        if self._drag_start is None:
            return
        model = view.model()
        if model is None:
            return

        start_index = self._drag_start
        if not start_index.isValid():
            self._clear_drag_toggle()
            return
        self._toggle_drag_index(start_index)
        previous = self._drag_last_position or position
        delta_x = position.x() - previous.x()
        delta_y = position.y() - previous.y()
        steps = max(1, (max(abs(delta_x), abs(delta_y)) + 3) // 4)
        for step in range(1, steps + 1):
            sample = QPoint(
                previous.x() + round(delta_x * step / steps),
                previous.y() + round(delta_y * step / steps),
            )
            target_index = view.indexAt(sample)
            if self._is_drag_toggle_target(view, target_index, sample):
                self._toggle_drag_index(target_index)
        self._drag_last_position = position

    def _toggle_drag_index(self, index: QModelIndex) -> None:
        key = QPersistentModelIndex(index)
        if key in self._drag_visited:
            return
        view = self.parent()
        if not isinstance(view, QAbstractItemView):
            return
        model = view.model()
        if model is None:
            return
        checked = _check_state(index) == Qt.CheckState.Checked
        state = (
            Qt.CheckState.Unchecked
            if checked
            else Qt.CheckState.Checked
        )
        if model.setData(index, state, Qt.ItemDataRole.CheckStateRole):
            self._drag_visited.add(key)

    def _is_drag_toggle_target(
        self,
        view: QAbstractItemView,
        index: QModelIndex,
        position: QPoint,
    ) -> bool:
        if (
            not index.isValid()
            or (
                self.checkable_column is not None
                and index.column() != self.checkable_column
            )
            or not index.flags() & Qt.ItemFlag.ItemIsEnabled
            or not index.flags() & Qt.ItemFlag.ItemIsUserCheckable
        ):
            return False
        item_rect = view.visualRect(index)
        if not item_rect.contains(position):
            return False
        if self.row_wide:
            return True

        option = QStyleOptionViewItem()
        option.rect = item_rect
        delegate = view.itemDelegate(index)
        if not isinstance(delegate, QStyledItemDelegate):
            return False
        delegate.initStyleOption(option, index)
        check_rect = view.style().subElementRect(
            QStyle.SubElement.SE_ItemViewItemCheckIndicator,
            option,
            view,
        )
        return check_rect.contains(position)

    def _clear_drag_toggle(self) -> None:
        self._drag_start = None
        self._drag_last_position = None
        self._drag_visited.clear()


# @arch mix-browser.install-checkable-item-drag utility | en: Installs one shared drag controller on an item view | zh: 为项视图安装唯一的共享拖动控制器
def install_checkable_item_drag(
    view: QAbstractItemView,
    *,
    row_wide: bool,
    checkable_column: int | None = None,
) -> None:
    controller = getattr(view, "_checkable_item_drag_controller", None)
    if controller is None:
        controller = CheckableItemDragController(
            view,
            row_wide=row_wide,
            checkable_column=checkable_column,
        )
        view._checkable_item_drag_controller = controller
    else:
        controller.row_wide = row_wide
        controller.checkable_column = checkable_column


class CheckableWidgetListDragController(QObject):  # @arch mix-browser.checkable-widget-list-drag-controller component | en: Makes non-control row content clickable and toggles each row crossed during a left-button drag once | zh: 让行内非交互区域可点击，并在按住鼠标左键拖动时对经过的每行仅切换一次
    def __init__(
        self,
        container: QWidget,
        checkboxes: Callable[[], Iterable[QCheckBox]],
        enabled: Callable[[], bool],
    ) -> None:
        super().__init__(container)
        self._container = container
        self._checkboxes = checkboxes
        self._enabled = enabled
        self._drag_origin: QCheckBox | None = None
        self._origin_widget: QWidget | None = None
        self._origin_position: QPoint | None = None
        self._last_position: QPoint | None = None
        self._drag_started = False
        self._visited: set[int] = set()
        self._target_checkboxes: dict[int, QCheckBox] = {}
        self._filtered_widgets: dict[int, QWidget] = {}
        self._hovered_widgets: set[int] = set()
        self._refresh_targets()

    def eventFilter(self, watched, event) -> bool:
        if not isinstance(watched, QWidget):
            return super().eventFilter(watched, event)
        checkbox = self._target_checkboxes.get(id(watched))
        if checkbox is None:
            return super().eventFilter(watched, event)
        if not self._container.isVisible():
            self._clear_drag()
            return super().eventFilter(watched, event)

        if event.type() == QEvent.Type.Enter:
            self._hovered_widgets.add(id(watched))
            self._set_checkbox_row_hovered(checkbox, True)
        elif event.type() == QEvent.Type.Leave:
            self._hovered_widgets.discard(id(watched))
            self._set_checkbox_row_hovered(
                checkbox,
                any(
                    self._target_checkboxes.get(widget_id) is checkbox
                    for widget_id in self._hovered_widgets
                ),
            )
        elif event.type() == QEvent.Type.MouseButtonPress:
            self._clear_drag()
            if event.button() == Qt.MouseButton.LeftButton:
                self._drag_origin = checkbox
                self._origin_widget = watched
                self._origin_position = event.globalPosition().toPoint()
                self._last_position = self._origin_position
        elif (
            event.type() == QEvent.Type.MouseMove
            and self._drag_origin is not None
            and event.buttons() & Qt.MouseButton.LeftButton
        ):
            position = event.globalPosition().toPoint()
            origin = self._origin_position or position
            if (
                self._enabled()
                and (
                    self._drag_started
                    or (position - origin).manhattanLength()
                    >= QApplication.startDragDistance()
                )
            ):
                self._drag_started = True
                self._apply_drag(position)
        elif (
            event.type() == QEvent.Type.MouseButtonRelease
            and self._drag_origin is not None
            and event.button() == Qt.MouseButton.LeftButton
        ):
            if self._drag_started:
                self._apply_drag(event.globalPosition().toPoint())
                if isinstance(self._origin_widget, QCheckBox):
                    self._origin_widget.setDown(False)
                self._clear_drag()
                return True
            if (
                self._origin_widget is not None
                and not isinstance(self._origin_widget, QCheckBox)
                and (
                    event.globalPosition().toPoint()
                    - (self._origin_position or event.globalPosition().toPoint())
                ).manhattanLength()
                < QApplication.startDragDistance()
            ):
                self._toggle_checkbox(self._drag_origin)
            self._clear_drag()
        return super().eventFilter(watched, event)

    def _refresh_targets(self) -> None:
        previously_hovered = {
            self._target_checkboxes[widget_id]
            for widget_id in self._hovered_widgets
            if widget_id in self._target_checkboxes
        }
        self._hovered_widgets.clear()
        for checkbox in previously_hovered:
            self._set_checkbox_row_hovered(checkbox, False)

        current: dict[int, tuple[QWidget, QCheckBox]] = {}
        for checkbox in self._checkboxes():
            row = checkbox.parentWidget()
            if row is None:
                continue
            current[id(row)] = (row, checkbox)
            for widget in row.findChildren(QWidget):
                if self._is_interactive_control(widget, row, checkbox):
                    continue
                current[id(widget)] = (widget, checkbox)

        for key, widget in tuple(self._filtered_widgets.items()):
            if key in current:
                continue
            try:
                widget.removeEventFilter(self)
            except RuntimeError:
                pass
            self._filtered_widgets.pop(key, None)

        self._target_checkboxes = {
            key: checkbox for key, (_widget, checkbox) in current.items()
        }
        for key, (widget, _checkbox) in current.items():
            if key in self._filtered_widgets:
                continue
            widget.installEventFilter(self)
            self._filtered_widgets[key] = widget

        for key, (widget, checkbox) in current.items():
            if widget.underMouse():
                self._hovered_widgets.add(key)
                self._set_checkbox_row_hovered(checkbox, True)

    @staticmethod
    def _set_checkbox_row_hovered(
        checkbox: QCheckBox,
        hovered: bool,
    ) -> None:
        if checkbox.property("checkableRowHovered") == hovered:
            return
        checkbox.setProperty("checkableRowHovered", hovered)
        style = checkbox.style()
        style.unpolish(checkbox)
        style.polish(checkbox)
        checkbox.update()

    @staticmethod
    def _is_interactive_control(
        widget: QWidget,
        row: QWidget,
        checkbox: QCheckBox,
    ) -> bool:
        current: QWidget | None = widget
        while current is not None and current is not row:
            if isinstance(current, (QComboBox, QPushButton)):
                return True
            if isinstance(current, QCheckBox) and (
                current is not checkbox or widget is not checkbox
            ):
                return True
            current = current.parentWidget()
        return False

    def _apply_drag(self, position: QPoint) -> None:
        self._toggle_checkbox(self._drag_origin)
        previous = self._last_position or position
        delta_x = position.x() - previous.x()
        delta_y = position.y() - previous.y()
        steps = max(1, (max(abs(delta_x), abs(delta_y)) + 3) // 4)
        for step in range(1, steps + 1):
            sample = QPoint(
                previous.x() + round(delta_x * step / steps),
                previous.y() + round(delta_y * step / steps),
            )
            self._toggle_checkbox(self._checkbox_at(sample))
        self._last_position = position

    def _checkbox_at(self, position: QPoint) -> QCheckBox | None:
        for checkbox in self._checkboxes():
            row = checkbox.parentWidget()
            if (
                row is None
                or not checkbox.isEnabled()
                or not checkbox.isVisibleTo(self._container)
            ):
                continue
            rect = QRect(row.mapToGlobal(QPoint(0, 0)), row.size())
            visible_rect = QRect(
                self._container.mapToGlobal(QPoint(0, 0)),
                self._container.size(),
            )
            rect = rect.intersected(visible_rect)
            if rect.contains(position):
                return checkbox
        return None

    def _toggle_checkbox(self, checkbox: QCheckBox | None) -> None:
        if (
            checkbox is None
            or not checkbox.isEnabled()
            or id(checkbox) in self._visited
        ):
            return
        self._visited.add(id(checkbox))
        checkbox.setChecked(not checkbox.isChecked())

    def _clear_drag(self) -> None:
        self._drag_origin = None
        self._origin_position = None
        self._last_position = None
        self._drag_started = False
        self._visited.clear()


# @arch mix-browser.configure-checkable-widget-list-selection utility | en: Applies shared row-wide click and pointer-drag selection to custom checkbox lists | zh: 为自定义复选框列表应用统一的整行点击和按住鼠标拖动切换行为
def configure_checkable_widget_list_selection(
    container: QWidget,
    *,
    checkboxes: Callable[[], Iterable[QCheckBox]],
    enabled: Callable[[], bool],
) -> None:
    controller = getattr(
        container,
        "_checkable_widget_list_drag_controller",
        None,
    )
    if controller is None:
        controller = CheckableWidgetListDragController(
            container,
            checkboxes,
            enabled,
        )
        container._checkable_widget_list_drag_controller = controller
    else:
        controller._checkboxes = checkboxes
        controller._enabled = enabled
        controller._refresh_targets()


class CheckableItemDelegate(QStyledItemDelegate):  # @arch mix-browser.checkable-item-delegate component | en: Draws shared checkbox states and toggles checkable rows by click or pointer drag. | zh: 绘制统一复选框状态，并支持单击或按住鼠标拖动切换可勾选行。
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        if isinstance(parent, QAbstractItemView):
            install_checkable_item_drag(parent, row_wide=True)

    def paint(self, painter, option, index: QModelIndex) -> None:
        if not self._is_checkable(index):
            super().paint(painter, option, index)
            return

        item_option = QStyleOptionViewItem(option)
        self.initStyleOption(item_option, index)
        item_option.state &= ~QStyle.StateFlag.State_HasFocus
        widget = item_option.widget
        style = widget.style() if widget is not None else QApplication.style()
        check_rect = style.subElementRect(
            QStyle.SubElement.SE_ItemViewItemCheckIndicator,
            item_option,
            widget,
        )
        super().paint(painter, item_option, index)
        if check_rect.isEmpty():
            indicator_size = style.pixelMetric(
                QStyle.PixelMetric.PM_IndicatorWidth,
                item_option,
                widget,
            )
            check_rect = QRect(
                item_option.rect.left() + 7,
                item_option.rect.center().y() - indicator_size // 2,
                indicator_size,
                indicator_size,
            )
        indicator_size = min(12, check_rect.width(), check_rect.height())
        indicator = QRect(
            check_rect.center().x() - indicator_size // 2,
            check_rect.center().y() - indicator_size // 2,
            indicator_size,
            indicator_size,
        )
        check_state = _check_state(index)
        checked = check_state == Qt.CheckState.Checked
        indeterminate = check_state == Qt.CheckState.PartiallyChecked
        enabled = bool(item_option.state & QStyle.StateFlag.State_Enabled)
        hovered = bool(item_option.state & QStyle.StateFlag.State_MouseOver)
        if not enabled:
            fill = (
                QColor("#b8c7c5")
                if checked or indeterminate
                else QColor("#edf1f1")
            )
            border = (
                QColor("#a7b5b6")
                if checked or indeterminate
                else QColor("#d7dfe6")
            )
        else:
            fill = (
                QColor("#0f766e")
                if checked or indeterminate
                else QColor("#ffffff")
            )
            border = (
                QColor("#0b5d57")
                if checked or indeterminate
                else QColor("#475569")
            )
        if enabled and hovered and not checked and not indeterminate:
            fill = QColor("#edf4f3")
            border = QColor("#0f766e")

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(border, 1.0))
        painter.setBrush(fill)
        box = QRectF(indicator).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.drawRect(box)
        if checked or indeterminate:
            painter.setPen(
                QPen(
                    QColor("#ffffff"),
                    1.3,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
            )
            if indeterminate:
                painter.drawLine(
                    QPointF(box.left() + 2.0, box.center().y()),
                    QPointF(box.right() - 2.0, box.center().y()),
                )
            else:
                painter.drawLine(
                    QPointF(box.left() + 2.0, box.center().y()),
                    QPointF(box.left() + 4.1, box.bottom() - 2.0),
                )
                painter.drawLine(
                    QPointF(box.left() + 4.1, box.bottom() - 2.0),
                    QPointF(box.right() - 1.6, box.top() + 1.8),
                )
        painter.restore()

    def editorEvent(self, event, model, option, index: QModelIndex) -> bool:
        if not self._is_checkable(index):
            return super().editorEvent(event, model, option, index)
        if not model.flags(index) & Qt.ItemFlag.ItemIsEnabled:
            return False
        if (
            event.type() == QEvent.Type.KeyPress
            and event.key() == Qt.Key.Key_Space
        ):
            return self._toggle(model, index)
        return False

    @staticmethod
    def _is_checkable(index: QModelIndex) -> bool:
        return bool(index.flags() & Qt.ItemFlag.ItemIsUserCheckable)

    @staticmethod
    def _toggle(model: QAbstractItemModel, index: QModelIndex) -> bool:
        checked = _check_state(index) == Qt.CheckState.Checked
        return model.setData(
            index,
            Qt.CheckState.Unchecked if checked else Qt.CheckState.Checked,
            Qt.ItemDataRole.CheckStateRole,
        )


def configure_checkable_selection(  # @arch mix-browser.configure-checkable-selection utility | en: Applies shared click and pointer-drag checkbox behavior to checkable item views. | zh: 为可勾选项视图启用统一的单击和按住鼠标拖动切换行为。
    view: QAbstractItemView,
    *,
    delegate: CheckableItemDelegate | None = None,
) -> None:
    view.setMouseTracking(True)
    view.viewport().setMouseTracking(True)
    view.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
    view.setItemDelegate(
        delegate if delegate is not None else CheckableItemDelegate(view)
    )


# @arch mix-browser.checkable-selection-help-group utility | en: Returns the localized interaction group shared by checkable lists | zh: 返回可勾选列表共用的本地化交互分组
def checkable_selection_interaction_group() -> str:
    return QCoreApplication.translate(
        "CheckableItemDelegate",
        "Lists and tables",
    )


# @arch mix-browser.register-checkable-selection-interaction utility | en: Registers the shared pointer-drag checkbox gesture in the interaction guide | zh: 将统一的按住鼠标拖动勾选手势注册到交互指南
def register_checkable_selection_interaction(
    catalog: InteractionHelpCatalog,
    *,
    group: str,
) -> None:
    catalog.register_gesture(
        "mix-browser.drag-checkable-rows",
        QCoreApplication.translate(
            "CheckableItemDelegate",
            "Hold the left mouse button and drag across checkable items",
        ),
        QCoreApplication.translate(
            "CheckableItemDelegate",
            "Toggle each enabled item you pass once. Disabled items are skipped.",
        ),
        group=group,
        include_in_global_guide=False,
    )
