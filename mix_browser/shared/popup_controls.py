from __future__ import annotations

from collections.abc import Callable, Iterable
from math import ceil
from pathlib import Path

from PySide6.QtCore import (
    QEvent,
    QObject,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    Signal,
    Qt,
    QTimer,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QFont,
    QFontMetricsF,
    QIcon,
    QKeySequence,
    QPainter,
    QPen,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QAbstractScrollArea,
    QComboBox,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QStyle,
    QStyleOptionComboBox,
    QStylePainter,
    QTextEdit,
    QWidget,
)


ROUNDED_MENU_ITEM_LEFT_PADDING = 12
ROUNDED_MENU_TEXT_COLOR = "#263238"
ROUNDED_MENU_SELECTED_TEXT_COLOR = "#173b38"
ROUNDED_MENU_DISABLED_TEXT_COLOR = "#89979b"
CHECK_ICON_PATH = (
    Path(__file__).resolve().parents[1] / "data" / "icons" / "check.svg"
)
ROUNDED_COMBO_BOX_TEXT_EDGE_GAP = 4
_ROUNDED_COMBO_BOX_BORDER_WIDTH = 1
ROUNDED_COMBO_BOX_DROPDOWN_WIDTH = 24
_ROUNDED_COMBO_BOX_CONTENT_RESERVE = (
    ROUNDED_COMBO_BOX_DROPDOWN_WIDTH
    + 2
    * (
        _ROUNDED_COMBO_BOX_BORDER_WIDTH
        + ROUNDED_COMBO_BOX_TEXT_EDGE_GAP
    )
)


def _parenthetical_label_prefix(text: str) -> str | None:
    stripped = text.rstrip()
    opening = stripped.find(" (")
    if opening <= 0:
        return None

    prefix = stripped[:opening].rstrip()
    suffix = stripped[opening + 1 :]
    if not prefix:
        return None

    position = 0
    while position < len(suffix):
        if suffix[position] != "(":
            return None
        depth = 0
        while position < len(suffix):
            character = suffix[position]
            if character == "(":
                depth += 1
            elif character == ")":
                depth -= 1
                if depth < 0:
                    return None
                if depth == 0:
                    position += 1
                    break
            position += 1
        if depth:
            return None
        while position < len(suffix) and suffix[position].isspace():
            position += 1
        if position < len(suffix) and suffix[position] != "(":
            return None

    return prefix


def popup_combo_width_for_candidates(
    candidates: Iterable[str],
    font: QFont,
) -> int:  # @arch mix-browser.popup-combo-width utility | en: Measures a fixed combo width from every candidate and keeps parenthetical details elidable. | zh: 按全部候选项测量固定下拉框宽度，并允许省略括号说明。
    metrics = QFontMetricsF(font)
    widest_text = 0
    for candidate in candidates:
        text = str(candidate)
        prefix = _parenthetical_label_prefix(text)
        measured_text = f"{prefix}\u2026" if prefix is not None else text
        widest_text = max(
            widest_text,
            ceil(metrics.horizontalAdvance(measured_text)),
        )
    return widest_text + _ROUNDED_COMBO_BOX_CONTENT_RESERVE


def set_popup_combo_width(
    combo: QComboBox,
    candidates: Iterable[str],
) -> int:  # @arch mix-browser.set-popup-combo-width utility | en: Fixes a combo width using the shared candidate and elision rules. | zh: 按统一候选项和省略规则固定下拉框宽度。
    width = popup_combo_width_for_candidates(candidates, combo.font())
    combo.setFixedWidth(width)
    return width


def elide_popup_combo_label(
    text: str,
    font: QFont,
    available_width: int,
) -> str:  # @arch mix-browser.popup-combo-label-elision utility | en: Keeps parenthetical combo details together behind a visible short label. | zh: 下拉框宽度不足时保留短标签并整体省略括号说明。
    width = max(0, available_width)
    metrics = QFontMetricsF(font)
    if metrics.horizontalAdvance(text) <= width:
        return text
    prefix = _parenthetical_label_prefix(text)
    if prefix is not None:
        concise_text = f"{prefix}\u2026"
        if metrics.horizontalAdvance(concise_text) <= width:
            return concise_text
    return metrics.elidedText(text, Qt.TextElideMode.ElideRight, width)


