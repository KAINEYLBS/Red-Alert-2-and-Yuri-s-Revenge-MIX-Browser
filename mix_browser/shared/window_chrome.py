from __future__ import annotations

import logging

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt, QTimer, Slot
from PySide6.QtGui import QColor, QCursor, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QAbstractButton,
    QCheckBox,
    QColorDialog,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox as _QtMessageBox,
    QSizePolicy,
    QStyle,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid as is_qobject_valid

from mix_browser.shared.button_style import (
    ApplicationDialogButtonBox,
    ApplicationPushButton as QPushButton,
    configure_dialog_button,
)
from mix_browser.shared.cached_shadow import CachedShadowSurface
from mix_browser.shared.contrast_close_button import ContrastCloseButton
from mix_browser.shared.dialog_transition import (
    DialogTransitionMixin,
    dialog_transitions_enabled,
)
from mix_browser.shared.window_overlay import (
    WINDOW_DIM_OVERLAY_OWNER_KEY_PROPERTY,
    WindowDimOverlay,
    WindowDimOverlayLease,
    acquire_window_dim_overlay,
)


_RESIZE_BORDER_WIDTH = 6
APPLICATION_DIALOG_CHROME_PROPERTY = "applicationDialogChrome"
APPLICATION_DIALOG_CHROME_INSTALLED_PROPERTY = (
    "_applicationDialogChromeInstalled"
)
APPLICATION_DIALOG_CHROME_PREPARED_PROPERTY = (
    "_applicationDialogChromePrepared"
)
_DIALOG_CHROME_FILTER_PROPERTY = "_applicationDialogChromeFilterInstalled"
_RESIZE_CONTROLLER_INSTALLED_PROPERTY = (
    "_framelessWindowResizeControllerInstalled"
)
_LOGGER = logging.getLogger(__name__)


def _apply_white_dialog_content_palette(dialog: QDialog) -> None:
    white = QColor("#ffffff")
    dialog_widgets = (
        dialog,
        *(
            widget
            for widget in dialog.findChildren(QWidget)
            if widget.window() is dialog
        ),
    )
    for widget in dialog_widgets:
        palette = widget.palette()
        for color_group in (
            QPalette.ColorGroup.Active,
            QPalette.ColorGroup.Inactive,
            QPalette.ColorGroup.Disabled,
        ):
            palette.setColor(color_group, QPalette.ColorRole.Window, white)
        widget.setPalette(palette)


