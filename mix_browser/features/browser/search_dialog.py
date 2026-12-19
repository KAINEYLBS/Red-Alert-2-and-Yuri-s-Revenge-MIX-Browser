from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from PySide6.QtCore import (
    QAbstractTableModel,
    QEvent,
    QEventLoop,
    QItemSelectionModel,
    QMimeData,
    QModelIndex,
    QPoint,
    QRegularExpression,
    QT_TRANSLATE_NOOP,
    Qt,
    Signal,
    QUrl,
)
from PySide6.QtGui import QAction, QDrag
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from mix_browser.features.browser.file_type_support import (
    ALL_BROWSER_TYPE_FILTERS,
    CONFIGURABLE_BROWSER_TYPE_FILTERS,
    DEFAULT_VISIBLE_BROWSER_TYPE_FILTERS,
    NON_ADJUSTABLE_BROWSER_TYPE_FILTERS,
    OTHER_FILE_TYPE_FILTER,
    browser_file_type_label,
    browser_type_filter_is_visible,
    browser_type_filter_key,
)
from mix_browser.features.browser.system_icons import browser_entry_icon
from mix_browser.features.browser.type_filter_controls import (
    BrowserTypeFilterControls,
    VisibleFiltersDialog,
)
from mix_browser.shared.button_style import (
    ApplicationDialogButtonBox as QDialogButtonBox,
    ApplicationPushButton as QPushButton,
)
from mix_browser.features.browser.recursive_search import SearchHit, SearchOutcome
from mix_browser.shared.interaction_help import InteractionHelpCatalog
from mix_browser.shared.popup_controls import RoundedComboBox, RoundedMenu
from mix_browser.shared.table_row_delegate import ApplicationTableRowDelegate
from mix_browser.shared.window_chrome import ApplicationDialog as QDialog
from mix_browser.shared.table_sorting import (
    ApplicationSortableTableView,
    reorder_model_rows_preserving_indexes,
    stable_multi_sort,
)
from mix_browser.shared.scrollbar import install_shape_aware_scrollbars