def popup_combo_label_text_width(
    combo: QComboBox,
) -> int:  # @arch mix-browser.popup-combo-text-width utility | en: Returns the combo label space after its shared arrow and edge reserves. | zh: 返回扣除统一箭头区与边缘间距后的下拉框文案宽度。
    return max(0, combo.width() - _ROUNDED_COMBO_BOX_CONTENT_RESERVE)


# @arch mix-browser.rounded-menu component | en: Paints shared rounded popup menus while retaining native menu actions | zh: 保留 Qt 菜单操作行为并统一绘制圆角弹出菜单
class RoundedMenu(QMenu):
    status_tip_changed = Signal(str)
    PANEL_INSET = 4
    _PANEL_RADIUS = 9
    _SHADOW_LAYERS = (
        (4.0, 1),
        (3.5, 1),
        (3.0, 2),
        (2.5, 3),
        (2.0, 4),
        (1.5, 6),
        (1.0, 8),
        (0.5, 8),
        (0.0, 7),
    )

    def __init__(self, title: str = "", parent: QWidget | None = None) -> None:
        super().__init__(title, parent)
        self.setObjectName("roundedMenu")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setMouseTracking(True)
        self._hover_status_tip: str | None = None
        self._popup_bounds_widget: QWidget | None = None
        self.setWindowFlags(
            self.windowFlags()
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.hovered.connect(self._set_action_status_tip)

    def set_popup_bounds_widget(self, widget: QWidget | None) -> None:
        self._popup_bounds_widget = widget

    def showEvent(self, event) -> None:
        self._fit_popup_to_bounds()
        super().showEvent(event)

    def mouseMoveEvent(self, event) -> None:
        action = self.actionAt(event.position().toPoint())
        self._set_action_status_tip(action)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._set_action_status_tip(None)
        super().leaveEvent(event)

    def hideEvent(self, event) -> None:
        self._set_action_status_tip(None)
        super().hideEvent(event)
        self.setMaximumSize(16777215, 16777215)

    def _fit_popup_to_bounds(self) -> None:
        bounds_widget = self._popup_bounds_widget
        parent = self.parentWidget()
        if bounds_widget is None or parent is None:
            return
        try:
            if not bounds_widget.isVisible():
                return
            bounds = QRect(
                bounds_widget.mapToGlobal(bounds_widget.rect().topLeft()),
                bounds_widget.size(),
            ).adjusted(2, 2, -2, -2)
        except RuntimeError:
            return
        if bounds.isEmpty():
            return
        self.setMaximumSize(bounds.size())
        popup = self.frameGeometry()
        if popup.isEmpty():
            return

        anchor = None
        parent_menu = parent if isinstance(parent, QMenu) else None
        if parent_menu is not None:
            action = self.menuAction()
            if action is not None:
                action_rect = parent_menu.actionGeometry(action)
                anchor = QRect(
                    parent_menu.mapToGlobal(action_rect.topLeft()),
                    action_rect.size(),
                )
        else:
            anchor = QRect(
                parent.mapToGlobal(parent.rect().topLeft()),
                parent.size(),
            )
        if anchor is None or anchor.isEmpty():
            return

        x = popup.left()
        y = popup.top()
        width = popup.width()
        height = popup.height()
        max_x = bounds.right() - width + 1
        max_y = bounds.bottom() - height + 1

        if parent_menu is not None:
            right_x = anchor.right() + 1
            left_x = anchor.left() - width
            if popup.left() >= anchor.center().x():
                if right_x <= max_x:
                    x = right_x
                elif left_x >= bounds.left():
                    x = left_x
            elif popup.right() <= anchor.center().x():
                if left_x >= bounds.left():
                    x = left_x
                elif right_x <= max_x:
                    x = right_x
            x = min(max(x, bounds.left()), max(bounds.left(), max_x))
            y = min(max(y, bounds.top()), max(bounds.top(), max_y))
        else:
            below_y = anchor.bottom() + 1
            above_y = anchor.top() - height
            below_fits = below_y + height - 1 <= bounds.bottom()
            above_fits = above_y >= bounds.top()
            popup_opens_below = popup.top() >= anchor.center().y()
            if popup_opens_below:
                if not below_fits and above_fits:
                    y = above_y
                elif below_fits:
                    y = below_y
            elif not above_fits and below_fits:
                y = below_y
            elif above_fits:
                y = above_y
            if height <= bounds.height():
                y = min(max(y, bounds.top()), max_y)
            else:
                y = bounds.top()
            x = min(max(x, bounds.left()), max(bounds.left(), max_x))

        if x != popup.left() or y != popup.top():
            self.move(x, y)

    def _set_action_status_tip(self, action: QAction | None) -> None:
        message = ""
        if action is not None:
            message = action.statusTip() or action.toolTip()
        if message == self._hover_status_tip:
            return
        self._hover_status_tip = message
        self.status_tip_changed.emit(message)

    def fit_width_to_contents(
        self,
        minimum_width: int,
        anchor_global_rect: QRect,
        *,
        content_width: int | None = None,
    ) -> None:
        if not self.property("contentSizedDropdown"):
            self.setProperty("contentSizedDropdown", True)
            self.style().unpolish(self)
            self.style().polish(self)
        measured_width = (
            self.sizeHint().width()
            if content_width is None
            else int(content_width)
        )
        width = max(int(minimum_width), measured_width)
        screen = QApplication.screenAt(anchor_global_rect.center())
        if screen is None:
            screen = QApplication.primaryScreen()
        if screen is not None:
            available_width = max(
                1,
                screen.availableGeometry().width() - 2 * self.PANEL_INSET,
            )
            width = min(width, available_width)
        self.setFixedWidth(max(1, width))

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        panel = QRectF(self.rect()).adjusted(
            self.PANEL_INSET,
            self.PANEL_INSET,
            -self.PANEL_INSET,
            -self.PANEL_INSET,
        )
        painter.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_Clear
        )
        painter.fillRect(self.rect(), Qt.GlobalColor.transparent)
        painter.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_SourceOver
        )
        painter.setPen(Qt.PenStyle.NoPen)
        for spread, alpha in self._SHADOW_LAYERS:
            shadow_rect = panel.adjusted(
                -spread,
                1,
                spread,
                spread + 1,
            )
            painter.setBrush(QColor(0, 0, 0, alpha))
            radius = self._PANEL_RADIUS + spread
            painter.drawRoundedRect(shadow_rect, radius, radius)
        painter.setBrush(Qt.GlobalColor.white)
        painter.setPen(QPen(QColor("#dce4e4"), 1))
        painter.drawRoundedRect(
            panel,
            self._PANEL_RADIUS,
            self._PANEL_RADIUS,
        )
        painter.end()
        super().paintEvent(event)


