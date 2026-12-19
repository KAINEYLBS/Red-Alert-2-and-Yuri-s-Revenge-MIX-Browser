from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QModelIndex,
    QPoint,
    QSignalBlocker,
    QRect,
    QT_TRANSLATE_NOOP,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QBrush,
    QFont,
    QFontMetrics,
    QPalette,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QApplication,
    QDialogButtonBox,
    QFrame,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QStyle,
    QStyleOptionComboBox,
    QStyleOptionViewItem,
    QStylePainter,
    QStyledItemDelegate,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from mix_browser.features.browser.shp_sequences import (
    ShpFrameSegment,
    ShpFrameSegmentOpening,
    ShpFrameSegmentSelection,
)
from mix_browser.features.browser.shp_game_cycle import (
    ShpGameCyclePreset,
    shp_game_cycle_presets,
)
from mix_browser.shared.button_style import (
    ApplicationDialogButtonBox,
    ApplicationPushButton as QPushButton,
    ApplicationToolButton as QToolButton,
    configure_bulk_selection_button,
    configure_dialog_button,
)
from mix_browser.shared.checkable_selection import (
    CheckableItemDelegate,
    configure_checkable_selection,
    configure_checkable_widget_list_selection,
    install_checkable_item_drag,
)
from mix_browser.shared.inline_message_frame import InlineMessageFrame
from mix_browser.shared.popup_controls import (
    RoundedComboBox,
    RoundedMenu,
    bind_popup_menu_toggle,
    consume_pending_popup_toggle,
    popup_combo_label_text_width,
    set_popup_combo_width,
)
from mix_browser.shared.scrollbar import install_shape_aware_scrollbars
from mix_browser.shared.window_chrome import ApplicationDialog


_CUSTOM_FACING = "custom"
_NO_FACINGS = "none"
_SEGMENT_FRAME_RANGE_ROLE = Qt.ItemDataRole.UserRole + 1
_SEGMENT_SOURCE_TOOLTIP_ROLE = Qt.ItemDataRole.UserRole + 2
_SEGMENT_NODE_TYPE_ROLE = Qt.ItemDataRole.UserRole + 3
_FRAME_RANGE_GROUP_NODE = "frame-range-group"
_SEGMENT_NODE = "segment"
_SINGLE_SEGMENT_NODE = "single-segment"
_OPENING_NODE = "opening"

_SEGMENT_CONTROL_TEXTS = {
    "Custom": QT_TRANSLATE_NOOP("ShpFrameSegmentsDialog", "Custom"),
    "No facings": QT_TRANSLATE_NOOP("ShpFrameSegmentsDialog", "No facings"),
    "{0} facings": QT_TRANSLATE_NOOP(
        "ShpFrameSegmentsDialog",
        "{0} facings",
    ),
}

_SEGMENT_DISPLAY_NAMES = {
    "airdeathfalling": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Air fall"),
    "airdeathfinish": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Air death end"),
    "airdeathstart": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Air death start"),
    "animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Animation"),
    "building active animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Building active animation"),
    "damaged building active animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Damaged building active animation"),
    "occupied building active animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Occupied building active animation"),
    "building active animation 2": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Building active animation 2"),
    "damaged building active animation 2": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Damaged building active animation 2"),
    "building active animation 3": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Building active animation 3"),
    "damaged building active animation 3": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Damaged building active animation 3"),
    "building active animation 4": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Building active animation 4"),
    "damaged building active animation 4": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Damaged building active animation 4"),
    "bounce animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Bounce animation"),
    "damaged deploy animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Damaged deploy animation"),
    "expire animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Expire animation"),
    "idle animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Idle animation"),
    "damaged idle animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Damaged idle animation"),
    "low-power animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Low-power animation"),
    "damaged low-power animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Damaged low-power animation"),
    "next animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Next animation"),
    "garrisoned pre-production animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Garrisoned pre-production animation"),
    "production animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Production animation"),
    "damaged production animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Damaged production animation"),
    "damaged roof deploy animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Damaged roof deploy animation"),
    "spawn animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Spawn animation"),
    "special animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Special animation"),
    "damaged special animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Damaged special animation"),
    "special animation 2": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Special animation 2"),
    "damaged special animation 2": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Damaged special animation 2"),
    "special animation 3": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Special animation 3"),
    "damaged special animation 3": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Damaged special animation 3"),
    "special animation 4": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Special animation 4"),
    "damaged special animation 4": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Damaged special animation 4"),
    "super animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Super animation"),
    "damaged super animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Damaged super animation"),
    "super animation 2": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Super animation 2"),
    "damaged super animation 2": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Damaged super animation 2"),
    "super animation 3": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Super animation 3"),
    "damaged super animation 3": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Damaged super animation 3"),
    "super animation 4": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Super animation 4"),
    "damaged super animation 4": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Damaged super animation 4"),
    "super low-power animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Super low-power animation"),
    "damaged super low-power animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Damaged super low-power animation"),
    "trailer": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Trailer"),
    "trailer animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Trailer animation"),
    "damaged under-door animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Damaged under-door animation"),
    "damaged under-roof door animation": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Damaged under-roof door animation"),
    "active animation first pass": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Active animation first pass"),
    "active animation loop": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Active animation loop"),
    "damaged active animation first pass": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Damaged active animation first pass"),
    "damaged active animation loop": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Damaged active animation loop"),
    "animactive": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Active"),
    "animaux1": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Aux 1"),
    "animaux2": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Aux 2"),
    "animidle": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Idle"),
    "building intact": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Building intact"),
    "building damaged": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Building damaged"),
    "building base intact": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Building base intact"),
    "building base damaged": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Building base damaged"),
    "building buildup": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Building buildup"),
    "building rubble": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Building rubble"),
    "unused extra damage": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Unused extra damage"),
    "carry": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Carry"),
    "cheer": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Cheer"),
    "crawl": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Crawl"),
    "deploy": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Deploy"),
    "deployed": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Deployed"),
    "deployedfire": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Deployed fire"),
    "deployedidle": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Deployed idle"),
    "die1": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Death 1"),
    "die2": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Death 2"),
    "die3": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Death 3"),
    "die4": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Death 4"),
    "die5": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Death 5"),
    "down": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Down"),
    "fire": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Fire"),
    "firefly": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Air fire"),
    "fireprone": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Prone fire"),
    "fireup": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Rise fire"),
    "first pass": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "First pass"),
    "fly": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Fly"),
    "guard": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Guard"),
    "hover": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Hover"),
    "idle1": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Idle 1"),
    "idle2": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Idle 2"),
    "loop": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Loop"),
    "panic": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Panic"),
    "paradrop": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Parachute"),
    "particle state": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Particle state"),
    "prone": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Prone"),
    "projectile loop": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Projectile loop"),
    "ready": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Ready"),
    "secondaryfire": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Alt. fire"),
    "secondaryprone": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Alt. prone fire"),
    "shovel": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Dig"),
    "stand": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Stand"),
    "swim": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Swim"),
    "tread": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Tread"),
    "tumble": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Tumble"),
    "undeploy": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Undeploy"),
    "up": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Rise"),
    "walk": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Walk"),
    "wetattack": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Wet attack"),
    "wetdie1": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Wet death 1"),
    "wetdie2": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Wet death 2"),
    "wetidle1": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Wet idle 1"),
    "wetidle2": lambda: QCoreApplication.translate("ShpFrameSegmentsDialog", "Wet idle 2"),
}


def _segment_text(source: str) -> str:
    translatable_source = _SEGMENT_CONTROL_TEXTS.get(source, source)
    return QCoreApplication.translate(
        "ShpFrameSegmentsDialog",
        translatable_source,
    )


def _format_frame_ranges(frame_numbers: tuple[int, ...]) -> str:
    if not frame_numbers:
        return ""
    ranges: list[tuple[int, int]] = []
    start = previous = frame_numbers[0]
    for frame_number in frame_numbers[1:]:
        if frame_number == previous + 1:
            previous = frame_number
            continue
        ranges.append((start, previous))
        start = previous = frame_number
    ranges.append((start, previous))
    return ", ".join(
        str(start) if start == end else f"{start}-{end}"
        for start, end in ranges
    )


def _center_tree_cell_widget(widget: QWidget, parent: QWidget) -> QWidget:
    cell = QWidget(parent)
    cell_layout = QVBoxLayout(cell)
    cell_layout.setContentsMargins(0, 0, 0, 0)
    cell_layout.setSpacing(0)
    cell_layout.addWidget(widget, 0, Qt.AlignmentFlag.AlignCenter)
    return cell


# @arch mix-browser.shp-segment-tree-check-delegate component | en: Styles checkable segment rows, draws muted frame ranges, and supplies source and range tooltips | zh: 为分段树统一勾选样式、绘制置灰的帧范围，并提供来源与范围提示
class _ShpSegmentTreeCheckDelegate(CheckableItemDelegate):
    _MINIMUM_ROW_HEIGHT = 30
    _OPENING_ROW_HEIGHT = 48

    @staticmethod
    def _is_checkable(index: QModelIndex) -> bool:
        return (
            index.column() == 0
            and bool(index.flags() & Qt.ItemFlag.ItemIsUserCheckable)
        )

    def sizeHint(self, option, index: QModelIndex):
        size = super().sizeHint(option, index)
        minimum_height = (
            self._OPENING_ROW_HEIGHT
            if index.data(_SEGMENT_NODE_TYPE_ROLE) in {
                _SINGLE_SEGMENT_NODE,
                _OPENING_NODE,
            }
            else self._MINIMUM_ROW_HEIGHT
        )
        size.setHeight(max(size.height(), minimum_height))
        return size

    def tooltip_at_position(
        self,
        index: QModelIndex,
        _position: QPoint,
    ) -> str:
        if index.column() != 0:
            return ""
        source = index.data(_SEGMENT_SOURCE_TOOLTIP_ROLE)
        frame_range = index.data(_SEGMENT_FRAME_RANGE_ROLE)
        return "\n".join(
            str(value)
            for value in (source, frame_range)
            if value
        )

    def paint(self, painter, option, index: QModelIndex) -> None:
        super().paint(painter, option, index)
        if (
            index.column() != 0
            or index.data(_SEGMENT_NODE_TYPE_ROLE) not in {
                _SINGLE_SEGMENT_NODE,
                _OPENING_NODE,
            }
        ):
            return
        frame_range = index.data(_SEGMENT_FRAME_RANGE_ROLE)
        if not frame_range:
            return

        item_option = QStyleOptionViewItem(option)
        self.initStyleOption(item_option, index)
        widget = item_option.widget
        style = widget.style() if widget is not None else None
        check_rect = (
            style.subElementRect(
                QStyle.SubElement.SE_ItemViewItemCheckIndicator,
                item_option,
                widget,
            )
            if style is not None
            else QRect()
        )
        text_left = check_rect.right() + 6 if not check_rect.isEmpty() else (
            item_option.rect.left() + 26
        )
        text_right = item_option.rect.right() - 4
        text_width = max(0, text_right - text_left + 1)
        metrics = QFontMetrics(item_option.font)
        secondary_text = metrics.elidedText(
            str(frame_range),
            Qt.TextElideMode.ElideRight,
            text_width,
        )

        painter.save()
        painter.setFont(item_option.font)
        painter.setPen(
            item_option.palette.color(QPalette.ColorRole.PlaceholderText)
        )
        painter.drawText(
            QPoint(text_left, item_option.rect.bottom() - 4),
            secondary_text,
        )
        painter.restore()

    def editorEvent(self, event, model, option, index: QModelIndex) -> bool:
        if (
            index.column() == 0
            and index.flags() & Qt.ItemFlag.ItemIsUserCheckable
            and event.type() == QEvent.Type.MouseButtonRelease
            and event.button() == Qt.MouseButton.LeftButton
            and option.rect.contains(event.position().toPoint())
        ):
            item_option = QStyleOptionViewItem(option)
            self.initStyleOption(item_option, index)
            widget = item_option.widget
            style = widget.style() if widget is not None else None
            check_rect = (
                style.subElementRect(
                    QStyle.SubElement.SE_ItemViewItemCheckIndicator,
                    item_option,
                    widget,
                )
                if style is not None
                else QRect()
            )
            if not check_rect.contains(event.position().toPoint()):
                checked = (
                    index.data(Qt.ItemDataRole.CheckStateRole)
                    == Qt.CheckState.Checked
                )
                return model.setData(
                    index,
                    (
                        Qt.CheckState.Unchecked
                        if checked
                        else Qt.CheckState.Checked
                    ),
                    Qt.ItemDataRole.CheckStateRole,
                )
        return QStyledItemDelegate.editorEvent(
            self,
            event,
            model,
            option,
            index,
        )


