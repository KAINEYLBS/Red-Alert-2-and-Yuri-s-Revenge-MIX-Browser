"""Shared button drawing and press feedback."""

from __future__ import annotations

from collections.abc import Iterable
from math import ceil

from PySide6.QtCore import (
    QEasingCurve,
    Property,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
)
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPalette
from PySide6.QtWidgets import (
    QAbstractButton,
    QDialogButtonBox,
    QPushButton,
    QStyle,
    QStyleOptionButton,
    QStyleOptionToolButton,
    QToolButton,
    QWidget,
)

from mix_browser.shared.popup_controls import bind_popup_menu_toggle


_PRESS_DEPTH = 2
POPUP_BUTTON_DIVIDER_INSET = 29
POPUP_BUTTON_TEXT_EDGE_GAP = 4
_POPUP_BUTTON_BORDER_WIDTH = 1
POPUP_TOOL_BUTTON_TEXT_LEFT_PADDING = 8
POPUP_TOOL_BUTTON_MENU_AREA_WIDTH = 24
POPUP_TOOL_BUTTON_TEXT_ARROW_GAP = 4
POPUP_TOOL_BUTTON_ARROW_SIZE = 12
_POPUP_TOOL_BUTTON_TEXT_WIDTH_RESERVE = (
    POPUP_TOOL_BUTTON_TEXT_LEFT_PADDING
    + POPUP_TOOL_BUTTON_MENU_AREA_WIDTH
    + POPUP_TOOL_BUTTON_TEXT_ARROW_GAP
    + 2 * _POPUP_BUTTON_BORDER_WIDTH
)
POPUP_BUTTON_TEXT_WIDTH_RESERVE = _POPUP_TOOL_BUTTON_TEXT_WIDTH_RESERVE
_FLAT_TOOL_BUTTONS = {
    "BreadcrumbButton",
    "ClearSortButton",
    "InteractionHelpButton",
    "messageDialogCloseButton",
    "PaletteSelectionHelpButton",
}


def popup_button_width_for_text(
    text: str,
    font: QFont,
) -> int:  # @arch mix-browser.popup-button-width utility | en: Measures popup button text with the shared compact arrow reserve. | zh: 按统一的紧凑箭头预留量测量弹层按钮文本宽度。
    text_width = ceil(QFontMetricsF(font).horizontalAdvance(text))
    return text_width + POPUP_BUTTON_TEXT_WIDTH_RESERVE


def _shadow_color(widget) -> QColor:
    if not widget.isEnabled():
        return QColor("#dfe5e5")
    value = getattr(widget, "pressShadowColor", QColor("#91a3a4"))
    color = QColor(value)
    return color if color.isValid() else QColor("#91a3a4")


def _corner_radius(widget) -> float:
    return max(0.0, float(getattr(widget, "pressCornerRadius", 4.0)))


def _popup_button_text_rect(rect: QRect) -> QRect:
    left = rect.left() + _POPUP_BUTTON_BORDER_WIDTH + POPUP_BUTTON_TEXT_EDGE_GAP
    right = (
        rect.right()
        - POPUP_BUTTON_DIVIDER_INSET
        - _POPUP_BUTTON_BORDER_WIDTH
        - POPUP_BUTTON_TEXT_EDGE_GAP
    )
    return QRect(left, rect.top(), max(0, right - left + 1), rect.height())