# @arch mix-browser.popup-menu-toggle-filter handler | en: Closes an owned popup on repeated activation and suppresses dismissal click replay | zh: 重复激活弹层拥有控件时关闭弹层，并拦截关闭事件重放的点击
class _PopupMenuToggleFilter(QObject):
    def __init__(
        self,
        owner: QWidget,
        menu: QMenu,
        owner_global_rect_provider: Callable[[], QRect | None] | None = None,
    ) -> None:
        super().__init__(owner)
        self._menu: QMenu | None = menu
        self._owner: QWidget | None = owner
        self._owner_global_rect_provider = owner_global_rect_provider
        self._application = QApplication.instance()
        self._closing_key: int | None = None
        self._dismissal_pending = False
        self._swallow_mouse_release: Qt.MouseButton | None = None
        menu.aboutToShow.connect(self._install_application_filter)
        menu.aboutToHide.connect(self._mark_dismissal_pending)
        menu.destroyed.connect(self._forget_menu)
        owner.destroyed.connect(self._on_owner_destroyed)
        owner.installEventFilter(self)
        if self._application is not None:
            self._application.aboutToQuit.connect(self._on_application_quit)
        if menu.isVisible():
            self._install_application_filter()

    def eventFilter(self, watched, event) -> bool:
        if self._owner is None:
            self._remove_application_filter()
            return False
        if (
            event.type() == QEvent.Type.MouseButtonRelease
            and event.button() == self._swallow_mouse_release
        ):
            self._swallow_mouse_release = None
            self._dismissal_pending = False
            if self._menu is None or not self._menu.isVisible():
                self._remove_application_filter()
            event.accept()
            return True

        if (
            event.type() == QEvent.Type.MouseButtonPress
            and event.button() == Qt.MouseButton.LeftButton
        ):
            global_position = event.globalPosition().toPoint()
            owner_rect = self._owner_global_rect()
            menu = self._menu
            if (
                menu is not None
                and menu.isVisible()
                and owner_rect is not None
                and owner_rect.contains(global_position)
                and not menu.frameGeometry().contains(global_position)
            ):
                self._swallow_mouse_release = event.button()
                menu.close()
                event.accept()
                return True
            if (
                self._dismissal_pending
                and owner_rect is not None
                and owner_rect.contains(global_position)
            ):
                self._swallow_mouse_release = event.button()
                self._dismissal_pending = False
                event.accept()
                return True

        if (
            watched is self._owner
            and event.type() == QEvent.Type.KeyRelease
            and self._closing_key == event.key()
        ):
            self._closing_key = None
            event.accept()
            return True

        if (
            watched is self._owner
            and event.type() == QEvent.Type.KeyPress
            and event.key()
            in (
                Qt.Key.Key_Space,
                Qt.Key.Key_Return,
                Qt.Key.Key_Enter,
            )
            and self._menu is not None
            and self._menu.isVisible()
        ):
            self._closing_key = event.key()
            self._menu.close()
            event.accept()
            return True

        return super().eventFilter(watched, event)

    def _install_application_filter(self) -> None:
        if self._application is not None:
            self._application.installEventFilter(self)

    def _remove_application_filter(self) -> None:
        application = self._application
        if application is None:
            return
        try:
            application.removeEventFilter(self)
        except RuntimeError:
            self._application = None

    def _on_application_quit(self) -> None:
        self._remove_application_filter()
        self._application = None

    def _mark_dismissal_pending(self) -> None:
        self._dismissal_pending = True
        QTimer.singleShot(0, self._clear_dismissal_pending)

    def _clear_dismissal_pending(self) -> None:
        self._dismissal_pending = False
        if self._swallow_mouse_release is None:
            self._remove_application_filter()

    def consume_pending_dismissal(self) -> bool:
        if not self._dismissal_pending:
            return False
        self._dismissal_pending = False
        return True

    def _owner_global_rect(self) -> QRect | None:
        owner = self._owner
        if owner is None:
            return None
        if self._owner_global_rect_provider is not None:
            return self._owner_global_rect_provider()
        rect = owner.rect()
        return rect.translated(owner.mapToGlobal(rect.topLeft()))

    def _forget_menu(self, *_args) -> None:
        self._menu = None
        self._dismissal_pending = False
        self._swallow_mouse_release = None
        self._remove_application_filter()

    def detach(self) -> None:
        self._remove_application_filter()
        owner = self._owner
        if owner is not None:
            try:
                owner.removeEventFilter(self)
            except RuntimeError:
                pass
        self._owner = None
        self._menu = None
        self._dismissal_pending = False
        self._swallow_mouse_release = None

    def _on_owner_destroyed(self, *_args) -> None:
        self._owner = None
        self._menu = None
        self._dismissal_pending = False
        self._swallow_mouse_release = None
        self._remove_application_filter()


