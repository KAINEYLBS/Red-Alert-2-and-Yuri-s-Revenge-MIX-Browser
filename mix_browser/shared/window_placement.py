from __future__ import annotations

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QWidget


# @arch mix-browser.window-placement utility | en: Positions a top-level window before display and can anchor it using a reference height | zh: 在窗口首次显示前定位，并可按参考高度计算锚点
def center_window_on_available_screen(
    window: QWidget,
    anchor: QWidget | None = None,
    *,
    constrain_size: bool = False,
    reference_height: int | None = None,
) -> None:
    anchor_center = anchor.frameGeometry().center() if anchor is not None else None
    screen = (
        QGuiApplication.screenAt(anchor_center)
        if anchor_center is not None
        else None
    )
    screen = screen or QGuiApplication.primaryScreen()
    if screen is None:
        return

    # Native frame margins are not reliable until a window is shown. Reserve
    # enough space here so the title bar remains visible without moving later.
    available = screen.availableGeometry().adjusted(32, 32, -32, -32)
    max_width = max(1, available.width())
    max_height = max(1, available.height())
    minimum = window.minimumSize()
    maximum = window.maximumSize()
    limited_width = min(maximum.width(), max_width)
    limited_height = min(maximum.height(), max_height)
    if constrain_size or window.width() > max_width or window.height() > max_height:
        window.setMinimumSize(
            min(minimum.width(), limited_width),
            min(minimum.height(), limited_height),
        )
        window.setMaximumSize(limited_width, limited_height)
        window.resize(
            min(window.width(), limited_width),
            min(window.height(), limited_height),
        )

    target = (
        anchor_center
        if anchor_center is not None and available.contains(anchor_center)
        else available.center()
    )
    placement_height = min(
        (
            max(1, int(reference_height))
            if reference_height is not None
            else window.height()
        ),
        limited_height,
    )
    x = min(
        max(target.x() - window.width() // 2, available.left()),
        available.right() - window.width() + 1,
    )
    y = min(
        max(target.y() - placement_height // 2, available.top()),
        available.bottom() - placement_height + 1,
    )
    window.move(x, y)


# @arch mix-browser.keep-window-on-screen utility | en: Moves a visible window back into the work area of its current screen | zh: 将可见窗口移回当前屏幕的可用工作区
def keep_window_on_available_screen(
    window: QWidget,
    *,
    margin: int = 16,
) -> None:
    if not window.isVisible():
        return

    window_handle = window.windowHandle()
    screen = window_handle.screen() if window_handle is not None else None
    frame = window.frameGeometry()
    screen = screen or QGuiApplication.screenAt(frame.center())
    screen = screen or QGuiApplication.primaryScreen()
    if screen is None:
        return

    screen_area = screen.availableGeometry()
    inset = min(
        max(0, int(margin)),
        max(0, (screen_area.width() - 1) // 2),
        max(0, (screen_area.height() - 1) // 2),
    )
    available = screen_area.adjusted(inset, inset, -inset, -inset)
    max_left = max(
        available.left(),
        available.right() - min(frame.width(), available.width()) + 1,
    )
    max_top = max(
        available.top(),
        available.bottom() - min(frame.height(), available.height()) + 1,
    )
    frame_left = min(max(frame.left(), available.left()), max_left)
    frame_top = min(max(frame.top(), available.top()), max_top)
    position = window.pos()
    frame_offset = frame.topLeft() - position
    window.move(frame_left - frame_offset.x(), frame_top - frame_offset.y())