def draw_application_button(
    widget,
    option: QStyleOptionButton,
    painter: QPainter,
    *,
    popup: bool = False,
    press_offset: float = 0.0,
    text_font: QFont | None = None,
) -> None:  # @arch mix-browser.draw-application-button utility | en: Draws an application action or popup button with shared geometry. | zh: 按统一几何绘制应用操作按钮或弹层按钮。
    style = widget.style()
    if popup:
        if option.features & QStyleOptionButton.ButtonFeature.HasMenu:
            face_option = QStyleOptionButton(option)
            face_option.text = ""
            style.drawControl(
                QStyle.ControlElement.CE_PushButton,
                face_option,
                painter,
                widget,
            )
            text_rect = _popup_button_text_rect(option.rect)
            font = text_font if text_font is not None else widget.font()
            text = QFontMetricsF(font).elidedText(
                option.text,
                Qt.TextElideMode.ElideRight,
                text_rect.width(),
            )
            painter.save()
            painter.setClipRect(text_rect)
            painter.setFont(font)
            color_group = (
                QPalette.ColorGroup.Active
                if option.state & QStyle.StateFlag.State_Enabled
                else QPalette.ColorGroup.Disabled
            )
            painter.setPen(
                widget.palette().color(
                    color_group,
                    QPalette.ColorRole.ButtonText,
                )
            )
            painter.drawText(
                text_rect,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                text,
            )
            painter.restore()
        else:
            style.drawControl(
                QStyle.ControlElement.CE_PushButton,
                option,
                painter,
                widget,
            )
        if option.features & QStyleOptionButton.ButtonFeature.HasMenu:
            rect = option.rect
            painter.save()
            painter.setPen(QColor("#d7dfe6"))
            divider_x = rect.right() - POPUP_BUTTON_DIVIDER_INSET
            painter.drawLine(
                divider_x,
                rect.top() + 4,
                divider_x,
                rect.bottom() - 4,
            )
            painter.restore()
        return

    full_rect = QRect(option.rect)
    depth = min(_PRESS_DEPTH, max(0, full_rect.height() - 1))
    face_height = full_rect.height() - depth
    if depth <= 0 or face_height <= 0:
        style.drawControl(
            QStyle.ControlElement.CE_PushButton,
            option,
            painter,
            widget,
        )
        return

    painter.save()
    painter.setClipRect(full_rect, Qt.ClipOperation.IntersectClip)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    shadow_rect = QRectF(full_rect).adjusted(0.0, float(depth), 0.0, 0.0)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(_shadow_color(widget))
    radius = min(_corner_radius(widget), shadow_rect.height() / 2)
    painter.drawRoundedRect(shadow_rect, radius, radius)

    face_option = QStyleOptionButton(option)
    face_option.rect = QRect(
        full_rect.x(),
        full_rect.y(),
        full_rect.width(),
        face_height,
    )
    painter.translate(0.0, max(0.0, min(float(depth), press_offset)))
    style.drawControl(
        QStyle.ControlElement.CE_PushButton,
        face_option,
        painter,
        widget,
    )
    painter.restore()