# @arch mix-browser.bind-popup-menu-toggle utility | en: Adds close-on-second-activation behavior to popup owners | zh: 为弹层拥有控件启用再次点击收回行为
def bind_popup_menu_toggle(
    owner: QWidget,
    menu: QMenu | None,
    *,
    owner_global_rect_provider: Callable[[], QRect | None] | None = None,
) -> None:
    current_filter = getattr(owner, "_rounded_menu_toggle_filter", None)
    if current_filter is not None:
        current_filter.detach()
        current_filter.deleteLater()
        delattr(owner, "_rounded_menu_toggle_filter")
    if menu is None:
        return

    toggle_filter = _PopupMenuToggleFilter(
        owner,
        menu,
        owner_global_rect_provider,
    )
    owner._rounded_menu_toggle_filter = toggle_filter


# @arch mix-browser.consume-pending-popup-toggle utility | en: Prevents a popup owner from reopening its menu during the dismissal activation | zh: 阻止弹层拥有控件在关闭弹层的同一次激活中重新打开菜单
def consume_pending_popup_toggle(owner: QWidget) -> bool:
    toggle_filter = getattr(owner, "_rounded_menu_toggle_filter", None)
    return (
        toggle_filter.consume_pending_dismissal()
        if toggle_filter is not None
        else False
    )