# @arch mix-browser.frameless-title-bar component | en: Moves a frameless window and can toggle maximization on a title-bar double click. | zh: 移动无边框窗口，并可通过双击标题栏切换最大化。
class FramelessTitleBar(QFrame):
    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        maximize_on_double_click: bool = False,
    ) -> None:
        super().__init__(parent)
        self._maximize_on_double_click = maximize_on_double_click
        self._drag_offset: QPoint | None = None
        self._drag_start_position: QPoint | None = None
        self._drag_started = False
        self._system_move_started = False

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start_position = event.globalPosition().toPoint()
            self._drag_offset = (
                self._drag_start_position
                - self.window().frameGeometry().topLeft()
            )
            self._drag_started = False
            self._system_move_started = False
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (
            self._drag_offset is not None
            and self._drag_start_position is not None
            and event.buttons() & Qt.MouseButton.LeftButton
        ):
            window = self.window()
            global_position = event.globalPosition().toPoint()
            if not self._drag_started:
                if (
                    global_position - self._drag_start_position
                ).manhattanLength() < QApplication.startDragDistance():
                    event.accept()
                    return
                self._drag_started = True
                handle = window.windowHandle()
                if handle is not None and handle.startSystemMove():
                    self._system_move_started = True
                    event.accept()
                    return
            if self._system_move_started:
                event.accept()
                return
            if window.isMaximized():
                horizontal_fraction = min(
                    max(self._drag_offset.x() / max(1, window.width()), 0.0),
                    1.0,
                )
                window.showNormal()
                self._drag_offset = QPoint(
                    int(window.width() * horizontal_fraction),
                    min(self._drag_offset.y(), self.height() // 2),
                )
            window.move(global_position - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_offset = None
        self._drag_start_position = None
        self._drag_started = False
        self._system_move_started = False
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if (
            self._maximize_on_double_click
            and event.button() == Qt.MouseButton.LeftButton
        ):
            window = self.window()
            if window.isMaximized():
                window.showNormal()
            else:
                window.showMaximized()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


# @arch mix-browser.frameless-window-resize-controller component | en: Preserves native edge resizing for a frameless application window with a mouse-drag fallback. | zh: 为无边框应用窗口保留系统边缘缩放，并在系统不支持时提供鼠标拖动回退。
class FramelessWindowResizeController(QObject):
    def __init__(self, window: QWidget) -> None:
        application = QApplication.instance()
        super().__init__(application or window)
        self._window = window
        self._resize_cursor_active = False
        self._manual_resize: tuple[Qt.Edges, QPoint, QRect] | None = None
        self._resize_surface: CachedShadowSurface | None = None
        self._resize_surface_resolved = False
        self._enable_mouse_tracking(window)
        window.destroyed.connect(self._on_window_destroyed)
        if application is not None:
            application.installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:
        window = self._window
        if (
            window is None
            or not is_qobject_valid(window)
            or not is_qobject_valid(watched)
        ):
            return False
        event_type = event.type()
        if event_type == QEvent.Type.ApplicationDeactivate:
            self._finish_manual_resize()
            self._restore_resize_cursor()
            return False
        if not isinstance(watched, QWidget) or watched.window() is not window:
            return False

        if event_type == QEvent.Type.Show and watched is window:
            # Application dialogs install this controller before their content
            # widgets are built, so pick up the final child tree before input.
            self._enable_mouse_tracking(window)
            self._resize_surface_resolved = False
            self._shadow_resize_surface()
        elif event_type in (
            QEvent.Type.WindowDeactivate,
            QEvent.Type.Hide,
        ) and watched is window:
            self._finish_manual_resize()
            self._restore_resize_cursor()
        elif event_type == QEvent.Type.MouseMove:
            global_position = event.globalPosition().toPoint()
            if self._manual_resize is not None:
                self._apply_manual_resize(global_position)
                event.accept()
                return True
            self._update_resize_cursor(
                self._resize_edges_at(global_position)
            )
        elif event_type == QEvent.Type.MouseButtonPress:
            if event.button() == Qt.MouseButton.LeftButton:
                global_position = event.globalPosition().toPoint()
                edges = self._resize_edges_at(global_position)
                if edges:
                    surface = self._shadow_resize_surface()
                    if (
                        surface is None
                        or surface.panel_global_geometry()
                        == self._window_global_geometry()
                    ):
                        handle = self._window.windowHandle()
                        if handle is not None and handle.startSystemResize(
                            edges
                        ):
                            event.accept()
                            return True
                    self._begin_manual_resize(edges, global_position)
                    event.accept()
                    return True
        elif event_type == QEvent.Type.MouseButtonRelease:
            if self._manual_resize is not None:
                self._finish_manual_resize()
                event.accept()
                return True
        elif event_type == QEvent.Type.Leave and self._resize_cursor_active:
            self._update_resize_cursor(self._resize_edges_at(QCursor.pos()))
        return False

    @Slot(QObject)
    def _on_window_destroyed(self, _window: QObject | None = None) -> None:
        application = QApplication.instance()
        if application is not None:
            application.removeEventFilter(self)
        self._window = None
        self._manual_resize = None
        self._resize_surface = None
        self._restore_resize_cursor()
        self.deleteLater()

    def _enable_mouse_tracking(self, widget: QWidget) -> None:
        widget.setMouseTracking(True)
        for child in widget.findChildren(QWidget):
            child.setMouseTracking(True)

    def _shadow_resize_surface(self) -> CachedShadowSurface | None:
        if self._resize_surface_resolved:
            return self._resize_surface
        surface = getattr(self._window, "surface_host_widget", None)
        if not isinstance(surface, CachedShadowSurface):
            surface = next(
                (
                    candidate
                    for candidate in self._window.findChildren(
                        CachedShadowSurface
                    )
                    if candidate.parentWidget() is self._window
                ),
                None,
            )
        self._resize_surface = surface
        self._resize_surface_resolved = True
        return surface

    def _resize_geometry(self) -> QRect:
        surface = self._shadow_resize_surface()
        if surface is not None:
            panel_rect = surface.panel_global_geometry()
            if panel_rect.isValid():
                return panel_rect
        return self._window_global_geometry()

    def _window_global_geometry(self) -> QRect:
        return QRect(
            self._window.mapToGlobal(QPoint(0, 0)),
            self._window.size(),
        )

    def _resize_edges_at(self, global_position: QPoint) -> Qt.Edges:
        if self._window.isMaximized() or self._window.isFullScreen():
            return Qt.Edges()
        rect = self._resize_geometry()
        if not rect.contains(global_position):
            return Qt.Edges()
        x = global_position.x() - rect.left()
        y = global_position.y() - rect.top()
        edges = Qt.Edges()
        if x < _RESIZE_BORDER_WIDTH:
            edges |= Qt.Edge.LeftEdge
        elif x >= rect.width() - _RESIZE_BORDER_WIDTH:
            edges |= Qt.Edge.RightEdge
        if y < _RESIZE_BORDER_WIDTH:
            edges |= Qt.Edge.TopEdge
        elif y >= rect.height() - _RESIZE_BORDER_WIDTH:
            edges |= Qt.Edge.BottomEdge
        return edges

    @staticmethod
    def _resize_cursor_for_edges(edges: Qt.Edges) -> Qt.CursorShape:
        horizontal = bool(edges & (Qt.Edge.LeftEdge | Qt.Edge.RightEdge))
        vertical = bool(edges & (Qt.Edge.TopEdge | Qt.Edge.BottomEdge))
        if horizontal and vertical:
            top_left_or_bottom_right = bool(
                edges & Qt.Edge.TopEdge and edges & Qt.Edge.LeftEdge
            ) or bool(edges & Qt.Edge.BottomEdge and edges & Qt.Edge.RightEdge)
            return (
                Qt.CursorShape.SizeFDiagCursor
                if top_left_or_bottom_right
                else Qt.CursorShape.SizeBDiagCursor
            )
        if horizontal:
            return Qt.CursorShape.SizeHorCursor
        return Qt.CursorShape.SizeVerCursor

    def _update_resize_cursor(self, edges: Qt.Edges) -> None:
        if not edges:
            self._restore_resize_cursor()
            return
        cursor = QCursor(self._resize_cursor_for_edges(edges))
        if self._resize_cursor_active:
            QApplication.changeOverrideCursor(cursor)
        else:
            QApplication.setOverrideCursor(cursor)
            self._resize_cursor_active = True

    def _restore_resize_cursor(self) -> None:
        if self._resize_cursor_active:
            QApplication.restoreOverrideCursor()
            self._resize_cursor_active = False

    def _begin_manual_resize(
        self,
        edges: Qt.Edges,
        global_position: QPoint,
    ) -> None:
        self._manual_resize = (
            edges,
            global_position,
            self._window_global_geometry(),
        )
        self._window.grabMouse()

    def _apply_manual_resize(self, global_position: QPoint) -> None:
        if self._manual_resize is None:
            return
        edges, start_position, start_rect = self._manual_resize
        delta = global_position - start_position
        left, top = start_rect.left(), start_rect.top()
        right = left + start_rect.width()
        bottom = top + start_rect.height()
        minimum_width, minimum_height = (
            self._window.minimumWidth(),
            self._window.minimumHeight(),
        )
        maximum_width, maximum_height = (
            self._window.maximumWidth(),
            self._window.maximumHeight(),
        )
        if edges & Qt.Edge.LeftEdge:
            left = min(
                max(left + delta.x(), right - maximum_width),
                right - minimum_width,
            )
        elif edges & Qt.Edge.RightEdge:
            right = max(
                min(right + delta.x(), left + maximum_width),
                left + minimum_width,
            )
        if edges & Qt.Edge.TopEdge:
            top = min(
                max(top + delta.y(), bottom - maximum_height),
                bottom - minimum_height,
            )
        elif edges & Qt.Edge.BottomEdge:
            bottom = max(
                min(bottom + delta.y(), top + maximum_height),
                top + minimum_height,
            )
        self._window.setGeometry(QRect(left, top, right - left, bottom - top))

    def _finish_manual_resize(self) -> None:
        if self._manual_resize is not None:
            self._manual_resize = None
            self._window.releaseMouse()
            self._restore_resize_cursor()


# @arch mix-browser.frameless-resize-installation utility | en: Installs the shared edge-resize controller once on an application-owned frameless window | zh: 为应用自绘无边框窗口安装一次共用的边缘缩放控制器
def _install_frameless_resize_controller(window: QWidget) -> None:
    if getattr(window, "_uses_connected_tab_height_controller", False):
        return
    if window.property(_RESIZE_CONTROLLER_INSTALLED_PROPERTY):
        return
    window._frameless_resize_controller = FramelessWindowResizeController(
        window
    )
    window.setProperty(_RESIZE_CONTROLLER_INSTALLED_PROPERTY, True)


# @arch mix-browser.dialog-overlay-scope utility | en: Resolves the visible owner window whose dim layer surrounds a dialog session | zh: 查找对话框会话所使用的可见宿主窗口
def _resolve_dialog_overlay_owner(dialog: QDialog) -> QWidget | None:
    parent = dialog.parentWidget()
    owner = parent.window() if parent is not None else None
    if owner is dialog or owner is None or not owner.isVisible():
        application = QApplication.instance()
        if application is None:
            return None
        active_window = application.activeWindow()
        if active_window is not dialog and not isinstance(
            active_window,
            WindowDimOverlay,
        ):
            owner = active_window
        else:
            owner = next(
                (
                    window
                    for window in application.topLevelWidgets()
                    if window is not dialog
                    and window.isVisible()
                    and not isinstance(window, WindowDimOverlay)
                ),
                None,
            )
    if owner is None or owner is dialog or not owner.isVisible():
        return None
    return owner


# @arch mix-browser.application-dialog-overlay component | en: Acquires and releases a shared owner dim layer for each modal dialog session | zh: 为每个模态对话框会话获取并释放共享的宿主遮罩层
class _ApplicationDialogOverlayMixin:
    def exec(self) -> int:
        owner = _resolve_dialog_overlay_owner(self)
        if owner is None:
            return super().exec()
        overlay_lease = acquire_window_dim_overlay(
            owner,
            initial_opacity=(
                0.0 if dialog_transitions_enabled() else 1.0
            ),
        )
        self._exec_overlay_lease = overlay_lease
        self.setProperty(WINDOW_DIM_OVERLAY_OWNER_KEY_PROPERTY, id(owner))
        _LOGGER.info(
            "Modal dialog entered: dialog_type=%s owner_type=%s overlay_acquired=true",
            type(self).__name__,
            type(owner).__name__,
        )
        try:
            return super().exec()
        finally:
            try:
                self._clear_overlay_owner_property()
            finally:
                self._exec_overlay_lease = None
                overlay_lease.release()
            _LOGGER.info(
                "Modal dialog exited: dialog_type=%s owner_type=%s",
                type(self).__name__,
                type(owner).__name__,
            )

    def open(self, *args, **kwargs) -> None:
        if not getattr(self, "_open_overlay_signal_connected", False):
            self.finished.connect(self._release_open_overlay)
            self.destroyed.connect(self._release_open_overlay)
            self._open_overlay_signal_connected = True
        if getattr(self, "_open_overlay", None) is None:
            owner = _resolve_dialog_overlay_owner(self)
            if owner is not None:
                self._open_overlay = acquire_window_dim_overlay(
                    owner,
                    initial_opacity=(
                        0.0 if dialog_transitions_enabled() else 1.0
                    ),
                )
                self.setProperty(
                    WINDOW_DIM_OVERLAY_OWNER_KEY_PROPERTY,
                    id(owner),
                )
        try:
            super().open(*args, **kwargs)
        except Exception:
            self._release_open_overlay()
            raise

    def _active_dialog_overlay_lease(self) -> WindowDimOverlayLease | None:
        lease = getattr(self, "_exec_overlay_lease", None)
        if lease is not None:
            return lease
        return getattr(self, "_open_overlay", None)

    def _exclusive_dialog_dim_overlay(self) -> WindowDimOverlay | None:
        lease = self._active_dialog_overlay_lease()
        if lease is None:
            return None
        try:
            return lease.exclusive_overlay()
        except RuntimeError:
            return None

    def _request_dialog_dim_overlay_fade_out(
        self,
    ) -> WindowDimOverlay | None:
        lease = self._active_dialog_overlay_lease()
        if lease is None:
            return None
        try:
            return lease.request_fade_out()
        except RuntimeError:
            return None

    def _release_open_overlay(self, *_args) -> None:
        overlay = getattr(self, "_open_overlay", None)
        self._open_overlay = None
        if overlay is None:
            return
        try:
            self._clear_overlay_owner_property()
        except RuntimeError:
            pass
        finally:
            try:
                overlay.release()
            except RuntimeError:
                pass

    def _clear_overlay_owner_property(self) -> None:
        try:
            self.setProperty(WINDOW_DIM_OVERLAY_OWNER_KEY_PROPERTY, None)
        except RuntimeError:
            pass


# @arch mix-browser.application-dialog component | en: Prepares application dialogs for frameless translucent rendering, fades them in and out, and scopes modal dim layers to the dialog session | zh: 为应用弹窗启用无边框半透明外观、淡入淡出过渡，并将暗色遮罩限定在对话框会话期间
class ApplicationDialog(
    _ApplicationDialogOverlayMixin,
    DialogTransitionMixin,
    QDialog,
):
    def __init__(
        self,
        parent: QWidget | None = None,
        flags: Qt.WindowType = Qt.WindowType.Dialog,
    ) -> None:
        super().__init__(
            parent,
            flags | Qt.WindowType.FramelessWindowHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        _install_frameless_resize_controller(self)
        self.setProperty(APPLICATION_DIALOG_CHROME_PREPARED_PROPERTY, True)
        self._surface_host_widget: QWidget | None = None
        self._exec_overlay_lease: WindowDimOverlayLease | None = None
        self._open_overlay: WindowDimOverlayLease | None = None

    @property
    def surface_host_widget(self) -> QWidget | None:
        return self._surface_host_widget

    @surface_host_widget.setter
    def surface_host_widget(self, widget: QWidget) -> None:
        self._surface_host_widget = widget


# @arch mix-browser.application-color-dialog component | en: Creates a non-native color dialog with application window flags before its native window is created. | zh: 在创建原生窗口前为非原生颜色对话框设置应用窗口标志。
class ApplicationColorDialog(
    _ApplicationDialogOverlayMixin,
    DialogTransitionMixin,
    QColorDialog,
):
    def __init__(
        self,
        initial: QColor,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(initial, parent)
        self.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog, True)
        self.setWindowFlags(
            self.windowFlags()
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        _install_frameless_resize_controller(self)
        self.setProperty(APPLICATION_DIALOG_CHROME_PREPARED_PROPERTY, True)
        self._exec_overlay_lease: WindowDimOverlayLease | None = None
        self._open_overlay: WindowDimOverlayLease | None = None
        self._replace_standard_buttons()

    def _replace_standard_buttons(self) -> None:
        for button_box in self.findChildren(QDialogButtonBox):
            for source_button in tuple(button_box.buttons()):
                role = button_box.buttonRole(source_button)
                button = QPushButton(source_button.text(), button_box)
                configure_dialog_button(button, role)
                button.setIcon(source_button.icon())
                button.setAutoDefault(source_button.autoDefault())
                button.setDefault(source_button.isDefault())
                button.setShortcut(source_button.shortcut())
                button.setToolTip(source_button.toolTip())
                button.setStatusTip(source_button.statusTip())
                button.setWhatsThis(source_button.whatsThis())
                button.setAccessibleName(source_button.accessibleName())
                button.setAccessibleDescription(
                    source_button.accessibleDescription()
                )
                button.setCheckable(source_button.isCheckable())
                if source_button.isCheckable():
                    button.setChecked(source_button.isChecked())
                button.setEnabled(source_button.isEnabled())
                button.setMinimumSize(source_button.minimumSize())
                button.setMaximumSize(source_button.maximumSize())
                button.setSizePolicy(source_button.sizePolicy())
                button.setMinimumWidth(84)
                button.setFixedHeight(30)
                if role in (
                    QDialogButtonBox.ButtonRole.AcceptRole,
                    QDialogButtonBox.ButtonRole.YesRole,
                ):
                    button.clicked.connect(self.accept)
                elif role in (
                    QDialogButtonBox.ButtonRole.RejectRole,
                    QDialogButtonBox.ButtonRole.NoRole,
                ):
                    button.clicked.connect(self.reject)
                button_box.removeButton(source_button)
                button_box.addButton(button, role)
                source_button.deleteLater()


# @arch mix-browser.application-message-box component | en: Prepares message boxes for shared translucent dialog chrome before they are shown. | zh: 在消息框显示前准备统一的半透明自绘弹窗外观。
class ApplicationMessageBox(ApplicationDialog):
    Icon = _QtMessageBox.Icon
    StandardButton = _QtMessageBox.StandardButton
    ButtonRole = _QtMessageBox.ButtonRole

    _BUTTON_ROLE_MAP = {
        _QtMessageBox.ButtonRole.InvalidRole:
            QDialogButtonBox.ButtonRole.InvalidRole,
        _QtMessageBox.ButtonRole.AcceptRole:
            QDialogButtonBox.ButtonRole.AcceptRole,
        _QtMessageBox.ButtonRole.RejectRole:
            QDialogButtonBox.ButtonRole.RejectRole,
        _QtMessageBox.ButtonRole.DestructiveRole:
            QDialogButtonBox.ButtonRole.DestructiveRole,
        _QtMessageBox.ButtonRole.ActionRole:
            QDialogButtonBox.ButtonRole.ActionRole,
        _QtMessageBox.ButtonRole.HelpRole:
            QDialogButtonBox.ButtonRole.HelpRole,
        _QtMessageBox.ButtonRole.YesRole:
            QDialogButtonBox.ButtonRole.YesRole,
        _QtMessageBox.ButtonRole.NoRole:
            QDialogButtonBox.ButtonRole.NoRole,
        _QtMessageBox.ButtonRole.ResetRole:
            QDialogButtonBox.ButtonRole.ResetRole,
        _QtMessageBox.ButtonRole.ApplyRole:
            QDialogButtonBox.ButtonRole.ApplyRole,
    }
    _ICON_MAP = {
        _QtMessageBox.Icon.Question:
            QStyle.StandardPixmap.SP_MessageBoxQuestion,
        _QtMessageBox.Icon.Information:
            QStyle.StandardPixmap.SP_MessageBoxInformation,
        _QtMessageBox.Icon.Warning:
            QStyle.StandardPixmap.SP_MessageBoxWarning,
        _QtMessageBox.Icon.Critical:
            QStyle.StandardPixmap.SP_MessageBoxCritical,
    }

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumWidth(410)
        self.setMaximumWidth(600)
        self.setMinimumHeight(150)
        self._clicked_button: QAbstractButton | None = None

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)

        body = QWidget(self)
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(20, 18, 20, 14)
        body_layout.setSpacing(16)
        self._icon_label = QLabel(body)
        self._icon_label.setAlignment(
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter
        )
        self._icon_label.setFixedSize(44, 48)
        body_layout.addWidget(self._icon_label)

        text_panel = QWidget(body)
        text_layout = QVBoxLayout(text_panel)
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(7)
        self._text_label = QLabel(text_panel)
        self._text_label.setWordWrap(True)
        self._text_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self._text_label.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred,
        )
        text_layout.addWidget(self._text_label)
        self._informative_label = QLabel(text_panel)
        self._informative_label.setWordWrap(True)
        self._informative_label.setVisible(False)
        text_layout.addWidget(self._informative_label)
        body_layout.addWidget(text_panel, 1)
        self._layout.addWidget(body, 1)

        self._content_layout = QVBoxLayout()
        self._content_layout.setContentsMargins(20, 0, 20, 10)
        self._content_layout.setSpacing(8)
        self._layout.addLayout(self._content_layout)

        self._buttons = ApplicationDialogButtonBox(self)
        self._buttons.accepted.connect(self.accept)
        self._buttons.rejected.connect(self.reject)
        self._buttons.clicked.connect(self._set_clicked_button)
        self._layout.addWidget(self._buttons)

        self.setIcon(_QtMessageBox.Icon.NoIcon)

    def setIcon(self, icon: _QtMessageBox.Icon) -> None:
        standard_icon = self._ICON_MAP.get(icon)
        if standard_icon is None:
            self._icon_label.clear()
            self._icon_label.setVisible(False)
            return
        pixmap = self.style().standardIcon(standard_icon).pixmap(40, 40)
        self._icon_label.setPixmap(pixmap)
        self._icon_label.setVisible(True)

    def setText(self, text: str) -> None:
        self._text_label.setText(text)
        self._text_label.setVisible(bool(text))
        self.adjustSize()

    def setInformativeText(self, text: str) -> None:
        self._informative_label.setText(text)
        self._informative_label.setVisible(bool(text))
        self.adjustSize()

    def setCheckBox(self, checkbox: QCheckBox) -> None:
        checkbox.setObjectName("messageDialogMultiSelectOption")
        self._content_layout.addWidget(checkbox)

    def setStandardButtons(
        self,
        buttons: _QtMessageBox.StandardButton,
    ) -> None:
        mapped_buttons = QDialogButtonBox.StandardButton(buttons.value)
        self._buttons.setStandardButtons(mapped_buttons)

    def addButton(
        self,
        button: str | QAbstractButton | _QtMessageBox.StandardButton,
        role: _QtMessageBox.ButtonRole | None = None,
    ) -> QPushButton | None:
        if isinstance(button, str):
            if role is None:
                raise TypeError("A button role is required for text buttons")
            mapped_role = self._BUTTON_ROLE_MAP[role]
            created_button = self._buttons.addButton(button, mapped_role)
        elif isinstance(button, _QtMessageBox.StandardButton):
            mapped_button = QDialogButtonBox.StandardButton(button.value)
            created_button = self._buttons.addButton(mapped_button)
        else:
            if role is None:
                raise TypeError("A button role is required for custom buttons")
            mapped_role = self._BUTTON_ROLE_MAP[role]
            self._buttons.addButton(button, mapped_role)
            created_button = button
        return created_button

    def setDefaultButton(
        self,
        button: _QtMessageBox.StandardButton | QPushButton,
    ) -> None:
        if isinstance(button, _QtMessageBox.StandardButton):
            mapped_button = QDialogButtonBox.StandardButton(button.value)
            button = self._buttons.button(mapped_button)
        if button is not None:
            button.setDefault(True)
            button.setAutoDefault(True)

    def clickedButton(self) -> QAbstractButton | None:
        return self._clicked_button

    def standardButton(
        self,
        button: QAbstractButton,
    ) -> _QtMessageBox.StandardButton:
        standard_button = self._buttons.standardButton(button)
        return _QtMessageBox.StandardButton(standard_button.value)

    def _set_clicked_button(self, button: QAbstractButton) -> None:
        self._clicked_button = button

    @classmethod
    def warning(
        cls,
        parent: QWidget | None,
        title: str,
        text: str,
        /,
        buttons: _QtMessageBox.StandardButton = _QtMessageBox.StandardButton.Ok,
        defaultButton: _QtMessageBox.StandardButton = _QtMessageBox.StandardButton.NoButton,
    ) -> _QtMessageBox.StandardButton:
        return cls._show_message(
            parent,
            title,
            text,
            _QtMessageBox.Icon.Warning,
            buttons,
            defaultButton,
        )

    @classmethod
    def information(
        cls,
        parent: QWidget | None,
        title: str,
        text: str,
        /,
        buttons: _QtMessageBox.StandardButton = _QtMessageBox.StandardButton.Ok,
        defaultButton: _QtMessageBox.StandardButton = _QtMessageBox.StandardButton.NoButton,
    ) -> _QtMessageBox.StandardButton:
        return cls._show_message(
            parent,
            title,
            text,
            _QtMessageBox.Icon.Information,
            buttons,
            defaultButton,
        )

    @classmethod
    def question(
        cls,
        parent: QWidget | None,
        title: str,
        text: str,
        /,
        buttons: _QtMessageBox.StandardButton = (
            _QtMessageBox.StandardButton.Yes | _QtMessageBox.StandardButton.No
        ),
        defaultButton: _QtMessageBox.StandardButton = _QtMessageBox.StandardButton.NoButton,
    ) -> _QtMessageBox.StandardButton:
        return cls._show_message(
            parent,
            title,
            text,
            _QtMessageBox.Icon.Question,
            buttons,
            defaultButton,
        )

    @classmethod
    def critical(
        cls,
        parent: QWidget | None,
        title: str,
        text: str,
        /,
        buttons: _QtMessageBox.StandardButton = _QtMessageBox.StandardButton.Ok,
        defaultButton: _QtMessageBox.StandardButton = _QtMessageBox.StandardButton.NoButton,
    ) -> _QtMessageBox.StandardButton:
        return cls._show_message(
            parent,
            title,
            text,
            _QtMessageBox.Icon.Critical,
            buttons,
            defaultButton,
        )

    @classmethod
    def _show_message(
        cls,
        parent: QWidget | None,
        title: str,
        text: str,
        icon: _QtMessageBox.Icon,
        buttons: _QtMessageBox.StandardButton,
        default_button: _QtMessageBox.StandardButton,
    ) -> _QtMessageBox.StandardButton:
        dialog = cls(parent)
        dialog.setWindowTitle(title)
        dialog.setText(text)
        dialog.setIcon(icon)
        dialog.setStandardButtons(buttons)
        if default_button == _QtMessageBox.StandardButton.NoButton:
            default_button = cls._default_standard_button(buttons)
        if default_button != _QtMessageBox.StandardButton.NoButton:
            dialog.setDefaultButton(default_button)
        dialog.exec()
        clicked_button = dialog.clickedButton()
        if clicked_button is None:
            return _QtMessageBox.StandardButton.NoButton
        return dialog.standardButton(clicked_button)

    @staticmethod
    def _default_standard_button(
        buttons: _QtMessageBox.StandardButton,
    ) -> _QtMessageBox.StandardButton:
        for button in (
            _QtMessageBox.StandardButton.Yes,
            _QtMessageBox.StandardButton.Ok,
            _QtMessageBox.StandardButton.Save,
            _QtMessageBox.StandardButton.Open,
            _QtMessageBox.StandardButton.Close,
            _QtMessageBox.StandardButton.Retry,
            _QtMessageBox.StandardButton.Discard,
            _QtMessageBox.StandardButton.Apply,
        ):
            if buttons.value & button.value:
                return button
        return _QtMessageBox.StandardButton.NoButton


# @arch mix-browser.application-dialog-chrome controller | en: Gives application-owned dialogs a shared frameless title bar while preserving their content layouts. | zh: 为应用自有弹窗统一添加无边框标题栏，同时保留原有内容布局。
class ApplicationDialogChromeController(QObject):
    def __init__(self, application: QApplication) -> None:
        super().__init__(application)

    def eventFilter(self, watched, event) -> bool:
        if not isinstance(watched, QDialog):
            return False
        event_type = event.type()
        if event_type == QEvent.Type.Polish:
            self.ensure_dialog_chrome(watched)
        elif event_type == QEvent.Type.Resize:
            self._sync_dialog_chrome_geometry(watched)
        elif event_type == QEvent.Type.Show:
            # Dialogs whose layout uses a fixed size constraint (for example
            # QColorDialog) settle their final geometry after the chrome is
            # installed and never resize afterwards, so the chrome geometry is
            # re-synced on show as well.
            self._sync_dialog_chrome_geometry(watched)
            QTimer.singleShot(
                0,
                lambda dialog=watched: self._sync_dialog_chrome_geometry(dialog),
            )
        elif event_type == QEvent.Type.WindowTitleChange:
            self._update_title(watched)
        return False

    @staticmethod
    def _sync_dialog_chrome_geometry(dialog: QDialog) -> None:
        try:
            shadow_host = dialog.findChild(
                CachedShadowSurface,
                "applicationDialogShadowHost",
            )
            if shadow_host is not None:
                shadow_host.setGeometry(dialog.rect())
            title_bar = dialog.findChild(QFrame, "messageDialogTitleBar")
            if title_bar is not None:
                title_bar.setGeometry(
                    13,
                    13,
                    max(0, dialog.width() - 26),
                    36,
                )
        except RuntimeError:
            return

    def ensure_dialog_chrome(self, dialog: QDialog) -> None:
        if self._should_install(dialog):
            self._install(dialog)

    @staticmethod
    def _should_install(dialog: QDialog) -> bool:
        if (
            dialog.property(APPLICATION_DIALOG_CHROME_INSTALLED_PROPERTY)
            or dialog.property(APPLICATION_DIALOG_CHROME_PROPERTY)
        ):
            return False
        if isinstance(dialog, QFileDialog):
            return False
        if dialog.windowType() in (Qt.WindowType.Tool, Qt.WindowType.Popup):
            return False
        if dialog.layout() is None:
            return False
        return True

    def _install(self, dialog: QDialog) -> bool:
        layout = dialog.layout()
        if layout is None:
            return False

        _apply_white_dialog_content_palette(dialog)
        dialog.setProperty(APPLICATION_DIALOG_CHROME_INSTALLED_PROPERTY, True)
        dialog.setProperty(APPLICATION_DIALOG_CHROME_PROPERTY, True)
        dialog.setProperty("windowOverlayCornerRadius", 9)
        if not dialog.property(APPLICATION_DIALOG_CHROME_PREPARED_PROPERTY):
            window_flags = dialog.windowFlags()
            window_flags |= Qt.WindowType.FramelessWindowHint
            window_flags &= ~Qt.WindowType.WindowTitleHint
            dialog.setWindowFlags(window_flags)
            dialog.setAttribute(
                Qt.WidgetAttribute.WA_TranslucentBackground,
                True,
            )
        _install_frameless_resize_controller(dialog)

        left, top, right, bottom = layout.getContentsMargins()
        layout.setContentsMargins(
            left + 22,
            max(top, 60),
            right + 22,
            max(bottom, 24),
        )

        shadow_host = CachedShadowSurface(
            dialog,
            content_margins=(12, 12, 12, 12),
            panel_inset=12,
            panel_radius=9,
            blur_radius=20,
            color=QColor(0, 0, 0, 45),
            offset=(0, 4),
            resize_delay_ms=70,
        )
        shadow_host.setObjectName("applicationDialogShadowHost")
        shadow_host.setGeometry(dialog.rect())
        shadow_host.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        surface = QFrame()
        surface.setObjectName("messageDialogSurface")
        shadow_host.set_content_widget(surface)
        shadow_host.lower()
        if isinstance(dialog, ApplicationDialog):
            dialog.surface_host_widget = shadow_host

        title_bar = FramelessTitleBar(dialog)
        title_bar.setObjectName("messageDialogTitleBar")
        title_bar.setFixedHeight(36)
        title_bar.setGeometry(13, 13, max(0, dialog.width() - 26), 36)
        title_layout = QHBoxLayout(title_bar)
        title_layout.setContentsMargins(12, 0, 7, 0)
        title_layout.setSpacing(8)

        title_label = QLabel(title_bar)
        title_label.setObjectName("messageDialogTitle")
        title_label.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        title_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        title_layout.addWidget(title_label, 1)

        close_button = ContrastCloseButton(title_bar)
        close_button.setObjectName("messageDialogCloseButton")
        close_button.setFixedSize(24, 24)
        close_text = QApplication.translate("MixBrowserWindow", "Close")
        close_button.setToolTip(close_text)
        close_button.setAccessibleName(
            QApplication.translate("MixBrowserWindow", "Close dialog")
        )
        close_button.clicked.connect(dialog.reject)
        title_layout.addWidget(close_button)

        self._update_title(dialog)
        dialog.style().unpolish(dialog)
        dialog.style().polish(dialog)
        self._sync_dialog_chrome_geometry(dialog)
        QTimer.singleShot(
            0,
            lambda target=dialog: self._sync_dialog_chrome_geometry(target),
        )
        return True

    @staticmethod
    def _update_title(dialog: QDialog) -> None:
        label = dialog.findChild(QLabel, "messageDialogTitle")
        if label is None:
            return
        title = dialog.windowTitle()
        application_name = QApplication.applicationDisplayName()
        if application_name and not title.endswith(application_name):
            title = f"{title} - {application_name}" if title else application_name
        label.setText(title)
        label.setToolTip(title)
        label.setAccessibleName(title)


def install_application_dialog_chrome(application: QApplication) -> None:
    """Install application-wide frameless chrome on application-owned dialogs."""
    if application.property(_DIALOG_CHROME_FILTER_PROPERTY):
        return
    controller = ApplicationDialogChromeController(application)
    application.installEventFilter(controller)
    application.setProperty(_DIALOG_CHROME_FILTER_PROPERTY, True)
