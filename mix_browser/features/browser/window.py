from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from ctypes import wintypes
from collections.abc import Callable
from concurrent.futures import CancelledError, Executor, Future
from dataclasses import dataclass, replace
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event
from typing import TYPE_CHECKING
from uuid import uuid4

from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QFileSystemWatcher,
    QItemSelectionModel,
    QModelIndex,
    QObject,
    QMimeData,
    QPoint,
    QSettings,
    QSize,
    Qt,
    QTimer,
    QUrl,
    QT_TRANSLATE_NOOP,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QCloseEvent,
    QDesktopServices,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QPalette,
    QPainter,
    QPixmap,
)
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSlider,
    QAbstractSpinBox,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QFormLayout,
    QGridLayout,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenuBar,
    QRadioButton,
    QScrollArea,
    QScrollBar,
    QSizePolicy,
    QStyle,
    QStyleOptionToolButton,
    QStylePainter,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid as is_qobject_valid

from mix_browser import __version__
from mix_browser.app.api import MixBrowserApplication
from mix_browser.features.archive.domain import (
    MixArchiveIndex,
    MixArchiveParent,
    MixEntry,
    MixFormatError,
    LOCAL_MIX_DATABASE_NAME,
    is_readable_mix_name,
)
from mix_browser.features.archive.api import MixArchiveApplication
from mix_browser.features.archive.loader import MixArchiveLoader
from mix_browser.features.archive.name_catalog import (
    DEFAULT_MIX_NAME_GAME,
    MIX_NAME_GAME_GROUPS,
    NAME_SOURCE_GAME_KEYS,
    XCC_NAME_GAME_KEYS,
    community_name_database_path,
)
from mix_browser.features.archive.type_detection import (
    MIX_CONTAINER_SUFFIXES,
    detect_content_type,
)
from mix_browser.features.browser.directory_model import (
    DirectoryEntry,
    DirectoryEntryTableModel,
    load_directory_entries,
)
from mix_browser.features.browser.directory_operations import (
    is_valid_leaf_name,
)
from mix_browser.features.archive.writer import (
    ExternalFileChangedError,
    NoExternalChangesError,
    mix_file_ids_for_archive,
    write_back_mix_entry,
)
from mix_browser.features.browser.about_dialog import AboutDialog
from mix_browser.features.browser.version_updates_dialog import VersionUpdatesDialog
from mix_browser.features.browser.api import MixBrowserFeatureApplication
from mix_browser.features.browser.asset_preview import (
    DEFAULT_SHP_SHADOW_COLOR,
    EntryPreviewResult,
    GamePaletteCatalogCacheExpiredError,
    PaletteLibraryRule,
    allow_game_palette_catalog_stale_read,
    game_palette_catalog_directory_key,
    game_palette_catalog_is_ready_or_loading,
    load_entry_palette_update,
    load_entry_preview,
    load_game_palette_catalog_snapshot,
    load_path_palette_update,
    load_path_preview,
    mark_game_palette_catalog_scheduled,
    normalize_shp_shadow_color,
    refresh_game_palette_catalog,
)
from mix_browser.features.browser.formatting import format_byte_size
from mix_browser.features.browser.palette_naming_guide import (
    PaletteNamingGuideDialog,
)
from mix_browser.features.browser.preview_support import PreviewSupportDialog
from mix_browser.features.browser.developer_tools import (
    ArtArtReferenceDialog,
    ArtArtReferenceScanResult,
    DeveloperOptionsDialog,
    scan_cached_art_art_references_and_assets,
    search_art_asset_in_roots,
)
from mix_browser.features.browser.entry_table import EntryTable
from mix_browser.features.browser.animation_timing import (
    ANIMATION_LOOP_NONE,
    DEFAULT_ANIMATION_CUSTOM_SPEED_FPS,
    DEFAULT_ANIMATION_FIXED_INTERVAL_MS,
    DEFAULT_ANIMATION_LOOP_ENABLED,
    DEFAULT_ANIMATION_GAME_MODE,
    DEFAULT_ANIMATION_PLAYBACK_MODE,
    DEFAULT_ANIMATION_SPEED_LEVEL,
    MAX_ANIMATION_FIXED_INTERVAL_MS,
    normalize_animation_loop_mode,
    normalize_animation_playback_preferences,
)
from mix_browser.features.browser.file_type_support import (
    CONFIGURABLE_BROWSER_TYPE_FILTERS,
    DEFAULT_VISIBLE_BROWSER_TYPE_FILTERS,
    OTHER_FILE_TYPE_FILTER,
    is_previewable_file,
)
from mix_browser.features.browser.recursive_search import (
    ArchivePageLocation,
    DirectoryPageLocation,
    SearchHit,
    SearchOutcome,
    SearchRoot,
    search_from_root,
)
from mix_browser.features.browser.search_dialog import SearchResultsDialog
from mix_browser.features.browser.shp_frame_export import (
    selected_shp_frame_numbers_for_result,
)
from mix_browser.features.browser.shp_frame_export_dialog import (
    ShpFrameExportDialog,
)
from mix_browser.features.browser.shp_frame_export_preferences import (
    SHP_FRAME_EXPORT_PREFERENCE_PREFIX,
)
from mix_browser.features.browser.temporary_files import (
    TemporaryFileCleanupResult,
    clean_temporary_files,
    count_temporary_files,
)
from mix_browser.features.browser.temporary_files_preferences import (
    TemporaryFilesSettingsPage,
)
from mix_browser.features.logging.preferences import LoggingSettingsPage
from mix_browser.features.system_integration.api import SystemIntegrationApplication
from mix_browser.features.system_integration.settings import (
    SHOW_BASIC_OPERATION_DIALOG_ONLY_ON_ISSUES_KEY,
)
from mix_browser.features.system_integration.open_with_dialog import (
    cleanup_container_association_probe_result,
    consume_container_association_probe_result,
    create_container_association_probe,
)
from mix_browser.features.system_integration.preferences import (
    ContainerDefaultHandlerDialog,
    SystemIntegrationSettingsPage,
)
from mix_browser.features.browser.external_open import (
    ExtractedEntry,
    extract_entries_for_drag,
    extract_entry_to_temporary_file,
    hash_file,
    load_archive_chain,
    prepare_search_hit_targets,
    reload_archive_indexes,
)
from mix_browser.features.browser.system_icons import browser_entry_icon
from mix_browser.features.browser.table_model import MixEntryTableModel
from mix_browser.shared.task_progress_dialog import (
    ProgressMode,
    TaskProgressController,
    TaskCancellationToken,
    TaskProgressDialog,
)
from mix_browser.shared.window_overlay import WindowDimOverlayLease
from mix_browser.shared.button_style import (
    ApplicationDialogButtonBox as QDialogButtonBox,
    ApplicationPushButton as QPushButton,
    ApplicationToolButton as QToolButton,
)
from mix_browser.shared.connected_tabs import (
    ConnectedTabDialogSizeHintMixin,
    ConnectedTabHeightController,
    ConnectedTabWidget,
    DYNAMIC_TAB_DIALOG_MAXIMUM_HEIGHT,
)
from mix_browser.shared.scrollbar import install_shape_aware_scrollbars
from mix_browser.shared.application_identity import APPLICATION_DISPLAY_NAME
from mix_browser.shared.application_logging import (
    application_log_path,
    load_application_logging_preferences,
    set_application_logging_preferences,
)
from mix_browser.shared.application_errors import ApplicationApiError
from mix_browser.shared.application_settings import (
    PREVIEW_BACKGROUND_CUSTOM_COLOR_KEY,
    SHP_SEGMENTS_DISABLE_DROPDOWN_WHEEL_KEY,
    SHP_SEGMENTS_PRESETS_EXEMPT_FROM_MULTI_SELECT_KEY,
    application_directory,
    user_data_directory,
)
from mix_browser.shared.application_style import (
    DEFAULT_WORKSPACE_PANEL_BACKGROUND_COLOR,
)
from mix_browser.shared.user_preferences import (
    UserPreferenceDefinition,
    UserPreferenceRegistry,
    UserPreferenceSettings,
)
from mix_browser.shared.file_operations import replace_path_with_staged_sibling
from mix_browser.shared.popup_controls import (
    RoundedComboBox,
    RoundedMenu,
    forward_wheel_event_to_parent,
)
from mix_browser.shared.table_row_delegate import ApplicationTableRowDelegate
from mix_browser.shared.checkable_selection import (
    checkable_selection_interaction_group,
    register_checkable_selection_interaction,
)
from mix_browser.shared.interaction_help import (
    InteractionHelpButton,
    InteractionHelpCatalog,
)
from mix_browser.shared.question_dialog import YesNoQuestionDialog
from mix_browser.shared.mix_name_controls import add_mix_name_template_controls
from mix_browser.shared.section_group import create_section_group
from mix_browser.shared.versioning import format_display_version
from mix_browser.shared.window_placement import center_window_on_available_screen
from mix_browser.shared.window_chrome import (
    ApplicationDialog as QDialog,
    ApplicationColorDialog,
    ApplicationMessageBox as QMessageBox,
    FramelessTitleBar,
    FramelessWindowResizeController,
)

if TYPE_CHECKING:
    from mix_browser.features.browser.entry_preview import EntryPreviewPane
    from mix_browser.features.browser.voxel_renderer import VoxelRendererResources


_TAB_CLOSE_ICON_DIR = Path(__file__).resolve().parents[2] / "data" / "icons"
_WINDOW_CONTROL_ICON_DIR = _TAB_CLOSE_ICON_DIR
_DWM_WINDOW_CORNER_PREFERENCE = 33
_DWM_CORNER_ROUND = 2
_WINDOW_OVERLAY_CORNER_RADIUS = 9
_BREADCRUMB_BAR_HEIGHT = 31
_BREADCRUMB_SEGMENT_HEIGHT = 26
# @arch mix-browser.entry-preview-factory utility | en: Creates the preview widget on the UI thread | zh: 在 UI 线程创建预览控件
def _create_entry_preview(
    parent: QWidget,
    renderer_resources: VoxelRendererResources | None = None,
    interaction_help: InteractionHelpCatalog | None = None,
    palette_use_categories_enabled: bool = True,
    voxel_view_mode: str = "oblique",
    progress_controller: TaskProgressController | None = None,
    task_executor: Executor | None = None,
) -> EntryPreviewPane:
    from mix_browser.features.browser.entry_preview import EntryPreviewPane

    return EntryPreviewPane(
        parent,
        renderer_resources=renderer_resources,
        interaction_help=interaction_help,
        palette_use_categories_enabled=palette_use_categories_enabled,
        voxel_view_mode=voxel_view_mode,
        progress_controller=progress_controller,
        task_executor=task_executor,
    )


# @arch mix-browser.pane-status-regions component | en: Places each persistent status strip inside its table or preview pane | zh: 将持久状态栏放入各自的表格或预览 pane
class _BrowserPaneStatusRegions:
    def __init__(
        self,
        parent: QWidget,
        entry_table: QWidget,
        preview: QWidget,
    ) -> None:
        self.table_pane = QWidget(parent)
        self.table_pane.setObjectName("BrowserTablePane")
        table_layout = QVBoxLayout(self.table_pane)
        table_layout.setContentsMargins(0, 0, 0, 0)
        table_layout.setSpacing(0)
        table_layout.addWidget(entry_table, 1)

        self.item_count_label = QLabel(self.table_pane)
        self.item_count_label.setAlignment(
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        )
        self.table_status_bar = QWidget(self.table_pane)
        self.table_status_bar.setObjectName("BrowserTableStatusBar")
        self.table_status_bar.setAttribute(
            Qt.WidgetAttribute.WA_StyledBackground,
            True,
        )
        table_status_layout = QHBoxLayout(self.table_status_bar)
        table_status_layout.setContentsMargins(0, 0, 0, 0)
        table_status_layout.addWidget(self.item_count_label, 1)
        table_layout.addWidget(self.table_status_bar)

        self.preview_pane = QWidget(parent)
        self.preview_pane.setObjectName("BrowserPreviewPane")
        preview_layout = QVBoxLayout(self.preview_pane)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        preview_layout.setSpacing(0)
        preview_layout.addWidget(preview, 1)

        self.preview_status_bar = QWidget(self.preview_pane)
        self.preview_status_bar.setObjectName("BrowserPreviewStatusBar")
        self.preview_status_bar.setAttribute(
            Qt.WidgetAttribute.WA_StyledBackground,
            True,
        )
        preview_status_layout = QHBoxLayout(self.preview_status_bar)
        preview_status_layout.setContentsMargins(0, 0, 4, 0)
        preview_status_layout.setSpacing(6)

        self.preview_status_label = QLabel(
            parent.tr("Select an entry"),
            self.preview_status_bar,
        )
        self.preview_status_label.setAlignment(
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        )
        self.preview_status_label.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Preferred,
        )
        preview_status_layout.addWidget(self.preview_status_label, 1)

        self.encoding_label = QLabel(
            parent.tr("Encoding"),
            self.preview_status_bar,
        )
        preview_status_layout.addWidget(self.encoding_label)
        self.encoding_combo = RoundedComboBox(self.preview_status_bar)
        for label, encoding in (
            ("ANSI", "ansi"),
            ("UTF-8", "utf-8"),
            ("UTF-16 LE", "utf-16-le"),
            ("UTF-16 BE", "utf-16-be"),
            ("Windows-1252", "cp1252"),
            ("GBK", "gbk"),
            ("Shift-JIS", "cp932"),
            ("ISO-8859-1", "latin-1"),
        ):
            self.encoding_combo.addItem(label, encoding)
        self.encoding_combo.setCurrentIndex(0)
        self.encoding_label.hide()
        self.encoding_combo.hide()
        preview_status_layout.addWidget(self.encoding_combo)
        preview_layout.addWidget(self.preview_status_bar)

        status_height = max(
            self.item_count_label.sizeHint().height(),
            self.preview_status_label.sizeHint().height(),
            self.encoding_combo.sizeHint().height(),
        )
        self.table_status_bar.setFixedHeight(status_height)
        self.preview_status_bar.setFixedHeight(status_height)

    def set_visible(self, visible: bool) -> None:
        self.table_status_bar.setVisible(visible)
        self.preview_status_bar.setVisible(visible)


def _remove_stale_clipboard_exports(
    roots: tuple[Path, ...],
    cancellation: Event,
) -> None:
    for root in roots:
        if cancellation.is_set():
            return
        shutil.rmtree(root, ignore_errors=True)


class _BrowserBreadcrumbBar(QWidget):  # @arch mix-browser.browser-tab-boundary component | en: Draws the tab separator with a gap beneath the active tab | zh: 绘制标签分隔线，并在激活标签下方留出连接间隙

    def __init__(self, tabs: QTabWidget | None, parent: QWidget) -> None:
        super().__init__(parent)
        self._tabs = tabs
        if tabs is not None:
            tabs.currentChanged.connect(self._refresh_boundary)
            tabs.tabBar().tabMoved.connect(self._refresh_boundary)

    def _refresh_boundary(self, *_args: object) -> None:
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self.width() <= 0 or self.height() <= 0:
            return

        painter = QPainter(self)
        painter.setPen(QColor("#d7dfe6"))

        gap_left: int | None = None
        gap_right: int | None = None
        raw_gap_left: int | None = None
        raw_gap_right: int | None = None
        if self._tabs is not None and self._tabs.currentIndex() >= 0:
            tab_bar = self._tabs.tabBar()
            tab_rect = tab_bar.tabRect(self._tabs.currentIndex())
            tab_left = tab_bar.mapToGlobal(
                QPoint(tab_rect.left(), tab_rect.top())
            ).x()
            boundary_left = self.mapToGlobal(QPoint(0, 0)).x()
            raw_gap_left = tab_left - boundary_left
            raw_gap_right = raw_gap_left + tab_rect.width()
            gap_left = max(0, min(self.width(), raw_gap_left))
            gap_right = max(
                gap_left,
                min(self.width(), raw_gap_right),
            )

        if gap_left is None or gap_right is None:
            painter.drawLine(0, 0, self.width() - 1, 0)
        else:
            if gap_left > 0:
                painter.drawLine(0, 0, gap_left, 0)
            elif raw_gap_left == 0:
                painter.drawPoint(0, 0)
            if gap_right < self.width():
                painter.drawLine(gap_right - 1, 0, self.width() - 1, 0)
            elif raw_gap_right == self.width():
                painter.drawPoint(self.width() - 1, 0)
        painter.drawLine(
            0,
            self.height() - 1,
            self.width() - 1,
            self.height() - 1,
        )


class MixArchivePage(QWidget):
    navigate_requested = Signal(str)
    preview_requested = Signal(object)
    preview_state_changed = Signal()
    filter_state_changed = Signal()
    context_menu_requested = Signal(object)
    drag_requested = Signal()
    drag_cancelled = Signal()

    def __init__(
        self,
        archive: MixArchiveIndex,
        page_key: str,
        display_title: str,
        ancestors: tuple[tuple[str, str], ...] = (),
        location_text: str | None = None,
        parent: QWidget | None = None,
        preview: EntryPreviewPane | None = None,
        renderer_resources: VoxelRendererResources | None = None,
        interaction_help: InteractionHelpCatalog | None = None,
        palette_use_categories_enabled: bool = True,
        voxel_view_mode: str = "oblique",
        progress_controller: TaskProgressController | None = None,
        task_executor: Executor | None = None,
    ) -> None:
        super().__init__(parent)
        self.archive = archive
        self.path_key = page_key
        self.display_title = display_title
        self.ancestors = ancestors
        self.location_text = location_text or str(archive.path)
        self._ancestor_buttons: dict[str, QToolButton] = {}

        self.entry_table = EntryTable(
            MixEntryTableModel(archive.entries),
            self,
            interaction_help=interaction_help,
        )
        self.entry_table.filter_changed.connect(self.filter_state_changed.emit)
        self.table = self.entry_table.table
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.entry_table.context_menu_requested.connect(self.context_menu_requested.emit)
        self.entry_table.drag_requested.connect(self.drag_requested.emit)
        self.entry_table.drag_cancelled.connect(self.drag_cancelled.emit)
        self._row_delegate = ApplicationTableRowDelegate(self.table)
        self.table.setItemDelegate(self._row_delegate)
        self.table.selectionModel().currentChanged.connect(self._on_current_entry_changed)
        self._preview_request_id: int | None = None
        self._preview_entry: MixEntry | None = None
        self._preview_result: EntryPreviewResult | None = None
        self._preview_encoding = "ansi"
        self._preview_line_endings = "Unknown"
        self._preview_pending = False

        self.preview = (
            preview
            if preview is not None
            else _create_entry_preview(
                self,
                renderer_resources,
                interaction_help,
                palette_use_categories_enabled,
                voxel_view_mode,
                progress_controller,
                task_executor,
            )
        )
        self.status_regions = _BrowserPaneStatusRegions(
            self,
            self.entry_table,
            self.preview,
        )
        self.content_splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.content_splitter.setChildrenCollapsible(False)
        self.content_splitter.addWidget(self.status_regions.table_pane)
        self.content_splitter.addWidget(self.status_regions.preview_pane)
        if preview is not None:
            # Create VLC's native child only after the preview has its final parent.
            self.preview.prepare_video_surface()
        self.preview.show()
        self.content_splitter.setStretchFactor(0, 3)
        self.content_splitter.setStretchFactor(1, 2)
        self.content_splitter.setSizes([640, 384])

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        tabs = parent if isinstance(parent, QTabWidget) else None
        self.breadcrumb_bar = _BrowserBreadcrumbBar(tabs, self)
        self.breadcrumb_bar.setFixedHeight(_BREADCRUMB_BAR_HEIGHT)
        breadcrumb_layout = QHBoxLayout(self.breadcrumb_bar)
        self._breadcrumb_layout = breadcrumb_layout
        breadcrumb_layout.setContentsMargins(8, 0, 8, 0)
        breadcrumb_layout.setSpacing(4)
        self._rebuild_breadcrumbs()
        layout.addWidget(self.breadcrumb_bar)
        layout.addWidget(self.content_splitter, 1)

    def set_navigation_context(
        self,
        ancestors: tuple[tuple[str, str], ...],
        location_text: str | None = None,
    ) -> None:
        if self.ancestors == ancestors and (
            location_text is None or self.location_text == location_text
        ):
            return
        self.ancestors = ancestors
        if location_text is not None:
            self.location_text = location_text
        self._rebuild_breadcrumbs()

    def _rebuild_breadcrumbs(self) -> None:
        while self._breadcrumb_layout.count():
            item = self._breadcrumb_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._ancestor_buttons.clear()
        for ancestor_key, ancestor_title in self.ancestors:
            button = QToolButton(self.breadcrumb_bar)
            button.setObjectName("BreadcrumbButton")
            button.setText(ancestor_title)
            button.setAutoRaise(True)
            button.setFixedHeight(_BREADCRUMB_SEGMENT_HEIGHT)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            button.clicked.connect(
                lambda _checked=False, key=ancestor_key: self.navigate_requested.emit(key)
            )
            self._ancestor_buttons[ancestor_key] = button
            self._breadcrumb_layout.addWidget(button)
            separator = QLabel(self.tr(">"), self.breadcrumb_bar)
            separator.setObjectName("BreadcrumbSeparator")
            separator.setFixedHeight(_BREADCRUMB_SEGMENT_HEIGHT)
            self._breadcrumb_layout.addWidget(separator)
        current = QToolButton(self.breadcrumb_bar)
        current.setObjectName("BreadcrumbButton")
        current.setProperty("breadcrumbCurrent", True)
        current.setText(self.display_title)
        current.setAutoRaise(True)
        current.setFixedHeight(_BREADCRUMB_SEGMENT_HEIGHT)
        current.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        current.setEnabled(False)
        self._breadcrumb_layout.addWidget(current)
        self._breadcrumb_layout.addStretch(1)
        self.breadcrumb_bar.setVisible(True)

    def _on_current_entry_changed(self, current: QModelIndex, _previous: QModelIndex) -> None:
        model = self.entry_table.source_model
        source_index = current
        entry = (
            model.entry_at(source_index.row())
            if source_index.isValid() and isinstance(model, MixEntryTableModel)
            else None
        )
        self.preview_requested.emit(entry)

    @property
    def preview_entry(self) -> MixEntry | None:
        return self._preview_entry

    @property
    def preview_result(self) -> EntryPreviewResult | None:
        return self._preview_result

    def current_entry(self) -> MixEntry | None:
        current = self.table.currentIndex()
        model = self.entry_table.source_model
        if not current.isValid() or not isinstance(model, MixEntryTableModel):
            return None
        return model.entry_at(current.row())

    def show_preview_loading(self, request_id: int, entry: MixEntry) -> None:
        self._preview_request_id = request_id
        self._preview_entry = entry
        self._preview_result = None
        self._preview_encoding = "ansi"
        self._preview_line_endings = "Unknown"
        self._preview_pending = True
        self.preview.show_loading()
        self.preview_state_changed.emit()

    def show_preview_result(self, request_id: int, result: EntryPreviewResult) -> None:
        if request_id != self._preview_request_id:
            return
        self._preview_result = result
        document = result.document
        self._preview_encoding = document.detected_encoding if document is not None else "ansi"
        self._preview_pending = False
        entry = self._preview_entry
        if isinstance(entry, MixEntry):
            self.preview.set_preview_object_name(
                entry.name or f"{entry.file_id:08X}.shp"
            )
        decoded = self.preview.show_result(result, self._preview_encoding)
        self._preview_line_endings = decoded.line_endings if decoded is not None else "Unknown"
        self.preview_state_changed.emit()

    def update_preview_palette_result(
        self,
        expected_result: EntryPreviewResult,
        result: EntryPreviewResult,
    ) -> bool:
        if self._preview_result is not expected_result:
            return False
        if not self.preview.update_palette_sources(result):
            return False
        self._preview_result = result
        self.preview_state_changed.emit()
        return True

    def clear_preview(self) -> None:
        self._preview_request_id = None
        self._preview_entry = None
        self._preview_result = None
        self._preview_encoding = "ansi"
        self._preview_line_endings = "Unknown"
        self._preview_pending = False
        self.preview.set_preview_object_name("")
        self.preview.show_empty()
        self.preview_state_changed.emit()

    def replace_archive(self, archive: MixArchiveIndex) -> None:
        self.preview_requested.emit(None)
        self.archive = archive
        model = self.entry_table.source_model
        if isinstance(model, MixEntryTableModel):
            selection = self.table.selectionModel()
            was_blocked = selection.blockSignals(True)
            model.replace_entries(archive.entries)
            selection.blockSignals(was_blocked)
        self.clear_preview()

    @property
    def preview_encoding(self) -> str:
        return self._preview_encoding

    @property
    def preview_encoding_enabled(self) -> bool:
        return (
            self._preview_result is not None
            and self._preview_result.document is not None
            and bool(self._preview_result.document.data)
        )

    @property
    def preview_status_text(self) -> str:
        entry = self._preview_entry
        if entry is None:
            return self.tr("Select an entry")
        name = entry.name or f"Unknown (0x{entry.file_id:08X})"
        parts = [name, self.tr(entry.file_type or "Unknown"), format_byte_size(entry.size)]
        if self._preview_pending:
            parts.append(self.tr("Loading preview..."))
        elif self._preview_result is not None:
            if self._preview_line_endings != "Unknown":
                parts.append(self.tr("EOL: {0}").format(self._preview_line_endings))
            elif self._preview_result.kind == "message":
                parts.append(self.tr("Preview unavailable"))
            if self._preview_result.document is not None and self._preview_result.document.truncated:
                parts.append(self.tr("Partial preview"))
            parts.extend(self.tr(detail) for detail in self._preview_result.details)
        return " | ".join(parts)

    def set_preview_encoding(self, encoding: str) -> None:
        result = self._preview_result
        document = result.document if result is not None else None
        if document is None or not document.data or encoding == self._preview_encoding:
            return
        self._preview_encoding = encoding
        decoded = self.preview.show_document(document, encoding)
        self._preview_line_endings = decoded.line_endings
        self.preview_state_changed.emit()

    def set_available_ancestor_keys(self, available_keys: set[str]) -> None:
        for key, button in self._ancestor_buttons.items():
            button.setEnabled(key in available_keys)

class DirectoryBrowserPage(QWidget):
    navigate_requested = Signal(str)
    preview_requested = Signal(object)
    preview_state_changed = Signal()
    filter_state_changed = Signal()
    context_menu_requested = Signal(object)
    drag_requested = Signal()
    drag_cancelled = Signal()

    def __init__(
        self,
        directory: Path,
        page_key: str,
        display_title: str,
        ancestors: tuple[tuple[str, str], ...] = (),
        parent: QWidget | None = None,
        preview: EntryPreviewPane | None = None,
        renderer_resources: VoxelRendererResources | None = None,
        interaction_help: InteractionHelpCatalog | None = None,
        palette_use_categories_enabled: bool = True,
        voxel_view_mode: str = "oblique",
        progress_controller: TaskProgressController | None = None,
        task_executor: Executor | None = None,
    ) -> None:
        super().__init__(parent)
        self.directory = directory
        self.path_key = page_key
        self.display_title = display_title
        self.ancestors = ancestors
        self.location_text = str(directory)
        self._ancestor_buttons: dict[str, QToolButton] = {}
        self._directory_loading = True
        self._directory_error: str | None = None
        self._preview_request_id: int | None = None
        self._preview_entry: DirectoryEntry | None = None
        self._preview_result: EntryPreviewResult | None = None
        self._preview_encoding = "ansi"
        self._preview_line_endings = "Unknown"
        self._preview_pending = False

        self.entry_table = EntryTable(
            DirectoryEntryTableModel(parent=self),
            self,
            interaction_help=interaction_help,
        )
        self.entry_table.filter_changed.connect(self.filter_state_changed.emit)
        self.table = self.entry_table.table
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.entry_table.context_menu_requested.connect(self.context_menu_requested.emit)
        self.entry_table.drag_requested.connect(self.drag_requested.emit)
        self.entry_table.drag_cancelled.connect(self.drag_cancelled.emit)
        self._row_delegate = ApplicationTableRowDelegate(self.table)
        self.table.setItemDelegate(self._row_delegate)
        self.table.selectionModel().currentChanged.connect(self._on_current_entry_changed)

        self.preview = (
            preview
            if preview is not None
            else _create_entry_preview(
                self,
                renderer_resources,
                interaction_help,
                palette_use_categories_enabled,
                voxel_view_mode,
                progress_controller,
                task_executor,
            )
        )
        self.status_regions = _BrowserPaneStatusRegions(
            self,
            self.entry_table,
            self.preview,
        )
        self.content_splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.content_splitter.setChildrenCollapsible(False)
        self.content_splitter.addWidget(self.status_regions.table_pane)
        self.content_splitter.addWidget(self.status_regions.preview_pane)
        if preview is not None:
            # Create VLC's native child only after the preview has its final parent.
            self.preview.prepare_video_surface()
        self.preview.show()
        self.content_splitter.setStretchFactor(0, 3)
        self.content_splitter.setStretchFactor(1, 2)
        self.content_splitter.setSizes([640, 384])

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        tabs = parent if isinstance(parent, QTabWidget) else None
        self.breadcrumb_bar = _BrowserBreadcrumbBar(tabs, self)
        self.breadcrumb_bar.setFixedHeight(_BREADCRUMB_BAR_HEIGHT)
        breadcrumb_layout = QHBoxLayout(self.breadcrumb_bar)
        self._breadcrumb_layout = breadcrumb_layout
        breadcrumb_layout.setContentsMargins(8, 0, 8, 0)
        breadcrumb_layout.setSpacing(4)
        self._rebuild_breadcrumbs()
        layout.addWidget(self.breadcrumb_bar)
        layout.addWidget(self.content_splitter, 1)

    def set_navigation_context(
        self,
        ancestors: tuple[tuple[str, str], ...],
    ) -> None:
        if self.ancestors == ancestors:
            return
        self.ancestors = ancestors
        self._rebuild_breadcrumbs()

    def _rebuild_breadcrumbs(self) -> None:
        while self._breadcrumb_layout.count():
            item = self._breadcrumb_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._ancestor_buttons.clear()
        for ancestor_key, ancestor_title in self.ancestors:
            button = QToolButton(self.breadcrumb_bar)
            button.setObjectName("BreadcrumbButton")
            button.setText(ancestor_title)
            button.setAutoRaise(True)
            button.setFixedHeight(_BREADCRUMB_SEGMENT_HEIGHT)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            button.clicked.connect(
                lambda _checked=False, key=ancestor_key: self.navigate_requested.emit(key)
            )
            self._ancestor_buttons[ancestor_key] = button
            self._breadcrumb_layout.addWidget(button)
            separator = QLabel(self.tr(">"), self.breadcrumb_bar)
            separator.setObjectName("BreadcrumbSeparator")
            separator.setFixedHeight(_BREADCRUMB_SEGMENT_HEIGHT)
            self._breadcrumb_layout.addWidget(separator)
        current = QToolButton(self.breadcrumb_bar)
        current.setObjectName("BreadcrumbButton")
        current.setProperty("breadcrumbCurrent", True)
        current.setText(self.display_title)
        current.setAutoRaise(True)
        current.setFixedHeight(_BREADCRUMB_SEGMENT_HEIGHT)
        current.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        current.setEnabled(False)
        self._breadcrumb_layout.addWidget(current)
        self._breadcrumb_layout.addStretch(1)
        self.breadcrumb_bar.setVisible(True)

    def show_directory_result(self, entries: tuple[DirectoryEntry, ...], error: str = "") -> None:
        self._directory_loading = False
        self._directory_error = error or None
        model = self.entry_table.source_model
        if isinstance(model, DirectoryEntryTableModel):
            model.replace_entries(entries)
        self.preview_state_changed.emit()

    def _on_current_entry_changed(self, current: QModelIndex, _previous: QModelIndex) -> None:
        source_index = current
        model = self.entry_table.source_model
        entry = (
            model.entry_at(source_index.row())
            if source_index.isValid() and isinstance(model, DirectoryEntryTableModel)
            else None
        )
        self.preview_requested.emit(entry)

    @property
    def preview_entry(self) -> DirectoryEntry | None:
        return self._preview_entry

    @property
    def preview_result(self) -> EntryPreviewResult | None:
        return self._preview_result

    def current_entry(self) -> DirectoryEntry | None:
        current = self.table.currentIndex()
        model = self.entry_table.source_model
        if not current.isValid() or not isinstance(model, DirectoryEntryTableModel):
            return None
        return model.entry_at(current.row())

    def show_preview_loading(self, request_id: int, entry: DirectoryEntry) -> None:
        self._preview_request_id = request_id
        self._preview_entry = entry
        self._preview_result = None
        self._preview_encoding = "ansi"
        self._preview_line_endings = "Unknown"
        self._preview_pending = True
        self.preview.show_loading()
        self.preview_state_changed.emit()

    def show_preview_result(self, request_id: int, result: EntryPreviewResult) -> None:
        if request_id != self._preview_request_id:
            return
        self._preview_result = result
        document = result.document
        self._preview_encoding = document.detected_encoding if document is not None else "ansi"
        self._preview_pending = False
        entry = self._preview_entry
        if isinstance(entry, DirectoryEntry):
            self.preview.set_preview_object_name(entry.path.name)
        decoded = self.preview.show_result(result, self._preview_encoding)
        self._preview_line_endings = decoded.line_endings if decoded is not None else "Unknown"
        self.preview_state_changed.emit()

    def update_preview_palette_result(
        self,
        expected_result: EntryPreviewResult,
        result: EntryPreviewResult,
    ) -> bool:
        if self._preview_result is not expected_result:
            return False
        if not self.preview.update_palette_sources(result):
            return False
        self._preview_result = result
        self.preview_state_changed.emit()
        return True

    def clear_preview(self) -> None:
        self._preview_request_id = None
        self._preview_entry = None
        self._preview_result = None
        self._preview_encoding = "ansi"
        self._preview_line_endings = "Unknown"
        self._preview_pending = False
        self.preview.set_preview_object_name("")
        self.preview.show_empty()
        self.preview_state_changed.emit()

    @property
    def preview_encoding(self) -> str:
        return self._preview_encoding

    @property
    def preview_encoding_enabled(self) -> bool:
        return (
            self._preview_result is not None
            and self._preview_result.document is not None
            and bool(self._preview_result.document.data)
        )

    @property
    def preview_status_text(self) -> str:
        if self._directory_loading:
            return self.tr("Loading folder...")
        if self._directory_error:
            return self.tr("Unable to read folder: {0}").format(self._directory_error)
        entry = self._preview_entry
        if entry is None:
            return self.tr("Select an entry")
        parts = [entry.path.name, self.tr(entry.file_type), format_byte_size(entry.size)]
        if self._preview_pending:
            parts.append(self.tr("Loading preview..."))
        elif self._preview_result is not None:
            if self._preview_line_endings != "Unknown":
                parts.append(self.tr("EOL: {0}").format(self._preview_line_endings))
            elif self._preview_result.kind == "message":
                parts.append(self.tr("Preview unavailable"))
            if self._preview_result.document is not None and self._preview_result.document.truncated:
                parts.append(self.tr("Partial preview"))
            parts.extend(self.tr(detail) for detail in self._preview_result.details)
        return " | ".join(parts)

    def set_preview_encoding(self, encoding: str) -> None:
        result = self._preview_result
        document = result.document if result is not None else None
        if document is None or not document.data or encoding == self._preview_encoding:
            return
        self._preview_encoding = encoding
        decoded = self.preview.show_document(document, encoding)
        self._preview_line_endings = decoded.line_endings
        self.preview_state_changed.emit()

    def set_available_ancestor_keys(self, available_keys: set[str]) -> None:
        for key, button in self._ancestor_buttons.items():
            button.setEnabled(key in available_keys)

class _ArchiveOpenSignals(QObject):
    completed = Signal(str, object, str)


class _EntryPreviewSignals(QObject):
    completed = Signal(int, object, str)
    palette_completed = Signal(int, object, str)
    game_config_completed = Signal(object, object, object, str, str, int)


class _DirectorySignals(QObject):
    completed = Signal(str, object, object, str)


class _SearchSignals(QObject):
    completed = Signal(object, object, object, str)


class _DeveloperToolsSignals(QObject):
    art_references_completed = Signal(object, object, str)
    asset_navigation_completed = Signal(object, object, str)


@dataclass
class _SearchResultStream:
    hits: SimpleQueue
    timer: QTimer


class _SearchDragSignals(QObject):
    completed = Signal(object, object, object, str)


class _PaletteCatalogSignals(QObject):
    snapshot_completed = Signal(object, object, str)
    snapshot_cache_check_completed = Signal(object)
    snapshot_loading_started = Signal(object)
    completed = Signal(object, object, object, object, str)


class _CommunityNameDatabaseSignals(QObject):
    progress = Signal(object, int, int)
    completed = Signal(object, object, object, str)
    download_confirmation_size_completed = Signal(object, object, str)


class _ExternalOpenSignals(QObject):
    progress = Signal(int, int, int)
    completed = Signal(int, object, str)
    file_hash_completed = Signal(str, object, str)


class _TemporaryFilesSignals(QObject):
    count_completed = Signal(object, object, str)
    cleanup_completed = Signal(object, object, str)


class _DragExportSignals(QObject):
    completed = Signal(str, object, object, str)


class _ClipboardExportSignals(QObject):
    completed = Signal(str, object, object, str)


@dataclass(frozen=True)
class _PendingDragExport:
    temporary_root: Path
    cancellation: Event


@dataclass
class _ExternalProgressTask:
    kind: str
    display_name: str
    dialog: TaskProgressDialog
    cancellation: TaskCancellationToken
    future: Future | None = None
    modified_path: str | None = None
    page_key: str | None = None
    archive: MixArchiveIndex | None = None
    entry: MixEntry | None = None
    cleanup_root: Path | None = None
    target_parent_entry_ids: tuple[int, ...] = ()
    affected_entry_ids: tuple[int, ...] = ()
    close_page_prefixes: tuple[str, ...] = ()
    directory_keys: tuple[str, ...] = ()
    directory_operation: str | None = None
    save_root_key: str | None = None
    save_source_path: Path | None = None
    save_destination_path: Path | None = None
    save_remove_source: bool = False


@dataclass(frozen=True)
class _MixClipboard:
    archive_path: Path
    parent_entry_ids: tuple[int, ...]
    entry_ids: tuple[int, ...]
    exported_paths: tuple[Path, ...]


@dataclass(frozen=True)
class _AddedFilesResult:
    destination: str
    added_names: tuple[str, ...]
    replaced_names: tuple[str, ...]
    archive_signature: tuple[int, int] | None = None
    refreshed_archives: dict[str, MixArchiveIndex] | None = None
    refresh_error: str | None = None


@dataclass(frozen=True)
class _EditedEntriesResult:
    destination: str
    archive_signature: tuple[int, int]
    removed_names: tuple[str, ...]
    renamed_names: tuple[str, ...]
    copied_names: tuple[str, ...]
    refreshed_archives: dict[str, MixArchiveIndex]
    refresh_error: str | None = None
    added_names: tuple[str, ...] = ()
    created_mix_action: str | None = None
    created_mix_item_count: int = 0


@dataclass
class _TrackedExternalFile:
    archive: MixArchiveIndex
    entry: MixEntry
    page_key: str
    display_name: str
    path: Path
    original_hash: str
    current_hash: str
    archive_signature: tuple[int, int]
    file_signature: tuple[int, int]
    dismissed_hash: str | None = None


@dataclass(frozen=True)
class _WriteBackResult:
    archive_signature: tuple[int, int]
    refreshed_archives: dict[str, MixArchiveIndex]
    refresh_error: str | None = None


# @arch mix-browser.save-mix-archive-copy utility | en: Copies an open MIX archive to a selected path with cancellation and atomic replacement | zh: 支持取消并原子替换地将打开的 MIX 归档复制到用户选择的位置
def _save_mix_archive_copy(
    source_path: Path,
    destination_path: Path,
    expected_signature: tuple[int, int],
    overwrite: bool,
    progress: Callable[[int, int], None],
    cancellation_requested: Callable[[], bool],
) -> tuple[int, int]:
    source_path = source_path.resolve()
    destination_path = destination_path.expanduser().resolve()
    if source_path == destination_path:
        raise ValueError("The save destination must differ from the runtime archive path.")
    before = source_path.stat()
    before_signature = (before.st_size, before.st_mtime_ns)
    if before_signature != expected_signature:
        raise ExternalFileChangedError("The runtime MIX archive changed before it could be saved.")
    total = before.st_size
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            prefix=".mix-browser-save-",
            suffix=".tmp",
            dir=destination_path.parent,
            delete=False,
        ) as output:
            temporary_path = Path(output.name)
            with source_path.open("rb") as source:
                completed = 0
                progress(completed, total)
                while chunk := source.read(1024 * 1024):
                    if cancellation_requested():
                        raise InterruptedError("MIX archive save cancelled.")
                    output.write(chunk)
                    completed += len(chunk)
                    progress(completed, total)
            output.flush()
            os.fsync(output.fileno())

        after = source_path.stat()
        if (after.st_size, after.st_mtime_ns) != expected_signature:
            raise ExternalFileChangedError("The runtime MIX archive changed while it was being saved.")
        if cancellation_requested():
            raise InterruptedError("MIX archive save cancelled.")
        assert temporary_path is not None
        replace_path_with_staged_sibling(
            temporary_path,
            destination_path,
            overwrite=overwrite,
        )
        temporary_path = None
        saved = destination_path.stat()
        return saved.st_size, saved.st_mtime_ns
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


# @arch mix-browser.add-files-refresh service | en: Adds files to a MIX and refreshes every open view of the root archive | zh: 向 MIX 添加文件并刷新根归档的所有打开视图
def _add_files_to_mix_and_refresh(
    application: MixArchiveApplication,
    loader: MixArchiveLoader,
    root_path: Path,
    archive_entry_ids: tuple[int, ...],
    source_paths: tuple[Path, ...],
    overwrite: bool,
    expected_archive_signature: tuple[int, int],
    reload_targets: tuple[tuple[str, tuple[int, ...]], ...],
    progress: Callable[[int, int], None],
    cancellation_requested: Callable[[], bool],
) -> _AddedFilesResult:
    result = application.add_files(
        root_path,
        source_paths,
        parent_entry_ids=archive_entry_ids,
        overwrite=overwrite,
        expected_archive_signature=expected_archive_signature,
        progress=progress,
        cancellation_requested=cancellation_requested,
    )
    metadata = root_path.stat()
    signature = (metadata.st_size, metadata.st_mtime_ns)
    try:
        refreshed = reload_archive_indexes(loader, root_path, reload_targets)
    except Exception as exc:
        refreshed = {}
        refresh_error = str(exc)
    else:
        refresh_error = None
    return _AddedFilesResult(
        str(result["archive_path"]),
        tuple(str(name) for name in result["added_names"]),
        tuple(str(name) for name in result["replaced_names"]),
        signature,
        refreshed,
        refresh_error,
    )


# @arch mix-browser.edit-entries-refresh service | en: Edits MIX entries and reloads all open views of the root archive | zh: 编辑 MIX 条目并刷新根归档的所有打开视图
def _edit_mix_entries_and_refresh(
    application: MixArchiveApplication,
    loader: MixArchiveLoader,
    root_path: Path,
    target_parent_entry_ids: tuple[int, ...],
    remove_entry_ids: tuple[int, ...],
    rename_entries: dict[int, str] | None,
    source_archive_path: Path | None,
    source_parent_entry_ids: tuple[int, ...],
    copy_entry_ids: tuple[int, ...],
    expected_archive_signature: tuple[int, int] | None,
    reload_targets: tuple[tuple[str, tuple[int, ...]], ...],
    progress: Callable[[int, int], None],
    cancellation_requested: Callable[[], bool],
) -> _EditedEntriesResult:
    result = application.edit_entries(
        root_path,
        parent_entry_ids=target_parent_entry_ids,
        remove_entry_ids=remove_entry_ids,
        rename_entries=rename_entries,
        source_archive_path=source_archive_path,
        source_parent_entry_ids=source_parent_entry_ids,
        copy_entry_ids=copy_entry_ids,
        expected_archive_signature=expected_archive_signature,
        progress=progress,
        cancellation_requested=cancellation_requested,
    )
    metadata = root_path.stat()
    signature = (metadata.st_size, metadata.st_mtime_ns)
    try:
        refreshed = reload_archive_indexes(loader, root_path, reload_targets)
    except Exception as exc:
        refreshed = {}
        refresh_error = str(exc)
    else:
        refresh_error = None
    return _EditedEntriesResult(
        str(result["archive_path"]),
        signature,
        tuple(str(name) for name in result["removed_names"]),
        tuple(str(name) for name in result["renamed_names"]),
        tuple(str(name) for name in result["copied_names"]),
        refreshed,
        refresh_error,
        tuple(str(name) for name in result.get("added_file_names", ())),
    )


# @arch mix-browser.create-nested-mix-and-refresh service | en: Creates a nested MIX from selected entries and refreshes affected open archive views | zh: 将选中条目打包为内嵌 MIX 并刷新相关打开的归档视图
def _create_mix_from_archive_entries_and_refresh(
    application: MixBrowserApplication,
    loader: MixArchiveLoader,
    root_path: Path,
    parent_entry_ids: tuple[int, ...],
    entry_ids: tuple[int, ...],
    name: str,
    move_entries: bool,
    overwrite: bool,
    expected_archive_signature: tuple[int, int],
    reload_targets: tuple[tuple[str, tuple[int, ...]], ...],
    progress: Callable[[int, int], None],
    cancellation_requested: Callable[[], bool],
) -> _EditedEntriesResult:
    result = application.create_mix_from_archive_entries(
        root_path,
        name,
        entry_ids,
        parent_entry_ids=parent_entry_ids,
        move_entries=move_entries,
        overwrite=overwrite,
        expected_archive_signature=expected_archive_signature,
        progress=progress,
        cancellation_requested=cancellation_requested,
    )
    metadata = root_path.stat()
    signature = (metadata.st_size, metadata.st_mtime_ns)
    try:
        refreshed = reload_archive_indexes(loader, root_path, reload_targets)
    except Exception as exc:
        refreshed = {}
        refresh_error = str(exc)
    else:
        refresh_error = None
    return _EditedEntriesResult(
        str(result["archive_path"]),
        signature,
        tuple(str(item) for item in result["removed_names"]),
        (),
        (),
        refreshed,
        refresh_error,
        tuple(str(item) for item in result["added_names"]),
        "move" if move_entries else "copy",
        len(entry_ids),
    )


# @arch mix-browser.add-directory-files service | en: Adds local files to a directory through the browser application API | zh: 通过浏览器应用 API 将本地文件加入目录
def _add_files_to_directory(
    application: MixBrowserFeatureApplication,
    directory: Path,
    source_paths: tuple[Path, ...],
    overwrite: bool,
    approved_overwrites: frozenset[str],
    progress: Callable[[int, int], None],
    cancellation_requested: Callable[[], bool],
) -> _AddedFilesResult:
    result = application.add_files_to_directory(
        directory,
        source_paths,
        overwrite=overwrite,
        approved_overwrites=approved_overwrites,
        progress=progress,
        cancellation_requested=cancellation_requested,
    )
    return _AddedFilesResult(
        str(result["directory"]),
        tuple(str(name) for name in result["added_names"]),
        tuple(str(name) for name in result["overwritten_names"]),
    )


# @arch mix-browser.drop-action-dialog component | en: Presents open and add actions for dropped files with destination and overwrite details | zh: 显示拖入文件的打开与添加操作、目标位置和覆盖信息
class DropActionDialog(QDialog):
    def __init__(
        self,
        paths: tuple[Path, ...],
        *,
        destination: str,
        overwrite_names: tuple[str, ...],
        open_enabled: bool,
        add_enabled: bool,
        add_label: str,
        add_disabled_reason: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Dropped Items"))
        self.setMinimumWidth(520)
        self.action: str | None = None

        shown_paths = [str(path) for path in paths[:8]]
        if len(paths) > len(shown_paths):
            shown_paths.append(self.tr("and {0} more").format(len(paths) - len(shown_paths)))
        details = QLabel(
            self.tr("Dropped items:\n{0}").format("\n".join(shown_paths)),
            self,
        )
        details.setWordWrap(True)
        destination_label = QLabel(
            self.tr('Add destination:\n{0}').format(
                destination or self.tr("No active destination")
            ),
            self,
        )
        destination_label.setWordWrap(True)
        if overwrite_names:
            overwrite_text = self.tr("Existing items to replace:\n{0}").format(
                "\n".join(overwrite_names)
            )
        else:
            overwrite_text = self.tr(
                "No existing items with matching names or MIX IDs were found."
            )
        overwrite_label = QLabel(overwrite_text, self)
        overwrite_label.setWordWrap(True)
        open_help = QLabel(
            self.tr("Open folders and MIX archives in tabs; open other files with their default application."),
            self,
        )
        open_help.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.addWidget(details)
        layout.addWidget(destination_label)
        layout.addWidget(overwrite_label)
        layout.addWidget(open_help)
        if not add_enabled and add_disabled_reason:
            reason = QLabel(self.tr(add_disabled_reason), self)
            reason.setWordWrap(True)
            layout.addWidget(reason)

        buttons = QDialogButtonBox(self)
        self.open_button = buttons.addButton(
            self.tr("Open"),
            QDialogButtonBox.ButtonRole.AcceptRole,
        )
        self.add_button = buttons.addButton(
            self.tr(add_label),
            QDialogButtonBox.ButtonRole.ActionRole,
        )
        self.cancel_button = buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        self.open_button.setEnabled(open_enabled)
        self.add_button.setEnabled(add_enabled)
        self.open_button.clicked.connect(self._choose_open)
        self.add_button.clicked.connect(self._choose_add)
        self.cancel_button.clicked.connect(self.reject)
        layout.addWidget(buttons)

    def _choose_open(self) -> None:
        self.action = "open"
        self.accept()

    def _choose_add(self) -> None:
        self.action = "add"
        self.accept()


# @arch mix-browser.name-validation-indicator component | en: Shows whether a proposed name is valid, available, or conflicting | zh: 显示名称有效性、可用性或冲突状态
class NameValidationIndicator(QLabel):
    _STATE_PRESENTATION = {
        "empty": (
            QT_TRANSLATE_NOOP("NameValidationIndicator", "Enter a name"),
            "#8c959f",
        ),
        "invalid": (
            QT_TRANSLATE_NOOP("NameValidationIndicator", "Invalid name"),
            "#cf222e",
        ),
        "invalid_path": (
            QT_TRANSLATE_NOOP("NameValidationIndicator", "Invalid save path"),
            "#cf222e",
        ),
        "same": (
            QT_TRANSLATE_NOOP(
                "NameValidationIndicator",
                "Choose a different save path",
            ),
            "#cf222e",
        ),
        "conflict": (
            QT_TRANSLATE_NOOP(
                "NameValidationIndicator",
                "Name conflicts with an existing item",
            ),
            "#b45309",
        ),
        "valid": (
            QT_TRANSLATE_NOOP("NameValidationIndicator", "Valid name"),
            "#1a7f37",
        ),
        "available": (
            QT_TRANSLATE_NOOP("NameValidationIndicator", "Name available"),
            "#1a7f37",
        ),
    }

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumWidth(200)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.set_state("empty")

    def set_state(self, state: str) -> None:
        source, color = self._STATE_PRESENTATION.get(
            state,
            self._STATE_PRESENTATION["invalid"],
        )
        self.setText(self.tr(source))
        self.setStyleSheet(f"color: {color}; font-weight: 600;")
        self.setProperty("validationState", state)

    @classmethod
    def color_for_state(cls, state: str) -> str:
        return cls._STATE_PRESENTATION.get(
            state,
            cls._STATE_PRESENTATION["invalid"],
        )[1]


def _set_name_conflict_button_style(button: QPushButton, emphasized: bool) -> None:
    if not emphasized:
        button.setStyleSheet("")
        return
    conflict_color = QColor(NameValidationIndicator.color_for_state("conflict"))
    hover_color = conflict_color.lighter(118).name()
    pressed_color = conflict_color.darker(118).name()
    button.setStyleSheet(
        "QPushButton {"
        f"background-color: {conflict_color.name()}; color: #ffffff; "
        f"border: 1px solid {conflict_color.name()}; font-weight: 600;"
        "}"
        "QPushButton:hover, QPushButton:focus {"
        f"background-color: {hover_color}; border-color: {hover_color};"
        "}"
        "QPushButton:pressed {"
        f"background-color: {pressed_color}; border-color: {pressed_color};"
        "}"
    )


# @arch mix-browser.name-entry-dialog component | en: Collects a name and confirms replacement when it conflicts | zh: 收集名称并在冲突时确认是否替换
class NameEntryDialog(QDialog):
    def __init__(
        self,
        title: str,
        prompt: str,
        initial_name: str,
        name_state: Callable[..., str],
        parent: QWidget | None = None,
        *,
        save_path: Path | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(680 if save_path is not None else 520)
        self._name_state = name_state
        self._save_directory = save_path.parent if save_path is not None else None
        self._save_path_edit: QLineEdit | None = None
        self._save_path_valid = True
        self._updating_name_from_save_path = False
        self.overwrite_confirmed = False
        self._current_name_state = "empty"

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(prompt, self))
        self.name_edit = QLineEdit(initial_name, self)
        self.name_edit.selectAll()
        priority_hint = add_mix_name_template_controls(
            layout,
            self.name_edit,
            include_mix_suffix=Path(initial_name).suffix.casefold() in {".mix", ".mmx", ".yro"},
            quick_fill_label=self.tr("Quick fill:"),
            ra2_button_label=self.tr("RA2: expand30"),
            yr_button_label=self.tr("YR: expandmd30"),
            priority_hint=self.tr(
                "RA2 uses expand##.mix; Yuri's Revenge uses expandmd##.mix. "
                "The engine loads numbered expansion MIX archives from 99 down "
                "to 00. Higher numbers mount earlier and take priority when "
                "member names collide."
            ),
        )
        layout.addWidget(self.name_edit)
        layout.addWidget(priority_hint)
        if self._save_directory is not None:
            save_path_row = QHBoxLayout()
            save_path_row.addWidget(QLabel(self.tr("Save location:"), self))
            self._save_path_edit = QLineEdit(self)
            self._save_path_edit.textEdited.connect(self._on_save_path_edited)
            self._save_path_edit.editingFinished.connect(self._normalize_save_path_edit)
            save_path_row.addWidget(self._save_path_edit, 1)
            choose_path_button = QPushButton(self.tr("Choose path..."), self)
            choose_path_button.setAutoDefault(False)
            choose_path_button.clicked.connect(self._choose_save_path)
            save_path_row.addWidget(choose_path_button)
            layout.addLayout(save_path_row)
        self.validation_indicator = NameValidationIndicator(self)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self.accept_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        button_row = QHBoxLayout()
        button_row.addWidget(self.validation_indicator, 1)
        button_row.addWidget(buttons)
        layout.addLayout(button_row)
        self.name_edit.textChanged.connect(self._refresh_name_state)
        self._refresh_name_state(self.name_edit.text())

    @property
    def destination_path(self) -> Path:
        if self._save_directory is None:
            raise RuntimeError("This name dialog has no save destination.")
        name = self.name_edit.text()
        if name and not Path(name).suffix:
            name += ".mix"
        return self._save_directory / name

    def _choose_save_path(self) -> None:
        if self._save_directory is None:
            return
        selected_path, _selected_filter = QFileDialog.getSaveFileName(
            self,
            self.tr("Choose MIX save path"),
            str(self.destination_path),
            self.tr("MIX archives (*.mix *.mmx *.yro);;All files (*)"),
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not selected_path:
            return
        chosen = Path(selected_path).expanduser()
        if not chosen.suffix:
            chosen = chosen.with_suffix(".mix")
        self._save_directory = chosen.parent
        self._save_path_valid = True
        self.name_edit.setText(chosen.name)
        self._refresh_name_state(self.name_edit.text())
        self.name_edit.setCursorPosition(len(self.name_edit.text()))
        self.name_edit.setFocus()

    def _on_save_path_edited(self, text: str) -> None:
        if self._save_path_edit is not None:
            self._save_path_edit.setToolTip(text)
        raw_path = text.strip()
        if len(raw_path) >= 2 and raw_path[0] == raw_path[-1] == '"':
            raw_path = raw_path[1:-1].strip()
        if not raw_path or raw_path.endswith(("/", "\\")):
            self._set_invalid_save_path()
            return

        candidate = Path(raw_path).expanduser()
        name = candidate.name
        if not is_valid_leaf_name(name):
            self._set_invalid_save_path()
            return
        if candidate.parent != Path("."):
            self._save_directory = candidate.parent
        self._save_path_valid = True
        self._updating_name_from_save_path = True
        try:
            self.name_edit.setText(name)
            self._refresh_name_state(self.name_edit.text())
        finally:
            self._updating_name_from_save_path = False

    def _normalize_save_path_edit(self) -> None:
        if (
            self._save_path_edit is None
            or self._current_name_state not in {"available", "valid", "conflict"}
        ):
            return
        destination = self.destination_path
        self._save_path_edit.setText(str(destination))
        self._save_path_edit.setToolTip(str(destination))

    def _set_invalid_save_path(self) -> None:
        self._save_path_valid = False
        self._current_name_state = "invalid_path"
        self.validation_indicator.set_state("invalid_path")
        self.accept_button.setEnabled(False)
        self._set_conflict_emphasis(False)

    def _refresh_name_state(self, name: str) -> None:
        self._save_path_valid = True
        if self._save_directory is None:
            state = self._name_state(name)
        elif not self._save_directory.is_dir():
            state = "invalid_path"
        else:
            state = self._name_state(name, self._save_directory)
        self._current_name_state = state
        self.validation_indicator.set_state(state)
        self.accept_button.setEnabled(state in {"available", "valid", "conflict"})
        self._set_conflict_emphasis(state == "conflict")
        if (
            self._save_path_edit is not None
            and self._save_path_valid
            and not self._updating_name_from_save_path
        ):
            destination = self.destination_path
            self._save_path_edit.setText(str(destination))
            self._save_path_edit.setToolTip(str(destination))

    def _set_conflict_emphasis(self, emphasized: bool) -> None:
        _set_name_conflict_button_style(self.accept_button, emphasized)

    def accept(self) -> None:
        if self._current_name_state not in {"available", "valid", "conflict"}:
            return
        if self._current_name_state == "conflict":
            item = str(self.destination_path) if self._save_directory is not None else self.name_edit.text()
            choice = QMessageBox.question(
                self,
                self.tr("Replace Existing Item?"),
                self.tr('An item named "{0}" already exists. Replace it? Existing contents may be lost.').format(item),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if choice != QMessageBox.StandardButton.Yes:
                return
            self.overwrite_confirmed = True
        super().accept()


# @arch mix-browser.new-file-dialog component | en: Collects a new name, MIX choice, and overwrite confirmation | zh: 收集新名称、MIX 选项及覆盖确认
class NewFileDialog(QDialog):
    def __init__(
        self,
        name_state: Callable[[str, bool], str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("New File Here"))
        self.setMinimumWidth(520)
        self._name_state = name_state
        self.overwrite_confirmed = False
        self._current_name_state = "empty"

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(self.tr("File name:"), self))
        self.name_edit = QLineEdit(self)
        self.name_edit.textChanged.connect(self._on_name_changed)
        priority_hint = add_mix_name_template_controls(
            layout,
            self.name_edit,
            include_mix_suffix=True,
            quick_fill_label=self.tr("Quick fill:"),
            ra2_button_label=self.tr("RA2: expand30"),
            yr_button_label=self.tr("YR: expandmd30"),
            priority_hint=self.tr(
                "RA2 uses expand##.mix; Yuri's Revenge uses expandmd##.mix. "
                "The engine loads numbered expansion MIX archives from 99 down "
                "to 00. Higher numbers mount earlier and take priority when "
                "member names collide."
            ),
        )
        layout.addWidget(self.name_edit)
        layout.addWidget(priority_hint)
        self.create_mix_checkbox = QCheckBox(self.tr("Create as a MIX archive (.mix)"), self)
        self.create_mix_checkbox.toggled.connect(self._refresh_name_state)
        layout.addWidget(self.create_mix_checkbox)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self.accept_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.validation_indicator = NameValidationIndicator(self)
        button_row = QHBoxLayout()
        button_row.addWidget(self.validation_indicator, 1)
        button_row.addWidget(buttons)
        layout.addLayout(button_row)
        self._refresh_name_state()

    def _on_name_changed(self, name: str) -> None:
        self._infer_mix_archive_type(name)
        self._refresh_name_state()

    def _refresh_name_state(self, *_args) -> None:
        state = self._name_state(
            self.name_edit.text(),
            self.create_mix_checkbox.isChecked(),
        )
        self._current_name_state = state
        self.validation_indicator.set_state(state)
        self.accept_button.setEnabled(state in {"available", "conflict"})
        _set_name_conflict_button_style(
            self.accept_button,
            state == "conflict",
        )

    def accept(self) -> None:
        if self._current_name_state not in {"available", "conflict"}:
            return
        if self._current_name_state == "conflict":
            name = self.name_edit.text().strip()
            if self.create_mix_checkbox.isChecked() and Path(name).suffix.casefold() != ".mix":
                name += ".mix"
            choice = QMessageBox.question(
                self,
                self.tr("Replace Existing Item?"),
                self.tr('An item named "{0}" already exists. Replace it? Existing contents may be lost.').format(name),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if choice != QMessageBox.StandardButton.Yes:
                return
            self.overwrite_confirmed = True
        super().accept()

    def _infer_mix_archive_type(self, name: str) -> None:
        self.create_mix_checkbox.setChecked(
            Path(name.strip()).suffix.casefold() == ".mix"
        )


def _write_back_and_refresh_archives(
    loader: MixArchiveLoader,
    root_path: Path,
    archive_entry_ids: tuple[int, ...],
    entry_id: int,
    modified_path: Path,
    temporary_root: Path,
    original_content_hash: str,
    expected_content_hash: str,
    expected_archive_signature: tuple[int, int],
    reload_targets: tuple[tuple[str, tuple[int, ...]], ...],
    progress: Callable[[int, int], None],
    cancellation_requested: Callable[[], bool],
) -> _WriteBackResult:
    archive = load_archive_chain(loader, root_path, archive_entry_ids)
    entry = next((item for item in archive.entries if item.file_id == entry_id), None)
    if entry is None:
        raise OSError(f"MIX entry 0x{entry_id:08X} is no longer present.")
    signature = write_back_mix_entry(
        archive,
        entry_id,
        modified_path,
        temporary_root,
        original_content_hash=original_content_hash,
        expected_content_hash=expected_content_hash,
        expected_archive_signature=expected_archive_signature,
        progress=progress,
        cancellation_requested=cancellation_requested,
    )
    try:
        refreshed = reload_archive_indexes(loader, root_path, reload_targets)
    except Exception as exc:
        return _WriteBackResult(signature, {}, str(exc))
    return _WriteBackResult(signature, refreshed)


# @arch mix-browser.game-selection-dialog component | en: Selects the MIX name database game and shows name and palette support | zh: 选择 MIX 名称数据库所属游戏并展示名称与色盘支持情况
class GameSelectionDialog(QDialog):
    def __init__(
        self,
        selected_game: str,
        *,
        xcc_names_enabled: bool,
        community_names_enabled: bool,
        community_database_downloaded: bool,
        palette_directory_configured: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Select Game"))
        self.setMinimumWidth(780)
        self.resize(920, 440)

        layout = QVBoxLayout(self)
        reason = QLabel(
            self.tr(
                "Choose the game's MIX name list to resolve hashed entry IDs. A list for another game may leave IDs unresolved or suggest incorrect names. This affects name lookup only; nearby filenames and embedded local name databases remain available for every game."
            ),
            self,
        )
        reason.setWordWrap(True)
        reason.setProperty("visualRole", "description")
        layout.addWidget(reason)

        palette_note = QLabel(
            self.tr(
                "Palette automation uses separate rules. General local and user-defined rules are available for every game; game-directory Art and theater rules currently support RA2/YR. Choosing a game here does not change the configured directory or palette rules."
            ),
            self,
        )
        palette_note.setWordWrap(True)
        palette_note.setProperty("visualRole", "description")
        layout.addWidget(palette_note)

        grid = QGridLayout()
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 2)
        grid.setColumnStretch(2, 3)
        for column, heading in enumerate(
            (
                self.tr("Game"),
                self.tr("MIX name availability"),
                self.tr("Palette automation availability"),
            )
        ):
            label = QLabel(heading, self)
            label.setProperty("visualRole", "heading")
            grid.addWidget(label, 0, column)

        self._game_group = QButtonGroup(self)
        self._game_buttons: dict[str, QRadioButton] = {}
        for row, (game_key, game_label, _database_group) in enumerate(
            MIX_NAME_GAME_GROUPS,
            start=1,
        ):
            radio = QRadioButton(
                QCoreApplication.translate("MixNameGameLabel", game_label),
                self,
            )
            self._game_group.addButton(radio, row)
            radio.setChecked(game_key == selected_game)
            grid.addWidget(radio, row, 0)
            grid.addWidget(
                self._status_label(
                    self._name_availability(
                        game_key,
                        xcc_names_enabled=xcc_names_enabled,
                        community_names_enabled=community_names_enabled,
                        community_database_downloaded=community_database_downloaded,
                    )
                ),
                row,
                1,
            )
            grid.addWidget(
                self._status_label(
                    self._palette_availability(
                        game_key,
                        palette_directory_configured=palette_directory_configured,
                    )
                ),
                row,
                2,
            )
            self._game_buttons[game_key] = radio
        layout.addLayout(grid)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(
            self.tr("OK")
        )
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(
            self.tr("Cancel")
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @property
    def selected_game(self) -> str:
        return next(
            game_key
            for game_key, radio in self._game_buttons.items()
            if radio.isChecked()
        )

    def _status_label(self, text: str) -> QLabel:
        label = QLabel(text, self)
        label.setWordWrap(True)
        label.setProperty("visualRole", "description")
        return label

    def _name_availability(
        self,
        game: str,
        *,
        xcc_names_enabled: bool,
        community_names_enabled: bool,
        community_database_downloaded: bool,
    ) -> str:
        if game in XCC_NAME_GAME_KEYS:
            xcc_status = (
                self.tr("XCC list: enabled")
                if xcc_names_enabled
                else self.tr("XCC list: disabled")
            )
        else:
            xcc_status = self.tr("XCC list: unavailable")
        if community_database_downloaded:
            community_status = (
                self.tr("CnCNet database: enabled")
                if community_names_enabled
                else self.tr("CnCNet database: downloaded, disabled")
            )
        else:
            community_status = self.tr("CnCNet database: not downloaded")
        return self.tr("{0} | {1}").format(xcc_status, community_status)

    def _palette_availability(
        self,
        game: str,
        *,
        palette_directory_configured: bool,
    ) -> str:
        if game != DEFAULT_MIX_NAME_GAME:
            return self.tr(
                "General and user rules available; no dedicated game rules"
            )
        if palette_directory_configured:
            return self.tr(
                "General and user rules available; RA2/YR game-directory path is set"
            )
        return self.tr(
            "General and user rules available; no RA2/YR game-directory path is set"
        )


# @arch mix-browser.mix-name-source-page component | en: Configures the XCC and optional downloaded MIX filename sources | zh: 配置 XCC 与可选下载的 MIX 文件名来源
class MixNameSourcesPage(QWidget):
    download_community_requested = Signal()

    def __init__(
        self,
        xcc_enabled: bool,
        community_enabled: bool,
        community_downloaded: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)

        self.xcc_checkbox = QCheckBox(
            self.tr("Use bundled XCC name lists (GPL-3.0)"),
            self,
        )
        self.xcc_checkbox.setChecked(xcc_enabled)
        self.community_checkbox = QCheckBox(
            self.tr("Use CnCNet MIX name database (optional)"), self
        )
        self.community_checkbox.setChecked(community_enabled and community_downloaded)
        self.community_checkbox.setEnabled(community_downloaded)
        self.community_status_label = QLabel(self)
        self.community_status_label.setProperty("visualRole", "description")
        self.community_download_button = QPushButton(self)
        self.community_download_button.clicked.connect(
            self.download_community_requested
        )
        self.set_community_database_downloaded(community_downloaded)

        source_group, source_heading = create_section_group(
            self.tr("Name database sources"), self
        )
        source_layout = QVBoxLayout(source_group)
        source_layout.addWidget(source_heading)
        selection_note = QLabel(
            self.tr(
                "The selected game determines which XCC and CnCNet name lists are used."
            ),
            self,
        )
        selection_note.setWordWrap(True)
        selection_note.setProperty("visualRole", "description")
        source_layout.addWidget(selection_note)

        xcc_row = QHBoxLayout()
        xcc_row.addWidget(self.xcc_checkbox)
        xcc_row.addStretch(1)
        xcc_link = QLabel(
            self.tr('<a href="https://github.com/OlafvdSpek/xcc/tree/master/data">XCC Utilities MIX name lists</a>'),
            self,
        )
        xcc_link.setOpenExternalLinks(True)
        xcc_row.addWidget(xcc_link)
        source_layout.addLayout(xcc_row)

        xcc_coverage = QLabel(self._coverage_text("xcc"), self)
        xcc_coverage.setWordWrap(True)
        xcc_coverage.setProperty("visualRole", "description")
        source_layout.addWidget(xcc_coverage)

        community_row = QHBoxLayout()
        community_row.addWidget(self.community_checkbox)
        community_row.addStretch(1)
        community_row.addWidget(self.community_status_label)
        community_row.addWidget(self.community_download_button)
        source_layout.addLayout(community_row)

        community_coverage = QLabel(self._coverage_text("community"), self)
        community_coverage.setWordWrap(True)
        community_coverage.setProperty("visualRole", "description")
        source_layout.addWidget(community_coverage)

        community_details_row = QHBoxLayout()
        community_details_row.addStretch(1)
        community_link = QLabel(
            self.tr('<a href="https://forums.cncnet.org/topic/2286-updated-global-mix-database/">CnCNet Forums · Blade · 2015-04-13</a>'),
            self,
        )
        community_link.setOpenExternalLinks(True)
        community_details_row.addWidget(community_link)
        source_layout.addLayout(community_details_row)

        local_group, local_heading = create_section_group(
            self.tr("Local sources"), self
        )
        local_layout = QVBoxLayout(local_group)
        local_layout.addWidget(local_heading)
        local_sources = QLabel(
            self.tr("The opened MIX's embedded local database is always included."),
            self,
        )
        local_sources.setWordWrap(True)
        local_sources.setProperty("visualRole", "description")
        local_layout.addWidget(local_sources)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.addWidget(source_group)
        layout.addWidget(local_group)
        layout.addStretch(1)

    def _coverage_text(self, source_key: str) -> str:
        game_labels = ", ".join(
            QCoreApplication.translate("MixNameGameLabel", label)
            for game_key, label, _database_group in MIX_NAME_GAME_GROUPS
            if game_key in NAME_SOURCE_GAME_KEYS[source_key]
        )
        return self.tr("Applicable games: {0}").format(game_labels)

    def set_community_database_downloaded(
        self,
        downloaded: bool,
        *,
        enable_source: bool | None = None,
    ) -> None:
        self.community_database_downloaded = downloaded
        self.community_checkbox.setEnabled(downloaded)
        if not downloaded:
            self.community_checkbox.setChecked(False)
        elif enable_source is not None:
            self.community_checkbox.setChecked(enable_source)
        self.community_status_label.setText(
            self.tr("Downloaded") if downloaded else self.tr("Not downloaded")
        )
        self.community_download_button.setText(
            self.tr("Download again") if downloaded else self.tr("Download")
        )


# @arch mix-browser.palette-library-settings adapter | en: Reads legacy user palette paths and filename patterns from settings | zh: 从旧版设置中读取用户色盘路径和资源名正则
def _read_palette_library_setting(value: str) -> tuple[PaletteLibraryRule, ...]:
    try:
        records = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return ()
    if not isinstance(records, list):
        return ()
    rules = []
    for record in records:
        if not isinstance(record, dict):
            continue
        path = record.get("path")
        pattern = record.get("pattern", "")
        if isinstance(path, str) and path.strip() and isinstance(pattern, str):
            rules.append(PaletteLibraryRule(Path(path), pattern))
    return tuple(rules)


# @arch mix-browser.palette-library-manifest adapter | en: Reads and writes portable user palette rules beside their palette files | zh: 在用户色盘文件旁读写可迁移的色盘规则
def _palette_library_manifest_path() -> Path:
    return user_data_directory() / "user-palettes" / "palette-library.json"


def _read_palette_library_manifest() -> tuple[PaletteLibraryRule, ...] | None:
    manifest_path = _palette_library_manifest_path()
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if (
        not isinstance(payload, dict)
        or payload.get("version") != 1
        or not isinstance(payload.get("rules"), list)
    ):
        return None

    rules = []
    for record in payload["rules"]:
        if not isinstance(record, dict):
            continue
        raw_path = record.get("path")
        pattern = record.get("pattern", "")
        if (
            not isinstance(raw_path, str)
            or not raw_path.strip()
            or not isinstance(pattern, str)
        ):
            continue
        path = Path(raw_path)
        if not path.is_absolute():
            path = manifest_path.parent / path
        rules.append(PaletteLibraryRule(path, pattern))
    return tuple(rules)


def _serialize_palette_library_manifest(
    rules: tuple[PaletteLibraryRule, ...],
) -> str:
    palette_directory = _user_palette_library_directory().resolve()
    records = []
    for rule in rules:
        path = _resolve_palette_library_path(rule.path)
        try:
            stored_path = path.resolve().relative_to(palette_directory).as_posix()
        except (OSError, RuntimeError, ValueError):
            stored_path = str(path)
        records.append({"path": stored_path, "pattern": rule.asset_pattern})
    return json.dumps(
        {"version": 1, "rules": records},
        ensure_ascii=False,
        indent=2,
    ) + "\n"


def _write_palette_library_manifest(rules: tuple[PaletteLibraryRule, ...]) -> None:
    _user_palette_library_directory()
    manifest_path = _palette_library_manifest_path()
    temporary_path = manifest_path.with_name(f".{uuid4().hex}.tmp")
    try:
        temporary_path.write_text(
            _serialize_palette_library_manifest(rules),
            encoding="utf-8",
            newline="\n",
        )
        os.replace(temporary_path, manifest_path)
    finally:
        temporary_path.unlink(missing_ok=True)


def _resolve_palette_library_path(path: Path) -> Path:
    path = path.expanduser()
    if path.is_absolute():
        return path
    if path.parts and path.parts[0].casefold() == "user-palettes":
        return (user_data_directory() / path).resolve()
    return (application_directory() / path).resolve()


def _stored_palette_library_path(path: Path) -> Path:
    resolved = _resolve_palette_library_path(path)
    try:
        return resolved.relative_to(application_directory())
    except ValueError:
        return path


def _user_palette_library_directory() -> Path:
    directory = user_data_directory() / "user-palettes"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _is_managed_user_palette_path(path: Path) -> bool:
    try:
        path = _resolve_palette_library_path(path).resolve()
        path.relative_to((user_data_directory() / "user-palettes").resolve())
        return True
    except (OSError, RuntimeError, ValueError):
        return False


# @arch mix-browser.import-user-palette service | en: Copies a selected PAL file into the portable user-data palette library | zh: 将选中的 PAL 文件复制到便携式用户资料色盘库
def _import_user_palette(
    source: Path,
    *,
    created_paths: set[Path] | None = None,
) -> Path:
    source = source.expanduser().resolve(strict=True)
    if not source.is_file() or source.suffix.casefold() != ".pal":
        raise OSError("The selected file is not an available PAL file.")

    library_directory = _user_palette_library_directory().resolve()
    if source.parent == library_directory:
        return source

    source_data = source.read_bytes()
    destination = library_directory / source.name
    if destination.exists():
        if destination.is_file() and destination.read_bytes() == source_data:
            return destination
        digest = hashlib.sha256(source_data).hexdigest()[:12]
        destination = library_directory / f"{source.stem}-{digest}{source.suffix}"
        suffix = 2
        while destination.exists():
            if destination.is_file() and destination.read_bytes() == source_data:
                return destination
            destination = library_directory / f"{source.stem}-{digest}-{suffix}{source.suffix}"
            suffix += 1

    temporary = library_directory / f".{uuid4().hex}.tmp"
    try:
        shutil.copy2(source, temporary)
        os.replace(temporary, destination)
        if created_paths is not None:
            created_paths.add(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination


def _migrate_user_palette_rules(
    rules: tuple[PaletteLibraryRule, ...],
) -> tuple[PaletteLibraryRule, ...]:
    migrated = []
    for rule in rules:
        try:
            path = _import_user_palette(_resolve_palette_library_path(rule.path))
        except (OSError, RuntimeError):
            path = rule.path
        migrated.append(replace(rule, path=path))
    return tuple(migrated)


def _serialize_palette_library_setting(
    rules: tuple[PaletteLibraryRule, ...],
) -> str:
    return json.dumps(
        [
            {
                "path": _stored_palette_library_path(rule.path).as_posix(),
                "pattern": rule.asset_pattern,
            }
            for rule in rules
        ],
        ensure_ascii=False,
    )


# @arch mix-browser.palette-library-drop-table component | en: Accepts local PAL files dropped onto the user palette library | zh: 接收拖入用户色盘库的本地 PAL 文件
class _PaletteLibraryDropTable(QTableWidget):
    files_dropped = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(0, 2, parent)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DropOnly)
        self.setDropIndicatorShown(False)

    @staticmethod
    def _palette_paths(event) -> tuple[Path, ...]:
        mime_data = event.mimeData()
        if mime_data is None or not mime_data.hasUrls():
            return ()
        return tuple(
            path
            for url in mime_data.urls()
            if url.isLocalFile()
            and (path := Path(url.toLocalFile())).suffix.casefold() == ".pal"
        )

    def dragEnterEvent(self, event) -> None:
        if self._palette_paths(event):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            return
        event.ignore()

    def dragMoveEvent(self, event) -> None:
        if self._palette_paths(event):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            return
        event.ignore()

    def dropEvent(self, event) -> None:
        paths = self._palette_paths(event)
        if not paths:
            event.ignore()
            return
        event.setDropAction(Qt.DropAction.CopyAction)
        self.files_dropped.emit(paths)
        event.accept()


# @arch mix-browser.palette-source-page component | en: Configures palette sources, the user palette library, and preview theater | zh: 配置色盘来源、用户色盘库和预览战区
class PaletteSourcesPage(QWidget):
    refresh_palette_requested = Signal()

    def __init__(
        self,
        directory: str,
        theater: str = "auto",
        palette_library: tuple[PaletteLibraryRule, ...] = (),
        parent: QWidget | None = None,
        *,
        interaction_help: InteractionHelpCatalog | None = None,
    ) -> None:
        super().__init__(parent)

        self.directory_edit = QLineEdit(directory, self)
        self.directory_edit.setClearButtonEnabled(True)
        self.directory_edit.setPlaceholderText(self.tr("Select an RA2/YR game directory"))
        browse_button = QPushButton(self.tr("Browse..."), self)
        browse_button.clicked.connect(self._browse)

        row = QHBoxLayout()
        row.addWidget(self.directory_edit, 1)
        row.addWidget(browse_button)

        self.refresh_palette_button = QPushButton(self.tr("Rebuild Game Index"), self)
        self.refresh_palette_button.setEnabled(bool(directory.strip()))
        self.refresh_palette_button.clicked.connect(
            self.refresh_palette_requested.emit
        )
        self.directory_edit.textChanged.connect(
            lambda value: self.refresh_palette_button.setEnabled(bool(value.strip()))
        )

        self.theater_combo = RoundedComboBox(self)
        for label, value in (
            (self.tr("Automatic (Temperate when unknown)"), "auto"),
            (self.tr("Temperate"), "tem"),
            (self.tr("Snow"), "sno"),
            (self.tr("Urban"), "urb"),
            (self.tr("Desert"), "des"),
            (self.tr("Lunar"), "lun"),
            (self.tr("New Urban"), "ubn"),
        ):
            self.theater_combo.addItem(label, value)
        theater_index = self.theater_combo.findData(theater)
        self.theater_combo.setCurrentIndex(max(0, theater_index))

        self.palette_library_table = _PaletteLibraryDropTable(self)
        self.palette_library_table.files_dropped.connect(self._add_palette_paths)
        self.palette_library_table.setHorizontalHeaderLabels(
            (self.tr("Palette file"), self.tr("Asset filename regex"))
        )
        self.palette_library_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.palette_library_table.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self.palette_library_table.horizontalHeader().setSectionResizeMode(
            0,
            QHeaderView.ResizeMode.Stretch,
        )
        self.palette_library_table.horizontalHeader().setSectionResizeMode(
            1,
            QHeaderView.ResizeMode.Stretch,
        )
        self.palette_library_table.setMinimumHeight(120)
        self._pending_user_palette_deletions: set[Path] = set()
        self._newly_copied_palette_files: set[Path] = set()
        for rule in palette_library:
            self._append_palette_rule(rule.path, rule.asset_pattern)

        add_palette_button = QPushButton(self.tr("Add PAL..."), self)
        add_palette_button.clicked.connect(self._add_palette_files)
        remove_palette_button = QPushButton(self.tr("Remove"), self)
        remove_palette_button.clicked.connect(self._remove_palette_rules)
        move_up_button = QPushButton(self.tr("Move Up"), self)
        move_up_button.clicked.connect(lambda: self._move_palette_rule(-1))
        move_down_button = QPushButton(self.tr("Move Down"), self)
        move_down_button.clicked.connect(lambda: self._move_palette_rule(1))
        open_palette_folder_button = QPushButton(
            self.tr("Open Palette Storage Folder"),
            self,
        )
        open_palette_folder_button.clicked.connect(self._open_palette_storage_folder)
        palette_buttons = QHBoxLayout()
        palette_buttons.addWidget(add_palette_button)
        palette_buttons.addWidget(remove_palette_button)
        palette_buttons.addWidget(move_up_button)
        palette_buttons.addWidget(move_down_button)
        palette_buttons.addWidget(open_palette_folder_button)
        palette_buttons.addStretch(1)

        directory_group, directory_heading = create_section_group(
            self.tr("RA2/YR game directory"), self
        )
        directory_layout = QVBoxLayout(directory_group)
        directory_layout.addWidget(directory_heading)
        directory_layout.addLayout(row)
        refresh_row = QHBoxLayout()
        refresh_row.addStretch(1)
        refresh_row.addWidget(self.refresh_palette_button)
        directory_layout.addLayout(refresh_row)

        theater_group, theater_heading = create_section_group(
            self.tr("Map theater for previews"), self
        )
        theater_layout = QVBoxLayout(theater_group)
        theater_layout.addWidget(theater_heading)
        theater_layout.addWidget(self.theater_combo)
        theater_description = QLabel(
            self.tr("Palettes and art rules are read from this folder and its nested MIX archives. "
            "NewTheater A variants use the Snow palette; G variants use the selected theater."),
            theater_group,
        )
        theater_description.setWordWrap(True)
        theater_description.setProperty("visualRole", "description")
        theater_layout.addWidget(theater_description)
        library_group, library_heading = create_section_group(
            self.tr("User palette library"), self
        )
        library_layout = QVBoxLayout(library_group)
        library_heading_row = QWidget(library_group)
        library_heading_layout = QHBoxLayout(library_heading_row)
        library_heading_layout.setContentsMargins(0, 0, 0, 0)
        library_heading_layout.setSpacing(6)
        library_heading_layout.addWidget(library_heading, 1)
        if interaction_help is not None:
            library_heading_layout.addWidget(
                InteractionHelpButton(
                    interaction_help,
                    self.tr("User palette library help"),
                    library_heading_row,
                    entry_ids=("mix-browser.add-user-palette-by-drop",),
                    size=22,
                ),
                0,
                Qt.AlignmentFlag.AlignRight,
            )
        library_layout.addWidget(library_heading_row)
        library_description = QLabel(
            self.tr("Regex searches the asset filename including its extension, case-insensitively. "
            "For example: ^E1ICON\\.SHP$. Leave it blank for manual selection only. "
            "Matching rows run top to bottom. Added .pal files are copied into the program's user-palettes folder only when you confirm preferences. "
            "Same-name identical palettes reuse a copy; different contents get a hash suffix, and existing files are never overwritten. "
            "Remove can also delete imported copies after saving preferences if no rule still references them. "
            "The palette files and their filename rules are stored together in user-palettes. Back up and restore that folder to keep the library on another installation."),
            library_group,
        )
        library_description.setWordWrap(True)
        library_description.setProperty("visualRole", "description")
        library_layout.addWidget(library_description)
        library_layout.addWidget(self.palette_library_table, 1)
        library_layout.addLayout(palette_buttons)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.addWidget(directory_group)
        layout.addWidget(theater_group)
        layout.addWidget(library_group, 1)

    def palette_library_rules(self) -> tuple[PaletteLibraryRule, ...]:
        rules = []
        for row in range(self.palette_library_table.rowCount()):
            path_item = self.palette_library_table.item(row, 0)
            pattern_item = self.palette_library_table.item(row, 1)
            if path_item is None:
                continue
            rules.append(
                PaletteLibraryRule(
                    _resolve_palette_library_path(Path(path_item.text())),
                    pattern_item.text().strip() if pattern_item is not None else "",
                )
            )
        return tuple(rules)

    def _append_palette_rule(
        self,
        path: Path,
        pattern: str = "",
        *,
        pending_import: bool = False,
    ) -> None:
        row = self.palette_library_table.rowCount()
        self.palette_library_table.insertRow(row)
        stored_path = path if pending_import else _stored_palette_library_path(path)
        path_item = QTableWidgetItem(stored_path.as_posix())
        path_item.setFlags(path_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        path_item.setToolTip(stored_path.as_posix())
        path_item.setData(Qt.ItemDataRole.UserRole, pending_import)
        path_item.setData(
            Qt.ItemDataRole.UserRole + 1,
            str(path.expanduser().resolve()) if pending_import else None,
        )
        pattern_item = QTableWidgetItem(pattern)
        pattern_item.setToolTip(
            self.tr("Case-insensitive regular expression tested against the asset filename.")
        )
        self.palette_library_table.setItem(row, 0, path_item)
        self.palette_library_table.setItem(row, 1, pattern_item)

    def _add_palette_files(self) -> None:
        paths, _selected_filter = QFileDialog.getOpenFileNames(
            self,
            self.tr("Add palette files"),
            "",
            self.tr("Palette files (*.pal);;All files (*)"),
        )
        self._add_palette_paths(tuple(Path(raw_path) for raw_path in paths))

    def _open_palette_storage_folder(self) -> None:
        directory = None
        try:
            directory = _user_palette_library_directory().resolve()
            opened = QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory)))
        except OSError as exc:
            opened = False
            error = str(exc)
        else:
            error = ""
        if not opened:
            QMessageBox.warning(
                self,
                self.tr("Could Not Open Palette Folder"),
                self.tr("The user palette storage folder could not be opened:\n{0}").format(
                    error or str(directory or user_data_directory() / "user-palettes")
                ),
            )

    def _add_palette_paths(self, paths: tuple[Path, ...]) -> None:
        existing = set()
        for row in range(self.palette_library_table.rowCount()):
            item = self.palette_library_table.item(row, 0)
            if item is not None:
                existing.add(self._palette_path_key(Path(item.text())))
        for source in paths:
            if source.suffix.casefold() != ".pal" or not source.is_file():
                continue
            try:
                path = source.expanduser().resolve(strict=True)
            except (OSError, RuntimeError):
                continue
            key = self._palette_path_key(path)
            if key not in existing:
                self._append_palette_rule(
                    path,
                    pending_import=not _is_managed_user_palette_path(path),
                )
                existing.add(key)

    def commit_pending_palette_imports(self) -> tuple[str, ...]:
        imports: dict[int, tuple[Path, str]] = {}
        created_paths: set[Path] = set()
        failures = []
        for row in range(self.palette_library_table.rowCount()):
            path_item = self.palette_library_table.item(row, 0)
            if path_item is None or not path_item.data(Qt.ItemDataRole.UserRole):
                continue
            source = Path(path_item.text())
            try:
                destination = _import_user_palette(
                    source,
                    created_paths=created_paths,
                )
            except (OSError, RuntimeError) as exc:
                failures.append(f"{source}: {exc}")
                continue
            pattern_item = self.palette_library_table.item(row, 1)
            pattern = pattern_item.text().strip() if pattern_item is not None else ""
            imports[row] = (destination, pattern)

        if failures:
            for path in created_paths:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
            return tuple(failures)

        seen: dict[str, set[str]] = {}
        rows_to_remove = []
        for row in range(self.palette_library_table.rowCount()):
            path_item = self.palette_library_table.item(row, 0)
            pattern_item = self.palette_library_table.item(row, 1)
            if path_item is None:
                continue
            imported = imports.get(row)
            path = (
                imported[0]
                if imported is not None
                else _resolve_palette_library_path(Path(path_item.text()))
            )
            if imported is not None:
                pattern = imported[1]
            else:
                pattern = pattern_item.text().strip() if pattern_item is not None else ""
            key = self._palette_path_key(path)
            patterns = seen.setdefault(key, set())
            if imported is not None and pattern in patterns:
                rows_to_remove.append(row)
                continue
            patterns.add(pattern)
            if imported is not None:
                stored_path = _stored_palette_library_path(path).as_posix()
                path_item.setText(stored_path)
                path_item.setToolTip(stored_path)
                path_item.setData(Qt.ItemDataRole.UserRole, False)

        for row in reversed(rows_to_remove):
            self.palette_library_table.removeRow(row)
        self._newly_copied_palette_files.update(created_paths)
        return ()

    def rollback_pending_palette_imports(self) -> tuple[str, ...]:
        failures = []
        for row in range(self.palette_library_table.rowCount()):
            path_item = self.palette_library_table.item(row, 0)
            if path_item is None:
                continue
            original_path = path_item.data(Qt.ItemDataRole.UserRole + 1)
            if not original_path:
                continue
            path_item.setText(str(original_path))
            path_item.setToolTip(str(original_path))
            path_item.setData(Qt.ItemDataRole.UserRole, True)

        for path in self._newly_copied_palette_files:
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                failures.append(f"{path}: {exc}")
        self._newly_copied_palette_files.clear()
        return tuple(failures)

    def finalize_pending_palette_imports(self) -> None:
        for row in range(self.palette_library_table.rowCount()):
            path_item = self.palette_library_table.item(row, 0)
            if path_item is not None:
                path_item.setData(Qt.ItemDataRole.UserRole + 1, None)
        self._newly_copied_palette_files.clear()

    @staticmethod
    def _palette_path_key(path: Path) -> str:
        try:
            return str(_resolve_palette_library_path(path).resolve()).casefold()
        except OSError:
            return str(_resolve_palette_library_path(path).absolute()).casefold()

    def _remove_palette_rules(self) -> None:
        rows = sorted(
            {index.row() for index in self.palette_library_table.selectionModel().selectedRows()},
            reverse=True,
        )
        if not rows:
            return
        managed_paths = {
            _resolve_palette_library_path(Path(item.text())).resolve()
            for row in rows
            if (item := self.palette_library_table.item(row, 0)) is not None
            and _is_managed_user_palette_path(Path(item.text()))
        }
        if managed_paths:
            prompt = QMessageBox(self)
            prompt.setIcon(QMessageBox.Icon.Warning)
            prompt.setWindowTitle(self.tr("Remove Palette Rules"))
            prompt.setText(
                self.tr(
                    "Choose whether to delete imported copies with these rules. Deletion happens only after you save preferences, and files still used by another rule are kept. Original files outside the program folder are never deleted."
                )
            )
            delete_button = prompt.addButton(
                self.tr("Remove Rules and Stored Files"),
                QMessageBox.ButtonRole.DestructiveRole,
            )
            remove_only_button = prompt.addButton(
                self.tr("Remove Rules Only"),
                QMessageBox.ButtonRole.AcceptRole,
            )
            prompt.addButton(
                self.tr("Cancel"),
                QMessageBox.ButtonRole.RejectRole,
            )
            prompt.setDefaultButton(remove_only_button)
            prompt.exec()
            if prompt.clickedButton() is delete_button:
                self._pending_user_palette_deletions.update(managed_paths)
            elif prompt.clickedButton() is not remove_only_button:
                return
        for row in rows:
            self.palette_library_table.removeRow(row)

    def delete_unreferenced_palette_copies(
        self,
        rules: tuple[PaletteLibraryRule, ...],
    ) -> tuple[str, ...]:
        referenced = {self._palette_path_key(rule.path) for rule in rules}
        failures = []
        for path in self._pending_user_palette_deletions:
            if self._palette_path_key(path) in referenced:
                continue
            try:
                if _is_managed_user_palette_path(path):
                    path.unlink(missing_ok=True)
            except OSError as exc:
                failures.append(f"{path}: {exc}")
        self._pending_user_palette_deletions.clear()
        return tuple(failures)

    @property
    def has_pending_user_palette_deletions(self) -> bool:
        return bool(self._pending_user_palette_deletions)

    def _move_palette_rule(self, offset: int) -> None:
        selected_rows = self.palette_library_table.selectionModel().selectedRows()
        if len(selected_rows) != 1:
            return
        row = selected_rows[0].row()
        target = row + offset
        if not 0 <= target < self.palette_library_table.rowCount():
            return
        items = [
            self.palette_library_table.takeItem(row, column)
            for column in range(self.palette_library_table.columnCount())
        ]
        self.palette_library_table.removeRow(row)
        self.palette_library_table.insertRow(target)
        for column, item in enumerate(items):
            if item is not None:
                self.palette_library_table.setItem(target, column, item)
        self.palette_library_table.selectRow(target)

    def validate(self) -> bool:
        for row in range(self.palette_library_table.rowCount()):
            item = self.palette_library_table.item(row, 1)
            pattern = item.text().strip() if item is not None else ""
            if not pattern:
                continue
            try:
                re.compile(pattern, re.IGNORECASE)
            except re.error as exc:
                QMessageBox.warning(
                    self,
                    self.tr("Invalid Palette Regex"),
                    self.tr('The regular expression in row {0} is invalid: {1}').format(row + 1, exc),
                )
                self.palette_library_table.setCurrentCell(row, 1)
                return False
        return True

    def _browse(self) -> None:
        directory = QFileDialog.getExistingDirectory(
            self,
            self.tr("Select RA2/YR game directory"),
            self.directory_edit.text(),
        )
        if directory:
            self.directory_edit.setText(directory)


# @arch mix-browser.generated-preference-page component | en: Builds editable preference controls directly from registered definitions | zh: 根据已登记定义自动构建首选项控件
class _GeneratedPreferencePage(QWidget):
    def __init__(
        self,
        definitions: tuple[UserPreferenceDefinition, ...],
        values: dict[str, object],
        parent: QWidget,
    ) -> None:
        super().__init__(parent)
        self._definitions = definitions
        self._controls: dict[str, QWidget] = {}
        self._reset_buttons: dict[str, QPushButton] = {}
        self._reset_definitions: dict[str, list[UserPreferenceDefinition]] = {}
        for definition in definitions:
            if definition.reset_group is not None:
                self._reset_definitions.setdefault(
                    definition.reset_group,
                    [],
                ).append(definition)
        page_layout = QVBoxLayout(self)
        page_layout.setContentsMargins(0, 0, 0, 0)

        groups: dict[str, tuple[QWidget, QVBoxLayout]] = {}
        for definition in definitions:
            section = groups.get(definition.group)
            if section is None:
                group, heading = create_section_group(
                    QCoreApplication.translate(
                        "PreferencesDialog",
                        definition.group,
                    ),
                    self,
                )
                group_layout = QVBoxLayout(group)
                heading_row = QWidget(group)
                heading_layout = QHBoxLayout(heading_row)
                heading_layout.setContentsMargins(0, 0, 0, 0)
                heading_layout.addWidget(heading, 1)
                if definition.reset_group is not None:
                    reset_group = definition.reset_group
                    reset_button = QPushButton(
                        QCoreApplication.translate("PreferencesDialog", "Reset"),
                        heading_row,
                    )
                    reset_button.clicked.connect(
                        lambda _checked=False, key=reset_group: self._reset_group(key)
                    )
                    self._reset_buttons[reset_group] = reset_button
                    heading_layout.addWidget(reset_button)
                group_layout.addWidget(heading_row)
                page_layout.addWidget(group)
                section = (group, group_layout)
                groups[definition.group] = section
            group, group_layout = section
            value = values.get(definition.key, definition.default)
            self._add_editor(group, group_layout, definition, value)
        page_layout.addStretch(1)

    def _add_editor(
        self,
        parent: QWidget,
        layout: QVBoxLayout,
        definition: UserPreferenceDefinition,
        value: object,
    ) -> None:
        label = QCoreApplication.translate(
            "PreferencesDialog",
            definition.label,
        )
        control: QWidget
        label_widget: QLabel | None = None
        if definition.editor == "boolean":
            checkbox = QCheckBox(label, parent)
            checkbox.setChecked(bool(value))
            control = checkbox
            layout.addWidget(control)
            if definition.description:
                description = QLabel(
                    QCoreApplication.translate(
                        "PreferencesDialog",
                        definition.description,
                    ),
                    parent,
                )
                description.setWordWrap(True)
                description.setProperty("visualRole", "description")
                layout.addWidget(description)
        elif definition.editor == "choice":
            row = QHBoxLayout()
            label_widget = QLabel(label, parent)
            row.addWidget(label_widget)
            combo = RoundedComboBox(parent)
            for choice in definition.choices:
                combo.addItem(
                    QCoreApplication.translate("PreferencesDialog", choice.label),
                    choice.value,
                )
            index = combo.findData(value)
            if index >= 0:
                combo.setCurrentIndex(index)
            row.addWidget(combo, 1)
            layout.addLayout(row)
            control = combo
        elif definition.editor == "integer":
            row = QHBoxLayout()
            label_widget = QLabel(label, parent)
            row.addWidget(label_widget)
            spin = QSpinBox(parent)
            spin.setRange(
                definition.minimum if definition.minimum is not None else 0,
                definition.maximum if definition.maximum is not None else 100,
            )
            spin.setValue(int(value))
            row.addWidget(spin, 1)
            layout.addLayout(row)
            control = spin
        elif definition.editor == "color":
            row = QHBoxLayout()
            label_widget = QLabel(label, parent)
            row.addWidget(label_widget)
            color_button = QToolButton(parent)
            color_button.setToolTip(
                QCoreApplication.translate("PreferencesDialog", "Choose color")
            )
            color_button.setAccessibleName(label)
            color_button.setProperty("preferenceValue", str(value))
            self._refresh_color_button(color_button, str(value))
            color_button.clicked.connect(
                lambda _checked=False,
                field=color_button,
                title=label: self._choose_color(field, title)
            )
            row.addWidget(color_button)
            row.addStretch(1)
            layout.addLayout(row)
            control = color_button
        elif definition.editor in {"text", "directory"}:
            row = QHBoxLayout()
            label_widget = QLabel(label, parent)
            row.addWidget(label_widget)
            line_edit = QLineEdit(str(value), parent)
            if definition.editor == "directory":
                placeholder = QCoreApplication.translate(
                    "PreferencesDialog",
                    "Leave blank to use the application default output folder.",
                )
                line_edit.setPlaceholderText(placeholder)
                line_edit.setToolTip(placeholder)
            row.addWidget(line_edit, 1)
            if definition.editor == "directory":
                browse_button = QPushButton(
                    QCoreApplication.translate("PreferencesDialog", "Browse..."),
                    parent,
                )
                browse_button.clicked.connect(
                    lambda _checked=False, field=line_edit, title=label: self._choose_directory(
                        field,
                        title,
                    )
                )
                row.addWidget(browse_button)
            layout.addLayout(row)
            control = line_edit
        else:
            raise ValueError(
                f"Preference {definition.key!r} has unsupported editor "
                f"{definition.editor!r}."
            )
        help_text = definition.tooltip or definition.description
        if help_text:
            translated_help = QCoreApplication.translate(
                "PreferencesDialog",
                help_text,
            )
            control.setToolTip(translated_help)
            if label_widget is not None:
                label_widget.setToolTip(translated_help)
        control.setProperty("userPreferenceKey", definition.key)
        self._controls[definition.key] = control
        self._connect_reset_state(definition, control)

    def _choose_color(self, button: QToolButton, title: str) -> None:
        current = QColor(str(button.property("preferenceValue")))
        dialog = ApplicationColorDialog(current, self.window())
        dialog.setWindowTitle(title)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        color = dialog.currentColor()
        if not color.isValid():
            return
        value = color.name(QColor.NameFormat.HexRgb)
        button.setProperty("preferenceValue", value)
        self._refresh_color_button(button, value)
        self._refresh_reset_button_for_key(str(button.property("userPreferenceKey")))

    def _choose_directory(self, field: QLineEdit, title: str) -> None:
        directory = QFileDialog.getExistingDirectory(
            self,
            title,
            field.text().strip(),
        )
        if directory:
            field.setText(directory)

    @staticmethod
    def _refresh_color_button(button: QToolButton, value: str) -> None:
        color = QColor(value)
        if not color.isValid():
            color = QColor("#808080")
        swatch = QPixmap(20, 20)
        swatch.fill(color)
        button.setIcon(QIcon(swatch))
        button.setIconSize(QSize(20, 20))

    def values(self) -> dict[str, object]:
        values: dict[str, object] = {}
        for definition in self._definitions:
            values[definition.key] = self._control_value(definition)
        return values

    def _connect_reset_state(
        self,
        definition: UserPreferenceDefinition,
        control: QWidget,
    ) -> None:
        reset_group = definition.reset_group
        if reset_group is None:
            return
        refresh = lambda *_args, key=reset_group: self._refresh_reset_button(key)
        if isinstance(control, QCheckBox):
            control.toggled.connect(refresh)
        elif isinstance(control, QComboBox):
            control.currentIndexChanged.connect(refresh)
        elif isinstance(control, QSpinBox):
            control.valueChanged.connect(refresh)
        elif isinstance(control, QLineEdit):
            control.textChanged.connect(refresh)
        self._refresh_reset_button(reset_group)

    def _reset_group(self, reset_group: str) -> None:
        for definition in self._reset_definitions.get(reset_group, ()):
            self._set_control_value(definition, definition.default)
        self._refresh_reset_button(reset_group)

    def _refresh_reset_button_for_key(self, key: str) -> None:
        definition = next(
            (item for item in self._definitions if item.key == key),
            None,
        )
        if definition is not None and definition.reset_group is not None:
            self._refresh_reset_button(definition.reset_group)

    def _refresh_reset_button(self, reset_group: str) -> None:
        button = self._reset_buttons.get(reset_group)
        if button is None:
            return
        button.setEnabled(
            any(
                self._control_value(definition) != definition.default
                for definition in self._reset_definitions.get(reset_group, ())
                if definition.key in self._controls
            )
        )

    def _control_value(self, definition: UserPreferenceDefinition) -> object:
        control = self._controls[definition.key]
        if isinstance(control, QCheckBox):
            return control.isChecked()
        if isinstance(control, QComboBox):
            return control.currentData()
        if isinstance(control, QSpinBox):
            return control.value()
        if isinstance(control, QToolButton):
            return str(control.property("preferenceValue"))
        if isinstance(control, QLineEdit):
            return control.text()
        raise TypeError(f"Unsupported preference control for {definition.key!r}.")

    def _set_control_value(
        self,
        definition: UserPreferenceDefinition,
        value: object,
    ) -> None:
        control = self._controls[definition.key]
        if isinstance(control, QCheckBox):
            control.setChecked(bool(value))
        elif isinstance(control, QComboBox):
            control.setCurrentIndex(control.findData(value))
        elif isinstance(control, QSpinBox):
            control.setValue(int(value))
        elif isinstance(control, QToolButton):
            color = str(value)
            control.setProperty("preferenceValue", color)
            self._refresh_color_button(control, color)
        elif isinstance(control, QLineEdit):
            control.setText(str(value))

    def control(self, key: str) -> QWidget | None:
        return self._controls.get(key)


# @arch mix-browser.preferences-dialog component | en: Groups application preferences in one dialog | zh: 在同一弹窗中集中管理应用首选项
class PreferencesDialog(ConnectedTabDialogSizeHintMixin, QDialog):
    def __init__(
        self,
        auto_play_preferences: dict[str, bool],
        xcc_names_enabled: bool,
        community_names_enabled: bool,
        community_database_downloaded: bool,
        palette_directory: str,
        palette_theater: str,
        palette_library_rules: tuple[PaletteLibraryRule, ...],
        system_integration_state: dict[str, object],
        logging_enabled: bool,
        logging_categories: dict[str, bool],
        show_basic_operation_dialog_only_on_issues: bool,
        ui_language: str,
        parent: QWidget | None = None,
        *,
        interaction_help: InteractionHelpCatalog | None = None,
        preference_registry: UserPreferenceRegistry,
        preference_values: dict[str, object] | None = None,
        developer_mode: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Preferences / 首选项"))
        self.setMinimumWidth(760)
        self.resize(900, 640)

        self.tabs = ConnectedTabWidget(self)
        self.preference_registry = preference_registry
        self.generated_preference_pages: dict[str, _GeneratedPreferencePage] = {}
        generated_values = dict(preference_values or {})
        generated_values.setdefault("ui/language", ui_language)
        for key, enabled in auto_play_preferences.items():
            generated_values.setdefault(f"preview/autoPlay/{key}", enabled)
        generated_page_names = tuple(
            dict.fromkeys(
                definition.page
                for definition in self.preference_registry.definitions()
                if definition.editor != "custom"
            )
        )
        for page_name in generated_page_names:
            definitions = self.preference_registry.definitions_for_page(
                page_name,
                generated_only=True,
            )
            page = _GeneratedPreferencePage(
                definitions,
                generated_values,
                self.tabs,
            )
            self.generated_preference_pages[page_name] = page
            page_scroll_area = QScrollArea(self.tabs)
            page_scroll_area.setFrameShape(QFrame.Shape.NoFrame)
            page_scroll_area.setWidgetResizable(True)
            page_scroll_area.setWidget(page)
            install_shape_aware_scrollbars(page_scroll_area)
            self.tabs.addTab(page_scroll_area, self.tr(page_name))
            if page_name == "General":
                note = QLabel(
                    self.tr("Restart the application to apply the selected language."),
                    page,
                )
                note.setWordWrap(True)
                note.setProperty("visualRole", "description")
                page.layout().insertWidget(page.layout().count() - 1, note)

        language_control = self.generated_preference_pages[
            "General"
        ].control("ui/language")
        if not isinstance(language_control, RoundedComboBox):
            raise RuntimeError("The language preference editor is not a combo box.")
        self.language_combo = language_control
        self.auto_play_checkboxes: dict[str, QCheckBox] = {}
        playback_page = self.generated_preference_pages.get("Playback")
        if playback_page is not None:
            for key in auto_play_preferences:
                control = playback_page.control(f"preview/autoPlay/{key}")
                if isinstance(control, QCheckBox):
                    self.auto_play_checkboxes[key] = control

        self.mix_name_sources = MixNameSourcesPage(
            xcc_names_enabled,
            community_names_enabled,
            community_database_downloaded,
            self,
        )
        self.tabs.addTab(
            self.mix_name_sources,
            self.tr("MIX Name Sources"),
        )

        self.palette_sources = PaletteSourcesPage(
            palette_directory,
            palette_theater,
            palette_library_rules,
            self,
            interaction_help=interaction_help,
        )
        self.palette_sources_tab = QScrollArea(self.tabs)
        self.palette_sources_tab.setFrameShape(QFrame.Shape.NoFrame)
        self.palette_sources_tab.setWidgetResizable(True)
        self.palette_sources_tab.setWidget(self.palette_sources)
        install_shape_aware_scrollbars(self.palette_sources_tab)
        self.tabs.addTab(
            self.palette_sources_tab,
            self.tr("Palette Sources"),
        )

        self.system_integration = SystemIntegrationSettingsPage(
            system_integration_state,
            show_operations_only_on_issues=(
                show_basic_operation_dialog_only_on_issues
            ),
            parent=self,
        )
        self.system_integration_tab = QScrollArea(self.tabs)
        self.system_integration_tab.setFrameShape(QFrame.Shape.NoFrame)
        self.system_integration_tab.setWidgetResizable(True)
        self.system_integration_tab.setWidget(self.system_integration)
        install_shape_aware_scrollbars(self.system_integration_tab)
        self.tabs.addTab(
            self.system_integration_tab,
            self.tr("System Integration"),
        )

        self.logging = LoggingSettingsPage(
            logging_enabled,
            logging_categories,
            self,
            developer_mode=developer_mode,
        )
        self.logging_tab = QScrollArea(self.tabs)
        self.logging_tab.setFrameShape(QFrame.Shape.NoFrame)
        self.logging_tab.setWidgetResizable(True)
        self.logging_tab.setWidget(self.logging)
        install_shape_aware_scrollbars(self.logging_tab)
        self.tabs.addTab(self.logging_tab, self.tr("Logging"))

        self.temporary_files = TemporaryFilesSettingsPage(self)
        self.tabs.addTab(
            self.temporary_files,
            self.tr("Temporary Files"),
        )

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(
            self.tr("OK / 确定")
        )
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(
            self.tr("Cancel / 取消")
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addWidget(buttons)
        self._tab_height_controller = ConnectedTabHeightController(
            self,
            self.tabs,
            maximum_height=DYNAMIC_TAB_DIALOG_MAXIMUM_HEIGHT,
            minimum_height=self.minimumHeight(),
        )
        self._tab_height_controller.initialize()
        for combo_box in self.findChildren(QComboBox):
            combo_box.installEventFilter(self)
        for spin_box in self.findChildren(QAbstractSpinBox):
            spin_box.installEventFilter(self)
            line_edit = spin_box.lineEdit()
            if line_edit is not None:
                line_edit.installEventFilter(self)
        for slider in self.findChildren(QAbstractSlider):
            if not isinstance(slider, QScrollBar):
                slider.installEventFilter(self)
        center_window_on_available_screen(
            self,
            self.parentWidget(),
            constrain_size=True,
            reference_height=DYNAMIC_TAB_DIALOG_MAXIMUM_HEIGHT,
        )

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.Wheel:
            target = watched
            if isinstance(watched, QLineEdit):
                parent = watched.parentWidget()
                if isinstance(parent, QAbstractSpinBox):
                    target = parent
            if isinstance(target, (QComboBox, QAbstractSpinBox, QAbstractSlider)):
                forward_wheel_event_to_parent(target, event)
                return True
        return super().eventFilter(watched, event)

    def accept(self) -> None:
        raw_directory = self.palette_sources.directory_edit.text().strip()
        if raw_directory and not Path(raw_directory).expanduser().is_dir():
            self.tabs.setCurrentWidget(self.palette_sources_tab)
            QMessageBox.warning(
                self,
                self.tr("Invalid Game Directory"),
                self.tr("The selected folder does not exist."),
            )
            return
        if not self.palette_sources.validate():
            self.tabs.setCurrentWidget(self.palette_sources_tab)
            return
        super().accept()

# @arch mix-browser.fixed-width-tab-bar component | en: Gives browser tabs one fixed width | zh: 为浏览器标签设置固定宽度
class _FixedWidthTabBar(QTabBar):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._fixed_tab_width = 180

    def set_fixed_tab_width(self, width: int) -> None:
        width = max(120, width)
        if width == self._fixed_tab_width:
            return
        self._fixed_tab_width = width
        self.tabLayoutChange()
        self.updateGeometry()
        self.update()

    def tabSizeHint(self, index: int) -> QSize:
        size = super().tabSizeHint(index)
        size.setWidth(self._fixed_tab_width)
        return size


# @arch mix-browser.fixed-width-tabs component | en: Hosts the browser tab bar with fixed-width sizing | zh: 为浏览器承载固定宽度标签栏
class _FixedWidthTabWidget(QTabWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setTabBar(_FixedWidthTabBar(self))


# @arch mix-browser.window-close-button component | en: Paints the close-button face square so the top-level window controls its outer corner | zh: 关闭按钮底色按直角绘制，由顶层窗口控制外角
class _WindowCloseButton(QToolButton):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pointer_inside = False

    def enterEvent(self, event) -> None:
        self._pointer_inside = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._pointer_inside = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        if self._pointer_inside:
            option.state |= QStyle.StateFlag.State_MouseOver
        painter = QStylePainter(self)
        painter.fillRect(
            self.rect(),
            QColor("#c42b1c")
            if self._pointer_inside and self.isEnabled()
            else QColor("#ffffff"),
        )
        painter.drawControl(QStyle.ControlElement.CE_ToolButtonLabel, option)


# @arch mix-browser.window component | en: Coordinates the MIX browser workspace | zh: 协调 MIX 浏览器工作区
class MixBrowserWindow(QMainWindow):
    restart_requested = Signal()

    def __init__(
        self,
        task_executor: Executor,
        temporary_root: Path,
        *,
        settings: UserPreferenceSettings,
        startup_executor: Executor,
        interaction_help: InteractionHelpCatalog,
        progress_controller: TaskProgressController,
        voxel_renderer_resources: VoxelRendererResources,
    ) -> None:
        super().__init__()
        self.setObjectName("mixBrowserWindow")
        self.setWindowTitle(APPLICATION_DISPLAY_NAME)
        self.setWindowFlags(
            self.windowFlags() | Qt.WindowType.FramelessWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self._create_window_title_bar()
        self.setAcceptDrops(True)
        self._interaction_help = interaction_help
        self._voxel_renderer_resources = voxel_renderer_resources
        interaction_help.register_gesture(
            "mix-browser.move-window",
            self.tr("Drag the title bar"),
            self.tr("Move the application window."),
            group=self.tr("Window controls"),
        )
        interaction_help.register_gesture(
            "mix-browser.toggle-window-maximize",
            self.tr("Double-click the title bar"),
            self.tr("Maximize or restore the application window."),
            group=self.tr("Window controls"),
        )
        interaction_help.register_gesture(
            "mix-browser.resize-window",
            self.tr("Drag a window edge"),
            self.tr("Resize an application window or dialog."),
            group=self.tr("Window controls"),
        )
        interaction_help.register_gesture(
            "mix-browser.drop-actions",
            self.tr("Drop local files or folders"),
            self.tr("Open dropped MIX archives or folders, or add dropped files to the active tab."),
            group=self.tr("Files and tabs"),
        )
        interaction_help.register_gesture(
            "mix-browser.drag-copy-items",
            self.tr("Drag selected rows"),
            self.tr("Copy selected files or MIX entries to another tab or an external application."),
            group=self.tr("Files and tabs"),
        )
        interaction_help.register_gesture(
            "mix-browser.entry-context-menu",
            self.tr("Right-click a list item or empty list area"),
            self.tr("Open actions for selected filesystem items, MIX entries, or the list background."),
            group=self.tr("Files and tabs"),
        )
        interaction_help.register_gesture(
            "mix-browser.open-list-item",
            self.tr("Press Enter or double-click a table row"),
            self.tr("Open folders and MIX archives here; open other files with the system default application."),
            group=self.tr("Files and tabs"),
        )
        interaction_help.register_gesture(
            "mix-browser.tab-context-menu",
            self.tr("Right-click a tab"),
            self.tr("Open tab actions, including opening its location in File Explorer and closing tabs."),
            group=self.tr("Files and tabs"),
        )
        interaction_help.register_gesture(
            "mix-browser.reorder-tabs",
            self.tr("Drag a tab"),
            self.tr("Change the order of open tabs."),
            group=self.tr("Files and tabs"),
        )
        interaction_help.register_gesture(
            "mix-browser.multi-row-selection",
            self.tr("Ctrl-click or Shift-click rows"),
            self.tr("Add or remove individual rows with Ctrl, or extend a contiguous selection with Shift."),
            group=self.tr("Files and tabs"),
        )
        register_checkable_selection_interaction(
            interaction_help,
            group=checkable_selection_interaction_group(),
        )
        interaction_help.register_gesture(
            "mix-browser.add-user-palette-by-drop",
            self.tr("Drag .pal files into the user palette library"),
            self.tr("In Preferences > Palette Sources, drop local .pal files into the library to copy them with a blank regular-expression rule."),
            group=self.tr("Palette library"),
            include_in_global_guide=False,
        )
        interaction_help.register_gesture(
            "mix-browser.preview-image-zoom",
            self.tr("Use the mouse wheel over an image or model"),
            self.tr("Zoom the preview around the pointer."),
            group=self.tr("Image and model previews"),
            include_in_global_guide=False,
        )
        interaction_help.register_gesture(
            "mix-browser.preview-palette-wheel",
            self.tr("Use the mouse wheel over the palette selector"),
            self.tr("Select the previous or next palette candidate."),
            group=self.tr("Image and model previews"),
            include_in_global_guide=False,
        )
        interaction_help.register_gesture(
            "mix-browser.preview-animation-playback-settings",
            self.tr("Click the animation playback speed button"),
            self.tr(
                "Choose the frame playback speed. Use the speed reference to compare game levels."
            ),
            group=self.tr("Image and model previews"),
            include_in_global_guide=False,
        )
        interaction_help.register_gesture(
            "mix-browser.shp-frame-exclusion-syntax",
            self.tr("Frame numbers and ranges"),
            self.tr(
                "Enter frame numbers or inclusive ranges. Examples: 3, 7-9; "
                "3，7－9; 3、7–9; 3／7～9; 3 | 7~9. Separate entries with "
                "punctuation, symbols, or whitespace. A hyphen, dash, or "
                "tilde between numbers means a range; surrounding spaces are optional."
            ),
            group=self.tr("SHP frame export"),
            include_in_global_guide=False,
        )
        interaction_help.register_gesture(
            "mix-browser.shp-frame-number-width-edit",
            self.tr("Frame-number width options"),
            self.tr(
                "Choose a minimum digit width for numbered frame files. "
                "Select the active minimum-width option again to edit it; "
                "Reset restores 4 digits."
            ),
            group=self.tr("SHP frame export"),
            include_in_global_guide=False,
        )
        interaction_help.register_gesture(
            "mix-browser.shp-frame-preview-multi-select",
            self.tr("Ctrl-click or Shift-click preview frames"),
            self.tr("Select multiple SHP frames in the export preview."),
            group=self.tr("SHP frame export"),
            include_in_global_guide=False,
        )
        interaction_help.register_gesture(
            "mix-browser.shp-frame-preview-context-menu",
            self.tr("Right-click selected preview frames"),
            self.tr(
                "Choose Exclude selected frames to add them to the frame "
                "exclusions, or Keep selected frames only to replace the "
                "current frame filter."
            ),
            group=self.tr("SHP frame export"),
            include_in_global_guide=False,
        )
        interaction_help.register_gesture(
            "mix-browser.shp-segment-multi-selection",
            self.tr("Check or clear the Multi-select option"),
            self.tr(
                "Toggle between selecting one SHP frame segment and selecting multiple segments."
            ),
            group=self.tr("SHP frame segments"),
        )
        interaction_help.register_gesture(
            "mix-browser.shp-segment-facing-multi-selection",
            self.tr("Check or clear the Segment facing multi-select option"),
            self.tr(
                "Use the facing list to select multiple directions for a segment."
            ),
            group=self.tr("SHP frame segments"),
        )
        interaction_help.register_gesture(
            "mix-browser.preview-image-pan",
            self.tr("Drag an image with the left mouse button"),
            self.tr("Move a zoomed image within the preview area."),
            group=self.tr("Image and model previews"),
            include_in_global_guide=False,
        )
        interaction_help.register_gesture(
            "mix-browser.preview-model-rotate",
            self.tr("Drag a voxel model with the left mouse button"),
            self.tr(
                "In Orbit view, horizontal dragging changes the viewing azimuth "
                "and vertical dragging changes camera elevation, including overhead "
                "and underneath views. In Free rotation view, dragging rotates the model."
            ),
            group=self.tr("Image and model previews"),
            include_in_global_guide=False,
        )
        interaction_help.register_gesture(
            "mix-browser.preview-model-pan",
            self.tr("Drag a voxel model with the middle or right mouse button"),
            self.tr("Move a VXL or HVA model within the preview area."),
            group=self.tr("Image and model previews"),
            include_in_global_guide=False,
        )
        interaction_help.register_gesture(
            "mix-browser.table-primary-sort",
            self.tr("Click a column heading"),
            self.tr("Sort by that column. Click the same heading again to reverse the order."),
            group=self.tr("Table sorting"),
            include_in_global_guide=False,
        )
        interaction_help.register_gesture(
            "mix-browser.table-secondary-sort",
            self.tr("Shift-click a column heading"),
            self.tr(
                "Shift-click another heading to add or replace the secondary sort. "
                "Shift-click an active heading to reverse that key."
            ),
            group=self.tr("Table sorting"),
            include_in_global_guide=False,
        )
        interaction_help.register_gesture(
            "mix-browser.table-clear-sort",
            self.tr("Click the clear-sort button"),
            self.tr("Remove active sorting and restore the original row order."),
            group=self.tr("Table sorting"),
            include_in_global_guide=False,
        )
        self._task_executor = task_executor
        self._startup_executor = startup_executor
        self._temporary_root = temporary_root
        self._progress_controller = progress_controller
        self._developer_tools_enabled = (
            os.environ.get("RA2AYRMB_DEVELOPER_TOOLS") == "1"
        )
        self._developer_fallback_palette_search_enabled = True
        self._developer_version_update_controls_enabled = True
        self._developer_container_association_diagnostics_enabled = True
        self._pages_by_path: dict[str, MixArchivePage | DirectoryBrowserPage] = {}
        self._preview_hover_status_by_page: dict[QWidget, str] = {}
        self._unsaved_mix_roots: set[str] = set()
        self._saving_mix_roots: set[str] = set()
        self._untitled_mix_count = 0
        self._pending_paths: dict[str, Path] = {}
        self._reload_archives_when_idle = False
        self._pending_replacements: set[str] = set()
        self._directory_futures: dict[str, Future] = {}
        self._pending_drag_exports: dict[str, _PendingDragExport] = {}
        self._active_drag_status_root: Path | None = None
        self._pending_clipboard_export_token: str | None = None
        self._pending_clipboard_export_cancellation: Event | None = None
        self._startup_clipboard_cleanup_cancellation: Event | None = None
        self._deferred_startup_work_started = False
        self._name_source_prewarm_started = False
        self._name_source_prewarm_timer = QTimer(self)
        self._name_source_prewarm_timer.setSingleShot(True)
        self._name_source_prewarm_timer.timeout.connect(
            self._prewarm_name_sources_when_idle
        )
        self._clipboard_export_base = self._temporary_root.parent / "mix-browser-clipboard"
        self._clipboard_export_root = self._root_for_clipboard_paths(
            self._system_clipboard_paths()
        )
        self._open_progress_dialog: TaskProgressDialog | None = None
        self._open_progress_tasks: dict[str, tuple[Future | None, str]] = {}
        self._open_progress_failed = False
        self._next_open_task_id = 0
        self._pending_search_selections: dict[str, Path] = {}
        self._pending_search_opens: dict[str, Path] = {}
        self._pending_search_drag_exports: dict[
            SearchResultsDialog,
            _PendingDragExport,
        ] = {}
        self._pending_titles: dict[str, str] = {}
        self._pending_ancestors: dict[str, tuple[tuple[str, str], ...]] = {}
        self._pending_locations: dict[str, str] = {}
        self._next_preview_request_id = 0
        self._preview_requests: dict[int, str] = {}
        self._preview_futures: dict[str, tuple[int, Future]] = {}
        self._preview_cancellations: dict[int, Event] = {}
        self._preview_palette_base_results: dict[int, EntryPreviewResult] = {}
        self._game_config_update_request_ids: dict[int, int] = {}
        self._game_config_update_cancellations: dict[int, Event] = {}
        self._game_config_update_futures: dict[int, Future] = {}
        self._pending_preview_path_key: str | None = None
        self._pending_preview_request_id: int | None = None
        self._pending_preview_start: Callable[[], None] | None = None
        self._preview_start_timer = QTimer(self)
        self._preview_start_timer.setSingleShot(True)
        self._preview_start_timer.setInterval(0)
        self._preview_start_timer.timeout.connect(self._start_pending_entry_preview)
        self._palette_catalog_preloads: dict[str, Future] = {}
        self._palette_catalog_cancellations: dict[str, Event] = {}
        self._palette_catalog_progress: dict[str, TaskProgressDialog] = {}
        self._palette_catalog_expired_declined: set[str] = set()
        self._progress_tasks: dict[int, _ExternalProgressTask] = {}
        self._next_progress_task_id = 0
        self._mix_clipboard: _MixClipboard | None = None
        self._pending_mix_clipboard: _MixClipboard | None = None
        self._tracked_external_files: dict[str, _TrackedExternalFile] = {}
        self._modified_external_files: list[str] = []
        self._pending_external_hashes: set[str] = set()
        self._hashing_external_files: set[str] = set()
        self._settings = settings
        self._ui_language = self._settings.value("ui/language", "system", type=str)
        self._system_integration = SystemIntegrationApplication()
        self._pending_container_probe_results: dict[
            Path,
            tuple[Callable[[str, str | None], None], int],
        ] = {}
        self._next_container_probe_request_id = 0
        self._container_probe_result_timer = QTimer(self)
        self._container_probe_result_timer.setInterval(200)
        self._container_probe_result_timer.timeout.connect(
            self._poll_container_probe_results
        )
        self._visible_browser_type_filters = self._load_browser_type_filters()
        self._xcc_names_enabled = self._settings.value("mixNameSources/xcc", True, type=bool)
        self._community_names_enabled = self._settings.value(
            "mixNameSources/community", False, type=bool
        ) and community_name_database_path().is_file()
        self._community_database_size_bytes: int | None = None
        self._community_database_size_request_pending = False
        self._community_database_confirmation_page: MixNameSourcesPage | None = None
        self._community_database_confirmation_box: YesNoQuestionDialog | None = None
        configured_name_game = self._settings.value(
            "mixNameSources/game",
            DEFAULT_MIX_NAME_GAME,
            type=str,
        )
        supported_name_games = {key for key, _label, _group in MIX_NAME_GAME_GROUPS}
        self._selected_name_game = (
            configured_name_game
            if configured_name_game in supported_name_games
            else DEFAULT_MIX_NAME_GAME
        )
        if self._selected_name_game != configured_name_game:
            self._settings.set_preference(
                "mixNameSources/game",
                self._selected_name_game,
            )
        self._settings.set_preference(
            "mixNameSources/community", self._community_names_enabled
        )
        palette_directory = self._settings.value(
            "preview/paletteGameDirectory",
            "",
            type=str,
        )
        self._palette_directory = Path(palette_directory) if palette_directory else None
        self._palette_use_categories_enabled = self._settings.value(
            "preview/paletteUseCategories",
            True,
            type=bool,
        )
        self._voxel_view_mode = self._settings.value(
            "preview/voxelViewMode",
            "oblique",
            type=str,
        )
        if self._voxel_view_mode not in {"oblique", "free-rotation"}:
            self._voxel_view_mode = "oblique"
        palette_library_setting = self._settings.value(
            "preview/paletteLibrary",
            "[]",
            type=str,
        )
        palette_manifest_path = _palette_library_manifest_path()
        palette_manifest_existed = palette_manifest_path.exists()
        palette_manifest_rules = _read_palette_library_manifest()
        configured_palette_rules = (
            palette_manifest_rules
            if palette_manifest_rules is not None
            else _read_palette_library_setting(palette_library_setting)
        )
        migrated_palette_rules = _migrate_user_palette_rules(
            configured_palette_rules
        )
        self._palette_library_rules = migrated_palette_rules
        serialized_palette_rules = _serialize_palette_library_setting(
            migrated_palette_rules
        )
        if serialized_palette_rules != palette_library_setting:
            self._settings.set_preference(
                "preview/paletteLibrary",
                serialized_palette_rules,
            )
        if not palette_manifest_existed or (
            palette_manifest_rules is not None
            and migrated_palette_rules != palette_manifest_rules
        ):
            try:
                _write_palette_library_manifest(migrated_palette_rules)
            except OSError:
                pass
        palette_theater = self._settings.value(
            "preview/paletteTheater",
            "auto",
            type=str,
        )
        self._palette_theater = (
            palette_theater
            if palette_theater in {"auto", "tem", "sno", "urb", "des", "lun", "ubn"}
            else "auto"
        )
        self._auto_play_preferences = {
            "shp_animations": self._settings.value(
                "preview/autoPlay/shp_animations",
                self._settings.value(
                    "preview/autoPlay/animations",
                    False,
                    type=bool,
                ),
                type=bool,
            ),
            "hva_animations": self._settings.value(
                "preview/autoPlay/hva_animations",
                False,
                type=bool,
            ),
            "audio": self._settings.value("preview/autoPlay/audio", False, type=bool),
            "video": self._settings.value("preview/autoPlay/video", False, type=bool),
        }
        (
            playback_mode,
            playback_game_mode,
            playback_speed_level,
            playback_custom_speed_fps,
        ) = (
            normalize_animation_playback_preferences(
                self._settings.value(
                    "preview/animationPlayback/mode",
                    DEFAULT_ANIMATION_PLAYBACK_MODE,
                    type=str,
                ),
                self._settings.value(
                    "preview/animationPlayback/gameMode",
                    DEFAULT_ANIMATION_GAME_MODE,
                    type=str,
                ),
                self._settings.value(
                    "preview/animationPlayback/speedLevel",
                    DEFAULT_ANIMATION_SPEED_LEVEL,
                    type=int,
                ),
                self._settings.value(
                    "preview/animationPlayback/customSpeedFps",
                    DEFAULT_ANIMATION_CUSTOM_SPEED_FPS,
                    type=int,
                ),
            )
        )
        self._animation_playback_preferences = {
            "mode": playback_mode,
            "game_mode": playback_game_mode,
            "speed_level": playback_speed_level,
            "custom_speed_fps": playback_custom_speed_fps,
        }
        self._animation_fixed_interval_ms = self._settings.value(
            "preview/animationPlayback/fixedIntervalMs",
            DEFAULT_ANIMATION_FIXED_INTERVAL_MS,
            type=int,
        )
        if not (
            1
            <= self._animation_fixed_interval_ms
            <= MAX_ANIMATION_FIXED_INTERVAL_MS
        ):
            self._animation_fixed_interval_ms = DEFAULT_ANIMATION_FIXED_INTERVAL_MS
        saved_animation_loop_mode = self._settings.value(
            "preview/animationPlayback/loopMode",
            "",
            type=str,
        )
        self._animation_loop_mode = normalize_animation_loop_mode(
            saved_animation_loop_mode
        )
        animation_loop_enabled_key = (
            "preview/animationPlayback/loopEnabled"
        )
        legacy_export_loop_key = (
            SHP_FRAME_EXPORT_PREFERENCE_PREFIX + "loopAnimation"
        )
        if self._settings.contains(animation_loop_enabled_key):
            self._animation_loop_enabled = self._settings.value(
                animation_loop_enabled_key,
                DEFAULT_ANIMATION_LOOP_ENABLED,
                type=bool,
            )
        elif saved_animation_loop_mode == ANIMATION_LOOP_NONE:
            self._animation_loop_enabled = False
        elif self._settings.contains(legacy_export_loop_key):
            self._animation_loop_enabled = self._settings.value(
                legacy_export_loop_key,
                DEFAULT_ANIMATION_LOOP_ENABLED,
                type=bool,
            )
        else:
            self._animation_loop_enabled = self._settings.value(
                "preview/animationPlayback/autoLoop",
                DEFAULT_ANIMATION_LOOP_ENABLED,
                type=bool,
            )
        self._settings.set_preference(
            animation_loop_enabled_key,
            self._animation_loop_enabled,
        )
        default_background_mode = (
            "dark"
            if self.palette().color(QPalette.ColorRole.Base).lightness() < 128
            else "light"
        )
        self._preview_background_mode = self._settings.value(
            "preview/background/mode",
            default_background_mode,
            type=str,
        )
        if self._preview_background_mode not in {
            "checkerboard",
            "dark",
            "light",
            "green",
            "custom",
        }:
            self._preview_background_mode = "checkerboard"
        legacy_export_background_color_key = (
            "browser/shpFrameExport/preview/background/customColor"
        )
        legacy_export_background_color = self._settings.value(
            legacy_export_background_color_key,
            "#00a000",
            type=str,
        )
        custom_background = QColor(
            self._settings.value(
                PREVIEW_BACKGROUND_CUSTOM_COLOR_KEY,
                legacy_export_background_color,
                type=str,
            )
        )
        self._preview_background_color = (
            custom_background.name(QColor.NameFormat.HexRgb)
            if custom_background.isValid()
            else "#00a000"
        )
        if (
            not self._settings.contains(PREVIEW_BACKGROUND_CUSTOM_COLOR_KEY)
            and self._settings.contains(legacy_export_background_color_key)
        ):
            self._settings.set_preference(
                PREVIEW_BACKGROUND_CUSTOM_COLOR_KEY,
                self._preview_background_color,
            )
        self._preview_shp_shadow_color = (
            normalize_shp_shadow_color(
                self._settings.value(
                    "preview/shpShadowColor",
                    DEFAULT_SHP_SHADOW_COLOR,
                    type=str,
                )
            )
            or DEFAULT_SHP_SHADOW_COLOR
        )
        self._preview_asset_boundaries_visible = self._settings.value(
            "preview/showAssetBoundaries",
            False,
            type=bool,
        )
        self._preview_transparent_index_is_transparent = self._settings.value(
            "preview/transparentIndexIsTransparent",
            False,
            type=bool,
        )
        self._preview_exclude_empty_shp_frames = self._settings.value(
            "preview/excludeEmptySHPFrames",
            False,
            type=bool,
        )
        self._shp_segment_dropdown_wheel_disabled = self._settings.value(
            SHP_SEGMENTS_DISABLE_DROPDOWN_WHEEL_KEY,
            False,
            type=bool,
        )
        self._shp_segment_presets_exempt_from_multi_select = self._settings.value(
            SHP_SEGMENTS_PRESETS_EXEMPT_FROM_MULTI_SELECT_KEY,
            True,
            type=bool,
        )
        self._archive_loader = MixArchiveLoader(
            xcc_names_enabled=self._xcc_names_enabled,
            community_names_enabled=self._community_names_enabled,
        )
        self._archive_loader.set_active_name_game(self._selected_name_game)
        self._archive_load_session = self._archive_loader.create_session()
        self._archive_application = MixArchiveApplication(self._archive_loader)
        self._browser_application = MixBrowserFeatureApplication(self._archive_loader)
        self._application_api = MixBrowserApplication(
            archive_application=self._archive_application,
            browser_application=self._browser_application,
        )
        self._restore_active_path_key: str | None = None
        self._open_signals = _ArchiveOpenSignals(self)
        self._open_signals.completed.connect(self._on_archive_opened)
        self._preview_signals = _EntryPreviewSignals(self)
        self._preview_signals.completed.connect(self._on_entry_preview_completed)
        self._preview_signals.palette_completed.connect(
            self._on_entry_palette_update_completed
        )
        self._preview_signals.game_config_completed.connect(
            self._on_game_config_palette_update_completed
        )
        self._palette_catalog_signals = _PaletteCatalogSignals(self)
        self._palette_catalog_signals.snapshot_completed.connect(
            self._on_palette_catalog_snapshot_completed
        )
        self._palette_catalog_signals.snapshot_cache_check_completed.connect(
            self._on_palette_catalog_snapshot_cache_check_completed
        )
        self._palette_catalog_signals.snapshot_loading_started.connect(
            self._on_palette_catalog_snapshot_loading_started
        )
        self._palette_catalog_signals.completed.connect(
            self._on_palette_catalog_refresh_completed
        )
        self._developer_tools_signals = _DeveloperToolsSignals(self)
        self._developer_tools_signals.art_references_completed.connect(
            self._on_art_art_reference_scan_completed
        )
        self._developer_tools_signals.asset_navigation_completed.connect(
            self._on_developer_asset_navigation_completed
        )
        self._developer_art_reference_progress: TaskProgressDialog | None = None
        self._developer_asset_navigation_progress: TaskProgressDialog | None = None
        self._community_name_database_signals = _CommunityNameDatabaseSignals(self)
        self._community_name_database_signals.progress.connect(
            self._on_community_name_database_progress
        )
        self._community_name_database_signals.completed.connect(
            self._on_community_name_database_download_completed
        )
        self._community_name_database_signals.download_confirmation_size_completed.connect(
            self._on_community_name_database_download_confirmation_size_completed
        )
        self._directory_signals = _DirectorySignals(self)
        self._directory_signals.completed.connect(self._on_directory_loaded)
        self._search_dialogs: set[SearchResultsDialog] = set()
        self._search_progress_dialogs: dict[
            SearchResultsDialog,
            TaskProgressDialog,
        ] = {}
        self._pending_search_hit_navigations: dict[
            SearchResultsDialog,
            tuple[SearchHit, bool],
        ] = {}
        self._pending_search_hit_setups: dict[
            tuple[str, str],
            tuple[SearchHit, bool],
        ] = {}
        self._shp_frame_export_dialogs: dict[int, ShpFrameExportDialog] = {}
        self._shp_frame_export_tasks: dict[int, ShpFrameExportDialog] = {}
        self._search_copy_context: SearchResultsDialog | None = None
        self._active_search_streams: dict[
            SearchResultsDialog,
            _SearchResultStream,
        ] = {}
        self._search_signals = _SearchSignals(self)
        self._search_signals.completed.connect(self._on_recursive_search_completed)
        self._search_drag_signals = _SearchDragSignals(self)
        self._search_drag_signals.completed.connect(
            self._on_search_drag_export_completed
        )
        self._external_open_signals = _ExternalOpenSignals(self)
        self._external_open_signals.progress.connect(self._on_progress_task_progress)
        self._external_open_signals.completed.connect(self._on_external_entry_extracted)
        self._external_open_signals.file_hash_completed.connect(self._on_external_file_hash_completed)
        self._temporary_files_signals = _TemporaryFilesSignals(self)
        self._temporary_files_signals.count_completed.connect(
            self._on_temporary_file_count_completed
        )
        self._temporary_files_signals.cleanup_completed.connect(
            self._on_temporary_file_cleanup_completed
        )
        QGuiApplication.clipboard().dataChanged.connect(self._on_system_clipboard_changed)
        self._clipboard_export_signals = _ClipboardExportSignals(self)
        self._clipboard_export_signals.completed.connect(self._on_clipboard_export_completed)
        self._drag_export_signals = _DragExportSignals(self)
        self._drag_export_signals.completed.connect(self._on_drag_export_completed)
        self._file_watcher = QFileSystemWatcher(self)
        self._file_watcher.fileChanged.connect(self._queue_external_file_hash)
        self._file_watcher.directoryChanged.connect(self._queue_external_directory_hash)
        self._external_hash_timer = QTimer(self)
        self._external_hash_timer.setSingleShot(True)
        self._external_hash_timer.setInterval(350)
        self._external_hash_timer.timeout.connect(self._check_pending_external_hashes)
        self._external_poll_timer = QTimer(self)
        self._external_poll_timer.setInterval(1500)
        self._external_poll_timer.timeout.connect(self._poll_external_file_signatures)
        self._external_poll_timer.start()

        self._create_main_menus()

        self.tabs = _FixedWidthTabWidget(self)
        self.tabs.setObjectName("MixArchiveTabs")
        self.tabs.setDocumentMode(True)
        self.tabs.setMovable(True)
        self.tabs.setTabsClosable(False)
        self.tabs.tabBar().setDrawBase(False)
        self.tabs.tabBar().setFixedHeight(26)
        self.tabs.tabBar().setElideMode(Qt.TextElideMode.ElideRight)
        self.tabs.tabBar().setExpanding(False)
        self.tabs.tabBar().setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu
        )
        self.tabs.tabBar().customContextMenuRequested.connect(
            self._show_tab_context_menu
        )
        self.tabs.currentChanged.connect(self._on_current_tab_changed)
        self._search_action.setEnabled(False)
        self._sync_workspace_actions()

        self.empty_state = QLabel(self.tr("No MIX archive open"))
        self.empty_state.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.container = QWidget(self)
        self.container.setObjectName("workspacePanelArea")
        self.container_layout = QVBoxLayout(self.container)
        self.container_layout.setContentsMargins(0, 0, 0, 0)
        self._create_modified_file_banner()
        self.container_layout.addWidget(self._modified_file_banner)
        self.container_layout.addWidget(self.empty_state)
        self.container_layout.addWidget(self.tabs)
        self._window_root = QWidget(self)
        self._window_root.setObjectName("windowRoot")
        window_root_layout = QVBoxLayout(self._window_root)
        window_root_layout.setContentsMargins(0, 0, 0, 0)
        window_root_layout.setSpacing(0)
        window_root_layout.addWidget(self._window_title_bar)
        window_root_layout.addWidget(self.container, 1)
        self.setCentralWidget(self._window_root)
        # Prime the top-level surface before it is shown. Qt hides
        # and recreates that native window if its first QOpenGLWidget is added
        # later, which would expose the desktop during preview construction.
        self._voxel_surface_anchor = QOpenGLWidget(self.tabs)
        self._voxel_surface_anchor.setObjectName("VoxelPreviewSurfaceAnchor")
        self._voxel_surface_anchor.hide()
        self._configure_application_status_bar()
        self._sync_empty_state()
        self._register_drop_targets(self)
        self._window_resize_controller = FramelessWindowResizeController(self)

    def prewarm_voxel_renderer(self) -> None:
        self._voxel_renderer_resources.initialize()

    def start_deferred_startup_work(self) -> None:
        if self._deferred_startup_work_started:
            return
        self._deferred_startup_work_started = True
        self._name_source_prewarm_timer.start(4000)
        self._cleanup_stale_clipboard_exports()

    def preload_game_palette_catalog_snapshot(self) -> None:
        if self._palette_directory is not None:
            self._ensure_game_palette_catalog_snapshot(self._palette_directory)

    def _prewarm_name_sources_when_idle(self) -> None:
        if self._name_source_prewarm_started:
            return
        if (
            self._pending_paths
            or self._directory_futures
            or self._preview_futures
            or self._pending_preview_start is not None
            or self._open_progress_tasks
            or self._progress_tasks
            or self._palette_catalog_preloads
            or self._palette_catalog_progress
        ):
            self._name_source_prewarm_timer.start(1000)
            return
        self._name_source_prewarm_started = True
        self._startup_executor.submit(self._archive_loader.prewarm_name_sources)

    def _create_main_menus(self) -> None:
        menu_bar = self._menu_bar
        menu_bar.setObjectName("applicationMenuBar")
        file_menu = RoundedMenu(self.tr("File"), menu_bar)
        menu_bar.addMenu(file_menu)
        edit_menu = RoundedMenu(self.tr("Edit / 编辑"), menu_bar)
        menu_bar.addMenu(edit_menu)
        self._game_selection_action = QAction(self.tr("Game..."), self)
        self._game_selection_action.triggered.connect(self._open_game_selection)
        menu_bar.addAction(self._game_selection_action)
        help_menu = RoundedMenu(self.tr("Help"), menu_bar)
        menu_bar.addMenu(help_menu)

        self._create_mix_action = QAction(self.tr("Create MIX Archive"), self)
        self._create_mix_action.triggered.connect(self._create_mix)
        self._save_mix_action = self._interaction_help.create_action(
            self,
            entry_id="mix-browser.save-runtime-mix",
            text=self.tr("Save MIX..."),
            shortcut=QKeySequence.StandardKey.Save,
            description=self.tr("Choose a file path for a newly created MIX archive."),
            group=self.tr("Keyboard shortcuts"),
        )
        self._save_mix_action.triggered.connect(self._save_mix)
        self.addAction(self._save_mix_action)
        self._save_mix_as_action = self._interaction_help.create_action(
            self,
            entry_id="mix-browser.save-mix-as",
            text=self.tr("Save MIX As..."),
            shortcut=QKeySequence.StandardKey.SaveAs,
            description=self.tr("Save the open MIX archive to another file path."),
            group=self.tr("Keyboard shortcuts"),
        )
        self._save_mix_as_action.triggered.connect(self._save_mix_as)
        self.addAction(self._save_mix_as_action)
        self._new_file_action = QAction(self.tr("New File Here (including MIX)..."), self)
        self._new_file_action.setToolTip(self.tr("Create an empty file or MIX archive in the active location"))
        self._new_file_action.triggered.connect(self._create_file_entry)
        self._new_folder_action = QAction(self.tr("New Folder Here..."), self)
        self._new_folder_action.triggered.connect(self._create_directory_entry)
        self._add_files_action = QAction(self.tr("Add Files Here..."), self)
        self._add_files_action.triggered.connect(self._choose_files_to_add)
        self._open_archives_action = QAction(self.tr("Open MIX File..."), self)
        self._open_archives_action.triggered.connect(self._choose_archives)
        self._open_directory_action = QAction(self.tr("Open Folder..."), self)
        self._open_directory_action.triggered.connect(self._choose_directory)
        self._open_game_directory_action = QAction(self.tr("Open Game Folder"), self)
        self._open_game_directory_action.triggered.connect(self._open_game_directory)

        self._copy_action = self._interaction_help.create_action(
            self,
            entry_id="mix-browser.copy-browser-items",
            text=self.tr("Copy"),
            shortcut=QKeySequence.StandardKey.Copy,
            description=self.tr("Copy selected browser items or search results to the system clipboard."),
            group=self.tr("Keyboard shortcuts"),
        )
        self._copy_action.triggered.connect(self._copy_selected_entries)
        self._paste_action = self._interaction_help.create_action(
            self,
            entry_id="mix-browser.paste-browser-items",
            text=self.tr("Paste"),
            shortcut=QKeySequence.StandardKey.Paste,
            description=self.tr("Paste files from the system clipboard or copied MIX entries into the active location."),
            group=self.tr("Keyboard shortcuts"),
        )
        self._paste_action.triggered.connect(self._paste_selected_entries)
        self._rename_action = self._interaction_help.create_action(
            self,
            entry_id="mix-browser.rename-browser-item",
            text=self.tr("Rename"),
            shortcut="F2",
            description=self.tr("Rename the selected filesystem item or MIX entry."),
            group=self.tr("Keyboard shortcuts"),
        )
        self._rename_action.triggered.connect(self._rename_selected_entry)
        self._delete_action = self._interaction_help.create_action(
            self,
            entry_id="mix-browser.delete-browser-items",
            text=self.tr("Delete"),
            shortcut=QKeySequence.StandardKey.Delete,
            description=self.tr("Delete the selected filesystem items or MIX entries."),
            group=self.tr("Keyboard shortcuts"),
        )
        self._delete_action.triggered.connect(self._delete_selected_entries)
        for action in (
            self._copy_action,
            self._paste_action,
            self._rename_action,
            self._delete_action,
        ):
            self.addAction(action)
            edit_menu.addAction(action)

        self._search_action = self._interaction_help.create_action(
            self,
            entry_id="mix-browser.recursive-search",
            text=self.tr("Search from Root..."),
            shortcut=QKeySequence.StandardKey.Find,
            description=self.tr("Search recursively from the current root."),
            group=self.tr("Keyboard shortcuts"),
        )
        self._search_action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.addAction(self._search_action)
        self._search_action.triggered.connect(self._open_recursive_search)
        self._preferences_action = QAction(
            self.tr("Preferences... / 首选项..."), self
        )
        self._preferences_action.triggered.connect(self._open_preferences)
        self._about_action = QAction(
            self.tr("About {0}...").format(APPLICATION_DISPLAY_NAME),
            self,
        )
        self._about_action.triggered.connect(self._open_about)
        self._version_updates_action = QAction(
            self.tr("What's New in {0}...").format(
                format_display_version(__version__)
            ),
            self,
        )
        self._version_updates_action.triggered.connect(self._open_version_updates)
        self._interaction_guide_action = QAction(
            self.tr("Interaction Guide..."),
            self,
        )
        self._interaction_guide_action.triggered.connect(
            self._show_interaction_guide
        )
        self._interaction_guide_button = InteractionHelpButton(
            self._interaction_help,
            self.tr("Interaction guide"),
            self._window_title_bar,
            align_popup_right=True,
            size=30,
        )
        title_bar_layout = self._window_title_bar.layout()
        if self._developer_tools_enabled:
            self._developer_menu_button = QToolButton(self._window_title_bar)
            self._developer_menu_button.setText(self.tr("Developer Mode"))
            self._developer_menu_button.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonTextOnly
            )
            self._developer_menu_button.setPopupMode(
                QToolButton.ToolButtonPopupMode.InstantPopup
            )
            self._developer_menu_button.setFixedHeight(30)
            developer_menu = RoundedMenu(self._developer_menu_button)
            self._developer_options_action = QAction(
                self.tr("Developer Options..."), self
            )
            self._developer_options_action.triggered.connect(
                self._open_developer_options
            )
            self._art_art_check_action = QAction(
                self.tr("art-to-art Segment Check..."), self
            )
            self._art_art_check_action.triggered.connect(
                self._open_art_art_reference_check
            )
            developer_menu.addAction(self._developer_options_action)
            developer_menu.addAction(self._art_art_check_action)
            self._developer_menu_button.setMenu(developer_menu)
            title_bar_layout.insertWidget(
                title_bar_layout.indexOf(self._window_minimize_button),
                self._developer_menu_button,
            )
        title_bar_layout.insertWidget(
            title_bar_layout.indexOf(self._window_minimize_button),
            self._interaction_guide_button,
        )
        self._palette_naming_guide_action = QAction(
            self.tr("Asset Filename Guide for INI Palette References..."),
            self,
        )
        self._palette_naming_guide_action.triggered.connect(
            self._open_palette_naming_guide
        )
        self._preview_support_action = QAction(
            self.tr("Preview Support..."),
            self,
        )
        self._preview_support_action.triggered.connect(self._open_preview_support)

        for action in (
            self._create_mix_action,
            self._save_mix_action,
            self._save_mix_as_action,
        ):
            file_menu.addAction(action)
        file_menu.addSeparator()
        for action in (
            self._new_file_action,
            self._new_folder_action,
            self._add_files_action,
        ):
            file_menu.addAction(action)
        file_menu.addSeparator()
        for action in (
            self._open_archives_action,
            self._open_directory_action,
            self._open_game_directory_action,
        ):
            file_menu.addAction(action)
        edit_menu.addSeparator()
        edit_menu.addAction(self._search_action)
        edit_menu.addSeparator()
        edit_menu.addAction(self._preferences_action)
        help_menu.addAction(self._interaction_guide_action)
        help_menu.addSeparator()
        help_menu.addAction(self._version_updates_action)
        help_menu.addSeparator()
        help_menu.addAction(self._preview_support_action)
        help_menu.addAction(self._palette_naming_guide_action)
        help_menu.addSeparator()
        help_menu.addAction(self._about_action)
        self._sync_workspace_actions()

    def _create_window_title_bar(self) -> None:
        title_bar = FramelessTitleBar(
            self,
            maximize_on_double_click=True,
        )
        title_bar.setObjectName("windowTitleBar")
        title_bar.setFixedHeight(38)
        layout = QHBoxLayout(title_bar)
        layout.setContentsMargins(10, 0, 0, 0)
        layout.setSpacing(8)

        icon_label = QLabel(title_bar)
        icon_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        icon_label.setFixedSize(18, 18)
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label.setScaledContents(False)
        icon_label.setPixmap(
            self.windowIcon().pixmap(
                QSize(16, 16),
                self.devicePixelRatioF(),
            )
        )
        self._window_icon_label = icon_label
        self._window_icon_screen_signal_connected = False
        layout.addWidget(icon_label)

        title_menu_group = QWidget(title_bar)
        title_menu_layout = QHBoxLayout(title_menu_group)
        title_menu_layout.setContentsMargins(0, 0, 0, 0)
        title_menu_layout.setSpacing(2)

        self._window_title_label = QLabel(self.windowTitle(), title_menu_group)
        self._window_title_label.setObjectName("windowTitleLabel")
        self._window_title_label.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents
        )
        self._window_title_label.setSizePolicy(
            QSizePolicy.Policy.Fixed,
            QSizePolicy.Policy.Fixed,
        )
        self._window_title_label.setMaximumWidth(260)
        self._window_title_label.setToolTip(self.windowTitle())
        self._window_title_label.setAccessibleName(self.windowTitle())
        title_menu_layout.addWidget(self._window_title_label)

        menu_container = QWidget(title_menu_group)
        menu_container.setObjectName("titleBarMenuContainer")
        menu_container.setFixedHeight(38)
        menu_layout = QVBoxLayout(menu_container)
        menu_layout.setContentsMargins(0, 6, 0, 0)
        menu_layout.setSpacing(0)

        self._menu_bar = QMenuBar(menu_container)
        self._menu_bar.setObjectName("applicationMenuBar")
        self._menu_bar.setFixedHeight(32)
        self._menu_bar.setSizePolicy(
            QSizePolicy.Policy.Fixed,
            QSizePolicy.Policy.Fixed,
        )
        menu_layout.addWidget(self._menu_bar)
        title_menu_layout.addWidget(menu_container)
        layout.addWidget(title_menu_group)
        layout.addStretch(1)

        minimize_button = self._create_window_control_button(
            title_bar,
            object_name="windowMinimizeButton",
            tooltip=self.tr("Minimize"),
            icon_name="minimize",
        )
        minimize_button.clicked.connect(self.showMinimized)
        layout.addWidget(minimize_button)
        self._window_minimize_button = minimize_button

        self._maximize_button = self._create_window_control_button(
            title_bar,
            object_name="windowMaximizeButton",
            tooltip=self.tr("Maximize"),
            icon_name="maximize",
        )
        self._maximize_button.clicked.connect(self._toggle_maximized)
        layout.addWidget(self._maximize_button)

        close_icon = QIcon()
        close_icon.addFile(
            str(_WINDOW_CONTROL_ICON_DIR / "close.svg"),
            QSize(24, 24),
            QIcon.Mode.Normal,
        )
        close_icon.addFile(
            str(_WINDOW_CONTROL_ICON_DIR / "close-hover.svg"),
            QSize(24, 24),
            QIcon.Mode.Active,
        )
        close_button = self._create_window_control_button(
            title_bar,
            object_name="windowCloseButton",
            tooltip=self.tr("Close"),
            icon=close_icon,
            rounded_top_right_hover=True,
        )
        close_button.clicked.connect(self.close)
        layout.addWidget(close_button)
        self._window_title_bar = title_bar
        self._update_window_control_state()

    def _create_window_control_button(
        self,
        parent: QWidget,
        *,
        object_name: str,
        tooltip: str,
        icon_name: str | None = None,
        icon: QIcon | None = None,
        rounded_top_right_hover: bool = False,
    ) -> QToolButton:
        button_class = (
            _WindowCloseButton
            if rounded_top_right_hover
            else QToolButton
        )
        button = button_class(parent)
        button.setObjectName(object_name)
        button.setProperty("flatButton", True)
        button.setToolTip(tooltip)
        button.setAccessibleName(tooltip)
        button.setIcon(
            icon
            if icon is not None
            else QIcon(str(_WINDOW_CONTROL_ICON_DIR / f"{icon_name}.svg"))
        )
        button.setIconSize(QSize(12, 12))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        button.setAutoRaise(True)
        button.setFixedSize(46, 37)
        return button

    def _toggle_maximized(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()
        self._update_window_control_state()

    def _update_window_control_state(self) -> None:
        button = getattr(self, "_maximize_button", None)
        if button is None:
            return
        maximized = self.isMaximized()
        tooltip = self.tr("Restore") if maximized else self.tr("Maximize")
        button.setIcon(
            QIcon(
                str(
                    _WINDOW_CONTROL_ICON_DIR
                    / ("restore.svg" if maximized else "maximize.svg")
                )
            )
        )
        button.setToolTip(tooltip)
        button.setAccessibleName(tooltip)

    def _show_interaction_guide(self) -> None:
        self._interaction_guide_button.show_help()

    def _open_developer_options(self) -> None:
        if not self._developer_tools_enabled:
            return
        dialog = DeveloperOptionsDialog(
            fallback_palette_search_enabled=self._developer_fallback_palette_search_enabled,
            version_update_controls_enabled=self._developer_version_update_controls_enabled,
            container_association_diagnostics_enabled=(
                self._developer_container_association_diagnostics_enabled
            ),
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self._developer_fallback_palette_search_enabled = (
            dialog.fallback_palette_search.isChecked()
        )
        self._developer_version_update_controls_enabled = (
            dialog.version_update_controls.isChecked()
        )
        self._developer_container_association_diagnostics_enabled = (
            dialog.container_association_diagnostics.isChecked()
        )

    def _open_art_art_reference_check(self) -> None:
        if not self._developer_tools_enabled:
            return
        directory = self._palette_directory
        if directory is None or not directory.is_dir():
            QMessageBox.information(
                self,
                self.tr("Art-to-Art Segment Check"),
                self.tr("Set a game directory before running the cached configuration check."),
            )
            return
        if self._developer_art_reference_progress is not None:
            return
        search_roots = self._art_asset_search_roots()
        cancellation = TaskCancellationToken()
        progress = TaskProgressDialog(
            self._progress_controller,
            self.tr("Checking Art-to-Art References"),
            self.tr("Reading cached Art configuration and checking asset targets..."),
            toast_subject=self.tr("Art-to-Art Reference Check"),
            mode=ProgressMode.INDETERMINATE,
            cancel_callback=cancellation.cancel,
            parent=self,
        )
        self._developer_art_reference_progress = progress
        progress.open()
        future = self._task_executor.submit(
            scan_cached_art_art_references_and_assets,
            directory,
            search_roots,
            self._archive_loader,
            cancellation_requested=cancellation.is_cancelled,
        )
        future.add_done_callback(
            lambda completed, task_dialog=progress: self._forward_art_art_reference_scan(
                task_dialog,
                completed,
            )
        )

    def _forward_art_art_reference_scan(
        self,
        progress: TaskProgressDialog,
        future: Future,
    ) -> None:
        try:
            result = future.result()
        except (CancelledError, InterruptedError):
            result = None
            error = "cancelled"
        except Exception as exc:
            result = None
            error = str(exc)
        else:
            error = ""
        try:
            self._developer_tools_signals.art_references_completed.emit(
                progress,
                result,
                error,
            )
        except RuntimeError:
            return

    @Slot(object, object, str)
    def _on_art_art_reference_scan_completed(
        self,
        progress_value: object,
        result_value: object,
        error: str,
    ) -> None:
        if not isinstance(progress_value, TaskProgressDialog):
            return
        progress = progress_value
        if self._developer_art_reference_progress is progress:
            self._developer_art_reference_progress = None
        result = (
            result_value
            if isinstance(result_value, ArtArtReferenceScanResult)
            else ArtArtReferenceScanResult((), frozenset(), ())
        )
        shown = False

        def present() -> None:
            nonlocal shown
            if shown:
                return
            shown = True
            if error == "cancelled":
                return
            if error:
                QMessageBox.warning(
                    self,
                    self.tr("Art-to-Art Segment Check"),
                    self.tr("The cached configuration check failed: {0}").format(error),
                )
                return
            dialog = ArtArtReferenceDialog(
                result.references,
                jump_requested=lambda asset, roots=result.search_roots: self._navigate_to_art_asset(
                    asset,
                    search_roots=roots,
                ),
                available_assets=result.available_assets,
                parent=self,
            )
            dialog.setModal(False)
            dialog.setWindowModality(Qt.WindowModality.NonModal)
            dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
            dialog.show()
            dialog.raise_()
            dialog.activateWindow()

        progress.hidden.connect(present)
        progress.helper_unavailable.connect(present)
        progress.finish(show_toast=False, dismiss_delay_ms=0)

    # @arch mix-browser.active-search-root utility | en: Resolves the root used by recursive search from the active browser page | zh: 根据当前浏览器页面解析递归搜索使用的根目录
    def _active_recursive_search_root(self) -> SearchRoot | None:
        page = self.tabs.currentWidget()
        if not isinstance(page, (MixArchivePage, DirectoryBrowserPage)):
            return None
        while page.ancestors:
            root_page = self._pages_by_path.get(page.ancestors[0][0])
            if not isinstance(root_page, (MixArchivePage, DirectoryBrowserPage)):
                break
            page = root_page

        if isinstance(page, DirectoryBrowserPage):
            return SearchRoot(
                directory=DirectoryPageLocation(
                    page.directory,
                    page.path_key,
                    page.display_title,
                    page.ancestors,
                )
            )
        return SearchRoot(
            archive=ArchivePageLocation(
                page.archive,
                page.path_key,
                page.display_title,
                page.location_text,
                page.ancestors,
            )
        )

    def _game_directory_search_root(self) -> SearchRoot | None:
        directory = self._palette_directory
        if directory is None or not directory.is_dir():
            return None
        root_path = directory.resolve()
        return SearchRoot(
            directory=DirectoryPageLocation(
                root_path,
                str(root_path).casefold(),
                root_path.name or str(root_path),
                (),
            )
        )

    def _art_asset_search_roots(self) -> tuple[SearchRoot, ...]:
        roots: list[SearchRoot] = []
        labels: set[str] = set()
        for root in (
            self._active_recursive_search_root(),
            self._game_directory_search_root(),
        ):
            if root is None or root.label.casefold() in labels:
                continue
            roots.append(root)
            labels.add(root.label.casefold())
        return tuple(roots)

    def _navigate_to_art_asset(
        self,
        asset_name: str,
        *,
        search_roots: tuple[SearchRoot, ...] | None = None,
    ) -> None:
        if not asset_name or self._developer_asset_navigation_progress is not None:
            return
        roots = (
            search_roots
            if search_roots is not None
            else self._art_asset_search_roots()
        )
        if not roots:
            self.statusBar().showMessage(
                self.tr("Set a game directory before jumping to an Art asset."),
                5000,
            )
            return
        cancellation = TaskCancellationToken()
        progress = TaskProgressDialog(
            self._progress_controller,
            self.tr("Locating Art Asset"),
            self.tr("Searching available locations for {0}...").format(asset_name),
            toast_subject=self.tr("Art Asset Search"),
            mode=ProgressMode.INDETERMINATE,
            cancel_callback=cancellation.cancel,
            parent=self,
        )
        self._developer_asset_navigation_progress = progress
        progress.open()
        future = self._task_executor.submit(
            search_art_asset_in_roots,
            asset_name,
            roots,
            self._archive_loader,
            cancellation_requested=cancellation.is_cancelled,
        )
        future.add_done_callback(
            lambda completed, task_dialog=progress, requested=asset_name: self._forward_developer_asset_navigation(
                task_dialog,
                requested,
                completed,
            )
        )

    def _forward_developer_asset_navigation(
        self,
        progress: TaskProgressDialog,
        asset_name: str,
        future: Future,
    ) -> None:
        try:
            outcome = future.result()
        except (CancelledError, InterruptedError):
            outcome = None
            error = "cancelled"
        except Exception as exc:
            outcome = None
            error = str(exc)
        else:
            error = ""
        try:
            self._developer_tools_signals.asset_navigation_completed.emit(
                progress,
                (asset_name, outcome),
                error,
            )
        except RuntimeError:
            return

    @Slot(object, object, str)
    def _on_developer_asset_navigation_completed(
        self,
        progress_value: object,
        result_value: object,
        error: str,
    ) -> None:
        if not isinstance(progress_value, TaskProgressDialog):
            return
        progress = progress_value
        if self._developer_asset_navigation_progress is progress:
            self._developer_asset_navigation_progress = None
        asset_name = ""
        outcome = None
        if isinstance(result_value, tuple) and len(result_value) == 2:
            asset_name = str(result_value[0])
            outcome = result_value[1]
        shown = False

        def present() -> None:
            nonlocal shown
            if shown:
                return
            shown = True
            if error == "cancelled":
                return
            if error:
                self.statusBar().showMessage(
                    self.tr("Could not search for {0}: {1}").format(asset_name, error),
                    7000,
                )
                return
            if not isinstance(outcome, SearchOutcome) or not outcome.hits:
                self.statusBar().showMessage(
                    self.tr("The referenced Art asset was not found: {0}").format(
                        asset_name
                    ),
                    7000,
                )
                return
            self._show_search_hit(outcome.hits[0])

        progress.hidden.connect(present)
        progress.helper_unavailable.connect(present)
        progress.finish(show_toast=False, dismiss_delay_ms=0)

    def _navigate_to_config_source(self, source: str) -> None:
        if not source:
            return
        source_parts = source.split("!")
        root_path = Path(source_parts[0])
        if len(source_parts) == 1:
            if root_path.is_file():
                self._show_search_hit(
                    SearchHit(root_path.name, "INI", physical_path=root_path),
                )
            return
        try:
            session = self._archive_loader.create_session()
            archive = session.load(root_path)
            root_key = str(root_path.resolve()).casefold()
            location = ArchivePageLocation(
                archive,
                root_key,
                root_path.name,
                str(root_path),
                (),
            )
            locations = [location]
            for nested_name in source_parts[1:-1]:
                entry = next(
                    (
                        candidate
                        for candidate in archive.entries
                        if Path((candidate.name or "").replace("\\", "/")).name.casefold()
                        == nested_name.casefold()
                    ),
                    None,
                )
                if entry is None:
                    return
                archive = session.load_nested(archive, entry)
                location = ArchivePageLocation(
                    archive,
                    f"{location.key}!{entry.file_id:08x}",
                    nested_name,
                    f"{location.location_text} > {nested_name}",
                    (*location.ancestors, (location.key, location.title)),
                )
                locations.append(location)
            entry = next(
                (
                    candidate
                    for candidate in archive.entries
                    if Path((candidate.name or "").replace("\\", "/")).name.casefold()
                    == source_parts[-1].casefold()
                ),
                None,
            )
            if entry is None:
                return
            self._show_search_hit(
                SearchHit(
                    "!".join(source_parts),
                    "INI",
                    archive_chain=tuple(locations),
                    entry_id=entry.file_id,
                )
            )
        except (OSError, ValueError):
            self.statusBar().showMessage(
                self.tr("The configuration source is no longer available."),
                5000,
            )

    def _open_about(self) -> None:
        dialog = AboutDialog(self)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def _open_version_updates(self) -> None:
        self._present_version_updates(
            show_dont_show_again=(
                self._developer_tools_enabled
                and self._developer_version_update_controls_enabled
            )
        )

    def show_startup_version_updates(self) -> None:
        dismissed_key = f"startup/versionUpdatesDismissed/{__version__}"
        if self._settings.value(dismissed_key, False, type=bool):
            return
        if (
            not self.isVisible()
            or QApplication.activeModalWidget() is not None
            or self._pending_paths
            or self._directory_futures
            or self._preview_futures
            or self._pending_preview_start is not None
            or self._open_progress_tasks
            or self._progress_tasks
            or self._palette_catalog_preloads
            or self._palette_catalog_progress
        ):
            QTimer.singleShot(500, self.show_startup_version_updates)
            return
        self._present_version_updates(
            show_dont_show_again=(
                not self._developer_tools_enabled
                or self._developer_version_update_controls_enabled
            )
        )

    def _present_version_updates(self, *, show_dont_show_again: bool) -> None:
        dialog = VersionUpdatesDialog(
            show_dont_show_again=show_dont_show_again,
            parent=self,
        )
        dialog.exec()
        if show_dont_show_again:
            dismissed_key = f"startup/versionUpdatesDismissed/{__version__}"
            self._settings.set_state(dismissed_key, dialog.dont_show_again)
            self._settings.sync()

    def _open_preview_support(self) -> None:
        PreviewSupportDialog(self).exec()

    def _current_shp_export_source(
        self,
        page,
    ) -> tuple[str, EntryPreviewResult] | None:
        result = page.preview.shp_export_result()
        entry = page.preview_entry
        if result is None or entry is None:
            return None
        if isinstance(entry, MixEntry):
            source_name = entry.name or f"{entry.file_id:08X}.shp"
        else:
            source_name = entry.path.name
        return source_name, result

    def _open_shp_frame_export(
        self,
        page,
        *,
        _setup_ready: bool = False,
    ) -> ShpFrameExportDialog | None:
        source = self._current_shp_export_source(page)
        if source is None:
            return None
        dialog_key = id(page)
        existing_dialog = self._shp_frame_export_dialogs.get(dialog_key)
        if existing_dialog is not None:
            existing_dialog.show()
            existing_dialog.raise_()
            existing_dialog.activateWindow()
            return None

        if not _setup_ready:
            self._run_with_setup_progress(
                self.tr("Preparing SHP Frame Export"),
                self.tr("Preparing the SHP frame export dialog..."),
                self.tr("the SHP frame export dialog"),
                lambda target=page: self._open_shp_frame_export(
                    target,
                    _setup_ready=True,
                ),
                toast_subject=self.tr("SHP Frame Export"),
                after=lambda dialog: dialog.exec()
                if isinstance(dialog, ShpFrameExportDialog)
                else None,
            )
            return None

        default_output_directory = user_data_directory() / "shp-frame-exports"
        settings_prefix = SHP_FRAME_EXPORT_PREFERENCE_PREFIX

        def export_definition(suffix: str) -> UserPreferenceDefinition:
            definition = self._settings.registry.get(settings_prefix + suffix)
            if definition is None:
                raise RuntimeError(
                    f"SHP export preference {suffix!r} is not registered."
                )
            return definition

        def read_export_value(suffix: str) -> object:
            definition = export_definition(suffix)
            return self._settings.value(
                definition.key,
                definition.default,
                type=definition.value_type,
            )

        def valid_export_choice(suffix: str) -> object:
            definition = export_definition(suffix)
            value = read_export_value(suffix)
            valid_values = {choice.value for choice in definition.choices}
            return value if value in valid_values else definition.default

        def valid_export_integer(suffix: str) -> int:
            definition = export_definition(suffix)
            value = int(read_export_value(suffix))
            if (
                definition.minimum is not None
                and definition.maximum is not None
                and definition.minimum <= value <= definition.maximum
            ):
                return value
            return int(definition.default)

        saved_output_directory = str(read_export_value("outputDirectory"))
        if not saved_output_directory.strip():
            saved_output_directory = str(default_output_directory)
        image_format = valid_export_choice("imageFormat")
        preferences = {
            "output_directory": saved_output_directory,
            "separator": str(read_export_value("separator")) or "_",
            "image_format": image_format,
            "jpeg_suffix": valid_export_choice("jpegSuffix"),
            "tiff_suffix": valid_export_choice("tiffSuffix"),
            "image_quality": valid_export_integer("imageQuality"),
            "animation_loop_enabled": self._animation_loop_enabled,
            "png_compression": valid_export_integer("pngCompression"),
            "tiff_compression": valid_export_choice("tiffCompression"),
            "gif_colors": valid_export_integer("gifColors"),
            "numbering": valid_export_choice("numbering"),
            "minimum_frame_digits": valid_export_integer("minimumFrameDigits"),
            "create_subfolder": bool(read_export_value("createSubfolder")),
            "overwrite": bool(read_export_value("overwrite")),
        }

        dialog = ShpFrameExportDialog(
            source[0],
            source[1],
            preferences,
            preview_width=page.preview.width(),
            preview_height=page.preview.height(),
            settings=self._settings,
            interaction_help=self._interaction_help,
            progress_controller=self._progress_controller,
            task_executor=self._task_executor,
            parent=self,
        )
        page.destroyed.connect(
            lambda _object=None, key=dialog_key: self._close_shp_frame_export_dialog(
                key
            )
        )
        dialog.export_requested.connect(
            lambda export_dialog=dialog: self._start_shp_frame_export(export_dialog)
        )
        dialog.animation_playback_preference_changed.connect(
            self._set_animation_playback_preferences
        )
        dialog.animation_fixed_interval_preference_changed.connect(
            self._set_animation_fixed_interval_preference
        )
        dialog.animation_loop_mode_preference_changed.connect(
            self._set_animation_loop_mode_preference
        )
        dialog.animation_loop_enabled_preference_changed.connect(
            self._set_animation_loop_enabled_preference
        )
        dialog.shp_segment_dropdown_wheel_preference_changed.connect(
            self._set_shp_segment_dropdown_wheel_disabled
        )
        dialog.shp_segment_presets_multi_select_preference_changed.connect(
            self._set_shp_segment_presets_exempt_from_multi_select
        )
        dialog.preview_background_custom_color_changed.connect(
            self._set_preview_background_custom_color
        )
        dialog.game_config_version_changed.connect(
            lambda version, target_page=page, target_dialog=dialog: self._set_export_dialog_game_config_version(
                target_page,
                target_dialog,
                version,
            )
        )
        dialog.finished.connect(
            lambda _result, key=dialog_key, export_dialog=dialog: self._remove_shp_frame_export_dialog(
                key,
                export_dialog,
            )
        )
        dialog.finished.connect(
            lambda _result, target=dialog: self._cancel_game_config_palette_update(
                target
            )
        )
        self._shp_frame_export_dialogs[dialog_key] = dialog
        return dialog

    def _remove_shp_frame_export_dialog(
        self,
        key: int,
        dialog: ShpFrameExportDialog,
    ) -> None:
        if self._shp_frame_export_dialogs.get(key) is dialog:
            self._shp_frame_export_dialogs.pop(key, None)

    def _close_shp_frame_export_dialog(self, key: int) -> None:
        dialog = self._shp_frame_export_dialogs.get(key)
        if dialog is None:
            return
        if is_qobject_valid(dialog):
            dialog.close()
        else:
            self._shp_frame_export_dialogs.pop(key, None)

    def _start_shp_frame_export(self, dialog: ShpFrameExportDialog) -> None:
        context = dialog.export_context()
        if context is None:
            return
        source_name, result, palette_index = context
        try:
            options = dialog.export_options()
            total = len(selected_shp_frame_numbers_for_result(result, options))
        except (OSError, ValueError, ApplicationApiError):
            return

        task_id, task = self._start_progress_task(
            "shp_export",
            source_name,
            self.tr("Exporting selected SHP frames..."),
            total=total,
            progress_owner=dialog,
        )
        dialog.set_export_running(True)
        self._shp_frame_export_tasks[task_id] = dialog
        report_progress = lambda completed, task_total: self._external_open_signals.progress.emit(
            task_id,
            completed,
            task_total,
        )
        task.future = self._task_executor.submit(
            self._application_api.export_shp_frames_from_preview,
            result,
            source_name,
            options,
            palette_index=palette_index,
            progress=report_progress,
            cancellation_requested=task.cancellation.is_cancelled,
        )
        task.future.add_done_callback(
            lambda completed, pending_id=task_id: self._forward_progress_task(
                pending_id,
                completed,
            )
        )

    def _open_game_selection(self) -> None:
        dialog = GameSelectionDialog(
            self._selected_name_game,
            xcc_names_enabled=self._xcc_names_enabled,
            community_names_enabled=self._community_names_enabled,
            community_database_downloaded=community_name_database_path().is_file(),
            palette_directory_configured=self._palette_directory is not None,
            parent=self,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._set_mix_name_game(dialog.selected_game)

    def _set_mix_name_game(self, game: str) -> None:
        if game == self._selected_name_game:
            return
        game_labels = {
            key: label
            for key, label, _database_group in MIX_NAME_GAME_GROUPS
        }
        game_label = QCoreApplication.translate(
            "MixNameGameLabel",
            game_labels[game],
        )
        self._selected_name_game = game
        self._settings.set_preference("mixNameSources/game", game)
        self._archive_loader.set_active_name_game(game)
        self._archive_load_session = self._archive_loader.create_session()
        self._reload_open_archives()
        if game == "ra" and (
            not self._community_names_enabled
            or not community_name_database_path().is_file()
        ):
            self.statusBar().showMessage(
                self.tr(
                    "{0} name lookup needs the optional CnCNet database. Download and enable it in Preferences > MIX Name Sources."
                ).format(game_label),
                10000,
            )

    def _open_palette_naming_guide(self) -> None:
        PaletteNamingGuideDialog(self).exec()

    # @arch mix-browser.game-directory-setup-prompt handler | en: Offers game-directory setup when no directory is configured | zh: 未设置游戏目录时提供目录设置入口
    def prompt_missing_game_directory(self) -> None:
        if self._palette_directory is not None or self._settings.value(
            "startup/dismissGameDirectoryPrompt",
            False,
            type=bool,
        ):
            return
        active_modal = QApplication.activeModalWidget()
        if active_modal is not None or not self.isActiveWindow():
            QTimer.singleShot(500, self.prompt_missing_game_directory)
            return

        message = QMessageBox(self)
        message.setIcon(QMessageBox.Icon.Information)
        message.setWindowTitle(self.tr("Game Directory Not Set"))
        message.setText(self.tr("No RA2/YR game directory is configured."))
        message.setInformativeText(
            self.tr(
                "Game files are not bundled with this application. Set your RA2/YR "
                "game directory under Preferences > Palette Sources to use its "
                "palettes and art rules in previews."
            )
        )
        set_directory_button = message.addButton(
            self.tr("Set Game Directory..."),
            QMessageBox.ButtonRole.AcceptRole,
        )
        message.addButton(
            self.tr("Later"),
            QMessageBox.ButtonRole.RejectRole,
        )
        message.setDefaultButton(set_directory_button)
        dont_show_checkbox = QCheckBox(self.tr("Don't show this again"))
        dont_show_checkbox.setChecked(False)
        message.setCheckBox(dont_show_checkbox)
        message.exec()

        if dont_show_checkbox.isChecked():
            self._settings.set_state("startup/dismissGameDirectoryPrompt", True)
            self._settings.sync()
        if message.clickedButton() is set_directory_button:
            self._open_preferences("palette")

    def _open_preferences(
        self,
        initial_tab: str = "playback",
        *,
        after_close: Callable[[], None] | None = None,
    ) -> None:
        def present(dialog: PreferencesDialog) -> None:
            try:
                self._present_preferences_dialog(
                    dialog,
                    after_close=after_close,
                )
            finally:
                # A closed dialog can remain reachable through Python reference
                # cycles. Dispose of it explicitly instead of letting cyclic GC
                # tear down its widget tree during an ancestor repolish.
                dialog.deleteLater()

        self._run_with_setup_progress(
            self.tr("Preparing Preferences"),
            self.tr("Preparing the Preferences window..."),
            self.tr("the Preferences window"),
            lambda: self._prepare_preferences_dialog(initial_tab),
            toast_subject=self.tr("Preferences"),
            after=present,
            error_presenter=self._report_preferences_open_error,
            show_toast=False,
        )

    def _report_preferences_open_error(self, error: Exception) -> None:
        if isinstance(error, ApplicationApiError):
            QMessageBox.warning(
                self,
                self.tr("System Integration"),
                self.tr(
                    "The Windows registration state could not be read: {0}"
                ).format(error.message),
            )
            return
        self.statusBar().showMessage(
            self.tr("Unable to prepare {0}: {1}").format(
                self.tr("the Preferences window"),
                str(error),
            ),
            10000,
        )

    def _prepare_preferences_dialog(
        self,
        initial_tab: str,
    ) -> PreferencesDialog:
        system_state = self._system_integration.get_state()
        logging_enabled, logging_categories = load_application_logging_preferences(
            self._settings
        )
        preference_registry = self._settings.registry
        preference_values = {
            definition.key: self._settings.value(
                definition.key,
                definition.default,
                type=definition.value_type,
            )
            for definition in preference_registry.definitions()
            if definition.editor != "custom"
        }
        preference_values.update(
            {
                "ui/language": self._ui_language,
                **{
                    f"preview/autoPlay/{key}": value
                    for key, value in self._auto_play_preferences.items()
                },
                "preview/animationPlayback/mode": self._animation_playback_preferences[
                    "mode"
                ],
                "preview/animationPlayback/gameMode": self._animation_playback_preferences[
                    "game_mode"
                ],
                "preview/animationPlayback/speedLevel": self._animation_playback_preferences[
                    "speed_level"
                ],
                "preview/animationPlayback/customSpeedFps": self._animation_playback_preferences[
                    "custom_speed_fps"
                ],
                "preview/animationPlayback/fixedIntervalMs": self._animation_fixed_interval_ms,
                "preview/animationPlayback/loopMode": self._animation_loop_mode,
                "preview/animationPlayback/loopEnabled": self._animation_loop_enabled,
                "preview/background/mode": self._preview_background_mode,
                "preview/background/customColor": self._preview_background_color,
                "preview/shpShadowColor": self._preview_shp_shadow_color,
                "preview/showAssetBoundaries": self._preview_asset_boundaries_visible,
                "preview/transparentIndexIsTransparent": self._preview_transparent_index_is_transparent,
                "preview/excludeEmptySHPFrames": self._preview_exclude_empty_shp_frames,
                "preview/paletteUseCategories": self._palette_use_categories_enabled,
                SHP_SEGMENTS_DISABLE_DROPDOWN_WHEEL_KEY: self._shp_segment_dropdown_wheel_disabled,
                SHP_SEGMENTS_PRESETS_EXEMPT_FROM_MULTI_SELECT_KEY: self._shp_segment_presets_exempt_from_multi_select,
                "preview/voxelViewMode": self._voxel_view_mode,
                "browser/searchStopOnExactNameMatch": self._settings.value(
                    "browser/searchStopOnExactNameMatch",
                    self._settings.value(
                        "browser/searchStopOnExactNameSuffix",
                        False,
                        type=bool,
                    ),
                    type=bool,
                ),
            }
        )
        dialog = PreferencesDialog(
            self._auto_play_preferences,
            self._xcc_names_enabled,
            self._community_names_enabled,
            community_name_database_path().is_file(),
            str(self._palette_directory or ""),
            self._palette_theater,
            self._palette_library_rules,
            system_state,
            logging_enabled,
            logging_categories,
            self._settings.value(
                SHOW_BASIC_OPERATION_DIALOG_ONLY_ON_ISSUES_KEY,
                False,
                type=bool,
            ),
            self._ui_language,
            self,
            interaction_help=self._interaction_help,
            preference_registry=preference_registry,
            preference_values=preference_values,
            developer_mode=self._developer_tools_enabled,
        )
        if initial_tab == "palette":
            dialog.tabs.setCurrentWidget(dialog.palette_sources_tab)
        return dialog

    def _present_preferences_dialog(
        self,
        dialog: PreferencesDialog,
        *,
        after_close: Callable[[], None] | None = None,
    ) -> None:
        dialog.system_integration.open_container_default_requested.connect(
            lambda extension, page=dialog.system_integration: self._open_container_default_from_preferences(
                extension,
                page,
            )
        )
        dialog.palette_sources.refresh_palette_requested.connect(
            lambda page=dialog.palette_sources: self._start_palette_catalog_refresh(page)
        )
        dialog.mix_name_sources.download_community_requested.connect(
            lambda page=dialog.mix_name_sources: self._request_community_name_database_download(page)
        )
        dialog.temporary_files.refresh_requested.connect(
            lambda page=dialog.temporary_files: self._count_temporary_files(page)
        )
        dialog.temporary_files.clean_requested.connect(
            lambda page=dialog.temporary_files: self._request_temporary_file_cleanup(page)
        )
        dialog.temporary_files.open_folder_requested.connect(
            self._open_temporary_file_folder
        )
        dialog.logging.open_folder_requested.connect(
            self._open_application_log_folder
        )
        self._count_temporary_files(dialog.temporary_files)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            previous_language = self._ui_language
            state_before_apply = self._system_integration.get_state()
            if not self._apply_preferences(dialog):
                if after_close is not None:
                    after_close()
                return
            current_state = self._system_integration.get_state()
            previous_handlers = state_before_apply.get(
                "container_file_associations", {}
            )
            current_handlers = current_state.get("container_file_associations", {})
            current_defaults = current_state.get("container_file_is_default", {})
            default_sample_extensions: list[str] = []
            for extension in sorted(MIX_CONTAINER_SUFFIXES):
                if (
                    not bool(previous_handlers.get(extension))
                    and bool(current_handlers.get(extension))
                ):
                    default_sample_extensions.append(extension)
                elif (
                    self._developer_tools_enabled
                    and self._developer_container_association_diagnostics_enabled
                    and bool(state_before_apply.get("container_file_is_default", {}).get(extension))
                    and not bool(current_handlers.get(extension))
                    and bool(current_defaults.get(extension))
                ):
                    default_sample_extensions.append(extension)
            if default_sample_extensions:
                setup_dialog = ContainerDefaultHandlerDialog(
                    tuple(default_sample_extensions),
                    self,
                )
                setup_dialog.open_sample_requested.connect(
                    lambda extension, target=setup_dialog: self._open_container_default_sample(
                        extension,
                        lambda result, error, suffix=extension, dialog=target: dialog.set_probe_result(
                            suffix,
                            result,
                            error,
                        ),
                    )
                )
                setup_dialog.exec()
            if self._ui_language != previous_language:
                restart_dialog = QMessageBox(self)
                restart_dialog.setIcon(QMessageBox.Icon.Question)
                restart_dialog.setWindowTitle(
                    self.tr("Restart Application / 重启应用")
                )
                restart_dialog.setText(
                    self.tr(
                        "The language selection has been saved. Restart now to apply it? / "
                        "语言设置已保存。现在重启以应用更改吗？"
                    )
                )
                restart_button = restart_dialog.addButton(
                    self.tr("Yes / 是"),
                    QMessageBox.ButtonRole.YesRole,
                )
                later_button = restart_dialog.addButton(
                    self.tr("No / 否"),
                    QMessageBox.ButtonRole.NoRole,
                )
                restart_dialog.setDefaultButton(later_button)
                restart_dialog.exec()
                if restart_dialog.clickedButton() is restart_button:
                    self.restart_requested.emit()
        if after_close is not None:
            after_close()

    def _count_temporary_files(self, page: TemporaryFilesSettingsPage) -> None:
        page.show_counting()
        future = self._task_executor.submit(
            count_temporary_files,
            self._temporary_root,
        )
        future.add_done_callback(
            lambda completed, target=page: self._forward_temporary_file_count(
                target,
                completed,
            )
        )

    def _forward_temporary_file_count(
        self,
        page: TemporaryFilesSettingsPage,
        future: Future,
    ) -> None:
        try:
            count = future.result()
        except Exception as exc:
            count = None
            error = str(exc)
        else:
            error = ""
        try:
            self._temporary_files_signals.count_completed.emit(page, count, error)
        except RuntimeError:
            return

    @Slot(object, object, str)
    def _on_temporary_file_count_completed(
        self,
        page: object,
        count: object,
        error: str,
    ) -> None:
        if not isinstance(page, TemporaryFilesSettingsPage):
            return
        try:
            if error or not isinstance(count, int):
                page.show_count_error(error or self.tr("The file count is unavailable."))
            else:
                page.show_count_result(count)
        except RuntimeError:
            return

    def _request_temporary_file_cleanup(
        self,
        page: TemporaryFilesSettingsPage,
    ) -> None:
        count = page.file_count
        if count is None:
            return
        if count <= 0:
            page.show_count_result(0)
            return

        if self._unsaved_mix_roots:
            QMessageBox.information(
                self,
                self.tr("Temporary Files"),
                self.tr("Save or close unsaved MIX archives before cleaning temporary files."),
            )
            return
        if (
            self._progress_tasks
            or self._open_progress_tasks
            or self._pending_paths
            or self._pending_drag_exports
            or self._pending_search_drag_exports
        ):
            QMessageBox.information(
                self,
                self.tr("Temporary Files"),
                self.tr("Wait for active operations to finish before cleaning temporary files."),
            )
            return

        answer = QMessageBox.question(
            self,
            self.tr("Clean Temporary Files"),
            self.tr(
                "Delete {0} temporary files? This includes files opened from MIX "
                "archives; unsaved changes in external applications will be lost."
            ).format(count),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        page.show_cleaning()
        self._remove_external_file_watches()
        future = self._task_executor.submit(
            clean_temporary_files,
            self._temporary_root,
        )
        future.add_done_callback(
            lambda completed, target=page: self._forward_temporary_file_cleanup(
                target,
                completed,
            )
        )

    def _forward_temporary_file_cleanup(
        self,
        page: TemporaryFilesSettingsPage,
        future: Future,
    ) -> None:
        try:
            result = future.result()
        except Exception as exc:
            result = None
            error = str(exc)
        else:
            error = ""
        try:
            self._temporary_files_signals.cleanup_completed.emit(page, result, error)
        except RuntimeError:
            return

    @Slot(object, object, str)
    def _on_temporary_file_cleanup_completed(
        self,
        page: object,
        result: object,
        error: str,
    ) -> None:
        if not isinstance(page, TemporaryFilesSettingsPage):
            return
        if error or not isinstance(result, TemporaryFileCleanupResult):
            self._restore_external_file_watches()
            try:
                page.show_cleanup_error(error or self.tr("Cleanup could not be completed."))
            except RuntimeError:
                pass
            return

        for path_key, tracked in tuple(self._tracked_external_files.items()):
            if tracked.path.exists():
                continue
            self._tracked_external_files.pop(path_key, None)
            self._pending_external_hashes.discard(path_key)
            self._hashing_external_files.discard(path_key)
            self._remove_modified_external_file(path_key)
        self._restore_external_file_watches()
        self._sync_modified_file_banner()
        try:
            page.show_cleanup_result(result)
        except RuntimeError:
            return

    def _remove_external_file_watches(self) -> None:
        watched_paths = tuple(
            dict.fromkeys(
                (*self._file_watcher.files(), *self._file_watcher.directories())
            )
        )
        if watched_paths:
            self._file_watcher.removePaths(list(watched_paths))

    def _restore_external_file_watches(self) -> None:
        watched_files = set(self._file_watcher.files())
        watched_directories = set(self._file_watcher.directories())
        for tracked in self._tracked_external_files.values():
            if not tracked.path.is_file():
                continue
            file_path = str(tracked.path)
            if file_path not in watched_files and self._file_watcher.addPath(file_path):
                watched_files.add(file_path)
            directory_path = str(tracked.path.parent)
            if (
                directory_path not in watched_directories
                and tracked.path.parent.is_dir()
                and self._file_watcher.addPath(directory_path)
            ):
                watched_directories.add(directory_path)

    def _open_temporary_file_folder(self) -> None:
        try:
            opened = QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(self._temporary_root))
            )
        except Exception:
            opened = False
        if not opened:
            QMessageBox.warning(
                self,
                self.tr("Temporary Files"),
                self.tr("Could not open the temporary folder:\n{0}").format(
                    self._temporary_root
                ),
            )

    def _open_application_log_folder(self) -> None:  # @arch mix-browser.open-application-log-folder handler | en: Opens the application log folder in the system file manager | zh: 在系统文件管理器中打开应用日志文件夹
        log_directory = application_log_path().parent
        try:
            opened = QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(log_directory))
            )
        except Exception:
            opened = False
        if not opened:
            QMessageBox.warning(
                self,
                self.tr("Logging"),
                self.tr("Could not open the log folder:\n{0}").format(
                    log_directory
                ),
            )

    def _apply_preferences(self, dialog: PreferencesDialog) -> bool:
        palette_page = dialog.palette_sources
        import_failures = palette_page.commit_pending_palette_imports()
        if import_failures:
            QMessageBox.warning(
                self,
                self.tr("Palette Import Failed"),
                self.tr(
                    "Could not import one or more palette files into the program's palette library:\n{0}"
                ).format("\n".join(import_failures)),
            )
            return False

        palette_library = palette_page.palette_library_rules()
        try:
            _write_palette_library_manifest(palette_library)
        except OSError as exc:
            rollback_failures = palette_page.rollback_pending_palette_imports()
            details = str(exc)
            if rollback_failures:
                details += "\n" + "\n".join(rollback_failures)
            QMessageBox.warning(
                self,
                self.tr("Palette Settings Could Not Be Saved"),
                self.tr(
                    "The palette library configuration could not be saved beside its files:\n{0}"
                ).format(details),
            )
            return False
        palette_page.finalize_pending_palette_imports()

        for preference, checkbox in dialog.auto_play_checkboxes.items():
            enabled = checkbox.isChecked()
            if enabled != self._auto_play_preferences[preference]:
                self._set_auto_play_preference(preference, enabled)

        xcc_enabled = dialog.mix_name_sources.xcc_checkbox.isChecked()
        community_enabled = dialog.mix_name_sources.community_checkbox.isChecked()
        if (xcc_enabled, community_enabled) != (
            self._xcc_names_enabled,
            self._community_names_enabled,
        ):
            self._xcc_names_enabled = xcc_enabled
            self._community_names_enabled = community_enabled
            self._settings.set_preference("mixNameSources/xcc", xcc_enabled)
            self._settings.set_preference(
                "mixNameSources/community",
                community_enabled,
            )
            self._archive_loader.set_name_sources(
                xcc=xcc_enabled,
                community=community_enabled,
            )
            self._archive_load_session = self._archive_loader.create_session()
            self._reload_open_archives()

        raw_directory = palette_page.directory_edit.text().strip()
        directory = Path(raw_directory).expanduser() if raw_directory else None
        if directory is not None:
            try:
                directory = directory.resolve()
            except OSError:
                pass
        theater = palette_page.theater_combo.currentData()
        if (
            directory != self._palette_directory
            or theater != self._palette_theater
            or palette_library != self._palette_library_rules
        ):
            self._palette_directory = directory
            self._palette_theater = theater
            self._palette_library_rules = palette_library
            if directory is not None:
                self._ensure_game_palette_catalog_snapshot(directory)
            self._settings.set_preference(
                "preview/paletteGameDirectory",
                str(directory) if directory is not None else "",
            )
            self._settings.set_preference("preview/paletteTheater", theater)
            self._settings.set_preference(
                "preview/paletteLibrary",
                _serialize_palette_library_setting(palette_library),
            )
            self._refresh_current_preview()

        ui_language = dialog.language_combo.currentData()
        if ui_language != self._ui_language:
            self._ui_language = ui_language
            self._settings.set_preference("ui/language", ui_language)

        generated_values: dict[str, object] = {}
        for page in dialog.generated_preference_pages.values():
            generated_values.update(page.values())
        self._apply_generated_preferences(generated_values)

        self._settings.set_preference(
            SHOW_BASIC_OPERATION_DIALOG_ONLY_ON_ISSUES_KEY,
            dialog.system_integration.operation_dialogs_only_on_issues_checkbox.isChecked(),
        )

        logging_enabled = dialog.logging.enabled_checkbox.isChecked()
        logging_categories = {
            category: item.checkState() == Qt.CheckState.Checked
            for category, item in dialog.logging.category_items.items()
        }
        set_application_logging_preferences(
            logging_enabled,
            logging_categories,
            settings=self._settings,
            developer_mode=self._developer_tools_enabled,
        )

        if palette_page.has_pending_user_palette_deletions:
            self._settings.sync()
            if self._settings.status() != QSettings.Status.NoError:
                QMessageBox.warning(
                    self,
                    self.tr("Settings Save Warning"),
                    self.tr(
                        "The portable palette configuration was saved, but some application preferences could not be saved."
                    ),
                )
            palette_file_removal_failures = (
                palette_page.delete_unreferenced_palette_copies(palette_library)
            )
            if palette_file_removal_failures:
                QMessageBox.warning(
                    self,
                    self.tr("Palette File Removal Failed"),
                    self.tr("Some palette copies could not be removed:\n{0}").format(
                        "\n".join(palette_file_removal_failures)
                    ),
                )

        if bool(dialog.system_integration.initial_state.get("supported")):
            registrations = dialog.system_integration.registrations()
            try:
                self._system_integration.configure(**registrations)
            except ApplicationApiError as exc:
                QMessageBox.warning(
                    self,
                    self.tr("System Integration"),
                    self.tr(
                        "Other preferences were saved, but Windows shell registration "
                        "could not be updated:\n{0}"
                    ).format(exc.message),
                )

        return True

    def _apply_generated_preferences(
        self,
        values: dict[str, object],
    ) -> None:
        palette_use_categories = bool(
            values.get(
                "preview/paletteUseCategories",
                self._palette_use_categories_enabled,
            )
        )
        if palette_use_categories != self._palette_use_categories_enabled:
            self._set_palette_use_categories_preference(palette_use_categories)

        playback = (
            str(
                values.get(
                    "preview/animationPlayback/mode",
                    self._animation_playback_preferences["mode"],
                )
            ),
            str(
                values.get(
                    "preview/animationPlayback/gameMode",
                    self._animation_playback_preferences["game_mode"],
                )
            ),
            int(
                values.get(
                    "preview/animationPlayback/speedLevel",
                    self._animation_playback_preferences["speed_level"],
                )
            ),
            int(
                values.get(
                    "preview/animationPlayback/customSpeedFps",
                    self._animation_playback_preferences["custom_speed_fps"],
                )
            ),
        )
        current_playback = (
            self._animation_playback_preferences["mode"],
            self._animation_playback_preferences["game_mode"],
            self._animation_playback_preferences["speed_level"],
            self._animation_playback_preferences["custom_speed_fps"],
        )
        if playback != current_playback:
            self._set_animation_playback_preferences(*playback)

        fixed_interval = int(
            values.get(
                "preview/animationPlayback/fixedIntervalMs",
                self._animation_fixed_interval_ms,
            )
        )
        if fixed_interval != self._animation_fixed_interval_ms:
            self._set_animation_fixed_interval_preference(fixed_interval)

        loop_mode = normalize_animation_loop_mode(
            values.get(
                "preview/animationPlayback/loopMode",
                self._animation_loop_mode,
            )
        )
        if loop_mode != self._animation_loop_mode:
            self._set_animation_loop_mode_preference(loop_mode)

        loop_enabled = bool(
            values.get(
                "preview/animationPlayback/loopEnabled",
                self._animation_loop_enabled,
            )
        )
        if loop_enabled != self._animation_loop_enabled:
            self._set_animation_loop_enabled_preference(loop_enabled)

        background_mode = str(
            values.get("preview/background/mode", self._preview_background_mode)
        )
        background_color = str(
            values.get(
                "preview/background/customColor",
                self._preview_background_color,
            )
        )
        if (background_mode, background_color) != (
            self._preview_background_mode,
            self._preview_background_color,
        ):
            self._set_preview_background_preference(
                background_mode,
                background_color,
            )

        shadow_color = str(
            values.get("preview/shpShadowColor", self._preview_shp_shadow_color)
        )
        if shadow_color != self._preview_shp_shadow_color:
            self._set_preview_shp_shadow_color(shadow_color)

        boundaries = bool(
            values.get(
                "preview/showAssetBoundaries",
                self._preview_asset_boundaries_visible,
            )
        )
        if boundaries != self._preview_asset_boundaries_visible:
            self._set_preview_asset_boundaries_visible(boundaries)

        transparent_index = bool(
            values.get(
                "preview/transparentIndexIsTransparent",
                self._preview_transparent_index_is_transparent,
            )
        )
        if transparent_index != self._preview_transparent_index_is_transparent:
            self._set_preview_transparent_index_is_transparent(transparent_index)

        exclude_empty_shp_frames = bool(
            values.get(
                "preview/excludeEmptySHPFrames",
                self._preview_exclude_empty_shp_frames,
            )
        )
        if exclude_empty_shp_frames != self._preview_exclude_empty_shp_frames:
            self._set_preview_exclude_empty_shp_frames(
                exclude_empty_shp_frames
            )

        segment_wheel_disabled = bool(
            values.get(
                SHP_SEGMENTS_DISABLE_DROPDOWN_WHEEL_KEY,
                self._shp_segment_dropdown_wheel_disabled,
            )
        )
        if segment_wheel_disabled != self._shp_segment_dropdown_wheel_disabled:
            self._set_shp_segment_dropdown_wheel_disabled(
                segment_wheel_disabled
            )

        presets_exempt = bool(
            values.get(
                SHP_SEGMENTS_PRESETS_EXEMPT_FROM_MULTI_SELECT_KEY,
                self._shp_segment_presets_exempt_from_multi_select,
            )
        )
        if presets_exempt != self._shp_segment_presets_exempt_from_multi_select:
            self._set_shp_segment_presets_exempt_from_multi_select(
                presets_exempt
            )

        voxel_mode = str(values.get("preview/voxelViewMode", self._voxel_view_mode))
        if voxel_mode != self._voxel_view_mode:
            self._set_voxel_view_mode_preference(voxel_mode)

        exact_name = bool(
            values.get(
                "browser/searchStopOnExactNameMatch",
                False,
            )
        )
        stored_exact_name = self._settings.value(
            "browser/searchStopOnExactNameMatch",
            self._settings.value(
                "browser/searchStopOnExactNameSuffix",
                False,
                type=bool,
            ),
            type=bool,
        )
        if exact_name != stored_exact_name:
            self._settings.set_preference(
                "browser/searchStopOnExactNameMatch",
                exact_name,
            )
            for search_dialog in self._search_dialogs:
                if is_qobject_valid(search_dialog):
                    search_dialog.set_stop_on_exact_name_match(exact_name)

        for key, value in values.items():
            definition = self._settings.registry.get(key)
            if definition is None or definition.editor == "custom":
                continue
            current_value = self._settings.value(
                key,
                definition.default,
                type=definition.value_type,
            )
            if current_value != value:
                self._settings.set_preference(key, value)

    def _open_container_default_sample(
        self,
        extension: str,
        result_callback: Callable[[str, str | None], None],
    ) -> None:
        probe_path: Path | None = None
        request_id: int | None = None
        try:
            probe_path = create_container_association_probe(extension)
            cleanup_container_association_probe_result(probe_path)
            self._next_container_probe_request_id += 1
            request_id = self._next_container_probe_request_id
            self._pending_container_probe_results[probe_path] = (
                result_callback,
                request_id,
            )
            if not self._container_probe_result_timer.isActive():
                self._container_probe_result_timer.start()
            self._system_integration.open_container_file_with_windows_default(
                probe_path
            )
        except (OSError, ApplicationApiError) as exc:
            if probe_path is not None:
                self._pending_container_probe_results.pop(probe_path, None)
                cleanup_container_association_probe_result(probe_path)
            if not self._pending_container_probe_results:
                self._container_probe_result_timer.stop()
            result_callback("error", getattr(exc, "message", str(exc)))
            return

        QTimer.singleShot(
            60_000,
            lambda sample=probe_path, identifier=request_id: self._expire_container_probe_result(
                sample,
                identifier,
            ),
        )

    def _poll_container_probe_results(self) -> None:
        for probe_path, (callback, _request_id) in tuple(
            self._pending_container_probe_results.items()
        ):
            result = consume_container_association_probe_result(probe_path)
            if result is None:
                continue
            self._pending_container_probe_results.pop(probe_path, None)
            cleanup_container_association_probe_result(probe_path)
            try:
                callback(result, None)
            except RuntimeError:
                continue
        if not self._pending_container_probe_results:
            self._container_probe_result_timer.stop()

    def _expire_container_probe_result(
        self,
        probe_path: Path,
        request_id: int | None,
    ) -> None:
        pending = self._pending_container_probe_results.get(probe_path)
        if pending is None or pending[1] != request_id:
            return
        self._pending_container_probe_results.pop(probe_path, None)
        cleanup_container_association_probe_result(probe_path)
        callback, _request_id = pending
        try:
            callback("timeout", None)
        except RuntimeError:
            pass
        if not self._pending_container_probe_results:
            self._container_probe_result_timer.stop()

    def _open_container_default_from_preferences(
        self,
        extension: str,
        settings_page: SystemIntegrationSettingsPage,
    ) -> None:
        try:
            state = self._system_integration.configure(
                container_file_associations={extension: True}
            )
        except ApplicationApiError as exc:
            QMessageBox.warning(
                self,
                self.tr("System Integration"),
                self.tr("The {0} handler could not be registered: {1}").format(
                    extension, exc.message
                ),
            )
            return

        settings_page.update_container_file_state(extension, state)
        settings_page.set_probe_pending(extension)
        self._open_container_default_sample(
            extension,
            lambda result, error: settings_page.set_probe_result(
                extension,
                result,
                error,
            ),
        )

    def _load_browser_type_filters(self) -> set[str]:
        raw = self._settings.value("browser/visibleTypeFiltersV2", None)
        legacy_setting = raw is None
        if legacy_setting:
            raw = self._settings.value("browser/visibleTypeFilters", None)
        if raw is None:
            raw = self._settings.value("browser/filterBarTypes", "", type=str)
        if not raw:
            return set(DEFAULT_VISIBLE_BROWSER_TYPE_FILTERS)
        try:
            values = json.loads(raw)
        except (TypeError, ValueError):
            return set(DEFAULT_VISIBLE_BROWSER_TYPE_FILTERS)
        if not isinstance(values, list):
            return set(DEFAULT_VISIBLE_BROWSER_TYPE_FILTERS)
        selected = {
            value
            for value in values
            if isinstance(value, str) and value in CONFIGURABLE_BROWSER_TYPE_FILTERS
        }
        if legacy_setting:
            selected.difference_update({"Folder", "MIX"})
        selected.add(OTHER_FILE_TYPE_FILTER)
        return selected

    def _configure_entry_type_filters(self, entry_table: EntryTable) -> None:
        entry_table.set_visible_type_filters(self._visible_browser_type_filters)
        entry_table.visible_type_filters_changed.connect(
            self._save_browser_type_filters
        )

    def _save_browser_type_filters(self, values: object) -> None:
        if not isinstance(values, (set, frozenset)):
            return
        selected = set(values) & set(CONFIGURABLE_BROWSER_TYPE_FILTERS)
        selected.add(OTHER_FILE_TYPE_FILTER)
        if selected == self._visible_browser_type_filters:
            return

        self._visible_browser_type_filters = selected
        type_order = tuple(
            dict.fromkeys(
                (
                    *DEFAULT_VISIBLE_BROWSER_TYPE_FILTERS,
                    *CONFIGURABLE_BROWSER_TYPE_FILTERS,
                )
            )
        )
        self._settings.set_state(
            "browser/visibleTypeFiltersV2",
            json.dumps([key for key in type_order if key in selected]),
        )
        for page in tuple(self._pages_by_path.values()):
            page.entry_table.set_visible_type_filters(selected)
        for dialog in tuple(self._search_dialogs):
            dialog.set_visible_type_filters(selected)

    def _set_auto_play_preference(self, preference: str, enabled: bool) -> None:
        self._auto_play_preferences[preference] = enabled
        self._settings.set_preference(
            f"preview/autoPlay/{preference}",
            enabled,
        )
        for page in self._pages_by_path.values():
            self._apply_auto_play_preferences(page)

    def _set_animation_playback_preferences(
        self,
        mode: str,
        game_mode: str,
        speed_level: int,
        custom_speed_fps: int,
    ) -> None:
        mode, game_mode, speed_level, custom_speed_fps = (
            normalize_animation_playback_preferences(
                mode,
                game_mode,
                speed_level,
                custom_speed_fps,
            )
        )
        preferences = {
            "mode": mode,
            "game_mode": game_mode,
            "speed_level": speed_level,
            "custom_speed_fps": custom_speed_fps,
        }
        if preferences == self._animation_playback_preferences:
            return
        self._animation_playback_preferences = preferences
        self._settings.set_preference("preview/animationPlayback/mode", mode)
        self._settings.set_preference(
            "preview/animationPlayback/gameMode",
            game_mode,
        )
        self._settings.set_preference(
            "preview/animationPlayback/speedLevel",
            speed_level,
        )
        self._settings.set_preference(
            "preview/animationPlayback/customSpeedFps",
            custom_speed_fps,
        )
        for page in self._pages_by_path.values():
            self._apply_animation_playback_preferences(page)
        for dialog in self._shp_frame_export_dialogs.values():
            dialog.set_animation_playback_preferences(
                mode,
                game_mode,
                speed_level,
                custom_speed_fps,
            )

    def _set_animation_fixed_interval_preference(self, duration_ms: int) -> None:
        duration_ms = min(
            max(int(duration_ms), 1),
            MAX_ANIMATION_FIXED_INTERVAL_MS,
        )
        if duration_ms == self._animation_fixed_interval_ms:
            return
        self._animation_fixed_interval_ms = duration_ms
        self._settings.set_preference(
            "preview/animationPlayback/fixedIntervalMs",
            duration_ms,
        )
        for page in self._pages_by_path.values():
            page.preview.set_animation_fixed_interval_ms(duration_ms)
        for dialog in self._shp_frame_export_dialogs.values():
            dialog.set_animation_fixed_interval_ms(duration_ms)

    def _set_animation_loop_mode_preference(self, mode: str) -> None:
        mode = normalize_animation_loop_mode(mode)
        if mode == self._animation_loop_mode:
            return
        self._animation_loop_mode = mode
        self._settings.set_preference(
            "preview/animationPlayback/loopMode",
            mode,
        )
        for page in self._pages_by_path.values():
            page.preview.set_animation_loop_mode(mode)
        for dialog in self._shp_frame_export_dialogs.values():
            dialog.set_animation_loop_mode(mode)

    def _set_animation_loop_enabled_preference(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._animation_loop_enabled:
            return
        self._animation_loop_enabled = enabled
        self._settings.set_preference(
            "preview/animationPlayback/loopEnabled",
            enabled,
        )
        for page in self._pages_by_path.values():
            page.preview.set_animation_loop_enabled(enabled)
        for dialog in self._shp_frame_export_dialogs.values():
            dialog.set_animation_loop_enabled(enabled)

    # @arch mix-browser.game-config-version-change-handler handler | en: Refreshes version-specific preview metadata without decoding the asset again | zh: 刷新版本相关的预览元数据而不重新解码素材
    def _set_game_config_version(
        self,
        page: MixArchivePage | DirectoryBrowserPage,
        version: str,
    ) -> None:
        if version not in {"ra2", "yr"} or self.tabs.currentWidget() is not page:
            return
        result = page.preview_result
        if result is None:
            return
        self._request_game_config_palette_update(
            page,
            page,
            result,
            version,
        )

    def _set_export_dialog_game_config_version(
        self,
        page: MixArchivePage | DirectoryBrowserPage,
        dialog: ShpFrameExportDialog,
        version: str,
    ) -> None:  # @arch mix-browser.export-game-config-version-handler handler | en: Requests a version-specific metadata refresh for the SHP export preview | zh: 为 SHP 导出预览请求指定版本的元数据刷新
        if version not in {"ra2", "yr"}:
            return
        result = dialog.preview_result
        if result is None:
            return
        self._request_game_config_palette_update(
            dialog,
            page,
            result,
            version,
        )

    def _request_game_config_palette_update(
        self,
        target: MixArchivePage | DirectoryBrowserPage | ShpFrameExportDialog,
        page: MixArchivePage | DirectoryBrowserPage,
        base_result: EntryPreviewResult,
        version: str,
    ) -> None:  # @arch mix-browser.preview-game-config-palette-update service | en: Rebuilds palette and timing metadata for a selected game configuration | zh: 为选定游戏配置重建色盘与时序元数据
        self._cancel_game_config_palette_update(target)
        if (
            self._palette_directory is None
            or not base_result.is_shp
            or version not in base_result.available_game_versions
        ):
            self._restore_game_config_palette_update(
                target,
                base_result,
                show_failure=False,
            )
            return

        if isinstance(target, (MixArchivePage, DirectoryBrowserPage)):
            if target.preview_result is not base_result:
                return
        elif target.preview_result is not base_result:
            return

        entry = page.preview_entry
        cancellation_event = Event()
        if isinstance(page, MixArchivePage) and isinstance(entry, MixEntry):
            future = self._task_executor.submit(
                load_entry_palette_update,
                base_result,
                page.archive,
                entry,
                self._palette_directory,
                palette_theater=self._palette_theater,
                xcc_names_enabled=self._xcc_names_enabled,
                community_names_enabled=self._community_names_enabled,
                palette_library=self._palette_library_rules,
                game_config_version=version,
                palette_context=tuple(title for _, title in page.ancestors)
                + (page.display_title,),
                cancellation_event=cancellation_event,
            )
        elif (
            isinstance(page, DirectoryBrowserPage)
            and isinstance(entry, DirectoryEntry)
        ):
            palette_entry = MixEntry(
                0,
                0,
                entry.size,
                entry.path.name,
                file_type=entry.file_type,
            )
            future = self._task_executor.submit(
                load_path_palette_update,
                base_result,
                entry.path,
                palette_entry,
                self._palette_directory,
                palette_theater=self._palette_theater,
                xcc_names_enabled=self._xcc_names_enabled,
                community_names_enabled=self._community_names_enabled,
                palette_library=self._palette_library_rules,
                game_config_version=version,
                palette_context=tuple(title for _, title in page.ancestors)
                + (page.display_title,),
                cancellation_event=cancellation_event,
            )
        else:
            self._restore_game_config_palette_update(
                target,
                base_result,
                show_failure=False,
            )
            return

        target_key = id(target)
        self._next_preview_request_id += 1
        request_id = self._next_preview_request_id
        self._game_config_update_request_ids[target_key] = request_id
        self._game_config_update_cancellations[target_key] = cancellation_event
        self._game_config_update_futures[target_key] = future
        future.add_done_callback(
            lambda completed,
            update_target=target,
            original_result=base_result,
            requested_version=version,
            pending_id=request_id: self._forward_game_config_palette_update(
                update_target,
                original_result,
                requested_version,
                pending_id,
                completed,
            )
        )

    def _cancel_game_config_palette_update(self, target: object) -> None:
        target_key = id(target)
        self._game_config_update_request_ids.pop(target_key, None)
        cancellation_event = self._game_config_update_cancellations.pop(
            target_key,
            None,
        )
        if cancellation_event is not None:
            cancellation_event.set()
        future = self._game_config_update_futures.pop(target_key, None)
        if future is not None:
            future.cancel()

    def _restore_game_config_palette_update(
        self,
        target: MixArchivePage | DirectoryBrowserPage | ShpFrameExportDialog,
        result: EntryPreviewResult,
        *,
        show_failure: bool,
    ) -> None:
        if isinstance(target, (MixArchivePage, DirectoryBrowserPage)):
            if target.preview_result is not result:
                return
            restored = target.preview.restore_game_config_version(result)
            if restored and show_failure:
                target.preview.show_palette_lookup_failure()
                target.preview_state_changed.emit()
            return
        target.restore_game_config_result(
            result,
            show_failure=show_failure,
        )

    def _forward_game_config_palette_update(
        self,
        target: MixArchivePage | DirectoryBrowserPage | ShpFrameExportDialog,
        base_result: EntryPreviewResult,
        version: str,
        request_id: int,
        future: Future[EntryPreviewResult],
    ) -> None:  # @arch mix-browser.game-config-palette-update-adapter adapter | en: Delivers background configuration results to the UI thread | zh: 将后台配置更新结果送回界面线程
        try:
            result = future.result()
        except CancelledError:
            result = None
            error = "cancelled"
        except Exception:
            result = None
            error = "read-failed"
        else:
            error = ""
        try:
            self._preview_signals.game_config_completed.emit(
                target,
                base_result,
                result,
                version,
                error,
                request_id,
            )
        except RuntimeError:
            return

    @Slot(object, object, object, str, str, int)
    def _on_game_config_palette_update_completed(
        self,
        target: object,
        base_result: object,
        result: object,
        version: str,
        error: str,
        request_id: int,
    ) -> None:  # @arch mix-browser.preview-game-config-update-completion handler | en: Applies the latest game configuration metadata to its preview target | zh: 将最新游戏配置元数据应用到对应预览目标
        target_key = id(target)
        if self._game_config_update_request_ids.get(target_key) != request_id:
            return
        self._game_config_update_request_ids.pop(target_key, None)
        self._game_config_update_cancellations.pop(target_key, None)
        self._game_config_update_futures.pop(target_key, None)
        if not is_qobject_valid(target) or not isinstance(
            base_result,
            EntryPreviewResult,
        ):
            return
        if error or not isinstance(result, EntryPreviewResult):
            self._restore_game_config_palette_update(
                target,
                base_result,
                show_failure=error != "cancelled",
            )
            return
        if result.animation_game_version != version:
            self._restore_game_config_palette_update(
                target,
                base_result,
                show_failure=True,
            )
            return
        if isinstance(target, (MixArchivePage, DirectoryBrowserPage)):
            target.update_preview_palette_result(base_result, result)
            return
        target.update_game_config_result(base_result, result)

    def _set_palette_use_categories_preference(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._palette_use_categories_enabled:
            return
        self._palette_use_categories_enabled = enabled
        self._settings.set_preference("preview/paletteUseCategories", enabled)
        for page in self._pages_by_path.values():
            page.preview.set_palette_use_categories_enabled(enabled)

    def _set_voxel_view_mode_preference(self, mode: str) -> None:
        if mode not in {"oblique", "free-rotation"}:
            return
        if mode == self._voxel_view_mode:
            return
        self._voxel_view_mode = mode
        self._settings.set_preference("preview/voxelViewMode", mode)
        for page in self._pages_by_path.values():
            page.preview.set_voxel_view_mode(mode)

    def _set_preview_background_preference(self, mode: str, custom_color: str) -> None:
        if mode not in {"checkerboard", "dark", "light", "green", "custom"}:
            return
        color = QColor(custom_color)
        if not color.isValid():
            return
        self._preview_background_mode = mode
        self._preview_background_color = color.name(QColor.NameFormat.HexRgb)
        self._settings.set_preference("preview/background/mode", mode)
        self._settings.set_preference(
            PREVIEW_BACKGROUND_CUSTOM_COLOR_KEY,
            self._preview_background_color,
        )
        for page in self._pages_by_path.values():
            self._apply_preview_background(page)

    def _set_preview_background_custom_color(self, custom_color: str) -> None:
        color = QColor(custom_color)
        if not color.isValid():
            return
        self._preview_background_color = color.name(QColor.NameFormat.HexRgb)
        self._settings.set_preference(
            PREVIEW_BACKGROUND_CUSTOM_COLOR_KEY,
            self._preview_background_color,
        )
        for page in self._pages_by_path.values():
            page.preview.set_preview_background(
                self._preview_background_mode,
                self._preview_background_color,
            )

    def _set_preview_shp_shadow_color(self, color: str) -> None:
        normalized = normalize_shp_shadow_color(color)
        if normalized is None:
            return
        self._preview_shp_shadow_color = normalized
        self._settings.set_preference("preview/shpShadowColor", normalized)
        for page in self._pages_by_path.values():
            page.preview.set_shp_shadow_color(normalized)

    def _set_preview_asset_boundaries_visible(self, visible: bool) -> None:
        self._preview_asset_boundaries_visible = bool(visible)
        self._settings.set_preference(
            "preview/showAssetBoundaries",
            self._preview_asset_boundaries_visible,
        )
        for page in self._pages_by_path.values():
            page.preview.set_asset_boundaries_visible(
                self._preview_asset_boundaries_visible
            )

    def _set_preview_transparent_index_is_transparent(
        self,
        transparent: bool,
    ) -> None:
        self._preview_transparent_index_is_transparent = bool(transparent)
        self._settings.set_preference(
            "preview/transparentIndexIsTransparent",
            self._preview_transparent_index_is_transparent,
        )
        for page in self._pages_by_path.values():
            page.preview.set_transparent_index_transparent(
                self._preview_transparent_index_is_transparent
            )

    def _set_preview_exclude_empty_shp_frames(self, enabled: bool) -> None:
        self._preview_exclude_empty_shp_frames = bool(enabled)
        self._settings.set_preference(
            "preview/excludeEmptySHPFrames",
            self._preview_exclude_empty_shp_frames,
        )
        for page in self._pages_by_path.values():
            page.preview.set_exclude_empty_frames(
                self._preview_exclude_empty_shp_frames
            )

    def _set_shp_segment_dropdown_wheel_disabled(
        self,
        disabled: bool,
    ) -> None:
        self._shp_segment_dropdown_wheel_disabled = bool(disabled)
        self._settings.set_preference(
            SHP_SEGMENTS_DISABLE_DROPDOWN_WHEEL_KEY,
            self._shp_segment_dropdown_wheel_disabled,
        )
        for page in self._pages_by_path.values():
            page.preview.set_shp_segment_dropdown_wheel_disabled(
                self._shp_segment_dropdown_wheel_disabled
            )
        for dialog in self._shp_frame_export_dialogs.values():
            dialog.set_shp_segment_dropdown_wheel_disabled(
                self._shp_segment_dropdown_wheel_disabled
            )

    def _set_shp_segment_presets_exempt_from_multi_select(
        self,
        enabled: bool,
    ) -> None:
        self._shp_segment_presets_exempt_from_multi_select = bool(enabled)
        self._settings.set_preference(
            SHP_SEGMENTS_PRESETS_EXEMPT_FROM_MULTI_SELECT_KEY,
            self._shp_segment_presets_exempt_from_multi_select,
        )
        for page in self._pages_by_path.values():
            page.preview.set_shp_segment_presets_exempt_from_multi_select(
                self._shp_segment_presets_exempt_from_multi_select
            )
        for dialog in self._shp_frame_export_dialogs.values():
            dialog.set_shp_segment_presets_exempt_from_multi_select(
                self._shp_segment_presets_exempt_from_multi_select
            )

    def _sync_workspace_actions(self, *_args) -> None:
        if not hasattr(self, "_add_files_action"):
            return
        page = self.tabs.currentWidget() if hasattr(self, "tabs") else None
        is_mix = isinstance(page, MixArchivePage)
        is_directory = isinstance(page, DirectoryBrowserPage)
        selected = self._selected_entries(page)
        shortcut_parent = page.table if is_mix else self
        for action in (
            self._copy_action,
            self._paste_action,
            self._rename_action,
            self._delete_action,
        ):
            if action.parent() is not shortcut_parent:
                action.setParent(shortcut_parent)
        editable = bool(selected) and not any(
            isinstance(entry, MixEntry)
            and (entry.name or "").casefold() == LOCAL_MIX_DATABASE_NAME.casefold()
            for entry in selected
        )
        self._new_file_action.setEnabled(is_mix or is_directory)
        self._new_folder_action.setEnabled(is_directory)
        self._add_files_action.setEnabled(is_mix or is_directory)
        search_dialog = self._search_copy_context
        if search_dialog not in self._search_dialogs:
            search_dialog = None
        self._copy_action.setEnabled(
            bool(search_dialog.selected_hits())
            if search_dialog is not None
            else editable
        )
        self._delete_action.setEnabled(editable)
        self._rename_action.setEnabled(editable and len(selected) == 1)
        unsaved_root_key = self._unsaved_root_key_for_page(page)
        self._save_mix_action.setEnabled(
            unsaved_root_key is not None
            and unsaved_root_key not in self._saving_mix_roots
        )
        mix_root_key = self._mix_root_key_for_page(page)
        self._save_mix_as_action.setEnabled(
            mix_root_key is not None
            and mix_root_key not in self._saving_mix_roots
        )
        clipboard_paths = self._system_clipboard_paths()
        native_mix_copy = self._mix_clipboard_matches(clipboard_paths)
        has_clipboard_paths = bool(clipboard_paths)
        self._paste_action.setEnabled(
            (is_mix or is_directory)
            and (native_mix_copy or has_clipboard_paths)
            and self._pending_clipboard_export_token is None
        )
        self._search_action.setEnabled(is_mix or is_directory)

    @staticmethod
    def _system_clipboard_paths() -> tuple[Path, ...]:
        mime_data = QGuiApplication.clipboard().mimeData()
        if mime_data is None or not mime_data.hasUrls():
            return ()
        return tuple(
            Path(url.toLocalFile())
            for url in mime_data.urls()
            if url.isLocalFile() and url.toLocalFile()
        )

    @staticmethod
    def _normalized_paths(paths: tuple[Path, ...]) -> tuple[str, ...]:
        return tuple(os.path.normcase(os.path.abspath(path)) for path in paths)

    def _mix_clipboard_matches(self, clipboard_paths: tuple[Path, ...]) -> bool:
        return (
            self._mix_clipboard is not None
            and bool(self._mix_clipboard.exported_paths)
            and self._normalized_paths(clipboard_paths)
            == self._normalized_paths(self._mix_clipboard.exported_paths)
        )

    def _root_for_clipboard_paths(self, paths: tuple[Path, ...]) -> Path | None:
        if not paths:
            return None
        base = Path(os.path.abspath(self._clipboard_export_base))
        roots: set[Path] = set()
        for path in paths:
            try:
                relative = Path(os.path.abspath(path)).relative_to(base)
            except ValueError:
                continue
            if relative.parts and relative.parts[0].startswith("copy-"):
                roots.add(base / relative.parts[0])
        if len(roots) != 1:
            return None
        root = next(iter(roots))
        try:
            if (
                root.parent.resolve() != self._clipboard_export_base.resolve()
                or not root.name.startswith("copy-")
            ):
                return None
        except OSError:
            return None
        return root

    def _cleanup_stale_clipboard_exports(self) -> None:
        active_root = self._root_for_clipboard_paths(self._system_clipboard_paths())
        self._clipboard_export_root = active_root
        try:
            stale_roots = tuple(
                candidate
                for candidate in self._clipboard_export_base.iterdir()
                if candidate.name.startswith("copy-")
                and candidate != active_root
                and candidate.is_dir()
            )
        except OSError:
            return
        if not stale_roots:
            return
        cancellation = Event()
        self._startup_clipboard_cleanup_cancellation = cancellation
        self._startup_executor.submit(
            _remove_stale_clipboard_exports,
            stale_roots,
            cancellation,
        )

    def _on_system_clipboard_changed(self) -> None:
        if self._startup_clipboard_cleanup_cancellation is not None:
            self._startup_clipboard_cleanup_cancellation.set()
        paths = self._system_clipboard_paths()
        current_root = self._root_for_clipboard_paths(paths)
        if self._mix_clipboard is not None and not self._mix_clipboard_matches(paths):
            self._mix_clipboard = None
        previous_root = self._clipboard_export_root
        if previous_root is not None and current_root != previous_root:
            self._schedule_clipboard_export_cleanup(previous_root)
        self._clipboard_export_root = current_root
        self._cancel_pending_clipboard_export()
        self._sync_workspace_actions()

    def _schedule_clipboard_export_cleanup(self, export_root: Path) -> None:
        QTimer.singleShot(
            300_000,
            self,
            lambda root=export_root: self._cleanup_clipboard_export(root),
        )

    def _cleanup_clipboard_export(self, export_root: Path) -> None:
        if export_root != self._clipboard_export_root:
            shutil.rmtree(export_root, ignore_errors=True)

    def _cancel_pending_clipboard_export(self) -> None:
        was_pending = self._pending_clipboard_export_token is not None
        if self._pending_clipboard_export_cancellation is not None:
            self._pending_clipboard_export_cancellation.set()
        self._pending_clipboard_export_cancellation = None
        self._pending_clipboard_export_token = None
        self._pending_mix_clipboard = None
        if was_pending and self.statusBar().currentMessage() in {
            "Preparing MIX entries for the system clipboard...",
            "Preparing search results for the system clipboard...",
        }:
            self.statusBar().clearMessage()

    def _selected_entries(self, page) -> tuple[MixEntry | DirectoryEntry, ...]:
        if isinstance(page, MixArchivePage):
            return self._selected_mix_entries(page)
        if isinstance(page, DirectoryBrowserPage):
            return self._selected_directory_entries(page)
        return ()

    @staticmethod
    def _selected_mix_entries(page: MixArchivePage) -> tuple[MixEntry, ...]:
        model = page.entry_table.source_model
        if not isinstance(model, MixEntryTableModel):
            return ()
        selected = page.table.selectionModel().selectedRows()
        if not selected and page.table.currentIndex().isValid():
            selected = [page.table.currentIndex()]
        return tuple(
            entry
            for index in selected
            if (entry := model.entry_at(index.row())) is not None
        )

    @staticmethod
    def _selected_directory_entries(page: DirectoryBrowserPage) -> tuple[DirectoryEntry, ...]:
        model = page.entry_table.source_model
        if not isinstance(model, DirectoryEntryTableModel):
            return ()
        selected = page.table.selectionModel().selectedRows()
        if not selected and page.table.currentIndex().isValid():
            selected = [page.table.currentIndex()]
        return tuple(
            entry
            for index in selected
            if (entry := model.entry_at(index.row())) is not None
        )

    # @arch mix-browser.entry-context-menu handler | en: Shows actions available for a selected browser item | zh: 显示当前浏览对象可执行的上下文操作
    def _show_entry_context_menu(self, page, position) -> None:
        index = page.table.indexAt(position)
        if index.isValid() and not page.table.selectionModel().isSelected(index):
            page.table.selectionModel().setCurrentIndex(
                index,
                QItemSelectionModel.SelectionFlag.ClearAndSelect
                | QItemSelectionModel.SelectionFlag.Rows,
            )
        elif not index.isValid():
            page.table.clearSelection()
            page.table.setCurrentIndex(QModelIndex())
        if self.tabs.currentWidget() is not page:
            self.tabs.setCurrentWidget(page)
        self._sync_workspace_actions()
        menu = RoundedMenu(parent=self)
        menu.setSeparatorsCollapsible(False)
        selected = self._selected_entries(page)
        if selected:
            if len(selected) == 1:
                entry = selected[0]
                if self._entry_is_browsable(entry):
                    browse_action = menu.addAction(self.tr("Browse with this app"))
                    browse_action.triggered.connect(
                        lambda _checked=False, target=page, target_index=page.table.currentIndex(): self._browse_selected_entry(
                            target,
                            target_index,
                        )
                    )
                system_open_action = menu.addAction(self.tr("Open with system default"))
                system_open_action.triggered.connect(
                    lambda _checked=False, target=page, target_index=page.table.currentIndex(): self._open_selected_with_system_default(
                        target,
                        target_index,
                    )
                )

        explorer_action = menu.addAction(self.tr("Open in File Explorer"))
        directory: Path | None = None
        selected_paths: tuple[Path, ...] = ()
        disabled_reason = self.tr(
            "Only filesystem items have a containing folder in File Explorer."
        )
        if isinstance(page, DirectoryBrowserPage):
            if not selected:
                directory = page.directory
            elif all(isinstance(entry, DirectoryEntry) for entry in selected):
                containing_folders = {entry.path.parent for entry in selected}
                if len(containing_folders) == 1:
                    directory = containing_folders.pop()
                    selected_paths = tuple(entry.path for entry in selected)
        directory_available = directory is not None and directory.is_dir()
        explorer_action.setEnabled(directory_available)
        if not explorer_action.isEnabled():
            explorer_action.setToolTip(disabled_reason)
        elif directory is not None:
            explorer_action.triggered.connect(
                lambda _checked=False, path=directory, targets=selected_paths: self._open_directory_in_file_explorer(
                    path, targets
                )
            )
        menu.addSeparator()

        if selected:
            menu.addAction(self._copy_action)
            menu.addAction(self._paste_action)
        if selected:
            menu.addAction(self._rename_action)
            menu.addAction(self._delete_action)
            menu.addSeparator()
            menu.addSeparator()
        else:
            menu.addAction(self._paste_action)
            menu.addSeparator()
        menu.addAction(self._new_file_action)
        if isinstance(page, MixArchivePage):
            menu.addAction(self._add_files_action)
            selected_mix_entries = tuple(
                entry for entry in selected if isinstance(entry, MixEntry)
            )
            can_pack_selected_entries = bool(selected_mix_entries) and len(selected_mix_entries) == len(selected)
            try:
                reserved_database_id = mix_file_ids_for_archive(
                    page.archive,
                    (LOCAL_MIX_DATABASE_NAME,),
                )[0]
            except (MixFormatError, OSError, ValueError):
                can_pack_selected_entries = False
            else:
                can_pack_selected_entries = can_pack_selected_entries and all(
                    entry.file_id != reserved_database_id
                    for entry in selected_mix_entries
                )
            move_archive_action = menu.addAction(
                self.tr("Create MIX here and move selected items...")
            )
            move_archive_action.setEnabled(can_pack_selected_entries)
            move_archive_action.triggered.connect(
                lambda _checked=False, target=page, entries=selected_mix_entries: self._create_mix_from_selected_mix_entries(
                    target,
                    entries,
                    move_entries=True,
                )
            )
            copy_archive_action = menu.addAction(
                self.tr("Create MIX here and copy selected items...")
            )
            copy_archive_action.setEnabled(can_pack_selected_entries)
            copy_archive_action.triggered.connect(
                lambda _checked=False, target=page, entries=selected_mix_entries: self._create_mix_from_selected_mix_entries(
                    target,
                    entries,
                    move_entries=False,
                )
            )
            selected_containers = tuple(
                entry
                for entry in selected_mix_entries
                if self._entry_container_type(entry) is not None
            )
            container_kind = self._container_kind_label(selected_containers)
            nested_folder_names = tuple(
                Path(entry.name or f"Unknown-{entry.file_id:08X}.mix").stem
                for entry in selected_containers
            )
            nested_destination = page.archive.path.parent.resolve()
            can_extract_nested_containers = (
                bool(selected_containers)
                and len(selected_containers) == len(selected)
                and len({name.casefold() for name in nested_folder_names}) == len(nested_folder_names)
                and all(
                    is_valid_leaf_name(name)
                    and not os.path.lexists(nested_destination / name)
                    for name in nested_folder_names
                )
            )
            extract_action = menu.addAction(
                self.tr("Extract selected {0} into same-name folder(s) beside the outer archive").format(
                    container_kind
                )
            )
            extract_action.setEnabled(can_extract_nested_containers)
            extract_action.triggered.connect(
                lambda _checked=False, target=page, entries=selected_containers, kind=container_kind: self._extract_selected_nested_containers(
                    target,
                    entries,
                    kind,
                )
            )
        elif isinstance(page, DirectoryBrowserPage):
            menu.addAction(self._new_folder_action)
            menu.addAction(self._add_files_action)
            selected_files = tuple(
                entry.path
                for entry in selected
                if isinstance(entry, DirectoryEntry) and not entry.is_directory
            )
            can_archive_selected_files = bool(selected_files) and len(selected_files) == len(selected)
            move_archive_action = menu.addAction(
                self.tr("Create MIX here and move selected items...")
            )
            move_archive_action.setEnabled(can_archive_selected_files)
            move_archive_action.triggered.connect(
                lambda _checked=False, target=page, paths=selected_files: self._create_mix_from_selected_files(
                    target,
                    paths,
                    move_sources=True,
                )
            )
            archive_action = menu.addAction(
                self.tr("Create MIX here and copy selected items...")
            )
            archive_action.setEnabled(can_archive_selected_files)
            archive_action.triggered.connect(
                lambda _checked=False, target=page, paths=selected_files: self._create_mix_from_selected_files(
                    target,
                    paths,
                    move_sources=False,
                )
            )
            selected_archive_entries = tuple(
                entry
                for entry in selected
                if isinstance(entry, DirectoryEntry)
                and not entry.is_directory
                and self._path_is_mix_archive(entry.path)
            )
            selected_archives = tuple(entry.path for entry in selected_archive_entries)
            container_kind = self._container_kind_label(selected_archive_entries)
            folder_names = tuple(path.stem for path in selected_archives)
            can_extract_archives = (
                bool(selected_archives)
                and len(selected_archives) == len(selected)
                and len({name.casefold() for name in folder_names}) == len(folder_names)
                and all(
                    is_valid_leaf_name(name)
                    and not os.path.lexists(page.directory / name)
                    for name in folder_names
                )
            )
            extract_action = menu.addAction(
                self.tr("Extract selected {0} into same-name folder(s) here").format(
                    container_kind
                )
            )
            extract_action.setEnabled(can_extract_archives)
            extract_action.triggered.connect(
                lambda _checked=False, target=page, paths=selected_archives, kind=container_kind: self._extract_mix_archives_to_folders(
                    target,
                    paths,
                    kind,
                )
            )
        menu.addSeparator()
        menu.addAction(self._search_action)
        menu.exec(page.table.viewport().mapToGlobal(position))

    # @arch mix-browser.create-mix-from-selected-files handler | en: Creates a MIX from selected files and either moves or retains the originals | zh: 用选中文件创建 MIX，并按操作选择移动或保留源文件
    def _create_mix_from_selected_files(
        self,
        page: DirectoryBrowserPage,
        source_paths: tuple[Path, ...],
        *,
        move_sources: bool,
    ) -> None:
        if not source_paths:
            return

        def name_state(raw_name: str) -> str:
            name = raw_name.strip()
            if not name:
                return "empty"
            suffix = Path(name).suffix.casefold()
            if suffix and suffix != ".mix":
                return "invalid"
            if not suffix:
                name += ".mix"
            if not is_valid_leaf_name(name):
                return "invalid"
            destination = page.directory / name
            try:
                destination_key = os.path.normcase(str(destination.resolve(strict=False)))
                source_keys = {
                    os.path.normcase(str(path.resolve(strict=False)))
                    for path in source_paths
                }
            except (OSError, RuntimeError):
                return "invalid"
            if destination_key in source_keys:
                return "invalid"
            if os.path.lexists(destination) and (
                destination.is_symlink() or not destination.is_file()
            ):
                return "invalid"
            return self._filesystem_name_state(page.directory, name)

        dialog = NameEntryDialog(
            self.tr("Create MIX from Selected Items"),
            self.tr("New MIX name:"),
            "New Archive.mix",
            name_state,
            self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        name = dialog.name_edit.text().strip()
        if not Path(name).suffix:
            name += ".mix"
        destination = page.directory / name
        task_id, task = self._start_progress_task(
            "create_mix",
            name,
            (
                self.tr("Creating {0} and moving {1} selected file(s)...")
                if move_sources
                else self.tr("Creating {0} and copying {1} selected file(s)...")
            ).format(name, len(source_paths)),
        )
        task.page_key = page.path_key
        task.future = self._task_executor.submit(
            self._application_api.create_mix_from_files,
            destination,
            source_paths,
            move_sources=move_sources,
            overwrite=dialog.overwrite_confirmed,
            cancellation_requested=task.cancellation.is_cancelled,
        )
        task.future.add_done_callback(
            lambda completed, pending_id=task_id: self._forward_progress_task(pending_id, completed)
        )

    def _finish_create_mix_from_files_task(
        self,
        task: _ExternalProgressTask,
        result: object,
        error: str,
    ) -> None:
        if error == "cancelled":
            self.statusBar().showMessage(self.tr("MIX creation cancelled."), 6000)
            return
        if error or not isinstance(result, dict):
            detail = str(result) if result else self.tr("The MIX archive could not be created.")
            self.statusBar().showMessage(
                self.tr("Could not create MIX archive: {0}").format(detail),
                9000,
            )
            return

        archive_path = Path(str(result["archive_path"]))
        removed_paths = tuple(Path(path) for path in result.get("removed_source_paths", ()))
        self._close_pages_for_filesystem_paths((archive_path, *removed_paths))
        parent = archive_path.parent.resolve()
        for open_page in tuple(self._pages_by_path.values()):
            if (
                isinstance(open_page, DirectoryBrowserPage)
                and open_page.directory.resolve() == parent
            ):
                self._refresh_directory_page(open_page)
        if result.get("source_move_complete"):
            message = self.tr("Created MIX archive {0} and moved {1} file(s).").format(
                archive_path.name,
                result.get("entry_count", 0),
            )
        elif result.get("source_move_cancelled"):
            message = self.tr(
                "Created MIX archive {0}; source removal was cancelled and {1} file(s) remain."
            ).format(archive_path.name, len(result.get("remaining_source_paths", ())))
        elif result.get("source_move_failures"):
            failures = "; ".join(str(item) for item in result.get("source_move_failures", ()))
            message = self.tr(
                "Created MIX archive {0}, but source removal was incomplete: {1}"
            ).format(archive_path.name, failures)
        elif result.get("source_move_requested"):
            message = self.tr("Created MIX archive {0}; source files remain.").format(archive_path.name)
        else:
            message = self.tr("Created MIX archive {0} with {1} copied file(s).").format(
                archive_path.name,
                result.get("entry_count", 0),
            )
        self.statusBar().showMessage(message, 9000 if result.get("source_move_requested") else 8000)

    # @arch mix-browser.create-mix-from-selected-entries handler | en: Creates a nested MIX from selected archive entries and optionally removes the originals | zh: 将所选归档条目打包为内嵌 MIX 并可选择移除原条目
    def _create_mix_from_selected_mix_entries(
        self,
        page: MixArchivePage,
        entries: tuple[MixEntry, ...],
        *,
        move_entries: bool,
    ) -> None:
        if not entries:
            return
        entry_ids = tuple(entry.file_id for entry in entries)

        def name_state(raw_name: str) -> str:
            name = raw_name.strip()
            if not name:
                return "empty"
            suffix = Path(name).suffix.casefold()
            if suffix and suffix != ".mix":
                return "invalid"
            if not suffix:
                name += ".mix"
            state = self._mix_entry_name_state(page, name)
            if state == "conflict" and move_entries:
                try:
                    candidate_id = mix_file_ids_for_archive(page.archive, (name,))[0]
                except (MixFormatError, OSError, ValueError):
                    return "invalid"
                if candidate_id in entry_ids:
                    return "available"
            return state

        dialog = NameEntryDialog(
            self.tr("Create MIX from Selected Items"),
            self.tr("New MIX name:"),
            "New Archive.mix",
            name_state,
            self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        name = dialog.name_edit.text().strip()
        if Path(name).suffix.casefold() != ".mix":
            name += ".mix"

        reserved_id = mix_file_ids_for_archive(page.archive, (LOCAL_MIX_DATABASE_NAME,))[0]
        if any(entry.file_id == reserved_id for entry in entries):
            return
        parent_ids = tuple(parent.entry_id for parent in page.archive.parents)
        close_prefixes = tuple(
            f"{page.path_key}!{entry.file_id:08x}"
            for entry in entries
            if move_entries and self._entry_container_type(entry) is not None
        )
        task_id, task = self._start_progress_task(
            "create_nested_mix",
            name,
            (
                self.tr("Creating nested MIX {0} and moving {1} selected item(s)...")
                if move_entries
                else self.tr("Creating nested MIX {0} and copying {1} selected item(s)...")
            ).format(name, len(entries)),
        )
        task.page_key = page.path_key
        task.target_parent_entry_ids = parent_ids
        task.affected_entry_ids = entry_ids if move_entries else ()
        task.close_page_prefixes = close_prefixes
        reload_targets = self._collect_archive_reload_targets(
            page.archive.path.resolve(),
            close_prefixes,
        )
        progress = lambda completed, total: self._external_open_signals.progress.emit(
            task_id,
            completed,
            total,
        )
        task.future = self._task_executor.submit(
            _create_mix_from_archive_entries_and_refresh,
            self._application_api,
            self._archive_loader,
            page.archive.path.resolve(),
            parent_ids,
            entry_ids,
            name,
            move_entries,
            dialog.overwrite_confirmed,
            page.archive.file_signature,
            reload_targets,
            progress,
            task.cancellation.is_cancelled,
        )
        task.future.add_done_callback(
            lambda completed, pending_id=task_id: self._forward_progress_task(pending_id, completed)
        )

    # @arch mix-browser.extract-selected-nested-containers handler | en: Extracts selected nested containers into same-name folders beside their physical archive | zh: 将选中的内嵌容器解包到物理归档旁的同名文件夹
    def _extract_selected_nested_containers(
        self,
        page: MixArchivePage,
        entries: tuple[MixEntry, ...],
        container_kind: str,
    ) -> None:
        if not entries:
            return
        destination = page.archive.path.parent.resolve()
        folder_names = tuple(
            Path(entry.name or f"Unknown-{entry.file_id:08X}.mix").stem
            for entry in entries
        )
        if len({name.casefold() for name in folder_names}) != len(folder_names):
            QMessageBox.warning(
                self,
                self.tr("Cannot Extract Containers"),
                self.tr("Selected containers would create folders with duplicate names."),
            )
            return
        conflicts = tuple(destination / name for name in folder_names if os.path.lexists(destination / name))
        if conflicts:
            shown = "\n".join(str(path) for path in conflicts[:8])
            if len(conflicts) > 8:
                shown += "\n... and {0} more".format(len(conflicts) - 8)
            QMessageBox.warning(
                self,
                self.tr("Cannot Extract Containers"),
                self.tr("A same-name output folder already exists:\n{0}").format(shown),
            )
            return

        task_id, task = self._start_progress_task(
            "extract_nested_containers",
            container_kind,
            self.tr("Extracting selected {0} into same-name folders...").format(
                container_kind
            ),
        )
        task.directory_keys = (str(destination).casefold(),)
        progress = lambda completed, total: self._external_open_signals.progress.emit(
            task_id,
            completed,
            total,
        )
        task.future = self._task_executor.submit(
            self._application_api.extract_nested_mix_entries_to_folders,
            page.archive.path,
            tuple(entry.file_id for entry in entries),
            destination,
            parent_entry_ids=tuple(parent.entry_id for parent in page.archive.parents),
            progress=progress,
            cancellation_requested=task.cancellation.is_cancelled,
        )
        task.future.add_done_callback(
            lambda completed, pending_id=task_id: self._forward_progress_task(pending_id, completed)
        )

    @staticmethod
    def _entry_container_type(entry: MixEntry | DirectoryEntry | Path) -> str | None:
        if isinstance(entry, Path):
            suffix = entry.suffix.casefold()
            return suffix[1:].upper() if suffix in MIX_CONTAINER_SUFFIXES else None
        if isinstance(entry, DirectoryEntry):
            if entry.is_directory:
                return None
            suffix = entry.path.suffix.casefold()
            if suffix in MIX_CONTAINER_SUFFIXES:
                return suffix[1:].upper()
            return "MIX" if entry.file_type.casefold() == "mix" else None
        suffix = Path(entry.name or "").suffix.casefold()
        if suffix in MIX_CONTAINER_SUFFIXES:
            return suffix[1:].upper()
        return "MIX" if (entry.file_type or "").casefold() == "mix" else None

    def _container_kind_label(
        self,
        entries: tuple[MixEntry | DirectoryEntry | Path, ...],
    ) -> str:
        kinds = {kind for entry in entries if (kind := self._entry_container_type(entry))}
        return next(iter(kinds)) if len(kinds) == 1 else self.tr("containers")

    @staticmethod
    def _entry_is_browsable(entry: MixEntry | DirectoryEntry) -> bool:
        if isinstance(entry, DirectoryEntry):
            return entry.is_directory or MixBrowserWindow._entry_container_type(entry) is not None
        return MixBrowserWindow._entry_container_type(entry) is not None

    def _open_selected_entry(self, page, index: QModelIndex) -> None:
        if isinstance(page, MixArchivePage):
            self._open_entry(page, index)
        elif isinstance(page, DirectoryBrowserPage):
            self._open_directory_entry(page, index)

    def _browse_selected_entry(self, page, index: QModelIndex) -> None:
        if isinstance(page, (MixArchivePage, DirectoryBrowserPage)):
            self._open_selected_entry(page, index)

    def _open_selected_with_system_default(self, page, index: QModelIndex) -> None:
        if isinstance(page, MixArchivePage):
            model = page.entry_table.source_model
            entry = model.entry_at(index.row()) if isinstance(model, MixEntryTableModel) else None
            if entry is not None:
                self._open_entry_with_default_application(page.archive, entry, page.path_key)
        elif isinstance(page, DirectoryBrowserPage):
            model = page.entry_table.source_model
            entry = model.entry_at(index.row()) if isinstance(model, DirectoryEntryTableModel) else None
            if entry is not None:
                self._open_with_default_application(entry.path)

    def _choose_files_to_add(self) -> None:
        paths, _selected_filter = QFileDialog.getOpenFileNames(
            self,
            self.tr("Add Files"),
            str(Path.home()),
            self.tr("All files (*)"),
        )
        if paths:
            self._show_drop_action_dialog(tuple(Path(path) for path in paths))

    # @arch mix-browser.create-file-entry handler | en: Creates an empty file or MIX archive at the active location | zh: 在当前位置创建空文件或 MIX 归档
    def _create_file_entry(self) -> None:
        page = self.tabs.currentWidget()
        if not isinstance(page, (MixArchivePage, DirectoryBrowserPage)):
            return

        dialog = NewFileDialog(
            lambda name, create_mix: self._new_file_name_state(
                page,
                name,
                create_mix,
            ),
            self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        raw_name = dialog.name_edit.text()
        if not raw_name.strip():
            QMessageBox.warning(self, self.tr("Invalid File Name"), self.tr("Enter a file name."))
            return

        if dialog.create_mix_checkbox.isChecked():
            name = raw_name.strip()
            if Path(name).suffix.casefold() != ".mix":
                name += ".mix"
            if name in {".", ".."} or Path(name).name != name:
                QMessageBox.warning(
                    self,
                    self.tr("Invalid MIX File Name"),
                    self.tr("Enter a file name without a folder path."),
                )
                return
            self._create_mix_archive_here(
                page,
                name,
                overwrite_confirmed=dialog.overwrite_confirmed,
            )
            return

        if isinstance(page, MixArchivePage):
            self._create_mix_file_entry(
                page,
                raw_name.strip(),
                overwrite_confirmed=dialog.overwrite_confirmed,
            )
            return
        try:
            result = self._browser_application.create_file(
                page.directory,
                raw_name,
                overwrite=dialog.overwrite_confirmed,
            )
        except ApplicationApiError as exc:
            QMessageBox.warning(self, self.tr("Unable to Create File"), exc.message)
            return
        self._close_pages_for_filesystem_paths((page.directory / raw_name,))
        self._refresh_directory_page(page)
        self.statusBar().showMessage(self.tr('Created {0}').format(result['created_path']), 5000)

    def _new_file_name_state(
        self,
        page: MixArchivePage | DirectoryBrowserPage,
        raw_name: str,
        create_mix_archive: bool,
    ) -> str:
        if not raw_name:
            return "empty"
        if isinstance(page, MixArchivePage) or create_mix_archive:
            name = raw_name.strip()
            if create_mix_archive and Path(name).suffix.casefold() != ".mix":
                name += ".mix"
            if isinstance(page, MixArchivePage):
                return self._mix_entry_name_state(page, name)
            return self._filesystem_name_state(page.directory, name)
        return self._filesystem_name_state(page.directory, raw_name)

    def _filesystem_name_state(
        self,
        directory: Path,
        name: str,
        *,
        current_path: Path | None = None,
    ) -> str:
        if not name:
            return "empty"
        if not is_valid_leaf_name(name):
            return "invalid"
        candidate = directory / name
        if current_path is not None:
            try:
                candidate_key = os.path.normcase(str(candidate.resolve(strict=False)))
                current_key = os.path.normcase(str(current_path.resolve(strict=False)))
            except (OSError, RuntimeError):
                candidate_key = os.path.normcase(os.path.abspath(candidate))
                current_key = os.path.normcase(os.path.abspath(current_path))
            if candidate_key == current_key:
                return "available"
        return "conflict" if os.path.lexists(candidate) else "available"

    def _mix_entry_name_state(
        self,
        page: MixArchivePage,
        name: str,
        *,
        excluded_entry_id: int | None = None,
    ) -> str:
        if not name:
            return "empty"
        if (
            not is_readable_mix_name(name)
            or Path(name).name != name
            or "/" in name
            or "\\" in name
        ):
            return "invalid"
        try:
            candidate_id = mix_file_ids_for_archive(page.archive, (name,))[0]
            reserved_id = mix_file_ids_for_archive(
                page.archive,
                (LOCAL_MIX_DATABASE_NAME,),
            )[0]
        except (MixFormatError, OSError, ValueError):
            return "invalid"
        if candidate_id == reserved_id:
            return "invalid"
        if any(
            entry.file_id == candidate_id and entry.file_id != excluded_entry_id
            for entry in page.archive.entries
        ):
            return "conflict"
        return "available"

    # @arch mix-browser.create-mix-file-entry handler | en: Creates an empty file entry in the active MIX archive | zh: 在当前 MIX 归档中创建空文件条目
    def _create_mix_file_entry(
        self,
        page: MixArchivePage,
        name: str,
        *,
        overwrite_confirmed: bool = False,
    ) -> None:
        name = name.strip()
        if not name:
            QMessageBox.warning(self, self.tr("Invalid MIX File Name"), self.tr("Enter a file name."))
            return
        if not is_readable_mix_name(name) or Path(name).name != name:
            QMessageBox.warning(self, self.tr("Invalid MIX File Name"), self.tr("The name cannot be stored in a MIX archive."))
            return
        overwrite = self._confirm_mix_entry_replacement(
            page,
            name,
            overwrite_confirmed=overwrite_confirmed,
        )
        if overwrite is None:
            return
        operation_root = self._temporary_root / f"new-entry-{uuid4().hex}"
        try:
            operation_root.mkdir(parents=True, exist_ok=False)
            source = operation_root / name
            source.touch(exist_ok=False)
        except OSError as exc:
            shutil.rmtree(operation_root, ignore_errors=True)
            QMessageBox.warning(self, self.tr("Unable to Create MIX File"), str(exc))
            return
        self._begin_add_files(
            page,
            (source,),
            approved_overwrites=frozenset(),
            overwrite=overwrite,
            cleanup_root=operation_root,
        )

    # @arch mix-browser.create-mix-archive-here handler | en: Creates a MIX archive in the active directory or inside the active MIX archive | zh: 在当前目录或当前 MIX 归档中创建 MIX 归档
    def _create_mix_archive_here(
        self,
        page: MixArchivePage | DirectoryBrowserPage,
        name: str,
        *,
        overwrite_confirmed: bool = False,
    ) -> None:
        if isinstance(page, DirectoryBrowserPage):
            try:
                result = self._archive_application.create_empty_mix(
                    page.directory / name,
                    overwrite=overwrite_confirmed,
                )
            except ApplicationApiError as exc:
                QMessageBox.warning(self, self.tr("Unable to Create MIX"), exc.message)
                return
            self._close_pages_for_filesystem_paths((Path(str(result["archive_path"])),))
            self._refresh_directory_page(page)
            self.statusBar().showMessage(self.tr('Created MIX archive {0}').format(result['archive_path']), 5000)
            return

        if not is_readable_mix_name(name):
            QMessageBox.warning(self, self.tr("Invalid MIX File Name"), self.tr("The name cannot be stored in a MIX archive."))
            return
        overwrite = self._confirm_mix_entry_replacement(
            page,
            name,
            overwrite_confirmed=overwrite_confirmed,
        )
        if overwrite is None:
            return
        operation_root = self._temporary_root / f"new-mix-{uuid4().hex}"
        try:
            operation_root.mkdir(parents=True, exist_ok=False)
            source = operation_root / name
            self._archive_application.create_empty_mix(source)
        except (ApplicationApiError, OSError) as exc:
            shutil.rmtree(operation_root, ignore_errors=True)
            QMessageBox.warning(self, self.tr("Unable to Create MIX"), str(exc))
            return
        self._begin_add_files(
            page,
            (source,),
            approved_overwrites=frozenset(),
            overwrite=overwrite,
            cleanup_root=operation_root,
        )

    def _confirm_mix_entry_replacement(
        self,
        page: MixArchivePage,
        name: str,
        *,
        overwrite_confirmed: bool = False,
    ) -> bool | None:
        if name.casefold() == LOCAL_MIX_DATABASE_NAME.casefold():
            QMessageBox.warning(
                self,
                self.tr("Reserved MIX Entry Name"),
                self.tr('{0} is reserved for embedded MIX name data.').format(LOCAL_MIX_DATABASE_NAME),
            )
            return None
        try:
            target_id = mix_file_ids_for_archive(page.archive, (name,))[0]
            reserved_id = mix_file_ids_for_archive(
                page.archive,
                (LOCAL_MIX_DATABASE_NAME,),
            )[0]
        except (MixFormatError, OSError, ValueError) as exc:
            QMessageBox.warning(self, self.tr("Unable to Check MIX Entry"), str(exc))
            return None
        if target_id == reserved_id:
            QMessageBox.warning(
                self,
                self.tr("Reserved MIX Entry Name"),
                self.tr('{0} resolves to the reserved {1} entry.').format(name, LOCAL_MIX_DATABASE_NAME),
            )
            return None
        existing = next((entry for entry in page.archive.entries if entry.file_id == target_id), None)
        if existing is None:
            return False
        existing_name = existing.name or f"Unknown (0x{existing.file_id:08X})"
        if overwrite_confirmed:
            return True
        choice = QMessageBox.question(
            self,
            self.tr("Replace MIX Entry?"),
            self.tr('{0} resolves to the existing entry {1}. Replace its contents?').format(name, existing_name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return choice == QMessageBox.StandardButton.Yes

    # @arch mix-browser.create-directory-entry handler | en: Creates a child folder in the active filesystem directory | zh: 在当前文件系统目录中创建子目录
    def _create_directory_entry(self) -> None:
        page = self.tabs.currentWidget()
        if not isinstance(page, DirectoryBrowserPage):
            return
        dialog = NameEntryDialog(
            self.tr("New Folder"),
            self.tr("Folder name:"),
            "",
            lambda name: self._filesystem_name_state(
                page.directory,
                name.strip(),
            ),
            self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        name = dialog.name_edit.text()
        try:
            result = self._browser_application.create_directory(
                page.directory,
                name.strip(),
                overwrite=dialog.overwrite_confirmed,
            )
        except ApplicationApiError as exc:
            QMessageBox.warning(self, self.tr("Unable to Create Folder"), exc.message)
            return
        self._close_pages_for_filesystem_paths((Path(str(result["created_path"])),))
        self._refresh_directory_page(page)
        self.statusBar().showMessage(self.tr('Created {0}').format(result['created_path']), 5000)

    # @arch mix-browser.copy-browser-items handler | en: Copies selected browser items or recursive search results to the system clipboard | zh: 将选中的浏览对象或递归搜索结果复制到系统剪贴板
    def _copy_selected_entries(self) -> None:
        search_dialog = self._focused_search_dialog() or self._search_copy_context
        if search_dialog in self._search_dialogs:
            self._copy_search_hits(search_dialog.selected_hits())
            return
        page = self.tabs.currentWidget()
        if isinstance(page, MixArchivePage):
            self._copy_mix_entries(page)
        elif isinstance(page, DirectoryBrowserPage):
            entries = self._selected_directory_entries(page)
            if not entries:
                return
            self._mix_clipboard = None
            self._cancel_pending_clipboard_export()
            paths = tuple(entry.path for entry in entries)
            self._set_system_clipboard_paths(paths)
            self._sync_workspace_actions()
            self.statusBar().showMessage(self.tr('Copied {0} filesystem item(s).').format(len(entries)), 5000)

    # @arch mix-browser.paste-browser-items handler | en: Pastes clipboard contents into the active browser location | zh: 将剪贴板内容粘贴到当前浏览位置
    def _paste_selected_entries(self) -> None:
        page = self.tabs.currentWidget()
        clipboard_paths = self._system_clipboard_paths()
        if isinstance(page, MixArchivePage):
            if self._mix_clipboard_matches(clipboard_paths):
                self._paste_mix_entries(page)
            else:
                self._paste_files_to_mix(page, clipboard_paths)
        elif isinstance(page, DirectoryBrowserPage):
            self._paste_directory_entries(page, clipboard_paths)

    def _set_system_clipboard_paths(
        self,
        paths: tuple[Path, ...],
        *,
        mix_clipboard: _MixClipboard | None = None,
        export_root: Path | None = None,
    ) -> None:
        previous_root = self._clipboard_export_root
        referenced_root = export_root or self._root_for_clipboard_paths(paths)
        mime_data = QMimeData()
        mime_data.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
        self._mix_clipboard = mix_clipboard
        self._clipboard_export_root = referenced_root
        QGuiApplication.clipboard().setMimeData(mime_data)
        if previous_root is not None and previous_root != referenced_root:
            self._schedule_clipboard_export_cleanup(previous_root)

    def _copy_mix_entries(self, page: MixArchivePage) -> None:
        entries = self._selected_mix_entries(page)
        if not entries:
            return
        self._cancel_pending_clipboard_export()
        token = uuid4().hex
        cancellation = Event()
        export_root = self._clipboard_export_base / f"copy-{token}"
        try:
            self._clipboard_export_base.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.statusBar().showMessage(self.tr('Could not prepare the system clipboard: {0}').format(exc), 8000)
            return
        self._pending_clipboard_export_token = token
        self._pending_clipboard_export_cancellation = cancellation
        self._pending_mix_clipboard = _MixClipboard(
            page.archive.path,
            tuple(parent.entry_id for parent in page.archive.parents),
            tuple(entry.file_id for entry in entries),
            (),
        )
        self.statusBar().showMessage(self.tr("Preparing MIX entries for the system clipboard..."))
        future = self._task_executor.submit(
            extract_entries_for_drag,
            page.archive,
            entries,
            export_root,
            cancellation_requested=cancellation.is_set,
        )
        future.add_done_callback(
            lambda completed, pending_token=token, root=export_root: self._forward_clipboard_export(
                pending_token,
                root,
                completed,
            )
        )

    def _forward_clipboard_export(self, token: str, export_root: Path, future: Future) -> None:
        try:
            paths = future.result()
        except Exception as exc:
            paths = ()
            error = str(exc)
        else:
            error = ""
        try:
            self._clipboard_export_signals.completed.emit(token, export_root, paths, error)
        except RuntimeError:
            shutil.rmtree(export_root, ignore_errors=True)

    @Slot(str, object, object, str)
    def _on_clipboard_export_completed(
        self,
        token: str,
        export_root_value: object,
        paths_value: object,
        error: str,
    ) -> None:
        export_root = Path(export_root_value)
        if token != self._pending_clipboard_export_token:
            shutil.rmtree(export_root, ignore_errors=True)
            return
        pending = self._pending_mix_clipboard
        self._pending_clipboard_export_token = None
        self._pending_clipboard_export_cancellation = None
        self._pending_mix_clipboard = None
        paths = paths_value if isinstance(paths_value, tuple) else ()
        if error or not paths:
            shutil.rmtree(export_root, ignore_errors=True)
            message = error or self.tr("No files were exported.")
            source_label = self.tr("MIX entries") if pending is not None else self.tr("search results")
            self.statusBar().showMessage(
                self.tr('Could not copy {0}: {1}').format(source_label, message),
                8000,
            )
            return
        clipboard = (
            _MixClipboard(
                pending.archive_path,
                pending.parent_entry_ids,
                pending.entry_ids,
                paths,
            )
            if pending is not None
            else None
        )
        self._set_system_clipboard_paths(paths, mix_clipboard=clipboard, export_root=export_root)
        if pending is not None:
            self.statusBar().showMessage(
                self.tr("Copied {0} MIX items.").format(len(paths)),
                5000,
            )
        else:
            self.statusBar().showMessage(self.tr('Copied {0} item(s).').format(len(paths)), 5000)
        self._sync_workspace_actions()

    def _paste_directory_entries(
        self,
        page: DirectoryBrowserPage,
        clipboard_paths: tuple[Path, ...],
    ) -> None:
        destination = page.directory.resolve()
        source_paths = tuple(
            path for path in clipboard_paths if path.exists() or path.is_symlink()
        )
        if not source_paths:
            self.statusBar().showMessage(self.tr("The copied items are no longer available."), 6000)
            return
        if len({path.name.casefold() for path in source_paths}) != len(source_paths):
            QMessageBox.warning(
                self,
                self.tr("Unable to Paste Items"),
                self.tr("The clipboard contains items with duplicate names."),
            )
            return
        if all(path.parent.resolve() == destination for path in source_paths):
            self.statusBar().showMessage(self.tr("The selected items are already in this folder."), 5000)
            return

        conflicts = []
        for path in source_paths:
            target = destination / path.name
            if os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(target)):
                continue
            if not target.exists() and not target.is_symlink():
                continue
            if path.is_dir() != target.is_dir():
                QMessageBox.warning(
                    self,
                    self.tr("Unable to Paste Items"),
                    self.tr('An item of a different type already uses the name {0}.').format(path.name),
                )
                return
            conflicts.append(path.name)
        overwrite = False
        if conflicts:
            shown = "\n".join(conflicts[:8])
            if len(conflicts) > 8:
                shown += f"\n... and {len(conflicts) - 8} more"
            choice = QMessageBox.question(
                self,
                self.tr("Replace Existing Items?"),
                self.tr('Replace {0} existing item(s) in {1}?\n\n{2}').format(len(conflicts), destination, shown),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if choice != QMessageBox.StandardButton.Yes:
                return
            overwrite = True
        self._begin_directory_operation(
            page,
            source_paths,
            operation="transfer",
            overwrite=overwrite,
        )

    def _paste_files_to_mix(
        self,
        page: MixArchivePage,
        clipboard_paths: tuple[Path, ...],
    ) -> None:
        if not clipboard_paths:
            self.statusBar().showMessage(self.tr("The system clipboard does not contain local files."), 6000)
            return
        if any(not path.is_file() for path in clipboard_paths):
            QMessageBox.warning(self, self.tr("Unable to Paste Items"), self.tr("Folders cannot be added to a MIX archive."))
            return
        try:
            target_archive_path = page.archive.path.resolve()
            if any(path.resolve() == target_archive_path for path in clipboard_paths):
                QMessageBox.warning(
                    self,
                    self.tr("Unable to Paste Items"),
                    self.tr("The active MIX archive cannot be added to itself."),
                )
                return
        except OSError as exc:
            QMessageBox.warning(self, self.tr("Unable to Paste Items"), str(exc))
            return
        names = tuple(path.name for path in clipboard_paths)
        if len({name.casefold() for name in names}) != len(names):
            QMessageBox.warning(
                self,
                self.tr("Unable to Paste Items"),
                self.tr("The clipboard contains files with duplicate names."),
            )
            return
        invalid_name = next(
            (
                name
                for name in names
                if not is_readable_mix_name(name)
            ),
            None,
        )
        if invalid_name is not None:
            QMessageBox.warning(
                self,
                self.tr("Unable to Paste Items"),
                self.tr(
                    '"{0}" cannot be added as an item inside this MIX archive. MIX identifies items by hashing their names, and this application currently supports printable ASCII names up to 260 characters. Names cannot start or end with whitespace or contain < > : " / \\ | ? *. Rename the file and try again.'
                ).format(invalid_name),
            )
            return
        reserved_name = next(
            (
                name
                for name in names
                if name.casefold() == LOCAL_MIX_DATABASE_NAME.casefold()
            ),
            None,
        )
        if reserved_name is not None:
            QMessageBox.warning(
                self,
                self.tr("Unable to Paste Items"),
                self.tr("{0} is reserved for embedded MIX name data.").format(reserved_name),
            )
            return
        try:
            file_ids = mix_file_ids_for_archive(page.archive, names)
        except (OSError, MixFormatError) as exc:
            QMessageBox.warning(self, self.tr("Unable to Paste Items"), str(exc))
            return
        conflicts = []
        for name, file_id in zip(names, file_ids, strict=True):
            existing = next((entry for entry in page.archive.entries if entry.file_id == file_id), None)
            if existing is not None:
                conflicts.append(f"{name} -> {existing.name or f'Unknown (0x{file_id:08X})'}")
        overwrite = False
        if conflicts:
            shown = "\n".join(conflicts[:8])
            if len(conflicts) > 8:
                shown += f"\n... and {len(conflicts) - 8} more"
            choice = QMessageBox.question(
                self,
                self.tr("Replace Existing MIX Entries?"),
                self.tr('Replace {0} existing item(s) in {1}?\n\n{2}').format(len(conflicts), page.location_text, shown),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if choice != QMessageBox.StandardButton.Yes:
                return
            overwrite = True
        self._begin_add_files(
            page,
            clipboard_paths,
            approved_overwrites=frozenset(),
            overwrite=overwrite,
        )

    # @arch mix-browser.begin-directory-operation handler | en: Runs filesystem copies and deletion on the shared task executor | zh: 使用共享任务执行器处理文件系统复制与删除
    def _begin_directory_operation(
        self,
        page: DirectoryBrowserPage,
        paths: tuple[Path, ...],
        *,
        operation: str,
        overwrite: bool = False,
    ) -> None:
        description = self.tr("Copying") if operation == "transfer" else self.tr("Deleting")
        display_name = f"{len(paths)} item(s)"
        task_id, task = self._start_progress_task(
            "directory",
            display_name,
            self.tr('{0} {1} filesystem item(s)...').format(description, len(paths)),
        )
        affected_keys = {str(page.directory.resolve()).casefold()}
        affected_keys.update(str(path.parent.resolve()).casefold() for path in paths)
        task.directory_keys = tuple(affected_keys)
        task.directory_operation = operation
        progress = lambda completed, total: self._external_open_signals.progress.emit(
            task_id,
            completed,
            total,
        )
        if operation == "transfer":
            task.future = self._task_executor.submit(
                self._browser_application.transfer_directory_entries,
                page.directory,
                paths,
                overwrite=overwrite,
                progress=progress,
                cancellation_requested=task.cancellation.is_cancelled,
            )
        else:
            task.future = self._task_executor.submit(
                self._browser_application.delete_directory_entries,
                paths,
                progress=progress,
                cancellation_requested=task.cancellation.is_cancelled,
            )
        task.future.add_done_callback(
            lambda completed, pending_id=task_id: self._forward_progress_task(pending_id, completed)
        )

    # @arch mix-browser.extract-selected-mix-archives handler | en: Extracts selected MIX archives into sibling folders without modifying the archives | zh: 将选中的 MIX 归档解包到同级文件夹且不修改归档
    def _extract_mix_archives_to_folders(
        self,
        page: DirectoryBrowserPage,
        archive_paths: tuple[Path, ...],
        container_kind: str,
    ) -> None:
        if not archive_paths:
            return
        folder_names = tuple(path.stem.casefold() for path in archive_paths)
        if len(folder_names) != len(set(folder_names)):
            QMessageBox.warning(
                self,
                self.tr("Cannot Extract Containers"),
                self.tr("Selected containers would create folders with duplicate names."),
            )
            return
        conflicts = tuple(
            page.directory / path.stem
            for path in archive_paths
            if os.path.lexists(page.directory / path.stem)
        )
        if conflicts:
            shown = "\n".join(str(path) for path in conflicts[:8])
            if len(conflicts) > 8:
                shown += "\n... and {0} more".format(len(conflicts) - 8)
            QMessageBox.warning(
                self,
                self.tr("Cannot Extract Containers"),
                self.tr("A same-name output folder already exists:\n{0}").format(shown),
            )
            return

        task_id, task = self._start_progress_task(
            "extract_archives",
            container_kind,
            self.tr("Extracting selected {0} into same-name folders...").format(container_kind),
        )
        task.page_key = page.path_key
        task.directory_keys = (str(page.directory.resolve()).casefold(),)
        progress = lambda completed, total: self._external_open_signals.progress.emit(
            task_id,
            completed,
            total,
        )
        task.future = self._task_executor.submit(
            self._browser_application.extract_mix_archives_to_folders,
            archive_paths,
            page.directory,
            progress=progress,
            cancellation_requested=task.cancellation.is_cancelled,
        )
        task.future.add_done_callback(
            lambda completed, pending_id=task_id: self._forward_progress_task(pending_id, completed)
        )

    def _finish_extract_mix_archives_task(
        self,
        task: _ExternalProgressTask,
        result: object,
        error: str,
    ) -> None:
        if error == "cancelled":
            self.statusBar().showMessage(self.tr("Container extraction cancelled."), 6000)
            return
        if error or not isinstance(result, dict):
            detail = str(result) if result else self.tr("The selected containers could not be extracted.")
            self.statusBar().showMessage(
                self.tr("Could not extract selected containers: {0}").format(detail),
                9000,
            )
            return

        created_paths = tuple(Path(path) for path in result.get("created_paths", ()))
        if not created_paths:
            self.statusBar().showMessage(self.tr("No folders were created."), 6000)
            return
        self._close_pages_for_filesystem_paths(created_paths)
        parent = created_paths[0].parent.resolve()
        for open_page in tuple(self._pages_by_path.values()):
            if (
                isinstance(open_page, DirectoryBrowserPage)
                and open_page.directory.resolve() == parent
            ):
                self._refresh_directory_page(open_page)
        self.statusBar().showMessage(
            self.tr("Extracted {0} file(s) from {1} selected container(s) into same-name folders.").format(
                result.get("extracted_file_count", 0),
                len(created_paths),
            ),
            8000,
        )

    # @arch mix-browser.rename-browser-item handler | en: Renames a selected filesystem item or MIX entry | zh: 重命名选中的文件系统对象或 MIX 条目
    def _rename_selected_entry(self) -> None:
        page = self.tabs.currentWidget()
        if isinstance(page, MixArchivePage):
            self._rename_mix_entry()
            return
        if not isinstance(page, DirectoryBrowserPage):
            return
        entries = self._selected_directory_entries(page)
        if len(entries) != 1:
            return
        source = entries[0].path
        dialog = NameEntryDialog(
            self.tr("Rename Item"),
            self.tr("New name:"),
            source.name,
            lambda name: self._filesystem_name_state(
                source.parent,
                name,
                current_path=source,
            ),
            self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        name = dialog.name_edit.text()
        if name == source.name:
            return
        try:
            result = self._browser_application.rename_directory_entry(
                source,
                name,
                overwrite=dialog.overwrite_confirmed,
            )
        except ApplicationApiError as exc:
            QMessageBox.warning(self, self.tr("Unable to Rename Item"), exc.message)
            return
        self._close_pages_for_filesystem_paths((source, source.with_name(name)))
        self._refresh_directory_page(page)
        self.statusBar().showMessage(self.tr('Renamed to {0}').format(result['renamed_path']), 6000)

    # @arch mix-browser.delete-browser-items handler | en: Confirms and deletes selected filesystem items or MIX entries | zh: 确认并删除选中的文件系统对象或 MIX 条目
    def _delete_selected_entries(self) -> None:
        page = self.tabs.currentWidget()
        if isinstance(page, MixArchivePage):
            self._delete_mix_entries()
            return
        if not isinstance(page, DirectoryBrowserPage):
            return
        entries = self._selected_directory_entries(page)
        if not entries:
            return
        names = [entry.path.name for entry in entries]
        shown_names = "\n".join(names[:8])
        if len(names) > 8:
            shown_names += f"\n... and {len(names) - 8} more"
        choice = QMessageBox.question(
            self,
            self.tr("Delete Items?"),
            self.tr('Permanently delete {0} item(s)?\n\n{1}').format(len(entries), shown_names),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        self._begin_directory_operation(
            page,
            tuple(entry.path for entry in entries),
            operation="delete",
        )

    # @arch mix-browser.paste-mix-entries handler | en: Copies entries from the system clipboard's originating MIX archive | zh: 从系统剪贴板对应的源 MIX 归档复制条目
    def _paste_mix_entries(self, page: MixArchivePage) -> None:
        clipboard = self._mix_clipboard
        if clipboard is None:
            return
        target_parent_ids = tuple(parent.entry_id for parent in page.archive.parents)
        same_location = (
            page.archive.path.resolve() == clipboard.archive_path.resolve()
            and target_parent_ids == clipboard.parent_entry_ids
        )
        if same_location:
            self.statusBar().showMessage(self.tr("These entries are already in this MIX archive."), 5000)
            return
        self._begin_archive_edit(
            page.archive.path,
            target_parent_ids,
            page.archive.file_signature,
            page.location_text,
            target_page_key=page.path_key,
            source_archive_path=clipboard.archive_path,
            source_parent_entry_ids=clipboard.parent_entry_ids,
            copy_entry_ids=clipboard.entry_ids,
        )

    def _apply_auto_play_preferences(
        self,
        page: MixArchivePage | DirectoryBrowserPage,
    ) -> None:
        page.preview.set_auto_play_preferences(**self._auto_play_preferences)

    def _apply_animation_playback_to_preview(
        self,
        preview: EntryPreviewPane,
    ) -> None:
        preview.set_animation_playback_preferences(
            self._animation_playback_preferences["mode"],
            self._animation_playback_preferences["game_mode"],
            self._animation_playback_preferences["speed_level"],
            self._animation_playback_preferences["custom_speed_fps"],
        )
        preview.set_animation_fixed_interval_ms(
            self._animation_fixed_interval_ms
        )
        preview.set_animation_loop_mode(self._animation_loop_mode)
        preview.set_animation_loop_enabled(self._animation_loop_enabled)

    def _apply_animation_playback_preferences(
        self,
        page: MixArchivePage | DirectoryBrowserPage,
    ) -> None:
        self._apply_animation_playback_to_preview(page.preview)

    def _apply_preview_background(
        self,
        page: MixArchivePage | DirectoryBrowserPage,
    ) -> None:
        page.preview.set_preview_background(
            self._preview_background_mode,
            self._preview_background_color,
        )

    def _apply_preview_shp_shadow_color(
        self,
        page: MixArchivePage | DirectoryBrowserPage,
    ) -> None:
        page.preview.set_shp_shadow_color(self._preview_shp_shadow_color)

    def _apply_preview_asset_boundaries_visibility(
        self,
        page: MixArchivePage | DirectoryBrowserPage,
    ) -> None:
        page.preview.set_asset_boundaries_visible(
            self._preview_asset_boundaries_visible
        )

    def _apply_preview_transparent_index_preference(
        self,
        page: MixArchivePage | DirectoryBrowserPage,
    ) -> None:
        page.preview.set_transparent_index_transparent(
            self._preview_transparent_index_is_transparent
        )

    def _create_modified_file_banner(self) -> None:
        self._modified_file_banner = QWidget(self.container)
        layout = QHBoxLayout(self._modified_file_banner)
        layout.setContentsMargins(8, 4, 8, 4)
        self._modified_file_label = QLabel(self._modified_file_banner)
        self._modified_file_label.setWordWrap(True)
        layout.addWidget(self._modified_file_label, 1)
        self._write_back_button = QPushButton(self.tr("Update MIX"), self._modified_file_banner)
        self._write_back_button.clicked.connect(self._write_back_modified_file)
        layout.addWidget(self._write_back_button)
        self._dismiss_modified_file_button = QPushButton(self.tr("Not now"), self._modified_file_banner)
        self._dismiss_modified_file_button.clicked.connect(self._dismiss_modified_file)
        layout.addWidget(self._dismiss_modified_file_button)
        self._modified_file_banner.hide()

    def _configure_application_status_bar(self) -> None:
        status_bar = self.statusBar()
        status_bar.setObjectName("applicationStatusBar")
        status_bar.setContentsMargins(0, 0, 0, 0)
        status_bar.setSizeGripEnabled(False)
        status_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        status_bar.setAutoFillBackground(True)
        self._status_message_active = False
        status_bar.hide()
        status_bar.messageChanged.connect(
            self._on_application_status_message_changed
        )

    def _on_application_status_message_changed(self, message: str) -> None:
        self._status_message_active = bool(message)
        self.statusBar().setVisible(self._status_message_active)
        self._sync_active_status()

    def _on_status_encoding_changed(
        self,
        page: MixArchivePage | DirectoryBrowserPage,
        index: int,
    ) -> None:
        encoding = page.status_regions.encoding_combo.itemData(index)
        if isinstance(encoding, str):
            page.set_preview_encoding(encoding)

    def _choose_archives(self) -> None:
        paths, _selected_filter = QFileDialog.getOpenFileNames(
            self,
            self.tr("Open MIX archives"),
            "",
            self.tr("MIX archives (*.mix *.mmx *.yro);;All files (*)"),
        )
        if paths:
            self.open_paths([Path(path) for path in paths])

    # @arch mix-browser.create-mix-handler handler | en: Creates an unsaved runtime MIX archive and opens it in a tab | zh: 创建未保存的运行期 MIX 归档并在标签页中打开
    def _create_mix(self) -> None:
        self._untitled_mix_count += 1
        title = (
            "Untitled MIX *"
            if self._untitled_mix_count == 1
            else f"Untitled MIX ({self._untitled_mix_count}) *"
        )
        runtime_path = self._temporary_root / f"untitled-{uuid4().hex}.mix"
        try:
            result = self._archive_application.create_empty_mix(
                runtime_path,
            )
        except ApplicationApiError as exc:
            QMessageBox.warning(self, self.tr("Unable to create MIX archive"), exc.message)
            return
        created_path = Path(str(result["archive_path"]))
        path_key = str(created_path.resolve()).casefold()
        self._unsaved_mix_roots.add(path_key)
        self._restore_active_path_key = path_key
        self._queue_archive_open(
            created_path,
            discover_names=False,
            display_title=title,
            location_text="Unsaved MIX archive",
        )
        self._sync_workspace_actions()
        self._update_open_status()

    def _unsaved_root_key_for_page(self, page: object) -> str | None:
        if not isinstance(page, MixArchivePage):
            return None
        candidate_keys = (page.path_key, *(key for key, _title in page.ancestors))
        return next(
            (key for key in candidate_keys if key in self._unsaved_mix_roots),
            None,
        )

    # @arch mix-browser.save-runtime-mix handler | en: Saves a newly created runtime MIX archive to a selected path | zh: 将新建的运行期 MIX 归档保存到用户选择的位置
    def _save_mix(self) -> None:
        page = self.tabs.currentWidget()
        root_key = self._unsaved_root_key_for_page(page)
        if root_key is None:
            return
        self._save_mix_to_new_path(root_key, remove_source=True)

    # @arch mix-browser.save-mix-as handler | en: Saves the active MIX archive to a new path and preserves any existing source file | zh: 将当前 MIX 归档保存到新路径，并保留已有源文件
    def _save_mix_as(self) -> None:
        page = self.tabs.currentWidget()
        root_key = self._mix_root_key_for_page(page)
        if root_key is None:
            return
        self._save_mix_to_new_path(
            root_key,
            remove_source=root_key in self._unsaved_mix_roots,
        )

    def _mix_root_key_for_page(self, page: object) -> str | None:
        if not isinstance(page, MixArchivePage):
            return None
        try:
            root_key = str(page.archive.path.resolve()).casefold()
        except OSError:
            return None
        return (
            root_key
            if isinstance(self._pages_by_path.get(root_key), MixArchivePage)
            else None
        )

    def _select_mix_save_destination(
        self,
        default_path: Path,
        source_path: Path,
    ) -> tuple[Path, bool] | None:
        name_dialog = NameEntryDialog(
            self.tr("Save MIX archive"),
            self.tr("MIX archive name:"),
            default_path.name,
            lambda name, directory: self._save_mix_name_state(
                name,
                directory,
                source_path=source_path,
            ),
            self,
            save_path=default_path,
        )
        if name_dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return name_dialog.destination_path, name_dialog.overwrite_confirmed

    @staticmethod
    def _save_mix_name_state(
        name: str,
        directory: Path,
        *,
        source_path: Path | None = None,
    ) -> str:
        if not name:
            return "empty"
        if not is_valid_leaf_name(name):
            return "invalid"
        candidate_name = name if Path(name).suffix else f"{name}.mix"
        candidate = directory / candidate_name
        if source_path is not None:
            try:
                same_source = candidate.resolve(strict=False) == source_path.resolve(strict=False)
            except (OSError, RuntimeError):
                same_source = os.path.normcase(os.path.abspath(candidate)) == os.path.normcase(os.path.abspath(source_path))
            if same_source:
                return "same"
        return "conflict" if os.path.lexists(candidate) else "available"

    def _save_mix_to_new_path(self, root_key: str, *, remove_source: bool) -> None:
        root_page = self._pages_by_path.get(root_key)
        if not isinstance(root_page, MixArchivePage):
            return
        source_path = root_page.archive.path
        nested_prefix = f"{root_key}!"
        busy = any(
            (task.page_key == root_key or (task.page_key or "").startswith(nested_prefix))
            or (
                task.archive is not None
                and task.archive.path.resolve() == source_path.resolve()
            )
            or (
                task.kind == "writeback"
                and (record := self._tracked_external_files.get(task.modified_path or "")) is not None
                and record.archive.path.resolve() == source_path.resolve()
            )
            for task in self._progress_tasks.values()
        ) or any(
            key == root_key or key.startswith(nested_prefix)
            for key in self._pending_paths
        ) or any(
            key == root_key or key.startswith(nested_prefix)
            for key in self._pending_drag_exports
        ) or (
            self._pending_clipboard_export_token is not None
            or root_key in self._saving_mix_roots
        )
        if busy:
            self.statusBar().showMessage(
                self.tr("Wait for active operations on this MIX archive to finish before saving."),
                7000,
            )
            return

        if remove_source:
            save_directory = self._palette_directory
            if save_directory is None or not save_directory.is_dir():
                save_directory = Path.home()
            default_path = save_directory / "Untitled.mix"
        else:
            default_path = source_path
        destination_result = self._select_mix_save_destination(default_path, source_path)
        if destination_result is None:
            return
        destination, overwrite_confirmed = destination_result
        if not destination.suffix:
            destination = destination.with_suffix(".mix")
        try:
            destination = destination.resolve()
            source_path = source_path.resolve()
            temporary_root = self._temporary_root.resolve()
        except OSError as exc:
            QMessageBox.warning(self, self.tr("Unable to save MIX archive"), str(exc))
            return
        if destination == source_path:
            QMessageBox.warning(
                self,
                self.tr("Unable to save MIX archive"),
                self.tr("Choose a different file path for Save As."),
            )
            return
        if destination == temporary_root or temporary_root in destination.parents:
            QMessageBox.warning(
                self,
                self.tr("Unable to save MIX archive"),
                self.tr("Choose a location outside the application's temporary workspace."),
            )
            return
        destination_key = str(destination).casefold()
        if destination_key in self._pending_paths or any(
            isinstance(open_page, MixArchivePage)
            and open_page.archive.path.resolve() == destination
            for open_page in self._pages_by_path.values()
        ):
            QMessageBox.warning(
                self,
                self.tr("Unable to save MIX archive"),
                self.tr("This MIX archive is already open in another tab."),
            )
            return
        try:
            total = source_path.stat().st_size
        except OSError as exc:
            QMessageBox.warning(self, self.tr("Unable to save MIX archive"), str(exc))
            return
        if total <= 0:
            QMessageBox.warning(
                self,
                self.tr("Unable to save MIX archive"),
                self.tr("The MIX archive is empty or unavailable."),
            )
            return

        task_id, task = self._start_progress_task(
            "save",
            root_page.display_title,
            self.tr('Saving {0}...').format(root_page.display_title),
            total=total,
        )
        task.save_root_key = root_key
        task.save_source_path = source_path
        task.save_destination_path = destination
        task.save_remove_source = remove_source
        self._saving_mix_roots.add(root_key)
        progress = lambda completed, expected: self._external_open_signals.progress.emit(
            task_id,
            completed,
            expected,
        )
        task.future = self._task_executor.submit(
            _save_mix_archive_copy,
            source_path,
            destination,
            root_page.archive.file_signature,
            overwrite_confirmed,
            progress,
            task.cancellation.is_cancelled,
        )
        task.future.add_done_callback(
            lambda completed, pending_id=task_id: self._forward_progress_task(pending_id, completed)
        )
        self._sync_workspace_actions()

    # @arch mix-browser.finish-mix-save handler | en: Applies a completed MIX archive save to its open tabs | zh: 将已完成的 MIX 归档保存结果应用到打开的标签页
    def _finish_save_mix_task(
        self,
        task: _ExternalProgressTask,
        result: object,
        error: str,
    ) -> None:
        root_key = task.save_root_key
        if root_key is not None:
            self._saving_mix_roots.discard(root_key)
        if error:
            if error == "cancelled":
                message = self.tr("MIX archive save cancelled.")
            elif error == "source-changed":
                message = self.tr("The MIX archive changed while saving. Try saving again.")
            elif error == "access-denied":
                message = self.tr("Could not save the MIX archive because the destination denied access.")
            elif error == "io-error":
                message = self.tr("Could not save the MIX archive. Check the destination and available disk space.")
            else:
                message = self.tr("Could not save MIX archive: {0}").format(result or error)
            self.statusBar().showMessage(message, 8000)
            self._sync_workspace_actions()
            return
        if (
            root_key is None
            or task.save_source_path is None
            or task.save_destination_path is None
            or not isinstance(result, tuple)
            or len(result) != 2
        ):
            self.statusBar().showMessage(self.tr("The MIX archive save did not return a usable result."), 8000)
            self._sync_workspace_actions()
            return

        signature = (int(result[0]), int(result[1]))
        self._close_pages_for_filesystem_paths((task.save_destination_path,))
        destination_parent = task.save_destination_path.parent.resolve()
        for page in tuple(self._pages_by_path.values()):
            if (
                isinstance(page, DirectoryBrowserPage)
                and page.directory.resolve() == destination_parent
            ):
                self._refresh_directory_page(page)
        try:
            self._rebase_saved_mix_archive(
                root_key,
                task.save_source_path,
                task.save_destination_path,
                signature,
                remove_source=task.save_remove_source,
            )
        except Exception as exc:
            self.statusBar().showMessage(
                self.tr('The MIX archive was copied, but its open tabs could not be switched to the saved path: {0}').format(exc),
                10000,
            )
            self._sync_workspace_actions()
            return
        self.statusBar().showMessage(
            self.tr('Saved MIX archive to {0}.').format(task.save_destination_path),
            8000,
        )

    # @arch mix-browser.rebase-saved-mix service | en: Rebinds open MIX views to the saved path and optionally removes a temporary source | zh: 将打开的 MIX 视图重新绑定到保存路径，并可选删除临时源文件
    def _rebase_saved_mix_archive(
        self,
        root_key: str,
        source_path: Path,
        destination_path: Path,
        signature: tuple[int, int],
        *,
        remove_source: bool,
    ) -> None:
        root_page = self._pages_by_path.get(root_key)
        if not isinstance(root_page, MixArchivePage):
            raise RuntimeError("The MIX archive tab is no longer open.")
        source_path = source_path.resolve()
        destination_path = destination_path.resolve()
        new_root_key = str(destination_path).casefold()
        new_title = destination_path.name
        old_base_location = root_page.location_text
        new_base_location = str(destination_path)
        pages = [
            (key, page)
            for key, page in self._pages_by_path.items()
            if isinstance(page, MixArchivePage)
            and page.archive.path.resolve() == source_path
            and (key == root_key or key.startswith(f"{root_key}!"))
        ]
        if not any(key == root_key for key, _page in pages):
            raise RuntimeError("The MIX archive tab could not be found.")
        key_mapping = {
            key: new_root_key + key[len(root_key):]
            for key, _page in pages
        }

        for old_key, page in pages:
            self._cancel_entry_preview(old_key)
            page.replace_archive(
                replace(page.archive, path=destination_path, file_signature=signature)
            )
        for old_key, _page in pages:
            self._pages_by_path.pop(old_key, None)
        for old_key, page in pages:
            new_key = key_mapping[old_key]
            page.path_key = new_key
            if old_key == root_key:
                page.display_title = new_title
                page.location_text = new_base_location
            elif page.location_text.startswith(old_base_location):
                page.location_text = new_base_location + page.location_text[len(old_base_location):]
            ancestors = tuple(
                (
                    key_mapping.get(ancestor_key, ancestor_key),
                    new_title if ancestor_key == root_key else title,
                )
                for ancestor_key, title in page.ancestors
            )
            page.set_navigation_context(ancestors, page.location_text)
            page.preview_requested.disconnect()
            page.preview_requested.connect(
                lambda entry, path_key=new_key: self._request_entry_preview(path_key, entry)
            )
            self._pages_by_path[new_key] = page
            tab_index = self.tabs.indexOf(page)
            if tab_index >= 0:
                self.tabs.setTabText(tab_index, page.display_title)
                self.tabs.setTabToolTip(tab_index, page.location_text)

        for tracked in self._tracked_external_files.values():
            if tracked.archive.path.resolve() == source_path:
                tracked.archive = replace(
                    tracked.archive,
                    path=destination_path,
                    file_signature=signature,
                )
                tracked.archive_signature = signature
                tracked.page_key = key_mapping.get(tracked.page_key, tracked.page_key)
        for attribute in ("_mix_clipboard", "_pending_mix_clipboard"):
            clipboard = getattr(self, attribute)
            if clipboard is not None and clipboard.archive_path.resolve() == source_path:
                setattr(self, attribute, replace(clipboard, archive_path=destination_path))

        self._unsaved_mix_roots.discard(root_key)
        self._saving_mix_roots.discard(root_key)
        if self._restore_active_path_key in key_mapping:
            self._restore_active_path_key = key_mapping[self._restore_active_path_key]
        if remove_source:
            try:
                source_path.unlink(missing_ok=True)
            except OSError:
                pass
        self._sync_breadcrumb_navigation()
        current_page = self.tabs.currentWidget()
        if isinstance(current_page, MixArchivePage) and current_page.path_key in key_mapping.values():
            self._request_entry_preview(current_page.path_key, current_page.current_entry())
        self._update_window_title()
        self._sync_workspace_actions()

    def _choose_directory(self) -> None:
        path = QFileDialog.getExistingDirectory(self, self.tr("Open Folder"))
        if path:
            self._open_directory(Path(path))

    def _open_game_directory(self) -> None:
        directory = self._palette_directory
        if directory is None or not directory.is_dir():
            self._open_preferences(
                "palette",
                after_close=self._open_configured_game_directory,
            )
            return
        self._open_directory(directory)

    def _open_configured_game_directory(self) -> None:
        directory = self._palette_directory
        if directory is not None and directory.is_dir():
            self._open_directory(directory)

    def _open_recursive_search(self) -> None:
        root = self._active_recursive_search_root()
        if root is None:
            return
        developer_tools = (
            self._developer_tools_enabled
            and self._developer_fallback_palette_search_enabled
        )

        dialog = SearchResultsDialog(
            root.label,
            self,
            developer_tools_enabled=developer_tools,
            copy_action=self._copy_action,
            interaction_help=self._interaction_help,
            visible_type_filters=self._visible_browser_type_filters,
            stop_on_exact_name_match=self._settings.value(
                "browser/searchStopOnExactNameMatch",
                self._settings.value(
                    "browser/searchStopOnExactNameSuffix",
                    False,
                    type=bool,
                ),
                type=bool,
            ),
        )
        dialog.setModal(False)
        dialog.setWindowModality(Qt.WindowModality.NonModal)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self._search_dialogs.add(dialog)
        dialog.visible_type_filters_changed.connect(
            self._save_browser_type_filters
        )
        dialog.exact_name_stop_changed.connect(
            lambda enabled: self._settings.set_preference(
                "browser/searchStopOnExactNameMatch",
                enabled,
            )
        )
        dialog.table.selectionModel().selectionChanged.connect(
            self._sync_workspace_actions
        )
        dialog.destroyed.connect(
            lambda _object=None, search_dialog=dialog: self._on_search_dialog_destroyed(
                search_dialog
            )
        )
        dialog.result_selected.connect(
            lambda hit, search_dialog=dialog: self._navigate_to_search_hit(
                search_dialog,
                hit,
            )
        )
        dialog.result_open_requested.connect(
            lambda hit, search_dialog=dialog: self._open_search_hit(
                search_dialog,
                hit,
            )
        )
        dialog.copy_context_changed.connect(self._set_search_copy_context)
        dialog.result_drag_requested.connect(
            lambda hits, search_dialog=dialog: self._start_search_results_drag(
                search_dialog,
                hits,
            )
        )
        dialog.drag_cancelled.connect(
            lambda search_dialog=dialog: self._cancel_search_results_drag(
                search_dialog
            )
        )

        def start_search(
            query: str,
            regular_expression: bool,
            fallback_palette_only: bool,
            stop_on_exact_name_match: bool,
        ) -> None:
            self._start_recursive_search(
                dialog,
                root,
                query,
                regular_expression,
                fallback_palette_only,
                stop_on_exact_name_match,
            )

        dialog.search_requested.connect(start_search)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _start_recursive_search(
        self,
        dialog: SearchResultsDialog,
        root: SearchRoot,
        query: str,
        regular_expression: bool,
        fallback_palette_only: bool,
        stop_on_exact_name_match: bool,
    ) -> None:
        cancellation = TaskCancellationToken()
        progress = TaskProgressDialog(
            self._progress_controller,
            self.tr("Searching"),
            (
                self.tr('Finding assets using the fallback grayscale palette from {0}...').format(root.label)
                if fallback_palette_only
                else self.tr('Searching recursively from {0}...').format(root.label)
            ),
            toast_subject=self.tr("Search"),
            mode=ProgressMode.INDETERMINATE,
            cancel_callback=cancellation.cancel,
            cancelable=True,
            use_owner_overlay=False,
            parent=dialog,
        )
        self._search_progress_dialogs[dialog] = progress
        progress.hidden.connect(
            lambda target=dialog, task=progress: self._clear_search_progress_dialog(
                target,
                task,
            )
        )
        progress.helper_unavailable.connect(
            lambda target=dialog, task=progress: self._clear_search_progress_dialog(
                target,
                task,
            )
        )
        progress.open()
        pending_hits = SimpleQueue()
        results_timer = QTimer(dialog)
        results_timer.setInterval(300)
        results_timer.timeout.connect(
            lambda search_dialog=dialog, hit_queue=pending_hits: self._drain_recursive_search_results(
                search_dialog,
                hit_queue,
            )
        )
        self._active_search_streams[dialog] = _SearchResultStream(
            pending_hits,
            results_timer,
        )
        results_timer.start()
        future = self._task_executor.submit(
            search_from_root,
            root,
            query,
            regular_expression=regular_expression,
            archive_loader=self._archive_loader,
            cancellation_requested=cancellation.is_cancelled,
            classify_fallback_palettes=dialog.developer_tools_enabled,
            fallback_palette_only=fallback_palette_only,
            palette_directory=self._palette_directory,
            palette_theater=self._palette_theater,
            palette_library=self._palette_library_rules,
            stop_on_exact_name_match=stop_on_exact_name_match,
            on_hits=pending_hits.put,
        )
        future.add_done_callback(
            lambda completed, search_dialog=dialog, task_dialog=progress: self._forward_recursive_search(
                search_dialog,
                task_dialog,
                completed,
            )
        )

    def _forward_recursive_search(
        self,
        dialog: SearchResultsDialog,
        progress: TaskProgressDialog,
        future: Future[SearchOutcome],
    ) -> None:
        try:
            outcome = future.result()
        except CancelledError:
            outcome = SearchOutcome((), cancelled=True)
            error = ""
        except Exception as exc:
            outcome = None
            error = str(exc)
        else:
            error = ""
        try:
            self._search_signals.completed.emit(dialog, progress, outcome, error)
        except RuntimeError:
            return

    def _drain_recursive_search_results(
        self,
        dialog: SearchResultsDialog,
        pending_hits: SimpleQueue,
    ) -> None:
        if not is_qobject_valid(dialog):
            return
        hits: list[SearchHit] = []
        while True:
            try:
                hits.extend(pending_hits.get_nowait())
            except Empty:
                break
        if hits:
            dialog.append_search_hits(tuple(hits))

    @Slot(object, object, object, str)
    def _on_recursive_search_completed(
        self,
        dialog: object,
        progress: object,
        outcome: object,
        error: str,
    ) -> None:
        if isinstance(dialog, SearchResultsDialog):
            stream = self._active_search_streams.pop(dialog, None)
            if stream is not None:
                if is_qobject_valid(stream.timer):
                    stream.timer.stop()
                if is_qobject_valid(dialog):
                    self._drain_recursive_search_results(dialog, stream.hits)
        if (
            not isinstance(dialog, SearchResultsDialog)
            or not is_qobject_valid(dialog)
        ):
            return
        if (
            isinstance(progress, TaskProgressDialog)
            and is_qobject_valid(progress)
        ):
            completion_message = self.tr("Completed.")
            completion_kind = "success"
            if error or not isinstance(outcome, SearchOutcome):
                completion_message = self.tr("Failed.")
                completion_kind = "error"
            elif outcome.cancelled:
                completion_message = self.tr("Cancelled.")
                completion_kind = "info"
            progress.finish(
                completion_message,
                completion_kind=completion_kind,
            )
        if error or not isinstance(outcome, SearchOutcome):
            dialog.show_search_error(error or "The search could not be completed.")
            return
        dialog.show_outcome(outcome)

    def _clear_search_progress_dialog(
        self,
        dialog: SearchResultsDialog,
        progress: TaskProgressDialog,
    ) -> None:
        if self._search_progress_dialogs.get(dialog) is progress:
            self._search_progress_dialogs.pop(dialog, None)

    def _continue_search_hit_after_progress(
        self,
        dialog: SearchResultsDialog,
    ) -> None:
        pending = self._pending_search_hit_navigations.pop(dialog, None)
        if pending is not None:
            hit, open_result = pending
            self._show_search_hit(hit, open_result=open_result)

    def _queue_search_hit_navigation(
        self,
        dialog: SearchResultsDialog,
        hit: SearchHit,
        *,
        open_result: bool,
    ) -> None:
        progress = self._search_progress_dialogs.get(dialog)
        if progress is None:
            self._show_search_hit(hit, open_result=open_result)
            return

        self._pending_search_hit_navigations[dialog] = (hit, open_result)
        resume = lambda target=dialog: QTimer.singleShot(
            0,
            lambda: self._continue_search_hit_after_progress(target),
        )
        progress.hidden.connect(resume)
        progress.helper_unavailable.connect(resume)
        progress.finish(show_toast=False, dismiss_delay_ms=0)

    def _navigate_to_search_hit(
        self,
        dialog: SearchResultsDialog,
        hit: SearchHit,
    ) -> None:
        self._queue_search_hit_navigation(dialog, hit, open_result=False)

    def _open_search_hit(
        self,
        dialog: SearchResultsDialog,
        hit: SearchHit,
    ) -> None:
        self._queue_search_hit_navigation(dialog, hit, open_result=True)

    def _on_search_dialog_destroyed(self, dialog: SearchResultsDialog) -> None:
        self._search_dialogs.discard(dialog)
        progress = self._search_progress_dialogs.pop(dialog, None)
        if progress is not None and is_qobject_valid(progress):
            progress.finish(show_toast=False, dismiss_delay_ms=0)
        self._pending_search_hit_navigations.pop(dialog, None)
        stream = self._active_search_streams.pop(dialog, None)
        if stream is not None:
            try:
                stream.timer.stop()
            except RuntimeError:
                pass
        if self._search_copy_context is dialog:
            self._search_copy_context = None
        self._cancel_search_results_drag(dialog)
        self._sync_workspace_actions()

    def _focused_search_dialog(self) -> SearchResultsDialog | None:
        focus_widget = QApplication.focusWidget()
        if focus_widget is None:
            return None
        for dialog in tuple(self._search_dialogs):
            try:
                if focus_widget is dialog.table or dialog.table.isAncestorOf(focus_widget):
                    return dialog
            except RuntimeError:
                continue
        return None

    # @arch mix-browser.search-copy-context handler | en: Enables browser copy for the focused recursive search result table | zh: 为获得焦点的递归搜索结果表启用复制
    def _set_search_copy_context(self, dialog_value: object) -> None:
        if (
            isinstance(dialog_value, SearchResultsDialog)
            and dialog_value in self._search_dialogs
        ):
            self._search_copy_context = dialog_value
        elif dialog_value is None:
            self._search_copy_context = self._focused_search_dialog()
        else:
            self._search_copy_context = None
        self._sync_workspace_actions()

    # @arch mix-browser.drag-search-results handler | en: Starts copy-only drags from selected recursive search results | zh: 从选中的递归搜索结果启动仅复制拖拽
    def _start_search_results_drag(
        self,
        dialog: SearchResultsDialog,
        hits_value: object,
    ) -> None:
        hits = tuple(hit for hit in hits_value if isinstance(hit, SearchHit))
        if not hits:
            dialog.cancel_pending_drag()
            return
        if all(hit.physical_path is not None for hit in hits):
            paths = tuple(
                hit.physical_path for hit in hits if hit.physical_path is not None
            )
            if any(not path.exists() and not path.is_symlink() for path in paths):
                dialog.cancel_pending_drag()
                self.statusBar().showMessage(
                    self.tr("Some search results are no longer available."),
                    6000,
                )
                return
            dialog.start_drag(paths)
            return

        self._cancel_search_results_drag(dialog)
        temporary_root = self._temporary_root / f"drag-{uuid4().hex}"
        cancellation = Event()
        self._pending_search_drag_exports[dialog] = _PendingDragExport(
            temporary_root,
            cancellation,
        )
        self.statusBar().showMessage(self.tr("Preparing search results for drag..."))
        future = self._task_executor.submit(
            prepare_search_hit_targets,
            hits,
            temporary_root,
            cancellation_requested=cancellation.is_set,
        )
        future.add_done_callback(
            lambda completed, search_dialog=dialog, root=temporary_root: self._forward_search_drag_export(
                search_dialog,
                root,
                completed,
            )
        )

    def _cancel_search_results_drag(self, dialog: SearchResultsDialog) -> None:
        pending = self._pending_search_drag_exports.pop(dialog, None)
        if pending is not None:
            pending.cancellation.set()

    def _forward_search_drag_export(
        self,
        dialog: SearchResultsDialog,
        temporary_root: Path,
        future: Future,
    ) -> None:
        try:
            paths = future.result()
        except InterruptedError:
            paths = ()
            error = "cancelled"
        except Exception as exc:
            paths = ()
            error = str(exc)
        else:
            error = ""
        try:
            self._search_drag_signals.completed.emit(
                dialog,
                temporary_root,
                paths,
                error,
            )
        except RuntimeError:
            shutil.rmtree(temporary_root, ignore_errors=True)

    @Slot(object, object, object, str)
    def _on_search_drag_export_completed(
        self,
        dialog_value: object,
        temporary_root_value: object,
        paths_value: object,
        error: str,
    ) -> None:
        temporary_root = Path(temporary_root_value)
        if not isinstance(dialog_value, SearchResultsDialog):
            shutil.rmtree(temporary_root, ignore_errors=True)
            return
        dialog = dialog_value
        pending = self._pending_search_drag_exports.get(dialog)
        if pending is None or pending.temporary_root != temporary_root:
            shutil.rmtree(temporary_root, ignore_errors=True)
            return
        self._pending_search_drag_exports.pop(dialog, None)
        if self.statusBar().currentMessage() == "Preparing search results for drag...":
            self.statusBar().clearMessage()
        paths = paths_value if isinstance(paths_value, tuple) else ()
        if (
            error
            or pending.cancellation.is_set()
            or dialog not in self._search_dialogs
            or not dialog.drag_pending
            or not paths
        ):
            if dialog in self._search_dialogs:
                dialog.cancel_pending_drag()
            shutil.rmtree(temporary_root, ignore_errors=True)
            if error and error != "cancelled":
                self.statusBar().showMessage(
                    self.tr('Could not prepare search results for drag: {0}').format(error),
                    8000,
                )
            return

        drag_action = dialog.start_drag(paths)
        if drag_action == Qt.DropAction.IgnoreAction:
            shutil.rmtree(temporary_root, ignore_errors=True)

    def _copy_search_hits(self, hits_value: object) -> None:
        hits = tuple(hit for hit in hits_value if isinstance(hit, SearchHit))
        if not hits:
            return
        archive_hits = tuple(hit for hit in hits if hit.physical_path is None)
        if not archive_hits:
            paths = tuple(hit.physical_path for hit in hits if hit.physical_path is not None)
            if any(not path.exists() and not path.is_symlink() for path in paths):
                self.statusBar().showMessage(
                    self.tr("Some search results are no longer available."),
                    6000,
                )
                return
            self._cancel_pending_clipboard_export()
            self._set_system_clipboard_paths(paths)
            self.statusBar().showMessage(self.tr('Copied {0} item(s).').format(len(paths)), 5000)
            self._sync_workspace_actions()
            return

        self._cancel_pending_clipboard_export()
        token = uuid4().hex
        cancellation = Event()
        export_root = self._clipboard_export_base / f"copy-{token}"
        try:
            self._clipboard_export_base.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.statusBar().showMessage(
                self.tr('Could not prepare the system clipboard: {0}').format(exc),
                8000,
            )
            return
        self._pending_clipboard_export_token = token
        self._pending_clipboard_export_cancellation = cancellation
        self._pending_mix_clipboard = self._mix_clipboard_for_search_hits(hits)
        self.statusBar().showMessage(self.tr("Preparing search results for the system clipboard..."))
        future = self._task_executor.submit(
            prepare_search_hit_targets,
            hits,
            export_root,
            cancellation_requested=cancellation.is_set,
        )
        future.add_done_callback(
            lambda completed, pending_token=token, root=export_root: self._forward_clipboard_export(
                pending_token,
                root,
                completed,
            )
        )

    @staticmethod
    def _mix_clipboard_for_search_hits(
        hits: tuple[SearchHit, ...],
    ) -> _MixClipboard | None:
        if any(
            hit.physical_path is not None
            or not hit.archive_chain
            or hit.entry_id is None
            for hit in hits
        ):
            return None
        archive = hits[0].archive_chain[-1].archive
        archive_identity = (
            str(archive.path).casefold(),
            archive.source_offset,
            archive.source_size,
        )
        if any(
            (
                str(hit.archive_chain[-1].archive.path).casefold(),
                hit.archive_chain[-1].archive.source_offset,
                hit.archive_chain[-1].archive.source_size,
            )
            != archive_identity
            for hit in hits
        ):
            return None
        return _MixClipboard(
            archive.path,
            tuple(parent.entry_id for parent in archive.parents),
            tuple(hit.entry_id for hit in hits if hit.entry_id is not None),
            (),
        )

    def _show_search_hit(
        self,
        hit: SearchHit,
        *,
        open_result: bool = False,
        _preview_pages_ready: bool = False,
    ) -> None:
        if hit.physical_path is not None:
            setup_key = ("path", str(hit.physical_path).casefold())
        elif hit.archive_chain and hit.entry_id is not None:
            setup_key = (
                "archive-entry",
                f"{hit.archive_chain[-1].key}:{hit.entry_id}",
            )
        else:
            setup_key = ("search-result", hit.relative_path.casefold())

        if not _preview_pages_ready:
            pending_setup = self._pending_search_hit_setups.get(setup_key)
            if pending_setup is not None:
                _pending_hit, pending_open = pending_setup
                self._pending_search_hit_setups[setup_key] = (
                    hit,
                    pending_open or open_result,
                )
                return

            locations = (*hit.directory_chain, *hit.archive_chain)
            if any(location.key not in self._pages_by_path for location in locations):
                self._pending_search_hit_setups[setup_key] = (hit, open_result)

                def prepare_pages() -> None:
                    try:
                        for location in hit.directory_chain:
                            self._open_directory(
                                location.path,
                                ancestors=location.ancestors,
                                _preview_creation_ready=True,
                            )
                        for location in hit.archive_chain:
                            self._show_archive(
                                location.archive,
                                path_key=location.key,
                                display_title=location.title,
                                ancestors=location.ancestors,
                                location_text=location.location_text,
                                _preview_creation_ready=True,
                            )
                    except Exception:
                        self._pending_search_hit_setups.pop(setup_key, None)
                        raise

                def resume_search_hit() -> None:
                    pending = self._pending_search_hit_setups.pop(
                        setup_key,
                        None,
                    )
                    if pending is not None:
                        pending_hit, pending_open = pending
                        self._show_search_hit(
                            pending_hit,
                            open_result=pending_open,
                            _preview_pages_ready=True,
                        )

                self._run_with_setup_progress(
                    self.tr("Preparing Preview Area"),
                    self.tr("Creating preview areas for the search result..."),
                    self.tr("the preview areas"),
                    prepare_pages,
                    toast_subject=self.tr("Preview Area"),
                    after=lambda _result: resume_search_hit(),
                )
                return

        self._pending_search_selections.clear()
        self._pending_search_opens.clear()
        if hit.physical_path is not None:
            for location in hit.directory_chain:
                self._open_directory(
                    location.path,
                    ancestors=location.ancestors,
                    _preview_creation_ready=_preview_pages_ready,
                )
            parent = hit.physical_path.parent
            page_key = str(parent.resolve()).casefold()
            page = self._pages_by_path.get(page_key)
            if not isinstance(page, DirectoryBrowserPage):
                return
            self.tabs.setCurrentWidget(page)
            if page_key in self._directory_futures:
                self._pending_search_selections[page_key] = hit.physical_path
                if open_result:
                    self._pending_search_opens[page_key] = hit.physical_path
            elif not self._select_directory_entry(page, hit.physical_path):
                self.statusBar().showMessage(self.tr("The search result is no longer present."), 5000)
            elif open_result:
                self._open_directory_entry(page, page.table.currentIndex())
            return

        for location in hit.directory_chain:
            self._open_directory(
                location.path,
                ancestors=location.ancestors,
                _preview_creation_ready=_preview_pages_ready,
            )
        for location in hit.archive_chain:
            self._show_archive(
                location.archive,
                path_key=location.key,
                display_title=location.title,
                ancestors=location.ancestors,
                location_text=location.location_text,
                _preview_creation_ready=_preview_pages_ready,
            )
        if not hit.archive_chain or hit.entry_id is None:
            return
        target = hit.archive_chain[-1]
        page = self._pages_by_path.get(target.key)
        if not isinstance(page, MixArchivePage):
            return
        model = page.entry_table.source_model
        if not isinstance(model, MixEntryTableModel):
            return
        row = None
        for index in range(model.rowCount()):
            entry = model.entry_at(index)
            if entry is not None and entry.file_id == hit.entry_id:
                row = index
                break
        if row is None:
            self.statusBar().showMessage(self.tr("The search result is no longer present."), 5000)
            return
        self._select_table_row(page.table, row)
        if open_result:
            self._open_entry(page, page.table.currentIndex())

    def _select_directory_entry(self, page: DirectoryBrowserPage, path: Path) -> bool:
        model = page.entry_table.source_model
        if not isinstance(model, DirectoryEntryTableModel):
            return False
        target_key = str(path).casefold()
        row = next(
            (
                index
                for index in range(model.rowCount())
                if (entry := model.entry_at(index)) is not None
                and str(entry.path).casefold() == target_key
            ),
            None,
        )
        if row is None:
            return False
        self._select_table_row(page.table, row)
        return True

    @staticmethod
    def _select_table_row(table, row: int) -> None:
        index = table.model().index(row, 0)
        table.selectionModel().setCurrentIndex(
            index,
            QItemSelectionModel.SelectionFlag.ClearAndSelect
            | QItemSelectionModel.SelectionFlag.Rows,
        )
        table.scrollTo(index)

    @staticmethod
    def _path_is_mix_archive(path: Path) -> bool:
        if path.suffix.casefold() in MIX_CONTAINER_SUFFIXES:
            return True
        try:
            with path.open("rb") as source:
                prefix = source.read(128)
            file_size = path.stat().st_size
        except OSError:
            return False
        return detect_content_type(prefix, file_size) == "MIX"

    # @arch mix-browser.open-paths-from-shell handler | en: Opens filesystem paths as folders, MIX archives, or external files | zh: 将文件系统路径作为目录、MIX 归档或外部文件打开
    def open_paths(self, paths: list[Path]) -> None:
        for path in paths:
            if path.is_dir():
                self._open_directory(path)
                continue
            if not path.is_file():
                continue
            if self._path_is_mix_archive(path):
                self._queue_archive_open(path)
            else:
                self._open_with_default_application(path)
        self._update_open_status()

    def _start_table_drag(self, page: MixArchivePage | DirectoryBrowserPage) -> None:
        if isinstance(page, DirectoryBrowserPage):
            entries = self._selected_directory_entries(page)
            page.entry_table.start_drag(tuple(entry.path for entry in entries))
            return

        entries = self._selected_mix_entries(page)
        if not entries:
            page.entry_table.cancel_pending_drag()
            return
        previous = self._pending_drag_exports.get(page.path_key)
        if previous is not None:
            previous.cancellation.set()
        temporary_root = self._temporary_root / f"drag-{uuid4().hex}"
        cancellation = Event()
        self._pending_drag_exports[page.path_key] = _PendingDragExport(
            temporary_root,
            cancellation,
        )
        self._active_drag_status_root = temporary_root
        self.statusBar().showMessage(self.tr("Preparing MIX entries for drag..."))
        future = self._task_executor.submit(
            extract_entries_for_drag,
            page.archive,
            entries,
            temporary_root,
            cancellation_requested=cancellation.is_set,
        )
        future.add_done_callback(
            lambda completed, page_key=page.path_key, root=temporary_root: self._forward_drag_export(
                page_key,
                root,
                completed,
            )
        )

    def _cancel_table_drag(self, page: MixArchivePage | DirectoryBrowserPage) -> None:
        pending = self._pending_drag_exports.get(page.path_key)
        if pending is not None:
            pending.cancellation.set()
            if self._active_drag_status_root == pending.temporary_root:
                if self.statusBar().currentMessage() == self.tr(
                    "Preparing MIX entries for drag..."
                ):
                    self.statusBar().clearMessage()
                self._active_drag_status_root = None

    def _forward_drag_export(self, page_key: str, temporary_root: Path, future: Future) -> None:
        try:
            paths = future.result()
        except InterruptedError:
            paths = ()
            error = "cancelled"
        except Exception as exc:
            paths = ()
            error = str(exc)
        else:
            error = ""
        try:
            self._drag_export_signals.completed.emit(
                page_key,
                temporary_root,
                paths,
                error,
            )
        except RuntimeError:
            shutil.rmtree(temporary_root, ignore_errors=True)

    @Slot(str, object, object, str)
    def _on_drag_export_completed(
        self,
        page_key: str,
        temporary_root_value: object,
        paths_value: object,
        error: str,
    ) -> None:
        temporary_root = Path(temporary_root_value)
        pending = self._pending_drag_exports.get(page_key)
        if pending is None or pending.temporary_root != temporary_root:
            shutil.rmtree(temporary_root, ignore_errors=True)
            return
        self._pending_drag_exports.pop(page_key, None)
        page = self._pages_by_path.get(page_key)
        paths = paths_value if isinstance(paths_value, tuple) else ()
        owns_status = self._active_drag_status_root == temporary_root
        if owns_status:
            if self.statusBar().currentMessage() == self.tr(
                "Preparing MIX entries for drag..."
            ):
                self.statusBar().clearMessage()
            self._active_drag_status_root = None
        if (
            error
            or pending.cancellation.is_set()
            or not isinstance(page, MixArchivePage)
            or self.tabs.currentWidget() is not page
            or not page.entry_table.drag_pending
        ):
            if isinstance(page, (MixArchivePage, DirectoryBrowserPage)):
                page.entry_table.cancel_pending_drag()
            shutil.rmtree(temporary_root, ignore_errors=True)
            if error and error != "cancelled" and owns_status:
                self.statusBar().showMessage(self.tr('Could not prepare MIX entries for drag: {0}').format(error), 8000)
            return

        drag_action = page.entry_table.start_drag(paths)
        if drag_action == Qt.DropAction.IgnoreAction:
            shutil.rmtree(temporary_root, ignore_errors=True)

    def _show_drop_action_dialog(self, paths: tuple[Path, ...]) -> bool:
        if not paths:
            return False
        page = self.tabs.currentWidget()
        files = tuple(path for path in paths if path.is_file() and not path.is_dir())
        all_files = bool(paths) and len(files) == len(paths)
        duplicate_names = len({path.name.casefold() for path in paths}) != len(paths)
        has_directories = any(path.is_dir() for path in paths)
        requires_open_choice = has_directories or any(
            path.is_file() and self._path_is_mix_archive(path)
            for path in paths
        )
        destination = ""
        overwrite_names: list[str] = []
        disabled_reason = ""
        add_label = self.tr("Add Files")
        add_enabled = all_files and not duplicate_names
        add_mode = "files"

        if duplicate_names:
            add_enabled = False
            disabled_reason = self.tr(
                "The dropped items contain duplicate names, so they cannot be added together."
            )

        if isinstance(page, DirectoryBrowserPage):
            target = page.directory
            destination = str(target)
            add_label = self.tr("Add to Folder")
            if has_directories:
                add_mode = "transfer"
                add_enabled = not duplicate_names
            if not os.access(target, os.W_OK):
                add_enabled = False
                disabled_reason = self.tr("The active folder is not writable.")
            for source in (paths if add_mode == "transfer" else files):
                target_path = target / source.name
                if source.resolve() == target_path.resolve(strict=False):
                    if add_mode == "files":
                        add_enabled = False
                        disabled_reason = self.tr(
                            "A file cannot be added to the folder it already belongs to."
                        )
                    continue
                elif target_path.exists():
                    source_is_directory = source.is_dir()
                    target_is_directory = target_path.is_dir()
                    if source_is_directory != target_is_directory:
                        add_enabled = False
                        disabled_reason = self.tr(
                            "An item of a different type already uses the name {0}."
                        ).format(source.name)
                        continue
                    overwrite_names.append(source.name)
        elif isinstance(page, MixArchivePage):
            target = page.archive.path
            destination = page.location_text
            add_label = self.tr("Add to MIX")
            if not all_files and paths:
                add_enabled = False
                disabled_reason = self.tr("Folders cannot be added to a MIX archive.")
            if not os.access(target, os.W_OK) or not os.access(target.parent, os.W_OK):
                add_enabled = False
                disabled_reason = self.tr("The active MIX archive is not writable.")
            if files:
                try:
                    file_ids = mix_file_ids_for_archive(
                        page.archive,
                        tuple(source.name for source in files),
                    )
                except (OSError, MixFormatError) as exc:
                    add_enabled = False
                    disabled_reason = self.tr(
                        "The active MIX entry table could not be checked: {0}"
                    ).format(exc)
                else:
                    for source, file_id in zip(files, file_ids, strict=True):
                        if source.resolve() == target.resolve():
                            add_enabled = False
                            disabled_reason = self.tr(
                                "The active MIX archive cannot be added to itself."
                            )
                            continue
                        if not is_readable_mix_name(source.name):
                            add_enabled = False
                            disabled_reason = self.tr(
                                '"{0}" cannot be added as an item inside this MIX archive. MIX identifies items by hashing their names, and this application currently supports printable ASCII names up to 260 characters. Names cannot start or end with whitespace or contain < > : " / \\ | ? *. Rename the file and try again.'
                            ).format(source.name)
                            continue
                        if source.name.casefold() == LOCAL_MIX_DATABASE_NAME.casefold():
                            add_enabled = False
                            disabled_reason = self.tr(
                                "{0} is reserved for embedded MIX name data."
                            ).format(LOCAL_MIX_DATABASE_NAME)
                            continue
                        existing = next(
                            (entry for entry in page.archive.entries if entry.file_id == file_id),
                            None,
                        )
                        if existing is not None:
                            target_name = existing.name or f"Unknown (0x{file_id:08X})"
                            overwrite_names.append(f"{source.name} -> {target_name}")
        else:
            add_enabled = False
            disabled_reason = self.tr("Open a folder or MIX archive tab before adding files.")

        if not requires_open_choice:
            if not add_enabled or not isinstance(page, (DirectoryBrowserPage, MixArchivePage)):
                QMessageBox.warning(
                    self,
                    self.tr("Unable to Add Items"),
                    disabled_reason or "Open a folder or MIX archive tab before adding files.",
                )
                return False
            if overwrite_names:
                shown = "\n".join(overwrite_names[:8])
                if len(overwrite_names) > 8:
                    shown += f"\n... and {len(overwrite_names) - 8} more"
                choice = QMessageBox.question(
                    self,
                    self.tr("Replace Existing Items?"),
                    self.tr('Replace {0} existing item(s) in {1}?\n\n{2}').format(len(overwrite_names), destination, shown),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if choice != QMessageBox.StandardButton.Yes:
                    return False
            self._begin_add_files(
                page,
                files,
                approved_overwrites=frozenset(overwrite_names),
                overwrite=bool(overwrite_names),
            )
            return True

        if not all_files and not (isinstance(page, DirectoryBrowserPage) and add_mode == "transfer"):
            add_enabled = False
            if isinstance(page, MixArchivePage):
                disabled_reason = self.tr("Folders cannot be added to a MIX archive.")
            else:
                disabled_reason = self.tr(
                    "Adding is available only for files and folders dropped into a folder."
                )
        dialog = DropActionDialog(
            paths,
            destination=destination,
            overwrite_names=tuple(overwrite_names),
            open_enabled=bool(paths),
            add_enabled=add_enabled,
            add_label=add_label,
            add_disabled_reason=disabled_reason,
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        if dialog.action == "open":
            self.open_paths(list(paths))
            return True
        elif dialog.action == "add" and isinstance(page, (DirectoryBrowserPage, MixArchivePage)):
            if isinstance(page, DirectoryBrowserPage) and add_mode == "transfer":
                self._begin_directory_operation(
                    page,
                    paths,
                    operation="transfer",
                    overwrite=bool(overwrite_names),
                )
            else:
                approved_overwrites = (
                    frozenset(overwrite_names)
                    if isinstance(page, DirectoryBrowserPage)
                    else frozenset()
                )
                self._begin_add_files(
                    page,
                    files,
                    approved_overwrites=approved_overwrites,
                    overwrite=bool(overwrite_names),
                )
            return True
        return False

    def _begin_add_files(
        self,
        page: DirectoryBrowserPage | MixArchivePage,
        paths: tuple[Path, ...],
        *,
        approved_overwrites: frozenset[str],
        overwrite: bool = True,
        cleanup_root: Path | None = None,
    ) -> None:
        task_id, task = self._start_progress_task(
            "add",
            f"{len(paths)} file(s)",
            self.tr('Adding {0} file(s) to {1}...').format(len(paths), page.location_text),
        )
        task.page_key = page.path_key
        task.cleanup_root = cleanup_root
        progress = lambda completed, total: self._external_open_signals.progress.emit(
            task_id,
            completed,
            total,
        )
        if isinstance(page, DirectoryBrowserPage):
            task.future = self._task_executor.submit(
                _add_files_to_directory,
                self._browser_application,
                page.directory,
                paths,
                overwrite,
                approved_overwrites,
                progress,
                task.cancellation.is_cancelled,
            )
        else:
            root_path = page.archive.path
            reload_targets: dict[str, tuple[int, ...]] = {}
            for open_page in self._pages_by_path.values():
                if isinstance(open_page, MixArchivePage) and open_page.archive.path == root_path:
                    reload_targets[f"page:{open_page.path_key}"] = tuple(
                        parent.entry_id for parent in open_page.archive.parents
                    )
            for tracked_path, tracked in self._tracked_external_files.items():
                if tracked.archive.path == root_path:
                    reload_targets[f"file:{tracked_path}"] = tuple(
                        parent.entry_id for parent in tracked.archive.parents
                    )
            task.future = self._task_executor.submit(
                _add_files_to_mix_and_refresh,
                self._archive_application,
                self._archive_loader,
                root_path,
                tuple(parent.entry_id for parent in page.archive.parents),
                paths,
                overwrite,
                page.archive.file_signature,
                tuple(reload_targets.items()),
                progress,
                task.cancellation.is_cancelled,
            )
        task.future.add_done_callback(
            lambda completed, pending_id=task_id: self._forward_progress_task(pending_id, completed)
        )

    # @arch mix-browser.rename-mix-entry handler | en: Renames one MIX entry and recalculates its hash ID | zh: 重命名单个 MIX 条目并重新计算哈希 ID
    def _rename_mix_entry(self) -> None:
        page = self.tabs.currentWidget()
        if not isinstance(page, MixArchivePage):
            return
        entries = self._selected_mix_entries(page)
        if len(entries) != 1:
            return
        entry = entries[0]
        old_name = entry.name or ""
        dialog = NameEntryDialog(
            self.tr("Rename MIX Entry"),
            self.tr("New name:"),
            old_name,
            lambda name: self._mix_entry_name_state(
                page,
                name.strip(),
                excluded_entry_id=entry.file_id,
            ),
            self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        name = dialog.name_edit.text().strip()
        if name == old_name:
            return
        if (
            not is_readable_mix_name(name)
            or Path(name).name != name
            or name.casefold() == LOCAL_MIX_DATABASE_NAME.casefold()
        ):
            QMessageBox.warning(self, self.tr("Invalid MIX Entry Name"), self.tr("The name cannot be stored in a MIX archive."))
            return
        try:
            new_id = mix_file_ids_for_archive(page.archive, (name,))[0]
        except (MixFormatError, OSError, ValueError) as exc:
            QMessageBox.warning(self, self.tr("Unable to Check MIX Entry"), str(exc))
            return
        collision = next(
            (candidate for candidate in page.archive.entries if candidate.file_id == new_id and candidate.file_id != entry.file_id),
            None,
        )
        if collision is not None:
            existing_name = collision.name or f"Unknown (0x{collision.file_id:08X})"
            if not dialog.overwrite_confirmed:
                choice = QMessageBox.question(
                    self,
                    self.tr("Replace MIX Entry?"),
                    self.tr('{0} resolves to the existing entry {1}. Replace its contents?').format(name, existing_name),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if choice != QMessageBox.StandardButton.Yes:
                    return
        self._begin_archive_edit(
            page.archive.path,
            tuple(parent.entry_id for parent in page.archive.parents),
            page.archive.file_signature,
            page.location_text,
            target_page_key=page.path_key,
            remove_entry_ids=(collision.file_id,) if collision is not None else (),
            rename_entries={entry.file_id: name},
        )

    # @arch mix-browser.delete-mix-entries handler | en: Confirms and deletes selected MIX entries | zh: 确认并删除选中的 MIX 条目
    def _delete_mix_entries(self) -> None:
        page = self.tabs.currentWidget()
        if not isinstance(page, MixArchivePage):
            return
        entries = self._selected_mix_entries(page)
        if not entries:
            return
        names = [entry.name or f"Unknown (0x{entry.file_id:08X})" for entry in entries]
        shown_names = "\n".join(names[:8])
        if len(names) > 8:
            shown_names += f"\n... and {len(names) - 8} more"
        choice = QMessageBox.question(
            self,
            self.tr("Delete MIX Entries?"),
            self.tr('Delete {0} item(s) from {1}?\n\n{2}').format(len(entries), page.location_text, shown_names),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        self._begin_archive_edit(
            page.archive.path,
            tuple(parent.entry_id for parent in page.archive.parents),
            page.archive.file_signature,
            page.location_text,
            target_page_key=page.path_key,
            remove_entry_ids=tuple(entry.file_id for entry in entries),
        )

    # @arch mix-browser.begin-archive-edit handler | en: Starts a cancellable MIX entry edit and refresh operation | zh: 启动可取消的 MIX 条目编辑与刷新任务
    def _begin_archive_edit(
        self,
        archive_path: Path,
        target_parent_entry_ids: tuple[int, ...],
        expected_archive_signature: tuple[int, int] | None,
        display_name: str,
        *,
        target_page_key: str | None = None,
        remove_entry_ids: tuple[int, ...] = (),
        rename_entries: dict[int, str] | None = None,
        source_archive_path: Path | None = None,
        source_parent_entry_ids: tuple[int, ...] = (),
        copy_entry_ids: tuple[int, ...] = (),
    ) -> None:
        task_id, task = self._start_progress_task(
            "edit",
            "MIX entries",
            self.tr('Updating entries in {0}...').format(display_name),
        )
        task.page_key = target_page_key
        task.target_parent_entry_ids = target_parent_entry_ids
        task.affected_entry_ids = tuple(dict.fromkeys((*remove_entry_ids, *((rename_entries or {}).keys()))))
        root_path = archive_path.resolve()
        close_prefixes: list[str] = []
        if target_page_key is not None:
            target_page = self._pages_by_path.get(target_page_key)
            for entry_id in task.affected_entry_ids:
                entry = (
                    next(
                        (candidate for candidate in target_page.archive.entries if candidate.file_id == entry_id),
                        None,
                    )
                    if isinstance(target_page, MixArchivePage)
                    else None
                )
                if entry is not None and (
                    Path(entry.name or "").suffix.casefold() == ".mix"
                    or (entry.file_type or "").casefold() == "mix"
                ):
                    close_prefixes.append(f"{target_page_key}!{entry_id:08x}")
        task.close_page_prefixes = tuple(close_prefixes)
        reload_targets = self._collect_archive_reload_targets(root_path, task.close_page_prefixes)
        progress = lambda completed, total: self._external_open_signals.progress.emit(
            task_id,
            completed,
            total,
        )
        task.future = self._task_executor.submit(
            _edit_mix_entries_and_refresh,
            self._archive_application,
            self._archive_loader,
            root_path,
            target_parent_entry_ids,
            remove_entry_ids,
            rename_entries,
            source_archive_path,
            source_parent_entry_ids,
            copy_entry_ids,
            expected_archive_signature,
            reload_targets,
            progress,
            task.cancellation.is_cancelled,
        )
        task.future.add_done_callback(
            lambda completed, pending_id=task_id: self._forward_progress_task(pending_id, completed)
        )

    def _collect_archive_reload_targets(
        self,
        root_path: Path,
        excluded_page_prefixes: tuple[str, ...] = (),
    ) -> tuple[tuple[str, tuple[int, ...]], ...]:
        targets: dict[str, tuple[int, ...]] = {}
        for open_page in self._pages_by_path.values():
            if not isinstance(open_page, MixArchivePage) or open_page.archive.path != root_path:
                continue
            if any(open_page.path_key.startswith(prefix) for prefix in excluded_page_prefixes):
                continue
            targets[f"page:{open_page.path_key}"] = tuple(
                parent.entry_id for parent in open_page.archive.parents
            )
        for tracked_path, tracked in self._tracked_external_files.items():
            if tracked.archive.path != root_path:
                continue
            if any(tracked.page_key.startswith(prefix) for prefix in excluded_page_prefixes):
                continue
            targets[f"file:{tracked_path}"] = tuple(
                parent.entry_id for parent in tracked.archive.parents
            )
        return tuple(targets.items())

    def _finish_add_files_task(self, task: _ExternalProgressTask, result: object, error: str) -> None:
        if error == "cancelled":
            self.statusBar().showMessage(self.tr("File addition cancelled."), 5000)
            return
        if error:
            detail = str(result) if result else {
                "access-denied": "Check write access to the destination.",
                "unsupported-format": "This MIX format cannot be safely rewritten.",
                "format-limit": "The selected files exceed a MIX format limit.",
                "io-error": "Check available disk space and file access.",
            }.get(error, "The files could not be added.")
            self.statusBar().showMessage(self.tr('Could not add files. {0}').format(detail), 9000)
            return
        if not isinstance(result, _AddedFilesResult):
            self.statusBar().showMessage(self.tr("The file addition did not return a usable result."), 7000)
            return

        page = self._pages_by_path.get(task.page_key or "")
        if result.archive_signature is not None:
            root_path = Path(result.destination)
            refreshed_archives = result.refreshed_archives or {}
            for target_key, archive in refreshed_archives.items():
                if target_key.startswith("page:"):
                    target_page = self._pages_by_path.get(target_key[len("page:"):])
                    if isinstance(target_page, MixArchivePage):
                        target_page.replace_archive(archive)
                elif target_key.startswith("file:"):
                    tracked_path = target_key[len("file:"):]
                    tracked = self._tracked_external_files.get(tracked_path)
                    if tracked is not None:
                        tracked.archive = archive
                        tracked.entry = next(
                            (entry for entry in archive.entries if entry.file_id == tracked.entry.file_id),
                            tracked.entry,
                        )
            for tracked in self._tracked_external_files.values():
                if tracked.archive.path == root_path:
                    tracked.archive_signature = result.archive_signature
        elif isinstance(page, DirectoryBrowserPage):
            self._refresh_directory_page(page)

        replaced = (
            self.tr(" Replaced: {0}.").format(", ".join(result.replaced_names))
            if result.replaced_names
            else ""
        )
        if result.refresh_error:
            self.statusBar().showMessage(
                self.tr("Files were added, but open MIX views could not be refreshed. Reopen the archive to see the changes."),
                10000,
            )
        else:
            target_description = (
                page.location_text
                if isinstance(page, (MixArchivePage, DirectoryBrowserPage))
                else result.destination
            )
            self.statusBar().showMessage(
                self.tr('Added {0} to {1}.{2}').format(', '.join(result.added_names), target_description, replaced),
                9000,
            )

    def _refresh_directory_page(self, page: DirectoryBrowserPage) -> None:
        previous = self._directory_futures.pop(page.path_key, None)
        if previous is not None:
            previous.cancel()
        future = self._task_executor.submit(load_directory_entries, page.directory)
        self._directory_futures[page.path_key] = future
        future.add_done_callback(
            lambda completed, page_key=page.path_key: self._forward_directory_result(page_key, completed)
        )

    def _start_open_progress(
        self,
        key: str,
        title: str,
        message: str,
        *,
        toast_subject: str,
    ) -> None:
        if key in self._open_progress_tasks:
            return
        if not self._open_progress_tasks:
            self._open_progress_failed = False
        self._open_progress_tasks[key] = (None, message)
        if self._open_progress_dialog is None:
            self._open_progress_dialog = TaskProgressDialog(
                self._progress_controller,
                title,
                message,
                toast_subject=toast_subject,
                mode=ProgressMode.INDETERMINATE,
                cancel_callback=lambda: None,
                cancelable=False,
                use_owner_overlay=False,
                parent=self,
            )
            self._open_progress_dialog.show()
        else:
            self._sync_open_progress_message()

    def _bind_open_progress(self, key: str, future: Future) -> None:
        current = self._open_progress_tasks.get(key)
        if current is not None:
            self._open_progress_tasks[key] = (future, current[1])

    def _finish_open_progress(
        self,
        key: str,
        future: Future | None = None,
        *,
        success: bool = True,
    ) -> None:
        current = self._open_progress_tasks.get(key)
        if current is None or (future is not None and current[0] is not future):
            return
        self._open_progress_tasks.pop(key, None)
        self._open_progress_failed = self._open_progress_failed or not success
        if not self._open_progress_tasks:
            dialog = self._open_progress_dialog
            self._open_progress_dialog = None
            if dialog is not None:
                completion_kind = (
                    "error" if self._open_progress_failed else "success"
                )
                completion_message = (
                    self.tr("Failed.")
                    if self._open_progress_failed
                    else self.tr("Completed.")
                )
                dialog.finish(
                    completion_message,
                    completion_kind=completion_kind,
                )
            self._open_progress_failed = False
            return
        self._sync_open_progress_message()

    def _sync_open_progress_message(self) -> None:
        dialog = self._open_progress_dialog
        if dialog is None or not self._open_progress_tasks:
            return
        if len(self._open_progress_tasks) == 1:
            message = next(iter(self._open_progress_tasks.values()))[1]
        else:
            message = self.tr("Opening {0} items...").format(len(self._open_progress_tasks))
        dialog.set_message(message)

    def _open_with_default_application(self, path: Path) -> None:
        display_name = path.name or str(path)
        self._next_open_task_id += 1
        task_key = f"default-application:{self._next_open_task_id}"
        self._start_open_progress(
            task_key,
            self.tr("Opening Item"),
            self.tr('Opening {0} with the default application...').format(display_name),
            toast_subject=self.tr("Item"),
        )

        def finish_open(opened: bool) -> None:
            self._finish_open_progress(task_key, success=opened)
            if not opened:
                QMessageBox.warning(
                    self,
                    self.tr("Unable to Open Item"),
                    self.tr('No default application could open:\n{0}').format(path),
                )

        def dispatch_open() -> None:
            try:
                opened = QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
            except Exception:
                opened = False
            QTimer.singleShot(80, lambda launch_result=opened: finish_open(launch_result))

        QTimer.singleShot(0, dispatch_open)

    # @arch mix-browser.open-directory-in-file-explorer handler | en: Opens a filesystem location and selects its target items in File Explorer | zh: 在文件资源管理器中打开文件系统位置并选中目标项目
    def _open_directory_in_file_explorer(
        self,
        directory: Path,
        selected_paths: tuple[Path, ...] = (),
    ) -> None:
        try:
            location = Path(os.path.abspath(directory.expanduser()))
            if not location.is_dir():
                raise OSError(f"Not a directory: {location}")

            targets = tuple(
                Path(os.path.abspath(path.expanduser())) for path in selected_paths
            )
            location_key = os.path.normcase(str(location))
            if any(
                os.path.normcase(str(path.parent)) != location_key
                or not os.path.lexists(path)
                for path in targets
            ):
                raise OSError("A selected filesystem item is no longer available.")

            if targets and os.name == "nt":
                opened = self._windows_open_folder_and_select_items(location, targets)
            else:
                opened = QDesktopServices.openUrl(QUrl.fromLocalFile(str(location)))
        except (OSError, RuntimeError, ValueError):
            opened = False
        if not opened:
            QMessageBox.warning(
                self,
                self.tr("Unable to Open in File Explorer"),
                self.tr(
                    "Could not open or select this location in File Explorer:\n{0}"
                ).format(selected_paths[0] if selected_paths else directory),
            )

    @staticmethod
    def _windows_open_folder_and_select_items(
        directory: Path,
        selected_paths: tuple[Path, ...],
    ) -> bool:
        from ctypes import wintypes

        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        ole32 = ctypes.WinDLL("ole32", use_last_error=True)
        pidl_type = ctypes.c_void_p

        shell32.SHParseDisplayName.argtypes = [
            wintypes.LPCWSTR,
            ctypes.c_void_p,
            ctypes.POINTER(pidl_type),
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        shell32.SHParseDisplayName.restype = ctypes.c_long
        shell32.ILFindLastID.argtypes = [pidl_type]
        shell32.ILFindLastID.restype = pidl_type
        shell32.SHOpenFolderAndSelectItems.argtypes = [
            pidl_type,
            wintypes.UINT,
            ctypes.POINTER(pidl_type),
            wintypes.DWORD,
        ]
        shell32.SHOpenFolderAndSelectItems.restype = ctypes.c_long
        ole32.CoTaskMemFree.argtypes = [pidl_type]
        ole32.CoTaskMemFree.restype = None

        allocated_pidls: list[ctypes.c_void_p] = []

        def parse_path(path: Path) -> ctypes.c_void_p | None:
            pidl = ctypes.c_void_p()
            result = shell32.SHParseDisplayName(
                str(path), None, ctypes.byref(pidl), 0, None
            )
            if pidl.value:
                allocated_pidls.append(pidl)
            if result < 0 or not pidl.value:
                return None
            return pidl

        try:
            folder_pidl = parse_path(directory)
            if folder_pidl is None:
                return False

            child_pidls = (pidl_type * len(selected_paths))()
            for index, path in enumerate(selected_paths):
                item_pidl = parse_path(path)
                if item_pidl is None:
                    return False
                child_pidls[index] = shell32.ILFindLastID(item_pidl)
                if not child_pidls[index]:
                    return False

            result = shell32.SHOpenFolderAndSelectItems(
                folder_pidl,
                len(selected_paths),
                child_pidls,
                0,
            )
            return result >= 0
        finally:
            for pidl in allocated_pidls:
                ole32.CoTaskMemFree(pidl)

    def _open_directory(
        self,
        directory: Path,
        *,
        ancestors: tuple[tuple[str, str], ...] = (),
        _preview_creation_ready: bool = False,
    ) -> None:
        try:
            normalized = directory.expanduser().resolve()
            if not normalized.is_dir():
                return
        except OSError:
            return
        key = str(normalized).casefold()
        existing = self._pages_by_path.get(key)
        if existing is not None:
            if isinstance(existing, DirectoryBrowserPage):
                self._update_page_navigation_context(existing, ancestors)
            self.tabs.setCurrentWidget(existing)
            return
        if key in self._directory_futures:
            return

        title = normalized.name or str(normalized)
        if not _preview_creation_ready:
            self._run_with_setup_progress(
                self.tr("Preparing Preview Area"),
                self.tr("Creating the preview area for this tab..."),
                self.tr("the preview area"),
                lambda: self._open_directory(
                    normalized,
                    ancestors=ancestors,
                    _preview_creation_ready=True,
                ),
                toast_subject=self.tr("Preview Area"),
            )
            return

        page = DirectoryBrowserPage(
            normalized,
            key,
            title,
            ancestors=ancestors,
            parent=self.tabs,
            renderer_resources=self._voxel_renderer_resources,
            interaction_help=self._interaction_help,
            palette_use_categories_enabled=self._palette_use_categories_enabled,
            voxel_view_mode=self._voxel_view_mode,
            progress_controller=self._progress_controller,
            task_executor=self._task_executor,
        )
        page.status_regions.encoding_combo.currentIndexChanged.connect(
            lambda index, target=page: self._on_status_encoding_changed(
                target,
                index,
            )
        )
        self._configure_entry_type_filters(page.entry_table)
        self._apply_auto_play_preferences(page)
        self._apply_animation_playback_preferences(page)
        self._apply_preview_background(page)
        self._apply_preview_shp_shadow_color(page)
        self._apply_preview_asset_boundaries_visibility(page)
        self._apply_preview_transparent_index_preference(page)
        page.preview.set_exclude_empty_frames(
            self._preview_exclude_empty_shp_frames
        )
        page.preview.set_shp_segment_dropdown_wheel_disabled(
            self._shp_segment_dropdown_wheel_disabled
        )
        page.preview.set_shp_segment_presets_exempt_from_multi_select(
            self._shp_segment_presets_exempt_from_multi_select
        )
        page.preview.auto_play_preference_changed.connect(
            self._set_auto_play_preference
        )
        page.preview.animation_playback_preference_changed.connect(
            self._set_animation_playback_preferences
        )
        page.preview.animation_fixed_interval_preference_changed.connect(
            self._set_animation_fixed_interval_preference
        )
        page.preview.animation_loop_mode_preference_changed.connect(
            self._set_animation_loop_mode_preference
        )
        page.preview.animation_loop_enabled_changed.connect(
            self._set_animation_loop_enabled_preference
        )
        page.preview.game_config_version_changed.connect(
            lambda version, target=page: self._set_game_config_version(
                target,
                version,
            )
        )
        page.preview.background_preference_changed.connect(
            self._set_preview_background_preference
        )
        page.preview.shp_shadow_color_preference_changed.connect(
            self._set_preview_shp_shadow_color
        )
        page.preview.boundary_visibility_preference_changed.connect(
            self._set_preview_asset_boundaries_visible
        )
        page.preview.transparent_index_preference_changed.connect(
            self._set_preview_transparent_index_is_transparent
        )
        page.preview.shp_empty_frame_filter_changed.connect(
            self._set_preview_exclude_empty_shp_frames
        )
        page.preview.shp_segment_dropdown_wheel_preference_changed.connect(
            self._set_shp_segment_dropdown_wheel_disabled
        )
        page.preview.shp_segment_presets_multi_select_preference_changed.connect(
            self._set_shp_segment_presets_exempt_from_multi_select
        )
        page.preview.palette_use_categories_preference_changed.connect(
            self._set_palette_use_categories_preference
        )
        page.preview.voxel_view_mode_preference_changed.connect(
            self._set_voxel_view_mode_preference
        )
        page.preview.shp_frame_export_requested.connect(
            lambda target=page: self._open_shp_frame_export(target)
        )
        page.preview.hover_status_changed.connect(
            lambda message, target=page: self._on_preview_hover_status_changed(
                target,
                message,
            )
        )
        page.navigate_requested.connect(self._activate_page)
        page.preview_requested.connect(
            lambda entry, page_key=key: self._request_entry_preview(page_key, entry)
        )
        page.preview_state_changed.connect(self._sync_active_status)
        page.filter_state_changed.connect(self._sync_active_status)
        page.context_menu_requested.connect(
            lambda position, target=page: self._show_entry_context_menu(target, position)
        )
        page.drag_requested.connect(lambda target=page: self._start_table_drag(target))
        page.drag_cancelled.connect(lambda target=page: self._cancel_table_drag(target))
        page.table.selectionModel().selectionChanged.connect(self._sync_workspace_actions)
        self._pages_by_path[key] = page
        index = self.tabs.addTab(
            page,
            browser_entry_icon(is_directory=True),
            title,
        )
        self._style_tab_close_button(index)
        self.tabs.setTabToolTip(index, page.location_text)
        self.tabs.setCurrentIndex(index)
        self._sync_breadcrumb_navigation()
        self._register_drop_targets(page)
        page.table.activated.connect(
            lambda model_index, opened_page=page: self._open_directory_entry(
                opened_page,
                model_index,
            )
        )
        self._sync_empty_state()
        self._update_window_title()

        self.statusBar().showMessage(self.tr('Loading {0}...').format(normalized))
        future = self._task_executor.submit(load_directory_entries, normalized)
        self._directory_futures[key] = future
        future.add_done_callback(
            lambda completed, page_key=key: self._forward_directory_result(page_key, completed)
        )

    def _forward_directory_result(self, path_key: str, future: Future) -> None:
        try:
            entries = future.result()
        except CancelledError:
            return
        except Exception as exc:
            entries = ()
            error = str(exc)
        else:
            error = ""
        try:
            self._directory_signals.completed.emit(path_key, future, entries, error)
        except RuntimeError:
            return

    @Slot(str, object, object, str)
    def _on_directory_loaded(
        self,
        path_key: str,
        future: object,
        entries: object,
        error: str,
    ) -> None:
        if self._directory_futures.get(path_key) is not future:
            return
        self._directory_futures.pop(path_key, None)
        page = self._pages_by_path.get(path_key)
        if not isinstance(page, DirectoryBrowserPage):
            return
        loaded_entries = entries if isinstance(entries, tuple) else ()
        page.show_directory_result(loaded_entries, error)
        pending_selection = self._pending_search_selections.pop(path_key, None)
        if pending_selection is not None:
            selected = self._select_directory_entry(page, pending_selection)
            pending_open = self._pending_search_opens.pop(path_key, None)
            if selected and pending_open == pending_selection:
                self._open_directory_entry(page, page.table.currentIndex())
        if error:
            self.statusBar().showMessage(self.tr('Unable to read {0}: {1}').format(page.directory, error), 8000)
        else:
            self.statusBar().clearMessage()

    def _queue_archive_open(
        self,
        path: Path,
        *,
        page_key: str | None = None,
        display_title: str | None = None,
        ancestors: tuple[tuple[str, str], ...] = (),
        location_text: str | None = None,
        source_offset: int = 0,
        source_size: int | None = None,
        parents: tuple[MixArchiveParent, ...] = (),
        discover_names: bool = True,
        reload_existing: bool = False,
    ) -> None:
        if not path.is_file():
            return
        try:
            normalized_path = path.expanduser().resolve()
        except OSError:
            return
        if normalized_path.suffix.casefold() != ".mix":
            try:
                with normalized_path.open("rb") as source:
                    prefix = source.read(128)
                file_size = normalized_path.stat().st_size
            except OSError:
                return
            if detect_content_type(prefix, file_size) != "MIX":
                return
        key = page_key or str(normalized_path).casefold()
        if key in self._pending_paths:
            return
        existing = self._pages_by_path.get(key)
        if existing is not None and not (
            reload_existing and isinstance(existing, MixArchivePage)
        ):
            if isinstance(existing, MixArchivePage):
                self._update_page_navigation_context(
                    existing,
                    ancestors,
                    location_text or str(existing.archive.path),
                )
            self.tabs.setCurrentWidget(existing)
            return
        if reload_existing:
            self._pending_replacements.add(key)
        self._pending_paths[key] = normalized_path
        if display_title is not None:
            self._pending_titles[key] = display_title
        if ancestors:
            self._pending_ancestors[key] = ancestors
        if location_text is not None:
            self._pending_locations[key] = location_text
        if discover_names:
            self._start_open_progress(
                key,
                self.tr("Opening MIX Archive"),
                self.tr("Matching known MIX names in {0}...").format(
                    display_title or normalized_path.name
                ),
                toast_subject=self.tr("MIX Archive"),
            )
        future = self._task_executor.submit(
            self._archive_load_session.load,
            normalized_path,
            source_offset=source_offset,
            source_size=source_size,
            parents=parents,
            discover_names=discover_names,
            refresh_candidates=discover_names,
        )
        self._bind_open_progress(key, future)
        future.add_done_callback(
            lambda completed, pending_key=key: self._forward_archive_result(pending_key, completed)
        )

    def _forward_archive_result(self, path_key: str, future: Future[MixArchiveIndex]) -> None:
        try:
            archive = future.result()
        except CancelledError:
            return
        except Exception as exc:
            self._open_signals.completed.emit(path_key, None, str(exc))
        else:
            self._open_signals.completed.emit(path_key, archive, "")

    @Slot(str, object, str)
    def _on_archive_opened(self, path_key: str, archive: object, error: str) -> None:
        path = self._pending_paths.pop(path_key, None)
        if path is None:
            return
        replace_existing = path_key in self._pending_replacements
        self._pending_replacements.discard(path_key)
        display_title = self._pending_titles.pop(path_key, None)
        ancestors = self._pending_ancestors.pop(path_key, ())
        location_text = self._pending_locations.pop(path_key, None)
        is_nested_archive = bool(ancestors)
        if isinstance(archive, MixArchiveIndex):
            existing = self._pages_by_path.get(path_key)
            try:
                if replace_existing and isinstance(existing, MixArchivePage):
                    existing.replace_archive(archive)
                    self._update_page_navigation_context(
                        existing,
                        ancestors,
                        location_text or str(archive.path),
                    )
                    self.tabs.setCurrentWidget(existing)
                    existing.table.setFocus()
                else:
                    self._show_archive(
                        archive,
                        path_key=path_key,
                        display_title=display_title,
                        ancestors=ancestors,
                        location_text=location_text,
                    )
            finally:
                self._finish_open_progress(path_key, success=True)
        else:
            self._finish_open_progress(path_key, success=False)
            location = display_title if is_nested_archive and display_title else str(path)
            QMessageBox.warning(self, self.tr("Unable to open MIX archive"), self.tr('{0}\n\n{1}').format(location, error))
            if path_key in self._unsaved_mix_roots:
                self._unsaved_mix_roots.discard(path_key)
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
        if not self._pending_paths and self._restore_active_path_key:
            page = self._pages_by_path.get(self._restore_active_path_key)
            if page is not None:
                self.tabs.setCurrentWidget(page)
                page.table.setFocus()
            self._restore_active_path_key = None
        if not self._pending_paths and self._reload_archives_when_idle:
            QTimer.singleShot(0, self._reload_open_archives)
        self._update_open_status()
        self._sync_workspace_actions()

    # @arch mix-browser.community-name-database-download-confirmation handler | en: Confirms the remote database size before starting a download | zh: 下载前显示社区数据库大小并等待用户确认
    def _request_community_name_database_download(
        self,
        page: MixNameSourcesPage,
    ) -> None:
        if self._community_database_size_request_pending:
            return
        if self._community_database_size_bytes is not None:
            self._confirm_community_name_database_download(
                page,
                self._community_database_size_bytes,
            )
            return

        page.community_download_button.setEnabled(False)
        self._community_database_size_request_pending = True
        confirmation = YesNoQuestionDialog(
            self.tr("Confirm Community Database Download"),
            self._community_name_database_download_confirmation_text(
                page,
                None,
                checking_size=True,
            ),
            parent=page,
            yes_text=self.tr("Yes"),
            no_text=self.tr("No"),
        )
        confirmation.yes_button.setEnabled(False)
        confirmation.finished.connect(
            lambda result, source_page=page, dialog=confirmation: self._on_community_name_database_download_confirmation_finished(
                source_page,
                dialog,
                result,
            )
        )
        self._community_database_confirmation_page = page
        self._community_database_confirmation_box = confirmation
        confirmation.open()

        future = self._task_executor.submit(
            self._archive_application.community_name_database_size_bytes
        )
        future.add_done_callback(
            lambda completed, source_page=page: self._forward_community_name_database_download_confirmation_size(
                source_page,
                completed,
            )
        )

    def _forward_community_name_database_download_confirmation_size(
        self,
        page: MixNameSourcesPage,
        future: Future,
    ) -> None:
        try:
            size_bytes = future.result()
        except Exception as exc:
            size_bytes = None
            error = str(exc)
        else:
            error = ""
        try:
            self._community_name_database_signals.download_confirmation_size_completed.emit(
                page,
                size_bytes,
                error,
            )
        except RuntimeError:
            return

    @Slot(object, object, str)
    def _on_community_name_database_download_confirmation_size_completed(
        self,
        page: object,
        size_bytes: object,
        _error: str,
    ) -> None:
        self._community_database_size_request_pending = False
        if not isinstance(page, MixNameSourcesPage):
            return
        try:
            page.community_download_button.setEnabled(True)
            if isinstance(size_bytes, int) and size_bytes > 0:
                self._community_database_size_bytes = size_bytes
            else:
                size_bytes = self._community_database_size_bytes
            confirmation = self._community_database_confirmation_box
            if (
                confirmation is None
                or self._community_database_confirmation_page is not page
                or not confirmation.isVisible()
            ):
                return
            confirmation.set_message(
                self._community_name_database_download_confirmation_text(
                    page,
                    size_bytes if isinstance(size_bytes, int) else None,
                )
            )
            confirmation.yes_button.setEnabled(True)
        except RuntimeError:
            return

    # @arch mix-browser.community-name-database-confirmation-finished handler | en: Starts a confirmed community database download and releases its size dialog | zh: 根据用户确认启动社区数据库下载并释放大小提示框
    def _on_community_name_database_download_confirmation_finished(
        self,
        page: MixNameSourcesPage,
        confirmation: YesNoQuestionDialog,
        result: int,
    ) -> None:
        if self._community_database_confirmation_box is confirmation:
            self._community_database_confirmation_box = None
            self._community_database_confirmation_page = None
        try:
            if not self._community_database_size_request_pending:
                page.community_download_button.setEnabled(True)
        except RuntimeError:
            return
        confirmation.deleteLater()
        if (
            result == QDialog.DialogCode.Accepted.value
            and not self._community_database_size_request_pending
        ):
            self._start_community_name_database_download(page)

    def _confirm_community_name_database_download(
        self,
        page: MixNameSourcesPage,
        size_bytes: int | None,
    ) -> None:
        confirmation = YesNoQuestionDialog(
            self.tr("Confirm Community Database Download"),
            self._community_name_database_download_confirmation_text(
                page,
                size_bytes,
            ),
            parent=page,
            yes_text=self.tr("Yes"),
            no_text=self.tr("No"),
        )
        if confirmation.exec() == QDialog.DialogCode.Accepted:
            self._start_community_name_database_download(page)

    def _community_name_database_download_confirmation_text(
        self,
        page: MixNameSourcesPage,
        size_bytes: int | None,
        *,
        checking_size: bool = False,
    ) -> str:
        if checking_size:
            details = self.tr("Checking file size...")
        elif size_bytes is not None:
            details = self.tr("File size: {0}").format(format_byte_size(size_bytes))
        else:
            details = self.tr("File size unavailable")
        message = self.tr(
            "Start downloading the CnCNet community MIX name database?\n\n{0}"
        ).format(details)
        if page.community_database_downloaded:
            message += "\n\n" + self.tr(
                "The existing copy will be replaced after the new download is validated."
            )
        return message

    # @arch mix-browser.download-community-name-database-handler handler | en: Starts the optional community database download with shared progress UI | zh: 使用共享进度界面启动可选社区数据库下载
    def _start_community_name_database_download(
        self,
        page: MixNameSourcesPage,
    ) -> None:
        page.community_download_button.setEnabled(False)
        cancellation = TaskCancellationToken()
        progress = TaskProgressDialog(
            self._progress_controller,
            self.tr("Downloading Community Database"),
            self.tr("Downloading the CnCNet community MIX name database..."),
            toast_subject=self.tr("Community Database"),
            mode=ProgressMode.INDETERMINATE,
            cancel_callback=cancellation.cancel,
            parent=page.window(),
        )
        progress.show()
        report_progress = lambda completed, total: self._community_name_database_signals.progress.emit(
            progress,
            completed,
            total,
        )
        future = self._task_executor.submit(
            self._archive_application.download_community_name_database,
            progress=report_progress,
            cancellation_requested=cancellation.is_cancelled,
        )
        future.add_done_callback(
            lambda completed, source_page=page, task_dialog=progress: self._forward_community_name_database_download(
                source_page,
                task_dialog,
                completed,
            )
        )

    def _forward_community_name_database_download(
        self,
        page: MixNameSourcesPage,
        progress: TaskProgressDialog,
        future: Future,
    ) -> None:
        try:
            result = future.result()
        except (CancelledError, InterruptedError):
            result = None
            error = "cancelled"
        except Exception as exc:
            result = None
            error = str(exc)
        else:
            error = ""
        try:
            self._community_name_database_signals.completed.emit(
                page,
                progress,
                result,
                error,
            )
        except RuntimeError:
            return

    @Slot(object, int, int)
    def _on_community_name_database_progress(
        self,
        progress: object,
        completed: int,
        total: int,
    ) -> None:
        if not isinstance(progress, TaskProgressDialog):
            return
        if total > 0:
            if (
                progress.mode is not ProgressMode.DETERMINATE
                or progress.total != total
            ):
                progress.set_mode(ProgressMode.DETERMINATE, total)
            progress.set_progress(completed, total)
        elif completed > 0:
            progress.set_message(
                self.tr("Downloaded {0}").format(format_byte_size(completed))
            )

    @Slot(object, object, object, str)
    def _on_community_name_database_download_completed(
        self,
        page: object,
        progress: object,
        result: object,
        error: str,
    ) -> None:
        if isinstance(progress, TaskProgressDialog):
            try:
                completion_message = self.tr("Completed.")
                completion_kind = "success"
                if error == "cancelled":
                    completion_message = self.tr("Cancelled.")
                    completion_kind = "info"
                elif error or not isinstance(result, dict):
                    completion_message = self.tr("Failed.")
                    completion_kind = "error"
                progress.finish(
                    completion_message,
                    completion_kind=completion_kind,
                )
            except RuntimeError:
                pass
        if not isinstance(page, MixNameSourcesPage):
            return
        try:
            page.community_download_button.setEnabled(True)
            if error == "cancelled":
                return
            if error or not isinstance(result, dict):
                QMessageBox.warning(
                    page,
                    self.tr("Community Database Download Failed"),
                    self.tr(
                        "The community MIX name database could not be downloaded:\n{0}"
                    ).format(error or self.tr("The download returned no database.")),
                )
                return
            size_bytes = result.get("size_bytes")
            if isinstance(size_bytes, int) and size_bytes > 0:
                self._community_database_size_bytes = size_bytes
            enable_source = (
                page.community_checkbox.isChecked()
                if page.community_database_downloaded
                else True
            )
            page.set_community_database_downloaded(
                True,
                enable_source=enable_source,
            )
            if self._community_names_enabled:
                self._archive_load_session = self._archive_loader.create_session()
                self._reload_open_archives()
        except RuntimeError:
            return

    def _start_palette_catalog_refresh(
        self,
        dialog: PaletteSourcesPage | None,
        *,
        directory: Path | None = None,
        overlay_handoff: WindowDimOverlayLease | None = None,
    ) -> None:
        if directory is None and dialog is not None:
            raw_directory = dialog.directory_edit.text().strip()
            directory = (
                Path(raw_directory).expanduser() if raw_directory else None
            )
        if directory is None or not directory.is_dir():
            if overlay_handoff is not None:
                overlay_handoff.release()
            QMessageBox.warning(
                dialog or self,
                self.tr("Invalid Game Directory"),
                self.tr("Select an existing game directory before rebuilding the game index."),
            )
            return
        try:
            directory = directory.resolve()
        except OSError:
            pass

        try:
            if dialog is not None:
                dialog.refresh_palette_button.setEnabled(False)
            cancellation = Event()
            progress = TaskProgressDialog(
                self._progress_controller,
                self.tr("Rebuilding Game Index"),
                self.tr("Scanning game palettes and Rules/Art in {0}...").format(directory),
                toast_subject=self.tr("Game Index"),
                mode=ProgressMode.INDETERMINATE,
                cancel_callback=cancellation.set,
                overlay_handoff=overlay_handoff,
                parent=dialog or self,
            )
            progress.show()
            overlay_handoff = None
            future = self._task_executor.submit(
                refresh_game_palette_catalog,
                directory,
                cancellation_event=cancellation,
            )
            future.add_done_callback(
                lambda completed, palette_dialog=dialog, task_dialog=progress, scanned_directory=directory: self._forward_palette_catalog_refresh(
                    palette_dialog,
                    task_dialog,
                    scanned_directory,
                    completed,
                )
            )
        finally:
            if overlay_handoff is not None:
                overlay_handoff.release()

    def _forward_palette_catalog_refresh(
        self,
        dialog: PaletteSourcesPage | None,
        progress: TaskProgressDialog,
        directory: Path,
        future: Future,
    ) -> None:
        try:
            result = future.result()
        except CancelledError:
            result = None
            error = "cancelled"
        except Exception as exc:
            result = None
            error = str(exc)
        else:
            error = ""
        try:
            self._palette_catalog_signals.completed.emit(
                dialog,
                progress,
                directory,
                result,
                error,
            )
        except RuntimeError:
            return

    @Slot(object, object, object, object, str)
    def _on_palette_catalog_refresh_completed(
        self,
        dialog: object,
        progress: object,
        directory: object,
        result: object,
        error: str,
    ) -> None:
        if isinstance(progress, TaskProgressDialog):
            try:
                completion_message = self.tr("Completed.")
                completion_kind = "success"
                if error == "cancelled":
                    completion_message = self.tr("Cancelled.")
                    completion_kind = "info"
                elif error or result is None:
                    completion_message = self.tr("Failed.")
                    completion_kind = "error"
                progress.finish(
                    completion_message,
                    completion_kind=completion_kind,
                )
            except RuntimeError:
                pass
        palette_dialog = (
            dialog if isinstance(dialog, PaletteSourcesPage) else None
        )
        if palette_dialog is not None:
            try:
                palette_dialog.refresh_palette_button.setEnabled(
                    bool(palette_dialog.directory_edit.text().strip())
                )
            except RuntimeError:
                return
        if isinstance(directory, Path):
            preload_key = game_palette_catalog_directory_key(directory)
            self._palette_catalog_preloads.pop(preload_key, None)
        if error == "cancelled":
            return
        if error or result is None:
            QMessageBox.warning(
                palette_dialog or self,
                self.tr("Palette Data Refresh Failed"),
                error or self.tr("The palette data could not be refreshed."),
            )
            return
        if isinstance(directory, Path):
            self._palette_catalog_expired_declined.discard(
                game_palette_catalog_directory_key(directory)
            )
        if self._palette_directory is None:
            return
        if not isinstance(directory, Path):
            return
        requested_directory = directory
        try:
            same_directory = requested_directory.resolve() == self._palette_directory.resolve()
        except OSError:
            same_directory = requested_directory == self._palette_directory
        if same_directory:
            self._refresh_current_preview()

    def _refresh_current_preview(self) -> None:
        page = self.tabs.currentWidget()
        if not isinstance(page, (MixArchivePage, DirectoryBrowserPage)):
            return
        index = page.table.currentIndex()
        model = page.entry_table.source_model
        if not index.isValid():
            return
        entry = model.entry_at(index.row())
        if isinstance(entry, (MixEntry, DirectoryEntry)):
            self._request_entry_preview(page.path_key, entry)

    def _ensure_game_palette_catalog_snapshot(self, directory: Path) -> None:
        if game_palette_catalog_is_ready_or_loading(directory):
            return
        key = game_palette_catalog_directory_key(directory)
        if key in self._palette_catalog_expired_declined:
            return
        existing = self._palette_catalog_preloads.get(key)
        if existing is not None:
            return

        mark_game_palette_catalog_scheduled(directory)
        cancellation = Event()
        self._palette_catalog_cancellations[key] = cancellation

        def notify_cache_check_completed() -> None:
            try:
                self._palette_catalog_signals.snapshot_cache_check_completed.emit(
                    directory
                )
            except RuntimeError:
                pass

        def notify_loading_started() -> None:
            try:
                self._palette_catalog_signals.snapshot_loading_started.emit(
                    directory
                )
            except RuntimeError:
                pass

        try:
            future = self._task_executor.submit(
                load_game_palette_catalog_snapshot,
                directory,
                cancellation_event=cancellation,
                on_cache_check_completed=notify_cache_check_completed,
                on_loading_started=notify_loading_started,
            )
        except Exception:
            self._palette_catalog_cancellations.pop(key, None)
            clear_game_palette_catalog_scheduled(directory)
            raise
        self._palette_catalog_preloads[key] = future
        future.add_done_callback(
            lambda completed, scanned_directory=directory: self._forward_game_palette_catalog_snapshot(
                scanned_directory,
                completed,
            )
        )

    # @arch mix-browser.palette-catalog-check-progress-handler handler | en: Starts palette loading progress after the cached index passes its version check | zh: 缓存索引通过版本检查后启动色盘加载进度窗
    def _on_palette_catalog_snapshot_cache_check_completed(
        self,
        directory: object,
    ) -> None:
        if not isinstance(directory, Path):
            return
        key = game_palette_catalog_directory_key(directory)
        cancellation = self._palette_catalog_cancellations.get(key)
        if cancellation is None or cancellation.is_set():
            return
        if key in self._palette_catalog_progress:
            return
        progress = TaskProgressDialog(
            self._progress_controller,
            self.tr("Loading Game Palette Data"),
            self.tr("Loading palettes and art rules in {0}...").format(
                directory
            ),
            toast_subject=self.tr("Game Palette Data"),
            mode=ProgressMode.INDETERMINATE,
            cancel_callback=cancellation.set,
            parent=self,
        )
        progress.hidden.connect(
            lambda task=progress, catalog_key=key: self._forget_palette_catalog_progress(
                catalog_key,
                task,
            )
        )
        progress.helper_unavailable.connect(
            lambda task=progress, catalog_key=key: self._forget_palette_catalog_progress(
                catalog_key,
                task,
            )
        )
        self._palette_catalog_progress[key] = progress
        progress.show()

    @Slot(object)
    def _on_palette_catalog_snapshot_loading_started(
        self,
        directory: object,
    ) -> None:
        if not isinstance(directory, Path):
            return
        key = game_palette_catalog_directory_key(directory)
        progress = self._palette_catalog_progress.get(key)
        if progress is None:
            return
        progress.set_title(self.tr("Loading Game Palette Data"))
        progress.set_message(
            self.tr("Loading palettes and art rules in {0}...").format(
                directory
            )
        )

    def _forget_palette_catalog_progress(
        self,
        key: str,
        progress: TaskProgressDialog,
    ) -> None:
        if self._palette_catalog_progress.get(key) is progress:
            self._palette_catalog_progress.pop(key, None)

    def _forward_game_palette_catalog_snapshot(
        self,
        directory: Path,
        future: Future,
    ) -> None:
        try:
            result = future.result()
        except CancelledError:
            result = None
            error = "cancelled"
        except GamePaletteCatalogCacheExpiredError:
            result = None
            error = "cache_expired"
        except Exception as exc:
            result = None
            error = str(exc)
        else:
            error = ""
        try:
            self._palette_catalog_signals.snapshot_completed.emit(
                directory,
                result,
                error,
            )
        except RuntimeError:
            return

    @Slot(object, object, str)
    def _on_palette_catalog_snapshot_completed(
        self,
        directory: object,
        result: object,
        error: str,
    ) -> None:
        if not isinstance(directory, Path):
            return
        key = game_palette_catalog_directory_key(directory)
        self._palette_catalog_preloads.pop(key, None)
        self._palette_catalog_cancellations.pop(key, None)
        progress = self._palette_catalog_progress.get(key)
        if progress is not None:
            try:
                completion_message = self.tr("Completed.")
                completion_kind = "success"
                if error == "cancelled":
                    completion_message = self.tr("Cancelled.")
                    completion_kind = "info"
                elif error or result is None:
                    completion_message = self.tr("Failed.")
                    completion_kind = "error"
                progress.finish(
                    completion_message,
                    completion_kind=completion_kind,
                    show_toast=(
                        error == "cancelled"
                        or (not error and result is not None)
                    ),
                )
            except RuntimeError:
                pass
        if error == "cancelled":
            return
        if error == "cache_expired":
            confirmation = YesNoQuestionDialog(
                self.tr("Game Index Cache Expired"),
                self.tr(
                    "The cached game index is outdated. Rebuild it now? "
                    "Choosing No keeps the existing cache unchanged and "
                    "attempts to use it read-only for this session."
                ),
                parent=self,
                yes_text=self.tr("Yes"),
                no_text=self.tr("No"),
            )
            overlay_handoff_box: list[WindowDimOverlayLease | None] = [None]
            confirmation.yes_button.pressed.connect(
                lambda box=overlay_handoff_box: box.__setitem__(
                    0,
                    self._progress_controller.acquire_overlay_handoff(self),
                )
            )
            choice = confirmation.exec()
            confirmation.deleteLater()
            if choice == QDialog.DialogCode.Accepted.value:
                self._start_palette_catalog_refresh(
                    None,
                    directory=directory,
                    overlay_handoff=overlay_handoff_box[0],
                )
            else:
                if overlay_handoff_box[0] is not None:
                    overlay_handoff_box[0].release()
                self._palette_catalog_expired_declined.add(key)
                allow_game_palette_catalog_stale_read(directory)
                self._refresh_current_preview()
            return
        if error or result is None:
            QMessageBox.warning(
                self,
                self.tr("Game Palette Data Load Failed"),
                error or self.tr("The game palette data could not be loaded."),
            )

    def _reload_open_archives(self) -> None:
        if self._pending_paths:
            self._reload_archives_when_idle = True
            return
        self._reload_archives_when_idle = False
        pages = [
            self.tabs.widget(index)
            for index in range(self.tabs.count())
            if isinstance(self.tabs.widget(index), MixArchivePage)
        ]
        if not pages:
            return
        current_page = self.tabs.currentWidget()
        self._restore_active_path_key = getattr(current_page, "path_key", None)
        archives_to_reload = [
            (
                page.archive.path,
                page.path_key,
                page.display_title,
                page.ancestors,
                page.location_text,
                page.archive.source_offset,
                page.archive.source_size if page.archive.source_offset else None,
                page.archive.parents,
            )
            for page in pages
        ]
        for index in reversed(range(self.tabs.count())):
            page = self.tabs.widget(index)
            if not isinstance(page, MixArchivePage):
                continue
            self.tabs.removeTab(index)
            self._cancel_entry_preview(page.path_key)
            self._pages_by_path.pop(page.path_key, None)
            page.preview.shutdown()
            page.deleteLater()
        self._sync_breadcrumb_navigation()
        self._sync_empty_state()
        for (
            path,
            page_key,
            display_title,
            ancestors,
            location_text,
            source_offset,
            source_size,
            parents,
        ) in archives_to_reload:
            self._queue_archive_open(
                path,
                page_key=page_key,
                display_title=display_title,
                ancestors=ancestors,
                location_text=location_text,
                source_offset=source_offset,
                source_size=source_size,
                parents=parents,
            )
        self._update_open_status()

    def _update_open_status(self) -> None:
        if self._pending_paths:
            path_key = next(iter(self._pending_paths))
            path = self._pending_paths[path_key]
            title = self._pending_titles.get(path_key, path.name)
            self.statusBar().showMessage(self.tr('Opening {0} ({1} queued)').format(title, len(self._pending_paths)))
        else:
            self.statusBar().clearMessage()

    def _show_archive(
        self,
        archive: MixArchiveIndex,
        *,
        path_key: str | None = None,
        display_title: str | None = None,
        ancestors: tuple[tuple[str, str], ...] = (),
        location_text: str | None = None,
        _preview_creation_ready: bool = False,
    ) -> None:
        path_key = path_key or str(archive.path).casefold()
        existing = self._pages_by_path.get(path_key)
        if existing is not None:
            self._update_page_navigation_context(
                existing,
                ancestors,
                location_text or str(existing.archive.path),
            )
            self.tabs.setCurrentWidget(existing)
            existing.table.setFocus()
            return

        title = display_title or archive.path.name
        page_location = location_text or str(archive.path)
        if not _preview_creation_ready:
            message = self.tr("Creating the preview area for this tab...")
            if self._open_progress_dialog is not None:
                self._open_progress_dialog.set_message(message)
            else:
                self._run_with_setup_progress(
                    self.tr("Preparing Preview Area"),
                    message,
                    self.tr("the preview area"),
                    lambda: self._show_archive(
                        archive,
                        path_key=path_key,
                        display_title=display_title,
                        ancestors=ancestors,
                        location_text=location_text,
                        _preview_creation_ready=True,
                    ),
                    toast_subject=self.tr("Preview Area"),
                )
                return

        page = MixArchivePage(
            archive,
            path_key,
            title,
            ancestors=ancestors,
            location_text=page_location,
            parent=self.tabs,
            renderer_resources=self._voxel_renderer_resources,
            interaction_help=self._interaction_help,
            palette_use_categories_enabled=self._palette_use_categories_enabled,
            voxel_view_mode=self._voxel_view_mode,
            progress_controller=self._progress_controller,
            task_executor=self._task_executor,
        )
        page.status_regions.encoding_combo.currentIndexChanged.connect(
            lambda index, target=page: self._on_status_encoding_changed(
                target,
                index,
            )
        )
        self._configure_entry_type_filters(page.entry_table)
        self._apply_auto_play_preferences(page)
        self._apply_animation_playback_preferences(page)
        self._apply_preview_background(page)
        self._apply_preview_shp_shadow_color(page)
        self._apply_preview_asset_boundaries_visibility(page)
        self._apply_preview_transparent_index_preference(page)
        page.preview.set_exclude_empty_frames(
            self._preview_exclude_empty_shp_frames
        )
        page.preview.set_shp_segment_dropdown_wheel_disabled(
            self._shp_segment_dropdown_wheel_disabled
        )
        page.preview.set_shp_segment_presets_exempt_from_multi_select(
            self._shp_segment_presets_exempt_from_multi_select
        )
        page.preview.auto_play_preference_changed.connect(
            self._set_auto_play_preference
        )
        page.preview.animation_playback_preference_changed.connect(
            self._set_animation_playback_preferences
        )
        page.preview.animation_fixed_interval_preference_changed.connect(
            self._set_animation_fixed_interval_preference
        )
        page.preview.animation_loop_mode_preference_changed.connect(
            self._set_animation_loop_mode_preference
        )
        page.preview.animation_loop_enabled_changed.connect(
            self._set_animation_loop_enabled_preference
        )
        page.preview.game_config_version_changed.connect(
            lambda version, target=page: self._set_game_config_version(
                target,
                version,
            )
        )
        page.preview.background_preference_changed.connect(
            self._set_preview_background_preference
        )
        page.preview.shp_shadow_color_preference_changed.connect(
            self._set_preview_shp_shadow_color
        )
        page.preview.boundary_visibility_preference_changed.connect(
            self._set_preview_asset_boundaries_visible
        )
        page.preview.transparent_index_preference_changed.connect(
            self._set_preview_transparent_index_is_transparent
        )
        page.preview.shp_empty_frame_filter_changed.connect(
            self._set_preview_exclude_empty_shp_frames
        )
        page.preview.shp_segment_dropdown_wheel_preference_changed.connect(
            self._set_shp_segment_dropdown_wheel_disabled
        )
        page.preview.shp_segment_presets_multi_select_preference_changed.connect(
            self._set_shp_segment_presets_exempt_from_multi_select
        )
        page.preview.palette_use_categories_preference_changed.connect(
            self._set_palette_use_categories_preference
        )
        page.preview.voxel_view_mode_preference_changed.connect(
            self._set_voxel_view_mode_preference
        )
        page.preview.shp_frame_export_requested.connect(
            lambda target=page: self._open_shp_frame_export(target)
        )
        page.preview.hover_status_changed.connect(
            lambda message, target=page: self._on_preview_hover_status_changed(
                target,
                message,
            )
        )
        page.navigate_requested.connect(self._activate_page)
        page.preview_requested.connect(
            lambda entry, key=path_key: self._request_entry_preview(key, entry)
        )
        page.preview_state_changed.connect(self._sync_active_status)
        page.filter_state_changed.connect(self._sync_active_status)
        page.context_menu_requested.connect(
            lambda position, target=page: self._show_entry_context_menu(target, position)
        )
        page.drag_requested.connect(lambda target=page: self._start_table_drag(target))
        page.drag_cancelled.connect(lambda target=page: self._cancel_table_drag(target))
        page.table.selectionModel().selectionChanged.connect(self._sync_workspace_actions)
        self._pages_by_path[path_key] = page
        index = self.tabs.addTab(
            page,
            browser_entry_icon(
                is_directory=False,
                name=archive.path.name,
                file_type="MIX",
            ),
            title,
        )
        self._style_tab_close_button(index)
        self.tabs.setTabToolTip(index, page.location_text)
        self._sync_empty_state()
        self.tabs.setCurrentIndex(index)
        page.table.setFocus()
        self._sync_breadcrumb_navigation()
        self._register_drop_targets(page)
        page.table.activated.connect(
            lambda index, opened_page=page: self._open_entry(opened_page, index)
        )
        self._update_window_title()

    def _request_entry_preview(self, path_key: str, entry: object) -> None:
        page = self._pages_by_path.get(path_key)
        if page is None:
            return
        if self.tabs.currentWidget() is not page:
            return
        self._cancel_game_config_palette_update(page)
        self._cancel_entry_preview(path_key)
        if isinstance(page, MixArchivePage) and isinstance(entry, MixEntry):
            if not is_previewable_file(entry.name or "", entry.file_type):
                page.clear_preview()
                return
            loader = load_entry_preview
            source = page.archive
        elif isinstance(page, DirectoryBrowserPage) and isinstance(entry, DirectoryEntry):
            if entry.is_directory or not is_previewable_file(
                entry.path.name,
                entry.file_type,
            ):
                page.clear_preview()
                return
            loader = load_path_preview
            source = entry.path
        else:
            page.clear_preview()
            return

        self._next_preview_request_id += 1
        request_id = self._next_preview_request_id
        cancellation_event = Event()
        page.show_preview_loading(request_id, entry)
        self._preview_requests[request_id] = path_key
        self._preview_cancellations[request_id] = cancellation_event
        palette_context = tuple(title for _, title in page.ancestors) + (
            page.display_title,
        )
        self._pending_preview_path_key = path_key
        self._pending_preview_request_id = request_id
        self._pending_preview_start = lambda: self._start_entry_preview(
            path_key,
            request_id,
            loader,
            source,
            entry,
            palette_context,
            cancellation_event,
        )
        self._preview_start_timer.start()

    def _start_pending_entry_preview(self) -> None:
        start = self._pending_preview_start
        self._pending_preview_start = None
        self._pending_preview_path_key = None
        self._pending_preview_request_id = None
        if start is not None:
            start()

    def _start_entry_preview(
        self,
        path_key: str,
        request_id: int,
        loader: Callable[..., EntryPreviewResult],
        source: MixArchiveIndex | Path,
        entry: MixEntry | DirectoryEntry,
        palette_context: tuple[str, ...],
        cancellation_event: Event,
    ) -> None:
        page = self._pages_by_path.get(path_key)
        if (
            page is None
            or self.tabs.currentWidget() is not page
            or page.current_entry() != entry
            or self._preview_requests.get(request_id) != path_key
        ):
            self._preview_requests.pop(request_id, None)
            self._preview_cancellations.pop(request_id, None)
            return
        if isinstance(entry, MixEntry):
            future = self._task_executor.submit(
                loader,
                source,
                entry,
                self._palette_directory,
                palette_theater=self._palette_theater,
                xcc_names_enabled=self._xcc_names_enabled,
                community_names_enabled=self._community_names_enabled,
                palette_library=self._palette_library_rules,
                include_game_palettes=self._palette_directory is None,
                game_config_version=page.preview.game_config_version_preference(),
                palette_context=palette_context,
                cancellation_event=cancellation_event,
            )
        else:
            future = self._task_executor.submit(
                loader,
                source,
                self._palette_directory,
                palette_theater=self._palette_theater,
                xcc_names_enabled=self._xcc_names_enabled,
                community_names_enabled=self._community_names_enabled,
                palette_library=self._palette_library_rules,
                include_game_palettes=self._palette_directory is None,
                game_config_version=page.preview.game_config_version_preference(),
                palette_context=palette_context,
                cancellation_event=cancellation_event,
            )
        self._preview_futures[path_key] = (request_id, future)
        future.add_done_callback(
            lambda completed, pending_id=request_id: self._forward_entry_preview(pending_id, completed)
        )

    def _cancel_entry_preview(self, path_key: str) -> bool:
        cancelled_pending = False
        request_ids: list[int] = []
        if self._pending_preview_path_key == path_key:
            self._preview_start_timer.stop()
            if self._pending_preview_request_id is not None:
                request_ids.append(self._pending_preview_request_id)
            self._pending_preview_path_key = None
            self._pending_preview_request_id = None
            self._pending_preview_start = None
            cancelled_pending = True
        pending = self._preview_futures.pop(path_key, None)
        if pending is not None:
            request_id, future = pending
            request_ids.append(request_id)
        else:
            future = None
        for request_id in request_ids:
            self._preview_requests.pop(request_id, None)
            self._preview_palette_base_results.pop(request_id, None)
            cancellation_event = self._preview_cancellations.pop(request_id, None)
            if cancellation_event is not None:
                cancellation_event.set()
        if future is not None:
            future.cancel()
        return cancelled_pending or pending is not None

    def _forward_entry_preview(
        self,
        request_id: int,
        future: Future[EntryPreviewResult],
    ) -> None:
        try:
            result = future.result()
        except CancelledError:
            result = None
            error = "cancelled"
        except Exception:
            result = None
            error = "read-failed"
        else:
            error = ""
        try:
            self._preview_signals.completed.emit(request_id, result, error)
        except RuntimeError:
            return

    @Slot(int, object, str)
    def _on_entry_preview_completed(
        self,
        request_id: int,
        result: object,
        error: str,
    ) -> None:
        path_key = self._preview_requests.get(request_id)
        if path_key is None:
            return
        pending = self._preview_futures.get(path_key)
        if pending is not None and pending[0] == request_id:
            self._preview_futures.pop(path_key, None)
        page = self._pages_by_path.get(path_key)
        if page is None:
            self._preview_requests.pop(request_id, None)
            self._preview_cancellations.pop(request_id, None)
            self._preview_palette_base_results.pop(request_id, None)
            return
        if error or not isinstance(result, EntryPreviewResult):
            result = EntryPreviewResult(
                "message",
                message=self.tr("The entry could not be read from the archive."),
            )
        if (
            self._palette_directory is not None
            and isinstance(result, EntryPreviewResult)
            and (result.frames or result.voxel_model is not None)
        ):
            self._ensure_game_palette_catalog_snapshot(self._palette_directory)
        if (
            not error
            and isinstance(result, EntryPreviewResult)
            and self._palette_directory is not None
            and (result.frames or result.voxel_model is not None)
        ):
            preview_entry = page.preview_entry
            cancellation_event = self._preview_cancellations.get(request_id)
            if cancellation_event is None:
                cancellation_event = Event()
                self._preview_cancellations[request_id] = cancellation_event
            if (
                isinstance(page, MixArchivePage)
                and isinstance(preview_entry, MixEntry)
            ):
                future = self._task_executor.submit(
                    load_entry_palette_update,
                    result,
                    page.archive,
                    preview_entry,
                    self._palette_directory,
                    palette_theater=self._palette_theater,
                    xcc_names_enabled=self._xcc_names_enabled,
                    community_names_enabled=self._community_names_enabled,
                    palette_library=self._palette_library_rules,
                    game_config_version=page.preview.game_config_version_preference(),
                    cancellation_event=cancellation_event,
                    palette_context=tuple(title for _, title in page.ancestors)
                    + (page.display_title,),
                )
            elif (
                isinstance(page, DirectoryBrowserPage)
                and isinstance(preview_entry, DirectoryEntry)
            ):
                palette_entry = MixEntry(
                    0,
                    0,
                    preview_entry.size,
                    preview_entry.path.name,
                    file_type=preview_entry.file_type,
                )
                future = self._task_executor.submit(
                    load_path_palette_update,
                    result,
                    preview_entry.path,
                    palette_entry,
                    self._palette_directory,
                    palette_theater=self._palette_theater,
                    xcc_names_enabled=self._xcc_names_enabled,
                    community_names_enabled=self._community_names_enabled,
                    palette_library=self._palette_library_rules,
                    game_config_version=page.preview.game_config_version_preference(),
                    cancellation_event=cancellation_event,
                    palette_context=tuple(title for _, title in page.ancestors)
                    + (page.display_title,),
                )
            else:
                future = None
            if future is not None:
                self._preview_palette_base_results[request_id] = result
                self._preview_cancellations[request_id] = cancellation_event
                self._preview_futures[path_key] = (request_id, future)
                future.add_done_callback(
                    lambda completed, pending_id=request_id: self._forward_entry_palette_update(
                        pending_id,
                        completed,
                    )
                )
                return
        page.show_preview_result(request_id, result)
        self._preview_requests.pop(request_id, None)
        self._preview_cancellations.pop(request_id, None)

    def _forward_entry_palette_update(
        self,
        request_id: int,
        future: Future[EntryPreviewResult],
    ) -> None:
        try:
            result = future.result()
        except CancelledError:
            result = None
            error = "cancelled"
        except Exception:
            result = None
            error = "read-failed"
        else:
            error = ""
        try:
            self._preview_signals.palette_completed.emit(request_id, result, error)
        except RuntimeError:
            return

    @Slot(int, object, str)
    def _on_entry_palette_update_completed(
        self,
        request_id: int,
        result: object,
        error: str,
    ) -> None:
        path_key = self._preview_requests.pop(request_id, None)
        if path_key is None:
            return
        self._preview_cancellations.pop(request_id, None)
        pending = self._preview_futures.get(path_key)
        if pending is not None and pending[0] == request_id:
            self._preview_futures.pop(path_key, None)
        base_result = self._preview_palette_base_results.pop(request_id, None)
        page = self._pages_by_path.get(path_key)
        if error or not isinstance(result, EntryPreviewResult):
            if page is not None and base_result is not None:
                page.show_preview_result(request_id, base_result)
                page.preview.show_palette_lookup_failure()
                page.preview_state_changed.emit()
            return
        if page is not None:
            page.show_preview_result(request_id, result)

    def _open_entry(self, page: MixArchivePage, index: QModelIndex) -> None:
        model = page.entry_table.source_model
        entry = model.entry_at(index.row()) if isinstance(model, MixEntryTableModel) else None
        if entry is None:
            return
        is_named_mix = Path(entry.name or "").suffix.casefold() == ".mix"
        is_detected_mix = (entry.file_type or "").casefold() == "mix"
        if not is_named_mix and not is_detected_mix:
            self._open_entry_with_default_application(page.archive, entry, page.path_key)
            return

        nested_key = f"{page.path_key}!{entry.file_id:08x}"
        existing = self._pages_by_path.get(nested_key)
        if existing is not None:
            if isinstance(existing, MixArchivePage):
                title = entry.name or f"{entry.file_id:08X}.mix"
                self._update_page_navigation_context(
                    existing,
                    (*page.ancestors, (page.path_key, page.display_title)),
                    f"{page.location_text} > {title}",
                )
            self.tabs.setCurrentWidget(existing)
            return
        if nested_key in self._pending_paths:
            return

        title = entry.name or f"{entry.file_id:08X}.mix"
        self._pending_paths[nested_key] = page.archive.path
        self._pending_titles[nested_key] = title
        self._pending_ancestors[nested_key] = (*page.ancestors, (page.path_key, page.display_title))
        self._pending_locations[nested_key] = f"{page.location_text} > {title}"
        self._start_open_progress(
            nested_key,
            self.tr("Opening Nested MIX"),
            self.tr('Loading {0}...').format(title),
            toast_subject=self.tr("Nested MIX"),
        )
        future = self._task_executor.submit(
            self._archive_load_session.load_nested,
            page.archive,
            entry,
            refresh_candidates=True,
        )
        self._bind_open_progress(nested_key, future)
        future.add_done_callback(
            lambda completed, pending_key=nested_key: self._forward_archive_result(pending_key, completed)
        )
        self._update_open_status()

    def _open_directory_entry(self, page: DirectoryBrowserPage, index: QModelIndex) -> None:
        model = page.entry_table.source_model
        entry = model.entry_at(index.row()) if isinstance(model, DirectoryEntryTableModel) else None
        if entry is None:
            return
        ancestors = (*page.ancestors, (page.path_key, page.display_title))
        if entry.is_directory:
            self._open_directory(entry.path, ancestors=ancestors)
            return
        if self._path_is_mix_archive(entry.path):
            self._queue_archive_open(
                entry.path,
                display_title=entry.path.name,
                ancestors=ancestors,
                location_text=f"{page.location_text} > {entry.path.name}",
            )
            self._update_open_status()
            return
        self._open_with_default_application(entry.path)

    def _open_entry_with_default_application(
        self,
        archive: MixArchiveIndex,
        entry: MixEntry,
        page_key: str,
    ) -> None:
        display_name = entry.name or f"Unknown (0x{entry.file_id:08X})"
        task_id, task = self._start_progress_task(
            "extract",
            display_name,
            self.tr('Creating a temporary copy of {0}...').format(display_name),
        )
        task.archive = archive
        task.entry = entry
        task.page_key = page_key
        progress = lambda completed, total: self._external_open_signals.progress.emit(
            task_id,
            completed,
            total,
        )
        task.future = self._task_executor.submit(
            extract_entry_to_temporary_file,
            archive,
            entry,
            self._temporary_root,
            progress=progress,
            cancellation_requested=task.cancellation.is_cancelled,
        )
        task.future.add_done_callback(
            lambda completed, pending_id=task_id: self._forward_progress_task(pending_id, completed)
        )

    def _run_with_setup_progress(
        self,
        title: str,
        message: str,
        context: str,
        operation: Callable[[], object],
        *,
        toast_subject: str,
        after: Callable[[object], None] | None = None,
        error_presenter: Callable[[Exception], None] | None = None,
        show_toast: bool = True,
    ) -> None:
        def report_error(error: Exception) -> None:
            self.statusBar().showMessage(
                self.tr("Unable to prepare {0}: {1}").format(
                    context,
                    str(error),
                ),
                10000,
            )

        def report_failure(error: Exception) -> None:
            if error_presenter is not None:
                error_presenter(error)
            else:
                report_error(error)

        if not self.isVisible():
            try:
                result = operation()
            except Exception as exc:
                report_failure(exc)
            else:
                if after is not None:
                    after(result)
            return

        progress = TaskProgressDialog(
            self._progress_controller,
            title,
            message,
            toast_subject=toast_subject,
            mode=ProgressMode.INDETERMINATE,
            cancel_callback=lambda: None,
            cancelable=False,
            use_owner_overlay=False,
            parent=self,
        )
        started = False

        def run(wait_for_progress_close: bool) -> None:
            nonlocal started
            if started:
                return
            started = True
            try:
                result = operation()
            except Exception as exc:
                error = exc
                result = None
            else:
                error = None

            def complete() -> None:
                if error is not None:
                    report_failure(error)
                elif after is not None:
                    after(result)

            if wait_for_progress_close:
                if error is not None or after is not None:
                    progress.hidden.connect(
                        lambda: QTimer.singleShot(0, complete)
                    )
                completion_message = (
                    self.tr("Failed.")
                    if error is not None
                    else self.tr("Completed.")
                )
                progress.finish(
                    completion_message,
                    completion_kind=(
                        "error" if error is not None else "success"
                    ),
                    show_toast=show_toast,
                )
            else:
                complete()
                progress.deleteLater()

        progress.shown.connect(lambda: run(True))
        progress.helper_unavailable.connect(lambda: run(False))
        progress.show()

    def _progress_task_toast_subject(self, kind: str, display_name: str) -> str:
        if kind in {"extract_archives", "extract_nested_containers"}:
            return display_name
        subjects = {
            "extract": self.tr("Temporary File"),
            "create_mix": self.tr("MIX Archive"),
            "create_nested_mix": self.tr("Nested MIX Archive"),
            "add": self.tr("Files"),
            "directory": self.tr("Folder Items"),
            "save": self.tr("MIX Archive"),
            "shp_export": self.tr("SHP Frames"),
        }
        return subjects.get(kind, self.tr("MIX Archive"))

    def _start_progress_task(
        self,
        kind: str,
        display_name: str,
        message: str,
        *,
        modified_path: str | None = None,
        total: int | None = None,
        progress_owner: QWidget | None = None,
    ) -> tuple[int, _ExternalProgressTask]:
        self._next_progress_task_id += 1
        task_id = self._next_progress_task_id
        cancellation = TaskCancellationToken()
        title = {
            "extract": self.tr("Creating temporary file"),
            "extract_archives": self.tr("Extracting {0}").format(display_name),
            "extract_nested_containers": self.tr("Extracting {0}").format(display_name),
            "create_mix": self.tr("Creating MIX archive"),
            "create_nested_mix": self.tr("Creating nested MIX archive"),
            "add": self.tr("Adding files"),
            "directory": self.tr("Updating folder items"),
            "save": self.tr("Saving MIX archive"),
            "shp_export": self.tr("Exporting SHP frames"),
        }.get(kind, self.tr("Updating MIX archive"))
        dialog = TaskProgressDialog(
            self._progress_controller,
            title,
            message,
            toast_subject=self._progress_task_toast_subject(kind, display_name),
            mode=(
                ProgressMode.DETERMINATE
                if total is not None
                else ProgressMode.INDETERMINATE
            ),
            total=total,
            cancel_callback=lambda pending_id=task_id: self._cancel_progress_task(pending_id),
            owner=progress_owner,
            parent=self,
        )
        task = _ExternalProgressTask(kind, display_name, dialog, cancellation, modified_path=modified_path)
        self._progress_tasks[task_id] = task
        dialog.show()
        return task_id, task

    def _cancel_progress_task(self, task_id: int) -> None:
        task = self._progress_tasks.get(task_id)
        if task is None:
            return
        task.cancellation.cancel()
        if task.future is not None:
            task.future.cancel()

    @Slot(int, int, int)
    def _on_progress_task_progress(self, task_id: int, completed: int, total: int) -> None:
        task = self._progress_tasks.get(task_id)
        if task is not None and total > 0:
            if (
                task.dialog.mode is not ProgressMode.DETERMINATE
                or task.dialog.total != total
            ):
                task.dialog.set_mode(ProgressMode.DETERMINATE, total)
            task.dialog.set_progress(completed, total)

    def _forward_progress_task(self, task_id: int, future: Future) -> None:
        try:
            result = future.result()
        except CancelledError:
            error = "cancelled"
            result = None
        except InterruptedError:
            error = "cancelled"
            result = None
        except NoExternalChangesError:
            error = "no-changes"
            result = None
        except ExternalFileChangedError:
            error = "source-changed"
            result = None
        except PermissionError:
            result = None
            error = "access-denied"
        except MixFormatError:
            result = None
            error = "unsupported-format"
        except ValueError:
            result = None
            error = "format-limit"
        except ApplicationApiError as exc:
            result = exc.message
            error = f"api:{exc.code}"
        except OSError:
            result = None
            error = "io-error"
        except Exception:
            result = None
            error = "failed"
        else:
            error = ""
        try:
            self._external_open_signals.completed.emit(task_id, result, error)
        except RuntimeError:
            return

    @Slot(int, object, str)
    def _on_external_entry_extracted(self, task_id: int, result: object, error: str) -> None:
        task = self._progress_tasks.pop(task_id, None)
        if task is None:
            return

        if task.kind == "extract":
            if error == "cancelled":
                task.dialog.finish(
                    self.tr("Cancelled."),
                    completion_kind="info",
                )
                self.statusBar().showMessage(self.tr("Temporary file creation cancelled."), 5000)
                return
            if error or not isinstance(result, ExtractedEntry):
                task.dialog.finish(
                    self.tr("Failed."),
                    completion_kind="error",
                )
                self.statusBar().showMessage(
                    self.tr('Could not create a temporary copy of {0}.').format(task.display_name),
                    8000,
                )
                return
            if task.cancellation.is_cancelled():
                task.dialog.finish(
                    self.tr("Cancelled."),
                    completion_kind="info",
                )
                shutil.rmtree(result.path.parent, ignore_errors=True)
                self.statusBar().showMessage(self.tr("Temporary file creation cancelled."), 5000)
                return
            try:
                opened = QDesktopServices.openUrl(QUrl.fromLocalFile(str(result.path)))
            except Exception:
                opened = False
            finally:
                task.dialog.finish(
                    self.tr("Completed.") if opened else self.tr("Failed."),
                    completion_kind="success" if opened else "error",
                )
            if not opened:
                shutil.rmtree(result.path.parent, ignore_errors=True)
                self.statusBar().showMessage(
                    self.tr('No default application could open {0}.').format(task.display_name),
                    8000,
                )
                return
            self._track_external_file(
                task.display_name,
                task.archive,
                task.entry,
                task.page_key,
                result,
            )
            self.statusBar().showMessage(
                self.tr('Opened {0} with the default application.').format(task.display_name),
                5000,
            )
            return

        completion_message = self.tr("Completed.")
        completion_kind = "success"
        if error == "cancelled" or (
            isinstance(result, dict) and result.get("cancelled")
        ):
            completion_message = self.tr("Cancelled.")
            completion_kind = "info"
        elif error:
            completion_message = self.tr("Failed.")
            completion_kind = "error"
        task.dialog.finish(
            completion_message,
            completion_kind=completion_kind,
        )
        if task.kind == "shp_export":
            export_dialog = self._shp_frame_export_tasks.pop(task_id, None)
            if export_dialog is not None and is_qobject_valid(export_dialog):
                export_dialog.set_export_running(False)
            if error == "cancelled" or (
                isinstance(result, dict) and result.get("cancelled")
            ):
                self.statusBar().showMessage(
                    self.tr(
                        "SHP frame export cancelled; changes were rolled back."
                    ),
                    6000,
                )
                return
            if error or not isinstance(result, dict):
                QMessageBox.warning(
                    self,
                    self.tr("SHP Frame Export Failed"),
                    str(result or self.tr("The SHP frames could not be exported.")),
                )
                return
            self.statusBar().showMessage(
                self.tr("Exported {0} SHP frame(s) to {1}.").format(
                    result.get("completed_count", 0),
                    result.get("output_directory", ""),
                ),
                10000,
            )
            return
        if task.kind in {"extract_archives", "extract_nested_containers"}:
            self._finish_extract_mix_archives_task(task, result, error)
            return
        if task.kind == "create_mix":
            self._finish_create_mix_from_files_task(task, result, error)
            return
        if task.kind == "create_nested_mix":
            self._finish_edit_entries_task(task, result, error)
            return
        if task.kind == "save":
            self._finish_save_mix_task(task, result, error)
            return
        if task.kind == "directory":
            self._finish_directory_operation(task, result, error)
            return
        if task.kind == "add":
            try:
                self._finish_add_files_task(task, result, error)
            finally:
                self._cleanup_progress_task(task)
            return
        if task.kind == "edit":
            self._finish_edit_entries_task(task, result, error)
            return

        self._finish_write_back_task(task, result, error)

    def _finish_directory_operation(
        self,
        task: _ExternalProgressTask,
        result: object,
        error: str,
    ) -> None:
        if error == "cancelled":
            self.statusBar().showMessage(self.tr("Filesystem operation cancelled."), 6000)
            return
        if error or not isinstance(result, dict):
            message = (
                str(result)
                if result
                else self.tr("The filesystem operation could not be completed.")
            )
            self.statusBar().showMessage(self.tr('Filesystem operation failed: {0}').format(message), 9000)
            return

        affected_item_paths = list(result.get("deleted_paths", ()))
        destination = result.get("destination")
        if destination:
            affected_item_paths.extend(
                str(Path(destination) / name) for name in result.get("replaced_names", ())
            )
        self._close_pages_for_filesystem_paths(tuple(Path(path) for path in affected_item_paths))

        affected_keys = set(task.directory_keys)
        for page in tuple(self._pages_by_path.values()):
            if (
                isinstance(page, DirectoryBrowserPage)
                and str(page.directory.resolve()).casefold() in affected_keys
            ):
                self._refresh_directory_page(page)

        delete_failures = tuple(result.get("delete_failures", ()))
        if delete_failures:
            self.statusBar().showMessage(
                self.tr("Some filesystem items could not be deleted: {0}").format(
                    "; ".join(delete_failures)
                ),
                10000,
            )
        else:
            transferred = tuple(result.get("transferred_names", ()))
            deleted = tuple(result.get("deleted_paths", ()))
            created = result.get("created_path")
            if result.get("cancelled"):
                message = (
                    self.tr("Deleted {0} item(s) before cancellation.").format(len(deleted))
                    if deleted
                    else self.tr("Deletion cancelled.")
                )
            elif transferred:
                message = self.tr("Copied {0} to {1}.").format(
                    ", ".join(transferred), result.get("destination", "")
                )
            elif deleted:
                message = self.tr("Deleted {0} filesystem item(s).").format(len(deleted))
            elif created:
                message = self.tr("Created {0}.").format(created)
            else:
                message = self.tr("Filesystem operation completed.")
            self.statusBar().showMessage(message, 8000)
        self._sync_workspace_actions()

    def _close_pages_for_filesystem_paths(self, paths: tuple[Path, ...]) -> None:
        roots = tuple(path.resolve(strict=False) for path in paths)
        if not roots:
            return
        for page in tuple(self._pages_by_path.values()):
            page_path = (
                page.directory
                if isinstance(page, DirectoryBrowserPage)
                else page.archive.path
            ).resolve(strict=False)
            if any(page_path == root or root in page_path.parents for root in roots):
                self._close_page(page)

    @staticmethod
    def _cleanup_progress_task(task: _ExternalProgressTask) -> None:
        if task.cleanup_root is not None:
            shutil.rmtree(task.cleanup_root, ignore_errors=True)
            task.cleanup_root = None

    # @arch mix-browser.finish-archive-edit handler | en: Applies committed MIX edits to open views and clipboard state | zh: 将已提交的 MIX 编辑结果应用到打开视图与剪贴板状态
    def _finish_edit_entries_task(
        self,
        task: _ExternalProgressTask,
        result: object,
        error: str,
    ) -> None:
        if error == "cancelled":
            self.statusBar().showMessage(self.tr("MIX edit cancelled."), 7000)
            return
        if error:
            detail = str(result) if result else {
                "access-denied": "Check write access to the MIX archive.",
                "unsupported-format": "This MIX format cannot be safely rewritten.",
                "format-limit": "The operation exceeds a MIX format limit.",
                "io-error": "Check available disk space and file access.",
            }.get(error, "The MIX entries could not be edited.")
            self.statusBar().showMessage(self.tr('Could not edit MIX entries. {0}').format(detail), 9000)
            return
        if not isinstance(result, _EditedEntriesResult):
            self.statusBar().showMessage(self.tr("The MIX edit did not return a usable result."), 7000)
            return

        for prefix in task.close_page_prefixes:
            for path_key in tuple(self._pages_by_path):
                if path_key.startswith(prefix):
                    page = self._pages_by_path.get(path_key)
                    if page is not None:
                        self._close_page(page)
            for tracked_path, tracked in tuple(self._tracked_external_files.items()):
                if tracked.page_key.startswith(prefix):
                    self._file_watcher.removePath(str(tracked.path))
                    self._tracked_external_files.pop(tracked_path, None)
                    self._pending_external_hashes.discard(tracked_path)
                    self._remove_modified_external_file(tracked_path)

        root_path = Path(result.destination)
        for target_key, archive in result.refreshed_archives.items():
            if target_key.startswith("page:"):
                target_page = self._pages_by_path.get(target_key[len("page:"):])
                if isinstance(target_page, MixArchivePage):
                    target_page.replace_archive(archive)
            elif target_key.startswith("file:"):
                tracked_path = target_key[len("file:"):]
                tracked = self._tracked_external_files.get(tracked_path)
                if tracked is not None:
                    tracked.archive = archive
                    tracked.entry = next(
                        (entry for entry in archive.entries if entry.file_id == tracked.entry.file_id),
                        tracked.entry,
                    )
        target_page = self._pages_by_path.get(task.page_key or "")
        for tracked_path, tracked in tuple(self._tracked_external_files.items()):
            if tracked.archive.path != root_path:
                continue
            if (
                tuple(parent.entry_id for parent in tracked.archive.parents) == task.target_parent_entry_ids
                and tracked.entry.file_id in task.affected_entry_ids
            ):
                self._file_watcher.removePath(str(tracked.path))
                self._tracked_external_files.pop(tracked_path, None)
                self._remove_modified_external_file(tracked_path)
            else:
                tracked.archive_signature = result.archive_signature

        if result.created_mix_action is not None:
            if result.refresh_error:
                message = self.tr(
                    "The nested MIX was created, but some open archive views could not be refreshed. Reopen the archive to see the changes."
                )
            else:
                target_name = result.added_names[0] if result.added_names else task.display_name
                if result.created_mix_action == "move":
                    message = self.tr(
                        "Created nested MIX {0} and moved {1} selected item(s) in {2}."
                    ).format(target_name, result.created_mix_item_count, target_page.location_text if isinstance(target_page, MixArchivePage) else result.destination)
                else:
                    message = self.tr(
                        "Created nested MIX {0} and copied {1} selected item(s) in {2}."
                    ).format(target_name, result.created_mix_item_count, target_page.location_text if isinstance(target_page, MixArchivePage) else result.destination)
            self.statusBar().showMessage(message, 9000)
            self._sync_workspace_actions()
            return

        if result.refresh_error:
            self.statusBar().showMessage(
                self.tr("MIX entries were updated, but some open views could not be refreshed. Reopen the archive to see the changes."),
                10000,
            )
        else:
            details = []
            if result.removed_names:
                details.append(self.tr("Deleted {0}").format(", ".join(result.removed_names)))
            if result.renamed_names:
                details.append(self.tr("Renamed to {0}").format(", ".join(result.renamed_names)))
            if result.copied_names:
                details.append(self.tr("Copied {0}").format(", ".join(result.copied_names)))
            destination = (
                target_page.location_text
                if isinstance(target_page, MixArchivePage)
                else result.destination
            )
            self.statusBar().showMessage(
                self.tr('{0} in {1}.').format(
                    ' | '.join(details) or self.tr("Updated MIX entries"),
                    destination,
                ),
                9000,
            )

        self._sync_workspace_actions()

    def _track_external_file(
        self,
        display_name: str,
        archive: MixArchiveIndex | None,
        entry: MixEntry | None,
        page_key: str | None,
        extracted: ExtractedEntry,
    ) -> None:
        if page_key is None or archive is None or entry is None:
            return
        path_key = str(extracted.path)
        self._tracked_external_files[path_key] = _TrackedExternalFile(
            archive,
            entry,
            page_key,
            display_name,
            extracted.path,
            extracted.content_hash,
            extracted.content_hash,
            extracted.archive_signature,
            extracted.file_signature,
        )
        self._file_watcher.addPath(str(extracted.path))
        self._file_watcher.addPath(str(extracted.path.parent))

    def _on_external_file_hash_completed(
        self,
        path_key: str,
        result: object,
        error: str,
    ) -> None:
        self._hashing_external_files.discard(path_key)
        record = self._tracked_external_files.get(path_key)
        if record is None:
            return
        if error or not isinstance(result, tuple) or len(result) != 2:
            if record.path.exists():
                self._pending_external_hashes.add(path_key)
                self._external_hash_timer.start()
            return
        digest, signature = result
        if not isinstance(digest, str) or not isinstance(signature, tuple):
            return
        record.file_signature = signature
        if digest == record.original_hash:
            record.current_hash = record.original_hash
            record.dismissed_hash = None
            self._remove_modified_external_file(path_key)
        else:
            record.current_hash = digest
            if record.dismissed_hash == digest:
                self._remove_modified_external_file(path_key)
            elif path_key not in self._modified_external_files:
                self._modified_external_files.append(path_key)
        if record.path.exists() and str(record.path) not in self._file_watcher.files():
            self._file_watcher.addPath(str(record.path))
        if path_key in self._pending_external_hashes and not self._external_hash_timer.isActive():
            self._external_hash_timer.start()
        self._sync_modified_file_banner()

    def _queue_external_file_hash(self, path: str) -> None:
        if path in self._tracked_external_files:
            self._pending_external_hashes.add(path)
            self._external_hash_timer.start()

    def _queue_external_directory_hash(self, directory: str) -> None:
        for path_key, record in self._tracked_external_files.items():
            if record.path.parent == Path(directory):
                self._pending_external_hashes.add(path_key)
        if self._pending_external_hashes:
            self._external_hash_timer.start()

    def _poll_external_file_signatures(self) -> None:
        for path_key, record in self._tracked_external_files.items():
            try:
                current = record.path.stat()
            except OSError:
                continue
            if (current.st_size, current.st_mtime_ns) != record.file_signature:
                self._pending_external_hashes.add(path_key)
        if self._pending_external_hashes:
            self._external_hash_timer.start()

    def _check_pending_external_hashes(self) -> None:
        for path_key in tuple(self._pending_external_hashes):
            if path_key in self._hashing_external_files:
                continue
            self._pending_external_hashes.discard(path_key)
            record = self._tracked_external_files.get(path_key)
            if record is None:
                continue
            try:
                record.path.stat()
            except OSError:
                continue
            self._hashing_external_files.add(path_key)
            future = self._task_executor.submit(hash_file, record.path)
            future.add_done_callback(
                lambda completed, pending_path=path_key: self._forward_external_file_hash(
                    pending_path,
                    completed,
                )
            )

    def _forward_external_file_hash(self, path_key: str, future: Future) -> None:
        try:
            result = future.result()
            error = ""
        except Exception:
            result = None
            error = "hash-failed"
        try:
            self._external_open_signals.file_hash_completed.emit(path_key, result, error)
        except RuntimeError:
            return

    def _remove_modified_external_file(self, path_key: str) -> None:
        if path_key in self._modified_external_files:
            self._modified_external_files.remove(path_key)

    def _sync_modified_file_banner(self) -> None:
        path_key = next(
            (path for path in self._modified_external_files if path in self._tracked_external_files),
            None,
        )
        if path_key is None:
            self._modified_file_banner.hide()
            return
        record = self._tracked_external_files[path_key]
        self._modified_file_label.setText(
            self.tr('Changed file: {0}. Write the new version back to the MIX archive?').format(record.display_name)
        )
        self._modified_file_banner.show()

    def _dismiss_modified_file(self) -> None:
        path_key = next(
            (path for path in self._modified_external_files if path in self._tracked_external_files),
            None,
        )
        if path_key is None:
            return
        record = self._tracked_external_files[path_key]
        record.dismissed_hash = record.current_hash
        self._remove_modified_external_file(path_key)
        self._sync_modified_file_banner()

    def _write_back_modified_file(self) -> None:
        path_key = next(
            (path for path in self._modified_external_files if path in self._tracked_external_files),
            None,
        )
        if path_key is None:
            return
        record = self._tracked_external_files[path_key]
        root_path = record.archive.path
        reload_targets: dict[str, tuple[int, ...]] = {}
        for page in self._pages_by_path.values():
            if isinstance(page, MixArchivePage) and page.archive.path == root_path:
                reload_targets[f"page:{page.path_key}"] = tuple(
                    parent.entry_id for parent in page.archive.parents
                )
        for tracked_path, tracked in self._tracked_external_files.items():
            if tracked.archive.path == root_path:
                reload_targets[f"file:{tracked_path}"] = tuple(
                    parent.entry_id for parent in tracked.archive.parents
                )
        task_id, task = self._start_progress_task(
            "writeback",
            record.display_name,
            self.tr('Rebuilding {0} with the modified file...').format(root_path.name),
            modified_path=path_key,
        )
        progress = lambda completed, total: self._external_open_signals.progress.emit(
            task_id,
            completed,
            total,
        )
        archive_ids = tuple(parent.entry_id for parent in record.archive.parents)
        task.future = self._task_executor.submit(
            _write_back_and_refresh_archives,
            self._archive_loader,
            root_path,
            archive_ids,
            record.entry.file_id,
            record.path,
            self._temporary_root,
            record.original_hash,
            record.current_hash,
            record.archive_signature,
            tuple(reload_targets.items()),
            progress,
            task.cancellation.is_cancelled,
        )
        task.future.add_done_callback(
            lambda completed, pending_id=task_id: self._forward_progress_task(pending_id, completed)
        )

    def _finish_write_back_task(self, task: _ExternalProgressTask, result: object, error: str) -> None:
        path_key = task.modified_path
        record = self._tracked_external_files.get(path_key or "")
        if record is None:
            return
        if error == "cancelled":
            self.statusBar().showMessage(self.tr("MIX update cancelled."), 5000)
            self._sync_modified_file_banner()
            return
        if error == "no-changes":
            record.current_hash = record.original_hash
            record.dismissed_hash = None
            try:
                file_stat = record.path.stat()
                record.file_signature = (file_stat.st_size, file_stat.st_mtime_ns)
            except OSError:
                pass
            self._remove_modified_external_file(path_key)
            self.statusBar().showMessage(self.tr("The file matches the version already stored in the MIX archive."), 6000)
            self._sync_modified_file_banner()
            return
        if error == "source-changed":
            self.statusBar().showMessage(self.tr("The edited file or MIX archive changed. Check the file again before retrying."), 8000)
            self._queue_external_file_hash(path_key)
            self._sync_modified_file_banner()
            return
        if error or not isinstance(result, _WriteBackResult):
            reason = {
                "access-denied": "Check that the MIX archive is writable and not locked.",
                "unsupported-format": "This MIX format cannot be safely rewritten.",
                "format-limit": "The updated file exceeds a MIX format size limit.",
                "io-error": "Check available disk space and file access.",
            }.get(error, "The MIX archive could not be rewritten.")
            self.statusBar().showMessage(
                self.tr('Could not update {0}. {1}').format(record.display_name, reason),
                8000,
            )
            self._sync_modified_file_banner()
            return

        root_path = record.archive.path
        for target_key, archive in result.refreshed_archives.items():
            if target_key.startswith("page:"):
                page = self._pages_by_path.get(target_key[len("page:"):])
                if page is not None:
                    page.replace_archive(archive)
            elif target_key.startswith("file:"):
                tracked_path = target_key[len("file:"):]
                tracked = self._tracked_external_files.get(tracked_path)
                if tracked is not None:
                    tracked.archive = archive
                    tracked.entry = next(
                        item for item in archive.entries if item.file_id == tracked.entry.file_id
                    )
        for tracked in self._tracked_external_files.values():
            if tracked.archive.path == root_path:
                tracked.archive_signature = result.archive_signature
        record.original_hash = record.current_hash
        record.dismissed_hash = None
        self._remove_modified_external_file(path_key)
        if result.refresh_error:
            self.statusBar().showMessage(
                self.tr("The MIX was updated, but open views could not be refreshed. Reopen the archive to see the new contents."),
                10000,
            )
        else:
            self.statusBar().showMessage(
                self.tr('Updated {0} in {1}.').format(record.display_name, root_path.name),
                6000,
            )
        self._sync_modified_file_banner()

    def _close_tab(self, index: int) -> None:
        page = self.tabs.widget(index)
        if not isinstance(page, (MixArchivePage, DirectoryBrowserPage)):
            return
        unsaved_root_key = self._unsaved_root_key_for_page(page)
        if unsaved_root_key is not None:
            related_pages = [
                candidate
                for candidate in self._pages_by_path.values()
                if isinstance(candidate, MixArchivePage)
                and (
                    candidate.path_key == unsaved_root_key
                    or any(key == unsaved_root_key for key, _title in candidate.ancestors)
                )
            ]
            pending_nested_paths = any(
                key.startswith(f"{unsaved_root_key}!")
                for key in self._pending_paths
            )
            if page.path_key == unsaved_root_key and (
                len(related_pages) > 1 or pending_nested_paths
            ):
                QMessageBox.information(
                    self,
                    self.tr("Unsaved MIX archive"),
                    self.tr("Close nested MIX tabs before closing this unsaved archive."),
                )
                return
            if len(related_pages) == 1:
                choice = QMessageBox.question(
                    self,
                    self.tr("Discard unsaved MIX archive?"),
                    self.tr("This MIX archive has not been saved. Close and discard it?"),
                    QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel,
                )
                if choice != QMessageBox.StandardButton.Discard:
                    return
                self._unsaved_mix_roots.discard(unsaved_root_key)
                if isinstance(page, MixArchivePage):
                    try:
                        page.archive.path.unlink(missing_ok=True)
                    except OSError:
                        pass
        pending_drag = self._pending_drag_exports.get(page.path_key)
        if pending_drag is not None:
            pending_drag.cancellation.set()
            page.entry_table.cancel_pending_drag()
        page.preview.set_active(False)
        self._cancel_entry_preview(page.path_key)
        if isinstance(page, DirectoryBrowserPage):
            future = self._directory_futures.pop(page.path_key, None)
            self._pending_search_selections.pop(page.path_key, None)
            self._pending_search_opens.pop(page.path_key, None)
            if future is not None:
                future.cancel()
        self._pages_by_path.pop(page.path_key, None)
        self.tabs.removeTab(index)
        page.preview.shutdown()
        page.deleteLater()
        self._sync_breadcrumb_navigation()
        self._sync_empty_state()
        self._update_window_title()
        self._sync_workspace_actions()

    def _style_tab_close_button(self, index: int) -> None:
        close_slot = QWidget(self.tabs)
        close_slot.setObjectName("browserTabCloseSlot")
        close_slot.setFixedSize(21, 20)
        close_layout = QHBoxLayout(close_slot)
        close_layout.setContentsMargins(0, 1, 3, 1)
        close_layout.setSpacing(0)

        button = QToolButton(close_slot)
        button.setObjectName("browserTabCloseButton")
        button.setAutoRaise(True)
        button.setProperty("flatButton", True)
        button.setToolTip(self.tr("Close Tab"))
        button.setAccessibleName(self.tr("Close Tab"))
        close_icon = QIcon()
        close_icon.addFile(
            str(_TAB_CLOSE_ICON_DIR / "close.svg"),
            QSize(12, 12),
            QIcon.Mode.Normal,
        )
        close_icon.addFile(
            str(_TAB_CLOSE_ICON_DIR / "close-hover.svg"),
            QSize(12, 12),
            QIcon.Mode.Active,
        )
        button.setIcon(close_icon)
        button.setIconSize(QSize(12, 12))
        button.setFixedSize(18, 18)
        button.clicked.connect(
            lambda _checked=False, slot=close_slot: self._close_tab_for_button(
                slot
            )
        )
        close_layout.addWidget(button)
        self.tabs.tabBar().setTabButton(
            index,
            QTabBar.ButtonPosition.RightSide,
            close_slot,
        )

    def _close_tab_for_button(self, close_slot: QWidget) -> None:
        tab_bar = self.tabs.tabBar()
        for index in range(self.tabs.count()):
            if (
                tab_bar.tabButton(index, QTabBar.ButtonPosition.RightSide)
                is close_slot
            ):
                self._close_tab(index)
                return

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._unsaved_mix_roots:
            message = QMessageBox(self)
            message.setWindowTitle(self.tr("Discard unsaved MIX archives?"))
            message.setText(self.tr("One or more new MIX archives have not been saved."))
            discard_button = message.addButton(
                self.tr("Discard and Close"),
                QMessageBox.ButtonRole.DestructiveRole,
            )
            cancel_button = message.addButton(
                QMessageBox.StandardButton.Cancel,
            )
            message.setDefaultButton(cancel_button)
            message.exec()
            if message.clickedButton() is not discard_button:
                event.ignore()
                return
            self._unsaved_mix_roots.clear()
        for path_key, pending_drag in self._pending_drag_exports.items():
            pending_drag.cancellation.set()
            page = self._pages_by_path.get(path_key)
            if isinstance(page, (MixArchivePage, DirectoryBrowserPage)):
                page.entry_table.cancel_pending_drag()
        for cancellation_event in self._preview_cancellations.values():
            cancellation_event.set()
        self._preview_start_timer.stop()
        self._pending_preview_path_key = None
        self._pending_preview_request_id = None
        self._pending_preview_start = None
        for _, future in self._preview_futures.values():
            future.cancel()
        self._preview_requests.clear()
        self._preview_futures.clear()
        self._preview_cancellations.clear()
        self._preview_palette_base_results.clear()
        for page in self._pages_by_path.values():
            page.preview.shutdown()
        self._remove_external_file_watches()
        super().closeEvent(event)

    def _close_page(self, page: QWidget) -> None:
        index = self.tabs.indexOf(page)
        if index >= 0:
            self._close_tab(index)

    def _show_tab_context_menu(self, position: QPoint) -> None:
        tab_bar = self.tabs.tabBar()
        index = tab_bar.tabAt(position)
        if index < 0:
            return
        target = self.tabs.widget(index)
        if not isinstance(target, (MixArchivePage, DirectoryBrowserPage)):
            return

        menu = RoundedMenu(parent=self)
        location = (
            target.directory
            if isinstance(target, DirectoryBrowserPage)
            else target.archive.path
        )
        location = Path(os.path.abspath(location))
        if location.parent == location:
            directory = location
            selected_paths: tuple[Path, ...] = ()
        else:
            directory = location.parent
            selected_paths = (location,)
        directory_available = directory is not None and directory.is_dir()
        explorer_action = menu.addAction(self.tr("Open in File Explorer"))
        explorer_action.setEnabled(directory_available)
        if not explorer_action.isEnabled():
            explorer_action.setToolTip(
                self.tr("Only filesystem items have a containing folder in File Explorer.")
            )
        menu.addSeparator()
        close_tab_action = menu.addAction(self.tr("Close Tab"))
        menu.addSeparator()
        close_others_action = menu.addAction(self.tr("Close Other Tabs"))
        close_others_action.setEnabled(self.tabs.count() > 1)
        close_left_action = menu.addAction(self.tr("Close Tabs to the Left"))
        close_left_action.setEnabled(index > 0)
        close_right_action = menu.addAction(self.tr("Close Tabs to the Right"))
        close_right_action.setEnabled(index < self.tabs.count() - 1)
        menu.addSeparator()
        close_all_action = menu.addAction(self.tr("Close All Tabs"))

        selected_action = menu.exec(tab_bar.mapToGlobal(position))
        if selected_action is explorer_action:
            if directory is not None:
                self._open_directory_in_file_explorer(directory, selected_paths)
        elif selected_action is close_tab_action:
            self._close_page(target)
        elif selected_action is close_others_action:
            for candidate in reversed(
                [self.tabs.widget(tab_index) for tab_index in range(self.tabs.count())]
            ):
                if candidate is not target:
                    self._close_page(candidate)
        elif selected_action is close_left_action:
            target_index = self.tabs.indexOf(target)
            for candidate in reversed(
                [self.tabs.widget(tab_index) for tab_index in range(target_index)]
            ):
                self._close_page(candidate)
        elif selected_action is close_right_action:
            target_index = self.tabs.indexOf(target)
            for candidate in reversed(
                [
                    self.tabs.widget(tab_index)
                    for tab_index in range(target_index + 1, self.tabs.count())
                ]
            ):
                self._close_page(candidate)
        elif selected_action is close_all_action:
            for candidate in reversed(
                [self.tabs.widget(tab_index) for tab_index in range(self.tabs.count())]
            ):
                self._close_page(candidate)

    def _activate_page(self, path_key: str) -> None:
        page = self._pages_by_path.get(path_key)
        if page is not None:
            self.tabs.setCurrentWidget(page)

    def _update_page_navigation_context(
        self,
        page: MixArchivePage | DirectoryBrowserPage,
        ancestors: tuple[tuple[str, str], ...],
        location_text: str | None = None,
    ) -> None:
        if isinstance(page, MixArchivePage):
            page.set_navigation_context(ancestors, location_text)
            tab_index = self.tabs.indexOf(page)
            if tab_index >= 0:
                self.tabs.setTabToolTip(tab_index, page.location_text)
        else:
            page.set_navigation_context(ancestors)
        self._sync_breadcrumb_navigation()

    def _sync_breadcrumb_navigation(self) -> None:
        available_keys = set(self._pages_by_path)
        for page in self._pages_by_path.values():
            page.set_available_ancestor_keys(available_keys)

    def _sync_empty_state(self) -> None:
        has_pages = self.tabs.count() > 0
        self.empty_state.setVisible(not has_pages)
        self.tabs.setVisible(has_pages)

    def _on_current_tab_changed(self, index: int) -> None:
        self._preview_hover_status_by_page.clear()
        current_page = self.tabs.widget(index)
        for path_key, page in self._pages_by_path.items():
            if page is current_page:
                continue
            page.preview.set_active(False)
            if self._cancel_entry_preview(path_key):
                page.clear_preview()

        if isinstance(current_page, (MixArchivePage, DirectoryBrowserPage)):
            entry = current_page.current_entry()
            if entry is None:
                if current_page.preview_entry is not None:
                    current_page.clear_preview()
            elif current_page.preview_entry != entry:
                self._request_entry_preview(current_page.path_key, entry)
            current_page.preview.set_active(True)
        self._update_window_title(index)
        self._sync_workspace_actions()

    def _sync_active_status(self) -> None:
        page = self.tabs.currentWidget()
        encoding_visible = False
        if isinstance(page, (MixArchivePage, DirectoryBrowserPage)):
            status_regions = page.status_regions
            count = page.entry_table.visible_row_count
            status_regions.item_count_label.setText(
                self.tr('{0:,} items').format(count)
            )
            preview_status = self._preview_hover_status_by_page.get(
                page,
                page.preview_status_text,
            )
            status_regions.preview_status_label.setText(preview_status)
            status_regions.preview_status_label.setToolTip(
                preview_status
            )
            encoding_combo = status_regions.encoding_combo
            encoding_index = encoding_combo.findData(page.preview_encoding)
            encoding_visible = page.preview_encoding_enabled
            encoding_combo.setEnabled(encoding_visible)
            encoding_combo.setToolTip(
                self.tr("ANSI uses the system code page. Change the encoding if the text is not readable.")
            )
            status_regions.encoding_label.setVisible(encoding_visible)
            encoding_combo.setVisible(encoding_visible)
            if encoding_index < 0:
                encoding_index = 0
            was_blocked = encoding_combo.blockSignals(True)
            encoding_combo.setCurrentIndex(encoding_index)
            encoding_combo.blockSignals(was_blocked)
            status_regions.set_visible(not self._status_message_active)
        else:
            self.statusBar().setVisible(self._status_message_active)

    def _on_preview_hover_status_changed(
        self,
        page: QWidget,
        message: str,
    ) -> None:
        if message:
            self._preview_hover_status_by_page[page] = message
        else:
            self._preview_hover_status_by_page.pop(page, None)
        if self.tabs.currentWidget() is page:
            self._sync_active_status()

    def _update_window_title(self, _index: int = -1) -> None:
        page = self.tabs.currentWidget()
        self._search_action.setEnabled(isinstance(page, (MixArchivePage, DirectoryBrowserPage)))
        self.setWindowTitle(APPLICATION_DISPLAY_NAME)
        self._refresh_window_title_label()
        self._sync_active_status()

    def _refresh_window_title_label(self) -> None:
        label = self._window_title_label
        title = self.windowTitle()
        label.setText(
            label.fontMetrics().elidedText(
                title,
                Qt.TextElideMode.ElideRight,
                max(1, label.width()),
            )
        )
        label.setToolTip(title)
        label.setAccessibleName(title)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._refresh_window_icon()
        if (
            not self._window_icon_screen_signal_connected
            and self.windowHandle() is not None
        ):
            self.windowHandle().screenChanged.connect(
                self._refresh_window_icon
            )
            self._window_icon_screen_signal_connected = True
        self._apply_dwm_corner_preference()
        self._update_window_control_state()

    def _refresh_window_icon(self, *_args: object) -> None:
        label = getattr(self, "_window_icon_label", None)
        if label is None:
            return
        label.setPixmap(
            self.windowIcon().pixmap(
                QSize(16, 16),
                self.devicePixelRatioF(),
            )
        )

    def _apply_dwm_corner_preference(self) -> None:
        if not self.isVisible():
            return

        self.setProperty("windowOverlayCornerRadius", 0)
        # DWM owns the outer corners; unsupported systems keep a square edge.
        if (
            sys.platform == "win32"
            and sys.getwindowsversion().build >= 22000
        ):
            corner_preference = wintypes.DWORD(_DWM_CORNER_ROUND)
            try:
                dwmapi = ctypes.WinDLL("dwmapi")
                set_attribute = dwmapi.DwmSetWindowAttribute
                set_attribute.argtypes = [
                    wintypes.HWND,
                    wintypes.DWORD,
                    ctypes.c_void_p,
                    wintypes.DWORD,
                ]
                set_attribute.restype = ctypes.c_long
                result = set_attribute(
                    wintypes.HWND(int(self.winId())),
                    wintypes.DWORD(_DWM_WINDOW_CORNER_PREFERENCE),
                    ctypes.byref(corner_preference),
                    wintypes.DWORD(ctypes.sizeof(corner_preference)),
                )
            except (AttributeError, OSError):
                return
            if result == 0:
                self.setProperty(
                    "windowOverlayCornerRadius",
                    _WINDOW_OVERLAY_CORNER_RADIUS,
                )

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._update_window_control_state()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "_window_title_label"):
            self._refresh_window_title_label()

    def _register_drop_targets(self, parent: QWidget) -> None:
        targets = [parent, *parent.findChildren(QWidget)]
        for target in targets:
            target.setAcceptDrops(True)
            target.installEventFilter(self)

    @staticmethod
    def _openable_paths_from_event(event) -> list[Path]:
        mime_data = event.mimeData()
        if not mime_data.hasUrls():
            return []
        paths = []
        for url in mime_data.urls():
            if not url.isLocalFile():
                continue
            path = Path(url.toLocalFile())
            if path.is_dir() or path.is_file():
                paths.append(path)
        return paths

    def eventFilter(self, watched, event) -> bool:
        event_type = event.type()
        if event_type in (QEvent.Type.DragEnter, QEvent.Type.DragMove):
            if watched is self.tabs.tabBar():
                index = self.tabs.tabBar().tabAt(event.position().toPoint())
                if index >= 0 and index != self.tabs.currentIndex():
                    self.tabs.setCurrentIndex(index)
            if self._openable_paths_from_event(event):
                event.setDropAction(Qt.DropAction.CopyAction)
                event.accept()
                return True
        elif event_type == QEvent.Type.Drop:
            if watched is self.tabs.tabBar():
                index = self.tabs.tabBar().tabAt(event.position().toPoint())
                if index >= 0 and index != self.tabs.currentIndex():
                    self.tabs.setCurrentIndex(index)
            paths = self._openable_paths_from_event(event)
            if paths:
                if self._show_drop_action_dialog(tuple(paths)):
                    event.setDropAction(Qt.DropAction.CopyAction)
                    event.accept()
                else:
                    event.ignore()
                return True
        return super().eventFilter(watched, event)