# @arch mix-browser.forward-wheel-event-to-parent utility | en: Forwards a wheel event from a control to its parent widget chain | zh: 将控件上的滚轮事件转交给上层控件链
def forward_wheel_event_to_parent(
    widget: QWidget,
    event: QWheelEvent,
) -> None:
    ancestors: list[QWidget] = []
    parent = widget.parentWidget()
    while parent is not None:
        ancestors.append(parent)
        parent = parent.parentWidget()
    if not ancestors:
        event.ignore()
        return

    seen_targets: set[int] = set()
    for ancestor in ancestors:
        target = (
            ancestor.viewport()
            if isinstance(ancestor, QAbstractScrollArea)
            else ancestor
        )
        if id(target) in seen_targets:
            continue
        seen_targets.add(id(target))
        target_origin = QPointF(target.mapToGlobal(QPoint(0, 0)))
        forwarded = QWheelEvent(
            event.globalPosition() - target_origin,
            event.globalPosition(),
            event.pixelDelta(),
            event.angleDelta(),
            event.buttons(),
            event.modifiers(),
            event.phase(),
            event.inverted(),
            event.source(),
        )
        forwarded.ignore()
        QApplication.sendEvent(target, forwarded)
        if forwarded.isAccepted():
            break
    event.accept()


# @arch mix-browser.rounded-combo-box component | en: Uses the shared rounded menu and delegates disabled wheel input to parent widgets | zh: 使用统一圆角菜单展示下拉选项，并将禁用的滚轮输入交给上层控件
class RoundedComboBox(QComboBox):
    status_tip_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._popup_menu: RoundedMenu | None = None
        self._popup_bounds_widget: QWidget | None = None
        self._wheel_changes_disabled = False
        self._widest_candidate_width = _ROUNDED_COMBO_BOX_CONTENT_RESERVE
        self.model().rowsInserted.connect(self._on_items_inserted)
        self.model().rowsRemoved.connect(self._refresh_content_width)
        self.model().modelReset.connect(self._refresh_content_width)
        self.model().dataChanged.connect(self._refresh_content_width)
        self._refresh_content_width()

    def set_wheel_changes_disabled(self, disabled: bool) -> None:
        self._wheel_changes_disabled = bool(disabled)

    def set_popup_bounds_widget(self, widget: QWidget | None) -> None:
        self._popup_bounds_widget = widget
        if self._popup_menu is not None:
            self._popup_menu.set_popup_bounds_widget(widget)

    def wheelEvent(self, event) -> None:
        if self._wheel_changes_disabled:
            forward_wheel_event_to_parent(self, event)
            return
        super().wheelEvent(event)

    def paintEvent(self, event) -> None:
        text = self.currentText()
        prefix = _parenthetical_label_prefix(text)
        if self.isEditable() or prefix is None:
            super().paintEvent(event)
            return

        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        text_width = popup_combo_label_text_width(self)
        if not option.currentIcon.isNull():
            text_width -= self.iconSize().width() + 4
        elided_text = elide_popup_combo_label(
            text,
            self.font(),
            max(0, text_width),
        )
        if elided_text == text:
            super().paintEvent(event)
            return

        option.currentText = elided_text
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in {
            QEvent.Type.FontChange,
            QEvent.Type.ApplicationFontChange,
            QEvent.Type.LanguageChange,
        }:
            self._refresh_content_width()

    def _on_items_inserted(self, parent, first: int, last: int) -> None:
        if parent.isValid():
            self._refresh_content_width()
            return
        widest_width = max(
            (self._item_content_width(index) for index in range(first, last + 1)),
            default=_ROUNDED_COMBO_BOX_CONTENT_RESERVE,
        )
        self._widest_candidate_width = max(
            self._widest_candidate_width,
            widest_width,
        )
        self.setFixedWidth(self._widest_candidate_width)

    def _refresh_content_width(self, *_args) -> None:
        self._widest_candidate_width = max(
            (
                self._item_content_width(index)
                for index in range(self.count())
            ),
            default=_ROUNDED_COMBO_BOX_CONTENT_RESERVE,
        )
        self.setFixedWidth(self._widest_candidate_width)

    def _item_content_width(self, index: int) -> int:
        width = popup_combo_width_for_candidates(
            (self.itemText(index),),
            self.font(),
        )
        if not self.itemIcon(index).isNull():
            width += self.iconSize().width() + 4
        return width

    def showPopup(self) -> None:
        if consume_pending_popup_toggle(self):
            return
        if self._popup_menu is not None and self._popup_menu.isVisible():
            self._popup_menu.close()
            return

        menu = RoundedMenu(parent=self)
        self._popup_menu = menu
        menu.set_popup_bounds_widget(self._popup_bounds_widget)
        menu.status_tip_changed.connect(self.status_tip_changed.emit)
        bind_popup_menu_toggle(self, menu)
        model = self.model()
        current_action = None
        check_icon = QIcon(str(CHECK_ICON_PATH))
        for index in range(self.count()):
            action = menu.addAction(self.itemText(index))
            status_tip = self.itemData(index, Qt.ItemDataRole.StatusTipRole)
            if not status_tip:
                status_tip = self.itemData(index, Qt.ItemDataRole.ToolTipRole)
            if status_tip:
                action.setStatusTip(str(status_tip))
            is_current = index == self.currentIndex()
            if is_current:
                action.setIcon(check_icon)
                current_action = action
            else:
                icon = self.itemIcon(index)
                if not icon.isNull():
                    action.setIcon(icon)
            model_index = model.index(index, self.modelColumn())
            enabled = bool(
                model_index.isValid()
                and model.flags(model_index) & Qt.ItemFlag.ItemIsEnabled
            )
            action.setEnabled(enabled)
            action.triggered.connect(
                lambda _checked=False, item_index=index: (
                    self._activate_popup_item(item_index)
                )
            )

        if current_action is not None and current_action.isEnabled():
            menu.setActiveAction(current_action)
        menu.aboutToHide.connect(
            lambda active_menu=menu: self._clear_popup_menu(active_menu)
        )
        anchor = QRect(self.mapToGlobal(self.rect().topLeft()), self.size())
        menu.fit_width_to_contents(
            self.width() + 2 * RoundedMenu.PANEL_INSET,
            anchor,
        )
        position = self.mapToGlobal(
            QPoint(
                -RoundedMenu.PANEL_INSET,
                self.height() + 3 - RoundedMenu.PANEL_INSET,
            )
        )
        menu.popup(position)

    def hidePopup(self) -> None:
        if self._popup_menu is not None:
            self._popup_menu.close()
            return
        super().hidePopup()

    def _activate_popup_item(self, index: int) -> None:
        self.setCurrentIndex(index)
        self.activated[int].emit(index)
        self.textActivated.emit(self.itemText(index))

    def _clear_popup_menu(self, menu: RoundedMenu) -> None:
        if self._popup_menu is menu:
            self._popup_menu = None
        menu.deleteLater()


