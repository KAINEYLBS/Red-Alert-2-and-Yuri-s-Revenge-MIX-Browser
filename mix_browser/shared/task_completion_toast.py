from __future__ import annotations

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QEvent,
    QParallelAnimationGroup,
    QPoint,
    QPropertyAnimation,
    QRectF,
    Signal,
    QTimer,
    Qt,
)
from PySide6.QtGui import QPainter, QPainterPath, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QSizePolicy,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from mix_browser.shared.cached_shadow import CachedShadowSurface
from mix_browser.shared.inline_message_frame import InlineMessageFrame
from mix_browser.shared.window_fade import (
    WINDOW_FADE_IN_DURATION_MS,
    WINDOW_FADE_IN_EASING,
    WINDOW_FADE_OUT_DURATION_MS,
    WINDOW_FADE_OUT_EASING,
)


class _ToastCountdownBar(QProgressBar):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setRange(0, 100)
        self.setValue(100)
        self.setTextVisible(False)
        self.setFixedHeight(4)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, _event) -> None:
        surface = self.parentWidget()
        if surface is None or self.width() <= 0 or self.height() <= 0:
            return
        path = QPainterPath()
        path.addRoundedRect(
            QRectF(0, 0, self.width(), surface.height()),
            6,
            6,
        )
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setClipPath(path)
        painter.fillRect(
            QRectF(0, 0, self.width(), self.height()),
            self.palette().color(QPalette.ColorRole.Mid),
        )
        progress_width = self.width() * self.value() / 100
        if progress_width > 0:
            painter.fillRect(
                QRectF(0, 0, progress_width, self.height()),
                self.palette().color(QPalette.ColorRole.Highlight),
            )


