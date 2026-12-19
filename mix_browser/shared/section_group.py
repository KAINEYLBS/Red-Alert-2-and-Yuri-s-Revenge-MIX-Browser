from __future__ import annotations

from PySide6.QtWidgets import QGroupBox, QLabel, QWidget


# @arch mix-browser.section-group utility | en: Creates bordered groups with consistent in-content headings | zh: 创建标题位于内容区内且样式统一的边框分组
def create_section_group(
    title: str,
    parent: QWidget | None = None,
) -> tuple[QGroupBox, QLabel]:
    group = QGroupBox(parent)
    group.setAccessibleName(title)
    return group, create_section_heading(title, group)


# @arch mix-browser.section-heading utility | en: Creates a heading styled consistently for application group sections | zh: 创建应用内分组共用样式的小标题
def create_section_heading(title: str, parent: QWidget) -> QLabel:
    heading = QLabel(title, parent)
    heading.setProperty("visualRole", "groupHeading")
    style = heading.style()
    style.unpolish(heading)
    style.polish(heading)
    return heading
