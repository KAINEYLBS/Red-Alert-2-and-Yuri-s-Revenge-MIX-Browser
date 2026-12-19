from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QWidget

from mix_browser.shared.button_style import ApplicationToolButton


_ICON_DIR = Path(__file__).resolve().parents[1] / "data" / "icons"


# @arch mix-browser.contrast-close-button component | en: Keeps the close glyph legible on hover and selected backgrounds. | zh: 确保关闭图标在悬停和选中背景上清晰可见。
class ContrastCloseButton(ApplicationToolButton):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._selected = False
        self._dark_icon = QIcon(str(_ICON_DIR / "close.svg"))
        self._light_icon = QIcon(str(_ICON_DIR / "close-hover.svg"))
        self._current_icon: QIcon | None = None
        self.setIconSize(QSize(12, 12))
        self._refresh_icon()

    def set_selected(self, selected: bool) -> None:
        selected = bool(selected)
        if selected == self._selected:
            return
        self._selected = selected
        self._refresh_icon()

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self._refresh_icon()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self._refresh_icon()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        # A window hidden while the mouse rested on the button keeps the light
        # icon without a matching leave event, because hiding clears the
        # under-mouse state without delivering one. Re-derive the icon from the
        # current state whenever the button becomes visible again.
        self._refresh_icon()

    def _refresh_icon(self) -> None:
        icon = (
            self._light_icon
            if self._selected or self.underMouse()
            else self._dark_icon
        )
        if icon is self._current_icon:
            return
        self._current_icon = icon
        self.setIcon(icon)
