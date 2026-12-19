from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QStyle


_ICON_DIR = Path(__file__).resolve().parents[2] / "data" / "icons"
_CONTAINER_ICON_NAMES = {
    ".mix": "MIX-FILE.ico",
    ".mmx": "MMX-FILE.ico",
    ".yro": "YRO-FILE.ico",
}


# @arch mix-browser.system-file-icon utility | en: Returns standard file and folder icons from the active system style | zh: 返回当前系统样式提供的标准文件与文件夹图标
def system_icon_for_object(*, is_directory: bool) -> QIcon:
    return _standard_icon(is_directory)


# @arch mix-browser.browser-entry-icon utility | en: Returns the designed icon for a browser entry when one exists | zh: 为浏览器条目返回项目设计的专用图标
def browser_entry_icon(
    *,
    is_directory: bool,
    name: str = "",
    file_type: str = "",
) -> QIcon:
    if is_directory:
        return _standard_icon(True)
    suffix = Path(name).suffix.casefold()
    icon_name = _CONTAINER_ICON_NAMES.get(suffix)
    if icon_name is None and file_type.casefold() == "mix":
        icon_name = _CONTAINER_ICON_NAMES[".mix"]
    if icon_name is not None:
        return _designed_icon(icon_name)
    return _standard_icon(False)


@lru_cache(maxsize=4)
def _designed_icon(icon_name: str) -> QIcon:
    application = QApplication.instance()
    if application is None:
        return QIcon()
    return QIcon(str(_ICON_DIR / icon_name))


@lru_cache(maxsize=2)
def _standard_icon(is_directory: bool) -> QIcon:
    application = QApplication.instance()
    if application is None:
        return QIcon()
    pixmap = (
        QStyle.StandardPixmap.SP_DirIcon
        if is_directory
        else QStyle.StandardPixmap.SP_FileIcon
    )
    return application.style().standardIcon(pixmap)
