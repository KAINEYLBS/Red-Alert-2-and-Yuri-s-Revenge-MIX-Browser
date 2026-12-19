from __future__ import annotations

from collections.abc import Collection, Iterable

from PySide6.QtCore import QRect, QSize, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLayoutItem,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from mix_browser.features.browser.file_type_support import (
    CONFIGURABLE_BROWSER_TYPE_FILTERS,
    DEFAULT_VISIBLE_BROWSER_TYPE_FILTERS,
    DEFAULT_FLAT_BROWSER_TYPE_FILTERS,
    FILTERABLE_BROWSER_TYPE_FILTERS,
    NON_ADJUSTABLE_BROWSER_TYPE_FILTERS,
    OTHER_FILE_TYPE_FILTER,
    browser_type_filter_label,
    browser_type_filter_is_visible,
)
from mix_browser.shared.button_style import (
    ApplicationDialogButtonBox as QDialogButtonBox,
    ApplicationPushButton as QPushButton,
    ApplicationToolButton,
    configure_bulk_selection_button,
)
from mix_browser.shared.checkable_selection import (
    CheckableItemDelegate,
    configure_checkable_selection,
)
from mix_browser.shared.application_style import (
    BROWSER_TOOLBAR_CONTROL_HEIGHT,
    mark_menu_tool_button,
)
from mix_browser.shared.interaction_help import (
    InteractionHelpButton,
    InteractionHelpCatalog,
)
from mix_browser.shared.popup_controls import RoundedMenu
from mix_browser.shared.scrollbar import install_shape_aware_scrollbars
from mix_browser.shared.window_chrome import ApplicationDialog as QDialog


# @arch mix-browser.filter-flow-layout component | en: Wraps visible type filters to fit the available browser width | zh: 将可见类型筛选项自动换行以适应浏览器可用宽度
class FilterFlowLayout(QLayout):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(8)

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def hasHeightForWidth(self) -> bool:
        return True

    def expandingDirections(self) -> Qt.Orientations:
        return Qt.Orientations()

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize(0, 0)
        for item in self._items:
            if not item.isEmpty():
                size = size.expandedTo(item.minimumSize())
        left, top, right, bottom = self.getContentsMargins()
        size += QSize(left + right, top + bottom)
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        left, top, right, bottom = self.getContentsMargins()
        x = rect.x() + left
        y = rect.y() + top
        right_edge = rect.x() + rect.width() - right
        line_height = 0
        has_item_on_line = False

        for item in self._items:
            if item.isEmpty():
                continue
            item_size = item.sizeHint()
            if has_item_on_line and x + item_size.width() > right_edge:
                x = rect.x() + left
                y += line_height + self.spacing()
                line_height = 0
                has_item_on_line = False

            if not test_only:
                item.setGeometry(
                    QRect(x, y, item_size.width(), item_size.height())
                )
            x += item_size.width() + self.spacing()
            line_height = max(line_height, item_size.height())
            has_item_on_line = True

        return y + line_height + bottom - rect.y()


