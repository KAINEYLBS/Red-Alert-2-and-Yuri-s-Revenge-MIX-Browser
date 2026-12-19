from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from PySide6.QtCore import (
    QAbstractItemModel,
    QEvent,
    QEventLoop,
    QItemSelectionModel,
    QMimeData,
    QModelIndex,
    QSize,
    QTimer,
    Qt,
    QUrl,
    Signal,
)
from PySide6.QtGui import QDrag, QMouseEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from mix_browser.features.browser.file_type_support import (
    CONFIGURABLE_BROWSER_TYPE_FILTERS,
    DEFAULT_VISIBLE_BROWSER_TYPE_FILTERS,
    NON_ADJUSTABLE_BROWSER_TYPE_FILTERS,
    OTHER_FILE_TYPE_FILTER,
    browser_type_filter_key,
)
from mix_browser.features.browser.table_model import MixEntryTableModel
from mix_browser.shared.interaction_help import (
    InteractionHelpCatalog,
)
from mix_browser.shared.table_row_delegate import ApplicationTableRowDelegate
from mix_browser.shared.table_sorting import ApplicationSortableTableView
from mix_browser.shared.scrollbar import install_shape_aware_scrollbars
from mix_browser.shared.window_chrome import ApplicationDialog as QDialog
from mix_browser.features.browser.type_filter_controls import (
    BrowserTypeFilterControls,
    VisibleFiltersDialog,
)


# @arch mix-browser.entry-table-view component | en: Preserves browser selections during copy drags and excludes DAT rows from MIX multiselection | zh: 拖拽复制时保留浏览表格选中项，并禁止 MIX 内的 DAT 进入多选
class _EntryTableView(ApplicationSortableTableView):
    drag_requested = Signal()

    def __init__(
        self,
        parent=None,
        *,
        interaction_help: InteractionHelpCatalog | None = None,
    ) -> None:
        super().__init__(parent, interaction_help=interaction_help)
        self._drag_start_active = False
        self._drag_selection_rows: tuple[int, ...] = ()
        self._drag_current_index = QModelIndex()
        self._blocked_dat_press = False
        self._enforcing_selection_rules = False

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self._drag_selection_rows = ()
        self._drag_current_index = QModelIndex()
        if event.button() == Qt.MouseButton.LeftButton:
            selection = self.selectionModel()
            if selection is not None:
                selected_rows = selection.selectedRows()
                if len(selected_rows) > 1 and self._is_dat_at(event.position().toPoint()):
                    self._blocked_dat_press = True
                    event.accept()
                    return
                preservable_rows = tuple(
                    index.row()
                    for index in selected_rows
                    if not self._is_dat_row(index.row())
                )
                if len(preservable_rows) > 1:
                    self._drag_selection_rows = preservable_rows
                    self._drag_current_index = self.currentIndex()
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        selection = self.selectionModel()
        if (
            selection is not None
            and len(selection.selectedRows()) > 1
            and self._is_dat_at(event.position().toPoint())
        ):
            self._blocked_dat_press = True
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._blocked_dat_press and event.button() == Qt.MouseButton.LeftButton:
            self._blocked_dat_press = False
            self._drag_selection_rows = ()
            self._drag_current_index = QModelIndex()
            event.accept()
            return
        super().mouseReleaseEvent(event)
        self._drag_selection_rows = ()
        self._drag_current_index = QModelIndex()

    def startDrag(self, _supported_actions) -> None:
        if self._drag_start_active:
            return
        self._drag_start_active = True
        try:
            self._restore_drag_selection()
            selection = self.selectionModel()
            if selection is not None and selection.selectedRows():
                self.drag_requested.emit()
        finally:
            self._drag_start_active = False

    def enforce_multi_selection_rules(self, *_args) -> None:
        if self._enforcing_selection_rules:
            return
        selection = self.selectionModel()
        if selection is None:
            return
        selected_rows = selection.selectedRows()
        if len(selected_rows) < 2:
            return
        dat_rows = [index for index in selected_rows if self._is_dat_row(index.row())]
        if not dat_rows:
            return
        self._enforcing_selection_rules = True
        try:
            for index in dat_rows:
                selection.select(
                    index,
                    QItemSelectionModel.SelectionFlag.Deselect
                    | QItemSelectionModel.SelectionFlag.Rows,
                )
        finally:
            self._enforcing_selection_rules = False

    def _restore_drag_selection(self) -> None:
        if len(self._drag_selection_rows) < 2:
            return
        model = self.model()
        selection = self.selectionModel()
        if model is None or selection is None:
            return
        selection.clearSelection()
        for row in self._drag_selection_rows:
            if 0 <= row < model.rowCount():
                selection.select(
                    model.index(row, 0),
                    QItemSelectionModel.SelectionFlag.Select
                    | QItemSelectionModel.SelectionFlag.Rows,
                )
        if self._drag_current_index.isValid():
            selection.setCurrentIndex(
                self._drag_current_index,
                QItemSelectionModel.SelectionFlag.NoUpdate,
            )
        self._drag_selection_rows = ()
        self._drag_current_index = QModelIndex()

    def _is_dat_row(self, row: int) -> bool:
        model = self.model()
        if not isinstance(model, MixEntryTableModel):
            return False
        entry = model.entry_at(row)
        if entry is None:
            return False
        return (
            Path(entry.name or "").suffix.casefold() == ".dat"
            or (entry.file_type or "").casefold() == "dat"
        )

    def _is_dat_at(self, position) -> bool:
        index = self.indexAt(position)
        return index.isValid() and self._is_dat_row(index.row())


