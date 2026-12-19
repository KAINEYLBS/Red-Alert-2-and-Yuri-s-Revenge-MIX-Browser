from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QEvent,
    QMargins,
    QObject,
    QPoint,
    QPropertyAnimation,
    QRectF,
    QTimer,
    Qt,
)
from PySide6.QtGui import QColor, QPainter, QPainterPath
from PySide6.QtWidgets import QApplication, QWidget

_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOACTIVATE = 0x0010
_SWP_NOOWNERZORDER = 0x0200
_GW_HWNDPREV = 3
_HWND_TOP = 0
_BLOCKED_INPUT_EVENT_TYPES = frozenset(
    {
        QEvent.Type.KeyPress,
        QEvent.Type.KeyRelease,
        QEvent.Type.Shortcut,
        QEvent.Type.ShortcutOverride,
        QEvent.Type.ContextMenu,
        QEvent.Type.DragEnter,
        QEvent.Type.DragMove,
        QEvent.Type.Drop,
        QEvent.Type.MouseButtonDblClick,
        QEvent.Type.MouseButtonPress,
        QEvent.Type.MouseButtonRelease,
        QEvent.Type.MouseMove,
        QEvent.Type.Wheel,
    }
)
WINDOW_DIM_OVERLAY_OWNER_KEY_PROPERTY = "_windowDimOverlayOwnerKey"


