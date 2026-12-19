from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QObject, QPropertyAnimation, Signal
from PySide6.QtWidgets import QWidget


WINDOW_FADE_IN_DURATION_MS = 160
WINDOW_FADE_OUT_DURATION_MS = 120
WINDOW_FADE_IN_EASING = QEasingCurve.Type.OutCubic
WINDOW_FADE_OUT_EASING = QEasingCurve.Type.InCubic


# @arch mix-browser.window-fade-fader utility | en: Fades a top-level window's opacity for shared appearance and dismissal motion | zh: 为顶层窗口提供共用的出现与关闭透明度动画
class WindowOpacityFader(QObject):
    finished = Signal()

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self._window = window
        self._animation = QPropertyAnimation(window, b"windowOpacity", self)
        self._animation.finished.connect(self._on_animation_finished)

    def fade_in(self) -> None:
        self._animate_to(
            1.0,
            WINDOW_FADE_IN_DURATION_MS,
            WINDOW_FADE_IN_EASING,
        )

    def fade_out(self) -> None:
        self._animate_to(
            0.0,
            WINDOW_FADE_OUT_DURATION_MS,
            WINDOW_FADE_OUT_EASING,
        )

    def stop(self) -> None:
        self._animation.stop()

    def _animate_to(
        self,
        end_value: float,
        duration_ms: int,
        easing_curve: QEasingCurve.Type,
    ) -> None:
        self._animation.stop()
        self._animation.setDuration(duration_ms)
        self._animation.setEasingCurve(easing_curve)
        self._animation.setStartValue(self._window.windowOpacity())
        self._animation.setEndValue(end_value)
        self._animation.start()

    def _on_animation_finished(self) -> None:
        self.finished.emit()