# @arch mix-browser.search-results-model model | en: Filters recursive search hits by selected types and palette state | zh: 按已选文件类型与色盘状态筛选递归搜索结果
class SearchResultsTableModel(QAbstractTableModel):
    HEADERS = (
        QT_TRANSLATE_NOOP("SearchResultsTableModel", "Relative path"),
        QT_TRANSLATE_NOOP("SearchResultsTableModel", "Filename"),
        QT_TRANSLATE_NOOP("SearchResultsTableModel", "Type"),
    )

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._all_hits: tuple[SearchHit, ...] = ()
        self._filtered_hits: tuple[SearchHit, ...] = ()
        self._hits: tuple[SearchHit, ...] = ()
        self._type_filters = frozenset(ALL_BROWSER_TYPE_FILTERS)
        self._visible_type_filters = frozenset(ALL_BROWSER_TYPE_FILTERS)
        self._fallback_palette_filter = False
        self._search_query = ""
        self._prioritize_exact_filename = False
        self._streaming = False
        self._sort_keys: tuple[tuple[int, Qt.SortOrder], ...] = (
            (0, Qt.SortOrder.AscendingOrder),
        )

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._hits)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.HEADERS)

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return (
            Qt.ItemFlag.ItemIsEnabled
            | Qt.ItemFlag.ItemIsSelectable
            | Qt.ItemFlag.ItemIsDragEnabled
        )

    def hit_at(self, row: int) -> SearchHit | None:
        return self._hits[row] if 0 <= row < len(self._hits) else None

    def row_object_at(self, row: int) -> SearchHit | None:
        return self.hit_at(row)

    @property
    def total_count(self) -> int:
        return len(self._all_hits)

    @property
    def type_filters(self) -> frozenset[str]:
        return self._type_filters

    @property
    def has_type_filter(self) -> bool:
        return (
            OTHER_FILE_TYPE_FILTER not in self._type_filters
            or any(
                type_filter not in self._type_filters
                for type_filter in (
                    self._visible_type_filters - NON_ADJUSTABLE_BROWSER_TYPE_FILTERS
                )
            )
        )

    @property
    def fallback_palette_filter(self) -> bool:
        return self._fallback_palette_filter

    def set_hits(self, hits: tuple[SearchHit, ...]) -> None:
        self.beginResetModel()
        self._all_hits = hits
        self._apply_filters()
        self.endResetModel()

    def set_streaming(self, streaming: bool) -> None:
        self._streaming = bool(streaming)

    def sort_current_rows(self) -> None:
        sorted_hits = self._sorted_hits(self._filtered_hits)
        if sorted_hits == list(self._hits):
            self._filtered_hits = tuple(sorted_hits)
            return
        reorder_model_rows_preserving_indexes(
            self,
            self._hits,
            sorted_hits,
            lambda rows: self._replace_sorted_rows(rows),
        )

    def set_search_query(self, query: str, *, regular_expression: bool) -> None:
        self._search_query = query.casefold()
        self._prioritize_exact_filename = bool(query) and not regular_expression

    def append_hits(self, hits: tuple[SearchHit, ...]) -> None:
        if not hits:
            return
        visible_hits = tuple(hit for hit in hits if self._hit_is_visible(hit))
        if not visible_hits:
            self._all_hits = (*self._all_hits, *hits)
            return
        first_row = len(self._hits)
        last_row = first_row + len(visible_hits) - 1
        self.beginInsertRows(QModelIndex(), first_row, last_row)
        self._all_hits = (*self._all_hits, *hits)
        self._filtered_hits = (*self._filtered_hits, *visible_hits)
        self._hits = (*self._hits, *visible_hits)
        self.endInsertRows()
        if self._streaming:
            return
        sorted_hits = self._sorted_hits(self._hits)
        if sorted_hits != list(self._hits):
            reorder_model_rows_preserving_indexes(
                self,
                self._hits,
                sorted_hits,
                lambda rows: self._replace_sorted_rows(rows),
            )

    def set_type_filters(self, type_filters: Iterable[str]) -> None:
        selected = (
            frozenset(type_filters) & frozenset(ALL_BROWSER_TYPE_FILTERS)
        ) | NON_ADJUSTABLE_BROWSER_TYPE_FILTERS
        self.set_filter_state(selected, self._visible_type_filters)

    def set_visible_type_filters(self, visible_type_filters: Iterable[str]) -> None:
        visible = (
            frozenset(visible_type_filters)
            & frozenset(CONFIGURABLE_BROWSER_TYPE_FILTERS)
        ) | {OTHER_FILE_TYPE_FILTER}
        self.set_filter_state(self._type_filters, visible)

    def set_filter_state(
        self,
        type_filters: Iterable[str],
        visible_type_filters: Iterable[str],
    ) -> None:
        selected = (
            frozenset(type_filters) & frozenset(ALL_BROWSER_TYPE_FILTERS)
        ) | NON_ADJUSTABLE_BROWSER_TYPE_FILTERS
        visible = (
            frozenset(visible_type_filters)
            & frozenset(CONFIGURABLE_BROWSER_TYPE_FILTERS)
        ) | {OTHER_FILE_TYPE_FILTER}
        if selected == self._type_filters and visible == self._visible_type_filters:
            return
        self.beginResetModel()
        self._type_filters = selected
        self._visible_type_filters = visible
        self._apply_filters()
        self.endResetModel()

    def set_fallback_palette_filter(self, enabled: bool) -> None:
        if enabled == self._fallback_palette_filter:
            return
        self.beginResetModel()
        self._fallback_palette_filter = enabled
        self._apply_filters()
        self.endResetModel()

    def _apply_filters(self) -> None:
        self._filtered_hits = tuple(
            hit for hit in self._all_hits if self._hit_is_visible(hit)
        )
        self._apply_sorted_hits()

    def _apply_sorted_hits(self) -> None:
        if self._streaming:
            self._hits = self._filtered_hits
            return
        self._hits = tuple(self._sorted_hits(self._filtered_hits))

    def _replace_sorted_rows(self, rows: list[SearchHit]) -> None:
        self._filtered_hits = tuple(rows)
        self._hits = tuple(rows)

    def _sorted_hits(self, hits: Iterable[SearchHit]) -> list[SearchHit]:
        sort_keys = self._sort_keys
        if self._prioritize_exact_filename:
            sort_keys = ((-1, Qt.SortOrder.AscendingOrder), *sort_keys)
        return stable_multi_sort(hits, sort_keys, self._sort_key)

    def _hit_is_visible(self, hit: SearchHit) -> bool:
        if (
            self._fallback_palette_filter
            and hit.uses_fallback_palette is not True
        ):
            return False
        type_filter = browser_type_filter_key(
            hit.type_label,
            hit.relative_path,
        )
        return browser_type_filter_is_visible(
            type_filter,
            self._visible_type_filters,
            self._type_filters,
        )

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        if not 0 <= column < len(self.HEADERS):
            return
        self.sort_by_columns(((column, order),))

    def sort_by_columns(
        self,
        sort_keys: tuple[tuple[int, Qt.SortOrder], ...],
    ) -> None:
        self._prioritize_exact_filename = False
        self._sort_keys = sort_keys or (
            (0, Qt.SortOrder.AscendingOrder),
        )
        if self._streaming:
            return
        hits = self._sorted_hits(self._filtered_hits)
        if hits == list(self._hits):
            self._filtered_hits = tuple(hits)
            return
        reorder_model_rows_preserving_indexes(
            self,
            self._hits,
            hits,
            lambda rows: self._replace_sorted_rows(rows),
        )

    def _sort_key(self, column: int, hit: SearchHit) -> object:
        if column == -1:
            filename = hit.relative_path.rsplit("/", 1)[-1].casefold()
            query = self._search_query
            exact_filename = filename == query
            if not exact_filename and "." not in query:
                exact_filename = filename.rpartition(".")[0] == query
            return 0 if exact_filename else 1
        return (
            (hit.relative_path.casefold(), hit.relative_path)
            if column == 0
            else (
                hit.relative_path.rsplit("/", 1)[-1].casefold(),
                hit.relative_path.rsplit("/", 1)[-1],
            )
            if column == 1
            else browser_file_type_label(hit.type_label, hit.relative_path).casefold()
        )

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._hits):
            return None
        hit = self._hits[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            if index.column() == 0:
                return hit.relative_path
            if index.column() == 1:
                return hit.relative_path.rsplit("/", 1)[-1]
            return browser_file_type_label(hit.type_label, hit.relative_path)
        if role == Qt.ItemDataRole.ToolTipRole:
            return hit.relative_path
        if role == Qt.ItemDataRole.DecorationRole and index.column() == 1:
            return browser_entry_icon(
                is_directory=False,
                name=hit.relative_path.rsplit("/", 1)[-1],
                file_type=hit.type_label,
            )
        return None

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ):
        if (
            role == Qt.ItemDataRole.DisplayRole
            and orientation == Qt.Orientation.Horizontal
            and 0 <= section < len(self.HEADERS)
        ):
            return self.tr(self.HEADERS[section])
        return None