# @arch mix-browser.exec-rounded-context-menu utility | en: Displays existing widget actions in the shared rounded context menu | zh: 使用统一圆角菜单展示控件已有操作
def exec_rounded_context_menu(
    source_menu: QMenu,
    global_position: QPoint,
    *,
    parent: QWidget | None = None,
) -> QAction | None:
    menu = RoundedMenu(parent=parent)
    menu.addActions(source_menu.actions())
    return menu.exec(global_position)


# @arch mix-browser.rounded-context-menu-filter handler | en: Routes text controls and interactive labels through the shared rounded menu | zh: 将文本控件和交互式标签的右键菜单交给统一圆角菜单
class _RoundedContextMenuEventFilter(QObject):
    _LABEL_LINK_PROPERTY = "_ra2ayrmbRoundedContextMenuHoveredLink"
    _LABEL_LINK_TRACKED_PROPERTY = "_ra2ayrmbRoundedContextMenuLinkTracked"

    def eventFilter(self, watched, event) -> bool:
        if isinstance(watched, QLabel):
            if event.type() == QEvent.Type.Enter:
                self._track_label_link(watched)
                return False
            if event.type() == QEvent.Type.Leave:
                watched.setProperty(self._LABEL_LINK_PROPERTY, "")
                return False
            if event.type() != QEvent.Type.ContextMenu:
                return False
            self._track_label_link(watched)
            return self._show_label_context_menu(watched, event)

        if event.type() != QEvent.Type.ContextMenu:
            return False
        if isinstance(watched, QLineEdit):
            editor = watched
            position = event.pos()
        elif isinstance(watched, (QPlainTextEdit, QTextEdit)):
            editor = watched
            position = event.pos()
        else:
            if not isinstance(watched, QWidget):
                return False
            editor = watched.parentWidget()
            if (
                not isinstance(editor, (QPlainTextEdit, QTextEdit))
                or editor.viewport() is not watched
            ):
                return False
            position = watched.mapTo(editor, event.pos())

        if (
            editor.contextMenuPolicy()
            != Qt.ContextMenuPolicy.DefaultContextMenu
            or editor.property("customContextMenuHandled")
        ):
            return False
        if isinstance(editor, QLineEdit):
            source_menu = editor.createStandardContextMenu()
        else:
            source_menu = editor.createStandardContextMenu(position)
        exec_rounded_context_menu(
            source_menu,
            event.globalPos(),
            parent=editor,
        )
        event.accept()
        return True

    def _track_label_link(self, label: QLabel) -> None:
        if label.property(self._LABEL_LINK_TRACKED_PROPERTY):
            return
        if not (
            label.textInteractionFlags()
            & Qt.TextInteractionFlag.LinksAccessibleByMouse
        ):
            return
        label.linkHovered.connect(self._remember_label_link)
        label.setProperty(self._LABEL_LINK_TRACKED_PROPERTY, True)

    def _remember_label_link(self, url: str) -> None:
        label = self.sender()
        if isinstance(label, QLabel):
            label.setProperty(self._LABEL_LINK_PROPERTY, url)

    def _show_label_context_menu(self, label: QLabel, event) -> bool:
        if (
            label.contextMenuPolicy()
            != Qt.ContextMenuPolicy.DefaultContextMenu
            or label.property("customContextMenuHandled")
        ):
            return False

        flags = label.textInteractionFlags()
        selectable = bool(
            flags
            & (
                Qt.TextInteractionFlag.TextSelectableByMouse
                | Qt.TextInteractionFlag.TextSelectableByKeyboard
            )
        )
        link = str(label.property(self._LABEL_LINK_PROPERTY) or "")
        if not (selectable or link):
            return False

        menu = RoundedMenu(parent=label)
        if selectable:
            copy_action = menu.addAction(self.tr("Copy"))
            copy_action.setShortcut(QKeySequence.StandardKey.Copy)
            copy_action.setEnabled(label.hasSelectedText())
            copy_action.triggered.connect(
                lambda _checked=False, target=label: QApplication.clipboard().setText(
                    target.selectedText()
                )
            )

        if link:
            if selectable:
                menu.addSeparator()
            copy_link_action = menu.addAction(self.tr("Copy Link Address"))
            copy_link_action.triggered.connect(
                lambda _checked=False, target_link=link: QApplication.clipboard().setText(
                    target_link
                )
            )

        if selectable:
            if link:
                menu.addSeparator()
            select_all_action = menu.addAction(self.tr("Select All"))
            select_all_action.setShortcut(QKeySequence.StandardKey.SelectAll)
            select_all_action.triggered.connect(
                lambda _checked=False, target=label: target.setSelection(
                    0,
                    len(target.text()),
                )
            )

        menu.exec(event.globalPos())
        event.accept()
        return True


# @arch mix-browser.install-rounded-context-menus utility | en: Installs shared rounded menus for text controls and interactive labels | zh: 为文本控件和交互式标签安装统一圆角右键菜单
def install_rounded_context_menus(application: QApplication) -> None:
    property_name = "_ra2ayrmbRoundedContextMenuFilter"
    if application.property(property_name):
        return
    context_filter = _RoundedContextMenuEventFilter(application)
    application.installEventFilter(context_filter)
    application.setProperty(property_name, True)
