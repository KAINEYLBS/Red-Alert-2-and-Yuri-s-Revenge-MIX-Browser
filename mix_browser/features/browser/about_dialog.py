from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import (
    QByteArray,
    QSize,
    Qt,
    QUrl,
)
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from mix_browser import __version__
from mix_browser.shared.application_identity import (
    APPLICATION_FULL_NAME,
    CNBLOGS_NAVIGATION_URL,
    GITEE_PROJECT_URL,
    GITHUB_PROJECT_URL,
)
from mix_browser.shared.button_style import (
    ApplicationDialogButtonBox as QDialogButtonBox,
)
from mix_browser.shared.connected_tabs import (
    ConnectedTabDialogSizeHintMixin,
    ConnectedTabHeightController,
    ConnectedTabWidget,
    DYNAMIC_TAB_DIALOG_MAXIMUM_HEIGHT,
    configure_tab_page_layout,
)
from mix_browser.shared.scrollbar import install_shape_aware_scrollbars
from mix_browser.shared.section_group import create_section_group
from mix_browser.shared.versioning import format_display_version
from mix_browser.shared.window_chrome import ApplicationDialog as QDialog
from mix_browser.shared.window_placement import center_window_on_available_screen


# @arch mix-browser.about-dialog component | en: Presents application identity, project links, technology, interfaces, and license information | zh: 以标签页展示程序信息、项目链接、技术接口与许可说明
class AboutDialog(ConnectedTabDialogSizeHintMixin, QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("About {0}").format(APPLICATION_FULL_NAME))
        self.setMinimumWidth(560)
        self.resize(620, 503)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        self.tabs = ConnectedTabWidget(self)
        project_tab, project_page = self._create_page()
        technology_tab, technology_page = self._create_page()
        licenses_tab, licenses_page = self._create_page()
        self.tabs.addTab(project_tab, self.tr("Project"))
        self.tabs.addTab(
            technology_tab,
            self.tr("Technology & Interfaces"),
        )
        self.tabs.addTab(licenses_tab, self.tr("Licenses"))
        layout.addWidget(self.tabs, 1)

        self._populate_project_page(project_page)
        self._populate_technology_page(technology_page)
        self._populate_licenses_page(licenses_page)
        for page in (project_page, technology_page, licenses_page):
            configure_tab_page_layout(page)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._tab_height_controller = ConnectedTabHeightController(
            self,
            self.tabs,
            maximum_height=DYNAMIC_TAB_DIALOG_MAXIMUM_HEIGHT,
            minimum_height=self.minimumHeight(),
        )
        self._tab_height_controller.initialize()
        center_window_on_available_screen(
            self,
            self.parentWidget(),
            constrain_size=True,
            reference_height=DYNAMIC_TAB_DIALOG_MAXIMUM_HEIGHT,
        )

    def _create_page(self) -> tuple[QScrollArea, QWidget]:
        scroll_area = QScrollArea(self.tabs)
        scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        scroll_area.setWidgetResizable(True)
        page = QWidget(scroll_area)
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(16, 8, 16, 8)
        page_layout.setSpacing(4)
        page_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll_area.setWidget(page)
        install_shape_aware_scrollbars(scroll_area)
        return scroll_area, page

    def _populate_project_page(self, page: QWidget) -> None:
        layout = page.layout()

        identity_layout = QHBoxLayout()
        application_icon = QLabel(page)
        application_icon.setFixedSize(64, 64)
        application_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_path = Path(__file__).resolve().parents[2] / "data" / "icons" / "MIX-EXE.ico"
        icon_pixmap = QIcon(str(icon_path)).pixmap(QSize(64, 64))
        if not icon_pixmap.isNull():
            application_icon.setPixmap(icon_pixmap)
        identity_layout.addWidget(application_icon)

        name = QLabel(APPLICATION_FULL_NAME, page)
        name.setStyleSheet("font-size: 20px; font-weight: 600;")
        name.setWordWrap(True)
        identity_layout.addWidget(name, 1)
        layout.addLayout(identity_layout)

        metadata = QLabel(
            "\n".join(
                (
                    self.tr("Version: {0}").format(
                        format_display_version(__version__)
                    ),
                    self.tr("Author: {0}").format("KAINEYLB小卡"),
                    self.tr("Project started: October 31, 2026"),
                )
            ),
            page,
        )
        layout.addWidget(metadata)

        description = QLabel(
            self.tr(
                "Browse and manage Red Alert 2 and Yuri's Revenge MIX archives "
                "alongside local game files."
            ),
            page,
        )
        description.setWordWrap(True)
        layout.addWidget(description)

        links_group, links_heading = create_section_group(
            self.tr("Project homepages"),
            page,
        )
        links_layout = QVBoxLayout(links_group)
        links_layout.setSpacing(3)
        links_layout.addWidget(links_heading)
        self._add_project_link(
            links_layout,
            "GitHub",
            self.tr("Primary (includes releases)"),
            GITHUB_PROJECT_URL,
            icon_name="github",
        )
        self._add_project_link(
            links_layout,
            "Gitee",
            self.tr("Irregularly synchronized"),
            GITEE_PROJECT_URL,
            icon_name="gitee",
        )
        self._add_project_link(
            links_layout,
            self.tr("CNBlogs"),
            self.tr("Navigation page"),
            CNBLOGS_NAVIGATION_URL,
        )
        layout.addWidget(links_group)

    def _add_project_link(
        self,
        layout: QVBoxLayout,
        name: str,
        note: str,
        url: str,
        *,
        icon_name: str | None = None,
    ) -> None:
        parent = layout.parentWidget()
        row = QHBoxLayout()
        icon_label = QLabel(parent)
        icon_label.setFixedSize(20, 20)
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if icon_name is not None:
            icon_path = (
                Path(__file__).resolve().parents[2]
                / "data"
                / "icons"
                / f"{icon_name}.svg"
            )
            try:
                icon_data = icon_path.read_bytes()
            except OSError:
                icon_data = b""
            icon_color = {
                "github": b"#181717",
                "gitee": b"#C71D23",
            }.get(icon_name, b"#181717")
            icon_renderer = QSvgRenderer(
                QByteArray(icon_data.replace(b"#181717", icon_color))
            )
            if icon_renderer.isValid():
                pixmap = QPixmap(icon_label.size())
                pixmap.fill(Qt.GlobalColor.transparent)
                painter = QPainter(pixmap)
                icon_renderer.render(painter)
                painter.end()
                icon_label.setPixmap(pixmap)
        # Keep the icon column as a widget for every row. A spacer would also
        # receive the layout's inter-item spacing and shift iconless rows.
        row.addWidget(icon_label)

        details_layout = QVBoxLayout()
        details_layout.setSpacing(3)
        heading_layout = QHBoxLayout()
        heading = QLabel(name, parent)
        heading.setStyleSheet("font-weight: 600;")
        note_label = QLabel(note, parent)
        note_label.setProperty("visualRole", "description")
        note_style = note_label.style()
        note_style.unpolish(note_label)
        note_style.polish(note_label)
        heading_layout.addWidget(heading)
        heading_layout.addWidget(note_label)
        heading_layout.addStretch(1)
        details_layout.addLayout(heading_layout)
        link = QLabel(f'<a href="{url}">{url}</a>', parent)
        link.setOpenExternalLinks(True)
        link.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        link.setWordWrap(True)
        link.setToolTip(url)
        details_layout.addWidget(link)
        row.addLayout(details_layout, 1)
        layout.addLayout(row)

    def _populate_technology_page(self, page: QWidget) -> None:
        layout = page.layout()

        technology_stack, technology_heading = create_section_group(
            self.tr("Technology Stack"),
            page,
        )
        technology_layout = QVBoxLayout(technology_stack)
        technology_layout.addWidget(technology_heading)
        technology_text = QLabel(
            self.tr("Language: Python 3.10+\nGUI framework: PySide6"),
            technology_stack,
        )
        technology_text.setWordWrap(True)
        technology_layout.addWidget(technology_text)
        layout.addWidget(technology_stack)

        application_interfaces, interfaces_heading = create_section_group(
            self.tr("Application Interfaces"),
            page,
        )
        interfaces_layout = QVBoxLayout(application_interfaces)
        interfaces_layout.addWidget(interfaces_heading)
        interfaces_text = QLabel(
            self.tr(
                "Desktop: mix-browser\n"
                "CLI: mix-browser-cli\n"
                "MCP: mix-browser-mcp (Model Context Protocol)\n\n"
                "CLI and MCP provide programmatic access to application features "
                "for automation and integration."
            ),
            application_interfaces,
        )
        interfaces_text.setWordWrap(True)
        interfaces_layout.addWidget(interfaces_text)
        layout.addWidget(application_interfaces)

    def _populate_licenses_page(self, page: QWidget) -> None:
        layout = page.layout()
        notice = QLabel(
            self.tr(
                "Open-source project files and bundled third-party materials retain "
                "their respective license terms. See this build's license notices."
            ),
            page,
        )
        notice.setWordWrap(True)
        layout.addWidget(notice)

        if getattr(sys, "frozen", False):
            notices_path = (
                Path(sys.executable).resolve().parent
                / "licenses"
                / "THIRD_PARTY_NOTICES.md"
            )
        else:
            notices_path = Path(__file__).resolve().parents[3] / "THIRD_PARTY_NOTICES.md"
        notices_url = (
            QUrl.fromLocalFile(str(notices_path)).toString()
            if notices_path.is_file()
            else f"{GITHUB_PROJECT_URL}/blob/master/THIRD_PARTY_NOTICES.md"
        )
        licenses_group, licenses_heading = create_section_group(
            self.tr("License Notices"),
            page,
        )
        licenses_layout = QVBoxLayout(licenses_group)
        licenses_layout.addWidget(licenses_heading)
        notices_link = QLabel(licenses_group)
        notices_link_text = self.tr("Open-source and third-party license notices")
        notices_link.setText(
            f'<a href="{notices_url}">'
            f"{notices_link_text}</a>"
        )
        notices_link.setOpenExternalLinks(True)
        notices_link.setWordWrap(True)
        licenses_layout.addWidget(notices_link)
        layout.addWidget(licenses_group)