# @arch mix-browser.shp-facing-selection-combo component | en: Shows SHP facing choices in a shared-style combo and drag-checkable popup list | zh: 通过统一样式下拉框与可拖动勾选列表呈现 SHP 朝向
class FacingSelectionCombo(RoundedComboBox):
    selectionChanged = Signal()
    bulkAllRequested = Signal()
    bulkClearRequested = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._facing_options: tuple[int, ...] = ()
        self._selected_facings: tuple[int, ...] = ()
        self._multi_select_enabled = False
        self._all_facings_selected = True
        self._custom_state = False
        self._aggregate_all_state: bool | None = None
        self._summary_text = ""
        self._wheel_changes_disabled = False
        self._global_wheel_navigation = False
        self._wheel_anchor_set = False
        self._wheel_anchor_data: object = None

    def set_wheel_changes_disabled(self, disabled: bool) -> None:
        self._wheel_changes_disabled = bool(disabled)
        super().set_wheel_changes_disabled(disabled)

    def set_global_wheel_navigation(self, enabled: bool) -> None:
        self._global_wheel_navigation = bool(enabled)

    def set_wheel_anchor(self, data: object) -> None:
        self._wheel_anchor_data = data
        self._wheel_anchor_set = True

    @property
    def has_wheel_anchor(self) -> bool:
        return self._wheel_anchor_set

    def wheelEvent(self, event) -> None:
        if (
            not self._wheel_changes_disabled
            and self._global_wheel_navigation
            and not self._multi_select_enabled
            and self._custom_state
            and self._wheel_anchor_set
        ):
            anchor_index = self.findData(self._wheel_anchor_data)
            if anchor_index >= 0:
                blocker = QSignalBlocker(self)
                self.setCurrentIndex(anchor_index)
                del blocker
        super().wheelEvent(event)

    @property
    def all_facings_selected(self) -> bool:
        if self._aggregate_all_state is not None:
            return self._aggregate_all_state
        return self._all_facings_selected

    @property
    def facing_options(self) -> tuple[int, ...]:
        return self._facing_options

    @property
    def selected_facing_indices(self) -> tuple[int, ...]:
        if self._multi_select_enabled:
            return self._selected_facings
        data = self.currentData()
        if data is None or data in (_CUSTOM_FACING, _NO_FACINGS):
            return ()
        return (int(data),)

    def selection_value(self) -> tuple[int, ...] | None:
        if not self._multi_select_enabled:
            data = self.currentData()
            if data is None:
                return None
            if data == _CUSTOM_FACING:
                return None
            if data == _NO_FACINGS:
                return ()
            return (int(data),)
        if self.all_facings_selected:
            return None
        return self._selected_facings

    def update_multiselect_state(
        self,
        selection: tuple[int, ...] | None,
        *,
        custom_state: bool,
        all_facings_state: bool | None = None,
    ) -> None:
        selected = set(self._facing_options if selection is None else selection)
        self._selected_facings = tuple(
            facing
            for facing in self._facing_options
            if facing in selected
        )
        self._all_facings_selected = (
            selection is None
            or bool(self._facing_options)
            and set(self._selected_facings) == set(self._facing_options)
        )
        self._aggregate_all_state = all_facings_state
        self._custom_state = custom_state
        self._summary_text = self._format_summary()
        self.update()

    def currentText(self) -> str:
        if self._multi_select_enabled:
            return self._summary_text
        return super().currentText()

    def configure(
        self,
        facing_options: tuple[int, ...],
        selection: tuple[int, ...] | None,
        *,
        multi_select: bool,
        allow_custom_state: bool = False,
        custom_state: bool = False,
        all_facings_state: bool | None = None,
        width_facing_options: tuple[int, ...] | None = None,
    ) -> None:
        blocker = QSignalBlocker(self)
        self._facing_options = facing_options
        self._multi_select_enabled = multi_select
        self._aggregate_all_state = all_facings_state
        self._custom_state = custom_state
        self.clear()

        if multi_select:
            selected_options = set(selection or ())
            self._selected_facings = (
                facing_options
                if selection is None
                else tuple(
                    facing
                    for facing in facing_options
                    if facing in selected_options
                )
            )
            self._all_facings_selected = (
                selection is None
                or bool(facing_options)
                and set(self._selected_facings) == set(facing_options)
            )
            for facing in facing_options:
                self.addItem(
                    _segment_text("Facing {0}").format(facing + 1),
                    facing,
                )
            if self.count():
                current = self.findData(
                    self._selected_facings[0]
                    if self._selected_facings
                    else facing_options[0]
                )
                self.setCurrentIndex(max(0, current))
            self._summary_text = self._format_summary()
        else:
            self._selected_facings = ()
            self._all_facings_selected = selection is None
            self.addItem(_segment_text("All facings"), None)
            for facing in facing_options:
                self.addItem(
                    _segment_text("Facing {0}").format(facing + 1),
                    facing,
                )
            if allow_custom_state:
                self.addItem(_segment_text("Custom"), _CUSTOM_FACING)
                custom_index = self.count() - 1
                model = self.model()
                item = getattr(model, "item", lambda *_args: None)(
                    custom_index,
                    self.modelColumn(),
                )
                if item is not None:
                    item.setEnabled(False)
            if selection == ():
                self.addItem(_segment_text("No facings"), _NO_FACINGS)
                no_facings_index = self.count() - 1
                model = self.model()
                item = getattr(model, "item", lambda *_args: None)(
                    no_facings_index,
                    self.modelColumn(),
                )
                if item is not None:
                    item.setEnabled(False)

            if custom_state and allow_custom_state:
                selected_data: object = _CUSTOM_FACING
            elif selection == ():
                selected_data = _NO_FACINGS
            elif selection is None or (
                facing_options
                and set(selection) == set(facing_options)
            ):
                selected_data = None
            elif selection:
                selected_data = selection[0]
            else:
                selected_data = None
            selected_index = self.findData(selected_data)
            self.setCurrentIndex(max(0, selected_index))
            self._summary_text = self.currentText()

        width_options = (
            facing_options
            if width_facing_options is None
            else width_facing_options
        )
        width_candidates = [
            _segment_text("All facings"),
            _segment_text("Custom"),
            _segment_text("No facings"),
            _segment_text("{0} facings").format(max(1, len(width_options))),
        ]
        width_candidates.extend(
            _segment_text("Facing {0}").format(facing + 1)
            for facing in width_options
        )
        set_popup_combo_width(self, width_candidates)
        del blocker
        self.update()

    def paintEvent(self, event) -> None:
        if not self._multi_select_enabled:
            super().paintEvent(event)
            return
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        option.currentText = self._summary_text
        option.currentText = self.fontMetrics().elidedText(
            option.currentText,
            Qt.TextElideMode.ElideRight,
            popup_combo_label_text_width(self),
        )
        painter = QStylePainter(self)
        painter.drawComplexControl(
            QStyle.ComplexControl.CC_ComboBox,
            option,
        )
        painter.drawControl(
            QStyle.ControlElement.CE_ComboBoxLabel,
            option,
        )

    def showPopup(self) -> None:
        if not self._multi_select_enabled:
            super().showPopup()
            return
        if consume_pending_popup_toggle(self):
            return
        if self._popup_menu is not None and self._popup_menu.isVisible():
            self._popup_menu.close()
            return

        self._open_multi_popup()

    def _open_multi_popup(self) -> None:
        menu = RoundedMenu(parent=self)
        self._popup_menu = menu
        bind_popup_menu_toggle(self, menu)
        content = QWidget(menu)
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(8, 8, 8, 8)
        content_layout.setSpacing(6)

        actions = QWidget(content)
        actions_layout = QHBoxLayout(actions)
        actions_layout.setContentsMargins(0, 0, 0, 0)
        actions_layout.setSpacing(6)
        all_button = QPushButton(
            _segment_text("All facings"),
            actions,
        )
        clear_button = QPushButton(_segment_text("Clear"), actions)
        for button in (all_button, clear_button):
            configure_bulk_selection_button(
                button,
                dialog_role=QDialogButtonBox.ButtonRole.ActionRole,
            )
            button.setAutoDefault(False)
        button_width = max(
            all_button.sizeHint().width(),
            clear_button.sizeHint().width(),
        )
        for button in (all_button, clear_button):
            button.setFixedWidth(button_width)
        actions_layout.addWidget(all_button)
        actions_layout.addWidget(clear_button)
        content_layout.addWidget(actions)

        facing_list = QListWidget(content)
        facing_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        facing_list.setVerticalScrollMode(
            QListWidget.ScrollMode.ScrollPerPixel
        )
        configure_checkable_selection(facing_list)
        install_shape_aware_scrollbars(facing_list)
        selected = set(self._selected_facings)
        if self.all_facings_selected:
            selected = set(self._facing_options)
        for facing in self._facing_options:
            item = QListWidgetItem(
                _segment_text("Facing {0}").format(facing + 1),
                facing_list,
            )
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setData(Qt.ItemDataRole.UserRole, facing)
            item.setCheckState(
                Qt.CheckState.Checked
                if facing in selected
                else Qt.CheckState.Unchecked
            )
        row_height = max(24, facing_list.sizeHintForRow(0))
        facing_list.setFixedHeight(
            min(300, max(row_height, row_height * len(self._facing_options) + 4))
            if self._facing_options
            else 0
        )
        facing_list.setVisible(bool(self._facing_options))
        content_layout.addWidget(facing_list)
        content_width = max(
            self.width(),
            2 * button_width + actions_layout.spacing(),
        )
        content.setFixedWidth(content_width + 16)
        facing_list.setFixedWidth(content_width)
        def refresh_bulk_buttons() -> None:
            checked_count = sum(
                facing_list.item(row).checkState()
                == Qt.CheckState.Checked
                for row in range(facing_list.count())
            )
            all_button.setEnabled(
                not self.all_facings_selected or self._custom_state
            )
            clear_button.setEnabled(
                bool(checked_count)
                or self.all_facings_selected
                or self._custom_state
            )

        def set_all_facings() -> None:
            self._set_popup_facings(
                facing_list,
                self._facing_options,
                all_facings=True,
            )
            refresh_bulk_buttons()

        def clear_facings() -> None:
            self._set_popup_facings(facing_list, ())
            refresh_bulk_buttons()

        all_button.clicked.connect(set_all_facings)
        clear_button.clicked.connect(clear_facings)
        facing_list.itemChanged.connect(
            lambda _item, active_list=facing_list: (
                self._sync_popup_facings(active_list),
                refresh_bulk_buttons(),
            )
        )
        refresh_bulk_buttons()
        widget_action = QWidgetAction(menu)
        widget_action.setDefaultWidget(content)
        menu.addAction(widget_action)
        menu.aboutToHide.connect(
            lambda active_menu=menu: self._clear_popup_menu(active_menu)
        )
        anchor = QRect(self.mapToGlobal(self.rect().topLeft()), self.size())
        menu.fit_width_to_contents(
            content.sizeHint().width() + 2 * RoundedMenu.PANEL_INSET,
            anchor,
            content_width=content.sizeHint().width()
            + 2 * RoundedMenu.PANEL_INSET,
        )
        position = self.mapToGlobal(
            QPoint(
                -RoundedMenu.PANEL_INSET,
                self.height() + 3 - RoundedMenu.PANEL_INSET,
            )
        )
        menu.popup(position)

    def hidePopup(self) -> None:
        if self._popup_menu is not None:
            self._popup_menu.close()
            return
        super().hidePopup()

    def _format_summary(self) -> str:
        if self._custom_state:
            return _segment_text("Custom")
        if self.all_facings_selected:
            return _segment_text("All facings")
        if len(self._selected_facings) == 1:
            return _segment_text("Facing {0}").format(
                self._selected_facings[0] + 1
            )
        if self._selected_facings:
            return _segment_text("{0} facings").format(
                len(self._selected_facings)
            )
        return _segment_text("No facings")

    def _set_multiselect_facings(
        self,
        selected_facings: tuple[int, ...],
        *,
        all_facings: bool = False,
    ) -> None:
        selected = set(selected_facings)
        self._selected_facings = tuple(
            facing_index
            for facing_index in self._facing_options
            if facing_index in selected
        )
        self._all_facings_selected = (
            all_facings
            or bool(self._facing_options)
            and set(self._selected_facings) == set(self._facing_options)
        )
        if self._aggregate_all_state is not None:
            self._aggregate_all_state = False
        self._custom_state = False
        self._summary_text = self._format_summary()
        self.update()
        self.selectionChanged.emit()

    def _sync_popup_facings(self, facing_list: QListWidget) -> None:
        selected = tuple(
            int(facing_list.item(row).data(Qt.ItemDataRole.UserRole))
            for row in range(facing_list.count())
            if facing_list.item(row).checkState() == Qt.CheckState.Checked
        )
        self._set_multiselect_facings(selected)

    def _set_popup_facings(
        self,
        facing_list: QListWidget,
        selected_facings: tuple[int, ...],
        *,
        all_facings: bool = False,
    ) -> None:
        selected = set(selected_facings)
        facing_list.blockSignals(True)
        for row in range(facing_list.count()):
            item = facing_list.item(row)
            item.setCheckState(
                Qt.CheckState.Checked
                if item.data(Qt.ItemDataRole.UserRole) in selected
                else Qt.CheckState.Unchecked
            )
        facing_list.blockSignals(False)
        if self._aggregate_all_state is not None:
            self._selected_facings = tuple(
                facing
                for facing in self._facing_options
                if facing in selected
            )
            self._all_facings_selected = (
                bool(self._facing_options)
                and set(self._selected_facings) == set(self._facing_options)
            )
            self._custom_state = False
            self._aggregate_all_state = all_facings
            self._summary_text = self._format_summary()
            self.update()
            if all_facings:
                self.bulkAllRequested.emit()
            elif not selected_facings:
                self.bulkClearRequested.emit()
            return
        self._set_multiselect_facings(
            selected_facings,
            all_facings=all_facings,
        )


