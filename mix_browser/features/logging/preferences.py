from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHeaderView,
    QHBoxLayout,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mix_browser.shared.application_logging import LOG_CATEGORIES
from mix_browser.shared.button_style import (
    ApplicationPushButton as QPushButton,
    configure_bulk_selection_button,
)
from mix_browser.shared.scrollbar import install_shape_aware_scrollbars
from mix_browser.shared.section_group import create_section_group


class LoggingSettingsPage(QWidget):  # @arch mix-browser.logging-preferences component | en: Lets users control logging and open its output folder | zh: 让用户控制日志记录并打开日志输出目录
    open_folder_requested = Signal()

    def __init__(
        self,
        enabled: bool,
        categories: dict[str, bool],
        parent: QWidget | None = None,
        *,
        developer_mode: bool = False,
    ) -> None:
        super().__init__(parent)
        self._developer_mode = developer_mode
        content = self
        content_layout = QVBoxLayout(content)

        output_group, output_heading = create_section_group(
            self.tr("Log output"), content
        )
        output_layout = QVBoxLayout(output_group)
        output_layout.addWidget(output_heading)
        self.enabled_checkbox = QCheckBox(
            self.tr("Enable application logging"), output_group
        )
        self.enabled_checkbox.setChecked(enabled or developer_mode)
        self.enabled_checkbox.setEnabled(not developer_mode)
        output_controls = QHBoxLayout()
        output_controls.addWidget(self.enabled_checkbox)
        output_controls.addStretch(1)
        self.open_folder_button = QPushButton(
            self.tr("Open Log Folder"),
            output_group,
        )
        self.open_folder_button.clicked.connect(self.open_folder_requested.emit)
        output_controls.addWidget(self.open_folder_button)
        output_layout.addLayout(output_controls)
        content_layout.addWidget(output_group)

        categories_group, categories_heading = create_section_group(
            self.tr("Log categories"), content
        )
        categories_layout = QVBoxLayout(categories_group)
        category_header_row = QHBoxLayout()
        self.select_all_button = QPushButton(
            self.tr("Select all"),
            categories_group,
        )
        self.clear_all_button = QPushButton(
            self.tr("Clear all"),
            categories_group,
        )
        configure_bulk_selection_button(self.select_all_button)
        configure_bulk_selection_button(self.clear_all_button)
        self.select_all_button.clicked.connect(
            lambda: self._set_all_categories(True)
        )
        self.clear_all_button.clicked.connect(
            lambda: self._set_all_categories(False)
        )
        category_header_row.addWidget(categories_heading)
        category_header_row.addStretch(1)
        category_header_row.addWidget(self.select_all_button)
        category_header_row.addWidget(self.clear_all_button)
        categories_layout.addLayout(category_header_row)
        self.category_table = QTableWidget(
            len(LOG_CATEGORIES),
            2,
            categories_group,
        )
        install_shape_aware_scrollbars(self.category_table)
        self.category_table.setHorizontalHeaderLabels(
            [self.tr("Log category"), self.tr("Enabled")]
        )
        self.category_table.verticalHeader().setVisible(False)
        self.category_table.verticalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Fixed
        )
        self.category_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.category_table.setSelectionMode(
            QAbstractItemView.SelectionMode.NoSelection
        )
        self.category_table.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.category_table.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )
        self.category_table.horizontalHeader().setSectionResizeMode(
            0,
            QHeaderView.ResizeMode.Stretch,
        )
        self.category_table.horizontalHeader().setSectionResizeMode(
            1,
            QHeaderView.ResizeMode.ResizeToContents,
        )
        self.category_items: dict[str, QTableWidgetItem] = {}
        translated_labels = {
            "application": self.tr("Application and Qt"),
            "vlc_playback": self.tr("VLC media playback"),
            "voxel_rendering": self.tr("Voxel preview rendering"),
            "opengl_diagnostics": self.tr("OpenGL texture diagnostics"),
            "dim_overlay": self.tr("Dim overlay"),
            "progress": self.tr("Progress windows"),
            "window_chrome": self.tr("Window appearance"),
        }
        for row, category in enumerate(LOG_CATEGORIES):
            name_item = QTableWidgetItem(
                translated_labels.get(category.key, self.tr(category.label))
            )
            name_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.category_table.setItem(row, 0, name_item)
            enabled_item = QTableWidgetItem()
            enabled_item.setFlags(
                Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable
            )
            enabled_item.setCheckState(
                Qt.CheckState.Checked
                if (
                    developer_mode and category.key == "application"
                )
                or categories.get(category.key, category.enabled_by_default)
                else Qt.CheckState.Unchecked
            )
            if developer_mode and category.key == "application":
                enabled_item.setFlags(
                    enabled_item.flags() & ~Qt.ItemFlag.ItemIsEnabled
                )
            self.category_items[category.key] = enabled_item
            self.category_table.setItem(row, 1, enabled_item)
            self.category_table.setRowHeight(row, 32)
        self.category_table.setFixedHeight(
            self.category_table.horizontalHeader().sizeHint().height()
            + self.category_table.verticalHeader().length()
            + 2 * self.category_table.frameWidth()
        )
        self.category_table.itemChanged.connect(
            lambda _item: self._refresh_bulk_buttons()
        )
        categories_layout.addWidget(self.category_table)
        self._refresh_bulk_buttons()
        self.enabled_checkbox.toggled.connect(categories_group.setEnabled)
        categories_group.setEnabled(enabled or developer_mode)
        content_layout.addWidget(categories_group)
        content_layout.addStretch(1)

    def _set_all_categories(self, enabled: bool) -> None:
        state = Qt.CheckState.Checked if enabled else Qt.CheckState.Unchecked
        self.category_table.blockSignals(True)
        try:
            for category, item in self.category_items.items():
                if self._developer_mode and category == "application":
                    continue
                item.setCheckState(state)
        finally:
            self.category_table.blockSignals(False)
        self._refresh_bulk_buttons()

    def _refresh_bulk_buttons(self) -> None:
        states = [
            item.checkState() == Qt.CheckState.Checked
            for item in self.category_items.values()
        ]
        self.select_all_button.setEnabled(not all(states))
        self.clear_all_button.setEnabled(any(states))