def _window_above(window: int) -> int:
    """Return the native window directly above `window`, or 0 when it is topmost."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    get_window = user32.GetWindow
    get_window.argtypes = [wintypes.HWND, wintypes.UINT]
    get_window.restype = wintypes.HWND
    return int(get_window(wintypes.HWND(window), _GW_HWNDPREV) or 0)


def place_overlay_above_owner(overlay: QWidget, owner: QWidget) -> None:
    """Place an owned overlay directly above its owner, below owned dialogs."""
    if overlay is owner:
        return
    try:
        owner_handle = int(owner.winId())
        overlay_handle = int(overlay.winId())
    except RuntimeError:
        return
    _place_window_above(overlay_handle, owner_handle)


def _place_window_above(window: int, owner: int) -> None:
    """Insert one native window directly above `owner` without activating it.

    `SetWindowPos` inserts the moved window *below* the window named by
    `hWndInsertAfter`, so the layer is inserted after whichever window currently
    sits directly above the owner. That keeps the layer above its owner while any
    dialog or prompt window stays on top of the layer.
    """
    if sys.platform != "win32":
        return
    try:
        anchor = _window_above(owner)
        if anchor == window:
            return
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        set_window_pos = user32.SetWindowPos
        set_window_pos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        set_window_pos.restype = wintypes.BOOL
        set_window_pos(
            wintypes.HWND(window),
            wintypes.HWND(anchor or _HWND_TOP),
            0,
            0,
            0,
            0,
            _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE | _SWP_NOOWNERZORDER,
        )
    except (AttributeError, OSError):
        return


# @arch mix-browser.window-dim-overlay component | en: Dims an owning window from a separate owned layer and can disable the owner while it is active. | zh: 从独立的所属图层调暗窗口，并可在启用时禁用宿主交互。
class WindowDimOverlay(QWidget):
    """Cover an owning window region for a prompt or task lifetime."""

    _DIM_COLOR = QColor(0, 0, 0, 104)
    # A separate owned window keeps the dim layer out of the owner's widget tree.
    # A child widget that covers the owner makes Qt paint the owner's other
    # children through a different path, which shifts them by one device pixel
    # at fractional display scaling.
    _WINDOW_FLAGS = (
        Qt.WindowType.Tool
        | Qt.WindowType.FramelessWindowHint
        | Qt.WindowType.NoDropShadowWindowHint
        | Qt.WindowType.WindowDoesNotAcceptFocus
    )

    def __init__(
        self,
        owner: QWidget,
        *,
        disable_owner: bool = True,
        geometry_insets: QMargins = QMargins(),
        dim_color: QColor | None = None,
    ) -> None:
        super().__init__(owner, self._WINDOW_FLAGS)
        self._owner: QWidget | None = owner
        self._disable_owner = disable_owner
        self._geometry_insets = QMargins(geometry_insets)
        self._dim_color = QColor(
            self._DIM_COLOR if dim_color is None else dim_color
        )
        self._dim_opacity = 1.0
        self._dim_opacity_animation: QPropertyAnimation | None = None
        if self._geometry_insets.isNull():
            # Dialogs that paint a rounded surface inside a shadow margin are
            # dimmed only over that surface. Dimming the whole owner rect would
            # darken the transparent shadow margin, and grabbing the owner for a
            # snapshot breaks the chrome of a dialog that is about to be shown on
            # top of it.
            candidate = getattr(owner, "surface_host_widget", None)
            if isinstance(candidate, QWidget) and candidate.window() is owner:
                surface = candidate.findChild(QWidget, "messageDialogSurface")
                if surface is not None:
                    surface_rect = surface.geometry()
                    if (
                        not surface_rect.isEmpty()
                        and owner.rect().contains(surface_rect)
                    ):
                        self._geometry_insets = QMargins(
                            surface_rect.left(),
                            surface_rect.top(),
                            max(0, owner.width() - surface_rect.right() - 1),
                            max(0, owner.height() - surface_rect.bottom() - 1),
                        )
        self._owner_was_enabled: bool | None = None
        self._active = False
        self.setObjectName("windowDimOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation, True)
        self.setAutoFillBackground(False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        owner.installEventFilter(self)
        self._sync_geometry()

    def activate(self) -> None:
        owner = self._owner
        if owner is None:
            return
        self._active = True
        if self._disable_owner:
            self._owner_was_enabled = owner.isEnabled()
            owner.setEnabled(False)
        self._sync_geometry()
        self.show()
        self._place_above_owner()
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        self.repaint()

    def deactivate(self) -> None:
        self._active = False
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        self.hide()
        owner = self._owner
        was_enabled = self._owner_was_enabled
        self._owner_was_enabled = None
        if owner is not None and was_enabled is not None:
            owner.setEnabled(was_enabled)

    def dim_opacity(self) -> float:
        return self._dim_opacity

    def set_dim_opacity(self, value: float) -> None:
        clamped = max(0.0, min(1.0, float(value)))
        if clamped == self._dim_opacity:
            return
        self._dim_opacity = clamped
        self.update()

    dimOpacity = Property(float, dim_opacity, set_dim_opacity)

    def animate_dim_opacity(
        self,
        end_value: float,
        *,
        duration_ms: int,
        easing_curve: QEasingCurve.Type,
    ) -> None:
        animation = self._dim_opacity_animation
        if animation is None:
            animation = QPropertyAnimation(self, b"dimOpacity", self)
            self._dim_opacity_animation = animation
        animation.stop()
        animation.setDuration(max(0, int(duration_ms)))
        animation.setEasingCurve(easing_curve)
        animation.setStartValue(self._dim_opacity)
        animation.setEndValue(max(0.0, min(1.0, float(end_value))))
        animation.start()

    def stop_dim_opacity_animation(self) -> None:
        animation = self._dim_opacity_animation
        if animation is not None:
            animation.stop()

    def _current_dim_color(self) -> QColor:
        color = QColor(self._dim_color)
        color.setAlphaF(color.alphaF() * self._dim_opacity)
        return color

    def eventFilter(self, watched, event) -> bool:
        if (
            self._active
            and event.type() in _BLOCKED_INPUT_EVENT_TYPES
            and self._event_targets_owner(watched)
        ):
            return True
        if watched is self._owner:
            event_type = event.type()
            if event_type in (
                QEvent.Type.Move,
                QEvent.Type.Resize,
                QEvent.Type.WindowStateChange,
            ):
                self._sync_visibility()
                self._sync_geometry()
                QTimer.singleShot(0, self._sync_geometry)
            elif event_type == QEvent.Type.Show:
                self._sync_visibility()
                if self.isVisible():
                    self._sync_geometry()
                    self._place_above_owner()
                    QTimer.singleShot(0, self._place_above_owner)
            elif event_type == QEvent.Type.WindowActivate and self.isVisible():
                self._sync_geometry()
                self._place_above_owner()
                QTimer.singleShot(0, self._place_above_owner)
            elif event_type == QEvent.Type.Hide and self.isVisible():
                self.hide()
        return False

    def _event_targets_owner(self, watched) -> bool:
        owner = self._owner
        if owner is None:
            return False
        if watched is owner or watched is self:
            return True
        if isinstance(watched, QWidget):
            try:
                return owner.isAncestorOf(watched)
            except RuntimeError:
                return False
        app = QApplication.instance()
        return app is not None and app.activeWindow() is owner

    def _sync_visibility(self) -> None:
        owner = self._owner
        if owner is None or not self._active:
            return
        wanted = owner.isVisible() and not owner.isMinimized()
        if wanted and not self.isVisible():
            self.show()
            self._sync_geometry()
            self._place_above_owner()
        elif not wanted and self.isVisible():
            self.hide()

    def _place_above_owner(self) -> None:
        """Keep the dim layer above its owner but below every owned dialog."""
        owner = self._owner
        if owner is None:
            return
        place_overlay_above_owner(self, owner)

    def paintEvent(self, _event) -> None:
        owner = self._owner
        if owner is None:
            return

        if not self._geometry_insets.isNull():
            self._paint_rounded_overlay(owner)
            return

        if not owner.mask().isEmpty():
            painter = QPainter(self)
            painter.fillRect(self.rect(), self._current_dim_color())
            painter.end()
            return
        self._paint_rounded_overlay(owner)

    def _paint_rounded_overlay(self, owner: QWidget) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bounds = QRectF(self.rect())
        radius = self._corner_radius(owner)
        if radius <= 0:
            painter.fillRect(bounds, self._current_dim_color())
        else:
            path = QPainterPath()
            path.addRoundedRect(bounds, radius, radius)
            painter.fillPath(path, self._current_dim_color())
        painter.end()

    def _sync_geometry(self) -> None:
        owner = self._owner
        if owner is None:
            return
        try:
            origin = owner.mapToGlobal(QPoint(0, 0))
        except RuntimeError:
            return
        geometry = owner.rect().translated(origin)
        self.setGeometry(geometry.marginsRemoved(self._geometry_insets))
        mask = owner.mask()
        if not self._geometry_insets.isNull() or mask.isEmpty():
            self.clearMask()
        else:
            self.setMask(mask)
        self.update()

    @staticmethod
    def _corner_radius(owner: QWidget) -> float:
        window = owner.window()
        if owner is window and (window.isMaximized() or window.isFullScreen()):
            return 0.0
        radius = owner.property("windowOverlayCornerRadius")
        try:
            return max(0.0, float(radius))
        except (TypeError, ValueError):
            return 0.0


# @arch mix-browser.window-dim-overlay-registry service | en: Shares one dim layer per owner across progress tasks and modal dialogs. | zh: 在进度任务与模态对话框之间按所属窗口共享遮罩层。
class WindowDimOverlayRegistry(QObject):
    def __init__(self, application: QApplication) -> None:
        super().__init__(application)
        self._owners: dict[
            int,
            tuple[
                QWidget,
                WindowDimOverlay,
                set[object],
                set[object],
                set[object],
            ],
        ] = {}

    def acquire(
        self,
        owner: QWidget,
        *,
        initial_opacity: float = 1.0,
        dim: bool = True,
    ) -> WindowDimOverlayLease:
        """Acquire an owner input shield, optionally without dimming it."""
        owner_key = id(owner)
        entry = self._owners.get(owner_key)
        if entry is None or entry[0] is not owner:
            overlay = WindowDimOverlay(owner, disable_owner=False)
            overlay.set_dim_opacity(initial_opacity if dim else 0.0)
            leases: set[object] = set()
            closing: set[object] = set()
            dimming_leases: set[object] = set()
            entry = (owner, overlay, leases, closing, dimming_leases)
            self._owners[owner_key] = entry
            overlay.destroyed.connect(
                lambda _object=None, key=owner_key, overlay_id=id(overlay): self._forget_owner(
                    key,
                    overlay_id,
                )
            )
            overlay.activate()
        else:
            overlay = entry[1]
            if dim:
                overlay.stop_dim_opacity_animation()
                overlay.set_dim_opacity(1.0)
        token = object()
        entry[2].add(token)
        if dim:
            entry[4].add(token)
        return WindowDimOverlayLease(self, owner_key, token)

    def exclusive_overlay(
        self,
        owner_key: int,
        token: object,
    ) -> WindowDimOverlay | None:
        entry = self._owners.get(owner_key)
        if entry is None or token not in entry[2] or len(entry[2]) != 1:
            return None
        return entry[1]

    def request_fade_out(
        self,
        owner_key: int,
        token: object,
    ) -> WindowDimOverlay | None:
        entry = self._owners.get(owner_key)
        if entry is None or token not in entry[2] or token not in entry[4]:
            return None
        closing = entry[3]
        already_closing = token in closing
        closing.add(token)
        if not already_closing and entry[2] <= closing:
            return entry[1]
        return None

    def keep_visible(self, owner_key: int, token: object) -> None:
        entry = self._owners.get(owner_key)
        if (
            entry is None
            or token not in entry[2]
            or token not in entry[3]
            or token not in entry[4]
        ):
            return
        entry[3].discard(token)
        overlay = entry[1]
        overlay.stop_dim_opacity_animation()
        overlay.set_dim_opacity(1.0)

    def release(self, owner_key: int, token: object) -> None:
        entry = self._owners.get(owner_key)
        if entry is None:
            return
        entry[2].discard(token)
        entry[3].discard(token)
        was_dimming = token in entry[4]
        entry[4].discard(token)
        if entry[2]:
            if was_dimming and not entry[4]:
                overlay = entry[1]
                overlay.stop_dim_opacity_animation()
                overlay.set_dim_opacity(0.0)
            return
        self._owners.pop(owner_key, None)
        try:
            entry[1].deactivate()
            entry[1].deleteLater()
        except RuntimeError:
            pass

    def _forget_owner(self, owner_key: int, overlay_id: int) -> None:
        entry = self._owners.get(owner_key)
        if entry is not None and id(entry[1]) == overlay_id:
            self._owners.pop(owner_key, None)


# @arch mix-browser.window-dim-overlay-lease component | en: Releases one user's reference to a shared owner dim layer. | zh: 释放调用方持有的一份共享所属窗口遮罩引用。
class WindowDimOverlayLease:
    def __init__(
        self,
        registry: WindowDimOverlayRegistry,
        owner_key: int,
        token: object,
    ) -> None:
        self._registry = registry
        self._owner_key = owner_key
        self._token = token
        self._released = False

    def release(self) -> None:
        if self._released:
            return
        self._released = True
        self._registry.release(self._owner_key, self._token)

    def exclusive_overlay(self) -> WindowDimOverlay | None:
        if self._released:
            return None
        return self._registry.exclusive_overlay(self._owner_key, self._token)

    def request_fade_out(self) -> WindowDimOverlay | None:
        if self._released:
            return None
        return self._registry.request_fade_out(self._owner_key, self._token)

    def keep_visible(self) -> None:
        if self._released:
            return
        self._registry.keep_visible(self._owner_key, self._token)


def acquire_window_dim_overlay(
    owner: QWidget,
    *,
    initial_opacity: float = 1.0,
    dim: bool = True,
) -> WindowDimOverlayLease:
    """Acquire a shared owner overlay, optionally as a transparent input shield."""
    application = QApplication.instance()
    if application is None:
        raise RuntimeError("A QApplication is required for window dim overlays.")
    registry = getattr(application, "_window_dim_overlay_registry", None)
    if not isinstance(registry, WindowDimOverlayRegistry):
        registry = WindowDimOverlayRegistry(application)
        setattr(application, "_window_dim_overlay_registry", registry)
    return registry.acquire(owner, initial_opacity=initial_opacity, dim=dim)