# @arch mix-browser.shp-frame-segments-dialog component | en: Shows Rules/Art-derived SHP segments and controls preview playback or export frame selection | zh: 展示从 Rules/Art 解析的 SHP 分段，并控制预览播放或导出帧选择
class ShpFrameSegmentsDialog(ApplicationDialog):
    dropdown_wheel_preference_changed = Signal(bool)
    presets_exempt_from_multi_select_preference_changed = Signal(bool)

    def __init__(
        self,
        parent: QWidget,
        *,
        selection_changed: Callable[
            [tuple[ShpFrameSegmentSelection, ...], bool], None
        ],
        jump_requested: Callable[[int], bool],
        disable_dropdown_wheel: bool = False,
        presets_exempt_from_multi_select: bool = True,
        export_filter_mode: bool = False,
        export_filter_changed: Callable[[tuple[int, ...]], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("SHP Frame Segments"))
        self.setModal(False)
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.setMinimumSize(485, 320)
        self.resize(500, 470)
        self._selection_changed = selection_changed
        self._jump_requested = jump_requested
        self._total_frame_count = 0
        self._segment_rows: list[
            tuple[
                ShpFrameSegment,
                QTreeWidgetItem,
                FacingSelectionCombo,
                QLabel,
                QPushButton,
            ]
        ] = []
        self._opening_rows: dict[
            ShpFrameSegment,
            list[
                tuple[
                    tuple[
                        tuple[ShpFrameSegment, ShpFrameSegmentOpening],
                        ...,
                    ],
                    QTreeWidgetItem,
                    QLabel,
                    QPushButton,
                    FacingSelectionCombo,
                ]
            ],
        ] = {}
        self._last_segment_check_states: dict[int, Qt.CheckState] = {}
        self._frame_numbers_by_item: dict[
            int,
            tuple[QTreeWidgetItem, frozenset[int]],
        ] = {}
        self._frame_base_foregrounds: dict[int, QBrush] = {}
        self._frame_base_fonts: dict[int, QFont] = {}
        self._current_frame_number: int | None = None
        self._current_frame_highlight_items: dict[int, QTreeWidgetItem] = {}
        self._frame_range_group_items: dict[
            tuple[tuple[int, ...], ...],
            QTreeWidgetItem,
        ] = {}
        self._frame_range_group_by_segment: dict[
            ShpFrameSegment,
            QTreeWidgetItem,
        ] = {}
        self._facing_by_segment: dict[
            ShpFrameSegment,
            tuple[int, ...] | None,
        ] = {}
        self._facing_by_opening: dict[
            tuple[ShpFrameSegment, ShpFrameSegmentOpening],
            tuple[int, ...] | None,
        ] = {}
        self._preset_ids_by_source: dict[
            tuple[ShpFrameSegment, ShpFrameSegmentOpening | None],
            set[str],
        ] = {}
        self._cycle_preset_facings: dict[
            str,
            tuple[int, ...] | None,
        ] = {}
        self._cycle_presets: tuple[ShpGameCyclePreset, ...] = ()
        self._cycle_preset_actions: dict[
            str,
            tuple[object, dict[object, object]],
        ] = {}
        self._cycle_status_message = ""
        self._cycle_status_kind = "info"
        self._cycle_hover_status_message = ""
        self._facing_multiselect_enabled = False
        self._disable_dropdown_wheel = bool(disable_dropdown_wheel)
        self._presets_exempt_from_multi_select = bool(
            presets_exempt_from_multi_select
        )
        self._last_selected_segment: ShpFrameSegment | None = None
        self._object_name = ""
        self._export_filter_mode = bool(export_filter_mode)
        self._export_filter_changed = export_filter_changed
        self._export_frame_filter: set[int] = set()
        self._export_explicit_check_states: dict[int, Qt.CheckState] | None = None
        self._publishing_export_filter = False
        self._other_export_frames: set[int] = set()
        self._other_preview_frames: set[int] = set()
        self._excluded_empty_frame_numbers: set[int] = set()
        self._combine_shadow_frames = False
        self._multiple_selection_enabled = self._export_filter_mode

        layout = QVBoxLayout(self)
        if self._export_filter_mode:
            intro_text = self.tr(
                "Select segments to set the export frame filter. Partial checks mean some frames from a segment are included."
            )
        else:
            intro_text = self.tr(
                "Select segments to filter preview frames. Once filtering starts, only checked segments and the Other option are included. Choose each segment's facing on the right."
            )
        intro = QLabel(intro_text, self)
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self._empty_message = InlineMessageFrame(self)
        self._empty_message.set_message(
            self.tr(
                "No frame segments were identified from the current Rules/Art cache."
            )
        )
        layout.addWidget(self._empty_message)

        self._segment_tree = QTreeWidget(self)
        self._segment_tree.setColumnCount(4)
        self._segment_tree.setHeaderHidden(True)
        self._segment_tree.setIndentation(12)
        self._segment_tree.setUniformRowHeights(False)
        self._segment_tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        self._segment_tree.setVerticalScrollMode(
            QTreeWidget.ScrollMode.ScrollPerPixel
        )
        self._segment_tree.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOn
        )
        self._segment_tree.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self._segment_tree.setSelectionMode(
            QTreeWidget.SelectionMode.NoSelection
        )
        header = self._segment_tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self._segment_tree.setColumnHidden(1, True)
        self._segment_tree.setColumnWidth(2, 54)
        self._segment_tree.setColumnWidth(3, 104)
        self._segment_tree.itemChanged.connect(
            self._on_segment_tree_item_changed
        )
        configure_checkable_selection(
            self._segment_tree,
            delegate=_ShpSegmentTreeCheckDelegate(self._segment_tree),
        )
        install_checkable_item_drag(
            self._segment_tree,
            row_wide=True,
            checkable_column=0,
        )
        self._controls_widget = QWidget(self)
        header_layout = QHBoxLayout(self._controls_widget)
        header_layout.setContentsMargins(0, 0, 0, 2)
        header_layout.setSpacing(8)
        self._multiple_selection_checkbox = QCheckBox(
            self.tr("Multi-select"),
            self._controls_widget,
        )
        self._multiple_selection_checkbox.setChecked(
            self._export_filter_mode
        )
        self._multiple_selection_checkbox.setToolTip(
            self.tr("Allow selecting more than one segment.")
        )
        self._multiple_selection_checkbox.setAccessibleDescription(
            self.tr(
                "When checked, more than one segment can be selected."
            )
        )
        self._multiple_selection_checkbox.toggled.connect(
            self._on_multiple_selection_toggled
        )
        header_layout.addWidget(self._multiple_selection_checkbox)
        self._status = InlineMessageFrame(self)
        self._facing_multiselect_checkbox = QCheckBox(
            self.tr("Segment facing multi-select"),
            self._controls_widget,
        )
        self._facing_multiselect_checkbox.setToolTip(
            self.tr(
                "Allow selecting multiple facings for each segment or opening."
            )
        )
        self._facing_multiselect_checkbox.setAccessibleDescription(
            self.tr(
                "When checked, each segment and opening's facing dropdown allows multiple selections."
            )
        )
        self._facing_multiselect_checkbox.toggled.connect(
            self._on_facing_multiselect_toggled
        )
        header_layout.addWidget(self._facing_multiselect_checkbox)
        self._global_facing_combo = FacingSelectionCombo(self._controls_widget)
        self._global_facing_combo.set_global_wheel_navigation(True)
        self._global_facing_combo.setFixedHeight(30)
        self._global_facing_combo.set_wheel_changes_disabled(
            self._disable_dropdown_wheel
        )
        self._global_facing_combo.setAccessibleName(
            self.tr("Checked-segment facing")
        )
        self._global_facing_combo.setToolTip(
            self.tr(
                "Set facings for checked, adjustable items. Custom indicates that their facing selections differ."
            )
        )
        self._global_facing_combo.currentIndexChanged.connect(
            self._on_global_facing_changed
        )
        self._global_facing_combo.selectionChanged.connect(
            self._on_global_multifacing_changed
        )
        self._global_facing_combo.bulkAllRequested.connect(
            self._on_global_all_facings_requested
        )
        self._global_facing_combo.bulkClearRequested.connect(
            self._on_global_clear_facings_requested
        )
        header_layout.addWidget(self._global_facing_combo)
        layout.addWidget(self._controls_widget)
        install_shape_aware_scrollbars(self._segment_tree)
        layout.addWidget(self._segment_tree, 1)
        self._other_row = QWidget(self)
        other_layout = QHBoxLayout(self._other_row)
        other_layout.setContentsMargins(
            self._segment_tree.frameWidth()
            + self._segment_tree.indentation(),
            0,
            0,
            0,
        )
        other_layout.setSpacing(8)
        self._other_frame_container = QFrame(self._other_row)
        self._other_frame_container.setObjectName(
            "otherFrameCheckContainer"
        )
        self._other_frame_container.setSizePolicy(
            QSizePolicy.Policy.Maximum,
            QSizePolicy.Policy.Fixed,
        )
        self._other_frame_container.setStyleSheet(
            """
            QFrame#otherFrameCheckContainer {
                border: 1px solid palette(mid);
                border-radius: 3px;
                background: transparent;
            }
            """
        )
        other_checkbox_layout = QHBoxLayout(self._other_frame_container)
        other_checkbox_layout.setContentsMargins(6, 2, 6, 2)
        other_checkbox_layout.setSpacing(0)
        self._other_frame_checkbox = QCheckBox(
            self.tr("Other ({0} frames)").format(0),
            self._other_frame_container,
        )
        self._other_frame_checkbox.setTristate(self._export_filter_mode)
        self._other_frame_checkbox.setSizePolicy(
            QSizePolicy.Policy.Fixed,
            QSizePolicy.Policy.Preferred,
        )
        self._other_frame_checkbox.setToolTip(
            self.tr("Frames not covered by any identified segment.")
        )
        self._other_frame_checkbox.checkStateChanged.connect(
            self._on_other_selection_changed
        )
        other_checkbox_layout.addWidget(self._other_frame_checkbox)
        other_layout.addWidget(self._other_frame_container)
        other_layout.addStretch(1)
        self._presets_exempt_checkbox = QCheckBox(
            self.tr("Presets do not count as multi-select"),
            self._other_row,
        )
        self._presets_exempt_checkbox.setToolTip(
            self.tr(
                "When unchecked, applying a preset also enables multi-select."
            )
        )
        self._presets_exempt_checkbox.setChecked(
            self._presets_exempt_from_multi_select
        )
        self._presets_exempt_checkbox.toggled.connect(
            self._on_presets_exempt_from_multi_select_toggled
        )
        other_layout.addWidget(self._presets_exempt_checkbox)
        self._cycle_preset_button = QToolButton(self._other_row)
        self._cycle_preset_button.setText(self.tr("Presets"))
        self._cycle_preset_button.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextOnly
        )
        self._cycle_preset_button.setPopupMode(
            QToolButton.ToolButtonPopupMode.InstantPopup
        )
        self._cycle_preset_button.setAccessibleName(
            self.tr("Playback presets")
        )
        self._cycle_preset_button.setToolTip(
            self.tr(
                "Select a recognized action and resting-frame pairing, then choose its facing."
            )
        )
        other_layout.addWidget(self._cycle_preset_button)
        layout.addWidget(self._other_row)
        self._other_row.setVisible(True)
        self._other_frame_checkbox.setVisible(True)
        configure_checkable_widget_list_selection(
            self._other_row,
            checkboxes=lambda: (self._other_frame_checkbox,),
            enabled=lambda: True,
        )
        self._cycle_preset_button.setVisible(True)

        footer = QHBoxLayout()
        self._select_all_button = QPushButton(self.tr("Select all"), self)
        configure_dialog_button(
            self._select_all_button,
            QDialogButtonBox.ButtonRole.ActionRole,
        )
        self._select_all_button.clicked.connect(self._select_all)
        footer.addWidget(self._select_all_button)
        self._clear_button = QPushButton(self.tr("Clear selection"), self)
        configure_dialog_button(
            self._clear_button,
            QDialogButtonBox.ButtonRole.ActionRole,
        )
        self._clear_button.clicked.connect(self._clear_selection)
        footer.addWidget(self._clear_button)
        footer.addStretch(1)
        self._disable_dropdown_wheel_checkbox = QCheckBox(
            self.tr("Disable combo-box wheel changes"),
            self,
        )
        self._disable_dropdown_wheel_checkbox.setToolTip(
            self.tr(
                "Prevent the mouse wheel from changing combo-box values in this window."
            )
        )
        self._disable_dropdown_wheel_checkbox.setChecked(
            self._disable_dropdown_wheel
        )
        self._disable_dropdown_wheel_checkbox.toggled.connect(
            self._on_disable_dropdown_wheel_toggled
        )
        footer.addWidget(self._disable_dropdown_wheel_checkbox)
        self._buttons = ApplicationDialogButtonBox(
            QDialogButtonBox.StandardButton.Close,
            Qt.Orientation.Horizontal,
            self,
        )
        self._buttons.rejected.connect(self.close)
        layout.addLayout(footer)
        status_footer = QHBoxLayout()
        status_footer.addWidget(self._status, 1)
        status_footer.addWidget(self._buttons)
        layout.addLayout(status_footer)

    def set_object_name(self, object_name: str) -> None:
        self._object_name = str(object_name).strip()
        title = self.tr("SHP Frame Segments")
        if self._object_name:
            title = self.tr("{0} | {1}").format(title, self._object_name)
        self.setWindowTitle(title)

    def position_left_of(self, anchor: QWidget, *, gap: int = 12) -> None:
        """Place this dialog beside the preview surface without covering it."""
        if not isinstance(anchor, QWidget):
            return
        anchor_rect = QRect(
            anchor.mapToGlobal(QPoint(0, 0)),
            anchor.size(),
        )
        screen = QApplication.screenAt(anchor_rect.center())
        if screen is None:
            screen = QApplication.primaryScreen()
        if screen is None:
            return

        available = screen.availableGeometry().adjusted(8, 8, -8, -8)
        dialog_size = self.frameGeometry().size()
        if dialog_size.isEmpty():
            dialog_size = self.sizeHint()
        x = anchor_rect.left() - dialog_size.width() - gap
        y = anchor_rect.top() + (anchor_rect.height() - dialog_size.height()) // 2
        x = min(
            max(available.left(), x),
            available.right() - dialog_size.width() + 1,
        )
        y = min(
            max(available.top(), y),
            available.bottom() - dialog_size.height() + 1,
        )
        self.move(x, y)

    def set_disable_dropdown_wheel(self, disabled: bool) -> None:
        self._disable_dropdown_wheel = bool(disabled)
        blocker = QSignalBlocker(self._disable_dropdown_wheel_checkbox)
        self._disable_dropdown_wheel_checkbox.setChecked(
            self._disable_dropdown_wheel
        )
        del blocker
        combos = [self._global_facing_combo]
        combos.extend(
            combo for _segment, _checkbox, combo, *_rest in self._segment_rows
        )
        combos.extend(
            opening_combo
            for opening_rows in self._opening_rows.values()
            for _group, _item, _label, _button, opening_combo in opening_rows
        )
        for combo in combos:
            combo.set_wheel_changes_disabled(self._disable_dropdown_wheel)

    def set_combine_shadow_frames(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._combine_shadow_frames:
            return
        self._combine_shadow_frames = enabled
        for segment, item, combo, label, button in self._segment_rows:
            self._update_row_frames(
                segment,
                self._total_frame_count,
                combo,
                item,
                label,
                button,
            )
        for group_item in self._frame_range_group_items.values():
            self._update_frame_range_group_label(group_item)
        self._rebuild_other_export_frames()
        self._refresh_export_checkbox_states()
        if not self._export_filter_mode:
            self._refresh_preview_frame_ranges()

    def set_excluded_empty_frame_numbers(
        self,
        frame_numbers: tuple[int, ...],
    ) -> None:
        output_frame_count = self._segment_output_frame_count()
        normalized = {
            int(frame_number)
            for frame_number in frame_numbers
            if 1 <= int(frame_number) <= output_frame_count
        }
        if normalized == self._excluded_empty_frame_numbers:
            return
        self._excluded_empty_frame_numbers = normalized
        self._rebuild_other_export_frames()
        self._refresh_export_checkbox_states()

    def refresh_preview_selection(self) -> None:
        if not self._export_filter_mode:
            self._notify_selection_changed()

    def set_presets_exempt_from_multi_select(self, enabled: bool) -> None:
        self._presets_exempt_from_multi_select = bool(enabled)
        blocker = QSignalBlocker(self._presets_exempt_checkbox)
        self._presets_exempt_checkbox.setChecked(
            self._presets_exempt_from_multi_select
        )
        del blocker

    def _on_presets_exempt_from_multi_select_toggled(
        self,
        enabled: bool,
    ) -> None:
        self.set_presets_exempt_from_multi_select(enabled)
        self.presets_exempt_from_multi_select_preference_changed.emit(
            bool(enabled)
        )

    def _on_disable_dropdown_wheel_toggled(self, disabled: bool) -> None:
        self.set_disable_dropdown_wheel(disabled)
        self.dropdown_wheel_preference_changed.emit(bool(disabled))

    def set_segments(
        self,
        segments: tuple[ShpFrameSegment, ...],
        total_frame_count: int,
        selected_segments: tuple[ShpFrameSegmentSelection, ...] = (),
    ) -> None:
        self._cycle_status_message = ""
        resolved = tuple(
            segment
            for segment in segments
            if segment.frame_numbers(total_frame_count)
        )
        resolved_set = set(resolved)
        selections = tuple(
            item
            for item in selected_segments
            if item.segment in resolved_set
        )
        self._cycle_presets = shp_game_cycle_presets(
            resolved,
            total_frame_count,
        )
        valid_preset_ids = {
            preset.identifier for preset in self._cycle_presets
        }
        self._cycle_preset_facings = {
            preset_id: facing_indices
            for preset_id, facing_indices in self._cycle_preset_facings.items()
            if preset_id in valid_preset_ids
        }
        active_preset = None
        if not self._multiple_selection_enabled:
            selection_by_source = {
                self._preset_source_key(item.segment, item.opening): item
                for item in selections
            }
            active_preset = next(
                (
                    preset
                    for preset in reversed(self._cycle_presets)
                    if all(
                        (selection := selection_by_source.get(key)) is not None
                        and preset.identifier in selection.playback_preset_ids
                        for key in (
                            self._preset_source_key(
                                preset.action.segment,
                                preset.action.opening,
                            ),
                            self._preset_source_key(
                                preset.resting.segment,
                                preset.resting.opening,
                            ),
                        )
                    )
                ),
                None,
            )
            if active_preset is not None:
                retained_sources = {
                    self._preset_source_key(
                        active_preset.action.segment,
                        active_preset.action.opening,
                    ),
                    self._preset_source_key(
                        active_preset.resting.segment,
                        active_preset.resting.opening,
                    ),
                }
                selections = tuple(
                    item
                    for item in selections
                    if self._preset_source_key(
                        item.segment,
                        item.opening,
                    )
                    in retained_sources
                )
        selected = {
            item.segment: item
            for item in selections
            if item.opening is None
        }
        selected_openings = {
            (item.segment, item.opening)
            for item in selections
            if item.opening is not None
        }
        self._preset_ids_by_source = {}
        for selection in selections:
            if selection.playback_preset_ids:
                self._preset_ids_by_source[
                    (selection.segment, selection.opening)
                ] = set(selection.playback_preset_ids)
        if (
            not self._multiple_selection_enabled
            and active_preset is None
            and len(selected) > 1
        ):
            keep_segment = (
                self._last_selected_segment
                if self._last_selected_segment in selected
                else next(reversed(selected))
            )
            selected = {keep_segment: selected[keep_segment]}
            selected_openings = {
                value
                for value in selected_openings
                if value[0] == keep_segment
            }
        elif (
            not self._multiple_selection_enabled
            and active_preset is None
            and len(selected_openings) > 1
        ):
            selected_openings = {next(reversed(tuple(selected_openings)))}
        self._clear_rows()
        self._segment_rows.clear()
        self._total_frame_count = total_frame_count
        self._facing_by_segment = {
            segment: facing
            for segment, facing in self._facing_by_segment.items()
            if segment in resolved_set
        }
        resolved_opening_keys = {
            (segment, opening)
            for segment in resolved
            for opening in segment.openings
        }
        self._facing_by_opening = {
            opening_key: facing
            for opening_key, facing in self._facing_by_opening.items()
            if opening_key in resolved_opening_keys
        }
        for selection in selections:
            for preset_id in selection.playback_preset_ids:
                self._cycle_preset_facings[preset_id] = (
                    selection.facing_indices
                )
            if (
                selection.segment in resolved_set
                and selection.opening is None
            ):
                self._facing_by_segment[selection.segment] = (
                    selection.facing_indices
                )
            if selection.segment in resolved_set:
                if selection.opening is not None:
                    self._facing_by_opening[
                        (selection.segment, selection.opening)
                    ] = selection.facing_indices
        segments_by_facing_ranges: dict[
            tuple[tuple[int, ...], ...],
            list[ShpFrameSegment],
        ] = {}
        facing_ranges_by_segment: dict[
            ShpFrameSegment,
            tuple[tuple[int, ...], ...],
        ] = {}
        for segment in resolved:
            facing_ranges = tuple(
                self._segment_frame_numbers(segment, (facing,))
                for facing in range(segment.facing_count)
            )
            facing_ranges_by_segment[segment] = facing_ranges
            segments_by_facing_ranges.setdefault(
                facing_ranges,
                [],
            ).append(segment)
        self._empty_message.setVisible(not resolved)
        self._controls_widget.setVisible(bool(resolved))
        self._segment_tree.setVisible(bool(resolved))
        self._refresh_selection_buttons()
        for segment in resolved:
            selected_item = selected.get(segment)
            facing_ranges = facing_ranges_by_segment[segment]
            is_range_grouped = len(
                segments_by_facing_ranges[facing_ranges]
            ) > 1
            range_group_item = (
                self._frame_range_group_items.get(facing_ranges)
                if is_range_grouped
                else None
            )
            if is_range_grouped and range_group_item is None:
                range_group_item = QTreeWidgetItem()
                range_group_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                range_group_item.setData(
                    0,
                    _SEGMENT_NODE_TYPE_ROLE,
                    _FRAME_RANGE_GROUP_NODE,
                )
                range_group_item.setForeground(
                    0,
                    self._segment_tree.palette().color(
                        QPalette.ColorRole.PlaceholderText
                    ),
                )
                self._segment_tree.addTopLevelItem(range_group_item)
                self._frame_range_group_items[facing_ranges] = (
                    range_group_item
                )
            if range_group_item is not None:
                self._frame_range_group_by_segment[segment] = (
                    range_group_item
                )

            tree_item = QTreeWidgetItem()
            tree_flags = (
                Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsUserCheckable
            )
            if self._export_filter_mode:
                tree_flags |= Qt.ItemFlag.ItemIsUserTristate
            tree_item.setFlags(tree_flags)
            tree_item.setData(0, Qt.ItemDataRole.UserRole, segment)
            tree_item.setData(
                0,
                _SEGMENT_NODE_TYPE_ROLE,
                _SEGMENT_NODE if is_range_grouped else _SINGLE_SEGMENT_NODE,
            )
            tree_item.setCheckState(
                0,
                Qt.CheckState.Checked
                if selected_item is not None
                else Qt.CheckState.PartiallyChecked
                if any(
                    member == segment
                    for member, _opening in selected_openings
                )
                else Qt.CheckState.Unchecked,
            )
            source_tooltip = self.tr("Source: {0}.{1}").format(
                segment.source_section,
                segment.source_key,
            )
            tree_item.setData(
                0,
                _SEGMENT_SOURCE_TOOLTIP_ROLE,
                source_tooltip,
            )
            tree_item.setToolTip(0, source_tooltip)
            if range_group_item is None:
                self._segment_tree.addTopLevelItem(tree_item)
            else:
                range_group_item.addChild(tree_item)
            self._last_segment_check_states[id(tree_item)] = (
                tree_item.checkState(0)
            )

            source = QLabel(self._segment_tree)
            source.setWordWrap(False)
            source.setMinimumWidth(0)
            source.setSizePolicy(
                QSizePolicy.Policy.Ignored,
                QSizePolicy.Policy.Preferred,
            )
            self._segment_tree.setItemWidget(tree_item, 1, source)

            jump = QPushButton(self.tr("Go"), self._segment_tree)
            configure_dialog_button(
                jump,
                QDialogButtonBox.ButtonRole.ActionRole,
                minimum_width=48,
            )
            jump.setFixedWidth(
                max(
                    48,
                    jump.fontMetrics().horizontalAdvance(jump.text()) + 24,
                )
            )
            facing_combo = FacingSelectionCombo(self._segment_tree)
            facing_combo.set_wheel_changes_disabled(
                self._disable_dropdown_wheel
            )
            facing_combo.setFixedHeight(jump.sizeHint().height())
            facing_combo.setAccessibleName(self.tr("Facing"))
            facing_combo.setToolTip(self.tr("Facing used for this segment"))
            available_facings = tuple(
                facing_index
                for facing_index in range(segment.facing_count)
                if segment.frame_numbers(total_frame_count, facing_index)
            )
            selection_value = (
                selected_item.facing_indices
                if selected_item is not None
                else self._facing_by_segment.get(segment)
            )
            facing_combo.configure(
                available_facings,
                selection_value,
                multi_select=self._facing_multiselect_enabled,
                width_facing_options=available_facings,
            )
            facing_combo.setEnabled(len(available_facings) > 1)
            self._segment_tree.setItemWidget(
                tree_item,
                2,
                _center_tree_cell_widget(jump, self._segment_tree),
            )
            self._segment_tree.setItemWidget(
                tree_item,
                3,
                _center_tree_cell_widget(facing_combo, self._segment_tree),
            )
            self._set_row_facing_selection(
                segment,
                facing_combo.selection_value(),
            )
            jump.clicked.connect(
                lambda _checked=False,
                button=jump,
                checkbox=tree_item: self._jump_to(
                    int(button.property("frameNumber")),
                    checkbox,
                )
            )
            self._opening_rows[segment] = []
            for opening_group in self._opening_groups((segment,)):
                opening_item = QTreeWidgetItem()
                opening_item.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsUserCheckable
                )
                opening_item.setData(
                    0,
                    _SEGMENT_NODE_TYPE_ROLE,
                    _OPENING_NODE,
                )
                opening_item.setData(
                    0,
                    Qt.ItemDataRole.UserRole,
                    opening_group,
                )
                opening_item.setCheckState(
                    0,
                    Qt.CheckState.Checked
                    if selected_item is None
                    and any(
                        (member, opening) in selected_openings
                        for member, opening in opening_group
                    )
                    else Qt.CheckState.Unchecked,
                )
                opening_item.setText(
                    0,
                    self._opening_display_name(opening_group),
                )
                tree_item.addChild(opening_item)
                self._last_segment_check_states[id(opening_item)] = (
                    opening_item.checkState(0)
                )
                opening_label = QLabel(self._segment_tree)
                opening_label.setWordWrap(False)
                opening_label.setMinimumWidth(0)
                opening_label.setSizePolicy(
                    QSizePolicy.Policy.Ignored,
                    QSizePolicy.Policy.Preferred,
                )
                self._segment_tree.setItemWidget(
                    opening_item,
                    1,
                    opening_label,
                )
                opening_jump = QPushButton(self.tr("Go"), self._segment_tree)
                configure_dialog_button(
                    opening_jump,
                    QDialogButtonBox.ButtonRole.ActionRole,
                    minimum_width=48,
                )
                opening_jump.setFixedWidth(
                    max(
                        48,
                        opening_jump.fontMetrics().horizontalAdvance(
                            opening_jump.text()
                        )
                        + 24,
                    )
                )
                opening_jump.setAccessibleName(
                    self.tr("Go to opening {0}").format(
                        self._opening_display_name(opening_group)
                    )
                )
                opening_jump.clicked.connect(
                    lambda _checked=False,
                    button=opening_jump,
                    checkbox=opening_item: self._jump_to(
                        int(button.property("frameNumber")),
                        checkbox,
                    )
                )
                self._segment_tree.setItemWidget(
                    opening_item,
                    2,
                    _center_tree_cell_widget(
                        opening_jump,
                        self._segment_tree,
                    ),
                )
                opening_facing_combo = FacingSelectionCombo(
                    self._segment_tree
                )
                opening_facing_combo.set_wheel_changes_disabled(
                    self._disable_dropdown_wheel
                )
                opening_facing_combo.setFixedHeight(
                    opening_jump.sizeHint().height()
                )
                opening_facing_combo.setAccessibleName(
                    self.tr("Facing for opening {0}").format(
                        self._opening_display_name(opening_group)
                    )
                )
                opening_facing_combo.setToolTip(
                    self.tr("Facing used for this opening")
                )
                opening = opening_group[0][1]
                opening_facings = tuple(
                    facing_index
                    for facing_index in range(opening.facing_count)
                    if opening.frame_numbers(
                        total_frame_count,
                        facing_index,
                    )
                )
                opening_selection = self._opening_facing_selection(
                    opening_group,
                    facing_combo.selection_value(),
                )
                opening_facing_combo.configure(
                    opening_facings,
                    opening_selection,
                    multi_select=self._facing_multiselect_enabled,
                    width_facing_options=opening_facings,
                )
                self._set_opening_facing_selection(
                    opening_group,
                    opening_facing_combo.selection_value(),
                )
                opening_facing_combo.setEnabled(
                    len(opening_facings) > 1
                )
                self._segment_tree.setItemWidget(
                    opening_item,
                    3,
                    _center_tree_cell_widget(
                        opening_facing_combo,
                        self._segment_tree,
                    ),
                )
                opening_tooltip = "; ".join(
                    self.tr("Source: {0}.{1}").format(
                        member.source_section,
                        member.source_key,
                    )
                    for _parent, member in opening_group
                )
                opening_item.setData(
                    0,
                    _SEGMENT_SOURCE_TOOLTIP_ROLE,
                    opening_tooltip,
                )
                opening_item.setToolTip(0, opening_tooltip)
                self._opening_rows[segment].append(
                    (
                        opening_group,
                        opening_item,
                        opening_label,
                        opening_jump,
                        opening_facing_combo,
                    )
                )
                opening_facing_combo.currentIndexChanged.connect(
                    lambda _index,
                    selected_segment=segment,
                    selected_group=opening_group,
                    combo=opening_facing_combo,
                    checkbox=opening_item: self._on_opening_facing_changed(
                        selected_segment,
                        selected_group,
                        combo,
                        checkbox,
                    )
                )
                opening_facing_combo.selectionChanged.connect(
                    lambda selected_segment=segment,
                    selected_group=opening_group,
                    combo=opening_facing_combo,
                    checkbox=opening_item: self._on_opening_facing_changed(
                        selected_segment,
                        selected_group,
                        combo,
                        checkbox,
                    )
                )
            tree_item.setExpanded(True)
            self._update_row_frames(
                segment,
                total_frame_count,
                facing_combo,
                tree_item,
                source,
                jump,
            )
            facing_combo.currentIndexChanged.connect(
                lambda _index,
                selected_group=(segment,),
                total=total_frame_count,
                combo=facing_combo,
                checkbox=tree_item,
                frame_label=source,
                jump_button=jump: self._on_facing_changed(
                    selected_group,
                    total,
                    combo,
                    checkbox,
                    frame_label,
                    jump_button,
                )
            )
            facing_combo.selectionChanged.connect(
                lambda selected_group=(segment,),
                total=total_frame_count,
                combo=facing_combo,
                checkbox=tree_item,
                frame_label=source,
                jump_button=jump: self._on_facing_changed(
                    selected_group,
                    total,
                    combo,
                    checkbox,
                    frame_label,
                    jump_button,
                )
            )
            self._segment_rows.append(
                (segment, tree_item, facing_combo, source, jump)
            )
        self._segment_tree.setColumnWidth(
            3,
            max(
                104,
                max(
                    (
                        combo.width()
                        for _segment, _item, combo, _label, _button, _opening
                        in self._all_facing_rows()
                    ),
                    default=104,
                ),
            ),
        )
        self._refresh_cycle_preset_menu()
        self._apply_cycle_status()
        self._rebuild_other_export_frames()
        self._refresh_export_checkbox_states()
        selected_rows = tuple(
            segment
            for segment, checkbox, *_rest in self._segment_rows
            if self._checkbox_is_selected(checkbox)
        )
        if self._last_selected_segment not in selected_rows:
            self._last_selected_segment = (
                selected_rows[-1] if selected_rows else None
            )
        self._refresh_global_facing_control()
        self._segment_tree.expandAll()
        self._refresh_selection_buttons()
        expected_selections = {
            (item.segment, item.opening): item.facing_indices
            for item in selections
        }
        current_selections = {
            (item.segment, item.opening): item.facing_indices
            for item in self._selected_segments()
        }
        if (
            len(selections) != len(expected_selections)
            or expected_selections != current_selections
        ):
            self._notify_selection_changed()
        self._refresh_current_frame_highlights()

    def set_current_frame_number(self, frame_number: int | None) -> None:
        normalized = (
            int(frame_number)
            if isinstance(frame_number, int) and frame_number > 0
            else None
        )
        if normalized == self._current_frame_number:
            return
        self._current_frame_number = normalized
        self._refresh_current_frame_highlights()

    def set_export_frame_filter(
        self,
        frame_numbers: tuple[int, ...],
        *,
        combine_shadow_frames: bool,
    ) -> None:
        if not self._export_filter_mode:
            return
        combine_shadow_frames = bool(combine_shadow_frames)
        output_frame_count = self._total_frame_count
        if combine_shadow_frames and output_frame_count % 2 == 0:
            output_frame_count //= 2
        frame_filter = {
            frame_number
            for frame_number in frame_numbers
            if 1 <= frame_number <= output_frame_count
        }
        if not self._publishing_export_filter:
            self._export_explicit_check_states = None
        self._combine_shadow_frames = combine_shadow_frames
        self._export_frame_filter = frame_filter
        self._rebuild_other_export_frames()
        self._refresh_export_checkbox_states()
        self._notify_selection_changed()

    def _refresh_preview_frame_ranges(self) -> None:
        for segment, item, combo, label, button in self._segment_rows:
            self._update_row_frames(
                segment,
                self._total_frame_count,
                combo,
                item,
                label,
                button,
            )
        for group_item in self._frame_range_group_items.values():
            self._update_frame_range_group_label(group_item)

    def sync_preview_frame_filter(
        self,
        frame_numbers: tuple[int, ...] | None,
    ) -> tuple[ShpFrameSegmentSelection, ...]:
        if self._export_filter_mode:
            return self._selected_segments()

        selected_frames = set(
            range(1, self._segment_output_frame_count() + 1)
            if frame_numbers is None
            else self._exportable_candidate_frames(frame_numbers)
        )
        if frame_numbers is None:
            selected_frames.difference_update(
                self._excluded_empty_frame_numbers
            )
        current_selections = self._selected_segments()
        current_frames = {
            frame_number
            for selection in current_selections
            for frame_number in self._exportable_candidate_frames(
                selection.frame_numbers(self._total_frame_count)
            )
        }
        if current_frames == selected_frames:
            return current_selections

        blocker = QSignalBlocker(self._segment_tree)
        self._preset_ids_by_source.clear()
        selected_row_count = 0
        for segment, item, combo, *_rest in self._segment_rows:
            parent_frames = set(
                self._segment_frame_numbers(
                    segment,
                    combo.selection_value(),
                )
            )
            selected_openings = []
            for (
                opening_group,
                opening_item,
                _label,
                _button,
                opening_combo,
            ) in self._opening_rows.get(segment, ()):
                opening_frames = set(
                    self._opening_frame_numbers(
                        opening_group,
                        opening_combo.selection_value(),
                    )
                )
                if opening_frames and opening_frames <= selected_frames:
                    selected_openings.append(opening_item)
            if parent_frames and parent_frames <= selected_frames:
                self._set_segment_item_check_state(
                    item,
                    Qt.CheckState.Checked,
                )
                self._set_opening_items_check_state(
                    segment,
                    Qt.CheckState.Unchecked,
                )
                selected_row_count += 1
            elif selected_openings:
                self._set_segment_item_check_state(
                    item,
                    Qt.CheckState.PartiallyChecked,
                )
                self._set_opening_items_check_state(
                    segment,
                    Qt.CheckState.Unchecked,
                )
                for opening_item in selected_openings:
                    self._set_segment_item_check_state(
                        opening_item,
                        Qt.CheckState.Checked,
                    )
                selected_row_count += len(selected_openings)
            else:
                self._set_segment_item_check_state(
                    item,
                    Qt.CheckState.Unchecked,
                )
                self._set_opening_items_check_state(
                    segment,
                    Qt.CheckState.Unchecked,
                )

        other_frames = self._other_preview_frames
        other_blocker = QSignalBlocker(self._other_frame_checkbox)
        self._other_frame_checkbox.setChecked(
            bool(other_frames) and other_frames <= selected_frames
        )
        del other_blocker
        if selected_row_count > 1 and not self._multiple_selection_enabled:
            self._multiple_selection_enabled = True
            multi_select_blocker = QSignalBlocker(
                self._multiple_selection_checkbox
            )
            self._multiple_selection_checkbox.setChecked(True)
            del multi_select_blocker
        del blocker

        self._refresh_selection_buttons()
        self._refresh_global_facing_control()
        return self._selected_segments()

    def _publish_export_frame_filter(self) -> None:
        if self._export_filter_changed is None:
            return
        self._publishing_export_filter = True
        try:
            self._export_filter_changed(
                tuple(sorted(self._export_frame_filter))
            )
        finally:
            self._publishing_export_filter = False

    def _export_candidate_frames(
        self,
        segment: ShpFrameSegment,
        facing_indices: tuple[int, ...] | None,
    ) -> tuple[int, ...]:
        return self._exportable_candidate_frames(
            segment.frame_numbers(self._total_frame_count, facing_indices)
        )

    def _export_candidate_opening_frames(
        self,
        opening_group: tuple[
            tuple[ShpFrameSegment, ShpFrameSegmentOpening],
            ...,
        ],
        facing_indices: tuple[int, ...] | None,
    ) -> tuple[int, ...]:
        frame_numbers = {
            frame_number
            for _segment, opening in opening_group
            for frame_number in opening.frame_numbers(
                self._total_frame_count,
                facing_indices,
            )
        }
        return self._exportable_candidate_frames(frame_numbers)

    def _exportable_candidate_frames(
        self,
        frame_numbers,
    ) -> tuple[int, ...]:
        output_frame_count = self._segment_output_frame_count()
        if self._combine_shadow_frames and self._total_frame_count % 2 == 0:
            half_frame_count = self._total_frame_count // 2
            frame_numbers = tuple(
                frame_number
                if frame_number <= half_frame_count
                else frame_number - half_frame_count
                for frame_number in frame_numbers
            )
        return tuple(
            sorted(
                {
                    frame_number
                    for frame_number in frame_numbers
                    if 1 <= frame_number <= output_frame_count
                    and frame_number
                    not in self._excluded_empty_frame_numbers
                }
            )
        )

    def _segment_output_frame_count(self) -> int:
        if self._combine_shadow_frames and self._total_frame_count % 2 == 0:
            return self._total_frame_count // 2
        return self._total_frame_count

    def _segment_frame_numbers(
        self,
        segment: ShpFrameSegment,
        facing_indices: tuple[int, ...] | None,
    ) -> tuple[int, ...]:
        frame_numbers = segment.frame_numbers(
            self._total_frame_count,
            facing_indices,
        )
        if self._export_filter_mode:
            return frame_numbers
        return self._exportable_candidate_frames(
            frame_numbers
        )

    def _opening_frame_numbers(
        self,
        opening_group: tuple[
            tuple[ShpFrameSegment, ShpFrameSegmentOpening],
            ...,
        ],
        facing_indices: tuple[int, ...] | None,
    ) -> tuple[int, ...]:
        if self._export_filter_mode:
            return tuple(
                sorted(
                    {
                        frame_number
                        for _segment, opening in opening_group
                        for frame_number in opening.frame_numbers(
                            self._total_frame_count,
                            facing_indices,
                        )
                    }
                )
            )
        frames = {
            frame_number
            for _segment, opening in opening_group
            for frame_number in opening.frame_numbers(
                self._total_frame_count,
                facing_indices,
            )
        }
        return self._exportable_candidate_frames(frames)

    def _refresh_export_checkbox_states(self) -> None:
        if not self._export_filter_mode:
            self._rebuild_other_export_frames()
            self._refresh_other_export_checkbox_state()
            self._refresh_selection_buttons()
            return
        for segment, checkbox, combo, _label, _button in self._segment_rows:
            candidate_frames = set(
                self._export_candidate_frames(
                    segment,
                    combo.selection_value(),
                )
            )
            self._set_segment_item_enabled(
                checkbox,
                bool(candidate_frames),
            )
            if not candidate_frames:
                self._set_segment_item_check_state(
                    checkbox,
                    Qt.CheckState.Unchecked,
                )
                continue
            state = self._export_check_state_for_frames(
                checkbox,
                candidate_frames,
            )
            self._set_segment_item_check_state(checkbox, state)
            for (
                opening_group,
                opening_item,
                _opening_label,
                _opening_button,
                opening_combo,
            ) in self._opening_rows.get(segment, ()):
                opening_frames = set(
                    self._export_candidate_opening_frames(
                        opening_group,
                        opening_combo.selection_value(),
                    )
                )
                self._set_segment_item_enabled(
                    opening_item,
                    bool(opening_frames),
                )
                opening_state = self._export_check_state_for_frames(
                    opening_item,
                    opening_frames,
                )
                self._set_segment_item_check_state(
                    opening_item,
                    opening_state,
                )
        self._refresh_other_export_checkbox_state()
        self._refresh_selection_buttons()

    def _export_check_state_for_frames(
        self,
        item: QTreeWidgetItem,
        candidate_frames: set[int],
    ) -> Qt.CheckState:
        if not candidate_frames:
            return Qt.CheckState.Unchecked
        if self._export_explicit_check_states is not None:
            explicit_state = self._export_explicit_check_states.get(id(item))
            if explicit_state is not None:
                return explicit_state
        selected_count = len(candidate_frames & self._export_frame_filter)
        if selected_count == 0:
            return Qt.CheckState.Unchecked
        if selected_count == len(candidate_frames):
            return Qt.CheckState.Checked
        return Qt.CheckState.PartiallyChecked

    def _capture_export_explicit_check_states(self) -> None:
        if not self._export_filter_mode:
            return
        if self._export_explicit_check_states is not None:
            return
        self._export_explicit_check_states = {
            id(item): self._segment_item_check_state(item)
            for _segment, item, *_rest in self._segment_rows
        }
        self._export_explicit_check_states.update(
            {
                id(item): self._segment_item_check_state(item)
                for rows in self._opening_rows.values()
                for _group, item, *_rest in rows
            }
        )

    def _other_export_candidate_frames(self) -> set[int]:
        return self._other_export_frames

    def _rebuild_other_export_frames(self) -> None:
        if not self._export_filter_mode:
            self._other_export_frames.clear()
            covered_frames = {
                frame_number
                for segment, _checkbox, _combo, _label, _button
                in self._segment_rows
                for frame_number in self._segment_frame_numbers(segment, None)
            }
            output_frame_count = self._segment_output_frame_count()
            self._other_preview_frames = (
                set(range(1, output_frame_count + 1))
                - covered_frames
                - self._excluded_empty_frame_numbers
            )
            return
        output_frame_count = self._total_frame_count
        if self._combine_shadow_frames and output_frame_count % 2 == 0:
            output_frame_count //= 2
        covered_frames = {
            frame_number
            for segment, _checkbox, _combo, _label, _button
            in self._segment_rows
            for frame_number in self._export_candidate_frames(segment, None)
        }
        self._other_export_frames = (
            set(range(1, output_frame_count + 1))
            - covered_frames
            - self._excluded_empty_frame_numbers
        )

    def _refresh_other_export_checkbox_state(self) -> None:
        candidate_frames = (
            self._other_export_candidate_frames()
            if self._export_filter_mode
            else self._other_preview_frames
        )
        self._other_frame_checkbox.setText(
            self.tr("Other ({0} frames)").format(len(candidate_frames))
        )
        self._other_frame_checkbox.setEnabled(bool(candidate_frames))
        if not self._export_filter_mode:
            blocker = QSignalBlocker(self._other_frame_checkbox)
            if not candidate_frames:
                self._other_frame_checkbox.setChecked(False)
            del blocker
            return
        if not candidate_frames:
            state = Qt.CheckState.Unchecked
        else:
            selected_count = len(
                candidate_frames & self._export_frame_filter
            )
            if selected_count == 0:
                state = Qt.CheckState.Unchecked
            elif selected_count == len(candidate_frames):
                state = Qt.CheckState.Checked
            else:
                state = Qt.CheckState.PartiallyChecked
        blocker = QSignalBlocker(self._other_frame_checkbox)
        self._other_frame_checkbox.setCheckState(state)
        del blocker

    def _on_other_selection_changed(
        self,
        state: Qt.CheckState,
    ) -> None:
        if self._export_filter_mode:
            candidate_frames = self._other_export_candidate_frames()
            if state == Qt.CheckState.Unchecked:
                self._export_frame_filter.difference_update(candidate_frames)
            elif not self._multiple_selection_enabled:
                self._export_frame_filter = set(candidate_frames)
            else:
                self._export_frame_filter.update(candidate_frames)
            self._publish_export_frame_filter()
            self._refresh_export_checkbox_states()
            return
        if state == Qt.CheckState.Checked and not self._multiple_selection_enabled:
            self._clear_tree_selection()
        self._notify_selection_changed()

    def _change_export_frames_for_rows(self, *, include: bool) -> None:
        if not self._export_filter_mode:
            return
        candidate_frames = {
            frame_number
            for segment, _checkbox, combo, _label, _button
            in self._segment_rows
            for frame_number in self._export_candidate_frames(
                segment,
                combo.selection_value(),
            )
        }
        candidate_frames.update(self._other_export_candidate_frames())
        if include:
            self._export_frame_filter.update(candidate_frames)
        else:
            self._export_frame_filter.difference_update(candidate_frames)
        self._publish_export_frame_filter()
        self._refresh_export_checkbox_states()

    def _selected_export_frame_coverage(
        self,
        *,
        excluding_segments: tuple[ShpFrameSegment, ...] = (),
        excluding_opening_items: tuple[QTreeWidgetItem, ...] = (),
    ) -> set[int]:
        selected_frames: set[int] = set()
        for segment, checkbox, combo, _label, _button in self._segment_rows:
            if segment not in excluding_segments:
                candidate_frames = set(
                    self._export_candidate_frames(
                        segment,
                        combo.selection_value(),
                    )
                )
                if self._segment_item_check_state(checkbox) == Qt.CheckState.Checked:
                    selected_frames.update(candidate_frames)
                elif (
                    self._segment_item_check_state(checkbox)
                    == Qt.CheckState.PartiallyChecked
                    and not (
                        any(
                            opening_item.parent() is checkbox
                            for opening_item in excluding_opening_items
                        )
                    )
                ):
                    selected_frames.update(
                        candidate_frames & self._export_frame_filter
                    )
            for (
                opening_group,
                opening_item,
                _opening_label,
                _opening_button,
                opening_combo,
            ) in self._opening_rows.get(segment, ()):
                if (
                    opening_item in excluding_opening_items
                    or not self._checkbox_is_selected(opening_item)
                ):
                    continue
                selected_frames.update(
                    self._export_candidate_opening_frames(
                        opening_group,
                        opening_combo.selection_value(),
                    )
                )
        other_frames = self._other_export_candidate_frames()
        if self._other_frame_checkbox.checkState() == Qt.CheckState.Checked:
            selected_frames.update(other_frames)
        elif (
            self._other_frame_checkbox.checkState()
            == Qt.CheckState.PartiallyChecked
        ):
            selected_frames.update(other_frames & self._export_frame_filter)
        return selected_frames

    @staticmethod
    def _segment_item_check_state(
        item: QTreeWidgetItem,
    ) -> Qt.CheckState:
        return item.checkState(0)

    def _set_segment_item_check_state(
        self,
        item: QTreeWidgetItem,
        state: Qt.CheckState,
    ) -> None:
        blocker = QSignalBlocker(self._segment_tree)
        item.setCheckState(0, state)
        self._last_segment_check_states[id(item)] = state
        if self._export_explicit_check_states is not None:
            self._export_explicit_check_states[id(item)] = state
        del blocker

    def _set_opening_items_check_state(
        self,
        segment: ShpFrameSegment,
        state: Qt.CheckState,
    ) -> None:
        for _group, item, _label, _button, _combo in self._opening_rows.get(
            segment,
            (),
        ):
            self._set_segment_item_check_state(item, state)

    @staticmethod
    def _set_segment_item_enabled(
        item: QTreeWidgetItem,
        enabled: bool,
    ) -> None:
        flags = item.flags()
        if enabled:
            flags |= Qt.ItemFlag.ItemIsEnabled
        else:
            flags &= ~Qt.ItemFlag.ItemIsEnabled
        item.setFlags(flags)

    @classmethod
    def _checkbox_is_selected(
        cls,
        checkbox: QCheckBox | QTreeWidgetItem,
    ) -> bool:
        state = (
            cls._segment_item_check_state(checkbox)
            if isinstance(checkbox, QTreeWidgetItem)
            else checkbox.checkState()
        )
        return state != Qt.CheckState.Unchecked

    @classmethod
    def _checkbox_is_enabled(
        cls,
        checkbox: QCheckBox | QTreeWidgetItem,
    ) -> bool:
        return (
            bool(checkbox.flags() & Qt.ItemFlag.ItemIsEnabled)
            if isinstance(checkbox, QTreeWidgetItem)
            else checkbox.isEnabled()
        )

    def _clear_rows(self) -> None:
        self._current_frame_highlight_items.clear()
        self._frame_numbers_by_item.clear()
        self._frame_base_foregrounds.clear()
        self._frame_base_fonts.clear()
        self._segment_tree.clear()
        self._opening_rows.clear()
        self._last_segment_check_states.clear()
        self._export_explicit_check_states = None
        self._frame_range_group_items.clear()
        self._frame_range_group_by_segment.clear()

    @staticmethod
    def _preset_source_key(
        segment: ShpFrameSegment,
        opening: ShpFrameSegmentOpening | None,
    ) -> tuple[ShpFrameSegment, ShpFrameSegmentOpening | None]:
        return segment, opening

    def set_playback_cycle_status(
        self,
        message: str,
        *,
        warning: bool = False,
    ) -> None:
        message_kind = "warning" if warning else "info"
        if (
            message == self._cycle_status_message
            and message_kind == self._cycle_status_kind
        ):
            return
        self._cycle_status_message = message
        self._cycle_status_kind = message_kind
        self._apply_cycle_status()

    def _apply_cycle_status(self) -> None:
        if self._cycle_hover_status_message:
            self._status.set_message(self._cycle_hover_status_message)
            return
        message = self._cycle_status_message
        self._status.set_message(
            message,
            kind=self._cycle_status_kind if message else "info",
        )

    def _on_cycle_menu_status_tip_changed(self, message: str) -> None:
        self._cycle_hover_status_message = message
        self._apply_cycle_status()

    def _refresh_cycle_preset_menu(self) -> None:
        previous_menu = self._cycle_preset_button.menu()
        if previous_menu is not None:
            previous_menu.close()
            previous_menu.deleteLater()
        menu = RoundedMenu(parent=self._cycle_preset_button)
        menu.status_tip_changed.connect(
            self._on_cycle_menu_status_tip_changed
        )
        self._cycle_preset_actions = {}
        action_menus: dict[str, RoundedMenu] = {}
        for preset in self._cycle_presets:
            action_source = preset.action.opening or preset.action.segment
            resting_source = preset.resting.opening or preset.resting.segment
            action_key = action_source.name.casefold()
            action_menu = action_menus.get(action_key)
            if action_menu is None:
                action_menu = RoundedMenu(parent=menu)
                action_menu.status_tip_changed.connect(
                    self._on_cycle_menu_status_tip_changed
                )
                action_menu.setTitle(
                    self._localized_segment_name(
                        action_source.name,
                        action_source.loop_count,
                    )
                )
                menu.addMenu(action_menu)
                action_menus[action_key] = action_menu
            resting_label = self._localized_segment_name(
                resting_source.name,
                resting_source.loop_count,
            )
            preset_action = QAction(resting_label, action_menu)
            preset_action.setCheckable(True)
            preset_action.setStatusTip(
                self.tr("Apply {0} with {1}.").format(
                    self._localized_segment_name(
                        action_source.name,
                        action_source.loop_count,
                    ),
                    self._localized_segment_name(
                        resting_source.name,
                        resting_source.loop_count,
                    ),
                )
            )
            action_menu.addAction(preset_action)
            submenu = RoundedMenu(parent=action_menu)
            submenu.status_tip_changed.connect(
                self._on_cycle_menu_status_tip_changed
            )
            submenu.setTitle(
                self.tr("Facing for {0}").format(resting_label)
            )
            action_menu.addMenu(submenu)
            facing_options = self._preset_available_facings(preset)
            selected_facings = self._cycle_preset_facings.get(
                preset.identifier
            )
            facing_actions: dict[object, object] = {}
            if not self._facing_multiselect_enabled:
                facing_group = QActionGroup(submenu)
                facing_group.setExclusive(True)
                all_action = QAction(self.tr("All facings"), facing_group)
                all_action.setCheckable(True)
                all_action.setChecked(selected_facings is None)
                submenu.addAction(all_action)
                facing_actions[None] = all_action
                all_action.triggered.connect(
                    lambda _checked=False, active=preset: self._set_preset_facing_from_submenu(
                        active,
                        None,
                    )
                )
                for facing in facing_options:
                    facing_action = QAction(
                        self.tr("Facing {0}").format(facing + 1),
                        facing_group,
                    )
                    facing_action.setCheckable(True)
                    facing_action.setChecked(
                        selected_facings is not None
                        and facing in selected_facings
                    )
                    submenu.addAction(facing_action)
                    facing_actions[(facing,)] = facing_action
                    facing_action.triggered.connect(
                        lambda _checked=False,
                        active=preset,
                        selected=(facing,): self._set_preset_facing_from_submenu(
                            active,
                            selected,
                        )
                    )
                preset_action.toggled.connect(
                    lambda checked,
                    active=preset: self._set_cycle_preset_selected(
                        active,
                        checked,
                    )
                )
                self._cycle_preset_actions[preset.identifier] = (
                    preset_action,
                    facing_actions,
                )
                continue

            content = QWidget(submenu)
            content_layout = QVBoxLayout(content)
            content_layout.setContentsMargins(8, 8, 8, 8)
            content_layout.setSpacing(6)
            bulk_actions = QWidget(content)
            bulk_layout = QHBoxLayout(bulk_actions)
            bulk_layout.setContentsMargins(0, 0, 0, 0)
            bulk_layout.setSpacing(6)
            all_button = QPushButton(self.tr("All facings"), bulk_actions)
            clear_button = QPushButton(self.tr("Clear"), bulk_actions)
            for button in (all_button, clear_button):
                configure_bulk_selection_button(
                    button,
                    dialog_role=QDialogButtonBox.ButtonRole.ActionRole,
                )
                button.setAutoDefault(False)
            bulk_width = max(
                all_button.sizeHint().width(),
                clear_button.sizeHint().width(),
            )
            for button in (all_button, clear_button):
                button.setFixedWidth(bulk_width)
            bulk_layout.addWidget(all_button)
            bulk_layout.addWidget(clear_button)
            content_layout.addWidget(bulk_actions)
            facing_list = QListWidget(content)
            facing_list.setHorizontalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            )
            facing_list.setVerticalScrollMode(
                QListWidget.ScrollMode.ScrollPerPixel
            )
            if self._facing_multiselect_enabled:
                configure_checkable_selection(facing_list)
            else:
                facing_list.setSelectionMode(
                    QListWidget.SelectionMode.SingleSelection
                )
            install_shape_aware_scrollbars(facing_list)
            facing_actions[None] = all_button
            facing_actions[()] = clear_button
            facing_actions["list"] = facing_list
            initial_selected = (
                set(facing_options)
                if selected_facings is None
                else set(selected_facings)
            )
            for facing in facing_options:
                item = QListWidgetItem(
                    self.tr("Facing {0}").format(facing + 1),
                    facing_list,
                )
                flags = item.flags() | Qt.ItemFlag.ItemIsEnabled
                if self._facing_multiselect_enabled:
                    flags |= Qt.ItemFlag.ItemIsUserCheckable
                else:
                    flags &= ~Qt.ItemFlag.ItemIsUserCheckable
                item.setFlags(flags)
                item.setData(Qt.ItemDataRole.UserRole, facing)
                if self._facing_multiselect_enabled:
                    item.setCheckState(
                        Qt.CheckState.Checked
                        if facing in initial_selected
                        else Qt.CheckState.Unchecked
                    )
                facing_actions[(facing,)] = item
            row_height = max(24, facing_list.sizeHintForRow(0))
            facing_list.setFixedHeight(
                min(300, max(row_height, row_height * len(facing_options) + 4))
                if facing_options
                else 0
            )
            facing_list.setVisible(bool(facing_options))
            facing_list.setFixedWidth(
                max(184, 2 * bulk_width + bulk_layout.spacing())
            )
            content_layout.addWidget(facing_list)
            widget_action = QWidgetAction(submenu)
            widget_action.setDefaultWidget(content)
            submenu.addAction(widget_action)

            all_button.clicked.connect(
                lambda _checked=False, active=preset: self._set_preset_facing(
                    active,
                    None,
                )
            )
            clear_button.clicked.connect(
                lambda _checked=False, active=preset: self._set_preset_facing(
                    active,
                    (),
                )
            )

            def facing_item_changed(
                _item: QListWidgetItem,
                active_preset: ShpGameCyclePreset = preset,
                active_list: QListWidget = facing_list,
            ) -> None:
                if not self._facing_multiselect_enabled:
                    changed = active_list.currentItem()
                    if (
                        changed is not None
                        and changed.checkState() == Qt.CheckState.Checked
                    ):
                        blocker = QSignalBlocker(active_list)
                        for row_index in range(active_list.count()):
                            row_item = active_list.item(row_index)
                            if row_item is not changed:
                                row_item.setCheckState(Qt.CheckState.Unchecked)
                        del blocker
                selected = tuple(
                    int(
                        active_list.item(row_index).data(
                            Qt.ItemDataRole.UserRole
                        )
                    )
                    for row_index in range(active_list.count())
                    if active_list.item(row_index).checkState()
                    == Qt.CheckState.Checked
                )
                self._set_preset_facing(active_preset, selected)

            facing_list.itemChanged.connect(facing_item_changed)

            preset_action.toggled.connect(
                lambda checked,
                active=preset: self._set_cycle_preset_selected(
                    active,
                    checked,
                )
            )
            self._cycle_preset_actions[preset.identifier] = (
                preset_action,
                facing_actions,
            )
        self._cycle_preset_button.setMenu(menu)
        self._cycle_preset_button.setEnabled(bool(self._cycle_presets))
        self._refresh_cycle_preset_checks()

    def _refresh_cycle_preset_checks(self) -> None:
        for preset in self._cycle_presets:
            entry = self._cycle_preset_actions.get(preset.identifier)
            if entry is None:
                continue
            preset_action, facing_actions = entry
            source_keys = (
                self._preset_source_key(
                    preset.action.segment,
                    preset.action.opening,
                ),
                self._preset_source_key(
                    preset.resting.segment,
                    preset.resting.opening,
                ),
            )
            active = all(
                preset.identifier in self._preset_ids_by_source.get(key, set())
                for key in source_keys
            )
            blocker = QSignalBlocker(preset_action)
            preset_action.setChecked(active)
            del blocker
            selected_facings = self._cycle_preset_facings.get(
                preset.identifier
            )
            facing_list = facing_actions.get("list")
            if isinstance(facing_list, QListWidget):
                was_blocked = facing_list.blockSignals(True)
                for row_index in range(facing_list.count()):
                    item = facing_list.item(row_index)
                    facing = int(item.data(Qt.ItemDataRole.UserRole))
                    if self._facing_multiselect_enabled:
                        checked = (
                            selected_facings is None
                            or facing in selected_facings
                        )
                        item.setCheckState(
                            Qt.CheckState.Checked
                            if checked
                            else Qt.CheckState.Unchecked
                        )
                    elif (
                        selected_facings is not None
                        and facing in selected_facings
                    ):
                        facing_list.setCurrentItem(item)
                if (
                    not self._facing_multiselect_enabled
                    and selected_facings is None
                ):
                    facing_list.setCurrentRow(-1)
                facing_list.blockSignals(was_blocked)
            for choice, action in facing_actions.items():
                if choice == "list" or isinstance(action, QListWidgetItem):
                    continue
                if isinstance(action, QAction):
                    blocker = QSignalBlocker(action)
                    action.setChecked(
                        selected_facings is None
                        if choice is None
                        else selected_facings == choice
                    )
                    del blocker
                    continue
                if isinstance(action, QPushButton):
                    action.setEnabled(
                        selected_facings is not None
                        if choice is None
                        else selected_facings != ()
                    )

    def _set_cycle_preset_selected(
        self,
        preset: ShpGameCyclePreset,
        selected: bool,
    ) -> None:
        if selected and self._presets_exempt_from_multi_select:
            # Export check states are usually inferred from selected frames.
            # Freeze them before changing the preset sources, or every segment
            # sharing those frame ranges will become selected again.
            self._capture_export_explicit_check_states()
            self._clear_tree_selection()
            self._preset_ids_by_source.clear()
            other_blocker = QSignalBlocker(self._other_frame_checkbox)
            self._other_frame_checkbox.setCheckState(Qt.CheckState.Unchecked)
            del other_blocker
        elif selected:
            self._multiple_selection_checkbox.setChecked(True)
        source_selections = (preset.action, preset.resting)
        for selection in source_selections:
            key = self._preset_source_key(
                selection.segment,
                selection.opening,
            )
            preset_ids = self._preset_ids_by_source.setdefault(key, set())
            if selected:
                preset_ids.add(preset.identifier)
                self._set_tree_source_selected(selection, True)
                self._set_tree_source_facing(
                    selection,
                    self._cycle_preset_facings.get(preset.identifier),
                )
            else:
                preset_ids.discard(preset.identifier)
                if not preset_ids:
                    self._preset_ids_by_source.pop(key, None)
                    self._set_tree_source_selected(selection, False)
        self._sync_export_frame_filter_to_selection()
        self._refresh_global_facing_control()
        self._refresh_cycle_preset_checks()
        self._notify_selection_changed()

    def _sync_export_frame_filter_to_selection(self) -> None:
        if not self._export_filter_mode:
            return
        other_frames = self._other_export_candidate_frames()
        keep_other = (
            other_frames & self._export_frame_filter
            if self._checkbox_is_selected(self._other_frame_checkbox)
            else set()
        )
        selected_frames = {
            frame_number
            for selection in self._selected_segments()
            for frame_number in (
                self._export_candidate_opening_frames(
                    ((selection.segment, selection.opening),),
                    selection.facing_indices,
                )
                if selection.opening is not None
                else self._export_candidate_frames(
                    selection.segment,
                    selection.facing_indices,
                )
            )
        }
        self._export_frame_filter = selected_frames | keep_other
        self._publish_export_frame_filter()
        self._refresh_export_checkbox_states()

    def _clear_tree_selection(self) -> None:
        for segment, item, *_rest in self._segment_rows:
            self._set_segment_item_check_state(item, Qt.CheckState.Unchecked)
            self._set_opening_items_check_state(segment, Qt.CheckState.Unchecked)

    def _set_tree_source_selected(
        self,
        selection: ShpFrameSegmentSelection,
        selected: bool,
    ) -> None:
        state = Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked
        if selection.opening is None:
            row = next(
                (row for row in self._segment_rows if row[0] == selection.segment),
                None,
            )
            if row is None:
                return
            self._set_segment_item_check_state(row[1], state)
            if selected:
                self._set_opening_items_check_state(
                    selection.segment,
                    Qt.CheckState.Unchecked,
                )
            return
        opening_row = next(
            (
                row
                for row in self._opening_rows.get(selection.segment, ())
                if any(opening == selection.opening for _member, opening in row[0])
            ),
            None,
        )
        if opening_row is None:
            return
        self._set_segment_item_check_state(opening_row[1], state)
        parent_row = next(
            (row for row in self._segment_rows if row[0] == selection.segment),
            None,
        )
        if parent_row is not None:
            self._set_segment_item_check_state(
                parent_row[1],
                Qt.CheckState.PartiallyChecked
                if selected
                else Qt.CheckState.Unchecked,
            )

    def _set_tree_source_facing(
        self,
        selection: ShpFrameSegmentSelection,
        facing_indices: tuple[int, ...] | None,
    ) -> None:
        if selection.opening is None:
            combo = next(
                (
                    row[2]
                    for row in self._segment_rows
                    if row[0] == selection.segment
                ),
                None,
            )
        else:
            combo = next(
                (
                    row[4]
                    for row in self._opening_rows.get(selection.segment, ())
                    if any(opening == selection.opening for _member, opening in row[0])
                ),
                None,
            )
        if combo is None:
            return
        blocker = QSignalBlocker(combo)
        combo.configure(
            combo.facing_options,
            facing_indices,
            multi_select=self._facing_multiselect_enabled,
            width_facing_options=combo.facing_options,
        )
        del blocker
        combo.set_wheel_changes_disabled(self._disable_dropdown_wheel)
        if selection.opening is None:
            self._set_row_facing_selection(
                selection.segment,
                combo.selection_value(),
            )
        else:
            self._set_opening_facing_selection(
                ((selection.segment, selection.opening),),
                combo.selection_value(),
            )
        parent_row = next(
            (row for row in self._segment_rows if row[0] == selection.segment),
            None,
        )
        if parent_row is not None:
            self._update_row_frames(
                selection.segment,
                self._total_frame_count,
                parent_row[2],
                parent_row[1],
                parent_row[3],
                parent_row[4],
            )

    def _set_preset_facing(
        self,
        preset: ShpGameCyclePreset,
        facing_indices: tuple[int, ...] | None,
    ) -> None:
        self._cycle_preset_facings[preset.identifier] = facing_indices
        if preset.identifier in self._preset_ids_by_source.get(
            self._preset_source_key(preset.action.segment, preset.action.opening),
            set(),
        ):
            self._set_tree_source_facing(preset.action, facing_indices)
            self._set_tree_source_facing(preset.resting, facing_indices)
            self._sync_export_frame_filter_to_selection()
            self._refresh_global_facing_control()
            self._notify_selection_changed()
        self._refresh_cycle_preset_checks()

    def _set_preset_facing_from_submenu(
        self,
        preset: ShpGameCyclePreset,
        facing_indices: tuple[int, ...] | None,
    ) -> None:
        self._set_preset_facing(preset, facing_indices)
        if self._facing_multiselect_enabled:
            return
        entry = self._cycle_preset_actions.get(preset.identifier)
        if entry is not None and not entry[0].isChecked():
            entry[0].setChecked(True)

    def _toggle_preset_facing(
        self,
        preset: ShpGameCyclePreset,
        facing: int,
        checked: bool,
    ) -> None:
        current = self._cycle_preset_facings.get(preset.identifier)
        selected = set(
            self._preset_available_facings(preset)
            if current is None
            else current
        )
        if checked:
            selected.add(facing)
        else:
            selected.discard(facing)
        self._set_preset_facing(preset, tuple(sorted(selected)))

    def _preset_available_facings(
        self,
        preset: ShpGameCyclePreset,
    ) -> tuple[int, ...]:
        facings: set[int] = set()
        for selection in (preset.action, preset.resting):
            source = selection.opening or selection.segment
            for facing in range(source.facing_count):
                start = source.start_frame + facing * source.facing_frame_step
                if (
                    source.frame_count != 0
                    and 0 <= start < self._total_frame_count
                ):
                    facings.add(facing)
        return tuple(sorted(facings))

    def _selected_segments(self) -> tuple[ShpFrameSegmentSelection, ...]:
        selections: list[ShpFrameSegmentSelection] = []
        for segment, checkbox, combo, _frame_label, _jump_button in self._segment_rows:
            openings = self._opening_rows.get(segment, ())
            selected_openings = tuple(
                (opening_group, opening_combo)
                for opening_group, item, _label, _button, opening_combo in openings
                if self._checkbox_is_selected(item)
            )
            state = self._segment_item_check_state(checkbox)
            select_parent = state == Qt.CheckState.Checked or (
                self._export_filter_mode
                and state == Qt.CheckState.PartiallyChecked
                and not selected_openings
            )
            if select_parent:
                selections.append(
                    ShpFrameSegmentSelection(
                        segment,
                        combo.selection_value(),
                        None,
                        tuple(
                            sorted(
                                self._preset_ids_by_source.get(
                                    self._preset_source_key(segment, None),
                                    set(),
                                )
                            )
                        ),
                    )
                )
                continue
            for opening_group, opening_combo in selected_openings:
                selections.extend(
                    ShpFrameSegmentSelection(
                        member,
                        opening_combo.selection_value(),
                        opening,
                        tuple(
                            sorted(
                                self._preset_ids_by_source.get(
                                    self._preset_source_key(member, opening),
                                    set(),
                                )
                            )
                        ),
                    )
                    for member, opening in opening_group
                )
        return tuple(selections)

    def _set_row_facing_selection(
        self,
        segment: ShpFrameSegment,
        selection: tuple[int, ...] | None,
    ) -> None:
        self._facing_by_segment[segment] = selection

    def _opening_facing_selection(
        self,
        opening_group: tuple[
            tuple[ShpFrameSegment, ShpFrameSegmentOpening],
            ...,
        ],
        fallback: tuple[int, ...] | None,
    ) -> tuple[int, ...] | None:
        stored = tuple(
            self._facing_by_opening[(segment, opening)]
            for segment, opening in opening_group
            if (segment, opening) in self._facing_by_opening
        )
        if not stored:
            return fallback
        if all(selection == stored[0] for selection in stored[1:]):
            return stored[0]
        return None

    def _set_opening_facing_selection(
        self,
        opening_group: tuple[
            tuple[ShpFrameSegment, ShpFrameSegmentOpening],
            ...,
        ],
        selection: tuple[int, ...] | None,
    ) -> None:
        for segment, opening in opening_group:
            self._facing_by_opening[(segment, opening)] = selection

    def _segment_display_name(self, segment: ShpFrameSegment) -> str:
        return self._localized_segment_name(segment.name, segment.loop_count)

    def _opening_groups(
        self,
        segments: tuple[ShpFrameSegment, ...],
    ) -> tuple[
        tuple[tuple[ShpFrameSegment, ShpFrameSegmentOpening], ...],
        ...,
    ]:
        return tuple(
            ((segment, opening),)
            for segment in segments
            for opening in segment.openings
        )

    def _opening_display_name(
        self,
        openings: tuple[
            tuple[ShpFrameSegment, ShpFrameSegmentOpening],
            ...,
        ],
    ) -> str:
        return " / ".join(
            dict.fromkeys(
                self._localized_segment_name(opening.name, opening.loop_count)
                for _segment, opening in openings
            )
        )

    def _localized_segment_name(
        self,
        name: str,
        loop_count: int | None = None,
    ) -> str:
        display_name = _SEGMENT_DISPLAY_NAMES.get(name.casefold())
        if display_name is not None:
            localized = display_name()
        else:
            localized = name
            for suffix, translate_suffix in (
                (" first pass", lambda: self.tr("First pass")),
                (" loop", lambda: self.tr("Loop")),
                (" after loop", lambda: self.tr("After loop")),
            ):
                normalized = name.casefold()
                if not normalized.endswith(suffix):
                    continue
                role_name = normalized[: -len(suffix)]
                role_display_name = _SEGMENT_DISPLAY_NAMES.get(role_name)
                if role_display_name is not None:
                    localized = (
                        f"{role_display_name()} "
                        f"{translate_suffix()}"
                    )
                    break
        if loop_count is None:
            return localized
        if loop_count == -1:
            loop_behavior = QCoreApplication.translate(
                "ShpFrameSegmentsDialog",
                "Infinite loop",
            )
        elif loop_count > 1:
            loop_behavior = QCoreApplication.translate(
                "ShpFrameSegmentsDialog",
                "Finite loop",
            )
        else:
            loop_behavior = QCoreApplication.translate(
                "ShpFrameSegmentsDialog",
                "No loop",
            )
        return f"{localized} ({loop_behavior})"

    def _update_frame_range_group_label(
        self,
        group_item: QTreeWidgetItem,
    ) -> None:
        frame_numbers: set[int] = set()
        for child_index in range(group_item.childCount()):
            child = group_item.child(child_index)
            segment = child.data(0, Qt.ItemDataRole.UserRole)
            if not isinstance(segment, ShpFrameSegment):
                continue
            frame_numbers.update(
                self._segment_frame_numbers(
                    segment,
                    self._facing_by_segment.get(segment),
                )
            )
        frame_range = self.tr("Frames: {0} ({1} frames)").format(
            _format_frame_ranges(tuple(sorted(frame_numbers))),
            len(frame_numbers),
        )
        group_item.setText(0, frame_range)
        group_item.setData(
            0,
            _SEGMENT_FRAME_RANGE_ROLE,
            frame_range,
        )
        group_item.setToolTip(0, frame_range)

    def _on_facing_changed(
        self,
        segment_group: tuple[ShpFrameSegment, ...],
        total_frame_count: int,
        combo: FacingSelectionCombo,
        checkbox: QTreeWidgetItem,
        frame_label: QLabel,
        jump_button: QPushButton,
    ) -> None:
        segment = segment_group[0]
        previous_selection = self._facing_by_segment.get(segment)
        current_selection = combo.selection_value()
        self._set_row_facing_selection(segment, current_selection)
        self._update_row_frames(
            segment,
            total_frame_count,
            combo,
            checkbox,
            frame_label,
            jump_button,
        )
        self._apply_export_facing_changes(
            [(segment, checkbox, previous_selection, current_selection)]
        )
        self._refresh_global_facing_control()
        if self._checkbox_is_selected(checkbox):
            self._notify_selection_changed()

    def _apply_export_facing_changes(
        self,
        changes: list[
            tuple[
                ShpFrameSegment,
                QTreeWidgetItem,
                tuple[int, ...] | None,
                tuple[int, ...] | None,
            ]
        ],
    ) -> None:
        if not self._export_filter_mode:
            return
        changed = False
        active_changes = tuple(
            (segment, previous, current)
            for segment, checkbox, previous, current in changes
            if self._checkbox_is_selected(checkbox)
        )
        if active_changes:
            changed_segments = {
                segment for segment, _previous, _current in active_changes
            }
            previous_frames = {
                frame_number
                for segment, previous, _current in active_changes
                for frame_number in self._export_candidate_frames(
                    segment,
                    previous,
                )
            }
            current_frames = {
                frame_number
                for segment, _previous, current in active_changes
                for frame_number in self._export_candidate_frames(
                    segment,
                    current,
                )
            }
            preserved_frames = self._selected_export_frame_coverage(
                excluding_segments=tuple(changed_segments),
            )
            self._export_frame_filter.difference_update(
                previous_frames - preserved_frames
            )
            self._export_frame_filter.update(current_frames)
            changed = True
        if changed:
            self._publish_export_frame_filter()
        self._refresh_export_checkbox_states()

    def _on_opening_facing_changed(
        self,
        segment: ShpFrameSegment,
        opening_group: tuple[
            tuple[ShpFrameSegment, ShpFrameSegmentOpening],
            ...,
        ],
        combo: FacingSelectionCombo,
        checkbox: QTreeWidgetItem,
    ) -> None:
        previous_selection = self._opening_facing_selection(
            opening_group,
            None,
        )
        current_selection = combo.selection_value()
        self._set_opening_facing_selection(
            opening_group,
            current_selection,
        )
        parent_row = next(
            (
                row
                for row in self._segment_rows
                if row[0] == segment
            ),
            None,
        )
        if parent_row is not None:
            self._update_row_frames(
                segment,
                self._total_frame_count,
                parent_row[2],
                parent_row[1],
                parent_row[3],
                parent_row[4],
            )
        self._apply_export_opening_facing_changes(
            [
                (
                    segment,
                    checkbox,
                    opening_group,
                    previous_selection,
                    current_selection,
                )
            ]
        )
        self._refresh_global_facing_control()
        if self._checkbox_is_selected(checkbox):
            self._notify_selection_changed()

    def _apply_export_opening_facing_changes(
        self,
        changes: list[
            tuple[
                ShpFrameSegment,
                QTreeWidgetItem,
                tuple[tuple[ShpFrameSegment, ShpFrameSegmentOpening], ...],
                tuple[int, ...] | None,
                tuple[int, ...] | None,
            ]
        ],
    ) -> None:
        if not self._export_filter_mode:
            return
        active_changes = tuple(
            (checkbox, opening_group, previous, current)
            for _segment, checkbox, opening_group, previous, current in changes
            if self._checkbox_is_selected(checkbox)
        )
        if active_changes:
            previous_frames = {
                frame_number
                for _checkbox, opening_group, previous, _current
                in active_changes
                for frame_number in self._export_candidate_opening_frames(
                    opening_group,
                    previous,
                )
            }
            current_frames = {
                frame_number
                for _checkbox, opening_group, _previous, current
                in active_changes
                for frame_number in self._export_candidate_opening_frames(
                    opening_group,
                    current,
                )
            }
            preserved_frames = self._selected_export_frame_coverage(
                excluding_opening_items=tuple(
                    checkbox
                    for checkbox, _group, _previous, _current
                    in active_changes
                )
            )
            self._export_frame_filter.difference_update(
                previous_frames - preserved_frames
            )
            self._export_frame_filter.update(current_frames)
            self._publish_export_frame_filter()
        self._refresh_export_checkbox_states()

    def _refresh_global_facing_control(
        self,
        *,
        preserve_multiselect_popup: bool = False,
    ) -> None:
        self._refresh_facing_row_controls()
        selected_rows = self._selected_facing_rows()
        facing_rows = tuple(
            row for row in selected_rows if len(row[2].facing_options) > 1
        )
        available_by_row = tuple(
            set(combo.facing_options)
            for _segment, _checkbox, combo, _label, _button, _opening_group
            in facing_rows
        )
        global_facings = (
            set.union(*available_by_row)
            if available_by_row
            else set()
        )
        width_facings = tuple(
            sorted(
                {
                    facing
                    for _segment, _checkbox, combo, _label, _button, _opening_group
                    in self._all_facing_rows()
                    for facing in combo.facing_options
                }
            )
        )
        selections = tuple(
            combo.selection_value()
            for _segment, _checkbox, combo, _label, _button, _opening_group
            in facing_rows
        )
        all_ranges = bool(selections) and all(
            selection is None
            or set(selection) == available
            for selection, available in zip(selections, available_by_row)
        )
        explicit_sets = tuple(
            set(available if selection is None else selection)
            for selection, available in zip(selections, available_by_row)
        )
        uniform_selection = bool(explicit_sets) and all(
            selected == explicit_sets[0]
            for selected in explicit_sets[1:]
        )
        custom_state = bool(facing_rows) and not (
            all_ranges or uniform_selection
        )
        if all_ranges or not facing_rows:
            total_selection = None
        elif uniform_selection:
            total_selection = tuple(sorted(explicit_sets[0]))
        else:
            common_selected = (
                set.intersection(*explicit_sets)
                if explicit_sets
                else set()
            )
            total_selection = tuple(sorted(common_selected))
        if preserve_multiselect_popup and self._facing_multiselect_enabled:
            self._global_facing_combo.update_multiselect_state(
                total_selection,
                custom_state=custom_state,
                all_facings_state=all_ranges if facing_rows else None,
            )
        else:
            self._global_facing_combo.configure(
                tuple(sorted(global_facings)),
                total_selection,
                multi_select=self._facing_multiselect_enabled,
                allow_custom_state=True,
                custom_state=custom_state,
                all_facings_state=(
                    all_ranges if facing_rows else None
                ) if self._facing_multiselect_enabled else None,
                width_facing_options=width_facings,
            )
        self._global_facing_combo.setEnabled(
            bool(facing_rows)
        )
        if not facing_rows and not selected_rows:
            self._global_facing_combo.setToolTip(
                self.tr(
                    "Select at least one segment or opening to adjust facings globally."
                )
            )
        elif not facing_rows:
            self._global_facing_combo.setToolTip(
                self.tr(
                    "The selected segments and openings have no adjustable facing options."
                )
            )
        else:
            self._global_facing_combo.setToolTip(
                self.tr(
                    "Set facings for checked, adjustable items. Custom indicates that their facing selections differ."
                )
            )
        if not self._global_facing_combo.has_wheel_anchor:
            anchor = (
                total_selection[0]
                if total_selection
                else min(global_facings)
                if global_facings
                else None
            )
            self._global_facing_combo.set_wheel_anchor(anchor)
        elif not custom_state:
            self._global_facing_combo.set_wheel_anchor(
                total_selection[0] if total_selection else None
            )

    def _refresh_facing_row_controls(self) -> None:
        active_combo_ids = {
            id(row[2]) for row in self._selected_facing_rows()
        }
        for segment, item, combo, *_rest in self._segment_rows:
            self._set_facing_row_control_state(
                item,
                combo,
                is_active=id(combo) in active_combo_ids,
                item_kind="segment",
            )
            for (
                _opening_group,
                opening_item,
                _opening_label,
                _opening_jump,
                opening_combo,
            ) in self._opening_rows.get(segment, ()):
                self._set_facing_row_control_state(
                    opening_item,
                    opening_combo,
                    is_active=id(opening_combo) in active_combo_ids,
                    item_kind="opening",
                )

    def _set_facing_row_control_state(
        self,
        item: QTreeWidgetItem,
        combo: FacingSelectionCombo,
        *,
        is_active: bool,
        item_kind: str,
    ) -> None:
        enabled = is_active and len(combo.facing_options) > 1
        combo.setEnabled(enabled)
        if item_kind == "opening":
            if not combo.facing_options:
                reason = self.tr("This opening has no available facings.")
            elif len(combo.facing_options) == 1:
                reason = self.tr(
                    "This opening has only one available facing."
                )
            elif not is_active:
                reason = self.tr(
                    "Select this opening to enable facing adjustment."
                )
            else:
                reason = self.tr("Facing used for this opening")
        elif not combo.facing_options:
            reason = self.tr("This segment has no available facings.")
        elif len(combo.facing_options) == 1:
            reason = self.tr("This segment has only one available facing.")
        elif not is_active:
            reason = self.tr(
                "Select this segment to enable facing adjustment."
            )
        else:
            reason = self.tr("Facing used for this segment")
        combo.setToolTip(reason)
        cell = self._segment_tree.itemWidget(item, 3)
        if cell is not None:
            cell.setToolTip(reason)

    def _all_facing_rows(self):
        rows = [
            (segment, checkbox, combo, label, button, None)
            for segment, checkbox, combo, label, button in self._segment_rows
        ]
        rows.extend(
            (
                segment,
                opening_item,
                opening_combo,
                opening_label,
                opening_jump,
                opening_group,
            )
            for segment, opening_rows in self._opening_rows.items()
            for (
                opening_group,
                opening_item,
                opening_label,
                opening_jump,
                opening_combo,
            ) in opening_rows
        )
        return tuple(rows)

    def _selected_facing_rows(self):
        selected_rows = []
        for segment, checkbox, combo, label, button in self._segment_rows:
            selected_openings = tuple(
                row
                for row in self._opening_rows.get(segment, ())
                if self._checkbox_is_selected(row[1])
            )
            if selected_openings and self._segment_item_check_state(
                checkbox
            ) != Qt.CheckState.Checked:
                selected_rows.extend(
                    (
                        segment,
                        opening_item,
                        opening_combo,
                        opening_label,
                        opening_jump,
                        opening_group,
                    )
                    for (
                        opening_group,
                        opening_item,
                        opening_label,
                        opening_jump,
                        opening_combo,
                    ) in selected_openings
                )
            elif self._checkbox_is_selected(checkbox):
                selected_rows.append(
                    (segment, checkbox, combo, label, button, None)
                )
        return tuple(selected_rows)

    def _selected_adjustable_facing_rows(self):
        return tuple(
            row
            for row in self._selected_facing_rows()
            if len(row[2].facing_options) > 1
        )

    def _on_global_facing_changed(self, _index: int) -> None:
        if self._facing_multiselect_enabled:
            return
        selected_facing = self._global_facing_combo.currentData()
        if selected_facing == _CUSTOM_FACING:
            return
        self._global_facing_combo.set_wheel_anchor(selected_facing)
        if selected_facing == _NO_FACINGS:
            selection: tuple[int, ...] | None = ()
        elif selected_facing is None:
            selection = None
        else:
            selection = (int(selected_facing),)

        facing_changes = []
        opening_facing_changes = []
        for (
            segment,
            checkbox,
            combo,
            frame_label,
            jump_button,
            opening_group,
        ) in self._selected_adjustable_facing_rows():
            if (
                selected_facing not in (None, _NO_FACINGS)
                and int(selected_facing) not in combo.facing_options
            ):
                continue
            previous_selection = combo.selection_value()
            combo.configure(
                combo.facing_options,
                selection,
                multi_select=False,
                width_facing_options=combo.facing_options,
            )
            current_selection = combo.selection_value()
            if opening_group is None:
                self._set_row_facing_selection(segment, current_selection)
                facing_changes.append(
                    (segment, checkbox, previous_selection, current_selection)
                )
            else:
                self._set_opening_facing_selection(
                    opening_group,
                    current_selection,
                )
                opening_facing_changes.append(
                    (
                        segment,
                        checkbox,
                        opening_group,
                        previous_selection,
                        current_selection,
                    )
                )
            parent_row = next(
                (row for row in self._segment_rows if row[0] == segment),
                None,
            )
            if parent_row is not None:
                self._update_row_frames(
                    segment,
                    self._total_frame_count,
                    parent_row[2],
                    parent_row[1],
                    parent_row[3],
                    parent_row[4],
                )
        self._apply_export_facing_changes(facing_changes)
        self._apply_export_opening_facing_changes(opening_facing_changes)
        self._refresh_global_facing_control()
        self._refresh_cycle_preset_menu()
        self._notify_selection_changed()

    def _on_global_multifacing_changed(self) -> None:
        selection = (
            None
            if self._global_facing_combo.all_facings_selected
            else self._global_facing_combo.selected_facing_indices
        )
        self._apply_global_multifacing_selection(selection)

    def _on_global_all_facings_requested(self) -> None:
        self._apply_global_multifacing_selection(None)

    def _on_global_clear_facings_requested(self) -> None:
        self._apply_global_multifacing_selection(())

    def _apply_global_multifacing_selection(
        self,
        selection: tuple[int, ...] | None,
    ) -> None:
        selected_facings = set(selection or ())
        facing_changes = []
        opening_facing_changes = []
        for (
            segment,
            checkbox,
            combo,
            _frame_label,
            _jump_button,
            opening_group,
        ) in self._selected_adjustable_facing_rows():
            if not combo.facing_options:
                continue
            previous_selection = combo.selection_value()
            selected = (
                None
                if selection is None
                else tuple(
                    facing
                    for facing in combo.facing_options
                    if facing in selected_facings
                )
            )
            if selected_facings and not selected:
                continue
            row_selection = (
                None
                if selected is None
                or set(selected) == set(combo.facing_options)
                else selected
            )
            combo.configure(
                combo.facing_options,
                row_selection,
                multi_select=True,
                width_facing_options=combo.facing_options,
            )
            current_selection = combo.selection_value()
            if opening_group is None:
                self._set_row_facing_selection(segment, current_selection)
                facing_changes.append(
                    (segment, checkbox, previous_selection, current_selection)
                )
            else:
                self._set_opening_facing_selection(
                    opening_group,
                    current_selection,
                )
                opening_facing_changes.append(
                    (
                        segment,
                        checkbox,
                        opening_group,
                        previous_selection,
                        current_selection,
                    )
                )
            parent_row = next(
                (row for row in self._segment_rows if row[0] == segment),
                None,
            )
            if parent_row is not None:
                self._update_row_frames(
                    segment,
                    self._total_frame_count,
                    parent_row[2],
                    parent_row[1],
                    parent_row[3],
                    parent_row[4],
                )
        self._apply_export_facing_changes(facing_changes)
        self._apply_export_opening_facing_changes(opening_facing_changes)
        self._refresh_global_facing_control(
            preserve_multiselect_popup=True,
        )
        self._notify_selection_changed()

    def _on_facing_multiselect_toggled(self, enabled: bool) -> None:
        self._facing_multiselect_enabled = bool(enabled)
        if not enabled:
            for preset in self._cycle_presets:
                selected = self._cycle_preset_facings.get(
                    preset.identifier
                )
                if selected is None:
                    continue
                available = set(self._preset_available_facings(preset))
                chosen = set(selected) & available
                if chosen == available:
                    self._cycle_preset_facings[preset.identifier] = None
                elif len(chosen) > 1:
                    self._cycle_preset_facings[preset.identifier] = (
                        min(chosen),
                    )
        facing_changes = []
        opening_facing_changes = []
        for segment, checkbox, combo, frame_label, jump_button in self._segment_rows:
            previous_selection = combo.selection_value()
            selection = previous_selection
            if not enabled and selection is not None:
                if set(selection) == set(combo.facing_options):
                    selection = None
                elif selection:
                    selection = (selection[0],)
            combo.configure(
                combo.facing_options,
                selection,
                multi_select=enabled,
                width_facing_options=combo.facing_options,
            )
            self._set_row_facing_selection(
                segment,
                combo.selection_value(),
            )
            self._update_row_frames(
                segment,
                self._total_frame_count,
                combo,
                checkbox,
                frame_label,
                jump_button,
            )
            facing_changes.append(
                (segment, checkbox, previous_selection, combo.selection_value())
            )
            for (
                opening_group,
                opening_item,
                _opening_label,
                _opening_jump,
                opening_combo,
            ) in self._opening_rows.get(segment, ()):
                previous_opening_selection = opening_combo.selection_value()
                opening_selection = previous_opening_selection
                if not enabled and opening_selection is not None:
                    if set(opening_selection) == set(opening_combo.facing_options):
                        opening_selection = None
                    elif opening_selection:
                        opening_selection = (opening_selection[0],)
                opening_combo.configure(
                    opening_combo.facing_options,
                    opening_selection,
                    multi_select=enabled,
                    width_facing_options=opening_combo.facing_options,
                )
                current_opening_selection = opening_combo.selection_value()
                self._set_opening_facing_selection(
                    opening_group,
                    current_opening_selection,
                )
                opening_facing_changes.append(
                    (
                        segment,
                        opening_item,
                        opening_group,
                        previous_opening_selection,
                        current_opening_selection,
                    )
                )
        self._apply_export_facing_changes(facing_changes)
        self._apply_export_opening_facing_changes(opening_facing_changes)
        self._refresh_global_facing_control()
        self._notify_selection_changed()
        self._refresh_cycle_preset_menu()

    def _update_row_frames(
        self,
        segment: ShpFrameSegment,
        total_frame_count: int,
        combo: FacingSelectionCombo,
        checkbox: QTreeWidgetItem,
        frame_label: QLabel,
        jump_button: QPushButton,
    ) -> None:
        frame_numbers = self._segment_frame_numbers(
            segment,
            combo.selection_value(),
        )
        self._set_item_frame_numbers(checkbox, frame_numbers)
        checkbox.setText(
            0,
            self._segment_display_name(segment)
        )
        frame_label.setText(
            self.tr("Frames: {0} ({1} frames)").format(
                _format_frame_ranges(frame_numbers),
                len(frame_numbers),
            )
        )
        frame_label.setToolTip(frame_label.text())
        checkbox.setData(
            0,
            _SEGMENT_FRAME_RANGE_ROLE,
            frame_label.text(),
        )
        checkbox.setToolTip(
            0,
            "\n".join(
                value
                for value in (
                    checkbox.data(0, _SEGMENT_SOURCE_TOOLTIP_ROLE),
                    frame_label.text(),
                )
                if value
            ),
        )
        if frame_numbers:
            jump_frame = frame_numbers[0]
            jump_button.setProperty("frameNumber", jump_frame)
            jump_button.setEnabled(True)
            jump_button.setToolTip(
                self.tr("Go to frame {0}").format(jump_frame)
            )
        else:
            jump_button.setProperty("frameNumber", 0)
            jump_button.setEnabled(False)

        for (
            opening_group,
            _opening_item,
            opening_label,
            opening_jump,
            opening_combo,
        ) in self._opening_rows.get(segment, ()):
            opening_frames = self._opening_frame_numbers(
                opening_group,
                opening_combo.selection_value(),
            )
            self._set_item_frame_numbers(_opening_item, opening_frames)
            opening_label.setText(
                self.tr("Frames: {0} ({1} frames)").format(
                    _format_frame_ranges(opening_frames),
                    len(opening_frames),
                )
            )
            opening_label.setToolTip(opening_label.text())
            _opening_item.setData(
                0,
                _SEGMENT_FRAME_RANGE_ROLE,
                opening_label.text(),
            )
            _opening_item.setToolTip(
                0,
                "\n".join(
                    value
                    for value in (
                        _opening_item.data(
                            0,
                            _SEGMENT_SOURCE_TOOLTIP_ROLE,
                        ),
                        opening_label.text(),
                    )
                    if value
                ),
            )
            if opening_frames:
                jump_frame = opening_frames[0]
                opening_jump.setProperty(
                    "frameNumber",
                    jump_frame,
                )
                opening_jump.setEnabled(True)
                opening_jump.setToolTip(
                    self.tr("Go to frame {0}").format(jump_frame)
                )
            else:
                opening_jump.setProperty("frameNumber", 0)
                opening_jump.setEnabled(False)
        group_item = self._frame_range_group_by_segment.get(segment)
        if group_item is not None:
            self._update_frame_range_group_label(group_item)
        self._refresh_current_frame_highlights()

    def _set_item_frame_numbers(
        self,
        item: QTreeWidgetItem,
        frame_numbers: tuple[int, ...],
    ) -> None:
        item_id = id(item)
        self._frame_base_foregrounds.setdefault(
            item_id,
            QBrush(item.foreground(0)),
        )
        self._frame_base_fonts.setdefault(item_id, QFont(item.font(0)))
        self._frame_numbers_by_item[item_id] = (
            item,
            frozenset(frame_numbers),
        )

    def _refresh_current_frame_highlights(self) -> None:
        frame_number = self._current_frame_number
        matching_items = (
            {
                item_id: item
                for item_id, (item, frame_numbers)
                in self._frame_numbers_by_item.items()
                if frame_number in frame_numbers
            }
            if frame_number is not None
            else {}
        )
        palette = self._segment_tree.palette()
        accent_brush = QBrush(palette.brush(QPalette.ColorRole.Link))
        for item_id, item in self._current_frame_highlight_items.items():
            if item_id not in matching_items:
                item.setForeground(
                    0,
                    self._frame_base_foregrounds.get(item_id, QBrush()),
                )
                item.setFont(
                    0,
                    self._frame_base_fonts.get(item_id, QFont()),
                )
        for item_id, item in matching_items.items():
            if item_id not in self._current_frame_highlight_items:
                item.setForeground(0, accent_brush)
                font = QFont(self._frame_base_fonts.get(item_id, QFont()))
                font.setBold(True)
                item.setFont(0, font)
        self._current_frame_highlight_items = matching_items

    def _on_segment_tree_item_changed(
        self,
        item: QTreeWidgetItem,
        column: int,
    ) -> None:
        if column != 0:
            return
        state = item.checkState(0)
        previous_state = self._last_segment_check_states.get(id(item), state)
        self._last_segment_check_states[id(item)] = state
        if state == previous_state:
            return
        item_value = item.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(item_value, ShpFrameSegment):
            self._forget_preset_associations(
                self._preset_source_key(item_value, None)
            )
            self._capture_export_explicit_check_states()
            if self._export_explicit_check_states is not None:
                self._export_explicit_check_states[id(item)] = state
            self._on_selection_changed(item_value, item, previous_state)
            return
        parent = item.parent()
        if (
            parent is not None
            and isinstance(
                parent.data(0, Qt.ItemDataRole.UserRole),
                ShpFrameSegment,
            )
        ):
            for member, opening in item_value:
                self._forget_preset_associations(
                    self._preset_source_key(member, opening)
                )
            self._capture_export_explicit_check_states()
            if self._export_explicit_check_states is not None:
                self._export_explicit_check_states[id(item)] = state
            self._on_opening_selection_changed(parent, item)

    def _on_opening_selection_changed(
        self,
        segment_item: QTreeWidgetItem,
        opening_item: QTreeWidgetItem,
    ) -> None:
        segment = segment_item.data(0, Qt.ItemDataRole.UserRole)
        opening_group = opening_item.data(0, Qt.ItemDataRole.UserRole)
        if (
            not isinstance(segment, ShpFrameSegment)
            or not isinstance(opening_group, tuple)
        ):
            return
        parent_row = next(
            (row for row in self._segment_rows if row[1] is segment_item),
            None,
        )
        opening_row = next(
            (
                opening_row
                for opening_row in self._opening_rows.get(segment, ())
                if opening_row[1] is opening_item
            ),
            None,
        )
        if parent_row is None or opening_row is None:
            return
        segment, _item, _parent_combo, _label, _button = parent_row
        _group, _item, _label, _button, opening_combo = opening_row
        selected = self._checkbox_is_selected(opening_item)
        if self._export_filter_mode:
            candidate_frames = set(
                self._export_candidate_opening_frames(
                    opening_group,
                    opening_combo.selection_value(),
                )
            )
            if not self._multiple_selection_enabled:
                if selected:
                    self._export_frame_filter = candidate_frames
                else:
                    self._export_frame_filter.difference_update(
                        candidate_frames
                    )
            elif selected:
                self._export_frame_filter.update(candidate_frames)
            else:
                preserved_frames = self._selected_export_frame_coverage(
                    excluding_opening_items=(opening_item,),
                )
                self._export_frame_filter.difference_update(
                    candidate_frames - preserved_frames
                )
            self._publish_export_frame_filter()
            self._refresh_export_checkbox_states()
        else:
            if selected and not self._multiple_selection_enabled:
                for other_segment, other_item, *_rest in self._segment_rows:
                    if other_item is not segment_item:
                        self._set_segment_item_check_state(
                            other_item,
                            Qt.CheckState.Unchecked,
                        )
                        self._set_opening_items_check_state(
                            other_segment,
                            Qt.CheckState.Unchecked,
                        )
                for _group, child_item, _label, _button, _combo in (
                    self._opening_rows.get(segment, ())
                ):
                    if child_item is not opening_item:
                        self._set_segment_item_check_state(
                            child_item,
                            Qt.CheckState.Unchecked,
                        )
            child_selected = any(
                self._checkbox_is_selected(child_item)
                for _group, child_item, _label, _button, _combo
                in self._opening_rows.get(segment, ())
            )
            self._set_segment_item_check_state(
                segment_item,
                Qt.CheckState.PartiallyChecked
                if child_selected
                else Qt.CheckState.Unchecked,
            )
        if selected:
            self._last_selected_segment = segment
        self._refresh_global_facing_control()
        self._notify_selection_changed()

    def _on_selection_changed(
        self,
        segment: ShpFrameSegment,
        item: QTreeWidgetItem,
        previous_state: Qt.CheckState,
    ) -> None:
        row = next(
            (
                (row_segment, row_item, combo)
                for row_segment, row_item, combo, *_rest
                in self._segment_rows
                if row_item is item
            ),
            None,
        )
        if row is None:
            return
        segment, checkbox, combo = row
        selected = self._checkbox_is_selected(checkbox)
        state = self._segment_item_check_state(checkbox)
        if state in {Qt.CheckState.Checked, Qt.CheckState.Unchecked}:
            self._set_opening_items_check_state(
                segment,
                Qt.CheckState.Unchecked,
            )
        if self._export_filter_mode:
            candidate_frames = set(
                self._export_candidate_frames(
                    segment,
                    combo.selection_value(),
                )
            )
            if not self._multiple_selection_enabled:
                if selected:
                    self._export_frame_filter = candidate_frames
                else:
                    self._export_frame_filter.difference_update(
                        candidate_frames
                    )
            elif selected:
                self._export_frame_filter.update(candidate_frames)
            else:
                preserved_frames = self._selected_export_frame_coverage(
                    excluding_segments=(segment,)
                )
                self._export_frame_filter.difference_update(
                    candidate_frames - preserved_frames
                )
            self._publish_export_frame_filter()
            self._refresh_export_checkbox_states()
        if selected:
            self._last_selected_segment = segment
        if selected and not self._multiple_selection_enabled and not self._export_filter_mode:
            for other_segment, row_item, *_rest in self._segment_rows:
                if row_item is not checkbox:
                    self._set_segment_item_check_state(
                        row_item,
                        Qt.CheckState.Unchecked,
                    )
                    self._set_opening_items_check_state(
                        other_segment,
                        Qt.CheckState.Unchecked,
                    )
        elif (
            not self._export_filter_mode
            and state == Qt.CheckState.PartiallyChecked
            and previous_state == Qt.CheckState.Unchecked
        ):
            self._set_segment_item_check_state(
                checkbox,
                Qt.CheckState.Unchecked,
            )
        self._refresh_global_facing_control()
        self._notify_selection_changed()

    def _notify_selection_changed(self) -> None:
        selected_keys = {
            (selection.segment, selection.opening)
            for selection in self._selected_segments()
        }
        for preset in self._cycle_presets:
            source_keys = (
                self._preset_source_key(
                    preset.action.segment,
                    preset.action.opening,
                ),
                self._preset_source_key(
                    preset.resting.segment,
                    preset.resting.opening,
                ),
            )
            if any(
                preset.identifier in self._preset_ids_by_source.get(key, set())
                for key in source_keys
            ) and not all(key in selected_keys for key in source_keys):
                self._forget_preset_identifier(preset.identifier)
        selected = self._selected_segments()
        selected_by_source = {
            self._preset_source_key(selection.segment, selection.opening): selection
            for selection in selected
        }
        for preset in self._cycle_presets:
            source_keys = (
                self._preset_source_key(
                    preset.action.segment,
                    preset.action.opening,
                ),
                self._preset_source_key(
                    preset.resting.segment,
                    preset.resting.opening,
                ),
            )
            if not all(
                preset.identifier in self._preset_ids_by_source.get(key, set())
                for key in source_keys
            ):
                continue
            action_selection = selected_by_source.get(source_keys[0])
            if action_selection is not None:
                self._cycle_preset_facings[preset.identifier] = (
                    action_selection.facing_indices
                )
        self._refresh_selection_buttons()
        if (
            not self._export_filter_mode
            and selected
            and not self._multiple_selection_enabled
            and self._other_frame_checkbox.isChecked()
        ):
            blocker = QSignalBlocker(self._other_frame_checkbox)
            self._other_frame_checkbox.setChecked(False)
            del blocker
        self._selection_changed(
            selected,
            self._other_frame_checkbox.isChecked(),
        )
        self._refresh_cycle_preset_checks()
        self._apply_cycle_status()

    def _forget_preset_associations(
        self,
        source_key: tuple[
            ShpFrameSegment,
            ShpFrameSegmentOpening | None,
        ],
    ) -> None:
        for preset_id in tuple(self._preset_ids_by_source.pop(source_key, ())):
            self._forget_preset_identifier(preset_id)

    def _forget_preset_identifier(self, preset_id: str) -> None:
        for source_key, preset_ids in tuple(self._preset_ids_by_source.items()):
            preset_ids.discard(preset_id)
            if not preset_ids:
                self._preset_ids_by_source.pop(source_key, None)

    def _refresh_selection_buttons(self) -> None:
        selectable_rows = tuple(
            checkbox
            for _segment, checkbox, *_rest in self._segment_rows
            if self._checkbox_is_enabled(checkbox)
        )
        other_selectable = (
            self._other_frame_checkbox.isEnabled()
        )
        self._select_all_button.setEnabled(
            any(
                self._segment_item_check_state(checkbox)
                != Qt.CheckState.Checked
                for checkbox in selectable_rows
            )
            or other_selectable
            and self._other_frame_checkbox.checkState()
            != Qt.CheckState.Checked
        )
        self._clear_button.setEnabled(
            any(
                self._checkbox_is_selected(checkbox)
                for checkbox in selectable_rows
            )
            or other_selectable
            and self._checkbox_is_selected(self._other_frame_checkbox)
        )

    def _select_all(self) -> None:
        if not self._segment_rows and not (
            self._other_frame_checkbox.isEnabled()
        ):
            return
        if not self._multiple_selection_enabled:
            self._multiple_selection_checkbox.setChecked(True)
        for _segment, item, *_rest in self._segment_rows:
            self._set_segment_item_check_state(
                item,
                Qt.CheckState.Checked,
            )
        if not self._export_filter_mode:
            for segment, *_rest in self._segment_rows:
                self._set_opening_items_check_state(
                    segment,
                    Qt.CheckState.Unchecked,
                )
        if self._export_filter_mode:
            blocker = QSignalBlocker(self._other_frame_checkbox)
            self._other_frame_checkbox.setCheckState(
                Qt.CheckState.Checked
            )
            del blocker
        elif self._other_frame_checkbox.isEnabled():
            self._other_frame_checkbox.setChecked(True)
        self._change_export_frames_for_rows(include=True)
        self._last_selected_segment = (
            self._segment_rows[-1][0] if self._segment_rows else None
        )
        self._refresh_global_facing_control()
        self._notify_selection_changed()

    def _on_multiple_selection_toggled(self, enabled: bool) -> None:
        self._multiple_selection_enabled = bool(enabled)
        if enabled:
            self._refresh_global_facing_control()
            return

        active_preset = next(
            (
                preset
                for preset in reversed(self._cycle_presets)
                if all(
                    preset.identifier
                    in self._preset_ids_by_source.get(
                        self._preset_source_key(
                            selection.segment,
                            selection.opening,
                        ),
                        set(),
                    )
                    for selection in (preset.action, preset.resting)
                )
            ),
            None,
        )
        if active_preset is not None:
            self._capture_export_explicit_check_states()
            self._clear_tree_selection()
            self._preset_ids_by_source.clear()
            for selection in (active_preset.action, active_preset.resting):
                key = self._preset_source_key(
                    selection.segment,
                    selection.opening,
                )
                self._preset_ids_by_source[key] = {
                    active_preset.identifier
                }
                self._set_tree_source_selected(selection, True)
            if self._export_filter_mode:
                other_frames = self._other_export_candidate_frames()
                keep_other = (
                    other_frames & self._export_frame_filter
                    if self._checkbox_is_selected(self._other_frame_checkbox)
                    else set()
                )
                preset_frames = {
                    frame_number
                    for selection in self._selected_segments()
                    for frame_number in (
                        self._export_candidate_opening_frames(
                            ((selection.segment, selection.opening),),
                            selection.facing_indices,
                        )
                        if selection.opening is not None
                        else self._export_candidate_frames(
                            selection.segment,
                            selection.facing_indices,
                        )
                    )
                }
                self._export_frame_filter = preset_frames | keep_other
                self._publish_export_frame_filter()
                self._refresh_export_checkbox_states()
            self._refresh_global_facing_control()
            self._refresh_cycle_preset_checks()
            self._notify_selection_changed()
            return

        if self._export_filter_mode:
            selected = self._selected_segments()
            selected_rows = tuple(
                row
                for row in self._segment_rows
                if self._checkbox_is_selected(row[1])
            )
            keep_row = next(
                (
                    row
                    for row in selected_rows
                    if row[0] == self._last_selected_segment
                ),
                selected_rows[-1] if selected_rows else None,
            )
            keep_segment = keep_row[0] if keep_row is not None else None
            if keep_row is not None:
                segment, checkbox, combo, *_rest = keep_row
                keep_selection = next(
                    (
                        selection
                        for selection in reversed(selected)
                        if selection.segment == segment
                    ),
                    None,
                )
                if keep_selection is not None and keep_selection.opening is not None:
                    opening_row = next(
                        (
                            opening_row
                            for opening_row in self._opening_rows.get(segment, ())
                            if any(
                                member == keep_selection.segment
                                and opening == keep_selection.opening
                                for member, opening in opening_row[0]
                            )
                        ),
                        None,
                    )
                    candidate_frames = (
                        set(
                            self._export_candidate_opening_frames(
                                opening_row[0],
                                opening_row[4].selection_value(),
                            )
                        )
                        if opening_row is not None
                        else set()
                    )
                    if opening_row is not None and self._segment_item_check_state(
                        opening_row[1]
                    ) == Qt.CheckState.PartiallyChecked:
                        candidate_frames.intersection_update(
                            self._export_frame_filter
                        )
                else:
                    candidate_frames = set(
                        self._export_candidate_frames(
                            segment,
                            combo.selection_value(),
                        )
                    )
                    if self._segment_item_check_state(checkbox) == Qt.CheckState.PartiallyChecked:
                        candidate_frames.intersection_update(
                            self._export_frame_filter
                        )
                    elif self._segment_item_check_state(checkbox) == Qt.CheckState.Unchecked:
                        candidate_frames.clear()
                self._export_frame_filter = candidate_frames
            else:
                other_frames = set(self._other_export_candidate_frames())
                if (
                    self._other_frame_checkbox.checkState()
                    == Qt.CheckState.PartiallyChecked
                ):
                    other_frames.intersection_update(
                        self._export_frame_filter
                    )
                elif (
                    self._other_frame_checkbox.checkState()
                    == Qt.CheckState.Unchecked
                ):
                    other_frames.clear()
                self._export_frame_filter = other_frames
            self._last_selected_segment = keep_segment
            self._publish_export_frame_filter()
            self._refresh_export_checkbox_states()
            self._refresh_global_facing_control()
            self._notify_selection_changed()
            return

        selected = self._selected_segments()
        selected_segments = {item.segment for item in selected}
        keep_segment = (
            self._last_selected_segment
            if self._last_selected_segment in selected_segments
            else (selected[-1].segment if selected else None)
        )
        keep_selection = next(
            (
                selection
                for selection in reversed(selected)
                if selection.segment == keep_segment
            ),
            None,
        )
        for segment, checkbox, _combo, _label, _button in self._segment_rows:
            if segment != keep_segment:
                self._set_segment_item_check_state(
                    checkbox,
                    Qt.CheckState.Unchecked,
                )
                self._set_opening_items_check_state(
                    segment,
                    Qt.CheckState.Unchecked,
                )
                continue
            if keep_selection is None or keep_selection.opening is None:
                self._set_segment_item_check_state(
                    checkbox,
                    Qt.CheckState.Checked,
                )
                self._set_opening_items_check_state(
                    segment,
                    Qt.CheckState.Unchecked,
                )
                continue
            self._set_segment_item_check_state(
                checkbox,
                Qt.CheckState.PartiallyChecked,
            )
            for (
                opening_group,
                opening_item,
                _label,
                _button,
                _combo,
            ) in (
                self._opening_rows.get(segment, ())
            ):
                is_kept = any(
                    member == keep_selection.segment
                    and opening == keep_selection.opening
                    for member, opening in opening_group
                )
                self._set_segment_item_check_state(
                    opening_item,
                    Qt.CheckState.Checked
                    if is_kept
                    else Qt.CheckState.Unchecked,
                )
        self._last_selected_segment = keep_segment
        self._refresh_global_facing_control()
        self._notify_selection_changed()

    def _clear_selection(self) -> None:
        for segment, item, _combo, _label, _button in self._segment_rows:
            self._set_segment_item_check_state(
                item,
                Qt.CheckState.Unchecked,
            )
            self._set_opening_items_check_state(
                segment,
                Qt.CheckState.Unchecked,
            )
        if self._export_filter_mode:
            blocker = QSignalBlocker(self._other_frame_checkbox)
            self._other_frame_checkbox.setCheckState(
                Qt.CheckState.Unchecked
            )
            del blocker
        else:
            blocker = QSignalBlocker(self._other_frame_checkbox)
            self._other_frame_checkbox.setChecked(False)
            del blocker
        self._change_export_frames_for_rows(include=False)
        self._last_selected_segment = None
        self._refresh_selection_buttons()
        self._status.set_message("")
        self._refresh_global_facing_control()
        self._notify_selection_changed()

    def _jump_to(
        self,
        frame_number: int,
        checkbox: QTreeWidgetItem,
    ) -> None:
        if not self._checkbox_is_selected(checkbox):
            checkbox.setCheckState(0, Qt.CheckState.Checked)
        if not self._jump_requested(frame_number):
            self._status.set_message(
                self.tr(
                    "The frame is outside the current preview selection."
                ),
                kind="warning",
            )