# @arch mix-browser.type-filter-controls component | en: Provides shared type checkboxes, bulk selection, and visibility settings | zh: 提供共用的类型复选项、批量筛选和显示设置
class BrowserTypeFilterControls(QWidget):
    filters_changed = Signal(object)
    visible_filters_requested = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        visible_filter_types: Iterable[str] | None = None,
        locked_filter_types: Iterable[str] = (),
    ) -> None:
        super().__init__(parent)
        self._filter_types = tuple(self._ordered_filter_types())
        self._visible_filter_types = (
            set(self._filter_types)
            if visible_filter_types is None
            else set(visible_filter_types) & set(self._filter_types)
        )
        self._locked_filter_types = (
            set(locked_filter_types) & set(self._filter_types)
        )
        self._checked_filter_types = set(self._filter_types)
        self.checkboxes: dict[str, QCheckBox] = {}

        self.filter_options_widget = QWidget(self)
        self.filter_options_layout = FilterFlowLayout(self.filter_options_widget)
        for type_filter in self._filter_types:
            checkbox = QCheckBox(
                browser_type_filter_label(type_filter),
                self.filter_options_widget,
            )
            checkbox.setFixedHeight(BROWSER_TOOLBAR_CONTROL_HEIGHT)
            checkbox.setChecked(True)
            checkbox.setVisible(type_filter in self._visible_filter_types)
            if type_filter in self._locked_filter_types:
                checkbox.setEnabled(False)
            checkbox.toggled.connect(
                lambda checked, selected_type=type_filter: self._on_filter_toggled(
                    selected_type,
                    checked,
                )
            )
            self.filter_options_layout.addWidget(checkbox)
            self.checkboxes[type_filter] = checkbox
        self.filter_options_widget.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred,
        )

        self.filter_selection_button = ApplicationToolButton(self)
        self.filter_selection_button.setText(self.tr("Filter selection..."))
        self.filter_selection_button.setPopupMode(
            ApplicationToolButton.ToolButtonPopupMode.InstantPopup
        )
        self.filter_selection_menu = RoundedMenu(
            parent=self.filter_selection_button
        )
        check_all_action = self.filter_selection_menu.addAction(
            self.tr("Check all shown filters")
        )
        uncheck_all_action = self.filter_selection_menu.addAction(
            self.tr("Uncheck all shown filters")
        )
        check_all_action.triggered.connect(
            lambda _checked=False: self.set_all_visible_filters(True)
        )
        uncheck_all_action.triggered.connect(
            lambda _checked=False: self.set_all_visible_filters(False)
        )
        self.filter_selection_button.setMenu(self.filter_selection_menu)
        self.filter_selection_button.setToolTip(
            self.tr("Set the checked state of all filters shown above the list")
        )
        mark_menu_tool_button(self.filter_selection_button)
        self.visible_filters_button = QPushButton(
            self.tr("Visible filters..."),
            self,
        )
        self.visible_filters_button.clicked.connect(
            lambda _checked=False: self.visible_filters_requested.emit()
        )
        action_button_width = max(
            self.filter_selection_button.sizeHint().width(),
            self.visible_filters_button.sizeHint().width(),
        )
        self.filter_selection_button.setFixedSize(
            action_button_width,
            BROWSER_TOOLBAR_CONTROL_HEIGHT,
        )
        self.visible_filters_button.setFixedSize(
            action_button_width,
            BROWSER_TOOLBAR_CONTROL_HEIGHT,
        )

        self.filter_actions_widget = QWidget(self)
        self.filter_actions_layout = QHBoxLayout(self.filter_actions_widget)
        self.filter_actions_layout.setContentsMargins(0, 0, 0, 0)
        self.filter_actions_layout.setSpacing(6)
        self.filter_actions_layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.filter_actions_layout.addWidget(self.filter_selection_button)
        self.filter_actions_layout.addWidget(self.visible_filters_button)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self.filter_options_widget, 1)
        layout.addWidget(
            self.filter_actions_widget,
            0,
            Qt.AlignmentFlag.AlignTop,
        )

    @staticmethod
    def _ordered_filter_types() -> tuple[str, ...]:
        default_types = tuple(
            type_filter
            for type_filter in DEFAULT_FLAT_BROWSER_TYPE_FILTERS
            if type_filter != OTHER_FILE_TYPE_FILTER
        )
        remaining_types = tuple(
            type_filter
            for type_filter in FILTERABLE_BROWSER_TYPE_FILTERS
            if type_filter not in DEFAULT_FLAT_BROWSER_TYPE_FILTERS
        )
        return (
            "Folder",
            "MIX",
            *default_types,
            *remaining_types,
            OTHER_FILE_TYPE_FILTER,
        )

    @property
    def visible_filter_types(self) -> frozenset[str]:
        return frozenset(self._visible_filter_types)

    @property
    def checked_filter_types(self) -> frozenset[str]:
        return frozenset(self._checked_filter_types)

    def is_filter_checked(self, type_filter: str) -> bool:
        return type_filter in self._checked_filter_types

    def is_type_filter_visible(
        self,
        type_filter: str,
        visible_filter_types: Collection[str],
    ) -> bool:
        return browser_type_filter_is_visible(
            type_filter,
            visible_filter_types,
            self._checked_filter_types,
        )

    def set_checked_filter_types(self, filter_types: Iterable[str]) -> None:
        checked = set(filter_types) & set(self._filter_types)
        checked.update(self._locked_filter_types)
        self._checked_filter_types = checked
        for type_filter, checkbox in self.checkboxes.items():
            blocker = QSignalBlocker(checkbox)
            checkbox.setChecked(type_filter in checked)
            del blocker

    def set_visible_filter_types(self, filter_types: Iterable[str]) -> None:
        visible = set(filter_types) & set(self._filter_types)
        changed_visibility = visible ^ self._visible_filter_types
        self._visible_filter_types = visible
        if changed_visibility:
            self._checked_filter_types.update(changed_visibility)
        self._checked_filter_types.update(self._locked_filter_types)
        for type_filter, checkbox in self.checkboxes.items():
            blocker = QSignalBlocker(checkbox)
            checkbox.setVisible(type_filter in visible)
            checkbox.setChecked(type_filter in self._checked_filter_types)
            del blocker
        self.filter_options_layout.invalidate()
        self.filter_options_widget.updateGeometry()

    def set_all_visible_filters(self, checked: bool) -> bool:
        updated = set(self._checked_filter_types)
        for type_filter in self._visible_filter_types - self._locked_filter_types:
            if checked:
                updated.add(type_filter)
            else:
                updated.discard(type_filter)
        if updated == self._checked_filter_types:
            return False
        self.set_checked_filter_types(updated)
        self.filters_changed.emit(self.checked_filter_types)
        return True

    def _on_filter_toggled(self, type_filter: str, checked: bool) -> None:
        if type_filter in self._locked_filter_types:
            return
        if checked:
            self._checked_filter_types.add(type_filter)
        else:
            self._checked_filter_types.discard(type_filter)
        self.filters_changed.emit(self.checked_filter_types)


