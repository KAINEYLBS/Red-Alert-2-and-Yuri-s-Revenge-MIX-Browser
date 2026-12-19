from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtGui import QWindow

from mix_browser.shared.application_settings import (
    DIALOG_TRANSITIONS_ENABLED_KEY,
    create_application_settings,
)
from mix_browser.shared.window_fade import (
    WINDOW_FADE_IN_DURATION_MS,
    WINDOW_FADE_IN_EASING,
    WINDOW_FADE_OUT_DURATION_MS,
    WINDOW_FADE_OUT_EASING,
    WindowOpacityFader,
)


def dialog_transitions_enabled() -> bool:
    try:
        settings = create_application_settings()
        enabled = settings.value(
            DIALOG_TRANSITIONS_ENABLED_KEY,
            True,
            type=bool,
        )
    except OSError:
        return True
    return bool(enabled)


class _DialogExposeObserver(QObject):
    """Wait for the dialog's native window to be exposed before starting its entrance fade."""

    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self._window: QWindow | None = None
        self._callback: Callable[[], None] | None = None

    def watch(self, window: QWindow, callback: Callable[[], None]) -> None:
        self.stop()
        self._window = window
        self._callback = callback
        window.installEventFilter(self)

    def stop(self) -> None:
        window = self._window
        self._window = None
        self._callback = None
        if window is not None:
            try:
                window.removeEventFilter(self)
            except RuntimeError:
                pass

    def eventFilter(self, watched, event) -> bool:
        window = self._window
        if (
            window is not None
            and watched is window
            and event.type() == QEvent.Type.Expose
        ):
            callback = self._callback
            self.stop()
            if callback is not None:
                callback()
        return False


# @arch mix-browser.dialog-transition component | en: Fades application dialogs in and out and delays the final dialog result until the fade-out completes | zh: 为应用弹窗提供淡入淡出，并将最终结果延迟到淡出结束
class DialogTransitionMixin:
    _dialog_transition_fader: WindowOpacityFader | None = None
    _dialog_transition_phase: str | None = None
    _dialog_transition_pending_result: int = 0
    _dialog_transition_show_started: bool = False
    _dialog_transition_show_timer: QTimer | None = None
    _dialog_transition_expose_observer: _DialogExposeObserver | None = None

    def showEvent(self, event) -> None:
        if self._dialog_transition_phase == "hiding":
            super().showEvent(event)
            return
        if not dialog_transitions_enabled():
            self._reset_dialog_transition()
            self.setWindowOpacity(1.0)
            self._stop_dim_overlay_fade()
            self._set_dim_overlay_opacity(1.0)
            super().showEvent(event)
            return
        self.setWindowOpacity(0.0)
        super().showEvent(event)
        self._dialog_transition_phase = "showing"
        self._dialog_transition_pending_result = 0
        self._dialog_transition_show_started = False
        self._wait_for_dialog_exposure()

    def hideEvent(self, event) -> None:
        if self._dialog_transition_phase == "showing":
            self._reset_dialog_transition()
            self.setWindowOpacity(1.0)
            self._stop_dim_overlay_fade()
            self._set_dim_overlay_opacity(1.0)
        super().hideEvent(event)

    def done(self, result: int) -> None:
        if self._dialog_transition_phase == "hiding":
            return
        if not self.isVisible() or not dialog_transitions_enabled():
            self._reset_dialog_transition()
            super().done(result)
            return
        self._dialog_transition_pending_result = int(result)
        self._start_dialog_fade("hiding")
        self._animate_dim_overlay_out()

    def _wait_for_dialog_exposure(self) -> None:
        observer = self._dialog_transition_expose_observer
        if observer is not None:
            observer.stop()
        window = self.windowHandle()
        if window is None or window.isExposed():
            self._schedule_dialog_entrance()
            return
        if observer is None:
            observer = _DialogExposeObserver(self)
            self._dialog_transition_expose_observer = observer
        observer.watch(window, self._schedule_dialog_entrance)

    def _schedule_dialog_entrance(self) -> None:
        if (
            self._dialog_transition_phase != "showing"
            or self._dialog_transition_show_started
            or not self.isVisible()
        ):
            return
        timer = self._dialog_transition_show_timer
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._start_dialog_entrance)
            self._dialog_transition_show_timer = timer
        timer.start(0)

    def _start_dialog_entrance(self) -> None:
        if (
            self._dialog_transition_phase != "showing"
            or self._dialog_transition_show_started
            or not self.isVisible()
        ):
            return
        self._dialog_transition_show_started = True
        self.setWindowOpacity(0.0)
        self._start_dialog_fade("showing")
        self._animate_dim_overlay_in()

    def _start_dialog_fade(self, phase: str) -> None:
        fader = self._dialog_transition_fader
        if fader is None:
            fader = WindowOpacityFader(self)
            fader.finished.connect(self._finish_dialog_fade)
            self._dialog_transition_fader = fader
        self._dialog_transition_phase = phase
        if phase == "showing":
            fader.fade_in()
        else:
            fader.fade_out()

    def _finish_dialog_fade(self) -> None:
        if self._dialog_transition_phase == "showing":
            self._dialog_transition_phase = None
            self.setWindowOpacity(1.0)
            return
        if self._dialog_transition_phase != "hiding":
            return
        result = self._dialog_transition_pending_result
        self._dialog_transition_phase = None
        super().done(result)

    def _reset_dialog_transition(self) -> None:
        fader = self._dialog_transition_fader
        if fader is not None:
            fader.stop()
        timer = self._dialog_transition_show_timer
        if timer is not None:
            timer.stop()
        observer = self._dialog_transition_expose_observer
        if observer is not None:
            observer.stop()
        self._dialog_transition_phase = None
        self._dialog_transition_show_started = False
        self._dialog_transition_pending_result = 0

    def _transition_dim_overlay(self):
        provider = getattr(self, "_exclusive_dialog_dim_overlay", None)
        if not callable(provider):
            return None
        try:
            return provider()
        except RuntimeError:
            return None

    def _transition_dim_overlay_for_exit(self):
        provider = getattr(
            self,
            "_request_dialog_dim_overlay_fade_out",
            None,
        )
        if not callable(provider):
            return None
        try:
            return provider()
        except RuntimeError:
            return None

    def _animate_dim_overlay_in(self) -> None:
        overlay = self._transition_dim_overlay()
        if overlay is None:
            return
        try:
            if overlay.dim_opacity() >= 1.0:
                return
            overlay.animate_dim_opacity(
                1.0,
                duration_ms=WINDOW_FADE_IN_DURATION_MS,
                easing_curve=WINDOW_FADE_IN_EASING,
            )
        except RuntimeError:
            pass

    def _animate_dim_overlay_out(self) -> None:
        overlay = self._transition_dim_overlay_for_exit()
        if overlay is None:
            return
        try:
            overlay.animate_dim_opacity(
                0.0,
                duration_ms=WINDOW_FADE_OUT_DURATION_MS,
                easing_curve=WINDOW_FADE_OUT_EASING,
            )
        except RuntimeError:
            pass

    def _stop_dim_overlay_fade(self) -> None:
        overlay = self._transition_dim_overlay()
        if overlay is None:
            return
        try:
            overlay.stop_dim_opacity_animation()
        except RuntimeError:
            pass

    def _set_dim_overlay_opacity(self, value: float) -> None:
        overlay = self._transition_dim_overlay()
        if overlay is None:
            return
        try:
            overlay.set_dim_opacity(value)
        except RuntimeError:
            pass
