from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QT_TRANSLATE_NOOP, QAbstractTableModel, QModelIndex, Qt

from mix_browser.features.browser.formatting import format_byte_size
from mix_browser.features.browser.directory_listing import (
    DirectoryEntry,
    load_directory_entries,
)
from mix_browser.features.browser.file_type_support import browser_entry_type_display
from mix_browser.features.browser.system_icons import browser_entry_icon
from mix_browser.shared.table_sorting import (
    reorder_model_rows_preserving_indexes,
    stable_multi_sort,
)


class DirectoryEntryTableModel(QAbstractTableModel):
    HEADERS = (
        QT_TRANSLATE_NOOP("DirectoryEntryTableModel", "Name"),
        QT_TRANSLATE_NOOP("DirectoryEntryTableModel", "Type"),
        QT_TRANSLATE_NOOP("DirectoryEntryTableModel", "Size"),
        QT_TRANSLATE_NOOP("DirectoryEntryTableModel", "Modified"),
    )

    def __init__(self, entries: tuple[DirectoryEntry, ...] = (), parent=None) -> None:
        super().__init__(parent)
        self._original_entries = list(entries)
        self._entries = list(entries)

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._entries)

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

    def entry_at(self, row: int) -> DirectoryEntry | None:
        if not 0 <= row < len(self._entries):
            return None
        return self._entries[row]

    def row_object_at(self, row: int) -> DirectoryEntry | None:
        return self.entry_at(row)

    def replace_entries(self, entries: tuple[DirectoryEntry, ...]) -> None:
        self.beginResetModel()
        self._original_entries = list(entries)
        self._entries = list(entries)
        self.endResetModel()

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._entries):
            return None
        entry = self._entries[index.row()]
        column = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if column == 0:
                return entry.path.name or str(entry.path)
            if column == 1:
                if entry.file_type == "Folder":
                    return self.tr("Folder")
                if entry.file_type == "File":
                    return self.tr("File")
                if entry.file_type == "Unknown":
                    return self.tr("Unknown")
                return browser_entry_type_display(
                    entry.file_type,
                    entry.path.name,
                )
            if column == 2:
                return "" if entry.is_directory else format_byte_size(entry.size)
            if column == 3:
                return datetime.fromtimestamp(entry.modified).strftime("%Y-%m-%d %H:%M")
        if role == Qt.ItemDataRole.UserRole:
            if column == 0:
                return entry.path.name.casefold()
            if column == 1:
                return entry.file_type.casefold()
            if column == 2:
                return -1 if entry.is_directory else entry.size
            if column == 3:
                return entry.modified
        if role == Qt.ItemDataRole.DecorationRole and column == 0:
            return browser_entry_icon(
                is_directory=entry.is_directory,
                name=entry.path.name,
                file_type=entry.file_type,
            )
        if role == Qt.ItemDataRole.TextAlignmentRole and column == 2:
            return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        if role == Qt.ItemDataRole.ToolTipRole:
            return str(entry.path)
        return None

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            if 0 <= section < len(self.HEADERS):
                return self.tr(self.HEADERS[section])
        return None

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        if not 0 <= column < len(self.HEADERS):
            return
        self.sort_by_columns(((column, order),))

    def sort_by_columns(
        self,
        sort_keys: tuple[tuple[int, Qt.SortOrder], ...],
    ) -> None:
        sort_keys = tuple(
            (column, order)
            for column, order in sort_keys
            if 0 <= column < len(self.HEADERS)
        )
        # Keep directories in their own leading group, matching the file
        # manager's type sorting behavior.  The requested sort order applies
        # within each group and never moves a directory below a file.
        directories = [entry for entry in self._original_entries if entry.is_directory]
        files = [entry for entry in self._original_entries if not entry.is_directory]
        entries = [
            *stable_multi_sort(directories, sort_keys, self._sort_key),
            *stable_multi_sort(files, sort_keys, self._sort_key),
        ]

        reorder_model_rows_preserving_indexes(
            self,
            self._entries,
            entries,
            lambda rows: setattr(self, "_entries", rows),
        )

    @staticmethod
    def _sort_key(column: int, entry: DirectoryEntry):
        if column == 0:
            return entry.path.name.casefold()
        if column == 1:
            return browser_entry_type_display(
                entry.file_type,
                entry.path.name,
            ).casefold()
        if column == 2:
            return -1 if entry.is_directory else entry.size
        return entry.modified