# @arch mix-browser.visible-filter-item-delegate component | en: Draws secondary filter constraints at the trailing edge of visible filter rows | zh: 在可见筛选项行末绘制次级约束说明
class _VisibleFilterItemDelegate(CheckableItemDelegate):
    def paint(self, painter, option, index) -> None:
        super().paint(painter, option, index)
        note = index.data(Qt.ItemDataRole.UserRole)
        if not note:
            return

        color_group = (
            QPalette.ColorGroup.Active
            if option.state & QStyle.StateFlag.State_Enabled
            else QPalette.ColorGroup.Disabled
        )
        painter.save()
        painter.setPen(
            option.palette.color(
                color_group,
                QPalette.ColorRole.PlaceholderText,
            )
        )
        painter.drawText(
            option.rect.adjusted(0, 0, -10, 0),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            str(note),
        )
        painter.restore()


# @arch mix-browser.visible-filters component | en: Lets users choose which type filters appear above a browser list | zh: 供用户选择显示在浏览列表上方的类型筛选项
class VisibleFiltersDialog(QDialog):
    def __init__(
        self,
        visible_type_filters: set[str],
        parent: QWidget,
        interaction_help: InteractionHelpCatalog | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Visible Filters"))
        self.resize(360, 480)

        self.type_list = QListWidget(self)
        configure_checkable_selection(
            self.type_list,
            delegate=_VisibleFilterItemDelegate(self.type_list),
        )
        install_shape_aware_scrollbars(self.type_list)
        ordered_filter_types = tuple(
            sorted(
                (*CONFIGURABLE_BROWSER_TYPE_FILTERS, OTHER_FILE_TYPE_FILTER),
                key=lambda type_filter: (
                    browser_type_filter_label(type_filter).casefold(),
                    type_filter.casefold(),
                ),
            )
        )
        self._items: dict[str, QListWidgetItem] = {}
        for type_filter in ordered_filter_types:
            item = QListWidgetItem(browser_type_filter_label(type_filter))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked
                if type_filter in visible_type_filters
                else Qt.CheckState.Unchecked
            )
            if type_filter in NON_ADJUSTABLE_BROWSER_TYPE_FILTERS:
                item.setData(
                    Qt.ItemDataRole.UserRole,
                    self.tr("Cannot be filtered"),
                )
            if type_filter == OTHER_FILE_TYPE_FILTER:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
                item.setCheckState(Qt.CheckState.Checked)
                item.setData(
                    Qt.ItemDataRole.UserRole,
                    self.tr("Must remain visible"),
                )
            self.type_list.addItem(item)
            self._items[type_filter] = item

        self.reset_button = QPushButton(self.tr("Reset"), self)
        self.reset_button.clicked.connect(self._reset_to_defaults)
        self._selection_action_buttons: dict[str, QPushButton] = {}
        selection_actions = QWidget(self)
        selection_actions_layout = QHBoxLayout(selection_actions)
        selection_actions_layout.setContentsMargins(0, 0, 0, 0)
        selection_actions_layout.setSpacing(8)
        for action, label in (
            ("select_all", self.tr("Select All")),
            ("invert", self.tr("Invert Selection")),
            ("clear", self.tr("Clear Selection")),
        ):
            button = QPushButton(label, selection_actions)
            configure_bulk_selection_button(
                button,
                dialog_role=QDialogButtonBox.ButtonRole.ActionRole,
            )
            button.setAutoDefault(False)
            button.clicked.connect(
                lambda _checked=False, selected_action=action: self._apply_selection_action(
                    selected_action
                )
            )
            selection_actions_layout.addWidget(button)
            self._selection_action_buttons[action] = button
        selection_actions_layout.addStretch(1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        button_row = QHBoxLayout()
        button_row.addWidget(self.reset_button)
        button_row.addStretch(1)
        button_row.addWidget(buttons)

        layout = QVBoxLayout(self)
        heading = QWidget(self)
        heading_layout = QHBoxLayout(heading)
        heading_layout.setContentsMargins(0, 0, 0, 0)
        heading_layout.setSpacing(6)
        heading_layout.addWidget(
            QLabel(self.tr("Choose the filters shown above the list:"), heading),
            1,
        )
        if interaction_help is not None:
            heading_layout.addWidget(
                InteractionHelpButton(
                    interaction_help,
                    self.tr("Visible filter options"),
                    heading,
                    entry_ids=("mix-browser.drag-checkable-rows",),
                    size=22,
                )
            )
        layout.addWidget(heading)
        layout.addWidget(self.type_list, 1)
        layout.addWidget(selection_actions)
        layout.addLayout(button_row)
        self.type_list.itemChanged.connect(self._refresh_selection_actions)
        self._refresh_selection_actions()

    def visible_type_filters(self) -> set[str]:
        return {
            type_filter
            for type_filter, item in self._items.items()
            if item.checkState() == Qt.CheckState.Checked
        }

    def _reset_to_defaults(self) -> None:
        defaults = set(DEFAULT_VISIBLE_BROWSER_TYPE_FILTERS)
        for type_filter, item in self._items.items():
            item.setCheckState(
                Qt.CheckState.Checked
                if type_filter in defaults
                else Qt.CheckState.Unchecked
            )

    def _adjustable_items(self) -> tuple[QListWidgetItem, ...]:
        return tuple(
            item
            for item in self._items.values()
            if item.flags() & Qt.ItemFlag.ItemIsEnabled
        )

    def _apply_selection_action(self, action: str) -> None:
        for item in self._adjustable_items():
            checked = item.checkState() == Qt.CheckState.Checked
            if action == "select_all":
                state = Qt.CheckState.Checked
            elif action == "clear":
                state = Qt.CheckState.Unchecked
            else:
                state = (
                    Qt.CheckState.Unchecked
                    if checked
                    else Qt.CheckState.Checked
                )
            if checked != (state == Qt.CheckState.Checked):
                item.setCheckState(state)
        self._refresh_selection_actions()

    def _refresh_selection_actions(self, *_args: object) -> None:
        self.reset_button.setEnabled(
            self.visible_type_filters()
            != set(DEFAULT_VISIBLE_BROWSER_TYPE_FILTERS)
        )
        items = self._adjustable_items()
        checked_count = sum(
            item.checkState() == Qt.CheckState.Checked
            for item in items
        )
        self._selection_action_buttons["select_all"].setEnabled(
            checked_count < len(items)
        )
        self._selection_action_buttons["invert"].setEnabled(bool(items))
        self._selection_action_buttons["clear"].setEnabled(checked_count > 0)