# @arch mix-browser.entry-table component | en: Displays and filters browser entries while forwarding table interactions | zh: 显示并筛选浏览对象，同时转发表格交互事件
class EntryTable(QWidget):
    context_menu_requested = Signal(object)
    drag_requested = Signal()
    drag_cancelled = Signal()
    filter_changed = Signal()
    visible_type_filters_changed = Signal(object)

    def __init__(
        self,
        source_model: QAbstractItemModel,
        parent: QWidget | None = None,
        *,
        interaction_help: InteractionHelpCatalog | None = None,
    ) -> None:
        super().__init__(parent)
        self.source_model = source_model
        self._interaction_help = interaction_help
        self.table = _EntryTableView(self, interaction_help=interaction_help)
        self.table.setModel(source_model)
        install_shape_aware_scrollbars(self.table)
        self.table.setDragEnabled(True)
        self.table.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.table.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.table.drag_requested.connect(self._on_drag_requested)
        self._drag_pending = False
        self._drag_wait_loop: QEventLoop | None = None
        self._filtered_selection_restore: object | None = None
        self._applying_type_filters = False
        self._filter_scroll_generation = 0
        self.table.viewport().installEventFilter(self)
        self.table.installEventFilter(self)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.selectionModel().selectionChanged.connect(
            self._on_filter_selection_changed
        )
        self.table.selectionModel().currentChanged.connect(
            self._on_filter_current_changed
        )
        self.table.selectionModel().selectionChanged.connect(
            self.table.enforce_multi_selection_rules
        )
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setIconSize(QSize(16, 16))
        self.table.setMouseTracking(True)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for column, width in enumerate((360, 110, 120, 130)):
            if column < source_model.columnCount():
                header.resizeSection(column, width)
        self.table.setMinimumWidth(360)

        self._visible_type_filters = set(DEFAULT_VISIBLE_BROWSER_TYPE_FILTERS)
        self._row_type_filters: tuple[str, ...] = ()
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
        self.filter_selection_button = (
            self.type_filter_controls.filter_selection_button
        )
        self.filter_selection_menu = self.type_filter_controls.filter_selection_menu

        source_model.modelReset.connect(self._refresh_type_filter_state)
        source_model.rowsInserted.connect(self._refresh_type_filter_state)
        source_model.rowsRemoved.connect(self._refresh_type_filter_state)
        source_model.layoutChanged.connect(self._refresh_type_filter_state)
        source_model.dataChanged.connect(self._refresh_type_filter_state)

        filter_row = QHBoxLayout()
        filter_row.setContentsMargins(0, 0, 0, 0)
        filter_row.setSpacing(6)
        filter_row.addWidget(
            self.type_filter_controls,
            1,
            Qt.AlignmentFlag.AlignTop,
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addLayout(filter_row)
        layout.addWidget(self.table, 1)
        self._refresh_type_filter_state()

    @property
    def visible_row_count(self) -> int:
        return sum(
            self._is_row_type_visible(type_filter)
            for type_filter in self._row_type_filters
        )

    def set_visible_type_filters(
        self,
        visible_type_filters: Iterable[str],
    ) -> None:
        supported_types = set(CONFIGURABLE_BROWSER_TYPE_FILTERS)
        visible = set(visible_type_filters) & supported_types
        visible.add(OTHER_FILE_TYPE_FILTER)
        previous_visible = self._visible_type_filters
        self._visible_type_filters = visible
        self.type_filter_controls.set_visible_filter_types(visible)
        self._apply_type_filters()
        if visible != previous_visible:
            self.filter_changed.emit()
            self.visible_type_filters_changed.emit(frozenset(visible))

    def _type_filter_for_row(self, row: int) -> str:
        name = self.source_model.data(
            self.source_model.index(row, 0),
            Qt.ItemDataRole.DisplayRole,
        )
        type_label = self.source_model.data(
            self.source_model.index(row, 1),
            Qt.ItemDataRole.UserRole,
        )
        return browser_type_filter_key(
            str(type_label or ""),
            str(name or ""),
        )

    def _on_type_filters_changed(self, _checked_types: object) -> None:
        self._apply_type_filters()
        self.filter_changed.emit()

    def _refresh_type_filter_state(self, *_args) -> None:
        previous_visible_count = self.visible_row_count
        self._row_type_filters = tuple(
            self._type_filter_for_row(row)
            for row in range(self.source_model.rowCount())
        )
        self._apply_type_filters()
        if self.visible_row_count != previous_visible_count:
            self.filter_changed.emit()

    def _open_visible_filters_dialog(self) -> None:
        dialog = VisibleFiltersDialog(
            self._visible_type_filters,
            self,
            self._interaction_help,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.set_visible_type_filters(dialog.visible_type_filters())

    def _is_row_type_visible(self, type_filter: str) -> bool:
        return self.type_filter_controls.is_type_filter_visible(
            type_filter,
            self._visible_type_filters,
        )

    def _on_filter_selection_changed(self, *_args) -> None:
        if not self._applying_type_filters:
            self._filtered_selection_restore = None
            self._filter_scroll_generation += 1

    def _on_filter_current_changed(self, *_args) -> None:
        if not self._applying_type_filters:
            self._filtered_selection_restore = None
            self._filter_scroll_generation += 1

    def _scroll_filtered_entry_into_view(
        self,
        generation: int,
        entry: object,
    ) -> None:
        if generation != self._filter_scroll_generation:
            return
        row_object_at = getattr(self.source_model, "row_object_at", None)
        if not callable(row_object_at):
            return
        for row in range(self.source_model.rowCount()):
            if row_object_at(row) is not entry:
                continue
            if not self.table.isRowHidden(row):
                self.table.scrollTo(
                    self.source_model.index(row, 0),
                    QAbstractItemView.ScrollHint.EnsureVisible,
                )
            return

    def _apply_type_filters(self) -> None:
        selection = self.table.selectionModel()
        self._filter_scroll_generation += 1
        generation = self._filter_scroll_generation
        self._applying_type_filters = True
        try:
            row_object_at = getattr(self.source_model, "row_object_at", None)
            selected_rows_before_filter = selection.selectedRows()
            selected_entry = None
            if callable(row_object_at) and selected_rows_before_filter:
                selected_entry = row_object_at(
                    selected_rows_before_filter[0].row()
                )
            for row, type_filter in enumerate(self._row_type_filters):
                visible = self._is_row_type_visible(type_filter)
                self.table.setRowHidden(row, not visible)

            row_by_identity = {
                id(entry): row
                for row in range(self.source_model.rowCount())
                if callable(row_object_at)
                and (entry := row_object_at(row)) is not None
            }
            selected_row = (
                row_by_identity.get(id(selected_entry))
                if selected_entry is not None
                else None
            )
            if (
                selected_row is not None
                and self.table.isRowHidden(selected_row)
            ):
                self._filtered_selection_restore = selected_entry
                selection.clearSelection()

            delegate = self.table.itemDelegate()
            if isinstance(delegate, ApplicationTableRowDelegate):
                delegate.invalidate_visible_rows()
                self.table.viewport().update()

            current = self.table.currentIndex()
            if current.isValid() and self.table.isRowHidden(current.row()):
                self.table.setCurrentIndex(QModelIndex())
                current = QModelIndex()

            target = QModelIndex()
            pending_entry = self._filtered_selection_restore
            pending_row = (
                row_by_identity.get(id(pending_entry))
                if pending_entry is not None
                else None
            )
            if pending_entry is not None and pending_row is None:
                self._filtered_selection_restore = None
            elif (
                pending_row is not None
                and not self.table.isRowHidden(pending_row)
                and not selection.selectedRows()
            ):
                target = self.source_model.index(pending_row, 0)
                self._filtered_selection_restore = None

            if target.isValid() and not selection.selectedRows():
                selection.select(
                    target,
                    QItemSelectionModel.SelectionFlag.Select
                    | QItemSelectionModel.SelectionFlag.Rows,
                )
                selection.setCurrentIndex(
                    target,
                    QItemSelectionModel.SelectionFlag.NoUpdate,
                )
                current = target

            selected_rows = selection.selectedRows()
            if selected_rows:
                target = selected_rows[0]
            else:
                target = current
            if target.isValid():
                target_entry = (
                    row_object_at(target.row())
                    if callable(row_object_at)
                    else None
                )
                if target_entry is not None:
                    QTimer.singleShot(
                        0,
                        lambda: self._scroll_filtered_entry_into_view(
                            generation,
                            target_entry,
                        ),
                    )
                else:
                    self.table.scrollTo(
                        target,
                        QAbstractItemView.ScrollHint.EnsureVisible,
                    )
        finally:
            self._applying_type_filters = False

    def _on_drag_requested(self) -> None:
        self._drag_pending = True
        self.drag_requested.emit()
        if self._drag_pending:
            self._wait_for_drag()

    @property
    def drag_pending(self) -> bool:
        return self._drag_pending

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
        if watched is self.table.viewport() and event.type() == QEvent.Type.ContextMenu:
            self.context_menu_requested.emit(event.pos())
            return True
        if (
            watched in (self.table, self.table.viewport())
            and event.type() == QEvent.Type.MouseButtonRelease
            and event.button() == Qt.MouseButton.LeftButton
            and self._drag_pending
        ):
            self.cancel_pending_drag()
            self.drag_cancelled.emit()
        return super().eventFilter(watched, event)
