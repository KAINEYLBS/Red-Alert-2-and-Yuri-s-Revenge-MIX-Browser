from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QTimer, Qt
from PySide6.QtGui import QIcon, QPainter, QPalette
from PySide6.QtWidgets import QLabel, QSizePolicy, QStyle, QWidget

from mix_browser.shared.semantic_colors import set_semantic_status_style


# @arch mix-browser.inline-message-frame component | en: Shows status text in a compact footer and scrolls overflow without moving its icon | zh: 在紧凑底栏显示状态文字并滚动过长文案，状态图标保持不动
class InlineMessageFrame(QLabel):
    _MESSAGE_ICONS = {
        "error": QStyle.StandardPixmap.SP_MessageBoxCritical,
        "warning": QStyle.StandardPixmap.SP_MessageBoxWarning,
    }

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("inlineMessageFrame")
        self.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)
        self.setFixedHeight(30)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self._message_kind = "info"
        self._leading_icon: QIcon | None = None
        self._scroll_offset = 0
        self._scroll_pause_timer = QTimer(self)
        self._scroll_pause_timer.setSingleShot(True)
        self._scroll_pause_timer.setInterval(2000)
        self._scroll_pause_timer.timeout.connect(self._start_scrolling)
        self._scroll_timer = QTimer(self)
        self._scroll_timer.setInterval(40)
        self._scroll_timer.timeout.connect(self._advance_scroll)
        self.set_message("")

    def set_message(self, message: str, *, kind: str = "info") -> None:
        if kind not in {"error", "warning", "success", "info"}:
            kind = "info"
        icon_kind = kind if kind in self._MESSAGE_ICONS else None
        icon = (
            self.style().standardIcon(
                self._MESSAGE_ICONS[icon_kind],
                None,
                self,
            )
            if icon_kind is not None
            else None
        )
        previous_icon_key = (
            self._leading_icon.cacheKey()
            if self._leading_icon is not None
            else None
        )
        icon_key = (
            icon.cacheKey()
            if icon is not None and not icon.isNull()
            else None
        )
        if (
            self.text() != message
            or self._message_kind != kind
            or previous_icon_key != icon_key
        ):
            self.setText(message)
            self._message_kind = kind
            self._leading_icon = icon if icon_key is not None else None
            self._scroll_offset = 0
            self._scroll_pause_timer.stop()
            self._scroll_timer.stop()
        semantic_role = "neutral" if kind == "info" else kind
        set_semantic_status_style(self, semantic_role, bold=True)
        self.setToolTip(message)
        self.setAccessibleName(message)
        self._update_scrolling()
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._update_scrolling()

    def hideEvent(self, event) -> None:
        self._scroll_pause_timer.stop()
        self._scroll_timer.stop()
        self._scroll_offset = 0
        super().hideEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_scrolling()

    def paintEvent(self, event) -> None:
        message = self.text()
        if not message:
            return
        painter = QPainter(self)
        painter.setFont(self.font())
        painter.setPen(self.palette().color(QPalette.ColorRole.WindowText))
        contents = self.contentsRect()
        painter.setClipRect(contents)
        if self._leading_icon is not None:
            icon_size = 16
            self._leading_icon.paint(
                painter,
                QRect(
                    contents.left(),
                    contents.top() + (contents.height() - icon_size) // 2,
                    icon_size,
                    icon_size,
                ),
                Qt.AlignmentFlag.AlignCenter,
            )
        text_rect = self._text_rect()
        painter.setClipRect(text_rect)
        metrics = self.fontMetrics()
        baseline = (
            text_rect.top() + (text_rect.height() - metrics.height()) // 2
        )
        baseline += metrics.ascent()
        text_width = metrics.horizontalAdvance(message)
        if self._scroll_timer.isActive() and text_width > text_rect.width():
            gap = 32
            x = text_rect.left() - self._scroll_offset
            painter.drawText(QPoint(x, baseline), message)
            painter.drawText(QPoint(x + text_width + gap, baseline), message)
            return
        painter.drawText(QPoint(text_rect.left(), baseline), message)

    def _text_rect(self) -> QRect:
        rect = self.contentsRect()
        if self._leading_icon is not None:
            rect.setLeft(rect.left() + 22)
        return rect

    def _update_scrolling(self) -> None:
        overflows = (
            bool(self.text())
            and self.isVisible()
            and self.fontMetrics().horizontalAdvance(self.text())
            > self._text_rect().width()
        )
        if overflows:
            if (
                not self._scroll_timer.isActive()
                and not self._scroll_pause_timer.isActive()
            ):
                self._scroll_pause_timer.start()
            return
        self._scroll_pause_timer.stop()
        self._scroll_timer.stop()
        self._scroll_offset = 0

    def _start_scrolling(self) -> None:
        if (
            self.isVisible()
            and self.fontMetrics().horizontalAdvance(self.text())
            > self._text_rect().width()
        ):
            self._scroll_timer.start()
            self.update()

    def _advance_scroll(self) -> None:
        text_width = self.fontMetrics().horizontalAdvance(self.text())
        self._scroll_offset = (self._scroll_offset + 2) % (text_width + 32)
        self.update()