# @arch mix-browser.search-results-table-view component | en: Starts copy-only drags from selected search results | zh: 从选中的搜索结果启动仅复制拖拽
class _SearchResultsTableView(ApplicationSortableTableView):
    drag_requested = Signal()

    def __init__(
        self,
        parent=None,
        *,
        interaction_help: InteractionHelpCatalog | None = None,
    ) -> None:
        super().__init__(parent, interaction_help=interaction_help)
        self._drag_start_active = False

    def startDrag(self, _supported_actions) -> None:
        if self._drag_start_active:
            return
        self._drag_start_active = True
        try:
            selection = self.selectionModel()
            if selection is not None and selection.selectedRows():
                self.drag_requested.emit()
        finally:
            self._drag_start_active = False


# @arch mix-browser.search-results-dialog component | en: Collects recursive search criteria and presents matching paths | zh: 收集递归搜索条件并显示匹配路径
class SearchResultsDialog(QDialog):
    search_requested = Signal(str, bool, bool, bool)
    result_selected = Signal(object)
    result_open_requested = Signal(object)
    visible_type_filters_changed = Signal(object)
    exact_name_stop_changed = Signal(bool)
    copy_context_changed = Signal(object)
    result_drag_requested = Signal(object)
    drag_cancelled = Signal()

    def __init__(
        self,
        root_label: str,
        parent=None,
        *,
        developer_tools_enabled: bool = False,
        copy_action: QAction,
        interaction_help: InteractionHelpCatalog | None = None,
        visible_type_filters: Iterable[str] | None = None,
        stop_on_exact_name_match: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Search from Root"))
        self.resize(900, 600)
        self.setMinimumSize(600, 360)
        self.selected_hit: SearchHit | None = None
        self.developer_tools_enabled = developer_tools_enabled
        self.copy_action = copy_action
        self._interaction_help = interaction_help

        self.root_label = QLabel(self.tr("Root: {0}").format(root_label), self)
        self.root_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.root_label.setWordWrap(True)
        self.query_field = QLineEdit(self)
        self.query_field.setClearButtonEnabled(True)
        placeholder = (
            self.tr("Search names and paths (optional for fallback palette filter)")
            if developer_tools_enabled
            else self.tr("Search names and relative paths")
        )
        self.query_field.setPlaceholderText(placeholder)
        self.regex_toggle = QCheckBox(self.tr("Regular expression"), self)
        self.exact_name_stop_checkbox = QCheckBox(
            self.tr("Stop after an exact filename match"),
            self,
        )
        self.exact_name_stop_checkbox.setChecked(stop_on_exact_name_match)
        self.exact_name_stop_checkbox.setToolTip(
            self.tr(
                "Stop only when the search matches the entire result filename, including its extension."
            )
        )
        self.search_button = QPushButton(self.tr("Search"), self)
        self.search_button.setDefault(True)
        search_row = QHBoxLayout()
        search_row.addWidget(self.query_field, 1)
        search_row.addWidget(self.regex_toggle)
        search_row.addWidget(self.search_button)

        self.status_label = QLabel(self.tr("Enter a search term."), self)
        self.status_label.setWordWrap(True)
        self._status_summary = (
            self.tr("Enter a search term or select the fallback palette filter.")
            if developer_tools_enabled
            else self.tr("Enter a search term.")
        )
        self._visible_type_filters = (
            set(DEFAULT_VISIBLE_BROWSER_TYPE_FILTERS)
            if visible_type_filters is None
            else set(visible_type_filters)
            & set(CONFIGURABLE_BROWSER_TYPE_FILTERS)
        )
        self._visible_type_filters.add(OTHER_FILE_TYPE_FILTER)
        self.model = SearchResultsTableModel(self)
        self.model.set_visible_type_filters(self._visible_type_filters)
        self.model.modelAboutToBeReset.connect(self._clear_selected_hit)
        self.type_filter_controls = BrowserTypeFilterControls(
            self,
            visible_filter_types=self._visible_type_filters,
            locked_filter_types=NON_ADJUSTABLE_BROWSER_TYPE_FILTERS,
        )
        self.type_filter_controls.filters_changed.connect(
            self._on_type_filters_changed
        )
        self.type_filter_controls.visible_filters_requested.connect(
            self._open_visible_filters_dialog
        )
        self.palette_filter_label = QLabel(self.tr("Palette:"), self)
        self.palette_filter_combo = RoundedComboBox(self)
        self.palette_filter_combo.addItem(self.tr("All palettes"), False)
        self.palette_filter_combo.addItem(
            self.tr("Fallback grayscale only"),
            True,
        )
        self.palette_filter_label.setVisible(developer_tools_enabled)
        self.palette_filter_combo.setVisible(developer_tools_enabled)
        self.palette_filter_combo.currentIndexChanged.connect(
            self._on_palette_filter_changed
        )
        self.palette_filter_controls = QWidget(self)
        palette_filter_layout = QHBoxLayout(self.palette_filter_controls)
        palette_filter_layout.setContentsMargins(0, 0, 0, 0)
        palette_filter_layout.setSpacing(6)
        palette_filter_layout.addWidget(self.palette_filter_label)
        palette_filter_layout.addWidget(self.palette_filter_combo)
        self.type_filter_controls.filter_actions_layout.insertWidget(
            0,
            self.palette_filter_controls,
        )
        self.table = _SearchResultsTableView(
            self,
            interaction_help=interaction_help,
        )
        self.table.setModel(self.model)
        install_shape_aware_scrollbars(self.table)
        self.table.addAction(copy_action)
        self.table.setDragEnabled(True)
        self.table.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.table.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.table.drag_requested.connect(self._on_drag_requested)
        self._drag_pending = False
        self._drag_wait_loop: QEventLoop | None = None
        self.table.viewport().installEventFilter(self)
        self.table.installEventFilter(self)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self._row_delegate = ApplicationTableRowDelegate(self.table)
        self.table.setItemDelegate(self._row_delegate)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.horizontalHeader().setSectionResizeMode(
            0,
            QHeaderView.ResizeMode.Interactive,
        )
        self.table.horizontalHeader().setSectionResizeMode(
            1,
            QHeaderView.ResizeMode.Stretch,
        )
        self.table.horizontalHeader().setSectionResizeMode(
            2,
            QHeaderView.ResizeMode.ResizeToContents,
        )
        self.table.horizontalHeader().resizeSection(0, 620)
        self.table.selectionModel().currentChanged.connect(
            self._on_current_result_changed
        )
        self.table.activated.connect(self._open_result)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.root_label)
        layout.addLayout(search_row)
        layout.addWidget(self.exact_name_stop_checkbox)
        layout.addWidget(self.status_label)
        layout.addWidget(self.type_filter_controls)
        layout.addWidget(self.table, 1)
        layout.addWidget(buttons)
        self.search_button.clicked.connect(self._request_search)
        self.query_field.returnPressed.connect(self._request_search)
        self.exact_name_stop_checkbox.toggled.connect(
            self.exact_name_stop_changed
        )

    def set_stop_on_exact_name_match(self, enabled: bool) -> None:
        self.exact_name_stop_checkbox.setChecked(bool(enabled))

    def set_search_running(self, running: bool) -> None:
        self.model.set_streaming(running)
        self.query_field.setEnabled(not running)
        self.regex_toggle.setEnabled(not running)
        self.search_button.setEnabled(not running)
        self.palette_filter_combo.setEnabled(not running)
        self.exact_name_stop_checkbox.setEnabled(not running)
        if running:
            self.model.set_hits(())
            self._set_status_summary(self.tr("Searching from the root..."))

    def append_search_hits(self, hits: tuple[SearchHit, ...]) -> None:
        if not hits:
            return
        self.model.append_hits(hits)
        self._set_status_summary(
            self.tr("Searching from the root... {0:,} results found").format(
                self.model.total_count
            )
        )

    def show_outcome(self, outcome: SearchOutcome) -> None:
        self.set_search_running(False)
        self.model.set_hits(outcome.hits)
        self._refresh_palette_filter_options()
        if outcome.error:
            self._set_status_summary(
                self.tr("Invalid regular expression: {0}").format(outcome.error)
            )
            return
        status = self.tr("{0:,} results").format(len(outcome.hits))
        if outcome.cancelled:
            status += self.tr("; search cancelled, showing partial results")
        if outcome.exact_match_stopped:
            status += self.tr("; stopped after an exact filename match")
        if outcome.truncated:
            status += self.tr(
                "; some nested MIX branches were skipped to prevent excessive recursion"
            )
        if not outcome.hits:
            status = (
                self.tr("No results")
                if not outcome.cancelled
                else self.tr("No results before cancellation")
            )
        self._set_status_summary(status)

    def show_search_error(self, message: str) -> None:
        self.set_search_running(False)
        self.model.sort_current_rows()
        self._set_status_summary(self.tr("Search failed: {0}").format(message))

    def set_visible_type_filters(self, visible_type_filters: Iterable[str]) -> None:
        visible = (
            set(visible_type_filters) & set(CONFIGURABLE_BROWSER_TYPE_FILTERS)
        )
        visible.add(OTHER_FILE_TYPE_FILTER)
        if visible == self._visible_type_filters:
            return

        self._visible_type_filters = visible
        self.type_filter_controls.set_visible_filter_types(visible)
        self.model.set_filter_state(
            self.type_filter_controls.checked_filter_types,
            visible,
        )
        self._refresh_status_label()
        self.visible_type_filters_changed.emit(frozenset(visible))

    def _open_visible_filters_dialog(self) -> None:
        dialog = VisibleFiltersDialog(
            self._visible_type_filters,
            self,
            self._interaction_help,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.set_visible_type_filters(dialog.visible_type_filters())

    def _refresh_palette_filter_options(self) -> None:
        self._refresh_status_label()

    def _on_type_filters_changed(self, type_filters: Iterable[str]) -> None:
        self.model.set_type_filters(type_filters)
        self._refresh_status_label()

    def _on_palette_filter_changed(self, _index: int) -> None:
        self.model.set_fallback_palette_filter(
            bool(self.palette_filter_combo.currentData())
        )
        self._refresh_status_label()

    def _set_status_summary(self, summary: str) -> None:
        self._status_summary = summary
        self._refresh_status_label()

    def _refresh_status_label(self) -> None:
        summary = self._status_summary
        if (
            (self.model.has_type_filter or self.model.fallback_palette_filter)
            and self.model.total_count
        ):
            summary += self.tr("; showing {0:,} of {1:,}").format(
                self.model.rowCount(),
                self.model.total_count,
            )
        self.status_label.setText(summary)

    def _request_search(self) -> None:
        query = self.query_field.text()
        fallback_only = self.model.fallback_palette_filter
        if not query and not (self.developer_tools_enabled and fallback_only):
            self._set_status_summary(
                self.tr("Enter a search term or select the fallback palette filter.")
                if self.developer_tools_enabled
                else self.tr("Enter a search term.")
            )
            return
        if query and self.regex_toggle.isChecked():
            expression = QRegularExpression(
                query,
                QRegularExpression.PatternOption.CaseInsensitiveOption,
            )
            if not expression.isValid():
                self._set_status_summary(
                    self.tr("Invalid regular expression: {0}").format(
                        expression.errorString()
                    )
                )
                return
        self.selected_hit = None
        self.set_search_running(True)
        self.model.set_search_query(
            query,
            regular_expression=self.regex_toggle.isChecked(),
        )
        self.search_requested.emit(
            query,
            self.regex_toggle.isChecked(),
            fallback_only,
            self.exact_name_stop_checkbox.isChecked(),
        )

    def _on_current_result_changed(
        self,
        current: QModelIndex,
        _previous: QModelIndex,
    ) -> None:
        hit = self.model.hit_at(current.row()) if current.isValid() else None
        if hit is None:
            self.selected_hit = None
            return
        if hit == self.selected_hit:
            return
        self.selected_hit = hit
        self.result_selected.emit(hit)

    def _clear_selected_hit(self) -> None:
        self.selected_hit = None

    def _open_result(self, index: QModelIndex) -> None:
        hit = self.model.hit_at(index.row())
        if hit is None:
            return
        self.selected_hit = hit
        self.result_open_requested.emit(hit)

    @property
    def drag_pending(self) -> bool:
        return self._drag_pending

    def _on_drag_requested(self) -> None:
        self._drag_pending = True
        self.result_drag_requested.emit(self.selected_hits())
        if self._drag_pending:
            self._wait_for_drag()

    def _wait_for_drag(self) -> None:
        if not self._drag_pending:
            return
        loop = QEventLoop(self)
        self._drag_wait_loop = loop
        if self._drag_pending:
            loop.exec()
        self._drag_wait_loop = None

    def _finish_waiting_drag(self) -> None:
        if self._drag_wait_loop is not None:
            self._drag_wait_loop.quit()

    def start_drag(self, paths: tuple[Path, ...]) -> Qt.DropAction:
        if not paths:
            self._drag_pending = False
            self._finish_waiting_drag()
            return Qt.DropAction.IgnoreAction
        self._drag_pending = False
        mime_data = QMimeData()
        mime_data.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
        drag = QDrag(self.table)
        drag.setMimeData(mime_data)
        try:
            return drag.exec(Qt.DropAction.CopyAction, Qt.DropAction.CopyAction)
        finally:
            self._finish_waiting_drag()

    def cancel_pending_drag(self) -> None:
        self._drag_pending = False
        self._finish_waiting_drag()

    def eventFilter(self, watched, event) -> bool:
        if watched in (self.table, self.table.viewport()):
            if event.type() == QEvent.Type.FocusIn:
                self.copy_context_changed.emit(self)
            elif event.type() == QEvent.Type.FocusOut:
                self.copy_context_changed.emit(None)
        if watched is self.table.viewport() and event.type() == QEvent.Type.ContextMenu:
            self._show_result_context_menu(event.pos())
            return True
        if (
            watched in (self.table, self.table.viewport())
            and event.type() == QEvent.Type.MouseButtonRelease
            and event.button() == Qt.MouseButton.LeftButton
            and self._drag_pending
        ):
            self._drag_pending = False
            self.drag_cancelled.emit()
            self._finish_waiting_drag()
        return False

    def _show_result_context_menu(self, position: QPoint) -> None:
        index = self.table.indexAt(position)
        if not index.isValid():
            return
        selection = self.table.selectionModel()
        selected_rows = {
            selected.row() for selected in selection.selectedRows()
        }
        selection.setCurrentIndex(
            index,
            QItemSelectionModel.SelectionFlag.NoUpdate
            if index.row() in selected_rows
            else QItemSelectionModel.SelectionFlag.ClearAndSelect
            | QItemSelectionModel.SelectionFlag.Rows,
        )
        hit = self.model.hit_at(index.row())
        if hit is None:
            return

        menu = RoundedMenu(parent=self)
        open_action = menu.addAction(self.tr("Open\tEnter or double-click"))
        menu.addAction(self.copy_action)
        menu.addSeparator()
        location_action = menu.addAction(self.tr("Open Location\tSingle-click"))
        open_action.triggered.connect(
            lambda _checked=False, selected_hit=hit: self.result_open_requested.emit(
                selected_hit
            )
        )
        location_action.triggered.connect(
            lambda _checked=False, selected_hit=hit: self.result_selected.emit(
                selected_hit
            )
        )
        self.copy_context_changed.emit(self)
        try:
            menu.exec(self.table.viewport().mapToGlobal(position))
        finally:
            self.copy_context_changed.emit(None)

    def selected_hits(self) -> tuple[SearchHit, ...]:
        rows = sorted(
            {index.row() for index in self.table.selectionModel().selectedRows()}
        )
        return tuple(
            hit
            for row in rows
            if (hit := self.model.hit_at(row)) is not None
        )