# @arch mix-browser.task-completion-toast component | en: Shows a brief task result at the lower-right corner of its owner window | zh: 在所属窗口右下角短暂显示任务结果
class TaskCompletionToast(QFrame):
    dismissed = Signal()

    def __init__(self, owner: QWidget) -> None:
        super().__init__(owner)
        self.setObjectName("taskCompletionToast")
        self.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents,
            True,
        )
        outer_layout = QHBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)
        self._shadow_host = CachedShadowSurface(
            self,
            content_margins=(12, 12, 12, 12),
            panel_inset=12,
            panel_radius=6,
        )
        outer_layout.addWidget(self._shadow_host)

        surface = QFrame()
        surface.setObjectName("taskCompletionToastSurface")
        surface.setStyleSheet(
            "QFrame#taskCompletionToastSurface {"
            "background: palette(window);"
            "border: 1px solid palette(mid);"
            "border-radius: 6px;"
            "}"
        )
        self._surface = surface
        self._shadow_host.set_content_widget(surface)
        message_layout = QVBoxLayout(surface)
        message_layout.setContentsMargins(12, 9, 12, 5)
        message_layout.setSpacing(2)
        self._countdown_bar = _ToastCountdownBar(surface)
        self._countdown_bar.setGeometry(0, 0, surface.width(), 4)
        surface.installEventFilter(self)
        self._title = QLabel(surface)
        self._title.setObjectName("taskCompletionToastTitle")
        self._title.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Fixed,
        )
        self._title.setMinimumWidth(0)
        self._title.setFixedHeight(22)
        self._title.setStyleSheet("font-weight: 600;")
        message_layout.addWidget(self._title)
        self._message = InlineMessageFrame(surface)
        message_layout.addWidget(self._message)
        self.setFixedHeight(96)

        self._opacity_effect = QGraphicsOpacityEffect(self)
        self._opacity_effect.setOpacity(1.0)
        self.setGraphicsEffect(self._opacity_effect)
        self._animation_group = QParallelAnimationGroup(self)
        self._opacity_animation = QPropertyAnimation(
            self._opacity_effect,
            b"opacity",
            self._animation_group,
        )
        self._position_animation = QPropertyAnimation(
            self,
            b"pos",
            self._animation_group,
        )
        self._stack_animation = QPropertyAnimation(self, b"pos", self)
        self._stack_animation.setDuration(WINDOW_FADE_IN_DURATION_MS)
        self._stack_animation.setEasingCurve(WINDOW_FADE_IN_EASING)
        self._animation_group.addAnimation(self._opacity_animation)
        self._animation_group.addAnimation(self._position_animation)
        self._animation_group.finished.connect(self._finish_animation)
        self._animation_mode: str | None = None
        self._stack_index = 0
        self._stack_gap = 8

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.setInterval(2000)
        self._hide_timer.timeout.connect(self._animate_dismiss)
        self._countdown_animation = QPropertyAnimation(
            self._countdown_bar,
            b"value",
            self,
        )
        self._countdown_animation.setDuration(self._hide_timer.interval())
        self._countdown_animation.setEasingCurve(
            QEasingCurve.Type.Linear
        )
        self._application_event_filter_installed = False

    def show_message(
        self,
        title: str,
        message: str,
        *,
        kind: str = "success",
    ) -> None:
        owner = self.parentWidget()
        if owner is None:
            return
        was_visible = self.isVisible()
        self._title.setText(title)
        self._title.setToolTip(title)
        self._title.setAccessibleName(title)
        self._message.set_message(message, kind=kind)
        target = self._target_position(owner)
        self._install_application_event_filter()
        self._animation_group.stop()
        self._animation_mode = None
        self._countdown_animation.stop()
        self._countdown_bar.setValue(100)
        self._countdown_animation.setStartValue(100)
        self._countdown_animation.setEndValue(0)
        self._countdown_animation.start()
        if was_visible:
            self._opacity_effect.setOpacity(1.0)
            self.move(target)
        else:
            self._opacity_effect.setOpacity(0.0)
            self.move(target + QPoint(0, 8))
            self.show()
            self.raise_()
            self._start_animation(target, mode="show")
        self._hide_timer.start()

    def hideEvent(self, event) -> None:
        self._hide_timer.stop()
        self._countdown_animation.stop()
        self._animation_group.stop()
        self._stack_animation.stop()
        self._animation_mode = None
        self._opacity_effect.setOpacity(1.0)
        self._remove_application_event_filter()
        super().hideEvent(event)
        self.dismissed.emit()

    def eventFilter(self, watched, event) -> bool:
        owner = self.parentWidget()
        if watched is self._surface and event.type() == QEvent.Type.Resize:
            self._countdown_bar.setGeometry(
                0,
                0,
                self._surface.width(),
                self._countdown_bar.height(),
            )
        if (
            isinstance(watched, QWidget)
            and event.type()
            in {
                QEvent.Type.MouseButtonPress,
                QEvent.Type.MouseButtonDblClick,
            }
        ):
            if self._belongs_to_owner(watched, owner):
                self._hide_timer.stop()
                self.hide()
        if watched is owner and event.type() == QEvent.Type.Resize:
            if self.isVisible():
                target = self._target_position(owner)
                if self._animation_mode == "show":
                    if (
                        self._animation_group.state()
                        == QAbstractAnimation.State.Running
                    ):
                        self._stack_animation.stop()
                        self._position_animation.setEndValue(target)
                    else:
                        self.move(target)
                elif self._animation_mode != "dismiss":
                    self._stack_animation.stop()
                    self.move(target)
        elif watched is owner and event.type() == QEvent.Type.Hide:
            self.hide()
        return super().eventFilter(watched, event)

    def set_stack_index(self, index: int, *, animate: bool = True) -> None:
        self._stack_index = max(0, int(index))
        owner = self.parentWidget()
        if owner is None:
            return
        target = self._target_position(owner)
        if not self.isVisible():
            self.move(target)
            return
        if not animate:
            self._stack_animation.stop()
            self.move(target)
            return
        if self._animation_group.state() != QAbstractAnimation.State.Stopped:
            offset = QPoint(0, 6) if self._animation_mode == "dismiss" else QPoint()
            self._position_animation.setEndValue(target + offset)
            return
        self._stack_animation.stop()
        self._stack_animation.setStartValue(self.pos())
        self._stack_animation.setEndValue(target)
        self._stack_animation.start()

    def _target_position(self, owner: QWidget) -> QPoint:
        content_width = max(120, min(320, owner.width() - 56))
        self.setFixedWidth(content_width + 24)
        x = max(0, owner.width() - self.width() - 4)
        bottom = owner.height()
        status_bar = owner.findChild(QStatusBar)
        if status_bar is not None and status_bar.isVisible():
            bottom = min(bottom, status_bar.y())
        y = (
            bottom
            - self.height()
            - 4
            - self._stack_index * (self.height() + self._stack_gap)
        )
        return QPoint(x, y)

    def _install_application_event_filter(self) -> None:
        application = QApplication.instance()
        if application is not None and not self._application_event_filter_installed:
            application.installEventFilter(self)
            self._application_event_filter_installed = True

    def _remove_application_event_filter(self) -> None:
        application = QApplication.instance()
        if application is not None and self._application_event_filter_installed:
            application.removeEventFilter(self)
            self._application_event_filter_installed = False

    def _animate_dismiss(self) -> None:
        if self.isVisible():
            self._start_animation(self.pos() + QPoint(0, 6), mode="dismiss")

    def _start_animation(self, target: QPoint, *, mode: str) -> None:
        self._animation_mode = mode
        if mode == "show":
            duration = WINDOW_FADE_IN_DURATION_MS
            easing = WINDOW_FADE_IN_EASING
            self._opacity_animation.setEndValue(1.0)
        else:
            duration = WINDOW_FADE_OUT_DURATION_MS
            easing = WINDOW_FADE_OUT_EASING
            self._opacity_animation.setEndValue(0.0)
        self._opacity_animation.setDuration(duration)
        self._opacity_animation.setEasingCurve(easing)
        self._opacity_animation.setStartValue(self._opacity_effect.opacity())
        self._position_animation.setDuration(duration)
        self._position_animation.setEasingCurve(easing)
        self._position_animation.setStartValue(self.pos())
        self._position_animation.setEndValue(target)
        self._animation_group.start()

    def _finish_animation(self) -> None:
        if self._animation_mode == "dismiss":
            self.hide()
            return
        self._animation_mode = None
        self._opacity_effect.setOpacity(1.0)

    @staticmethod
    def _belongs_to_owner(widget: QWidget, owner: QWidget | None) -> bool:
        current: QWidget | None = widget
        while current is not None:
            if current is owner:
                return True
            try:
                current = current.parentWidget()
            except RuntimeError:
                return False
        return False