class ApplicationPushButton(QPushButton):  # @arch mix-browser.application-push-button component | en: Gives action buttons shared layered press feedback while preserving stylesheet states. | zh: 为操作按钮提供统一的分层按压反馈，同时保留样式表定义的状态外观。
    """An action button with a two-pixel lower shadow face."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.setMinimumHeight(30)
        self._press_offset = 0.0
        self._press_animation = QPropertyAnimation(self, b"pressOffset", self)
        self._press_animation.setDuration(75)
        self._press_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.pressed.connect(lambda: self._animate_press(_PRESS_DEPTH))
        self.released.connect(lambda: self._animate_press(0.0))

    def _get_press_offset(self) -> float:
        return self._press_offset

    def _set_press_offset(self, value: float) -> None:
        self._press_offset = max(0.0, min(float(_PRESS_DEPTH), value))
        self.update()

    pressOffset = Property(float, _get_press_offset, _set_press_offset)
    pressShadowColor = Property(
        QColor,
        lambda self: QColor(
            getattr(self, "_press_shadow_color", QColor("#91a3a4"))
        ),
        lambda self, value: setattr(self, "_press_shadow_color", QColor(value)),
    )
    pressCornerRadius = Property(
        float,
        lambda self: getattr(self, "_press_corner_radius", 4.0),
        lambda self, value: setattr(self, "_press_corner_radius", float(value)),
    )

    def _animate_press(self, target: float) -> None:
        self._press_animation.stop()
        self._press_animation.setStartValue(self._press_offset)
        self._press_animation.setEndValue(target)
        self._press_animation.start()

    def paintEvent(self, _event) -> None:
        option = QStyleOptionButton()
        self.initStyleOption(option)
        popup = self.menu() is not None or bool(self.property("popupControl"))
        painter = QPainter(self)
        draw_application_button(
            self,
            option,
            painter,
            popup=popup,
            press_offset=self._press_offset,
        )
        painter.end()


_DIALOG_ROLE_NAMES = {
    QDialogButtonBox.ButtonRole.AcceptRole: "accept",
    QDialogButtonBox.ButtonRole.YesRole: "accept",
    QDialogButtonBox.ButtonRole.DestructiveRole: "destructive",
    QDialogButtonBox.ButtonRole.RejectRole: "reject",
    QDialogButtonBox.ButtonRole.NoRole: "reject",
}


# @arch mix-browser.configure-dialog-button utility | en: Applies shared dialog sizing and semantic color to an application button | zh: 为应用对话框按钮统一设置尺寸和语义强调色
def configure_dialog_button(
    button: QAbstractButton,
    role: QDialogButtonBox.ButtonRole | str,
    *,
    minimum_width: int = 84,
) -> None:
    button.setObjectName("messageDialogButton")
    role_name = (
        role
        if isinstance(role, str)
        else _DIALOG_ROLE_NAMES.get(role, "neutral")
    )
    if role_name not in {"accept", "reject", "neutral", "warning", "destructive"}:
        role_name = "neutral"
    button.setProperty("dialogRole", role_name)
    button.setMinimumWidth(minimum_width)
    button.setFixedHeight(30)
    button.style().unpolish(button)
    button.style().polish(button)
    button.update()


# @arch mix-browser.configure-bulk-selection-button utility | en: Applies the shared size to application-wide bulk selection actions | zh: 为应用内批量选择操作按钮设置统一尺寸
def configure_bulk_selection_button(
    button: QAbstractButton,
    *,
    dialog_role: QDialogButtonBox.ButtonRole | None = None,
) -> None:
    if dialog_role is not None:
        configure_dialog_button(
            button,
            dialog_role,
            minimum_width=120,
        )
        return
    button.setMinimumWidth(120)
    button.setFixedHeight(30)


class ApplicationDialogButtonBox(QDialogButtonBox):  # @arch mix-browser.application-dialog-button-box component | en: Creates dialog buttons with shared press feedback while preserving standard roles and signals. | zh: 使用统一按压反馈创建对话框按钮，同时保留标准角色与信号。
    """A dialog button box that renders its own QPushButton controls consistently."""

    def __init__(self, *args, **kwargs) -> None:
        standard_buttons = kwargs.pop("standardButtons", None)
        center_buttons = kwargs.pop("centerButtons", None)
        orientation = kwargs.pop("orientation", None)
        parent = kwargs.pop("parent", None)
        if kwargs:
            unexpected = next(iter(kwargs))
            raise TypeError(f"Unexpected keyword argument: {unexpected}")

        if args:
            first = args[0]
            if isinstance(first, QWidget):
                parent = first
            elif isinstance(first, Qt.Orientation):
                orientation = first
                if len(args) > 1:
                    parent = args[1]
            else:
                standard_buttons = first
                if len(args) > 1:
                    second = args[1]
                    if isinstance(second, Qt.Orientation):
                        orientation = second
                        if len(args) > 2:
                            parent = args[2]
                    else:
                        parent = second

        if orientation is None:
            orientation = Qt.Orientation.Horizontal
        super().__init__(orientation, parent)
        self._application_standard_buttons: dict[
            QDialogButtonBox.StandardButton,
            ApplicationPushButton,
        ] = {}
        if center_buttons is not None:
            self.setCenterButtons(bool(center_buttons))
        if standard_buttons is not None:
            self.setStandardButtons(standard_buttons)

    def addButton(
        self,
        button: str | QAbstractButton | QDialogButtonBox.StandardButton,
        role: QDialogButtonBox.ButtonRole | None = None,
    ) -> QPushButton | None:
        if isinstance(button, QDialogButtonBox.StandardButton):
            existing = self._application_standard_buttons.get(button)
            if existing is not None:
                return existing
            return self._add_standard_button(button)
        if isinstance(button, str):
            if role is None:
                raise TypeError("A button role is required when adding a text button")
            button = ApplicationPushButton(button)
            configure_dialog_button(button, role)
            super().addButton(button, role)
            return button
        result = super().addButton(button, role)
        if role is not None:
            configure_dialog_button(button, role)
        return result

    def button(
        self,
        which: QDialogButtonBox.StandardButton,
    ) -> QPushButton | None:
        try:
            standard_button = QDialogButtonBox.StandardButton(which)
        except (TypeError, ValueError, OverflowError):
            standard_button = QDialogButtonBox.StandardButton.NoButton
        if standard_button in self._application_standard_buttons:
            return self._application_standard_buttons[standard_button]
        return super().button(which)

    def standardButton(
        self,
        button: QAbstractButton,
    ) -> QDialogButtonBox.StandardButton:
        for standard_button, application_button in (
            self._application_standard_buttons.items()
        ):
            if application_button is button:
                return standard_button
        return super().standardButton(button)

    def standardButtons(self) -> QDialogButtonBox.StandardButton:
        buttons = super().standardButtons()
        for standard_button in self._application_standard_buttons:
            buttons |= standard_button
        return buttons

    def setStandardButtons(self, buttons) -> None:
        for application_button in tuple(
            self._application_standard_buttons.values()
        ):
            super().removeButton(application_button)
            application_button.deleteLater()
        self._application_standard_buttons.clear()

        standard_buttons = QDialogButtonBox.StandardButton(buttons)
        if standard_buttons == QDialogButtonBox.StandardButton.NoButton:
            return

        template = QDialogButtonBox(standard_buttons, self.orientation())
        for native_button in template.buttons():
            standard_button = template.standardButton(native_button)
            if standard_button == QDialogButtonBox.StandardButton.NoButton:
                continue
            self._add_standard_button(
                standard_button,
                source_button=native_button,
                role=template.buttonRole(native_button),
            )

    def removeButton(self, button: QAbstractButton) -> None:
        for standard_button, application_button in tuple(
            self._application_standard_buttons.items()
        ):
            if application_button is button:
                del self._application_standard_buttons[standard_button]
        super().removeButton(button)

    def _add_standard_button(
        self,
        standard_button: QDialogButtonBox.StandardButton,
        *,
        source_button: QPushButton | None = None,
        role: QDialogButtonBox.ButtonRole | None = None,
    ) -> ApplicationPushButton:
        if source_button is None or role is None:
            template = QDialogButtonBox(standard_button, self.orientation())
            source_button = template.button(standard_button)
            if source_button is None:
                raise ValueError(
                    f"Qt did not create standard button {standard_button!r}"
                )
            role = template.buttonRole(source_button)

        application_button = ApplicationPushButton(source_button.text(), self)
        configure_dialog_button(application_button, role)
        application_button.setIcon(source_button.icon())
        application_button.setAutoDefault(source_button.autoDefault())
        application_button.setDefault(source_button.isDefault())
        application_button.setShortcut(source_button.shortcut())
        application_button.setToolTip(source_button.toolTip())
        application_button.setStatusTip(source_button.statusTip())
        application_button.setWhatsThis(source_button.whatsThis())
        application_button.setAccessibleName(source_button.accessibleName())
        application_button.setAccessibleDescription(
            source_button.accessibleDescription()
        )
        super().addButton(application_button, role)
        self._application_standard_buttons[standard_button] = application_button
        return application_button


class ApplicationToolButton(QToolButton):  # @arch mix-browser.application-tool-button component | en: Gives tool actions shared press feedback, stable candidate-based popup widths, and close-on-repeat menu behavior. | zh: 为工具操作提供统一按压反馈、按候选文案稳定弹层宽度，并在重复激活时收回弹出菜单。
    """A tool button that shares the application's action press geometry."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._press_offset = 0.0
        self._popup_text_candidates: tuple[str, ...] = ()
        self._press_animation = QPropertyAnimation(self, b"pressOffset", self)
        self._press_animation.setDuration(75)
        self._press_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.pressed.connect(lambda: self._animate_press(_PRESS_DEPTH))
        self.released.connect(lambda: self._animate_press(0.0))

    def setMenu(self, menu) -> None:
        super().setMenu(menu)
        self.setProperty("popupControl", menu is not None)
        bind_popup_menu_toggle(self, menu)
        self.style().unpolish(self)
        self.style().polish(self)
        self.updateGeometry()
        self.update()

    def set_popup_text_candidates(self, candidates: Iterable[str]) -> None:
        """Reserve a stable width for every label this popup control may show."""
        normalized = tuple(
            dict.fromkeys(str(candidate) for candidate in candidates)
        )
        if normalized == self._popup_text_candidates:
            return
        self._popup_text_candidates = normalized
        self.updateGeometry()

    def _popup_control_width(self) -> int | None:
        if not self.property("popupControl"):
            return None
        width = max(
            popup_button_width_for_text(text, self.font())
            for text in (self.text(), *self._popup_text_candidates)
        )
        if not self.icon().isNull():
            width += self.iconSize().width()
            if self.text():
                width += 6
        return max(self.minimumWidth(), width)

    def sizeHint(self) -> QSize:
        size = super().sizeHint()
        width = self._popup_control_width()
        if width is None:
            return size
        return QSize(width, size.height())

    def minimumSizeHint(self) -> QSize:
        size = super().minimumSizeHint()
        width = self._popup_control_width()
        if width is None:
            return size
        return QSize(width, size.height())

    def _get_press_offset(self) -> float:
        return self._press_offset

    def _set_press_offset(self, value: float) -> None:
        self._press_offset = max(0.0, min(float(_PRESS_DEPTH), value))
        self.update()

    pressOffset = Property(float, _get_press_offset, _set_press_offset)
    pressShadowColor = Property(
        QColor,
        lambda self: QColor(
            getattr(self, "_press_shadow_color", QColor("#91a3a4"))
        ),
        lambda self, value: setattr(self, "_press_shadow_color", QColor(value)),
    )
    pressCornerRadius = Property(
        float,
        lambda self: getattr(self, "_press_corner_radius", 4.0),
        lambda self, value: setattr(self, "_press_corner_radius", float(value)),
    )

    def _animate_press(self, target: float) -> None:
        self._press_animation.stop()
        self._press_animation.setStartValue(self._press_offset)
        self._press_animation.setEndValue(target)
        self._press_animation.start()

    def clear_press_state(self) -> None:
        self._press_animation.stop()
        self.setDown(False)
        self._press_offset = 0.0
        self.update()

    def paintEvent(self, _event) -> None:
        if self._uses_flat_style():
            super().paintEvent(_event)
            return

        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        if self.menu() is not None:
            super().paintEvent(_event)
            return

        full_rect = QRect(option.rect)
        depth = min(_PRESS_DEPTH, max(0, full_rect.height() - 1))
        face_height = full_rect.height() - depth
        if depth <= 0 or face_height <= 0:
            super().paintEvent(_event)
            return
        if not self.isEnabled() and not self.property("disabledButtonDepth"):
            super().paintEvent(_event)
            return

        painter = QPainter(self)
        painter.save()
        painter.setClipRect(full_rect, Qt.ClipOperation.IntersectClip)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        shadow_rect = QRectF(full_rect).adjusted(0.0, float(depth), 0.0, 0.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_shadow_color(self))
        radius = min(_corner_radius(self), shadow_rect.height() / 2)
        painter.drawRoundedRect(shadow_rect, radius, radius)
        face_option = QStyleOptionToolButton(option)
        face_option.rect = QRect(
            full_rect.x(),
            full_rect.y(),
            full_rect.width(),
            face_height,
        )
        painter.translate(0.0, max(0.0, min(float(depth), self._press_offset)))
        self.style().drawComplexControl(
            QStyle.ComplexControl.CC_ToolButton,
            face_option,
            painter,
            self,
        )
        painter.restore()

    def _uses_flat_style(self) -> bool:
        return (
            self.objectName() in _FLAT_TOOL_BUTTONS
            or bool(self.property("flatButton"))
            or bool(self.property("popupControl"))
        )
