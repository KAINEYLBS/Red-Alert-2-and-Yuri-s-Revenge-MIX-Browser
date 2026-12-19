from __future__ import annotations

from concurrent.futures import Executor
import logging
import math
from bisect import bisect_left
from collections.abc import Callable, Sequence
from fractions import Fraction
from functools import lru_cache
from html import escape
from uuid import uuid4

from PySide6.QtCore import (
    QAbstractListModel,
    QAbstractTableModel,
    QCoreApplication,
    QEvent,
    QItemSelectionModel,
    QModelIndex,
    QPoint,
    QPointF,
    QRect,
    QSignalBlocker,
    QSize,
    QT_TRANSLATE_NOOP,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QBrush,
    QColor,
    QIcon,
    QImage,
    QMatrix4x4,
    QMouseEvent,
    QOpenGLContext,
    QOpenGLFunctions,
    QPainter,
    QPalette,
    QPen,
    QPixmap,
    QWheelEvent,
    QStandardItem,
    QStandardItemModel,
    QVector3D,
    QVector4D,
)
from PySide6.QtOpenGL import (
    QOpenGLBuffer,
    QOpenGLShaderProgram,
    QOpenGLTexture,
)
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialogButtonBox as QtDialogButtonBox,
    QFrame,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsView,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QScrollBar,
    QSpinBox,
    QSlider,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QStyleOptionComboBox,
    QStyleOptionViewItem,
    QStylePainter,
    QStyledItemDelegate,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QTreeView,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid as is_qobject_valid

from mix_browser.features.archive.dat_format import DatRecord
from mix_browser.features.browser.asset_preview import (
    DEFAULT_SHP_SHADOW_COLOR,
    EntryPreviewResult,
    PALETTE_GROUPS,
    PALETTE_SELECTION_STAGES,
    PALETTE_USE_GROUPS,
    PaletteOption,
    VoxelModel,
    indexed_frame_image,
    indexed_shp_frame_with_shadow_image,
    normalize_shp_shadow_color,
)
from mix_browser.features.browser.animation_timing import (
    ANIMATION_LOOP_FOLLOW_SEGMENT,
    ANIMATION_LOOP_IGNORE_SEGMENT,
    ANIMATION_PLAYBACK_FIXED,
    ANIMATION_PLAYBACK_RA2_YR,
    DEFAULT_ANIMATION_CUSTOM_SPEED_FPS,
    DEFAULT_ANIMATION_FIXED_INTERVAL_MS,
    DEFAULT_ANIMATION_LOOP_ENABLED,
    DEFAULT_ANIMATION_GAME_MODE,
    DEFAULT_ANIMATION_PLAYBACK_MODE,
    DEFAULT_ANIMATION_SPEED_LEVEL,
    MAX_ANIMATION_FIXED_INTERVAL_MS,
    MAX_CUSTOM_ANIMATION_FPS,
    RA2_YR_GAME_SPEED_FPS,
    animation_playback_rate,
    animation_rate_delay_ticks,
    effective_animation_frame_rate,
    effective_frame_delay_playback_rate,
    normalized_rate_ticks,
    normalize_animation_playback_preferences,
    normalize_animation_loop_mode,
)
from mix_browser.features.browser.document_preview import (
    DecodedDocument,
    DocumentPreviewPane,
)
from mix_browser.features.browser.user_preferences import (
    browser_preference_tooltip,
)
from mix_browser.features.browser.frame_number_picker import (
    FrameNumberPickerControl,
)
from mix_browser.features.browser.palette_naming_guide import (
    PaletteNamingGuideDialog,
)
from mix_browser.features.browser.shp_segment_dialog import (
    ShpFrameSegmentsDialog,
)
from mix_browser.features.browser.shp_sequences import (
    ShpFrameSegment,
    ShpFrameSegmentOpening,
    ShpFrameSegmentSelection,
    ShpFrameTimingResolution,
    is_shp_shadow_frame,
    resolve_shp_animation_loop_indices,
    shp_animation_sequence_indices,
    resolve_shp_frame_timing,
    shp_frame_segment_timing_selections,
)
from mix_browser.features.browser.shp_frame_export import (
    shp_export_frame_is_empty,
)
from mix_browser.features.browser.shp_game_cycle import (
    ShpGameCyclePlan,
    resolve_shp_game_cycle_plan,
)
from mix_browser.features.browser.vlc_video_player import VlcMediaPlayer
from mix_browser.features.browser.voxel_renderer import (
    VoxelRendererResources,
    create_voxel_shader_program,
)
from mix_browser.shared.button_style import (
    ApplicationDialogButtonBox as QDialogButtonBox,
    ApplicationPushButton as QPushButton,
    ApplicationToolButton as QToolButton,
    configure_dialog_button,
)
from mix_browser.shared.application_style import (
    BROWSER_TOOLBAR_CONTROL_HEIGHT,
    set_table_header_fill_enabled,
)
from mix_browser.shared.scrollbar import install_shape_aware_scrollbars
from mix_browser.shared.table_style import TABLE_ROW_HEIGHT
from mix_browser.shared.popup_controls import (
    CHECK_ICON_PATH,
    RoundedComboBox,
    RoundedMenu,
    elide_popup_combo_label,
    popup_combo_label_text_width,
    popup_combo_width_for_candidates,
    set_popup_combo_width,
)
from mix_browser.shared.interaction_help import (
    InteractionHelpButton,
    InteractionHelpCatalog,
    bind_question_mark_popup,
)
from mix_browser.shared.task_progress_dialog import (
    ProgressMode,
    TaskProgressController,
    TaskProgressDialog,
)
from mix_browser.shared.window_chrome import (
    ApplicationColorDialog,
    ApplicationDialog as QDialog,
)
from mix_browser.shared.application_logging import QtOpenGLResourceDiagnostics
from mix_browser.shared.window_overlay import place_overlay_above_owner


_LOGGER = logging.getLogger(__name__)


# @arch mix-browser.animation-config-section-preview utility | en: Extracts complete INI sections for the animation timing configuration preview | zh: 为动画计时配置预览提取完整 INI section
def _animation_config_sections(
    text: str,
) -> dict[str, list[tuple[str, ...]]]:
    sections: dict[str, list[tuple[str, ...]]] = {}
    current_name = ""
    current_lines: list[str] = []

    def save_current() -> None:
        if current_name:
            sections.setdefault(current_name, []).append(tuple(current_lines))

    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and "]" in stripped:
            save_current()
            current_name = stripped[1 : stripped.index("]")].strip()
            current_lines = [line]
        elif current_name:
            current_lines.append(line)
    save_current()
    return sections


def _animation_config_line_key(line: str) -> str:
    stripped = line.strip()
    if not stripped or stripped.startswith((";", "#", "//", "[")):
        return ""
    return (line.split("=", 1)[0] if "=" in line else stripped).strip().casefold()


def _animation_config_line_is_highlighted(
    line: str,
    highlighted_keys: set[str],
) -> bool:
    if _animation_config_line_key(line) in highlighted_keys:
        return True
    if "!image" not in highlighted_keys:
        return False
    raw_key = (line.split("=", 1)[0] if "=" in line else line).strip()
    return raw_key == "Image"


def _animation_config_source_keys(value: str) -> set[str]:
    keys: set[str] = set()
    for part in value.split("/"):
        key = part.strip()
        if not key:
            continue
        components = (key, key.rsplit(".", 1)[-1]) if "." in key else (key,)
        for component in components:
            keys.add("!image" if component == "Image" else component.casefold())
    return keys


_GL_DEPTH_TEST = 0x0B71
_GL_LEQUAL = 0x0203
_GL_DEPTH_BUFFER_BIT = 0x00000100
_GL_FLOAT = 0x1406
_GL_TRIANGLES = 0x0004
_PALETTE_APPLIED_INDEX_PROPERTY = "appliedPaletteIndex"
_SHP_EXPORT_OUTPUT_EMPHASIS_PROPERTY = "shpExportOutputEmphasis"
# Keep descriptive palette names compact; the popup retains full candidate names.
_MAX_PREVIEW_PALETTE_COMBO_WIDTH = 140
_ANIMATION_SEQUENCE_FORWARD = "forward"
_ANIMATION_SEQUENCE_REVERSE = "reverse"
_ANIMATION_SEQUENCE_FORWARD_REVERSE = "forward-reverse"
_ANIMATION_SEQUENCE_REVERSE_FORWARD = "reverse-forward"
_ANIMATION_SEQUENCE_OPTIONS = (
    (_ANIMATION_SEQUENCE_FORWARD, QT_TRANSLATE_NOOP("EntryPreviewPane", "Forward")),
    (_ANIMATION_SEQUENCE_REVERSE, QT_TRANSLATE_NOOP("EntryPreviewPane", "Reverse")),
    (
        _ANIMATION_SEQUENCE_FORWARD_REVERSE,
        QT_TRANSLATE_NOOP("EntryPreviewPane", "Forward then reverse"),
    ),
    (
        _ANIMATION_SEQUENCE_REVERSE_FORWARD,
        QT_TRANSLATE_NOOP("EntryPreviewPane", "Reverse then forward"),
    ),
)


# @arch mix-browser.preview-frame-number-model component | en: Supplies frame numbers to the preview selector without allocating one item per frame | zh: 向预览选择器按需提供帧编号，避免逐帧创建条目
class _FrameNumberModel(QAbstractListModel):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._frame_numbers: Sequence[int] = ()
        self.minimum_frame_number: int | None = None
        self.maximum_frame_number: int | None = None

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._frame_numbers)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if (
            not index.isValid()
            or not 0 <= index.row() < len(self._frame_numbers)
        ):
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return str(self._frame_numbers[index.row()])
        if role == Qt.ItemDataRole.UserRole:
            return self._frame_numbers[index.row()]
        return None

    def set_frame_numbers(self, frame_numbers: Sequence[int]) -> None:
        self.beginResetModel()
        self._frame_numbers = frame_numbers
        if frame_numbers:
            if isinstance(frame_numbers, range):
                first = frame_numbers[0]
                last = frame_numbers[-1]
                self.minimum_frame_number = min(first, last)
                self.maximum_frame_number = max(first, last)
            else:
                self.minimum_frame_number = min(frame_numbers)
                self.maximum_frame_number = max(frame_numbers)
        else:
            self.minimum_frame_number = None
            self.maximum_frame_number = None
        self.endResetModel()

    def row_for_frame_number(self, frame_number: int) -> int:
        row = bisect_left(self._frame_numbers, frame_number)
        if (
            row < len(self._frame_numbers)
            and self._frame_numbers[row] == frame_number
        ):
            return row
        try:
            return self._frame_numbers.index(frame_number)
        except ValueError:
            pass
        return -1


# @arch mix-browser.palette-choice-control component | en: Displays a selected palette and opens the palette tree | zh: 显示当前色盘并打开色盘树
class _PaletteComboBox(QComboBox):
    palette_step_requested = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._display_text = ""
        self._popup_open_on_press: bool | None = None
        self._wheel_delta_remainder = 0

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._popup_open_on_press = self.view().isVisible()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        popup_open_on_press = self._popup_open_on_press
        self._popup_open_on_press = None
        super().mouseReleaseEvent(event)
        if (
            event.button() == Qt.MouseButton.LeftButton
            and popup_open_on_press is not None
            and self.rect().contains(event.position().toPoint())
        ):
            should_be_open = not popup_open_on_press
            if self.view().isVisible() != should_be_open:
                if should_be_open:
                    self.showPopup()
                else:
                    self.hidePopup()

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y() or event.pixelDelta().y()
        if not delta:
            event.ignore()
            return
        self._wheel_delta_remainder += delta
        steps = int(self._wheel_delta_remainder / 120)
        self._wheel_delta_remainder -= steps * 120
        if steps:
            self.palette_step_requested.emit(-steps)
        event.accept()

    def set_display_text(self, text: str) -> None:
        self.setToolTip(text)
        if text == self._display_text:
            return
        self._display_text = text
        self.setAccessibleName(text or self.tr("Palette"))
        self.update()

    def paintEvent(self, event) -> None:
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        text_width = popup_combo_label_text_width(self)
        option.currentText = elide_popup_combo_label(
            self._display_text,
            self.font(),
            text_width,
        )
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)


class _PaletteTreeView(QTreeView):
    def mousePressEvent(self, event: QMouseEvent) -> None:
        index = self.indexAt(event.position().toPoint())
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._is_expandable_group(index)
        ):
            self.setExpanded(index, not self.isExpanded(index))
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._is_expandable_group(self.indexAt(event.position().toPoint())):
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if self._is_expandable_group(self.indexAt(event.position().toPoint())):
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def _is_expandable_group(self, index: QModelIndex) -> bool:
        model = self.model()
        return (
            index.isValid()
            and model is not None
            and model.rowCount(index) > 0
            and not index.flags() & Qt.ItemFlag.ItemIsSelectable
        )


class _PaletteTreeItemDelegate(QStyledItemDelegate):
    def __init__(self, view: QTreeView) -> None:
        super().__init__(view)
        self._view = view
        self._viewport = view.viewport()
        self._check_icon = QIcon(str(CHECK_ICON_PATH))
        self._hovered_index = QModelIndex()
        view.setMouseTracking(True)
        self._viewport.setMouseTracking(True)
        self._viewport.installEventFilter(self)
        model = view.model()
        if model is not None:
            model.modelReset.connect(self._on_model_reset)

    def eventFilter(self, watched, event) -> bool:
        if not is_qobject_valid(self) or not is_qobject_valid(self._view):
            return False
        if watched is self._viewport:
            if not is_qobject_valid(self._viewport):
                return False
            if event.type() == QEvent.Type.MouseMove and isinstance(
                event, QMouseEvent
            ):
                index = self._view.indexAt(event.position().toPoint())
                if (
                    not index.isValid()
                    or not index.flags() & Qt.ItemFlag.ItemIsSelectable
                ):
                    index = QModelIndex()
                self._set_hovered_index(index)
            elif event.type() == QEvent.Type.Leave:
                self._set_hovered_index(QModelIndex())
            return False
        return super().eventFilter(watched, event)

    def paint(self, painter, option, index: QModelIndex) -> None:
        item_option = QStyleOptionViewItem(option)
        self.initStyleOption(item_option, index)
        if not index.flags() & Qt.ItemFlag.ItemIsSelectable:
            item_option.state &= ~(
                QStyle.StateFlag.State_Selected
                | QStyle.StateFlag.State_MouseOver
            )
        elif index == self._hovered_index:
            item_option.state |= QStyle.StateFlag.State_MouseOver
        else:
            item_option.state &= ~QStyle.StateFlag.State_MouseOver
        super().paint(painter, item_option, index)
        if (
            index.flags() & Qt.ItemFlag.ItemIsSelectable
            and index.data(Qt.ItemDataRole.UserRole)
            == self._view.property(_PALETTE_APPLIED_INDEX_PROPERTY)
            and not self._check_icon.isNull()
        ):
            icon_size = 16
            icon_rect = QRect(
                max(
                    self._view.viewport().rect().left(),
                    item_option.rect.left() - 8,
                ),
                item_option.rect.center().y() - icon_size // 2,
                icon_size,
                icon_size,
            )
            self._check_icon.paint(
                painter,
                icon_rect,
                Qt.AlignmentFlag.AlignCenter,
                QIcon.Mode.Normal,
                QIcon.State.Off,
            )

    def _set_hovered_index(self, index: QModelIndex) -> None:
        if not is_qobject_valid(self._view) or not is_qobject_valid(
            self._viewport
        ):
            return
        if index == self._hovered_index:
            return
        previous = self._hovered_index
        self._hovered_index = index
        if previous.isValid():
            self._viewport.update(self._view.visualRect(previous))
        if index.isValid():
            self._viewport.update(self._view.visualRect(index))

    def _on_model_reset(self) -> None:
        if not is_qobject_valid(self._view) or not is_qobject_valid(
            self._viewport
        ):
            return
        self._hovered_index = QModelIndex()
        self._viewport.update()


@lru_cache(maxsize=1)
def _checkerboard_tile() -> QPixmap:
    tile = QPixmap(24, 24)
    tile.fill(QColor("#f1f1f1"))
    painter = QPainter(tile)
    painter.fillRect(0, 0, 12, 12, QColor("#d1d1d1"))
    painter.fillRect(12, 12, 12, 12, QColor("#d1d1d1"))
    painter.end()
    return tile


def _preview_background_brush(mode: str, custom_color: str) -> QBrush:
    if mode == "checkerboard":
        return QBrush(_checkerboard_tile())
    colors = {
        "dark": QColor("#242424"),
        "light": QColor("#f4f4f4"),
        "green": QColor("#00a000"),
        "custom": QColor(custom_color),
    }
    return QBrush(colors.get(mode, QColor("#242424")))


def _preview_text_color(mode: str, custom_color: str) -> QColor:
    if mode == "checkerboard":
        return QColor("#171717")
    backgrounds = {
        "dark": QColor("#242424"),
        "light": QColor("#f4f4f4"),
        "green": QColor("#00a000"),
        "custom": QColor(custom_color),
    }
    background = backgrounds.get(mode, QColor("#242424"))
    if not background.isValid():
        background = QColor("#242424")

    def linear(channel: float) -> float:
        if channel <= 0.04045:
            return channel / 12.92
        return ((channel + 0.055) / 1.055) ** 2.4

    luminance = (
        0.2126 * linear(background.redF())
        + 0.7152 * linear(background.greenF())
        + 0.0722 * linear(background.blueF())
    )
    return QColor("#000000" if luminance >= 0.179 else "#ffffff")


def _draw_contrast_border(painter: QPainter, rect: QRect) -> None:
    painter.save()
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor(0, 0, 0, 210), 3))
    painter.drawRect(rect)
    painter.setPen(QPen(QColor(255, 255, 255, 225), 1, Qt.PenStyle.DashLine))
    painter.drawRect(rect)
    painter.restore()


# @arch mix-browser.preview-transition-overlay component | en: Shows a loading message in an owned window above any native preview surface | zh: 在独立所属窗口中显示加载提示，使其位于任意原生预览表面之上
class _PreviewTransitionOverlay(QWidget):
    """Show a transient message above native preview surfaces.

    A Qt child widget cannot paint above a native VLC video window, so this
    overlay is an owned tool window that tracks the target preview region.
    """

    _WINDOW_FLAGS = (
        Qt.WindowType.Tool
        | Qt.WindowType.FramelessWindowHint
        | Qt.WindowType.NoDropShadowWindowHint
        | Qt.WindowType.WindowDoesNotAcceptFocus
    )

    def __init__(self, target: QWidget) -> None:
        super().__init__(target, self._WINDOW_FLAGS)
        self._target = target
        self._owner: QWidget | None = None
        self._active = False
        self._retains_preview = False
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._message = QLabel(self)
        self._message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._message.setWordWrap(True)
        self._message.setSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Preferred,
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._message, 0, Qt.AlignmentFlag.AlignCenter)
        self.set_preview_background("checkerboard", "#00a000")
        target.installEventFilter(self)
        target.destroyed.connect(self.deleteLater)
        self.hide()

    def set_retains_preview(self, retains_preview: bool) -> None:
        retains_preview = bool(retains_preview)
        self._retains_preview = retains_preview
        self.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents,
            retains_preview,
        )
        # A top-level translucent window also needs the platform input flag;
        # WA_TransparentForMouseEvents alone does not pass clicks through it.
        flags = self._window_flags()
        if flags != self.windowFlags():
            was_visible = self.isVisible()
            self.setWindowFlags(flags)
            if was_visible:
                self.show()

    def set_preview_background(self, mode: str, custom_color: str) -> None:
        text_color = _preview_text_color(mode, custom_color)
        palette = self._message.palette()
        palette.setColor(QPalette.ColorRole.WindowText, text_color)
        palette.setColor(QPalette.ColorRole.Text, text_color)
        self._message.setPalette(palette)

    def set_message(self, text: str) -> None:
        self._message.setText(text)

    def show(self) -> None:
        self._active = True
        self._sync_owner()
        self._sync_geometry()
        self._apply_visibility()
        if self.isVisible():
            self._place_above_owner()

    def hide(self) -> None:
        self._active = False
        super().hide()

    def raise_(self) -> None:
        if self.isVisible():
            super().raise_()
            self._place_above_owner()

    def eventFilter(self, watched, event) -> bool:
        if watched is self._target and event.type() in (
            QEvent.Type.Move,
            QEvent.Type.Resize,
            QEvent.Type.Show,
            QEvent.Type.Hide,
            QEvent.Type.ParentChange,
        ):
            self._sync_geometry()
            self._apply_visibility()
            if self.isVisible():
                self._place_above_owner()
        elif watched is self._owner and event.type() in (
            QEvent.Type.Move,
            QEvent.Type.Resize,
            QEvent.Type.WindowStateChange,
            QEvent.Type.Show,
            QEvent.Type.Hide,
            QEvent.Type.WindowActivate,
        ):
            self._sync_geometry()
            self._apply_visibility()
            if self.isVisible():
                self._place_above_owner()
        return super().eventFilter(watched, event)

    def _window_flags(self) -> Qt.WindowType:
        flags = self._WINDOW_FLAGS
        if self._retains_preview:
            flags |= Qt.WindowType.WindowTransparentForInput
        return flags

    def _sync_owner(self) -> None:
        owner = self._target.window()
        if owner is self or owner is self._owner:
            return
        if self._owner is not None:
            self._owner.removeEventFilter(self)
        self._owner = owner
        self.setParent(owner, self._window_flags())
        owner.installEventFilter(self)

    def _apply_visibility(self) -> None:
        target = self._target
        owner = self._owner
        wanted = (
            self._active
            and owner is not None
            and target.isVisible()
            and owner.isVisible()
            and not owner.isMinimized()
        )
        if wanted and not self.isVisible():
            super().show()
        elif not wanted and self.isVisible():
            super().hide()

    def _sync_geometry(self) -> None:
        try:
            origin = self._target.mapToGlobal(QPoint(0, 0))
        except RuntimeError:
            return
        self.setGeometry(QRect(origin, self._target.size()))

    def _place_above_owner(self) -> None:
        owner = self._owner
        if owner is not None:
            place_overlay_above_owner(self, owner)


# @arch mix-browser.dat-preview-table-model model | en: Exposes parsed DAT records to a virtualized preview table | zh: 将解析后的 DAT 记录提供给虚拟化预览表格
class _DatPreviewTableModel(QAbstractTableModel):
    _HEADERS = (
        QT_TRANSLATE_NOOP("_DatPreviewTableModel", "Group"),
        QT_TRANSLATE_NOOP("_DatPreviewTableModel", "Name"),
        QT_TRANSLATE_NOOP("_DatPreviewTableModel", "Description"),
    )

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._records: tuple[DatRecord, ...] = ()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._records)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._HEADERS)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._records):
            return None
        record = self._records[index.row()]
        values = (record.group, record.name, record.description)
        if role in {Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole}:
            return values[index.column()]
        return None

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ):
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if (
            orientation == Qt.Orientation.Horizontal
            and 0 <= section < len(self._HEADERS)
        ):
            return self.tr(self._HEADERS[section])
        if orientation == Qt.Orientation.Vertical:
            return section + 1
        return None

    def set_records(self, records: tuple[DatRecord, ...]) -> None:
        self.beginResetModel()
        self._records = records
        self.endResetModel()


class _PaletteGrid(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette: PaletteOption | None = None
        self.setMinimumSize(240, 240)
        self.setMouseTracking(True)

    def set_palette(self, palette: PaletteOption | None) -> None:
        self._palette = palette
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        palette = self._palette
        if palette is None:
            return
        cell_width = self.width() / 16
        cell_height = self.height() / 16
        for index, (red, green, blue) in enumerate(palette.colors[:256]):
            row, column = divmod(index, 16)
            rect_x = round(column * cell_width)
            rect_y = round(row * cell_height)
            next_x = round((column + 1) * cell_width)
            next_y = round((row + 1) * cell_height)
            painter.fillRect(
                rect_x,
                rect_y,
                max(1, next_x - rect_x),
                max(1, next_y - rect_y),
                QColor(red, green, blue),
            )
            painter.setPen(QColor(0, 0, 0, 72))
            painter.drawRect(rect_x, rect_y, max(1, next_x - rect_x - 1), max(1, next_y - rect_y - 1))

    def mouseMoveEvent(self, event) -> None:
        palette = self._palette
        if palette is None or self.width() <= 0 or self.height() <= 0:
            self.setToolTip("")
            return
        column = min(15, max(0, int(event.position().x() * 16 / self.width())))
        row = min(15, max(0, int(event.position().y() * 16 / self.height())))
        index = row * 16 + column
        if index < palette.color_count:
            red, green, blue = palette.colors[index]
            self.setToolTip(self.tr('{0}: RGB({1}, {2}, {3})').format(index, red, green, blue))
        else:
            self.setToolTip(self.tr('{0}: Unused').format(index))


class _ZoomableImageView(QGraphicsView):
    zoom_requested = Signal(float, QPointF)
    _MIN_VISIBLE_PAN_PIXELS = 32.0

    def __init__(
        self,
        scene: QGraphicsScene,
        image_item: QGraphicsPixmapItem,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(scene, parent)
        install_shape_aware_scrollbars(self)
        self._image_item = image_item
        self._pan_start_position = None
        self._pan_start_item_position = None
        self._pan_start_image_rect = None
        self._pan_start_horizontal = 0
        self._pan_start_vertical = 0
        self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y() or event.pixelDelta().y()
        if delta == 0:
            super().wheelEvent(event)
            return
        self.zoom_requested.emit(delta / 120, event.position())
        event.accept()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._pan_start_position = event.position()
            self._pan_start_item_position = self._image_item.pos()
            self._pan_start_image_rect = self._image_rect_in_viewport()
            self._pan_start_horizontal = self.horizontalScrollBar().value()
            self._pan_start_vertical = self.verticalScrollBar().value()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (
            self._pan_start_position is None
            or self._pan_start_item_position is None
            or self._pan_start_image_rect is None
        ):
            super().mouseMoveEvent(event)
            return

        delta = event.position() - self._pan_start_position
        scale_x = max(abs(self.transform().m11()), 0.001)
        scale_y = max(abs(self.transform().m22()), 0.001)
        horizontal = self.horizontalScrollBar()
        vertical = self.verticalScrollBar()
        viewport = self.viewport().size()
        image_rect = self._pan_start_image_rect
        horizontal_delta = self._clamped_pan_delta(
            delta.x(), image_rect.left(), image_rect.width(), viewport.width()
        )
        vertical_delta = self._clamped_pan_delta(
            delta.y(), image_rect.top(), image_rect.height(), viewport.height()
        )
        # Apply any drag beyond the scrollbar range as an image offset.
        if horizontal.maximum() > 0:
            horizontal.setValue(
                self._clamped_scroll_value(
                    horizontal,
                    self._pan_start_horizontal,
                    horizontal_delta,
                )
            )
            scroll_delta = self._pan_start_horizontal - horizontal.value()
            self._image_item.setX(
                self._pan_start_item_position.x()
                + (horizontal_delta - scroll_delta) / scale_x
            )
        else:
            self._image_item.setX(
                self._pan_start_item_position.x() + horizontal_delta / scale_x
            )
        if vertical.maximum() > 0:
            vertical.setValue(
                self._clamped_scroll_value(
                    vertical,
                    self._pan_start_vertical,
                    vertical_delta,
                )
            )
            scroll_delta = self._pan_start_vertical - vertical.value()
            self._image_item.setY(
                self._pan_start_item_position.y()
                + (vertical_delta - scroll_delta) / scale_y
            )
        else:
            self._image_item.setY(
                self._pan_start_item_position.y() + vertical_delta / scale_y
            )
        event.accept()

    @classmethod
    def _clamped_pan_delta(
        cls,
        pointer_delta: float,
        image_start: float,
        image_extent: float,
        viewport_extent: int,
    ) -> float:
        visible_pixels = min(cls._MIN_VISIBLE_PAN_PIXELS, image_extent)
        minimum_delta = visible_pixels - (image_start + image_extent)
        maximum_delta = viewport_extent - visible_pixels - image_start
        return min(maximum_delta, max(minimum_delta, pointer_delta))

    @staticmethod
    def _clamped_scroll_value(
        scrollbar: QScrollBar,
        start_value: int,
        image_delta: float,
    ) -> int:
        target_value = start_value - round(image_delta)
        return min(scrollbar.maximum(), max(scrollbar.minimum(), target_value))

    def _image_rect_in_viewport(self) -> QRect:
        image_rect = self._image_item.mapRectToScene(
            self._image_item.boundingRect()
        )
        return self.mapFromScene(image_rect).boundingRect()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._pan_start_position is not None:
            self._pan_start_position = None
            self._pan_start_item_position = None
            self._pan_start_image_rect = None
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)


# @arch mix-browser.media-preview-surface component | en: Frames VLC video at its detected aspect ratio and paints the selected background and outline | zh: 按 VLC 检测到的画幅比例显示视频，并绘制所选背景和边界
class _MediaPreviewSurface(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(160)
        self._media_player: VlcMediaPlayer | None = None
        self._placeholder: QLabel | None = None
        self._video_mode = False
        self._asset_boundaries_visible = False
        self._aspect_ratio: float | None = None
        self._content_rect = QRect()
        self._background_mode = "checkerboard"
        self._custom_background_color = "#00a000"
        self._text_color = _preview_text_color(
            self._background_mode,
            self._custom_background_color,
        )

    def set_content(
        self,
        media_player: VlcMediaPlayer,
        placeholder: QLabel,
    ) -> None:
        self._media_player = media_player
        self._placeholder = placeholder
        self._refresh_placeholder_text_color()
        self._layout_content()

    def set_video_mode(self, enabled: bool) -> None:
        self._video_mode = bool(enabled)
        if not enabled:
            self._aspect_ratio = None
        self._layout_content()

    def set_video_size(self, width: int, height: int) -> None:
        if not self._video_mode:
            self._aspect_ratio = None
        elif width > 0 and height > 0:
            self._aspect_ratio = width / height
        # VLC reports 0x0 between videos; keep the last ratio until the next
        # valid size arrives so its native child window does not expand briefly.
        self._layout_content()

    def set_preview_background(self, mode: str, custom_color: str) -> None:
        self._background_mode = mode
        self._custom_background_color = custom_color
        self._text_color = _preview_text_color(mode, custom_color)
        self._refresh_placeholder_text_color()
        self.update()

    def set_asset_boundaries_visible(self, visible: bool) -> None:
        self._asset_boundaries_visible = bool(visible)
        self.update()

    def set_placeholder_text(self, text: str) -> None:
        if self._placeholder is not None:
            self._placeholder.setText(text)
            self._refresh_placeholder_text_color()

    def _refresh_placeholder_text_color(self) -> None:
        if self._placeholder is not None:
            self._placeholder.setStyleSheet(
                f"color: {self._text_color.name()};"
            )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._layout_content()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(
            self.rect(),
            _preview_background_brush(
                self._background_mode,
                self._custom_background_color,
            ),
        )
        if (
            self._asset_boundaries_visible
            and self._video_mode
            and not self._content_rect.isEmpty()
        ):
            border = self._content_rect.adjusted(-2, -2, 1, 1)
            _draw_contrast_border(painter, border)
        painter.end()

    def _layout_content(self) -> None:
        margin = 3 if self._video_mode else 0
        available = self.rect().adjusted(margin, margin, -margin, -margin)
        if available.width() <= 0 or available.height() <= 0:
            self._content_rect = QRect()
        elif self._aspect_ratio:
            width = available.width()
            height = available.height()
            if width / height > self._aspect_ratio:
                width = round(height * self._aspect_ratio)
            else:
                height = round(width / self._aspect_ratio)
            self._content_rect = QRect(0, 0, width, height)
            self._content_rect.moveCenter(available.center())
        else:
            self._content_rect = available
        for widget in (self._media_player, self._placeholder):
            if widget is not None:
                widget.setGeometry(self._content_rect)
        self.update()


# @arch mix-browser.voxel-model-view component | en: Renders voxel models and owns their context-bound OpenGL resources | zh: 渲染体素模型并管理绑定到 OpenGL 上下文的资源
class _VoxelModelView(QOpenGLWidget):
    zoom_changed = Signal(float)
    _VERTEX_STRIDE = 7 * 4
    _CAMERA_DISTANCE = 32.0
    _CAMERA_ELEVATION_RATIO = 0.62
    _VERTICAL_FOV = 38.0
    _DEFAULT_YAW = -45.0
    _OBLIQUE_VIEW = "oblique"
    _FREE_ROTATION_VIEW = "free-rotation"
    _DEFAULT_OBLIQUE_AZIMUTH = -45.0
    _DEFAULT_OBLIQUE_ELEVATION = math.degrees(
        math.atan(_CAMERA_ELEVATION_RATIO)
    )

    def __init__(
        self,
        parent: QWidget | None = None,
        renderer_resources: VoxelRendererResources | None = None,
    ) -> None:
        super().__init__(parent)
        # Keep this widget compatible with the application-wide shared GL context.
        surface_format = self.format()
        surface_format.setVersion(2, 0)
        surface_format.setDepthBufferSize(24)
        self.setFormat(surface_format)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self._model: VoxelModel | None = None
        self._frame_index = 0
        self._palette: PaletteOption | None = None
        self._zoom = 1.0
        self._view_mode = self._OBLIQUE_VIEW
        self._yaw = 0.0
        self._pitch = 0.0
        self._oblique_azimuth = self._DEFAULT_OBLIQUE_AZIMUTH
        self._oblique_elevation = self._DEFAULT_OBLIQUE_ELEVATION
        self._pan_x = 0.0
        self._pan_y = 0.0
        self._drag_mode: str | None = None
        self._last_pointer = None
        self._background_mode = "checkerboard"
        self._custom_background_color = "#00a000"
        self._asset_boundaries_visible = False
        self._render_text_color = _preview_text_color(
            self._background_mode,
            self._custom_background_color,
        )
        self._renderer_resources = renderer_resources
        self._gl_diagnostic_id = f"voxel-view-{id(self):x}"
        self._gl_palette_resource_key = (
            f"{self._gl_diagnostic_id}:{uuid4().hex}"
        )
        self._gl_resource_context: QOpenGLContext | None = None
        self._gl_context_cleanup_connection: tuple[
            QOpenGLContext,
            Callable[[], None],
        ] | None = None
        self._gl: QOpenGLFunctions | None = None
        self._program: QOpenGLShaderProgram | None = None
        self._owns_program = False
        self._vertex_buffer = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
        self._palette_texture: QOpenGLTexture | None = None
        self._geometry_dirty = True
        self._palette_dirty = True
        self._vertex_count = 0
        self._render_error: str | None = None

    def set_model(self, model: VoxelModel, palette: PaletteOption) -> None:
        self._model = model
        self._frame_index = 0
        self._palette = palette
        self._geometry_dirty = True
        self._palette_dirty = True
        self._reset_orientation()
        self._zoom = 1.0
        self.zoom_changed.emit(self._zoom)
        if self._gl is not None:
            self.makeCurrent()
            try:
                self._upload_model()
            finally:
                self.doneCurrent()
        self.update()

    def clear_model(self) -> None:
        if (
            self._model is None
            and self._palette is None
            and self._vertex_count == 0
        ):
            return
        self._model = None
        self._palette = None
        self._vertex_count = 0
        self._geometry_dirty = True
        self._palette_dirty = True
        if self._gl is not None and self.isValid():
            self.makeCurrent()
            try:
                if self._vertex_buffer.isCreated():
                    self._vertex_buffer.destroy()
            finally:
                self.doneCurrent()
        self.update()

    def set_palette(self, palette: PaletteOption) -> None:
        self._palette = palette
        self._palette_dirty = True
        self.update()

    def set_preview_background(self, mode: str, custom_color: str) -> None:
        self._background_mode = mode
        self._custom_background_color = custom_color
        self._render_text_color = _preview_text_color(mode, custom_color)
        self.update()

    def set_asset_boundaries_visible(self, visible: bool) -> None:
        self._asset_boundaries_visible = bool(visible)
        self.update()

    def set_frame(self, frame_index: int) -> None:
        if self._model is None:
            return
        frame_index = min(max(frame_index, 0), self._model.frame_count - 1)
        if frame_index == self._frame_index:
            return
        self._frame_index = frame_index
        self.update()

    def set_zoom(self, zoom: float) -> None:
        zoom = min(8.0, max(0.001, zoom))
        if zoom == self._zoom:
            return
        self._zoom = zoom
        self.zoom_changed.emit(zoom)
        self.update()

    def set_view_mode(self, mode: str) -> None:
        if mode not in {self._OBLIQUE_VIEW, self._FREE_ROTATION_VIEW}:
            return
        if mode == self._view_mode:
            return
        self._view_mode = mode
        self.update()

    def reset_view(self) -> None:
        self._reset_orientation()
        self.set_zoom(1.0)
        self.update()

    def _reset_orientation(self) -> None:
        self._yaw = self._DEFAULT_YAW
        self._pitch = 0.0
        self._oblique_azimuth = self._DEFAULT_OBLIQUE_AZIMUTH
        self._oblique_elevation = self._DEFAULT_OBLIQUE_ELEVATION
        self._pan_x = 0.0
        self._pan_y = 0.0

    def _palette_resource_diagnostic_details(
        self,
        texture: QOpenGLTexture,
        *,
        state: str,
        reason: str,
        callback_context: QOpenGLContext | None = None,
    ) -> str:
        try:
            texture_id = texture.textureId()
        except Exception as error:
            texture_id = f"unavailable ({type(error).__name__})"
        current_context = QOpenGLContext.currentContext()
        try:
            owner_share_group = (
                self._gl_resource_context.shareGroup()
                if self._gl_resource_context is not None
                else None
            )
        except Exception:
            owner_share_group = None
        return (
            f"resource=VXL palette texture state={state} reason={reason} "
            f"view={self._gl_diagnostic_id} "
            f"view_cpp={QtOpenGLResourceDiagnostics.object_address(self)} "
            "owner_context="
            f"{QtOpenGLResourceDiagnostics.object_address(self._gl_resource_context)} "
            "owner_share_group="
            f"{QtOpenGLResourceDiagnostics.object_address(owner_share_group)} "
            "callback_context="
            f"{QtOpenGLResourceDiagnostics.object_address(callback_context)} "
            "current_context="
            f"{QtOpenGLResourceDiagnostics.object_address(current_context)} "
            f"texture_cpp={QtOpenGLResourceDiagnostics.object_address(texture)} "
            f"texture_id={texture_id}"
        )

    def _camera_position(self) -> QVector3D:
        if self._view_mode == self._FREE_ROTATION_VIEW:
            return QVector3D(
                0.0,
                -self._CAMERA_DISTANCE,
                self._CAMERA_DISTANCE * self._CAMERA_ELEVATION_RATIO,
            )
        azimuth = math.radians(self._oblique_azimuth)
        elevation = math.radians(self._oblique_elevation)
        distance = self._CAMERA_DISTANCE * math.sqrt(
            1.0 + self._CAMERA_ELEVATION_RATIO**2
        )
        horizontal_distance = distance * math.cos(elevation)
        return QVector3D(
            horizontal_distance * math.cos(azimuth),
            horizontal_distance * math.sin(azimuth),
            distance * math.sin(elevation),
        )

    def initializeGL(self) -> None:
        context = self.context()
        if context is None:
            self._gl = None
            self._render_error = self.tr("The VXL renderer could not be initialized.")
            return
        previous_resource_context = self._gl_resource_context
        if (
            previous_resource_context is not None
            and previous_resource_context is not context
        ):
            self._cleanup_gl_resources(previous_resource_context)
            if self._gl_resource_context is not None:
                self.makeCurrent()
                self._gl = None
                self._render_error = self.tr(
                    "The VXL renderer could not be initialized."
                )
                return
            self.makeCurrent()
            if QOpenGLContext.currentContext() is not context:
                _LOGGER.error(
                    "Could not restore the new VXL preview context after cleaning up the previous context."
                )
                self._gl = None
                self._render_error = self.tr(
                    "The VXL renderer could not be initialized."
                )
                return

        connection = self._gl_context_cleanup_connection
        if connection is None or connection[0] is not context:
            context.aboutToBeDestroyed.connect(
                self._cleanup_gl_resources,
                Qt.ConnectionType.DirectConnection,
            )
            self._gl_context_cleanup_connection = (
                context,
                self._cleanup_gl_resources,
            )
        self._gl_resource_context = context
        self._gl = context.functions()
        self._gl.initializeOpenGLFunctions()
        self._gl.glEnable(_GL_DEPTH_TEST)
        self._gl.glDepthFunc(_GL_LEQUAL)

        self._render_error = None
        self._program = None
        self._owns_program = False
        if self._renderer_resources is not None and context is not None:
            self._program = self._renderer_resources.program_for_context(context)
        if self._program is None:
            self._program = create_voxel_shader_program(self)
            self._owns_program = self._program is not None
        if self._program is None:
            self._render_error = self.tr("The VXL renderer could not be initialized.")
            return
        self._vertex_buffer.setUsagePattern(QOpenGLBuffer.UsagePattern.StaticDraw)
        if not self._vertex_buffer.create():
            self._render_error = self.tr("The VXL vertex buffer could not be created.")
            return
        texture = QOpenGLTexture(QOpenGLTexture.Target.Target1D)
        texture.setSize(256)
        texture.setFormat(QOpenGLTexture.TextureFormat.RGB8_UNorm)
        texture.setMinMagFilters(
            QOpenGLTexture.Filter.Nearest,
            QOpenGLTexture.Filter.Nearest,
        )
        texture.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)
        texture.allocateStorage(
            QOpenGLTexture.PixelFormat.RGB,
            QOpenGLTexture.PixelType.UInt8,
        )
        if not texture.isStorageAllocated():
            details = self._palette_resource_diagnostic_details(
                texture,
                state="allocation-failed-cleanup",
                reason="initializeGL",
                callback_context=context,
            )
            with QtOpenGLResourceDiagnostics.message_context(details):
                texture.destroy()
            del texture
            self._render_error = self.tr("The VXL renderer could not be initialized.")
            return
        self._palette_texture = texture
        QtOpenGLResourceDiagnostics.register_resource(
            self._gl_palette_resource_key,
            self._palette_resource_diagnostic_details(
                texture,
                state="created",
                reason="initializeGL",
                callback_context=context,
            ),
        )
        self._upload_model()

    def _cleanup_gl_resources(
        self,
        owner_context: QOpenGLContext | None = None,
    ) -> None:
        context = owner_context
        from_context_destruction_signal = owner_context is None
        if context is None:
            signal_sender = self.sender()
            context = (
                signal_sender
                if isinstance(signal_sender, QOpenGLContext)
                else self._gl_resource_context
            )
        palette_texture = self._palette_texture
        cleanup_reason = (
            "context-destroyed-signal"
            if from_context_destruction_signal
            else "context-replacement-or-explicit-cleanup"
        )
        if palette_texture is not None:
            QtOpenGLResourceDiagnostics.update_resource(
                self._gl_palette_resource_key,
                self._palette_resource_diagnostic_details(
                    palette_texture,
                    state="cleanup-entered",
                    reason=cleanup_reason,
                    callback_context=context,
                ),
            )
        if (
            context is None
            or context is not self._gl_resource_context
        ):
            if palette_texture is not None:
                QtOpenGLResourceDiagnostics.update_resource(
                    self._gl_palette_resource_key,
                    self._palette_resource_diagnostic_details(
                        palette_texture,
                        state="cleanup-skipped-context-mismatch",
                        reason=cleanup_reason,
                        callback_context=context,
                    ),
                )
            return

        if (
            not from_context_destruction_signal
            and not is_qobject_valid(context)
        ):
            if palette_texture is not None:
                QtOpenGLResourceDiagnostics.update_resource(
                    self._gl_palette_resource_key,
                    self._palette_resource_diagnostic_details(
                        palette_texture,
                        state="cleanup-skipped-context-invalid",
                        reason=cleanup_reason,
                        callback_context=context,
                    ),
                )
            _LOGGER.error(
                "Could not clean up VXL preview resources because their owning OpenGL context was already deleted."
            )
            return
        if not from_context_destruction_signal and not context.isValid():
            if palette_texture is not None:
                QtOpenGLResourceDiagnostics.update_resource(
                    self._gl_palette_resource_key,
                    self._palette_resource_diagnostic_details(
                        palette_texture,
                        state="cleanup-skipped-context-invalid",
                        reason=cleanup_reason,
                        callback_context=context,
                    ),
                )
            _LOGGER.error(
                "Could not clean up VXL preview resources because their owning OpenGL context is invalid."
            )
            return

        previous_context = QOpenGLContext.currentContext()
        previous_surface = (
            previous_context.surface()
            if previous_context is not None
            and is_qobject_valid(previous_context)
            else None
        )
        already_current = previous_context is context
        widget_owns_context = (
            from_context_destruction_signal
            or self.context() is context
        )
        if not already_current:
            if widget_owns_context:
                self.makeCurrent()
            elif from_context_destruction_signal:
                if palette_texture is not None:
                    QtOpenGLResourceDiagnostics.update_resource(
                        self._gl_palette_resource_key,
                        self._palette_resource_diagnostic_details(
                            palette_texture,
                            state="cleanup-skipped-widget-context-mismatch",
                            reason=cleanup_reason,
                            callback_context=context,
                        ),
                    )
                _LOGGER.error(
                    "VXL preview context destruction was signaled after the widget switched to another context."
                )
                return
            else:
                surface = context.surface()
                if surface is None or not context.makeCurrent(surface):
                    if palette_texture is not None:
                        QtOpenGLResourceDiagnostics.update_resource(
                            self._gl_palette_resource_key,
                            self._palette_resource_diagnostic_details(
                                palette_texture,
                                state="cleanup-skipped-make-current-failed",
                                reason=cleanup_reason,
                                callback_context=context,
                            ),
                        )
                    _LOGGER.error(
                        "Could not make the owning OpenGL context current to clean up VXL preview resources."
                    )
                    return

            if QOpenGLContext.currentContext() is not context:
                if palette_texture is not None:
                    QtOpenGLResourceDiagnostics.update_resource(
                        self._gl_palette_resource_key,
                        self._palette_resource_diagnostic_details(
                            palette_texture,
                            state="cleanup-skipped-current-context-mismatch",
                            reason=cleanup_reason,
                            callback_context=context,
                        ),
                    )
                _LOGGER.error(
                    "VXL preview resource cleanup did not activate the owning OpenGL context."
                )
                if (
                    previous_context is not None
                    and previous_surface is not None
                    and is_qobject_valid(previous_context)
                    and previous_context.isValid()
                ):
                    previous_context.makeCurrent(previous_surface)
                return

        cleanup_complete = False
        try:
            if self._vertex_buffer.isCreated():
                self._vertex_buffer.destroy()
            if self._vertex_buffer.isCreated():
                _LOGGER.error(
                    "The VXL vertex buffer remains created after cleanup in its owning OpenGL context."
                )
                return
            if palette_texture is not None:
                details = self._palette_resource_diagnostic_details(
                    palette_texture,
                    state="destroy-requested",
                    reason=cleanup_reason,
                    callback_context=context,
                )
                with QtOpenGLResourceDiagnostics.message_context(details):
                    palette_texture.destroy()
                if palette_texture.isCreated():
                    QtOpenGLResourceDiagnostics.update_resource(
                        self._gl_palette_resource_key,
                        self._palette_resource_diagnostic_details(
                            palette_texture,
                            state="destroy-returned-still-created",
                            reason=cleanup_reason,
                            callback_context=context,
                        ),
                    )
                    _LOGGER.error(
                        "The VXL palette texture remains created after cleanup in its owning OpenGL context."
                    )
                    return
                self._palette_texture = None
                QtOpenGLResourceDiagnostics.unregister_resource(
                    self._gl_palette_resource_key
                )
            if self._owns_program and self._program is not None:
                program = self._program
                program.removeAllShaders()
                program.setParent(None)
                self._program = None
                self._owns_program = False
                del program
            else:
                self._program = None
            cleanup_complete = True
        finally:
            if cleanup_complete:
                connection = self._gl_context_cleanup_connection
                if connection is not None and connection[0] is context:
                    try:
                        context.aboutToBeDestroyed.disconnect(connection[1])
                    except (RuntimeError, TypeError):
                        pass
                    self._gl_context_cleanup_connection = None
                self._gl = None
                self._vertex_count = 0
                self._geometry_dirty = True
                self._palette_dirty = True
                self._gl_resource_context = None
            if not already_current:
                if from_context_destruction_signal and widget_owns_context:
                    self.doneCurrent()
                else:
                    context.doneCurrent()
                if (
                    previous_context is not None
                    and previous_surface is not None
                    and is_qobject_valid(previous_context)
                    and previous_context.isValid()
                ):
                    previous_context.makeCurrent(previous_surface)

    def _upload_model(self) -> None:
        if (
            self._model is None
            or self._palette is None
            or self._palette_texture is None
        ):
            return
        if self._geometry_dirty:
            if not self._vertex_buffer.isCreated() and not self._vertex_buffer.create():
                self._render_error = self.tr("The VXL vertex buffer could not be created.")
                return
            if not self._vertex_buffer.bind():
                self._render_error = self.tr("The VXL vertex buffer could not be bound.")
                return
            self._vertex_buffer.allocate(
                self._model.vertices,
                len(self._model.vertices),
            )
            self._vertex_buffer.release()
            self._vertex_count = self._model.vertex_count
            self._geometry_dirty = False
        if self._palette_dirty:
            colors = self._palette.colors[:256]
            if len(colors) < 256:
                colors = (*colors, *((0, 0, 0),) * (256 - len(colors)))
            palette_data = bytes(component for color in colors for component in color)
            self._palette_texture.setData(
                QOpenGLTexture.PixelFormat.RGB,
                QOpenGLTexture.PixelType.UInt8,
                palette_data,
            )
            self._palette_dirty = False

    def release_gl_resources(self) -> None:
        """Release context-bound VXL resources before this widget is deleted."""
        context = self._gl_resource_context
        if context is None:
            return
        self._cleanup_gl_resources(context)

    def paintGL(self) -> None:
        gl = self._gl
        if gl is None:
            return
        painter = QPainter(self)
        painter.fillRect(
            self.rect(),
            _preview_background_brush(
                self._background_mode,
                self._custom_background_color,
            ),
        )
        painter.end()
        gl.glViewport(
            0,
            0,
            round(self.width() * self.devicePixelRatioF()),
            round(self.height() * self.devicePixelRatioF()),
        )
        gl.glEnable(_GL_DEPTH_TEST)
        gl.glDepthFunc(_GL_LEQUAL)
        gl.glDepthMask(True)
        gl.glClear(_GL_DEPTH_BUFFER_BIT)
        if self._render_error:
            painter = QPainter(self)
            painter.setPen(self._render_text_color)
            painter.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                self._render_error,
            )
            painter.end()
            return
        if self._model is None or self._program is None:
            return
        if self._geometry_dirty or self._palette_dirty:
            self._upload_model()
        if self._vertex_count <= 0:
            return

        aspect = max(1.0, self.width()) / max(1.0, self.height())
        projection = QMatrix4x4()
        projection.perspective(self._VERTICAL_FOV, aspect, 0.1, 100.0)
        camera_up = QVector3D(0.0, 0.0, 1.0)
        if self._view_mode == self._OBLIQUE_VIEW:
            azimuth = math.radians(self._oblique_azimuth)
            elevation = math.radians(self._oblique_elevation)
            camera_up = QVector3D(
                -math.sin(elevation) * math.cos(azimuth),
                -math.sin(elevation) * math.sin(azimuth),
                math.cos(elevation),
            )
        camera_view = QMatrix4x4()
        camera_view.lookAt(
            self._camera_position(),
            QVector3D(0.0, 0.0, 0.0),
            camera_up,
        )
        pan = QMatrix4x4()
        pan.translate(self._pan_x, self._pan_y, 0.0)
        view = pan * camera_view
        model = QMatrix4x4()
        if self._view_mode == self._FREE_ROTATION_VIEW:
            model.rotate(self._yaw, 0.0, 0.0, 1.0)
            model.rotate(self._pitch, 1.0, 0.0, 0.0)
        model.scale(self._zoom)
        mvp = projection * view * model

        if not self._program.bind() or not self._vertex_buffer.bind():
            self._render_error = self.tr("The VXL renderer could not bind its resources.")
            self._program.release()
            self.update()
            return
        self._program.setUniformValue("uMvp", mvp)
        if self._palette_texture is None or not self._palette_texture.isCreated():
            self._render_error = self.tr("The VXL renderer could not bind its resources.")
            self._vertex_buffer.release()
            self._program.release()
            self.update()
            return
        self._palette_texture.bind(0)
        self._program.setUniformValue("uPalette", 0)
        stride = self._VERTEX_STRIDE
        position_location = self._program.attributeLocation("aPosition")
        normal_location = self._program.attributeLocation("aNormal")
        color_location = self._program.attributeLocation("aColor")
        for location, offset, size in (
            (position_location, 0, 3),
            (normal_location, 12, 3),
            (color_location, 24, 1),
        ):
            self._program.enableAttributeArray(location)
            self._program.setAttributeBuffer(location, _GL_FLOAT, offset, size, stride)
        frame = self._model.frame_transforms[self._frame_index]
        for limb_index, (first_vertex, vertex_count) in enumerate(self._model.limb_ranges):
            if not vertex_count:
                continue
            values = frame[limb_index]
            part = QMatrix4x4()
            for row in range(4):
                offset = row * 4
                part.setRow(
                    row,
                    QVector4D(*values[offset : offset + 4]),
                )
            self._program.setUniformValue("uPart", part)
            self._program.setUniformValue(
                "uNormalMatrix",
                (model * part).normalMatrix(),
            )
            gl.glDrawArrays(_GL_TRIANGLES, first_vertex, vertex_count)
        for location in (position_location, normal_location, color_location):
            self._program.disableAttributeArray(location)
        self._vertex_buffer.release()
        self._palette_texture.release()
        self._program.release()
        painter = QPainter(self)
        self._paint_model_bounds(painter, mvp)
        painter.end()

    def _paint_model_bounds(self, painter: QPainter, mvp: QMatrix4x4) -> None:
        model = self._model
        if (
            not self._asset_boundaries_visible
            or model is None
            or not model.frame_bounds
        ):
            return
        bounds = model.frame_bounds[
            min(self._frame_index, len(model.frame_bounds) - 1)
        ]
        lower = bounds[:3]
        upper = bounds[3:]
        projected = []
        for corner_mask in range(8):
            corner = QVector4D(
                upper[0] if corner_mask & 1 else lower[0],
                upper[1] if corner_mask & 2 else lower[1],
                upper[2] if corner_mask & 4 else lower[2],
                1.0,
            )
            clip = mvp.map(corner)
            if clip.w() <= 0:
                projected.append(None)
            else:
                x = (clip.x() / clip.w() + 1.0) * self.width() * 0.5
                y = (1.0 - clip.y() / clip.w()) * self.height() * 0.5
                projected.append(QPointF(x, y))

        edges = tuple(
            (first, second)
            for first in range(8)
            for second in range(first + 1, 8)
            if (first ^ second).bit_count() == 1
        )
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(0, 0, 0, 210), 3))
        for first, second in edges:
            if projected[first] is not None and projected[second] is not None:
                painter.drawLine(projected[first], projected[second])
        painter.setPen(QPen(QColor(255, 255, 255, 225), 1, Qt.PenStyle.DashLine))
        for first, second in edges:
            if projected[first] is not None and projected[second] is not None:
                painter.drawLine(projected[first], projected[second])
        painter.restore()

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y() or event.pixelDelta().y()
        if not delta:
            event.ignore()
            return
        self.zoom_at(
            self._zoom + delta / 120 * 0.1,
            event.position(),
        )
        event.accept()

    def zoom_at(self, zoom: float, position: QPointF) -> None:
        zoom = min(8.0, max(0.001, zoom))
        if zoom == self._zoom:
            return
        scale_ratio = zoom / self._zoom
        distance = self._camera_position().length()
        world_per_pixel = (
            2.0
            * distance
            * math.tan(math.radians(self._VERTICAL_FOV * 0.5))
            / max(1, self.height())
        )
        offset = position - QPointF(self.width() * 0.5, self.height() * 0.5)
        self._pan_x += (1.0 - scale_ratio) * (
            offset.x() * world_per_pixel - self._pan_x
        )
        self._pan_y -= (1.0 - scale_ratio) * (
            offset.y() * world_per_pixel + self._pan_y
        )
        self.set_zoom(zoom)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_mode = "rotate"
        elif event.button() in {Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton}:
            self._drag_mode = "pan"
        else:
            super().mousePressEvent(event)
            return
        self._last_pointer = event.position()
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_mode is None or self._last_pointer is None:
            super().mouseMoveEvent(event)
            return
        delta = event.position() - self._last_pointer
        self._last_pointer = event.position()
        if self._drag_mode == "rotate":
            if self._view_mode == self._OBLIQUE_VIEW:
                self._oblique_azimuth = (
                    self._oblique_azimuth - delta.x() * 0.5
                ) % 360.0
                self._oblique_elevation = min(
                    90.0,
                    max(-90.0, self._oblique_elevation + delta.y() * 0.5),
                )
            else:
                self._yaw = (self._yaw + delta.x() * 0.5) % 360.0
                self._pitch = min(
                    89.0,
                    max(-89.0, self._pitch + delta.y() * 0.5),
                )
        else:
            viewport_height = max(1, self.height())
            world_per_pixel = (
                2.0
                * self._camera_position().length()
                * math.tan(math.radians(self._VERTICAL_FOV * 0.5))
                / viewport_height
            )
            self._pan_x += delta.x() * world_per_pixel
            self._pan_y -= delta.y() * world_per_pixel
        self.update()
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() in {
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.MiddleButton,
            Qt.MouseButton.RightButton,
        }:
            self._drag_mode = None
            self._last_pointer = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)


# @arch mix-browser.entry-preview component | en: Renders selected MIX entry previews | zh: 呈现选中的 MIX 条目预览
class EntryPreviewPane(QWidget):
    shp_frame_export_requested = Signal()
    shp_export_state_changed = Signal()
    hover_status_changed = Signal(str)
    shp_segment_export_filter_requested = Signal(tuple)
    shp_empty_frame_filter_changed = Signal(bool)
    shp_shadow_merge_changing = Signal(bool)
    shp_shadow_color_preference_changed = Signal(str)
    shp_frame_changed = Signal(int)
    auto_play_preference_changed = Signal(str, bool)
    animation_playback_preference_changed = Signal(str, str, int, int)
    animation_fixed_interval_preference_changed = Signal(int)
    animation_loop_mode_preference_changed = Signal(str)
    animation_loop_enabled_changed = Signal(bool)
    animation_sequence_mode_changed = Signal(str)
    game_config_version_changed = Signal(str)
    background_preference_changed = Signal(str, str)
    boundary_visibility_preference_changed = Signal(bool)
    transparent_index_preference_changed = Signal(bool)
    palette_use_categories_preference_changed = Signal(bool)
    voxel_view_mode_preference_changed = Signal(str)
    shp_segment_dropdown_wheel_preference_changed = Signal(bool)
    shp_segment_presets_multi_select_preference_changed = Signal(bool)

    # Keep VXL and HVA geometry in native game units with one shared view scale.
    _VXL_DEFAULT_DISPLAY_SCALE = 1.0
    _MIN_IMAGE_ZOOM = 0.001

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        renderer_resources: VoxelRendererResources | None = None,
        interaction_help: InteractionHelpCatalog | None = None,
        palette_use_categories_enabled: bool = True,
        voxel_view_mode: str = "oblique",
        progress_controller: TaskProgressController | None = None,
        task_executor: Executor | None = None,
    ) -> None:
        super().__init__(parent)
        self.setMinimumWidth(280)
        self._result: EntryPreviewResult | None = None
        self._frame_index = 0
        self._shp_frame_filter: tuple[int, ...] | None = None
        self._shp_playback_frame_filter: tuple[int, ...] | None = None
        self._display_frame_numbers_cache_valid = False
        self._display_frame_numbers_cache_result: EntryPreviewResult | None = None
        self._display_frame_numbers_cache_frame_filter: tuple[int, ...] | None = None
        self._display_frame_numbers_cache_playback_filter: tuple[int, ...] | None = None
        self._display_frame_numbers_cache_combine_shadows = False
        self._display_frame_numbers_cache_exclude_empty_shp_frames = False
        self._display_frame_numbers_cache: Sequence[int] = ()
        self._shp_segment_selections: tuple[ShpFrameSegmentSelection, ...] = ()
        self._shp_game_cycle_plan_cache_key: tuple[object, ...] | None = None
        self._shp_game_cycle_plan_cache: ShpGameCyclePlan | None = None
        self._shp_game_cycle_cursor: int | None = None
        self._shp_segments_dialog: ShpFrameSegmentsDialog | None = None
        self._shp_segment_dropdown_wheel_disabled = False
        self._shp_segment_presets_exempt_from_multi_select = True
        self._shp_segment_open_pending = False
        self._task_progress_controller = progress_controller
        self._task_executor = task_executor
        self._shp_segment_filter_paused_playback = False
        self._palette_index = 0
        self._palette_cycle_entries: list[tuple[int, QModelIndex]] = []
        self._palette_display_labels: dict[int, str] = {}
        self._palette_model_indices: dict[int, QModelIndex] = {}
        self._palette_manually_selected = False
        self._palette_use_categories_enabled = palette_use_categories_enabled
        self._image_zoom = 1.0
        self._auto_play_shp_animations = False
        self._auto_play_hva_animations = False
        self._auto_play_audio = False
        self._auto_play_video = False
        self._animation_playback_mode = DEFAULT_ANIMATION_PLAYBACK_MODE
        self._animation_game_config_version = "yr"
        self._animation_game_mode = DEFAULT_ANIMATION_GAME_MODE
        self._animation_speed_level = DEFAULT_ANIMATION_SPEED_LEVEL
        self._animation_custom_speed_fps = DEFAULT_ANIMATION_CUSTOM_SPEED_FPS
        self._animation_loop_mode = ANIMATION_LOOP_FOLLOW_SEGMENT
        self._animation_loop_enabled = DEFAULT_ANIMATION_LOOP_ENABLED
        self._export_animation_loop_mode_supported = True
        self._animation_sequence_mode = _ANIMATION_SEQUENCE_FORWARD
        self._animation_sequence_cursor: int | None = None
        self._animation_sequence_start_frame: int | None = None
        self._animation_repeat_start_index: int | None = None
        self._animation_frame_sequence_cache_valid = False
        self._animation_frame_sequence_cache_result: EntryPreviewResult | None = None
        self._animation_frame_sequence_cache_source: Sequence[int] | None = None
        self._animation_frame_sequence_cache_selections: tuple[
            ShpFrameSegmentSelection,
            ...,
        ] = ()
        self._animation_frame_sequence_cache_loop_mode = ""
        self._animation_frame_sequence_cache_sequence_mode = ""
        self._animation_frame_sequence_cache_start_frame: int | None = None
        self._animation_frame_sequence_cache_combine_shadows = False
        self._animation_frame_sequence_cache: tuple[int, ...] = ()
        self._animation_frame_sequence_timing_sources: tuple[
            ShpFrameSegment | ShpFrameSegmentOpening | None,
            ...,
        ] = ()
        self._animation_frame_sequence_cache_repeat_start_index: int | None = None
        self._animation_frame_sequence_cache_timing_sources: tuple[
            ShpFrameSegment | ShpFrameSegmentOpening | None,
            ...,
        ] = ()
        self._animation_fixed_interval_ms = DEFAULT_ANIMATION_FIXED_INTERVAL_MS
        self._animation_interval_phase = 0.0
        self._animation_config_preview_dialog: QDialog | None = None
        self._animation_config_preview_refresh_callback: (
            Callable[[], None] | None
        ) = None
        self._animation_timing_details_refresh_callback: (
            Callable[[], None] | None
        ) = None
        self._preview_object_name = ""
        self._combine_shp_shadow_frames = False
        self._shp_shadow_color = DEFAULT_SHP_SHADOW_COLOR
        self._preview_background_mode = "checkerboard"
        self._custom_background_color = "#00a000"
        self._asset_boundaries_visible = False
        self._transparent_index_is_transparent = False
        self._shp_frame_export_mode = False
        self._export_transparent_index_affects_output = False
        self._export_animation_sequence_affects_output = False
        self._export_animation_loop_affects_output = False
        self._export_animation_loop_mode_affects_output = False
        self._export_animation_timing_affects_output = False
        self._export_game_config_version_affects_output = False
        self._exclude_empty_shp_frames = False
        self._empty_export_frame_cache_result: EntryPreviewResult | None = None
        self._empty_export_frame_cache_combine_shadows = False
        self._empty_export_frame_cache_numbers: tuple[int, ...] = ()
        self._is_active = False
        self._resume_animation_on_activate = False
        self._resume_media_on_activate = False
        self._loading_transition_active = False
        self._pending_transition_media_result: EntryPreviewResult | None = None
        self._media_started = False
        self._default_fit_pending = False
        self._default_fit_scheduled = False
        self._scrubbing = False
        self._preview_control_layout_mode: tuple[object, ...] | None = None
        self._preview_controls_ready = False
        self._window_expansion_pending = False
        self._background_area_activated = False

        self._stack = QStackedWidget(self)
        self._empty = self._message_page(self.tr("Select an entry to preview."))
        self._message = self._message_page("")
        self._document = DocumentPreviewPane(self)
        self._dat_page = QWidget(self)
        dat_layout = QVBoxLayout(self._dat_page)
        dat_layout.setContentsMargins(0, 0, 0, 0)
        self._dat_title = QLabel(self._dat_page)
        dat_layout.addWidget(self._dat_title)
        self._dat_table = QTableView(self._dat_page)
        install_shape_aware_scrollbars(self._dat_table)
        self._dat_table_model = _DatPreviewTableModel(self._dat_table)
        self._dat_table.setModel(self._dat_table_model)
        self._dat_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._dat_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self._dat_table.setAlternatingRowColors(True)
        self._dat_table.setShowGrid(False)
        self._dat_table.verticalHeader().setVisible(False)
        dat_header = self._dat_table.horizontalHeader()
        dat_header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        dat_header.setStretchLastSection(True)
        self._dat_table.setColumnWidth(0, 110)
        self._dat_table.setColumnWidth(1, 180)
        dat_layout.addWidget(self._dat_table, 1)
        self._image_page = QWidget(self)
        image_layout = QVBoxLayout(self._image_page)
        image_layout.setContentsMargins(0, 0, 0, 8)
        self._image_notice = QLabel(self._image_page)
        self._image_notice.setWordWrap(True)
        self._image_controls = QWidget(self._image_page)
        controls_layout = QHBoxLayout(self._image_controls)
        controls_layout.setContentsMargins(0, 0, 0, 0)
        controls_layout.setSpacing(4)
        self._image_controls_layout = controls_layout
        self._frame_label = QLabel(self.tr("Frame"), self._image_page)
        self._frame_label.setFixedHeight(BROWSER_TOOLBAR_CONTROL_HEIGHT)
        self._frame_label.setSizePolicy(
            QSizePolicy.Policy.Fixed,
            QSizePolicy.Policy.Fixed,
        )
        self._frame_picker = FrameNumberPickerControl(
            self._image_page,
            control_height=BROWSER_TOOLBAR_CONTROL_HEIGHT,
            interaction_help=interaction_help,
            interaction_group=self.tr("Image and model previews"),
        )
        self._frame_number_model = _FrameNumberModel(self._frame_picker)
        self._frame_picker.setModel(self._frame_number_model)
        self._frame_picker.currentIndexChanged.connect(self._select_frame)
        self._frame_label.hide()
        self._frame_picker.hide()
        self._play_button = QPushButton(self.tr("Pause"), self._image_page)
        play_button_width = 0
        for label in (self.tr("Play"), self.tr("Pause")):
            self._play_button.setText(label)
            play_button_width = max(
                play_button_width,
                self._play_button.sizeHint().width(),
            )
        self._play_button.setFixedWidth(play_button_width)
        self._play_button.setSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Fixed,
        )
        self._play_button.setFixedHeight(BROWSER_TOOLBAR_CONTROL_HEIGHT)
        self._play_button.setText(self.tr("Play"))
        self._play_button.hide()
        self._play_button.clicked.connect(self._toggle_animation)
        self._shp_segments_button = QPushButton(
            self.tr("Segments..."),
            self._image_page,
        )
        self._shp_segments_button.setFixedWidth(
            self._shp_segments_button.sizeHint().width()
        )
        self._shp_segments_button.setFixedHeight(
            BROWSER_TOOLBAR_CONTROL_HEIGHT
        )
        self._shp_segments_button.setToolTip(
            self.tr("Inspect and select SHP frame segments for preview playback")
        )
        self._shp_segments_button.setAccessibleName(
            self.tr("SHP frame segments")
        )
        self._shp_segments_button.setProperty(
            "_previewMinimumWidthReservation",
            True,
        )
        self._shp_segments_button.clicked.connect(self._open_shp_segments_dialog)
        self._shp_segments_button.hide()
        self._auto_play_animation_checkbox = self._create_auto_play_checkbox(
            self._image_page,
            "animation",
            QT_TRANSLATE_NOOP(
                "EntryPreviewPane",
                "Automatically play SHP animations when previewed",
            ),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "Auto-play SHP animations"),
        )
        self._auto_play_animation_checkbox.hide()
        self._animation_playback_button = QToolButton(self._image_page)
        self._animation_playback_button.setMinimumHeight(
            BROWSER_TOOLBAR_CONTROL_HEIGHT
        )
        self._animation_playback_button.setAccessibleName(
            self.tr("Animation playback settings")
        )
        self._animation_playback_menu = RoundedMenu(
            parent=self._animation_playback_button
        )
        self._animation_playback_actions: dict[
            tuple[str, str, int], QAction
        ] = {}
        fixed_action = self._animation_playback_menu.addAction(
            self.tr("Fixed frame duration...")
        )
        fixed_action.setStatusTip(
            self.tr(
                "Use one fixed duration for every frame. This changes the animation's total playback time."
            )
        )
        fixed_action.setCheckable(True)
        fixed_action.triggered.connect(self._select_fixed_animation_playback)
        self._animation_playback_actions[(ANIMATION_PLAYBACK_FIXED, "single-player", 2)] = fixed_action
        self._animation_playback_menu.addSeparator()
        for game_mode, menu_title in (
            ("single-player", self.tr("RA2/YR single-player")),
            ("multiplayer", self.tr("RA2/YR multiplayer")),
        ):
            submenu = RoundedMenu(menu_title, self._animation_playback_menu)
            submenu.status_tip_changed.connect(
                self.hover_status_changed.emit
            )
            self._animation_playback_menu.addMenu(submenu)
            speed_group = QActionGroup(submenu)
            speed_group.setExclusive(True)
            for level in RA2_YR_GAME_SPEED_FPS[game_mode]:
                if game_mode == "single-player" and level == 6:
                    label = self.tr("Level 6 (custom: {0} FPS)").format(
                        self._animation_custom_speed_fps
                    )
                else:
                    fps = animation_playback_rate(
                        game_mode,
                        level,
                        self._animation_custom_speed_fps,
                    )
                    label = self.tr("Level {0} ({1} FPS)").format(level, fps)
                action = submenu.addAction(label)
                action.setStatusTip(
                    self.tr(
                        "Use this game speed to calculate animation frame timing and total playback duration."
                    )
                )
                action.setCheckable(True)
                speed_group.addAction(action)
                if game_mode == "single-player" and level == 6:
                    action.triggered.connect(
                        self._select_custom_animation_speed_playback
                    )
                else:
                    action.triggered.connect(
                        lambda _checked=False, selected_mode=game_mode, selected_level=level: self._select_animation_playback(
                            ANIMATION_PLAYBACK_RA2_YR,
                            selected_mode,
                            selected_level,
                            self._animation_custom_speed_fps,
                        )
                    )
                self._animation_playback_actions[
                    (ANIMATION_PLAYBACK_RA2_YR, game_mode, level)
                ] = action
        self._animation_playback_menu.addSeparator()
        speed_reference_action = self._animation_playback_menu.addAction(
            self.tr("Speed level reference...")
        )
        speed_reference_action.setStatusTip(
            self.tr("Open the reference for RA2/YR game speed levels.")
        )
        speed_reference_action.triggered.connect(
            self._show_animation_speed_reference
        )
        self._animation_playback_menu.status_tip_changed.connect(
            self.hover_status_changed.emit
        )
        self._animation_playback_button.setMenu(self._animation_playback_menu)
        self._animation_playback_button.set_popup_text_candidates(
            self._animation_playback_button_width_candidates()
        )
        self._animation_playback_button.setPopupMode(
            QToolButton.ToolButtonPopupMode.InstantPopup
        )
        self._animation_game_version_combo = RoundedComboBox(self._image_page)
        self._animation_game_version_combo.setFixedHeight(
            BROWSER_TOOLBAR_CONTROL_HEIGHT
        )
        self._animation_game_version_combo.addItem("RA2", "ra2")
        self._animation_game_version_combo.addItem("YR", "yr")
        set_popup_combo_width(
            self._animation_game_version_combo,
            tuple(
                self._animation_game_version_combo.itemText(index)
                for index in range(
                    self._animation_game_version_combo.count()
                )
            ),
        )
        self._animation_game_version_combo.setCurrentIndex(1)
        self._animation_game_version_combo.setToolTip(
            self.tr("Rules and Art version used for this preview")
        )
        self._animation_game_version_combo.setAccessibleName(
            self.tr("Rules and Art version")
        )
        self._animation_game_version_combo.hide()
        self._animation_game_version_combo.currentIndexChanged.connect(
            self._select_game_config_version
        )
        self._animation_effective_rate_label = QLabel(self._image_page)
        self._animation_effective_rate_label.setProperty(
            "_previewMinimumWidthIgnored",
            True,
        )
        self._animation_effective_rate_label.setMinimumWidth(0)
        self._animation_effective_rate_label.setObjectName(
            "previewAnimationEffectiveRate"
        )
        self._animation_effective_rate_label.setToolTip(
            self.tr("Effective animation frame rate")
        )
        self._animation_timing_help_button = QToolButton(self._image_page)
        self._animation_timing_help_button.setObjectName(
            "AnimationTimingHelpButton"
        )
        self._animation_timing_help_button.setProperty("flatButton", True)
        self._animation_timing_help_button.setAutoRaise(True)
        self._animation_timing_help_button.setText(self.tr("?"))
        self._animation_timing_help_button.setFixedSize(
            BROWSER_TOOLBAR_CONTROL_HEIGHT,
            BROWSER_TOOLBAR_CONTROL_HEIGHT,
        )
        self._animation_timing_help_button.setToolTip(
            self.tr("Animation timing details")
        )
        self._animation_timing_help_button.setAccessibleName(
            self.tr("Animation timing details")
        )
        self._animation_timing_help_button.clicked.connect(
            self._show_animation_timing_details
        )
        self._animation_timing_help_button.setProperty(
            "_previewMinimumWidthReservation",
            True,
        )
        self._animation_playback_button.hide()
        self._animation_loop_checkbox = QCheckBox(
            self.tr("Loop"),
            self._image_page,
        )
        self._animation_loop_checkbox.setFixedHeight(
            BROWSER_TOOLBAR_CONTROL_HEIGHT
        )
        self._animation_loop_checkbox.setChecked(
            self._animation_loop_enabled
        )
        self._animation_loop_checkbox.setToolTip(
            self.tr("Repeat the playback sequence after it reaches the end.")
        )
        self._animation_loop_checkbox.setAccessibleName(
            self.tr("Loop animation")
        )
        self._animation_loop_checkbox.toggled.connect(
            self._set_animation_loop_enabled
        )
        self._animation_loop_checkbox.hide()
        self._animation_loop_combo = RoundedComboBox(self._image_page)
        self._animation_loop_combo.setFixedHeight(
            BROWSER_TOOLBAR_CONTROL_HEIGHT
        )
        loop_options = (
            (
                self.tr("Ignore segment loop rules"),
                ANIMATION_LOOP_IGNORE_SEGMENT,
            ),
            (
                self.tr("Follow segment loop rules"),
                ANIMATION_LOOP_FOLLOW_SEGMENT,
            ),
        )
        self._animation_loop_status_tips = {
            ANIMATION_LOOP_IGNORE_SEGMENT: self.tr(
                "Ignore segment LoopCount values. When Loop is enabled, repeat the complete selected sequence."
            ),
            ANIMATION_LOOP_FOLLOW_SEGMENT: self.tr(
                "Apply each selected segment's LoopCount, including finite and infinite repeats. If loop rules are missing, use SHP container order."
            ),
        }
        for label, mode in loop_options:
            self._animation_loop_combo.addItem(label, mode)
            self._animation_loop_combo.setItemData(
                self._animation_loop_combo.count() - 1,
                self._animation_loop_status_tips[mode],
                Qt.ItemDataRole.StatusTipRole,
            )
        self._animation_loop_combo.status_tip_changed.connect(
            self.hover_status_changed.emit
        )
        self._animation_loop_combo.setCurrentIndex(
            self._animation_loop_combo.findData(self._animation_loop_mode)
        )
        set_popup_combo_width(
            self._animation_loop_combo,
            tuple(label for label, _mode in loop_options),
        )
        self._animation_loop_combo.setProperty(
            "_previewMinimumWidthReservation",
            True,
        )
        self._animation_loop_combo.setToolTip(
            self.tr(
                "When segment loop rules are missing, the selected playback order is based on SHP container order."
            )
        )
        self._animation_loop_combo.setAccessibleName(
            self.tr("Segment loop mode")
        )
        self._animation_loop_combo.currentIndexChanged.connect(
            lambda _index: self._set_animation_loop_mode(
                self._animation_loop_combo.currentData()
            )
        )
        self._animation_loop_combo.hide()
        self._shadow_combine_checkbox = QCheckBox(
            self.tr("Merge shadows"),
            self._image_page,
        )
        self._shadow_combine_checkbox.setFixedHeight(
            BROWSER_TOOLBAR_CONTROL_HEIGHT
        )
        self._shadow_combine_checkbox.setToolTip(
            self.tr(
                "Overlay the second half of SHP frames beneath the first half."
            )
        )
        self._shadow_combine_checkbox.setAccessibleName(
            self.tr("Merge SHP shadow frames")
        )
        self._shadow_combine_checkbox.setVisible(False)
        self._shadow_combine_checkbox.toggled.connect(
            self.set_combine_shp_shadow_frames
        )
        self._exclude_empty_frames_checkbox = QCheckBox(
            self.tr("Exclude empty frames"),
            self._image_page,
        )
        self._exclude_empty_frames_checkbox.setFixedHeight(
            BROWSER_TOOLBAR_CONTROL_HEIGHT
        )
        self._exclude_empty_frames_checkbox.setToolTip(
            self.tr(
                "Hide SHP frames with no image data from this preview."
            )
        )
        self._exclude_empty_frames_checkbox.hide()
        self._exclude_empty_frames_checkbox.toggled.connect(
            self._on_exclude_empty_frames_toggled
        )
        self._shadow_color_button = QPushButton(
            self.tr("Shadow color"),
            self._image_page,
        )
        self._shadow_color_button.setFixedHeight(BROWSER_TOOLBAR_CONTROL_HEIGHT)
        self._shadow_color_button.setToolTip(
            self.tr(
                "Choose the RGB color used for SHP shadow pixels. Shadow opacity remains fixed."
            )
        )
        self._shadow_color_button.setAccessibleName(
            self.tr("Choose SHP shadow color")
        )
        self._shadow_color_button.hide()
        self._shadow_color_button.clicked.connect(
            self._choose_shp_shadow_color
        )
        self._refresh_shadow_color_button(QColor(self._shp_shadow_color))
        self._shadow_color_button.setFixedWidth(
            self._shadow_color_button.sizeHint().width()
        )
        self._export_shp_frames_button = QPushButton(
            self.tr("Export"),
            self._image_controls,
        )
        self._export_shp_frames_button.setFixedHeight(
            BROWSER_TOOLBAR_CONTROL_HEIGHT
        )
        self._export_shp_frames_button.setToolTip(
            self.tr("Export SHP frames")
        )
        self._export_shp_frames_button.setAccessibleName(
            self.tr("Export SHP frames")
        )
        self._export_shp_frames_button.clicked.connect(
            self.shp_frame_export_requested.emit
        )
        self._export_shp_frames_button.hide()
        self._animation_sequence_button = QToolButton(self._image_page)
        self._animation_sequence_button.setFixedHeight(
            BROWSER_TOOLBAR_CONTROL_HEIGHT
        )
        self._animation_sequence_button.setText(self.tr("Order"))
        self._animation_sequence_button.setToolTip(
            self.tr("Choose animation frame order")
        )
        self._animation_sequence_button.setAccessibleName(
            self.tr("Animation frame order")
        )
        self._animation_sequence_menu = RoundedMenu(
            parent=self._animation_sequence_button
        )
        self._animation_sequence_actions: dict[str, QAction] = {}
        sequence_group = QActionGroup(self._animation_sequence_menu)
        sequence_group.setExclusive(True)
        for mode, label in _ANIMATION_SEQUENCE_OPTIONS:
            action = self._animation_sequence_menu.addAction(self.tr(label))
            status_tip = {
                _ANIMATION_SEQUENCE_FORWARD: self.tr(
                    "Play the selected frames in SHP order."
                ),
                _ANIMATION_SEQUENCE_REVERSE: self.tr(
                    "Play the selected frames in reverse SHP order. A changed frame order can affect compression and output file size."
                ),
                _ANIMATION_SEQUENCE_FORWARD_REVERSE: self.tr(
                    "Play the selected frames forward, then in reverse. Every selected frame is written twice, which can increase output size."
                ),
                _ANIMATION_SEQUENCE_REVERSE_FORWARD: self.tr(
                    "Play the selected frames in reverse, then forward. Every selected frame is written twice, which can increase output size."
                ),
            }.get(mode, "")
            action.setStatusTip(status_tip)
            action.setCheckable(True)
            sequence_group.addAction(action)
            action.triggered.connect(
                lambda _checked=False, selected_mode=mode: self._set_animation_sequence_mode(
                    selected_mode
                )
            )
            self._animation_sequence_actions[mode] = action
        self._animation_sequence_menu.status_tip_changed.connect(
            self.hover_status_changed.emit
        )
        self._animation_sequence_button.setMenu(
            self._animation_sequence_menu
        )
        self._animation_sequence_button.set_popup_text_candidates(
            tuple(
                self.tr(label)
                for _mode, label in _ANIMATION_SEQUENCE_OPTIONS
            )
        )
        self._animation_sequence_button.setPopupMode(
            QToolButton.ToolButtonPopupMode.InstantPopup
        )
        self._animation_sequence_actions[
            _ANIMATION_SEQUENCE_FORWARD
        ].setChecked(True)
        self._animation_sequence_button.setText(
            self._animation_sequence_actions[
                _ANIMATION_SEQUENCE_FORWARD
            ].text()
        )
        self._animation_sequence_button.hide()
        self._palette_label = QLabel(self.tr("Palette"), self._image_controls)
        self._palette_label.setFixedHeight(BROWSER_TOOLBAR_CONTROL_HEIGHT)
        self._palette_combo = _PaletteComboBox(self._image_controls)
        self._palette_combo.setFixedHeight(BROWSER_TOOLBAR_CONTROL_HEIGHT)
        self._palette_combo.setMaxVisibleItems(16)
        self._palette_model = QStandardItemModel(self._palette_combo)
        self._palette_combo.setModel(self._palette_model)
        self._palette_tree = _PaletteTreeView(self._palette_combo)
        install_shape_aware_scrollbars(self._palette_tree)
        self._palette_tree.setHeaderHidden(True)
        self._palette_tree.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self._palette_tree.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self._palette_tree.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self._palette_tree.setUniformRowHeights(True)
        self._palette_tree.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self._palette_combo.setView(self._palette_tree)
        self._palette_tree.setItemDelegate(
            _PaletteTreeItemDelegate(self._palette_tree)
        )
        self._palette_tree.pressed.connect(self._select_palette)
        self._palette_tree.activated.connect(self._select_palette)
        self._palette_combo.palette_step_requested.connect(self._step_palette)
        self._palette_use_categories_checkbox = QCheckBox(
            self.tr("By use"),
            self._image_controls,
        )
        self._palette_use_categories_checkbox.setFixedHeight(
            BROWSER_TOOLBAR_CONTROL_HEIGHT
        )
        self._palette_use_categories_checkbox.setChecked(
            self._palette_use_categories_enabled
        )
        self._palette_use_categories_checkbox.setToolTip(
            self.tr("Group palette candidates by use")
        )
        self._palette_use_categories_checkbox.setAccessibleName(
            self.tr("Group palette candidates by use")
        )
        self._palette_use_categories_checkbox.toggled.connect(
            self._on_palette_use_categories_toggled
        )
        self._palette_help_button = QToolButton(self._image_controls)
        self._palette_help_button.setObjectName("PaletteSelectionHelpButton")
        self._palette_help_button.setText(self.tr("?"))
        self._palette_help_button.setFixedSize(
            BROWSER_TOOLBAR_CONTROL_HEIGHT,
            BROWSER_TOOLBAR_CONTROL_HEIGHT,
        )
        self._palette_help_button.setToolTip(self.tr("Explain automatic palette selection"))
        self._palette_help_button.setAccessibleName(self.tr("Palette selection help"))
        self._palette_help_button.clicked.connect(self._show_palette_selection_help)
        self._image_controls_layout.addStretch(1)

        self._animation_controls = QWidget(self._image_page)
        animation_layout = QHBoxLayout(self._animation_controls)
        animation_layout.setContentsMargins(0, 0, 0, 0)
        animation_layout.setSpacing(6)
        self._animation_controls_layout = animation_layout
        for widget in (
            self._animation_playback_button,
            self._animation_game_version_combo,
            self._animation_effective_rate_label,
            self._animation_timing_help_button,
        ):
            animation_layout.addWidget(widget)
        self._animation_controls.hide()
        self._animation_controls_layout.addStretch(1)
        self._sync_animation_playback_controls()

        self._zoom_controls = QWidget(self._image_page)
        zoom_layout = QHBoxLayout(self._zoom_controls)
        zoom_layout.setContentsMargins(0, 0, 0, 0)
        zoom_layout.setSpacing(4)
        self._zoom_controls_layout = zoom_layout
        zoom_layout.addWidget(self._animation_sequence_button)
        zoom_layout.addWidget(self._shp_segments_button)
        zoom_layout.addWidget(self._auto_play_animation_checkbox)
        zoom_layout.addWidget(self._animation_loop_checkbox)
        zoom_layout.addWidget(self._animation_loop_combo)
        zoom_layout.addStretch(1)
        self._zoom_out_button = QPushButton(self.tr("-"), self._image_page)
        self._zoom_out_button.setFixedSize(32, 28)
        self._zoom_out_button.setToolTip(self.tr("Zoom out"))
        self._zoom_out_button.clicked.connect(lambda: self._step_image_zoom(-1))
        self._zoom_level_label = QLabel(self.tr("100%"), self._image_page)
        self._zoom_level_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._zoom_level_label.setFixedWidth(40)
        self._zoom_level_label.setToolTip(self.tr("Current image zoom"))
        self._zoom_reset_button = QPushButton(self.tr("Reset"), self._image_page)
        self._zoom_reset_button.setFixedSize(56, 28)
        self._zoom_reset_button.setToolTip(self.tr("Reset image size and position to 100%"))
        self._zoom_reset_button.clicked.connect(self.reset_image_zoom)
        self._zoom_in_button = QPushButton(self.tr("+"), self._image_page)
        self._zoom_in_button.setFixedSize(32, 28)
        self._zoom_in_button.setToolTip(self.tr("Zoom in"))
        self._zoom_in_button.clicked.connect(lambda: self._step_image_zoom(1))
        zoom_layout.addWidget(self._zoom_out_button)
        zoom_layout.addWidget(self._zoom_level_label)
        zoom_layout.addWidget(self._zoom_in_button)
        zoom_layout.addWidget(self._zoom_reset_button)
        self._voxel_view_mode_combo = RoundedComboBox(self._image_page)
        self._voxel_view_mode_combo.setFixedHeight(
            BROWSER_TOOLBAR_CONTROL_HEIGHT
        )
        self._voxel_view_mode_combo.addItem(
            self.tr("Orbit view"),
            _VoxelModelView._OBLIQUE_VIEW,
        )
        self._voxel_view_mode_combo.addItem(
            self.tr("Free rotation"),
            _VoxelModelView._FREE_ROTATION_VIEW,
        )
        self._voxel_view_mode_combo.setToolTip(
            self.tr("Choose how to navigate VXL and HVA model previews.")
        )
        self._voxel_view_mode_combo.setAccessibleName(self.tr("Model view"))
        initial_view_mode_index = self._voxel_view_mode_combo.findData(
            voxel_view_mode
        )
        if initial_view_mode_index >= 0:
            self._voxel_view_mode_combo.setCurrentIndex(initial_view_mode_index)
        self._voxel_view_mode_combo.currentIndexChanged.connect(
            self._select_voxel_view_mode
        )
        self._voxel_view_mode_combo.hide()
        self._interaction_help_button = (
            InteractionHelpButton(
                interaction_help,
                self.tr("Preview interactions"),
                self._image_page,
                group=self.tr("Image and model previews"),
                size=BROWSER_TOOLBAR_CONTROL_HEIGHT,
                align_popup_right=True,
            )
            if interaction_help is not None
            else None
        )
        if self._interaction_help_button is not None:
            zoom_layout.addWidget(self._interaction_help_button)

        self._model_controls = QWidget(self._image_page)
        model_controls_layout = QHBoxLayout(self._model_controls)
        model_controls_layout.setContentsMargins(0, 0, 0, 0)
        model_controls_layout.setSpacing(6)
        model_controls_layout.addWidget(self._voxel_view_mode_combo)
        model_controls_layout.addStretch(1)
        self._model_controls.hide()

        self._image_scene = QGraphicsScene(self._image_page)
        self._image_item = QGraphicsPixmapItem()
        self._image_scene.addItem(self._image_item)
        self._image_boundary_shadow = QGraphicsRectItem(self._image_item)
        self._image_boundary_shadow.setZValue(1)
        shadow_pen = QPen(QColor(0, 0, 0, 210), 3)
        shadow_pen.setCosmetic(True)
        self._image_boundary_shadow.setPen(shadow_pen)
        self._image_boundary = QGraphicsRectItem(self._image_item)
        self._image_boundary.setZValue(2)
        boundary_pen = QPen(QColor(255, 255, 255, 225), 1, Qt.PenStyle.DashLine)
        boundary_pen.setCosmetic(True)
        self._image_boundary.setPen(boundary_pen)
        self._image_boundary.hide()
        self._image_boundary_shadow.hide()
        self._image_view = _ZoomableImageView(
            self._image_scene,
            self._image_item,
            self._image_page,
        )
        self._image_view.setFrameShape(QFrame.Shape.NoFrame)
        self._image_view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._image_view.setDragMode(QGraphicsView.DragMode.NoDrag)
        self._image_view.setInteractive(False)
        self._image_view.setTransformationAnchor(
            QGraphicsView.ViewportAnchor.NoAnchor
        )
        self._image_view.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self._image_view.zoom_requested.connect(self._zoom_image_at_cursor)
        self._voxel_view = _VoxelModelView(
            self._image_page,
            renderer_resources,
        )
        self._voxel_view.zoom_changed.connect(self._sync_voxel_zoom)
        self._voxel_view.set_view_mode(voxel_view_mode)
        self._voxel_view.hide()
        self._frame_notice = QLabel(self._image_page)
        self._frame_notice.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._frame_notice.setWordWrap(True)
        self._frame_notice.hide()
        self._image_content = QWidget(self._image_page)
        image_content_layout = QGridLayout(self._image_content)
        image_content_layout.setContentsMargins(0, 0, 0, 0)
        self._image_content_body = QWidget(self._image_content)
        image_content_body_layout = QVBoxLayout(self._image_content_body)
        image_content_body_layout.setContentsMargins(0, 0, 0, 0)
        image_content_body_layout.addWidget(self._image_notice)
        image_content_body_layout.addWidget(self._image_view, 1)
        image_content_body_layout.addWidget(self._voxel_view, 1)
        image_content_body_layout.addWidget(self._frame_notice)
        image_content_layout.addWidget(self._image_content_body, 0, 0)
        self._image_loading_overlay = _PreviewTransitionOverlay(
            self._image_content
        )
        self._image_loading_overlay.set_message(
            self.tr("Loading preview...")
        )
        image_layout.addWidget(self._image_content, 1)

        self._palette_page = QWidget(self)
        palette_layout = QVBoxLayout(self._palette_page)
        palette_layout.setContentsMargins(0, 0, 0, 0)
        self._palette_title = QLabel(self._palette_page)
        palette_layout.addWidget(self._palette_title)
        self._palette_grid = _PaletteGrid(self._palette_page)
        palette_layout.addWidget(self._palette_grid, 1)

        self._media_page = QWidget(self)
        media_layout = QVBoxLayout(self._media_page)
        media_layout.setContentsMargins(0, 0, 0, 0)
        self._media_canvas = _MediaPreviewSurface(self._media_page)
        self._media_player = VlcMediaPlayer(
            self._media_canvas,
            task_executor=task_executor,
        )
        self._media_player.playback_state_changed.connect(self._sync_vlc_media_controls)
        self._media_player.position_changed.connect(self._sync_media_position)
        self._media_player.duration_changed.connect(self._sync_media_duration)
        self._media_player.video_size_changed.connect(self._media_canvas.set_video_size)
        self._media_player.media_ready_changed.connect(self._on_media_ready_changed)
        self._media_player.error_occurred.connect(self._on_vlc_media_error)
        self._media_placeholder = QLabel("", self._media_canvas)
        self._media_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._media_placeholder.setWordWrap(True)
        self._media_canvas.set_content(self._media_player, self._media_placeholder)
        media_layout.addWidget(self._media_canvas, 1)
        transport = QHBoxLayout()
        self._auto_play_audio_checkbox = self._create_auto_play_checkbox(
            self._media_page,
            "audio",
            QT_TRANSLATE_NOOP(
                "EntryPreviewPane",
                "Automatically play audio when previewed",
            ),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "Auto-play audio"),
        )
        self._auto_play_audio_checkbox.hide()
        self._auto_play_video_checkbox = self._create_auto_play_checkbox(
            self._media_page,
            "video",
            QT_TRANSLATE_NOOP(
                "EntryPreviewPane",
                "Automatically play video when previewed",
            ),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "Auto-play video"),
        )
        self._auto_play_video_checkbox.hide()
        self._media_play = QPushButton(self.tr("Pause"), self._media_page)
        self._media_play.setFixedWidth(self._media_play.sizeHint().width())
        self._media_play.setText(self.tr("Play"))
        self._media_play.clicked.connect(self._toggle_media)
        self._position = QSlider(Qt.Orientation.Horizontal, self._media_page)
        self._position.setRange(0, 0)
        self._position.sliderPressed.connect(self._begin_scrubbing)
        self._position.sliderReleased.connect(self._end_scrubbing)
        self._position.sliderMoved.connect(self._seek_media)
        self._time = QLabel(self.tr("00:00 / 00:00"), self._media_page)
        self._time.setMinimumWidth(105)
        transport.addWidget(self._auto_play_audio_checkbox)
        transport.addWidget(self._auto_play_video_checkbox)
        transport.addWidget(self._media_play)
        transport.addWidget(self._position, 1)
        transport.addWidget(self._time)
        media_layout.addLayout(transport)

        for page in (
            self._empty,
            self._message,
            self._document,
            self._dat_page,
            self._image_page,
            self._palette_page,
            self._media_page,
        ):
            self._stack.addWidget(page)
        self._background_controls = QWidget(self)
        background_layout = QVBoxLayout(self._background_controls)
        background_layout.setContentsMargins(0, 0, 0, 0)
        background_layout.setSpacing(4)
        self._background_label = QLabel(
            self.tr("Background"),
            self._background_controls,
        )
        self._background_label.setFixedHeight(BROWSER_TOOLBAR_CONTROL_HEIGHT)
        self._background_label.setSizePolicy(
            QSizePolicy.Policy.Fixed,
            QSizePolicy.Policy.Fixed,
        )
        self._background_combo = RoundedComboBox(self._background_controls)
        self._background_combo.setFixedHeight(BROWSER_TOOLBAR_CONTROL_HEIGHT)
        self._background_combo.setIconSize(QSize(16, 16))
        self._background_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._background_combo.setMinimumContentsLength(4)
        self._background_combo.setSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Fixed,
        )
        self._background_combo.setToolTip(
            self.tr("Changes the preview background; it does not remove colors from the asset.")
        )
        self._background_combo.addItem(self.tr("Checkerboard"), "checkerboard")
        self._background_combo.addItem(self.tr("Dark"), "dark")
        self._background_combo.addItem(self.tr("Light"), "light")
        self._background_combo.addItem(self.tr("Green"), "green")
        self._background_combo.addItem(self.tr("Custom"), "custom")
        self._background_combo.activated.connect(
            self._select_preview_background
        )
        self._background_combo_base_width = set_popup_combo_width(
            self._background_combo,
            tuple(
                self._background_combo.itemText(index)
                for index in range(self._background_combo.count())
            ),
        )
        self._background_combo_custom_width = popup_combo_width_for_candidates(
            (self.tr("Custom (click to edit)"),),
            self._background_combo.font(),
        )
        self._background_color_button = QToolButton(
            self._background_controls
        )
        self._background_color_button.setFixedSize(
            BROWSER_TOOLBAR_CONTROL_HEIGHT,
            BROWSER_TOOLBAR_CONTROL_HEIGHT,
        )
        self._background_color_button.setToolTip(
            self.tr("Choose preview background color")
        )
        self._background_color_button.setAccessibleName(
            self.tr("Choose preview background color")
        )
        self._background_color_button.clicked.connect(
            self._choose_preview_background_color
        )
        self._asset_boundaries_checkbox = QCheckBox(
            self.tr("Show asset boundaries"),
            self._background_controls,
        )
        asset_boundaries_tooltip = browser_preference_tooltip(
            "preview/showAssetBoundaries"
        )
        if asset_boundaries_tooltip:
            self._asset_boundaries_checkbox.setToolTip(
                QCoreApplication.translate(
                    "PreferencesDialog",
                    asset_boundaries_tooltip,
                )
            )
        self._asset_boundaries_checkbox.setFixedHeight(
            BROWSER_TOOLBAR_CONTROL_HEIGHT
        )
        self._asset_boundaries_checkbox.setChecked(False)
        self._asset_boundaries_checkbox.hide()
        self._asset_boundaries_checkbox.toggled.connect(
            self._on_asset_boundaries_toggled
        )
        self._transparent_index_checkbox = QCheckBox(
            self.tr("Transparent index"),
            self._background_controls,
        )
        self._transparent_index_checkbox.setFixedHeight(
            BROWSER_TOOLBAR_CONTROL_HEIGHT
        )
        self._transparent_index_checkbox.setToolTip(
            self.tr(
                "When checked, the format-defined transparent palette index is transparent; when unchecked, its palette color is shown."
            )
        )
        self._transparent_index_checkbox.setChecked(False)
        self._transparent_index_checkbox.hide()
        self._transparent_index_checkbox.toggled.connect(
            self._on_transparent_index_toggled
        )
        self._background_options_controls = QWidget(self._background_controls)
        background_options_layout = QHBoxLayout(
            self._background_options_controls
        )
        background_options_layout.setContentsMargins(0, 0, 0, 0)
        background_options_layout.setSpacing(6)
        self._background_options_controls_layout = background_options_layout
        for widget in (
            self._asset_boundaries_checkbox,
            self._shadow_combine_checkbox,
            self._shadow_color_button,
            self._transparent_index_checkbox,
            self._exclude_empty_frames_checkbox,
        ):
            background_options_layout.addWidget(widget)
        background_options_layout.addStretch(1)
        self._background_options_controls.hide()
        self._background_row = QWidget(self._background_controls)
        self._background_row_layout = QHBoxLayout(self._background_row)
        self._background_row_layout.setContentsMargins(0, 0, 0, 0)
        self._background_row_layout.setSpacing(6)
        self._image_controls.setParent(self._background_controls)
        for widget in (
            self._background_label,
            self._background_combo,
            self._background_color_button,
        ):
            was_hidden = widget.isHidden()
            widget.setParent(self._background_row)
            widget.setVisible(not was_hidden)
        self._background_row_layout.addWidget(self._background_label)
        self._background_row_layout.addWidget(self._background_combo)
        self._background_row_layout.addWidget(self._background_color_button)
        self._background_row_layout.addStretch(1)
        self._frame_row = QWidget(self._image_page)
        self._frame_row_layout = QHBoxLayout(self._frame_row)
        self._frame_row_layout.setContentsMargins(0, 0, 0, 0)
        self._frame_row_layout.setSpacing(6)
        for widget in (
            self._frame_label,
            self._frame_picker,
            self._play_button,
        ):
            was_hidden = widget.isHidden()
            widget.setParent(self._frame_row)
            widget.setVisible(not was_hidden)
        self._frame_row_layout.addWidget(self._frame_label)
        self._frame_row_layout.addWidget(self._frame_picker)
        self._frame_row_layout.addWidget(self._play_button)
        self._frame_row_layout.addStretch(1)
        self._frame_row.hide()
        background_layout.addWidget(self._background_row)
        background_layout.addWidget(self._image_controls)
        background_layout.addWidget(self._background_options_controls)
        self._background_controls.setFixedHeight(
            BROWSER_TOOLBAR_CONTROL_HEIGHT * 2
            + background_layout.spacing()
        )
        self._image_control_slots = QWidget(self._image_page)
        image_control_slots_layout = QVBoxLayout(self._image_control_slots)
        image_control_slots_layout.setContentsMargins(0, 0, 0, 0)
        image_control_slots_layout.setSpacing(4)
        image_control_slots_layout.addStretch(1)
        image_control_slots_layout.addWidget(self._model_controls)
        image_control_slots_layout.addWidget(self._zoom_controls)
        image_control_slots_layout.addWidget(self._frame_row)
        self._image_control_slots.setFixedHeight(
            BROWSER_TOOLBAR_CONTROL_HEIGHT * 3
            + image_control_slots_layout.spacing() * 2
        )
        self._image_control_slots.setSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Fixed,
        )
        image_layout.addWidget(self._image_control_slots)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._background_controls)
        self._stack_container = QWidget(self)
        stack_layout = QGridLayout(self._stack_container)
        stack_layout.setContentsMargins(0, 0, 0, 0)
        stack_layout.setSpacing(0)
        stack_layout.addWidget(self._stack, 0, 0)
        self._loading_overlay = _PreviewTransitionOverlay(
            self._stack_container
        )
        self._loading_overlay.set_message(self.tr("Loading preview..."))
        layout.addWidget(self._stack_container)

        self._animation_timer = QTimer(self)
        self._animation_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._animation_timer.setInterval(DEFAULT_ANIMATION_FIXED_INTERVAL_MS)
        self._animation_timer.timeout.connect(self._advance_frame)
        self.set_preview_background(
            self._preview_background_mode,
            self._custom_background_color,
        )
        self._background_controls.hide()
        self._preview_controls_ready = True
        self._reflow_preview_controls()
        self.set_popup_bounds_widget(self)

    def set_popup_bounds_widget(self, widget: QWidget | None) -> None:
        self._popup_bounds_widget = widget
        for menu in self.findChildren(RoundedMenu):
            menu.set_popup_bounds_widget(widget)
        for combo in self.findChildren(RoundedComboBox):
            combo.set_popup_bounds_widget(widget)

    @staticmethod
    def _message_page(text: str) -> QLabel:
        label = QLabel(text)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setWordWrap(True)
        return label

    def _reflow_preview_controls(self) -> None:
        if not getattr(self, "_preview_controls_ready", False):
            return

        def move_control(
            widget: QWidget,
            source: QHBoxLayout,
            target: QHBoxLayout,
            parent: QWidget,
        ) -> None:
            if widget.parentWidget() is parent and target.indexOf(widget) >= 0:
                return
            was_hidden = widget.isHidden()
            source.removeWidget(widget)
            widget.setParent(parent)
            target.insertWidget(max(0, target.count() - 1), widget)
            widget.setVisible(not was_hidden)

        def required_width(
            widgets: tuple[QWidget, ...],
            spacing: int,
            *,
            include_hidden: bool = False,
        ) -> int:
            measured = tuple(
                widget
                for widget in widgets
                if include_hidden or not widget.isHidden()
            )
            if not measured:
                return 0
            widths = [
                widget.minimumWidth()
                if widget.property("_previewMinimumWidthIgnored")
                or (
                    include_hidden
                    and widget.property("_previewMinimumWidthReservation")
                )
                else max(
                    widget.minimumWidth(),
                    widget.minimumSizeHint().width(),
                    widget.sizeHint().width(),
                )
                for widget in measured
            ]
            return sum(widths) + spacing * (len(widths) - 1)

        background_widgets = (
            self._background_label,
            self._background_combo,
            self._background_color_button,
        )
        palette_widgets = (
            self._palette_label,
            self._palette_combo,
            self._palette_use_categories_checkbox,
            self._palette_help_button,
            self._export_shp_frames_button,
        )
        option_widgets = (
            self._asset_boundaries_checkbox,
            self._shadow_combine_checkbox,
            self._shadow_color_button,
            self._transparent_index_checkbox,
            self._exclude_empty_frames_checkbox,
        )
        visible_options = tuple(
            widget for widget in option_widgets if not widget.isHidden()
        )
        frame_widgets = (
            self._frame_label,
            self._frame_picker,
            self._play_button,
        )
        zoom_widgets = (
            self._animation_sequence_button,
            self._shp_segments_button,
            self._auto_play_animation_checkbox,
            self._animation_loop_checkbox,
            self._animation_loop_combo,
            self._zoom_out_button,
            self._zoom_level_label,
            self._zoom_in_button,
            self._zoom_reset_button,
        ) + (
            (self._interaction_help_button,)
            if self._interaction_help_button is not None
            else ()
        )
        animation_widgets = (
            self._animation_playback_button,
            self._animation_game_version_combo,
            self._animation_effective_rate_label,
            self._animation_timing_help_button,
        )
        required_minimum_width = max(
            required_width(
                background_widgets + palette_widgets,
                self._background_row_layout.spacing(),
                include_hidden=True,
            ),
            required_width(
                option_widgets,
                self._background_options_controls_layout.spacing(),
                include_hidden=True,
            ),
            required_width(
                frame_widgets + animation_widgets,
                self._frame_row_layout.spacing(),
                include_hidden=True,
            ),
            required_width(
                zoom_widgets,
                self._zoom_controls_layout.spacing(),
                include_hidden=True,
            ),
        )
        previous_minimum_width = self.minimumWidth()
        self.setMinimumWidth(required_minimum_width)
        if required_minimum_width > previous_minimum_width:
            self._queue_owner_window_expansion()
        layout_mode = (
            tuple(widget.isHidden() for widget in background_widgets),
            tuple(widget.isHidden() for widget in palette_widgets),
            tuple(widget.isHidden() for widget in option_widgets),
            tuple(widget.isHidden() for widget in frame_widgets),
            tuple(widget.isHidden() for widget in animation_widgets),
            tuple(widget.isHidden() for widget in zoom_widgets),
        )
        if layout_mode == self._preview_control_layout_mode:
            return
        self._preview_control_layout_mode = layout_mode

        for widget in palette_widgets:
            move_control(
                widget,
                self._image_controls_layout,
                self._background_row_layout,
                self._background_row,
            )
        self._image_controls.hide()

        options_layout = self._background_options_controls_layout
        for widget in option_widgets:
            options_layout.removeWidget(widget)
        if visible_options:
            self._background_options_controls.setVisible(True)
            for widget in visible_options:
                options_layout.insertWidget(
                    max(0, options_layout.count() - 1),
                    widget,
                )
        else:
            self._background_options_controls.hide()

        animation_layout = self._animation_controls_layout
        for widget in animation_widgets:
            move_control(
                widget,
                animation_layout,
                self._frame_row_layout,
                self._frame_row,
            )
        has_frame_controls = any(
            not widget.isHidden() for widget in frame_widgets
        )
        has_animation_controls = any(
            not widget.isHidden() for widget in animation_widgets
        )
        self._frame_row.setVisible(
            has_frame_controls or has_animation_controls
        )
        self._animation_controls.hide()

    def _queue_owner_window_expansion(self) -> None:
        if self._window_expansion_pending:
            return
        self._window_expansion_pending = True
        QTimer.singleShot(0, self._expand_owner_window_to_minimum)

    def _expand_owner_window_to_minimum(self) -> None:
        self._window_expansion_pending = False
        owner_window = self.window()
        if owner_window is self or not owner_window.isWindow():
            return
        owner_layout = owner_window.layout()
        if owner_layout is not None:
            owner_layout.activate()
        minimum_width = max(
            owner_window.minimumWidth(),
            owner_window.minimumSizeHint().width(),
        )
        if owner_window.width() < minimum_width:
            owner_window.resize(minimum_width, owner_window.height())

    def set_preview_background(self, mode: str, custom_color: str) -> None:
        if mode not in {"checkerboard", "dark", "light", "green", "custom"}:
            mode = "checkerboard"
        color = QColor(custom_color)
        if not color.isValid():
            color = QColor("#00a000")
        custom_color = color.name(QColor.NameFormat.HexRgb)
        self._preview_background_mode = mode
        self._custom_background_color = custom_color

        blocker = QSignalBlocker(self._background_combo)
        index = self._background_combo.findData(mode)
        if index >= 0:
            self._background_combo.setCurrentIndex(index)
        del blocker
        self._image_view.setBackgroundBrush(
            _preview_background_brush(mode, custom_color)
        )
        self._voxel_view.set_preview_background(mode, custom_color)
        self._media_canvas.set_preview_background(mode, custom_color)
        if hasattr(self, "_loading_overlay"):
            self._loading_overlay.set_preview_background(mode, custom_color)
        if hasattr(self, "_image_loading_overlay"):
            self._image_loading_overlay.set_preview_background(
                mode,
                custom_color,
            )
        self._refresh_background_color_button(color)

    def shp_shadow_color(self) -> str:
        return self._shp_shadow_color

    def set_shp_shadow_color(self, color: str) -> None:
        normalized = normalize_shp_shadow_color(color)
        if normalized is None:
            normalized = DEFAULT_SHP_SHADOW_COLOR
        if normalized == self._shp_shadow_color:
            self._refresh_shadow_color_button(QColor(normalized))
            return
        self._shp_shadow_color = normalized
        self._refresh_shadow_color_button(QColor(normalized))
        if self._result is not None and self._result.is_shp:
            self._refresh_image()
        self.shp_export_state_changed.emit()

    def _choose_shp_shadow_color(self) -> None:
        dialog = ApplicationColorDialog(
            QColor(self._shp_shadow_color),
            self.window(),
        )
        dialog.setWindowTitle(self.tr("Choose SHP shadow color"))
        button_box = dialog.findChild(QtDialogButtonBox)
        dialog_buttons = button_box.buttons() if button_box is not None else ()
        ok_button = next(
            (
                button
                for button in dialog_buttons
                if button_box.buttonRole(button)
                == QtDialogButtonBox.ButtonRole.AcceptRole
            ),
            None,
        )
        if button_box is not None and ok_button is not None:
            reset_button = QPushButton(
                self.tr("Reset", "Reset the SHP shadow color"),
                button_box,
            )
            configure_dialog_button(
                reset_button,
                QDialogButtonBox.ButtonRole.ResetRole,
            )
            reset_button.setFixedHeight(30)
            button_layout = button_box.layout()
            ok_index = button_layout.indexOf(ok_button)
            if ok_index >= 0:
                button_layout.insertWidget(ok_index, reset_button)
                reset_button.clicked.connect(
                    lambda: dialog.setCurrentColor(
                        QColor(DEFAULT_SHP_SHADOW_COLOR)
                    )
                )
                dialog.currentColorChanged.connect(
                    lambda color: reset_button.setEnabled(
                        color.name(QColor.NameFormat.HexRgb)
                        != DEFAULT_SHP_SHADOW_COLOR
                    )
                )
                reset_button.setEnabled(
                    dialog.currentColor().name(QColor.NameFormat.HexRgb)
                    != DEFAULT_SHP_SHADOW_COLOR
                )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        selected = dialog.currentColor()
        if not selected.isValid():
            return
        color = selected.name(QColor.NameFormat.HexRgb)
        if color == self._shp_shadow_color:
            return
        self.set_shp_shadow_color(color)
        self.shp_shadow_color_preference_changed.emit(color)

    def set_asset_boundaries_visible(self, visible: bool) -> None:
        self._asset_boundaries_visible = bool(visible)
        blocker = QSignalBlocker(self._asset_boundaries_checkbox)
        self._asset_boundaries_checkbox.setChecked(self._asset_boundaries_visible)
        del blocker
        self._voxel_view.set_asset_boundaries_visible(
            self._asset_boundaries_visible
        )
        self._media_canvas.set_asset_boundaries_visible(
            self._asset_boundaries_visible
        )
        self._update_image_boundary_visibility()

    def set_transparent_index_transparent(self, transparent: bool) -> None:
        transparent = bool(transparent)
        if transparent == self._transparent_index_is_transparent:
            return
        self._transparent_index_is_transparent = transparent
        blocker = QSignalBlocker(self._transparent_index_checkbox)
        self._transparent_index_checkbox.setChecked(
            self._transparent_index_is_transparent
        )
        del blocker
        if self._result is not None and self._result.is_shp:
            self._refresh_image()
        self.shp_export_state_changed.emit()

    def _on_asset_boundaries_toggled(self, visible: bool) -> None:
        self.set_asset_boundaries_visible(visible)
        self.boundary_visibility_preference_changed.emit(bool(visible))

    def _on_transparent_index_toggled(self, transparent: bool) -> None:
        self.set_transparent_index_transparent(transparent)
        self.transparent_index_preference_changed.emit(bool(transparent))

    def _select_preview_background(self, index: int) -> None:
        mode = self._background_combo.itemData(index)
        if not mode:
            return
        if mode == "custom" and self._preview_background_mode == "custom":
            self._choose_preview_background_color()
            return
        self.set_preview_background(mode, self._custom_background_color)
        self.background_preference_changed.emit(
            self._preview_background_mode,
            self._custom_background_color,
        )

    def _choose_preview_background_color(self) -> None:
        dialog = ApplicationColorDialog(
            QColor(self._custom_background_color),
            self.window(),
        )
        dialog.setWindowTitle(self.tr("Choose preview background color"))
        if dialog.exec() == QDialog.DialogCode.Accepted:
            selected = dialog.currentColor()
        else:
            selected = QColor()
        if not selected.isValid():
            blocker = QSignalBlocker(self._background_combo)
            index = self._background_combo.findData(self._preview_background_mode)
            if index >= 0:
                self._background_combo.setCurrentIndex(index)
            del blocker
            return
        color = selected.name(QColor.NameFormat.HexRgb)
        self.set_preview_background("custom", color)
        self.background_preference_changed.emit("custom", color)

    def _refresh_background_color_button(self, color: QColor) -> None:
        swatch = QPixmap(18, 18)
        swatch.fill(color)
        painter = QPainter(swatch)
        painter.setPen(QPen(QColor(0, 0, 0, 210), 1))
        painter.drawRect(0, 0, 17, 17)
        painter.end()
        self._background_color_button.setIcon(QIcon(swatch))
        self._background_color_button.setIconSize(QSize(18, 18))
        show_color_button = self._preview_background_mode == "custom"
        custom_index = self._background_combo.findData("custom")
        if custom_index >= 0:
            custom_label = self.tr(
                "Custom (click to edit)" if show_color_button else "Custom"
            )
            if self._background_combo.itemText(custom_index) != custom_label:
                self._background_combo.setItemText(custom_index, custom_label)
        self._background_color_button.setVisible(show_color_button)
        color_button_slot_width = (
            self._background_color_button.width()
            + self._background_row_layout.spacing()
        )
        background_group_width = max(
            self._background_combo_base_width,
            self._background_combo_custom_width + color_button_slot_width,
        )
        self._background_combo.setFixedWidth(
            background_group_width - color_button_slot_width
            if show_color_button
            else background_group_width
        )

    def _refresh_shadow_color_button(self, color: QColor) -> None:
        swatch = QPixmap(18, 18)
        swatch.fill(color)
        painter = QPainter(swatch)
        painter.setPen(QPen(QColor("#ffffff"), 1))
        painter.drawRect(0, 0, 17, 17)
        painter.setPen(QPen(QColor("#202020"), 1))
        painter.drawRect(1, 1, 15, 15)
        painter.end()
        self._shadow_color_button.setIcon(QIcon(swatch))
        self._shadow_color_button.setIconSize(QSize(18, 18))

    def _update_background_controls(self) -> None:
        result = self._result
        self._refresh_shadow_merge_option(result)
        self._refresh_empty_frame_filter_option()
        supported = result is not None and (
            result.kind in {"image", "model"}
            or result.kind == "media"
        )
        supports_frame_controls = result is not None and result.kind in {
            "image",
            "model",
        }
        has_boundaries = result is not None and (
            result.kind == "image"
            or result.voxel_model is not None
            or (result.kind == "media" and result.is_video)
        )
        has_transparent_index = bool(
            result is not None
            and result.is_shp
            and result.frames
            and result.palettes
        )
        has_palette_choice = bool(
            supports_frame_controls and result is not None and result.palettes
        )
        can_pair_shadow_frames = bool(
            result is not None
            and result.is_shp
            and len(result.frames) >= 2
            and len(result.frames) % 2 == 0
        )
        if supported:
            self._background_area_activated = True
        self._background_controls.setVisible(self._background_area_activated)
        self._background_row.setVisible(supported)
        self._shadow_combine_checkbox.setVisible(
            result is not None and result.is_shp
        )
        self._shadow_combine_checkbox.setEnabled(can_pair_shadow_frames)
        self._shadow_color_button.setVisible(can_pair_shadow_frames)
        for widget in (
            self._palette_label,
            self._palette_combo,
            self._palette_use_categories_checkbox,
            self._palette_help_button,
        ):
            widget.setVisible(has_palette_choice)
        self._export_shp_frames_button.setVisible(
            result is not None
            and result.is_shp
            and bool(result.frames)
            and bool(result.palettes)
        )
        if not supports_frame_controls:
            self._frame_label.hide()
            self._frame_picker.hide()
            self._play_button.hide()
        self._asset_boundaries_checkbox.setVisible(has_boundaries)
        self._transparent_index_checkbox.setVisible(has_transparent_index)
        self._reflow_preview_controls()

    def _create_auto_play_checkbox(
        self,
        parent: QWidget,
        preference: str,
        tool_tip: str,
        accessible_name: str,
    ) -> QCheckBox:
        button = QCheckBox(parent)
        button.setText(self.tr("Auto-play"))
        button.setCheckable(True)
        button.setFixedHeight(BROWSER_TOOLBAR_CONTROL_HEIGHT)
        button.setFixedWidth(button.sizeHint().width())
        button.setToolTip(self.tr(tool_tip))
        button.setAccessibleName(self.tr(accessible_name))
        button.toggled.connect(
            lambda enabled, key=preference: self._toggle_auto_play_preference(
                key,
                enabled,
            )
        )
        return button

    def _hide_loading_overlays(self) -> None:
        self._loading_overlay.hide()
        self._image_loading_overlay.hide()
        self._loading_overlay.set_retains_preview(False)
        self._image_loading_overlay.set_retains_preview(False)
        self._loading_transition_active = False

    def show_empty(self) -> None:
        self._pending_transition_media_result = None
        self._reset_media()
        self._result = None
        self._reset_shp_segment_selection()
        self._background_area_activated = False
        self._update_background_controls()
        self._voxel_view.clear_model()
        self._document.show_empty()
        self._dat_model_clear()
        self._hide_loading_overlays()
        self._stack.setCurrentWidget(self._empty)
        self._update_animation_timing_controls()

    def show_loading(self) -> None:
        self._animation_timer.stop()
        self._resume_animation_on_activate = False
        self._resume_media_on_activate = False
        if self._pending_transition_media_result is not None:
            self._pending_transition_media_result = None
            self._media_player.stop(block_interaction=True)
        self._media_player.pause()
        current_result = self._result
        retain_vlc_preview = (
            current_result is not None and current_result.kind == "media"
        )
        if not retain_vlc_preview:
            self._reset_media()
            self._result = None
            self._reset_shp_segment_selection()
            self._background_area_activated = False
            self._update_background_controls()
            self._voxel_view.clear_model()
            self._dat_model_clear()
            self._message.clear()
            self._stack.setCurrentWidget(self._message)
            self._update_animation_timing_controls()

        self._hide_loading_overlays()
        self._loading_transition_active = True
        self._loading_overlay.set_retains_preview(retain_vlc_preview)
        self._loading_overlay.set_message(self.tr("Loading preview..."))
        self._loading_overlay.show()
        self._loading_overlay.raise_()

    def show_result(
        self,
        result: EntryPreviewResult,
        encoding: str,
    ) -> DecodedDocument | None:
        if self._loading_transition_active and result.kind == "media":
            self._begin_media_preview_transition(result)
            return None
        self._pending_transition_media_result = None
        self._reset_media()
        self._combine_shp_shadow_frames = False
        self._shadow_combine_checkbox.hide()
        self._result = result
        self._update_background_controls()
        if result.voxel_model is None:
            self._voxel_view.clear_model()
        if result.kind == "dat":
            self._dat_title.setText(
                self.tr('{0} | {1:,} records').format(result.dat_format, len(result.dat_records))
            )
            self._dat_table_model.set_records(result.dat_records)
            self._stack.setCurrentWidget(self._dat_page)
            self._hide_loading_overlays()
            return None
        self._dat_model_clear()
        if result.kind == "document" and result.document is not None:
            decoded = self._document.show_result(result.document, encoding)
            self._stack.setCurrentWidget(self._document)
            self._hide_loading_overlays()
            return decoded
        if result.kind == "message":
            self._message.setText(
                self.tr(result.message)
                if result.message
                else self.tr("Preview is not available for this entry.")
            )
            self._stack.setCurrentWidget(self._message)
            self._hide_loading_overlays()
            return None
        if result.kind in {"image", "model"}:
            self._prepare_image(result)
            self._stack.setCurrentWidget(self._image_page)
            self._reset_image_zoom()
            if (
                self._supports_animation_playback(result)
                and self._auto_play_animation_for_result(result)
            ):
                if self._is_active:
                    self._start_animation_timer()
                    self._play_button.setText(self.tr("Pause"))
                else:
                    self._resume_animation_on_activate = True
            self._hide_loading_overlays()
            return None
        if result.kind == "palette" and result.palette is not None:
            self._palette_title.setText(
                self.tr('{0} | {1} colors').format(result.palette.name, result.palette.color_count)
            )
            self._palette_grid.set_palette(result.palette)
            self._stack.setCurrentWidget(self._palette_page)
            self._hide_loading_overlays()
            return None
        if result.kind == "media":
            self._prepare_media(result)
            self._stack.setCurrentWidget(self._media_page)
            self._hide_loading_overlays()
            auto_play_media = (
                self._auto_play_video if result.is_video else self._auto_play_audio
            )
            if auto_play_media:
                if self._media_play.isEnabled():
                    if self._is_active:
                        self._play_media()
                    else:
                        self._resume_media_on_activate = True
                elif self._media_player.has_pending_media:
                    self._resume_media_on_activate = True
            return None
        self._message.setText(self.tr("Preview is not available for this entry."))
        self._stack.setCurrentWidget(self._message)
        self._hide_loading_overlays()
        return None

    def _begin_media_preview_transition(
        self,
        result: EntryPreviewResult,
    ) -> None:
        self._pending_transition_media_result = result
        ready = self._media_player.set_media_data(
            result.media_data,
            result.media_suffix or (".bik" if result.is_video else ".wav"),
        )
        if ready:
            self._finish_media_preview_transition(result, ready=True)
            return
        if not self._media_player.has_pending_media:
            if self._pending_transition_media_result is result:
                self._finish_media_preview_transition(
                    result,
                    ready=False,
                    error_message=self.tr("VLC could not prepare this media."),
                )
            return
        self._resume_media_on_activate = (
            self._auto_play_video if result.is_video else self._auto_play_audio
        )

    def _finish_media_preview_transition(
        self,
        result: EntryPreviewResult,
        *,
        ready: bool,
        error_message: str = "",
    ) -> None:
        if self._pending_transition_media_result is not result:
            return
        self._pending_transition_media_result = None
        self._result = result
        self._combine_shp_shadow_frames = False
        self._shadow_combine_checkbox.hide()
        self._update_background_controls()
        if result.voxel_model is None:
            self._voxel_view.clear_model()
        self._dat_model_clear()
        self._prepare_media(result, media_ready=ready)
        self._stack.setCurrentWidget(self._media_page)
        if not ready:
            self._resume_media_on_activate = False
            self._media_player.hide()
            self._media_canvas.set_placeholder_text(
                error_message or self.tr("VLC could not prepare this media.")
            )
            self._media_placeholder.setVisible(True)
        else:
            auto_play_media = (
                self._auto_play_video if result.is_video else self._auto_play_audio
            )
            if auto_play_media:
                if self._is_active:
                    self._play_media()
                else:
                    self._resume_media_on_activate = True
            else:
                self._resume_media_on_activate = False
        self._hide_loading_overlays()
        self._update_animation_timing_controls()

    def _dat_model_clear(self) -> None:
        self._dat_title.clear()
        self._dat_table_model.set_records(())

    def set_auto_play_preferences(
        self,
        *,
        shp_animations: bool,
        hva_animations: bool,
        audio: bool,
        video: bool,
    ) -> None:
        self._auto_play_shp_animations = shp_animations
        self._auto_play_hva_animations = hva_animations
        self._auto_play_audio = audio
        self._auto_play_video = video
        animation_preference = (
            self._animation_preference_for_result(self._result)
            if self._result is not None
            else None
        )
        animation_enabled = (
            self._auto_play_animation_preference(animation_preference)
            if animation_preference is not None
            else False
        )
        for button, enabled in (
            (self._auto_play_animation_checkbox, animation_enabled),
            (self._auto_play_audio_checkbox, audio),
            (self._auto_play_video_checkbox, video),
        ):
            blocker = QSignalBlocker(button)
            button.setChecked(enabled)
            del blocker

    def set_animation_playback_preferences(
        self,
        mode: str,
        game_mode: str,
        speed_level: int,
        custom_speed_fps: int = DEFAULT_ANIMATION_CUSTOM_SPEED_FPS,
    ) -> None:
        (
            mode,
            game_mode,
            speed_level,
            custom_speed_fps,
        ) = normalize_animation_playback_preferences(
            mode,
            game_mode,
            speed_level,
            custom_speed_fps,
        )
        if (
            mode,
            game_mode,
            speed_level,
            custom_speed_fps,
        ) == self.animation_playback_preferences():
            self._sync_animation_playback_controls()
            return
        was_playing = self._animation_timer.isActive()
        self._animation_playback_mode = mode
        self._animation_game_mode = game_mode
        self._animation_speed_level = speed_level
        self._animation_custom_speed_fps = custom_speed_fps
        self._sync_animation_playback_controls()
        if was_playing:
            self._start_animation_timer()

    def game_config_version_preference(self) -> str:
        return self._animation_game_config_version

    # @arch mix-browser.entry-preview-game-config-version-handler handler | en: Applies a selected Rules/Art version to the current preview | zh: 将选中的 Rules/Art 版本应用到当前预览
    def _select_game_config_version(self, index: int) -> None:
        version = self._animation_game_version_combo.itemData(index)
        if version not in {"ra2", "yr"} or version == self._animation_game_config_version:
            return
        self._animation_game_config_version = version
        self.game_config_version_changed.emit(version)

    def _sync_game_config_version(self, result: EntryPreviewResult) -> None:
        available = set(result.available_game_versions)
        self._animation_game_version_combo.setEnabled(bool(available))
        model = self._animation_game_version_combo.model()
        if isinstance(model, QStandardItemModel):
            for index in range(self._animation_game_version_combo.count()):
                item = model.item(index)
                if item is not None:
                    item.setEnabled(
                        self._animation_game_version_combo.itemData(index)
                        in available
                    )
        version = result.animation_game_version
        index = self._animation_game_version_combo.findData(version)
        if index < 0:
            return
        blocker = QSignalBlocker(self._animation_game_version_combo)
        self._animation_game_version_combo.setCurrentIndex(index)
        del blocker
        self._animation_game_config_version = version

    def restore_game_config_version(
        self,
        result: EntryPreviewResult,
    ) -> bool:
        if self._result is not result:
            return False
        self._sync_game_config_version(result)
        self._update_animation_timing_controls()
        return True

    def set_animation_fixed_interval_ms(self, duration_ms: int) -> None:
        try:
            duration_ms = int(duration_ms)
        except (TypeError, ValueError):
            duration_ms = DEFAULT_ANIMATION_FIXED_INTERVAL_MS
        if not 1 <= duration_ms <= MAX_ANIMATION_FIXED_INTERVAL_MS:
            duration_ms = DEFAULT_ANIMATION_FIXED_INTERVAL_MS
        if duration_ms == self._animation_fixed_interval_ms:
            return
        was_playing = self._animation_timer.isActive()
        self._animation_fixed_interval_ms = duration_ms
        self._sync_animation_playback_controls()
        if was_playing:
            self._start_animation_timer()

    def animation_playback_preferences(self) -> tuple[str, str, int, int]:
        return (
            self._animation_playback_mode,
            self._animation_game_mode,
            self._animation_speed_level,
            self._animation_custom_speed_fps,
        )

    def animation_fixed_interval_ms(self) -> int:
        return self._animation_fixed_interval_ms

    def animation_playback_frame_rate(self) -> int | None:
        if self._animation_playback_mode != ANIMATION_PLAYBACK_RA2_YR:
            return None
        return animation_playback_rate(
            self._animation_game_mode,
            self._animation_speed_level,
            self._animation_custom_speed_fps,
        )

    def animation_playback_description(self) -> str:
        if self._animation_playback_mode == ANIMATION_PLAYBACK_FIXED:
            return self.tr("Fixed interval ({0} ms)").format(
                self._animation_fixed_interval_ms
            )
        game_mode_label = self._animation_game_mode_label(
            self._animation_game_mode
        )
        description = self.tr("RA2/YR {0} level {1} ({2} FPS)").format(
            game_mode_label,
            self._animation_speed_level,
            self.animation_playback_frame_rate(),
        )
        return description

    def _animation_game_mode_label(self, game_mode: str) -> str:
        if game_mode == "single-player":
            return self.tr("single-player")
        return self.tr("multiplayer")

    def _animation_game_mode_abbreviation(self, game_mode: str) -> str:
        if game_mode == "single-player":
            return self.tr("SP")
        return self.tr("MP")

    def _select_animation_playback(
        self,
        mode: str,
        game_mode: str,
        speed_level: int,
        custom_speed_fps: int = DEFAULT_ANIMATION_CUSTOM_SPEED_FPS,
    ) -> None:
        self.set_animation_playback_preferences(
            mode,
            game_mode,
            speed_level,
            custom_speed_fps,
        )
        self.animation_playback_preference_changed.emit(
            *self.animation_playback_preferences()
        )

    def _select_fixed_animation_playback(
        self,
        _checked: bool = False,
    ) -> None:
        self._select_or_edit_animation_playback(
            ANIMATION_PLAYBACK_FIXED,
            self._animation_game_mode,
            self._animation_speed_level,
            self._prompt_custom_fixed_frame_duration,
        )

    def _select_custom_animation_speed_playback(
        self,
        _checked: bool = False,
    ) -> None:
        self._select_or_edit_animation_playback(
            ANIMATION_PLAYBACK_RA2_YR,
            "single-player",
            6,
            self._prompt_custom_animation_speed_rate,
        )

    def _select_or_edit_animation_playback(
        self,
        mode: str,
        game_mode: str,
        speed_level: int,
        edit_callback: Callable[[], None],
    ) -> None:
        already_selected = self._animation_playback_mode == mode and (
            mode == ANIMATION_PLAYBACK_FIXED
            or (
                self._animation_game_mode == game_mode
                and self._animation_speed_level == speed_level
            )
        )
        if already_selected:
            edit_callback()
            return
        self._select_animation_playback(
            mode,
            game_mode,
            speed_level,
            self._animation_custom_speed_fps,
        )

    def _animation_playback_button_width_candidates(self) -> tuple[str, ...]:
        candidates = [
            self.tr("{0} ms").format(MAX_ANIMATION_FIXED_INTERVAL_MS)
        ]
        for game_mode in ("single-player", "multiplayer"):
            translated_abbreviation = self._animation_game_mode_abbreviation(
                game_mode
            )
            candidates.extend(
                self.tr("{0} L{1}").format(
                    translated_abbreviation,
                    level,
                )
                for level in RA2_YR_GAME_SPEED_FPS[game_mode]
            )
        return tuple(candidates)

    def _animation_playback_at_end(self) -> bool:
        sequence = self._animation_frame_sequence()
        if not sequence:
            return False
        cursor = self._sync_animation_sequence_cursor()
        return cursor == len(sequence) - 1

    def _current_animation_frame_number(self) -> int | None:
        result = self._result
        if result is None:
            return None
        if result.is_shp:
            return self._current_preview_shp_frame_number()
        if 0 <= self._frame_index < self._display_frame_count(result):
            return self._frame_index + 1
        return None

    def _set_current_animation_frame(self, frame_number: int) -> bool:
        result = self._result
        if result is None:
            return False
        if result.is_shp:
            return self._set_preview_shp_frame(
                frame_number,
                mark_playback_start=False,
            )
        display_numbers = self._display_frame_numbers(result)
        try:
            frame_index = display_numbers.index(frame_number)
        except ValueError:
            return False
        self._select_frame(frame_index)
        return True

    def _animation_frame_sequence(self) -> tuple[int, ...]:
        result = self._result
        if result is None:
            return ()
        animation_loop_mode = self._effective_animation_loop_mode()
        cycle_plan = self.current_shp_game_cycle_plan()
        base_sequence_source = (
            cycle_plan.frame_numbers
            if cycle_plan is not None
            else self._display_frame_numbers(result)
        )
        base_sequence = tuple(base_sequence_source)
        start_frame = self._animation_sequence_start_frame
        if (
            self._animation_frame_sequence_cache_valid
            and self._animation_frame_sequence_cache_result is result
            and self._animation_frame_sequence_cache_source
            is base_sequence_source
            and self._animation_frame_sequence_cache_selections
            is self._shp_segment_selections
            and self._animation_frame_sequence_cache_loop_mode
            == animation_loop_mode
            and self._animation_frame_sequence_cache_sequence_mode
            == self._animation_sequence_mode
            and self._animation_frame_sequence_cache_start_frame == start_frame
            and self._animation_frame_sequence_cache_combine_shadows
            == self._combine_shp_shadow_frames
        ):
            self._animation_repeat_start_index = (
                self._animation_frame_sequence_cache_repeat_start_index
            )
            self._animation_frame_sequence_timing_sources = (
                self._animation_frame_sequence_cache_timing_sources
            )
            return self._animation_frame_sequence_cache
        self._animation_repeat_start_index = None
        base_timing_sources: tuple[
            ShpFrameSegment | ShpFrameSegmentOpening | None,
            ...,
        ] = (None,) * len(base_sequence)
        if (
            start_frame is not None
            and self._animation_sequence_mode == _ANIMATION_SEQUENCE_FORWARD
        ):
            original_sequence = base_sequence
            try:
                start_index = base_sequence.index(start_frame)
            except ValueError:
                # A manual jump may target a segment omitted from the inferred
                # game action cycle.  Start from the visible frame range while
                # retaining the requested frame as the playback origin.
                base_sequence = tuple(self._display_frame_numbers(result))
                base_timing_sources = (None,) * len(base_sequence)
                try:
                    start_index = base_sequence.index(start_frame)
                except ValueError:
                    self._animation_sequence_start_frame = None
                    base_sequence = original_sequence
                else:
                    base_sequence = (
                        base_sequence[start_index:]
                        + base_sequence[:start_index]
                    )
                    base_timing_sources = (
                        base_timing_sources[start_index:]
                        + base_timing_sources[:start_index]
                    )
            else:
                base_sequence = (
                    base_sequence[start_index:]
                    + base_sequence[:start_index]
                )
                base_timing_sources = (
                    base_timing_sources[start_index:]
                    + base_timing_sources[:start_index]
                )
        if (
            result.is_shp
            and (cycle_plan is None or cycle_plan.fallback_to_container_order)
        ):
            base_sequence, base_timing_sources = (
                self._serialize_identical_timing_ranges(
                    result,
                    base_sequence,
                )
            )
        ordered_by_loop_unit = False
        if (
            animation_loop_mode == ANIMATION_LOOP_FOLLOW_SEGMENT
            and result.is_shp
            and base_sequence
        ):
            selected_sources = tuple(
                dict.fromkeys(
                    selection.opening or selection.segment
                    for selection in self._shp_segment_selections
                )
            )
            loop_sources = selected_sources or result.shp_frame_segments

            def display_frame_number(frame_number: int) -> int | None:
                display_numbers = self._to_display_frame_numbers(
                    result,
                    (frame_number,),
                )
                return display_numbers[0] if display_numbers else None

            loop_indices, self._animation_repeat_start_index = (
                resolve_shp_animation_loop_indices(
                    loop_sources,
                    base_sequence,
                    len(result.frames),
                    frame_mapper=display_frame_number,
                    sequence_mode=self._animation_sequence_mode,
                )
            )
            base_sequence = tuple(base_sequence[index] for index in loop_indices)
            base_timing_sources = tuple(
                base_timing_sources[index] for index in loop_indices
            )
            ordered_by_loop_unit = True
        if ordered_by_loop_unit:
            sequence = base_sequence
            timing_sources = base_timing_sources
        else:
            sequence_indices = shp_animation_sequence_indices(
                len(base_sequence),
                self._animation_sequence_mode,
            )
            sequence = tuple(base_sequence[index] for index in sequence_indices)
            timing_sources = tuple(
                base_timing_sources[index] for index in sequence_indices
            )
        if (
            start_frame is not None
            and self._animation_sequence_mode != _ANIMATION_SEQUENCE_FORWARD
        ):
            try:
                start_index = sequence.index(start_frame)
            except ValueError:
                pass
            else:
                sequence = sequence[start_index:] + sequence[:start_index]
                timing_sources = (
                    timing_sources[start_index:]
                    + timing_sources[:start_index]
                )
                if self._animation_repeat_start_index is not None:
                    self._animation_repeat_start_index = (
                        self._animation_repeat_start_index - start_index
                    ) % len(sequence)
        self._animation_frame_sequence_cache_valid = True
        self._animation_frame_sequence_cache_result = result
        self._animation_frame_sequence_cache_source = base_sequence_source
        self._animation_frame_sequence_cache_selections = (
            self._shp_segment_selections
        )
        self._animation_frame_sequence_cache_loop_mode = (
            animation_loop_mode
        )
        self._animation_frame_sequence_cache_sequence_mode = (
            self._animation_sequence_mode
        )
        self._animation_frame_sequence_cache_start_frame = start_frame
        self._animation_frame_sequence_cache_combine_shadows = (
            self._combine_shp_shadow_frames
        )
        self._animation_frame_sequence_cache = sequence
        self._animation_frame_sequence_timing_sources = timing_sources
        self._animation_frame_sequence_cache_timing_sources = timing_sources
        self._animation_frame_sequence_cache_repeat_start_index = (
            self._animation_repeat_start_index
        )
        return sequence

    def _serialize_identical_timing_ranges(
        self,
        result: EntryPreviewResult,
        frame_numbers: tuple[int, ...],
    ) -> tuple[
        tuple[int, ...],
        tuple[ShpFrameSegment | ShpFrameSegmentOpening | None, ...],
    ]:
        selections = self._shp_segment_selections
        if len(selections) < 2 or not frame_numbers:
            return frame_numbers, (None,) * len(frame_numbers)
        sources = tuple(
            selection.opening or selection.segment
            for selection in selections
        )

        selections_by_range: dict[
            tuple[int, ...],
            list[ShpFrameSegment | ShpFrameSegmentOpening],
        ] = {}
        for selection, source in zip(selections, sources):
            source_frames = self._to_display_frame_numbers(
                result,
                selection.frame_numbers(len(result.frames)),
            )
            if not source_frames:
                continue
            range_key = tuple(sorted(set(source_frames)))
            selections_by_range.setdefault(range_key, []).append(source)

        candidate_ranges = {
            range_key: range_sources
            for range_key, range_sources in selections_by_range.items()
            if len(range_sources) > 1
            and len(
                {
                    (
                        source.frame_delay_ticks,
                        source.frame_delay_normalized,
                        source.total_duration_ticks,
                    )
                    for source in range_sources
                }
            )
            > 1
        }
        if not candidate_ranges:
            return frame_numbers, (None,) * len(frame_numbers)

        range_sets = {
            range_key: set(range_key)
            for range_key in selections_by_range
        }
        replacements: dict[
            int,
            tuple[
                int,
                tuple[int, ...],
                tuple[ShpFrameSegment | ShpFrameSegmentOpening, ...],
            ],
        ] = {}
        for range_key, range_sources in candidate_ranges.items():
            if any(
                source.loop_count not in {None, 1}
                for source in range_sources
            ):
                continue
            range_frames = range_sets[range_key]
            if any(
                range_frames & other_frames
                for other_key, other_frames in range_sets.items()
                if other_key != range_key
            ):
                continue
            positions = tuple(
                index
                for index, frame_number in enumerate(frame_numbers)
                if frame_number in range_frames
            )
            if (
                len(positions) != len(range_frames)
                or not positions
                or positions != tuple(
                    range(positions[0], positions[-1] + 1)
                )
            ):
                continue
            displayed_range = tuple(
                frame_numbers[index] for index in positions
            )
            replacements[positions[0]] = (
                positions[-1] + 1,
                displayed_range,
                tuple(range_sources),
            )
        if not replacements:
            return frame_numbers, (None,) * len(frame_numbers)

        output_frames: list[int] = []
        output_sources: list[
            ShpFrameSegment | ShpFrameSegmentOpening | None
        ] = []
        index = 0
        while index < len(frame_numbers):
            replacement = replacements.get(index)
            if replacement is None:
                output_frames.append(frame_numbers[index])
                output_sources.append(None)
                index += 1
                continue
            end, displayed_range, range_sources = replacement
            for source in range_sources:
                output_frames.extend(displayed_range)
                output_sources.extend((source,) * len(displayed_range))
            index = end
        return tuple(output_frames), tuple(output_sources)

    def _sync_animation_sequence_cursor(
        self,
        *,
        preserve_cursor: bool = True,
    ) -> int | None:
        sequence = self._animation_frame_sequence()
        frame_number = self._current_animation_frame_number()
        if not sequence or frame_number is None:
            self._animation_sequence_cursor = None
            return None
        cursor = self._animation_sequence_cursor
        if (
            preserve_cursor
            and cursor is not None
            and 0 <= cursor < len(sequence)
            and sequence[cursor] == frame_number
        ):
            return cursor
        try:
            cursor = sequence.index(frame_number)
        except ValueError:
            cursor = None
        self._animation_sequence_cursor = cursor
        return cursor

    def _set_animation_sequence_mode(self, mode: str) -> None:
        if mode not in self._animation_sequence_actions:
            return
        if mode == self._animation_sequence_mode:
            return
        self._animation_sequence_mode = mode
        self._animation_sequence_start_frame = None
        self._animation_sequence_actions[mode].setChecked(True)
        self._refresh_animation_sequence_button_label()
        self.animation_sequence_mode_changed.emit(mode)
        sequence = self._animation_frame_sequence()
        cursor = 0 if sequence else None
        self._animation_sequence_cursor = cursor
        if cursor is not None:
            self._set_current_animation_frame(sequence[cursor])
        cycle_plan = self.current_shp_game_cycle_plan()
        if cycle_plan is not None and cursor is not None:
            frame_number = sequence[cursor]
            try:
                self._shp_game_cycle_cursor = (
                    cycle_plan.frame_numbers.index(frame_number)
                )
            except ValueError:
                self._shp_game_cycle_cursor = None
        if self._animation_timer.isActive():
            self._animation_interval_phase = 0.0
            self._schedule_next_animation_interval()

    def _set_animation_loop_mode(self, mode: object) -> None:
        mode = normalize_animation_loop_mode(mode)
        if mode == self._animation_loop_mode:
            return
        self._animation_loop_mode = mode
        self._animation_frame_sequence_cache_valid = False
        self.animation_loop_mode_preference_changed.emit(mode)

    def _effective_animation_loop_mode(self) -> str:
        if (
            self._shp_frame_export_mode
            and not self._export_animation_loop_mode_supported
        ):
            return ANIMATION_LOOP_IGNORE_SEGMENT
        return self._animation_loop_mode

    def set_animation_loop_mode(self, mode: str) -> None:
        self._animation_loop_mode = normalize_animation_loop_mode(mode)
        blocker = QSignalBlocker(self._animation_loop_combo)
        index = self._animation_loop_combo.findData(
            self._effective_animation_loop_mode()
        )
        self._animation_loop_combo.setCurrentIndex(index)
        del blocker
        self._animation_frame_sequence_cache_valid = False

    def _set_animation_loop_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._animation_loop_enabled:
            return
        self._animation_loop_enabled = enabled
        if (
            not enabled
            and self._animation_timer.isActive()
            and self._animation_playback_at_end()
        ):
            self._animation_timer.stop()
            self._play_button.setText(self.tr("Play"))
        self.animation_loop_enabled_changed.emit(enabled)

    def set_animation_loop_enabled(self, enabled: bool) -> None:
        self._animation_loop_enabled = bool(enabled)
        blocker = QSignalBlocker(self._animation_loop_checkbox)
        self._animation_loop_checkbox.setChecked(
            self._animation_loop_enabled
        )
        del blocker

    def shp_animation_loop_enabled(self) -> bool:
        return self._animation_loop_enabled

    def shp_animation_sequence_mode(self) -> str:
        return self._animation_sequence_mode

    def shp_animation_loop_mode(self) -> str:
        return self._effective_animation_loop_mode()

    def _refresh_animation_sequence_button_label(self) -> None:
        label = next(
            (
                self.tr(label)
                for mode, label in _ANIMATION_SEQUENCE_OPTIONS
                if mode == self._animation_sequence_mode
            ),
            None,
        )
        if label is None:
            return
        self._animation_sequence_button.setText(label)
        self._set_export_output_emphasis(
            self._animation_sequence_button,
            self._shp_frame_export_mode
            and self._export_animation_sequence_affects_output,
        )
        self._set_export_output_emphasis(
            self._animation_sequence_menu,
            self._shp_frame_export_mode
            and self._export_animation_sequence_affects_output,
        )

    def set_animation_auto_loop(self, enabled: bool) -> None:
        """Compatibility adapter for callers using the former boolean API."""
        self.set_animation_loop_enabled(enabled)

    def _sync_animation_playback_controls(self) -> None:
        selected = self.animation_playback_preferences()
        for key, action in self._animation_playback_actions.items():
            if key == (ANIMATION_PLAYBACK_RA2_YR, "single-player", 6):
                custom_level_selected = (
                    selected[0] == ANIMATION_PLAYBACK_RA2_YR
                    and selected[1:3] == ("single-player", 6)
                )
                action.setText(
                    self.tr(
                        "Level 6 (custom: {0} FPS) (click to edit)"
                        if custom_level_selected
                        else "Level 6 (custom: {0} FPS)"
                    ).format(self._animation_custom_speed_fps)
                )
            action.setChecked(
                key[0] == selected[0]
                and (
                    key[0] == ANIMATION_PLAYBACK_FIXED
                    or key[1:] == selected[1:3]
                )
            )
        fixed_action = self._animation_playback_actions[
            (ANIMATION_PLAYBACK_FIXED, "single-player", 2)
        ]
        fixed_action.setText(
            self.tr("Fixed frame duration... (click to edit)")
            if selected[0] == ANIMATION_PLAYBACK_FIXED
            else self.tr("Fixed frame duration...")
        )
        if self._animation_playback_mode == ANIMATION_PLAYBACK_FIXED:
            button_text = self.tr("{0} ms").format(
                self._animation_fixed_interval_ms
            )
        else:
            game_mode_abbreviation = self._animation_game_mode_abbreviation(
                self._animation_game_mode
            )
            button_text = self.tr("{0} L{1}").format(
                game_mode_abbreviation,
                self._animation_speed_level,
            )
        self._animation_playback_button.setText(button_text)
        timing_affects_output = bool(
            self._shp_frame_export_mode
            and self._export_animation_timing_affects_output
        )
        self._set_export_output_emphasis(
            self._animation_playback_button,
            timing_affects_output,
        )
        self._set_export_output_emphasis(
            self._animation_playback_menu,
            timing_affects_output,
        )
        self._animation_playback_button.set_popup_text_candidates(
            self._animation_playback_button_width_candidates()
        )
        self._animation_playback_button.setToolTip(
            self.tr("Playback settings: {0}").format(
                self.animation_playback_description()
            )
        )
        self._update_animation_timing_controls()
        if hasattr(self, "_animation_controls_layout"):
            self._reflow_preview_controls()

    @staticmethod
    def _format_timing_value(value: Fraction) -> str:
        if value.denominator == 1:
            return str(value.numerator)
        return f"{float(value):.2f}".rstrip("0").rstrip(".")

    def _animation_config_detail_lines(
        self,
        result: EntryPreviewResult,
    ) -> list[str]:
        version_label = "RA2" if result.animation_game_version == "ra2" else "YR"
        lines = [
            self.tr("Rules/Art version: {0}").format(version_label)
        ]
        if not result.animation_config_from_index:
            return lines

        lines.append(
            self.tr(
                "Using cached game index data from the most recent index build."
            )
        )
        sources = dict(result.animation_config_sources)
        for config_kind in ("Rules", "Art"):
            source = sources.get(config_kind, "") or self.tr("Not found")
            lines.append(self.tr("{0} source: {1}").format(config_kind, source))

        for conflict in result.animation_config_conflicts:
            config_kind = "Rules" if conflict.config_kind == "rules" else "Art"
            source = sources.get(config_kind, "") or self.tr("Not found")
            if conflict.conflict_kind == "section":
                lines.append(
                    self.tr(
                        "Duplicate section [{0}] in {1}."
                    ).format(conflict.section, source)
                )
            else:
                lines.append(
                    self.tr(
                        "Duplicate key {0} in section [{1}] of {2}."
                    ).format(conflict.key, conflict.section, source)
                )
        return lines

    def _animation_config_preview_html(
        self,
        result: EntryPreviewResult,
        *,
        background_color: str,
        text_color: str,
        border_color: str,
        cycle_plan: ShpGameCyclePlan | None,
    ) -> str:
        contents = dict(result.animation_config_contents)
        config_sections = {
            kind: _animation_config_sections(contents.get(kind, ""))
            for kind in ("Rules", "Art")
        }
        included: dict[str, set[str]] = {"Rules": set(), "Art": set()}
        highlighted: dict[str, dict[str, set[str]]] = {
            "Rules": {},
            "Art": {},
        }

        def add_source(
            section_name: str,
            source_key: str,
            preferred_kind: str | None = None,
            *,
            highlight: bool = True,
        ) -> None:
            if not section_name:
                return
            keys = _animation_config_source_keys(source_key)
            available = [
                kind
                for kind, sections in config_sections.items()
                if section_name in sections
            ]
            if not available:
                return
            matching: dict[str, set[str]] = {}
            for kind in available:
                actual_keys = {
                    key
                    for block in config_sections[kind][section_name]
                    for line in block
                    if (key := _animation_config_line_key(line))
                }
                matched_keys = keys & actual_keys
                if "!image" in keys and any(
                    (line.split("=", 1)[0] if "=" in line else line).strip()
                    == "Image"
                    for block in config_sections[kind][section_name]
                    for line in block
                ):
                    matched_keys.add("!image")
                if matched_keys:
                    matching[kind] = matched_keys
            if matching:
                chosen_kinds = (
                    (preferred_kind,)
                    if preferred_kind in matching
                    else tuple(matching)
                )
                for kind in chosen_kinds:
                    included[kind].add(section_name)
                    if highlight:
                        highlighted[kind].setdefault(section_name, set()).update(
                            matching[kind]
                        )
                return
            if preferred_kind in available:
                included[preferred_kind].add(section_name)
            elif len(available) == 1:
                included[available[0]].add(section_name)

        current_frame = self._current_preview_shp_frame_number()
        frame_timing = self._shp_frame_timing_for_frame(current_frame)
        selections = shp_frame_segment_timing_selections(
            result.shp_frame_segments,
            self._shp_segment_selections,
        )
        relevant_sources = []
        current_frame_source_ids: set[int] = set()
        if cycle_plan is not None and not cycle_plan.fallback_to_container_order:
            cycle_names = {
                name.strip().casefold()
                for name in (
                    *cycle_plan.action_names,
                    *cycle_plan.resting_name.split(","),
                )
                if name.strip()
            }
            for selection in selections:
                source = selection.opening or selection.segment
                if source.name.casefold() not in cycle_names:
                    continue
                displayed_frames = self._to_display_frame_numbers(
                    result,
                    selection.frame_numbers(len(result.frames)),
                )
                relevant_sources.append(source)
                is_current = (
                    current_frame is None or current_frame in displayed_frames
                )
                if is_current:
                    current_frame_source_ids.add(id(source))
                if selection.opening is not None:
                    relevant_sources.append(selection.segment)
                    if is_current:
                        current_frame_source_ids.add(id(selection.segment))
        else:
            for selection in selections:
                selected_source = selection.opening or selection.segment
                displayed_frames = self._to_display_frame_numbers(
                    result,
                    selection.frame_numbers(len(result.frames)),
                )
                if (
                    current_frame is not None
                    and current_frame not in displayed_frames
                ):
                    continue
                if (
                    frame_timing.timing is not None
                    and selected_source is not frame_timing.timing
                ):
                    continue
                relevant_sources.append(selection.segment)
                current_frame_source_ids.add(id(selection.segment))
                if selection.opening is not None:
                    relevant_sources.append(selection.opening)
                    current_frame_source_ids.add(id(selection.opening))
                elif frame_timing.timing is None:
                    relevant_sources.append(selected_source)
                    current_frame_source_ids.add(id(selected_source))
        seen_sources: set[int] = set()
        current_art_sections: set[str] = set()
        for source in relevant_sources:
            if id(source) in seen_sources:
                continue
            seen_sources.add(id(source))
            source_kind = (
                "Rules"
                if source.timing_kind == "particle-state"
                else "Art"
            )
            is_current = id(source) in current_frame_source_ids
            add_source(
                source.source_section,
                source.source_key,
                source_kind,
                highlight=is_current,
            )
            if is_current and source_kind == "Art":
                current_art_sections.add(source.source_section)
            timing_kind = source.timing_kind
            timing_kind_preference = (
                "Rules"
                if timing_kind.startswith("techno-")
                or timing_kind == "particle-state"
                else "Art"
                if timing_kind in {"projectile", "building-channel"}
                else None
            )
            if timing_kind == "infantry-sequence":
                timing_kind_preference = (
                    "Art"
                    if source.timing_source_section in config_sections["Art"]
                    else "Rules"
                )
            add_source(
                source.timing_source_section,
                source.timing_source_key,
                timing_kind_preference,
                highlight=is_current,
            )

        for conflict in result.animation_config_conflicts:
            kind = "Rules" if conflict.config_kind == "rules" else "Art"
            if conflict.section not in config_sections[kind]:
                continue
            included[kind].add(conflict.section)
            if conflict.key:
                highlighted[kind].setdefault(conflict.section, set()).update(
                    _animation_config_source_keys(conflict.key)
                )

        if result.animation_timing is not None:
            for section_name in tuple(included["Art"]):
                add_source(
                    section_name,
                    "Image/Rate/RandomRate/Normalized",
                    "Art",
                    highlight=section_name in current_art_sections,
                )

        if cycle_plan is not None:
            for section_name in cycle_plan.weapon_section.split(","):
                folded_name = section_name.strip().casefold()
                matches = [
                    candidate
                    for candidate in config_sections["Rules"]
                    if candidate.casefold() == folded_name
                ]
                if len(matches) == 1:
                    weapon_name = matches[0]
                    add_source(weapon_name, "ROF", "Rules")
                    for owner_name in tuple(included["Rules"]):
                        for block in config_sections["Rules"][owner_name]:
                            for line in block:
                                if "=" not in line:
                                    continue
                                key, value = line.split("=", 1)
                                reference = (
                                    value.split(";", 1)[0]
                                    .strip()
                                    .strip("\"'")
                                    .casefold()
                                )
                                if reference == folded_name:
                                    highlighted["Rules"].setdefault(
                                        owner_name,
                                        set(),
                                    ).add(key.strip().casefold())

        art_names = tuple(included["Art"])
        for art_name in art_names:
            if any(
                (line.split("=", 1)[0] if "=" in line else line).strip()
                == "Image"
                for occurrence in config_sections["Art"].get(art_name, ())
                for line in occurrence
            ):
                if art_name in current_art_sections:
                    highlighted["Art"].setdefault(art_name, set()).add(
                        "!image"
                    )
        for art_name in art_names:
            for rules_name, occurrences in config_sections["Rules"].items():
                for block in occurrences:
                    has_image_key = False
                    image_targets: set[str] = set()
                    for line in block:
                        stripped = line.strip()
                        if not stripped or stripped.startswith((";", "#", "//")):
                            continue
                        if "=" not in line:
                            continue
                        key, value = line.split("=", 1)
                        if key.strip() != "Image":
                            continue
                        has_image_key = True
                        image_value = value.split(";", 1)[0].strip()
                        image_targets.add(image_value)
                    if art_name in image_targets:
                        included["Rules"].add(rules_name)
                        if art_name in current_art_sections:
                            highlighted["Rules"].setdefault(
                                rules_name,
                                set(),
                            ).add("!image")
                    elif not has_image_key and rules_name == art_name:
                        included["Rules"].add(rules_name)

        if not contents or not any(contents.values()):
            has_config_sources = any(
                source for _kind, source in result.animation_config_sources
            )
            if result.animation_config_from_index and has_config_sources:
                message = self.tr(
                    "This index predates configuration text snapshots. Rebuild the game index to preview the source sections."
                )
            else:
                message = self.tr(
                    "No cached game configuration was used for this preview."
                )
            return (
                "<html><body style='margin:0;"
                f"background-color:{background_color};color:{text_color};'>"
                f"<p>{escape(message)}</p></body></html>"
            )

        lookup_note = self.tr(
            "Highlighted rows were used by the timing and segment lookup."
        )
        source_text_not_saved = self.tr(
            "The source text was not saved in this index."
        )
        no_source_sections_found = self.tr(
            "No source sections for this calculation were found."
        )
        parts = [
            "<html><body style='margin:0;"
            f"background-color:{background_color};color:{text_color};'>",
            "<p style='margin:0 0 10px 0;'>"
            f"{escape(lookup_note)}"
            "</p>",
        ]
        for kind in ("Rules", "Art"):
            source = dict(result.animation_config_sources).get(kind, "")
            sections = config_sections[kind]
            selected_sections = included[kind]
            parts.append(
                "<div style='border-top:1px solid "
                f"{border_color};padding-top:8px;margin-top:8px;'>"
                f"<div style='font-size:14px;font-weight:600;margin-bottom:5px;'>{kind}</div>"
            )
            if source:
                parts.append(
                    "<div style='font-size:11px;margin-bottom:7px;word-break:break-all;'>"
                    f"{escape(source)}</div>"
                )
            if not contents.get(kind):
                parts.append(
                    "<p>"
                    f"{escape(source_text_not_saved)}"
                    "</p>"
                )
            elif not selected_sections:
                parts.append(
                    "<p>"
                    f"{escape(no_source_sections_found)}"
                    "</p>"
                )
            for section_name, occurrences in sections.items():
                if section_name not in selected_sections:
                    continue
                highlighted_keys = highlighted[kind].get(section_name, set())
                for occurrence_index, block in enumerate(occurrences, start=1):
                    heading = f"[{section_name}]"
                    if len(occurrences) > 1:
                        heading = self.tr("{0} (copy {1})").format(
                            heading,
                            occurrence_index,
                        )
                    parts.append(
                        "<div style='font-weight:600;margin:8px 0 3px 0;'>"
                        f"{escape(heading)}</div>"
                        "<pre style='white-space:pre-wrap;overflow-wrap:anywhere;"
                        "font-family:monospace;margin:0 0 9px 0;'>"
                    )
                    for line in block:
                        escaped_line = escape(line)
                        if _animation_config_line_is_highlighted(
                            line,
                            highlighted_keys,
                        ):
                            parts.append(
                                "<span style='background-color:#d7ff00;"
                                "color:#172000;font-weight:700;'>"
                                f"{escaped_line}</span>"
                            )
                        else:
                            parts.append(escaped_line)
                        parts.append("\n")
                    parts.append("</pre>")
            parts.append("</div>")
        parts.append("</body></html>")
        return "".join(parts)

    def current_shp_game_cycle_plan(self) -> ShpGameCyclePlan | None:
        result = self._result
        if (
            result is None
            or not result.is_shp
            or self._animation_playback_mode != ANIMATION_PLAYBACK_RA2_YR
        ):
            self._set_shp_game_cycle_status(None)
            return None
        expected_frames = tuple(self._display_frame_numbers(result))
        cache_key = (
            id(result),
            self._shp_segment_selections,
            self._animation_speed_level,
            expected_frames,
            self._combine_shp_shadow_frames,
        )
        if cache_key == self._shp_game_cycle_plan_cache_key:
            plan = self._shp_game_cycle_plan_cache
            self._set_shp_game_cycle_status(plan)
            return plan

        def display_frame_number(frame_number: int) -> int | None:
            display_numbers = self._to_display_frame_numbers(
                result,
                (frame_number,),
            )
            return display_numbers[0] if display_numbers else None

        plan = resolve_shp_game_cycle_plan(
            result.shp_frame_segments,
            self._shp_segment_selections,
            len(result.frames),
            self._animation_speed_level,
            expected_frames,
            frame_mapper=display_frame_number,
        )
        self._shp_game_cycle_plan_cache_key = cache_key
        self._shp_game_cycle_plan_cache = plan
        current_frame = self._current_preview_shp_frame_number()
        self._shp_game_cycle_cursor = (
            plan.frame_numbers.index(current_frame)
            if plan is not None and current_frame in plan.frame_numbers
            else None
        )
        self._set_shp_game_cycle_status(plan)
        return plan

    def _set_shp_game_cycle_status(
        self,
        plan: ShpGameCyclePlan | None,
    ) -> None:
        dialog = self._shp_segments_dialog
        if dialog is None or not is_qobject_valid(dialog):
            return
        if plan is None or not plan.warning_kind:
            dialog.set_playback_cycle_status("")
            return
        if plan.warning_kind == "partial-facing-overlap":
            skipped = ", ".join(
                str(index + 1) for index in plan.excluded_facing_indices
            )
            message = self.tr(
                "Facings {0} are not shared by every segment in a selected pairing and will be skipped for that pairing."
            ).format(skipped)
        elif plan.warning_kind == "no-facing-overlap":
            message = self.tr(
                "The selected segments have no common facing; playback falls back to SHP frame order."
            )
        elif plan.warning_kind == "no-pairing":
            message = self.tr(
                "No fixed action pairing is selected; playback uses SHP frame order."
            )
        else:
            message = self.tr(
                "The selected segments do not form a complete supported action pairing; playback falls back to SHP frame order."
            )
        dialog.set_playback_cycle_status(message, warning=True)

    @staticmethod
    def _cycle_index_for_frame(
        plan: ShpGameCyclePlan,
        frame_number: int | None,
        cursor: int | None,
    ) -> int | None:
        if (
            cursor is not None
            and 0 <= cursor < len(plan.frame_numbers)
            and plan.frame_numbers[cursor] == frame_number
        ):
            return cursor
        if frame_number not in plan.frame_numbers:
            return None
        return plan.frame_numbers.index(frame_number)

    def _animation_timing_summary_and_details(self) -> tuple[str, str]:
        result = self._result
        if result is None or not result.is_shp or len(result.frames) < 2:
            return "", ""

        lines = self._animation_config_detail_lines(result)
        if self._animation_playback_mode == ANIMATION_PLAYBACK_FIXED:
            interval = self._animation_fixed_interval_ms
            effective_rate = Fraction(1000, interval)
            summary = self.tr("Effective: {0} FPS").format(
                self._format_timing_value(effective_rate)
            )
            lines.extend((
                self.tr(
                    "Fixed preview: {0} ms per frame. RA2/YR Rate and Normalized rules are not applied."
                ).format(interval),
                self.tr(
                    "Fixed rate: 1000 ms / {0} ms per frame = {1} FPS."
                ).format(
                    interval,
                    self._format_timing_value(effective_rate),
                ),
            ))
            return summary, "\n".join(lines)

        if result.animation_config_conflicts:
            lines.append(
                self.tr(
                    "The selected game speed is kept; the conflicting animation override is ignored."
                )
            )

        base_rate = self.animation_playback_frame_rate()
        if base_rate is None:
            return "", ""
        playback_speed_level = self._animation_speed_level
        playback_rate = base_rate
        lines.append(
            self.tr(
                "Base playback speed: {0} FPS. This is used when no usable frame interval is available."
            ).format(base_rate)
        )
        lines.append(
            self.tr("Game-tick frame intervals use playback setting: {0}.").format(
                self.animation_playback_description()
            )
        )
        lines.append(
            self.tr(
                "Recognized action pairings play in shared-facing order. When the pairing is incomplete or has no common facing, selected frames use SHP container order instead. Vehicle FiringFrames without a frame interval use one game tick per action frame."
            )
        )
        cycle_plan = self.current_shp_game_cycle_plan()
        current_frame_number = self._current_preview_shp_frame_number()
        if cycle_plan is not None and cycle_plan.fallback_to_container_order:
            lines.append(
                self.tr(
                    "Playback uses the selected frames in SHP container order at the selected game-speed rate."
                )
            )
            if cycle_plan.warning_kind == "no-facing-overlap":
                lines.append(
                    self.tr(
                        "The selected segments have no facing in common, so no action cycle can be formed."
                    )
                )
            elif cycle_plan.warning_kind == "no-pairing":
                lines.append(
                    self.tr(
                        "No fixed action pairing is selected, so the SHP container order is used."
                    )
                )
            else:
                lines.append(
                    self.tr(
                        "The selected segments do not form a complete supported action pairing."
                    )
                )
        if (
            cycle_plan is not None
            and not cycle_plan.fallback_to_container_order
            and current_frame_number in cycle_plan.frame_numbers
        ):
            cycle_index = self._cycle_index_for_frame(
                cycle_plan,
                current_frame_number,
                self._shp_game_cycle_cursor,
            )
            if cycle_index is None:
                return "", "\n".join(lines)
            frame_delay_ticks = cycle_plan.frame_duration_ticks[cycle_index]
            cycle_duration_ticks = sum(
                cycle_plan.frame_duration_ticks,
                Fraction(0, 1),
            )
            effective_rate = (
                Fraction(
                    base_rate * len(cycle_plan.frame_numbers),
                    1,
                )
                / cycle_duration_ticks
                if cycle_duration_ticks > 0
                else Fraction(base_rate, 1) / frame_delay_ticks
            )
            current_frame_rate = Fraction(base_rate, 1) / frame_delay_ticks
            summary = self.tr("Effective: {0} FPS").format(
                self._format_timing_value(effective_rate)
            )
            action_names = ", ".join(cycle_plan.action_names)
            lines.extend(
                (
                    self.tr(
                        "Action segments {0} play with resting segments {1} in ascending shared-facing order."
                    ).format(
                        action_names,
                        cycle_plan.resting_name,
                    ),
                    self.tr(
                        "Cycle average: {0} frames / {1} game ticks at {2} FPS = {3} FPS."
                    ).format(
                        len(cycle_plan.frame_numbers),
                        self._format_timing_value(cycle_duration_ticks),
                        base_rate,
                        self._format_timing_value(effective_rate),
                    ),
                    self.tr(
                        "Current frame dwell: {0} game ticks = {1} FPS for this frame."
                    ).format(
                        self._format_timing_value(frame_delay_ticks),
                        self._format_timing_value(current_frame_rate),
                    ),
                    self.tr(
                        "This estimates the selected action cycle. It does not simulate unit AI, target choice, or random state transitions."
                    ),
                )
            )
            if cycle_plan.cadence_ticks:
                lines.append(
                    self.tr(
                        "Weapon cadence source: {0}; resting frames fill the remaining time in each configured cycle."
                    ).format(cycle_plan.weapon_section)
                )
            if cycle_plan.warning_kind == "partial-facing-overlap":
                skipped = ", ".join(
                    str(index + 1)
                    for index in cycle_plan.excluded_facing_indices
                )
                lines.append(
                    self.tr(
                        "Facings {0} are not shared by all selected segments and are skipped."
                    ).format(skipped)
                )
            if cycle_plan.action_uses_tick_fallback:
                lines.append(
                    self.tr(
                        "FiringFrames has no configured frame interval; action frames use one game tick each before the remaining ROF time is assigned to the resting state."
                    )
                )
            return summary, "\n".join(lines)
        frame_timing = self._shp_frame_timing_for_current_playback_frame(
            self._current_preview_shp_frame_number()
        )
        if frame_timing.ambiguous:
            lines.append(
                self.tr(
                    "Overlapping SHP timing rules disagree; the selected game speed is used for this frame."
                )
            )
            return self.tr("Effective: {0} FPS").format(base_rate), "\n".join(lines)
        timing_source = frame_timing.timing
        if timing_source is not None:
            lines.append(
                self.tr("Frame timing segment: {0}").format(
                    timing_source.name
                )
            )
            source_section = timing_source.timing_source_section
            source_key = timing_source.timing_source_key
            if source_section or source_key:
                lines.append(
                    self.tr("Timing source: {0}.{1}").format(
                        source_section,
                        source_key,
                    )
                )
            elif timing_source.source_section or timing_source.source_key:
                lines.append(
                    self.tr("Segment definition: {0}.{1}").format(
                        timing_source.source_section,
                        timing_source.source_key,
                    )
                )
            frame_delay = frame_timing.frame_delay_ticks
            if frame_delay is None:
                if timing_source.timing_kind == "particle-runtime":
                    lines.append(
                        self.tr(
                            "Normalized Fire-particle timing is calculated per instance from its travel path; the selected game speed is used because that runtime path is unavailable."
                        )
                    )
                elif timing_source.timing_kind == "particle-state":
                    lines.append(
                        self.tr(
                            "The controlling ParticleSystem behavior or StateAIAdvance could not be resolved; the selected game speed is used for this frame."
                        )
                    )
                elif timing_source.timing_kind == "techno-firing":
                    lines.append(
                        self.tr(
                            "FiringFrames defines the sprite range, not its frame interval. When one weapon ROF and one static Ready, Guard, or Stand frame are selected at this facing, the static frame completes the cycle; otherwise each firing frame uses a one-game-tick fallback."
                        )
                    )
                elif timing_source.timing_kind == "techno-air-state":
                    lines.append(
                        self.tr(
                            "This unit changes animation rate between ground and air; the SHP data does not identify its current state, so the selected game speed is used."
                        )
                    )
                else:
                    lines.append(
                        self.tr(
                            "The timing value is duplicated, invalid, or has undocumented zero-interval behavior; the selected game speed is used for this frame."
                        )
                    )
                return self.tr("Effective: {0} FPS").format(base_rate), "\n".join(lines)
            if frame_delay == 0:
                lines.append(
                    self.tr(
                        "This segment's 0-game-tick interval does not define a hold duration. Without a complete action pairing, the selected game speed advances the SHP container order."
                    )
                )
                return self.tr("Effective: {0} FPS").format(base_rate), "\n".join(lines)
            frame_delay_ticks = (
                normalized_rate_ticks(
                    frame_delay,
                    playback_speed_level,
                )
                if frame_timing.frame_delay_normalized
                else Fraction(frame_delay)
            )
            effective_rate = effective_frame_delay_playback_rate(
                playback_rate,
                frame_delay,
                frame_timing.frame_delay_normalized,
                playback_speed_level,
            )
            summary = self.tr("Effective: {0} FPS").format(
                self._format_timing_value(effective_rate)
            )
            lines.append(
                self.tr(
                    "Frame interval: {0} game ticks per frame."
                ).format(self._format_timing_value(frame_delay))
            )
            if frame_timing.frame_delay_normalized:
                lines.append(
                    self.tr(
                        "Normalized at Level {0} adjusts {1} game ticks to {2} game ticks per frame."
                    ).format(
                        playback_speed_level,
                        self._format_timing_value(frame_delay),
                        self._format_timing_value(frame_delay_ticks),
                    )
                )
            lines.append(
                self.tr(
                    "Frame timing calculation: {0} FPS / {1} game ticks per frame = {2} FPS."
                ).format(
                    playback_rate,
                    self._format_timing_value(frame_delay_ticks),
                    self._format_timing_value(effective_rate),
                )
            )
            return summary, "\n".join(lines)

        if result.animation_timing_context:
            if result.animation_timing_context == "particle":
                lines.append(
                    self.tr(
                        "Particle frame timing could not be resolved from the available Rules and Art values; this preview uses the selected game speed as a fallback."
                    )
                )
            else:
                lines.append(
                    self.tr(
                        "This SHP has mixed game playback references. Its active timing cannot be determined from the asset alone; this preview uses the selected game speed as a fallback."
                    )
                )
            return self.tr("~{0} FPS").format(base_rate), "\n".join(lines)

        summary = ""
        timing_rules = result.animation_timing
        rate = (
            timing_rules.representative_rate
            if timing_rules is not None
            else Fraction(900, 1)
        )
        if rate is None:
            if (
                timing_rules is not None
                and timing_rules.random_rate
                and timing_rules.random_rate_range is None
            ):
                lines.append(
                    self.tr(
                        "RandomRate is active but its range cannot be parsed; the base game speed is used."
                    )
                )
            else:
                lines.append(
                    self.tr(
                        "Animation timing values are invalid; the selected game speed is used."
                    )
                )
            return self.tr("~{0} FPS").format(base_rate), "\n".join(lines)
        if rate < 0:
            if rate == -1:
                lines.append(
                    self.tr(
                        "Rate=-1 is a special value without a documented frame interval; the preview uses the selected game speed as a fallback."
                    )
                )
            else:
                lines.append(
                    self.tr(
                        "Rate={0} is negative and has no supported frame interval; the selected game speed is used as a fallback."
                    ).format(self._format_timing_value(rate))
                )
            return self.tr("~{0} FPS").format(base_rate), "\n".join(lines)
        initial_frame_delay_ticks = animation_rate_delay_ticks(rate)
        if initial_frame_delay_ticks <= 0:
            if rate == 0:
                lines.append(self.tr("Rate=0: this animation is paused."))
            else:
                lines.append(
                    self.tr("Rate={0} produces no frame advancement.").format(
                        self._format_timing_value(rate)
                    )
                )
            summary = self.tr("Paused")
        else:
            frame_delay_ticks = (
                normalized_rate_ticks(
                    initial_frame_delay_ticks,
                    playback_speed_level,
                )
                if timing_rules is not None and timing_rules.normalized
                else initial_frame_delay_ticks
            )
            effective_rate = effective_animation_frame_rate(
                playback_rate if timing_rules is not None else base_rate,
                timing_rules,
                playback_speed_level,
            )
            if effective_rate is not None:
                formatted_rate = self._format_timing_value(effective_rate)
                summary = (
                    self.tr("~{0} FPS").format(formatted_rate)
                    if timing_rules is not None and timing_rules.random_rate
                    else self.tr("Effective: {0} FPS").format(formatted_rate)
                )
                tick_unit = (
                    self.tr("game tick")
                    if frame_delay_ticks == 1
                    else self.tr("game ticks")
                )
                lines.append(
                    self.tr(
                        "Frame timing calculation: {0} FPS / {1} {2} per frame = {3} FPS."
                    ).format(
                        playback_rate if timing_rules is not None else base_rate,
                        self._format_timing_value(frame_delay_ticks),
                        tick_unit,
                        self._format_timing_value(effective_rate),
                    )
                )
            if timing_rules is not None and timing_rules.random_rate:
                random_rate_range = timing_rules.random_rate_range
                if random_rate_range is None:
                    rule_description = self.tr(
                        "RandomRate is active but its range cannot be parsed; the base game speed is used."
                    )
                else:
                    rule_description = self.tr(
                        "RandomRate chooses a Rate value for each animation instance from {0} to {1}; this preview estimates with midpoint {2}."
                    ).format(
                        random_rate_range[0],
                        random_rate_range[1],
                        self._format_timing_value(rate),
                    )
            elif timing_rules is None:
                rule_description = self.tr(
                    "No Rate rule: one game tick per animation frame."
                )
            elif timing_rules.rate is None:
                rule_description = self.tr(
                    "No Rate rule: default Rate=900 gives 1 game tick before Normalized."
                )
            else:
                rule_description = self.tr(
                    "Rate={0}: 900 / Rate = {1} game ticks per animation frame before Normalized."
                ).format(
                    self._format_timing_value(rate),
                    self._format_timing_value(initial_frame_delay_ticks),
                )
            lines.append(rule_description)
            if timing_rules is not None and timing_rules.normalized:
                lines.append(
                    self.tr(
                        "Normalized at Level {0} adjusts {1} game ticks to {2} game ticks per animation frame."
                    ).format(
                        playback_speed_level,
                        self._format_timing_value(initial_frame_delay_ticks),
                        self._format_timing_value(frame_delay_ticks),
                    )
                )
        return summary, "\n".join(lines)

    def _shp_frame_timing_for_frame(
        self,
        frame_number: int | None,
    ) -> ShpFrameTimingResolution:
        result = self._result
        if (
            result is None
            or not result.is_shp
            or frame_number is None
        ):
            return ShpFrameTimingResolution()
        total_frame_count = len(result.frames)
        candidates: list[tuple[int, ShpFrameSegment | ShpFrameSegmentOpening]] = []
        selections = shp_frame_segment_timing_selections(
            result.shp_frame_segments,
            self._shp_segment_selections,
        )
        for selection in selections:
            timing_source: ShpFrameSegment | ShpFrameSegmentOpening = (
                selection.opening or selection.segment
            )
            if (
                timing_source.frame_delay_ticks is None
                and timing_source.total_duration_ticks is None
                and not timing_source.timing_kind
            ):
                continue
            display_frames = self._to_display_frame_numbers(
                result,
                selection.frame_numbers(total_frame_count),
            )
            if frame_number not in display_frames:
                continue
            candidates.append(
                (len(set(display_frames)), timing_source)
            )
        return resolve_shp_frame_timing(candidates)

    def _shp_frame_timing_for_current_playback_frame(
        self,
        frame_number: int | None,
    ) -> ShpFrameTimingResolution:
        result = self._result
        if result is None:
            return ShpFrameTimingResolution()
        sequence = self._animation_frame_sequence()
        cursor = self._sync_animation_sequence_cursor()
        if (
            frame_number is not None
            and cursor is not None
            and 0 <= cursor < len(sequence)
            and sequence[cursor] == frame_number
            and cursor < len(self._animation_frame_sequence_timing_sources)
        ):
            timing_source = self._animation_frame_sequence_timing_sources[cursor]
            if timing_source is not None:
                source_frame_count = len(
                    timing_source.frame_numbers(len(result.frames))
                )
                return resolve_shp_frame_timing(
                    ((source_frame_count, timing_source),)
                )
        return self._shp_frame_timing_for_frame(frame_number)

    def _update_animation_timing_controls(self) -> None:
        rate_label = getattr(self, "_animation_effective_rate_label", None)
        help_button = getattr(self, "_animation_timing_help_button", None)
        if rate_label is not None and help_button is not None:
            summary, details = self._animation_timing_summary_and_details()
            rate_label.setText(summary)
            rate_label.setToolTip(summary)
            rate_label.setVisible(bool(summary))
            help_button.setVisible(bool(details))
        details_refresh = self._animation_timing_details_refresh_callback
        if details_refresh is not None:
            details_refresh()
        self._refresh_animation_config_preview()
        self._sync_shp_segments_dialog_current_frame()

    def _sync_shp_segments_dialog_current_frame(self) -> None:
        dialog = self._shp_segments_dialog
        if (
            dialog is None
            or not is_qobject_valid(dialog)
            or not dialog.isVisible()
        ):
            return
        dialog.set_current_frame_number(
            self._current_preview_shp_frame_number()
        )

    def _refresh_animation_config_preview(self) -> None:
        refresh = self._animation_config_preview_refresh_callback
        if refresh is not None:
            refresh()

    def set_preview_object_name(self, object_name: str) -> None:
        object_name = str(object_name).strip()
        if object_name == self._preview_object_name:
            return
        self._preview_object_name = object_name
        timing_dialog = getattr(self, "_animation_timing_help_dialog", None)
        if timing_dialog is not None and is_qobject_valid(timing_dialog):
            self._update_animation_timing_controls()
        segment_dialog = self._shp_segments_dialog
        if segment_dialog is not None and is_qobject_valid(segment_dialog):
            segment_dialog.set_object_name(object_name)

    def _object_scoped_dialog_title(self, title: str) -> str:
        if not self._preview_object_name:
            return title
        return self.tr("{0} | {1}").format(title, self._preview_object_name)

    def _show_animation_timing_details(self) -> None:
        existing_dialog = getattr(self, "_animation_timing_help_dialog", None)
        if existing_dialog is not None and is_qobject_valid(existing_dialog):
            if existing_dialog.isVisible():
                existing_dialog.close()
                return
        _summary, details = self._animation_timing_summary_and_details()
        if not details:
            return
        result = self._result
        if result is None:
            return
        dialog = QDialog(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self._animation_timing_help_dialog = dialog
        self._animation_config_preview_dialog = dialog

        def clear_dialog_state(_object=None) -> None:
            if self._animation_timing_help_dialog is dialog:
                self._animation_timing_help_dialog = None
            if self._animation_config_preview_dialog is dialog:
                self._animation_config_preview_dialog = None
                self._animation_config_preview_refresh_callback = None
            if self._animation_timing_help_dialog is None:
                self._animation_timing_details_refresh_callback = None

        dialog.destroyed.connect(clear_dialog_state)
        bind_question_mark_popup(
            self._animation_timing_help_button,
            dialog,
        )
        dialog.setWindowTitle(
            self._object_scoped_dialog_title(self.tr("Animation timing details"))
        )
        dialog.setMinimumWidth(600)
        dialog.setMaximumWidth(760)
        config_lines = self._animation_config_detail_lines(result)
        detail_lines = details.splitlines()
        source_lines = detail_lines[: len(config_lines)]
        calculation_lines = detail_lines[len(config_lines) :]
        sources = dict(result.animation_config_sources)
        has_missing_sources = not result.animation_config_from_index
        has_missing_sources = has_missing_sources or any(
            not sources.get(config_kind)
            for config_kind in ("Rules", "Art")
        )
        has_conflicts = bool(result.animation_config_conflicts)
        is_dark_theme = (
            dialog.palette()
            .color(QPalette.ColorRole.Base)
            .lightness()
            < 128
        )
        success_color = "#8bd5a1" if is_dark_theme else "#18794e"
        warning_color = "#ffd27f" if is_dark_theme else "#9c5c00"
        error_color = "#ff8a80" if is_dark_theme else "#b3261e"
        if has_conflicts:
            source_status = self.tr("Conflicting")
            source_color = error_color
        elif has_missing_sources:
            source_status = self.tr("Incomplete")
            source_color = warning_color
        else:
            source_status = self.tr("Available")
            source_color = success_color

        is_paused = _summary == self.tr("Paused")
        current_frame = self._current_preview_shp_frame_number()
        cycle_plan = self.current_shp_game_cycle_plan()
        has_resolved_cycle = (
            cycle_plan is not None
            and current_frame in cycle_plan.frame_numbers
        )
        frame_timing = self._shp_frame_timing_for_frame(current_frame)
        has_frame_fallback = (
            self._animation_playback_mode == ANIMATION_PLAYBACK_RA2_YR
            and (
                bool(cycle_plan and cycle_plan.fallback_to_container_order)
                or bool(cycle_plan and cycle_plan.warning_kind)
                or (
                    not has_resolved_cycle
                    and (
                        frame_timing.ambiguous
                        or (
                            frame_timing.timing is not None
                            and frame_timing.frame_delay_ticks is None
                        )
                        or bool(result and result.animation_timing_context)
                    )
                )
            )
        )
        is_estimate = _summary.lstrip().startswith("~") or has_frame_fallback
        result_status = (
            self.tr("Paused")
            if is_paused
            else self.tr("Estimated")
            if is_estimate
            else self.tr("Resolved")
        )
        result_color = warning_color if is_estimate or is_paused else success_color
        background_color = dialog.palette().color(
            QPalette.ColorRole.Base
        ).name()
        base_color = dialog.palette().color(QPalette.ColorRole.Text).name()
        border_color = dialog.palette().color(
            QPalette.ColorRole.Mid
        ).name()

        def format_lines(lines: list[str]) -> str:
            return "".join(
                '<p style="margin:0 0 5px 0; line-height:1.4;">'
                f"{escape(line)}"
                "</p>"
                for line in lines
            )

        browser = QTextBrowser(dialog)
        browser.setFrameShape(QFrame.Shape.NoFrame)
        browser.setOpenExternalLinks(False)
        browser.setMinimumHeight(340)
        browser.setMaximumHeight(560)
        browser.setStyleSheet(
            "QTextBrowser { "
            f"background-color: {background_color}; "
            "border: none; }"
        )
        configuration_sources_heading = self.tr("Configuration sources")
        playback_calculation_heading = self.tr("Playback and calculation")
        details_html = (
            "<html><body style='margin:0; "
            f"background-color:{background_color}; color:{base_color};'>"
            "<div style='font-size:18px; font-weight:600; margin:0 0 12px 0; "
            f"color:{result_color};'>{escape(_summary)} "
            "<span style='font-size:11px; font-weight:500;'>"
            f"({escape(result_status)})</span></div>"
            "<div style='border-top:1px solid "
            f"{border_color}; padding-top:9px; margin-bottom:10px;'>"
            "<div style='font-size:13px; font-weight:600; margin-bottom:6px;'>"
            f"{escape(configuration_sources_heading)} "
            f"<span style='color:{source_color}; font-weight:600;'>"
            f"{escape(source_status)}</span></div>"
            f"<div style='color:{base_color};'>{format_lines(source_lines)}</div>"
            "</div>"
            "<div style='border-top:1px solid "
            f"{border_color}; padding-top:9px;'>"
            "<div style='font-size:13px; font-weight:600; margin-bottom:6px;'>"
            f"{escape(playback_calculation_heading)}</div>"
            f"<div style='color:{base_color};'>{format_lines(calculation_lines)}</div>"
            "</div>"
            "</body></html>"
        )
        browser.setHtml(details_html)
        configuration_button = QPushButton(
            self.tr("Configuration contents"),
            dialog,
        )
        showing_config = False
        last_preview_state: tuple[object, ...] | None = None

        def refresh_configuration_preview() -> None:
            nonlocal last_preview_state
            if (
                not showing_config
                or self._animation_config_preview_dialog is not dialog
                or not is_qobject_valid(dialog)
                or not is_qobject_valid(browser)
            ):
                return
            if self._result is not result:
                return
            current_result = result
            current_frame = self._current_preview_shp_frame_number()
            cycle_plan = self.current_shp_game_cycle_plan()
            frame_timing = self._shp_frame_timing_for_frame(current_frame)
            active_selections = []
            for selection in shp_frame_segment_timing_selections(
                current_result.shp_frame_segments,
                self._shp_segment_selections,
            ):
                displayed_frames = self._to_display_frame_numbers(
                    current_result,
                    selection.frame_numbers(len(current_result.frames)),
                )
                if current_frame is None or current_frame in displayed_frames:
                    active_selections.append(
                        (
                            id(selection.segment),
                            id(selection.opening),
                            selection.facing_indices,
                            selection.playback_preset_ids,
                        )
                    )
            preview_state = (
                id(current_result),
                tuple(active_selections),
                id(frame_timing.timing),
                frame_timing.ambiguous,
                cycle_plan,
                self._animation_game_config_version,
                self._combine_shp_shadow_frames,
            )
            if preview_state == last_preview_state:
                return
            scroll_position = browser.verticalScrollBar().value()
            browser.setHtml(
                self._animation_config_preview_html(
                    current_result,
                    background_color=background_color,
                    text_color=base_color,
                    border_color=border_color,
                    cycle_plan=cycle_plan,
                )
            )
            browser.verticalScrollBar().setValue(scroll_position)
            last_preview_state = preview_state

        self._animation_config_preview_refresh_callback = (
            refresh_configuration_preview
        )

        def refresh_timing_details_dialog() -> None:
            current_result = self._result
            dialog.setWindowTitle(
                self._object_scoped_dialog_title(
                    self.tr("Animation timing details")
                )
            )
            if current_result is None or current_result is result:
                return
            dialog.close()
            QTimer.singleShot(0, self._show_animation_timing_details)

        self._animation_timing_details_refresh_callback = (
            refresh_timing_details_dialog
        )

        def toggle_configuration_preview(_checked: bool = False) -> None:
            nonlocal showing_config, last_preview_state
            if showing_config:
                showing_config = False
                last_preview_state = None
                browser.setHtml(details_html)
                configuration_button.setText(
                    self.tr("Configuration contents")
                )
            else:
                showing_config = True
                last_preview_state = None
                refresh_configuration_preview()
                configuration_button.setText(
                    self.tr("Back to timing details")
                )
            browser.verticalScrollBar().setValue(0)

        configuration_button.clicked.connect(toggle_configuration_preview)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Close,
            dialog,
        )
        close_button = buttons.button(QDialogButtonBox.StandardButton.Close)
        if close_button is not None:
            close_button.setText(self.tr("Close"))
        buttons.rejected.connect(dialog.reject)
        layout = QVBoxLayout(dialog)
        layout.addWidget(browser)
        button_row = QHBoxLayout()
        button_row.addWidget(configuration_button)
        button_row.addStretch(1)
        button_row.addWidget(buttons)
        layout.addLayout(button_row)
        dialog.adjustSize()
        dialog.show()
        dialog.raise_()

    def _prompt_custom_fixed_frame_duration(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(self.tr("Custom fixed frame duration"))
        dialog.setMinimumWidth(340)
        label = QLabel(
            self.tr(
                "Set how long each animation frame is displayed during fixed playback."
            ),
            dialog,
        )
        label.setWordWrap(True)
        duration_input = QSpinBox(dialog)
        duration_input.setRange(1, MAX_ANIMATION_FIXED_INTERVAL_MS)
        duration_input.setSuffix(" ms")
        duration_input.setValue(self._animation_fixed_interval_ms)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel,
            dialog,
        )
        ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_button is not None:
            ok_button.setText(self.tr("OK"))
        cancel_button = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if cancel_button is not None:
            cancel_button.setText(self.tr("Cancel"))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label)
        layout.addWidget(duration_input)
        button_row = QHBoxLayout()
        reset_button = QPushButton(
            self.tr("Reset", "Reset the fixed frame duration value"),
            dialog,
        )
        reset_button.setEnabled(
            duration_input.value() != DEFAULT_ANIMATION_FIXED_INTERVAL_MS
        )
        duration_input.valueChanged.connect(
            lambda value: reset_button.setEnabled(
                value != DEFAULT_ANIMATION_FIXED_INTERVAL_MS
            )
        )
        reset_button.clicked.connect(
            lambda _checked=False: duration_input.setValue(
                DEFAULT_ANIMATION_FIXED_INTERVAL_MS
            )
        )
        button_row.addWidget(reset_button)
        button_row.addStretch(1)
        button_row.addWidget(buttons)
        layout.addLayout(button_row)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            duration_ms = duration_input.value()
            self.set_animation_fixed_interval_ms(duration_ms)
            self.animation_fixed_interval_preference_changed.emit(duration_ms)
            self._select_animation_playback(
                ANIMATION_PLAYBACK_FIXED,
                self._animation_game_mode,
                self._animation_speed_level,
                self._animation_custom_speed_fps,
            )
        else:
            self._sync_animation_playback_controls()

    def _prompt_custom_animation_speed_rate(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(self.tr("Custom unlimited speed"))
        dialog.setMinimumWidth(340)
        label = QLabel(
            self.tr(
                "The game sets no fixed cap for single-player level 6. Enter a target rate for preview; the preview timer has a 1 ms minimum interval, so rates above 1000 FPS cannot be displayed faithfully. Animated export uses separate, format-limited timing settings."
            ),
            dialog,
        )
        label.setWordWrap(True)
        rate_input = QSpinBox(dialog)
        rate_input.setRange(1, MAX_CUSTOM_ANIMATION_FPS)
        rate_input.setSuffix(" FPS")
        rate_input.setValue(self._animation_custom_speed_fps)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel,
            dialog,
        )
        ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_button is not None:
            ok_button.setText(self.tr("OK"))
        cancel_button = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if cancel_button is not None:
            cancel_button.setText(self.tr("Cancel"))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label)
        layout.addWidget(rate_input)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._select_animation_playback(
                ANIMATION_PLAYBACK_RA2_YR,
                "single-player",
                6,
                rate_input.value(),
            )
        else:
            self._sync_animation_playback_controls()

    def _show_animation_speed_reference(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(self.tr("RA2/YR speed level reference"))
        headers = (
            self.tr("Level"),
            self.tr("Single-player"),
            self.tr("Multiplayer"),
        )
        table = QTableWidget(7, len(headers), dialog)
        set_table_header_fill_enabled(table, False)
        table.setHorizontalHeaderLabels(headers)
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        table.setWordWrap(False)
        table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        table.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        vertical_header = table.verticalHeader()
        vertical_header.setDefaultSectionSize(TABLE_ROW_HEIGHT)
        vertical_header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        for level in range(7):
            single_player_rate = RA2_YR_GAME_SPEED_FPS["single-player"][level]
            multiplayer_rate = RA2_YR_GAME_SPEED_FPS["multiplayer"][level]
            if single_player_rate is None:
                single_player_rate = self._animation_custom_speed_fps
                single_player = self.tr(
                    "Custom: {0} FPS / {1} ms per tick"
                ).format(
                    single_player_rate,
                    f"{1000 / single_player_rate:.2f}",
                )
            else:
                single_player = self.tr("{0} FPS / {1} ms per tick").format(
                    single_player_rate,
                    f"{1000 / single_player_rate:.2f}",
                )
            multiplayer = self.tr("{0} FPS / {1} ms per tick").format(
                multiplayer_rate,
                f"{1000 / multiplayer_rate:.2f}",
            )
            for column, value in enumerate(
                (str(level), single_player, multiplayer)
            ):
                item = QTableWidgetItem(value)
                item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                table.setItem(level, column, item)
            table.setRowHeight(level, TABLE_ROW_HEIGHT)
        horizontal_header = table.horizontalHeader()
        horizontal_header.setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        table.resizeColumnsToContents()
        horizontal_header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        horizontal_header.setStretchLastSection(True)
        header_height = horizontal_header.sizeHint().height()
        horizontal_header.setFixedHeight(header_height)
        table_width = horizontal_header.length() + 2 * table.frameWidth()
        table_height = (
            header_height
            + sum(table.rowHeight(row) for row in range(table.rowCount()))
            + 2 * table.frameWidth()
        )
        table.setMinimumSize(table_width, table_height)
        note = QLabel(
            self.tr(
                "The game sets no fixed cap for single-player level 6; this application uses the custom FPS value you enter for playback and export."
            )
        )
        note.setWordWrap(True)
        note.setMinimumWidth(table_width)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Close,
            dialog,
        )
        close_button = buttons.button(QDialogButtonBox.StandardButton.Close)
        if close_button is not None:
            close_button.setText(self.tr("Close"))
        buttons.rejected.connect(dialog.reject)
        layout = QVBoxLayout(dialog)
        layout.addWidget(table)
        layout.addWidget(note)
        layout.addWidget(buttons)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        dialog.exec()

    def _next_animation_interval_ms(self) -> int | None:
        frames_per_second = self.animation_playback_frame_rate()
        if frames_per_second is None:
            interval_ms = float(self._animation_fixed_interval_ms)
        else:
            cycle_plan = self.current_shp_game_cycle_plan()
            current_frame_number = self._current_preview_shp_frame_number()
            if (
                cycle_plan is not None
                and not cycle_plan.fallback_to_container_order
            ):
                cycle_index = self._cycle_index_for_frame(
                    cycle_plan,
                    current_frame_number,
                    self._shp_game_cycle_cursor,
                )
                if cycle_index is None:
                    cycle_index = 0
                    self._shp_game_cycle_cursor = 0
                interval_ms = float(
                    Fraction(1000, frames_per_second)
                    * cycle_plan.frame_duration_ticks[cycle_index]
                )
                interval = math.floor(interval_ms)
                self._animation_interval_phase += interval_ms - interval
                if self._animation_interval_phase >= 1.0:
                    interval += 1
                    self._animation_interval_phase -= 1.0
                return max(1, interval)
            interval_level = self._animation_speed_level
            playback_rate = frames_per_second
            result = self._result
            frame_timing = self._shp_frame_timing_for_current_playback_frame(
                self._current_preview_shp_frame_number()
            )
            if frame_timing.ambiguous:
                effective_rate = Fraction(frames_per_second, 1)
            elif frame_timing.timing is not None:
                frame_delay = frame_timing.frame_delay_ticks
                if frame_delay is None:
                    effective_rate = Fraction(frames_per_second, 1)
                elif frame_delay == 0:
                    effective_rate = Fraction(frames_per_second, 1)
                else:
                    effective_rate = effective_frame_delay_playback_rate(
                        playback_rate,
                        frame_delay,
                        frame_timing.frame_delay_normalized,
                        interval_level,
                    )
            else:
                timing_rules = result.animation_timing if result is not None else None
                interval_timing_applies = (
                    timing_rules is not None
                    and timing_rules.representative_rate is not None
                    and timing_rules.representative_rate >= 0
                )
                effective_rate = effective_animation_frame_rate(
                    playback_rate
                    if interval_timing_applies
                    else frames_per_second,
                    timing_rules,
                    interval_level,
                )
            if effective_rate is None:
                return None
            interval_exact = Fraction(1000, 1) / effective_rate
            if interval_exact <= 1:
                self._animation_interval_phase = 0.0
                return 1
            if interval_exact >= 2_147_483_647:
                self._animation_interval_phase = 0.0
                return 2_147_483_647
            interval_ms = float(interval_exact)
        interval = math.floor(interval_ms)
        self._animation_interval_phase += interval_ms - interval
        if self._animation_interval_phase >= 1.0:
            interval += 1
            self._animation_interval_phase -= 1.0
        return max(1, interval)

    def _start_animation_timer(self) -> None:
        self._animation_interval_phase = 0.0
        cycle_plan = self.current_shp_game_cycle_plan()
        sequence = self._animation_frame_sequence()
        cursor = self._sync_animation_sequence_cursor()
        if sequence and cursor is None:
            self._animation_sequence_cursor = 0
            self._set_current_animation_frame(sequence[0])
            cursor = 0
        if cycle_plan is not None and cursor is not None:
            frame_number = sequence[cursor]
            try:
                self._shp_game_cycle_cursor = (
                    cycle_plan.frame_numbers.index(frame_number)
                )
            except ValueError:
                self._shp_game_cycle_cursor = None
        self._schedule_next_animation_interval()
        self._play_button.setText(
            self.tr("Pause")
            if self._animation_timer.isActive()
            else self.tr("Play")
        )

    def _schedule_next_animation_interval(self) -> None:
        interval = self._next_animation_interval_ms()
        if interval is None:
            self._animation_timer.stop()
            self._play_button.setText(self.tr("Play"))
            return
        self._animation_timer.start(interval)

    def set_combine_shp_shadow_frames(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._combine_shp_shadow_frames:
            return
        result = self._result
        if (
            result is None
            or not result.is_shp
            or len(result.frames) < 2
            or len(result.frames) % 2
        ):
            return
        current_frame_number = self.current_shp_frame_number()
        self.shp_shadow_merge_changing.emit(enabled)
        self._combine_shp_shadow_frames = enabled
        self._refresh_shadow_merge_option(result)
        self._refresh_empty_frame_filter_option()
        blocker = QSignalBlocker(self._shadow_combine_checkbox)
        self._shadow_combine_checkbox.setChecked(enabled)
        del blocker
        frame_count = self._display_frame_count(result)
        segment_dialog = self._shp_segments_dialog
        if (
            not self._shp_frame_export_mode
            and segment_dialog is not None
            and is_qobject_valid(segment_dialog)
        ):
            segment_dialog.set_combine_shadow_frames(enabled)
            self._sync_segments_dialog_empty_frame_filter(result)
        frame_numbers = self._display_frame_numbers(result)
        if current_frame_number is not None:
            if enabled and current_frame_number > len(result.frames) // 2:
                current_frame_number -= len(result.frames) // 2
            try:
                self._frame_index = frame_numbers.index(current_frame_number)
            except ValueError:
                self._frame_index = min(
                    max(self._frame_index, 0),
                    max(frame_count - 1, 0),
                )
        else:
            self._frame_index = min(
                max(self._frame_index, 0),
                max(frame_count - 1, 0),
            )
        self._populate_frame_choices(result, reflow_controls=False)
        if frame_count < 2:
            self._animation_timer.stop()
            self._resume_animation_on_activate = False
        elif self._animation_timer.isActive():
            self._start_animation_timer()
        self._play_button.setText(
            self.tr("Pause") if self._animation_timer.isActive() else self.tr("Play")
        )
        self._refresh_image()
        self._refresh_animation_config_preview()
        self._sync_shp_segments_dialog_current_frame()
        self.shp_export_state_changed.emit()

    def set_export_shadow_merge_available(
        self,
        available: bool,
        *,
        show_unavailable_tooltip: bool = False,
    ) -> None:
        """Apply export-range availability to this preview instance's merge option."""
        result = self._result
        pairable = bool(
            result is not None
            and result.is_shp
            and len(result.frames) >= 2
            and len(result.frames) % 2 == 0
        )
        self._shadow_combine_checkbox.setEnabled(available and pairable)
        self._refresh_shadow_merge_option(
            result,
            selection_unavailable=not available and show_unavailable_tooltip,
        )

    def _refresh_shadow_merge_option(
        self,
        result: EntryPreviewResult | None,
        *,
        selection_unavailable: bool = False,
    ) -> None:
        recognized_pairing = bool(
            result is not None
            and result.is_shp
            and result.has_recognized_shp_shadow_layout
        )
        label = self.tr("Merge shadows") if recognized_pairing else self.tr(
            "Force merge shadow frames"
        )
        self._shadow_combine_checkbox.setText(label)
        self._set_export_output_emphasis(
            self._shadow_combine_checkbox,
            self._shp_frame_export_mode,
        )
        self._shadow_combine_checkbox.setAccessibleName(label)
        shadow_color_label = self.tr("Shadow color")
        shadow_color_affects_output = bool(
            self._shp_frame_export_mode
            and (
                self._combine_shp_shadow_frames
                or (
                    recognized_pairing
                    and result is not None
                    and any(
                        frame_number > len(result.frames) // 2
                        for frame_number in self._display_frame_numbers(result)
                    )
                )
            )
        )
        self._shadow_color_button.setText(shadow_color_label)
        self._set_export_output_emphasis(
            self._shadow_color_button,
            shadow_color_affects_output,
        )

        can_pair = bool(
            result is not None
            and result.is_shp
            and len(result.frames) >= 2
            and len(result.frames) % 2 == 0
        )
        if not can_pair:
            tooltip = self.tr(
                "SHP shadow merging requires an even number of frames."
            )
        elif recognized_pairing:
            tooltip = self.tr(
                "Merge the recognized shadow masks beneath their corresponding image frames."
            )
        else:
            tooltip = self.tr(
                "No paired shadow layout is recognized for this SHP. Force-pair the second half with the first half as shadow masks."
            )
        if selection_unavailable:
            tooltip += "\n" + self.tr(
                "Keep both frames in each pair selected to enable shadow merging."
            )
        self._shadow_combine_checkbox.setToolTip(tooltip)

    def _refresh_export_segment_emphasis(self) -> None:
        label = self.tr("Segments...")
        self._shp_segments_button.setText(label)
        self._set_export_output_emphasis(
            self._shp_segments_button,
            self._shp_frame_export_mode,
        )

    def _set_export_output_emphasis(
        self,
        widget: QWidget,
        emphasized: bool,
    ) -> None:
        """Apply opt-in export-impact text color to preview controls and menus."""
        emphasized = bool(emphasized)
        if (
            widget.property(_SHP_EXPORT_OUTPUT_EMPHASIS_PROPERTY)
            != emphasized
        ):
            widget.setProperty(
                _SHP_EXPORT_OUTPUT_EMPHASIS_PROPERTY,
                emphasized,
            )
            style = widget.style()
            style.unpolish(widget)
            style.polish(widget)
            widget.update()
        if isinstance(widget, RoundedMenu):
            for action in widget.actions():
                submenu = action.menu()
                if submenu is not None:
                    self._set_export_output_emphasis(submenu, emphasized)

    def set_shp_export_output_impact_context(
        self,
        *,
        transparent_index_affects_output: bool,
        animation_sequence_affects_output: bool,
        animation_loop_affects_output: bool,
        animation_loop_mode_affects_output: bool,
        animation_loop_mode_supported: bool,
        animation_timing_affects_output: bool,
        game_config_version_affects_output: bool,
    ) -> None:
        self._export_transparent_index_affects_output = bool(
            transparent_index_affects_output
        )
        self._export_animation_sequence_affects_output = bool(
            animation_sequence_affects_output
        )
        self._export_animation_loop_affects_output = bool(
            animation_loop_affects_output
        )
        self._export_animation_loop_mode_affects_output = bool(
            animation_loop_mode_affects_output
        )
        previous_loop_mode = self._effective_animation_loop_mode()
        self._export_animation_loop_mode_supported = bool(
            animation_loop_mode_supported
        )
        if previous_loop_mode != self._effective_animation_loop_mode():
            self._animation_frame_sequence_cache_valid = False
            self._sync_animation_sequence_cursor()
            if self._animation_timer.isActive():
                self._start_animation_timer()
        self._export_animation_timing_affects_output = bool(
            animation_timing_affects_output
        )
        self._export_game_config_version_affects_output = bool(
            game_config_version_affects_output
        )
        self._refresh_export_output_emphasis()

    def set_shp_export_loop_mode_supported(self, supported: bool) -> None:
        supported = bool(supported)
        if supported == self._export_animation_loop_mode_supported:
            return
        previous_loop_mode = self._effective_animation_loop_mode()
        self._export_animation_loop_mode_supported = supported
        if previous_loop_mode != self._effective_animation_loop_mode():
            self._animation_frame_sequence_cache_valid = False
            self._sync_animation_sequence_cursor()
            if self._animation_timer.isActive():
                self._start_animation_timer()
        self._refresh_export_output_emphasis()

    def _refresh_export_output_emphasis(self) -> None:
        export_mode = self._shp_frame_export_mode
        self._palette_label.setText(self.tr("Palette"))
        self._set_export_output_emphasis(self._palette_label, export_mode)
        transparent_label = self.tr("Transparent index")
        transparent_affects_output = bool(
            export_mode and self._export_transparent_index_affects_output
        )
        self._transparent_index_checkbox.setText(transparent_label)
        self._set_export_output_emphasis(
            self._transparent_index_checkbox,
            transparent_affects_output,
        )
        self._transparent_index_checkbox.setAccessibleName(transparent_label)
        self._refresh_animation_sequence_button_label()
        sequence_labels = tuple(
            self.tr(label)
            for _mode, label in _ANIMATION_SEQUENCE_OPTIONS
        )
        for (mode, _label), candidate in zip(
            _ANIMATION_SEQUENCE_OPTIONS,
            sequence_labels,
        ):
            self._animation_sequence_actions[mode].setText(candidate)
        self._animation_sequence_button.set_popup_text_candidates(
            sequence_labels
        )
        loop_mode_labels = {
            ANIMATION_LOOP_IGNORE_SEGMENT: self.tr(
                "Ignore segment loop rules"
            ),
            ANIMATION_LOOP_FOLLOW_SEGMENT: self.tr(
                "Follow segment loop rules"
            ),
        }
        loop_mode_unavailable_tooltip = self.tr(
            "GIF and WebP exports cannot preserve SHP segment loop rules. The export preview uses the selected playback order and repeats the complete sequence when Loop is on."
        )
        for index in range(self._animation_loop_combo.count()):
            mode = str(self._animation_loop_combo.itemData(index))
            mode_supported = (
                mode != ANIMATION_LOOP_FOLLOW_SEGMENT
                or not export_mode
                or self._export_animation_loop_mode_supported
            )
            if isinstance(self._animation_loop_combo.model(), QStandardItemModel):
                item = self._animation_loop_combo.model().item(index)
                if item is not None:
                    item.setEnabled(mode_supported)
                    status_tip = (
                        loop_mode_unavailable_tooltip
                        if not mode_supported
                        else self._animation_loop_status_tips.get(mode, "")
                    )
                    item.setData(status_tip, Qt.ItemDataRole.StatusTipRole)
            label = loop_mode_labels.get(
                mode,
                self._animation_loop_combo.itemText(index),
            )
            self._animation_loop_combo.setItemText(index, label)
            if not isinstance(
                self._animation_loop_combo.model(),
                QStandardItemModel,
            ):
                self._animation_loop_combo.setItemData(
                    index,
                    loop_mode_unavailable_tooltip
                    if not mode_supported
                    else self._animation_loop_status_tips.get(mode, ""),
                    Qt.ItemDataRole.StatusTipRole,
                )
            self._animation_loop_combo.setItemData(
                index,
                QBrush(QColor("#1d4ed8"))
                if (
                    export_mode
                    and self._export_animation_loop_mode_affects_output
                    and mode_supported
                )
                else None,
                Qt.ItemDataRole.ForegroundRole,
            )
        loop_mode_affects_output = bool(
            export_mode and self._export_animation_loop_mode_affects_output
        )
        self._set_export_output_emphasis(
            self._animation_loop_combo,
            loop_mode_affects_output,
        )
        loop_mode_blocker = QSignalBlocker(self._animation_loop_combo)
        self._animation_loop_combo.setCurrentIndex(
            self._animation_loop_combo.findData(
                self._effective_animation_loop_mode()
            )
        )
        del loop_mode_blocker
        if export_mode:
            self._animation_loop_combo.setEnabled(True)
            self._animation_loop_combo.setToolTip(
                loop_mode_unavailable_tooltip
                if not self._export_animation_loop_mode_supported
                else self.tr(
                    "When segment loop rules are missing, the selected playback order is based on SHP container order."
                )
            )
            loop_label = self.tr("Loop")
            self._animation_loop_checkbox.setText(loop_label)
            self._set_export_output_emphasis(
                self._animation_loop_checkbox,
                self._export_animation_loop_affects_output,
            )
            self._animation_loop_checkbox.setEnabled(
                self._export_animation_loop_affects_output
            )
            if self._export_animation_loop_affects_output:
                self._animation_loop_checkbox.setToolTip(
                    self.tr(
                        "Repeat the animation sequence after it reaches the end."
                    )
                )
            else:
                self._animation_loop_checkbox.setToolTip(
                    self.tr("Looping is unavailable for this output format.")
                )
        set_popup_combo_width(
            self._animation_loop_combo,
            tuple(
                self._animation_loop_combo.itemText(index)
                for index in range(self._animation_loop_combo.count())
            ),
        )
        for index in range(self._animation_game_version_combo.count()):
            label = str(
                self._animation_game_version_combo.itemData(index)
            ).upper()
            self._animation_game_version_combo.setItemText(index, label)
            self._animation_game_version_combo.setItemData(
                index,
                QBrush(QColor("#1d4ed8"))
                if export_mode and self._export_game_config_version_affects_output
                else None,
                Qt.ItemDataRole.ForegroundRole,
            )
        self._set_export_output_emphasis(
            self._animation_game_version_combo,
            export_mode and self._export_game_config_version_affects_output,
        )
        set_popup_combo_width(
            self._animation_game_version_combo,
            tuple(
                self._animation_game_version_combo.itemText(index)
                for index in range(self._animation_game_version_combo.count())
            ),
        )
        self._sync_animation_playback_controls()

    def configure_for_shp_frame_export(self) -> None:
        self._shp_frame_export_mode = True
        self._refresh_shadow_merge_option(self._result)
        self._refresh_export_output_emphasis()
        self._exclude_empty_frames_checkbox.setVisible(
            self._result is not None and self._result.is_shp
        )
        self._refresh_export_segment_emphasis()
        self._refresh_empty_frame_filter_option()
        self._export_shp_frames_button.hide()
        self._reflow_preview_controls()
        self.set_active(True)

    def set_exclude_empty_frames(self, enabled: bool) -> None:
        enabled = bool(enabled)
        previous_frame_number = self.current_shp_frame_number()
        if enabled == self._exclude_empty_shp_frames:
            blocker = QSignalBlocker(self._exclude_empty_frames_checkbox)
            self._exclude_empty_frames_checkbox.setChecked(enabled)
            del blocker
            return
        self._exclude_empty_shp_frames = enabled
        blocker = QSignalBlocker(self._exclude_empty_frames_checkbox)
        self._exclude_empty_frames_checkbox.setChecked(enabled)
        del blocker
        self._display_frame_numbers_cache_valid = False
        self._animation_frame_sequence_cache_valid = False
        self._shp_game_cycle_plan_cache_key = None
        self._shp_game_cycle_cursor = None
        self._animation_sequence_cursor = None
        self._animation_sequence_start_frame = None
        result = self._result
        if result is None or not result.is_shp:
            return
        self._sync_segments_dialog_empty_frame_filter(result)
        frame_numbers = self._display_frame_numbers(result)
        if previous_frame_number not in frame_numbers:
            previous_frame_number = frame_numbers[0] if frame_numbers else None
        self._frame_index = (
            frame_numbers.index(previous_frame_number)
            if previous_frame_number is not None
            else 0
        )
        self._populate_frame_choices(result)
        if self._display_frame_count(result) < 2:
            self._animation_timer.stop()
            self._resume_animation_on_activate = False
            self._play_button.setText(self.tr("Play"))
        self._refresh_image()
        self._update_animation_timing_controls()

    def _on_exclude_empty_frames_toggled(self, enabled: bool) -> None:
        self.set_exclude_empty_frames(enabled)
        self.shp_empty_frame_filter_changed.emit(bool(enabled))

    def exclude_empty_frames(self) -> bool:
        return self._exclude_empty_frames_checkbox.isChecked()

    def empty_shp_export_frame_numbers(self) -> tuple[int, ...]:
        result = self._result
        if result is None or not result.is_shp:
            return ()
        return self._empty_shp_output_frame_numbers(result)

    def _refresh_empty_frame_filter_option(self) -> None:
        result = self._result
        available = bool(
            result is not None
            and result.is_shp
            and result.frames
        )
        self._exclude_empty_frames_checkbox.setVisible(available)
        if not available:
            self._exclude_empty_frames_checkbox.setEnabled(False)
            return
        has_empty_frames = bool(
            self._empty_shp_output_frame_numbers(result)
        )
        exclude_empty_label = self.tr("Exclude empty frames")
        self._exclude_empty_frames_checkbox.setText(exclude_empty_label)
        self._set_export_output_emphasis(
            self._exclude_empty_frames_checkbox,
            self._shp_frame_export_mode and has_empty_frames,
        )
        self._exclude_empty_frames_checkbox.setAccessibleName(
            exclude_empty_label
        )
        self._exclude_empty_frames_checkbox.setEnabled(has_empty_frames)
        self._exclude_empty_frames_checkbox.setToolTip(
            (
                self.tr(
                    "Hide SHP frames with no image data from this preview. In the export preview, they are removed from candidates after the start/end range and excluded-frame ranges are applied."
                )
                if self._shp_frame_export_mode
                else self.tr(
                    "Hide SHP frames with no image data from this preview."
                )
            )
            if has_empty_frames
            else self.tr("This SHP has no empty frames to exclude.")
        )

    def _empty_shp_output_frame_numbers(
        self,
        result: EntryPreviewResult,
    ) -> tuple[int, ...]:
        if (
            self._empty_export_frame_cache_result is result
            and self._empty_export_frame_cache_combine_shadows
            == self._combine_shp_shadow_frames
        ):
            return self._empty_export_frame_cache_numbers
        frame_numbers = tuple(
            frame_number
            for frame_number in range(
                1,
                self._base_shp_display_frame_count(result) + 1,
            )
            if shp_export_frame_is_empty(
                result,
                frame_number,
                combine_shadow_frames=self._combine_shp_shadow_frames,
            )
        )
        self._empty_export_frame_cache_result = result
        self._empty_export_frame_cache_combine_shadows = (
            self._combine_shp_shadow_frames
        )
        self._empty_export_frame_cache_numbers = frame_numbers
        return frame_numbers

    def _sync_segments_dialog_empty_frame_filter(
        self,
        result: EntryPreviewResult,
    ) -> None:
        dialog = self._shp_segments_dialog
        if dialog is None or not is_qobject_valid(dialog):
            return
        excluded = (
            self._empty_shp_output_frame_numbers(result)
            if self._exclude_empty_shp_frames
            else ()
        )
        dialog.set_excluded_empty_frame_numbers(excluded)

    def set_shp_frame_filter(
        self,
        frame_numbers: tuple[int, ...],
        *,
        current_frame_number: int | None = None,
    ) -> int | None:
        result = self._result
        if result is None or not result.is_shp:
            return None
        export_frame_count = len(result.frames)
        if self._combine_shp_shadow_frames and export_frame_count % 2 == 0:
            export_frame_count //= 2
        filtered_numbers = tuple(
            dict.fromkeys(
                frame_number
                for frame_number in frame_numbers
                if 1 <= frame_number <= export_frame_count
            )
        )
        previous_frame_number = self.current_shp_frame_number()
        self._shp_frame_filter = filtered_numbers
        self._refresh_shadow_merge_option(result)
        dialog = self._shp_segments_dialog
        if (
            self._shp_frame_export_mode
            and dialog is not None
            and is_qobject_valid(dialog)
        ):
            dialog.set_export_frame_filter(
                filtered_numbers,
                combine_shadow_frames=self._combine_shp_shadow_frames,
            )
        preferred_frame = current_frame_number or previous_frame_number
        display_numbers = self._display_frame_numbers(result)
        if preferred_frame not in display_numbers:
            preferred_frame = display_numbers[0] if display_numbers else None
        self._frame_index = (
            display_numbers.index(preferred_frame)
            if preferred_frame is not None
            else 0
        )
        self._populate_frame_choices(result)
        if self._display_frame_count(result) < 2:
            self._animation_timer.stop()
            self._resume_animation_on_activate = False
            self._play_button.setText(self.tr("Play"))
        self._refresh_image()
        self._update_animation_timing_controls()
        return preferred_frame

    def set_shp_playback_frame_filter(
        self,
        frame_numbers: tuple[int, ...] | None,
    ) -> None:
        result = self._result
        if result is None or not result.is_shp:
            return
        previous_frame_number = self._current_preview_shp_frame_number()
        was_playing = (
            self._animation_timer.isActive()
            or self._resume_animation_on_activate
            or self._shp_segment_filter_paused_playback
        )
        filtered_numbers = None
        if frame_numbers is not None:
            filtered_numbers = tuple(
                dict.fromkeys(
                    frame_number
                    for frame_number in frame_numbers
                    if 1 <= frame_number <= len(result.frames)
                )
            )
        fallback_to_container_order = bool(filtered_numbers)
        if filtered_numbers and self._shp_frame_filter is not None:
            preview_range = set(
                self._to_display_frame_numbers(
                    result,
                    self._shp_frame_filter,
                )
            )
            selected_frames = set(
                self._to_display_frame_numbers(result, filtered_numbers)
            )
            fallback_to_container_order = not preview_range.intersection(
                selected_frames
            )
        elif filtered_numbers:
            fallback_to_container_order = False
        if fallback_to_container_order:
            filtered_numbers = None
        self._shp_playback_frame_filter = filtered_numbers
        # Segment check states are the source of the playback filter.  Do not
        # feed the already display-mapped frame numbers back into the dialog:
        # when shadow frames are merged, that would map them a second time and
        # incorrectly clear a valid segment as outside the preview range.
        display_numbers = self._display_frame_numbers(result)
        preferred_frame = previous_frame_number
        if preferred_frame not in display_numbers:
            preferred_frame = display_numbers[0] if display_numbers else None
        if self._animation_sequence_start_frame not in display_numbers:
            self._animation_sequence_start_frame = None
        self._frame_index = (
            display_numbers.index(preferred_frame)
            if preferred_frame is not None
            else 0
        )
        self._populate_frame_choices(result)
        if self._display_frame_count(result) < 2:
            self._shp_segment_filter_paused_playback = was_playing
            self._animation_timer.stop()
            self._resume_animation_on_activate = False
            self._play_button.setText(self.tr("Play"))
        else:
            self._shp_segment_filter_paused_playback = False
            if was_playing:
                if self._is_active:
                    self._start_animation_timer()
                else:
                    self._resume_animation_on_activate = True
            elif self._animation_timer.isActive():
                self._start_animation_timer()
        self._refresh_image()
        self._update_animation_timing_controls()

    def current_preview_shp_frame_number(self) -> int | None:
        return self._current_preview_shp_frame_number()

    def _current_preview_shp_frame_number(self) -> int | None:
        result = self._result
        if result is None or not result.is_shp:
            return None
        frame_numbers = self._display_frame_numbers(result)
        if not 0 <= self._frame_index < len(frame_numbers):
            return None
        return frame_numbers[self._frame_index]

    def set_preview_shp_frame(self, frame_number: int) -> bool:
        return self._set_preview_shp_frame(
            frame_number,
            mark_playback_start=True,
        )

    def _set_preview_shp_frame(
        self,
        frame_number: int,
        *,
        mark_playback_start: bool,
    ) -> bool:
        result = self._result
        if result is None or not result.is_shp:
            return False
        frame_numbers = self._display_frame_numbers(result)
        try:
            frame_index = frame_numbers.index(frame_number)
        except ValueError:
            return False
        if mark_playback_start:
            self._animation_sequence_start_frame = frame_number
        frame_changed = frame_index != self._frame_index
        self._frame_index = frame_index
        # A segment jump is also a playback-position change when the frame
        # index happens to stay the same (for example after the selection
        # filter has just been rebuilt).  Always invalidate the old sequence
        # cursor so Play starts at the located frame instead of reusing the
        # previous segment's cursor.
        self._sync_animation_sequence_cursor(preserve_cursor=False)
        cycle_plan = self.current_shp_game_cycle_plan()
        self._shp_game_cycle_cursor = (
            cycle_plan.frame_numbers.index(frame_number)
            if cycle_plan is not None
            and frame_number in cycle_plan.frame_numbers
            else None
        )
        if frame_changed:
            blocker = QSignalBlocker(self._frame_picker)
            self._frame_picker.setCurrentIndex(frame_index)
            del blocker
            self._refresh_image()
            self._refresh_animation_config_preview()
            if self._shp_frame_filter is not None:
                self.shp_frame_changed.emit(frame_number)
        self._sync_shp_segments_dialog_current_frame()
        return True

    def _reset_shp_segment_selection(self) -> None:
        self._shp_playback_frame_filter = None
        self._shp_segment_selections = ()
        self._shp_segment_filter_paused_playback = False
        dialog = self._shp_segments_dialog
        if dialog is not None and is_qobject_valid(dialog):
            dialog.set_segments((), 0)

    def _sync_shp_segments_dialog(self, result: EntryPreviewResult) -> None:
        self._shp_segment_selections = tuple(
            selection
            for selection in self._shp_segment_selections
            if selection.segment in result.shp_frame_segments
        )
        selected_frames = tuple(
            sorted(
                {
                    frame_number
                    for selection in self._shp_segment_selections
                    for frame_number in self._to_display_frame_numbers(
                        result,
                        selection.frame_numbers(len(result.frames)),
                    )
                }
            )
        )
        filter_was_active = self._shp_playback_frame_filter is not None
        self._shp_playback_frame_filter = (
            selected_frames if filter_was_active else None
        )
        dialog = self._shp_segments_dialog
        if dialog is not None and is_qobject_valid(dialog):
            dialog.set_object_name(self._preview_object_name)
            if not self._shp_frame_export_mode:
                dialog.set_combine_shadow_frames(
                    self._combine_shp_shadow_frames
                )
            dialog.set_segments(
                result.shp_frame_segments,
                len(result.frames),
                self._shp_segment_selections,
            )
            self.current_shp_game_cycle_plan()
            self._sync_shp_segments_dialog_current_frame()

    def _open_shp_segments_dialog(self) -> None:
        result = self._result
        if (
            result is None
            or not result.is_shp
            or self._shp_segment_open_pending
        ):
            return
        preview_frame_filter = self._shp_playback_frame_filter

        def present_segments() -> None:
            if not self._shp_segment_open_pending:
                return
            self._shp_segment_open_pending = False
            self._shp_segments_button.setEnabled(True)
            try:
                if self._result is result:
                    self._present_shp_segments_dialog(
                        result,
                        preview_frame_filter,
                    )
            finally:
                if progress is not None:
                    progress.finish(show_toast=False)

        progress_controller = self._task_progress_controller
        if progress_controller is None:
            self._present_shp_segments_dialog(result, preview_frame_filter)
            return

        owner = self.window()
        progress = TaskProgressDialog(
            progress_controller,
            self.tr("Loading SHP frame segments"),
            self.tr("Preparing the segment list..."),
            toast_subject=self.tr("SHP frame segments"),
            mode=ProgressMode.INDETERMINATE,
            cancel_callback=lambda: None,
            cancelable=False,
            parent=owner,
        )
        self._shp_segment_open_pending = True
        self._shp_segments_button.setEnabled(False)
        progress.shown.connect(present_segments)
        progress.helper_unavailable.connect(present_segments)
        progress.show()

    def _present_shp_segments_dialog(
        self,
        result: EntryPreviewResult,
        preview_frame_filter: tuple[int, ...] | None,
    ) -> None:
        dialog = self._shp_segments_dialog
        if dialog is None or not is_qobject_valid(dialog):
            dialog = ShpFrameSegmentsDialog(
                self.window(),
                selection_changed=self._on_shp_segment_selection_changed,
                jump_requested=self.set_preview_shp_frame,
                disable_dropdown_wheel=(
                    self._shp_segment_dropdown_wheel_disabled
                ),
                presets_exempt_from_multi_select=(
                    self._shp_segment_presets_exempt_from_multi_select
                ),
                export_filter_mode=self._shp_frame_export_mode,
                export_filter_changed=(
                    self.shp_segment_export_filter_requested.emit
                ),
            )
            dialog.dropdown_wheel_preference_changed.connect(
                self.shp_segment_dropdown_wheel_preference_changed.emit
            )
            dialog.presets_exempt_from_multi_select_preference_changed.connect(
                self.shp_segment_presets_multi_select_preference_changed.emit
            )
            self._shp_segments_dialog = dialog
        dialog.set_object_name(self._preview_object_name)
        if not self._shp_frame_export_mode:
            dialog.set_combine_shadow_frames(
                self._combine_shp_shadow_frames
            )
        dialog.set_segments(
            result.shp_frame_segments,
            len(result.frames),
            self._shp_segment_selections,
        )
        self._shp_playback_frame_filter = preview_frame_filter
        if not self._shp_frame_export_mode:
            self._sync_segments_dialog_empty_frame_filter(result)
        self._shp_segment_selections = dialog.sync_preview_frame_filter(
            preview_frame_filter
        )
        self.current_shp_game_cycle_plan()
        if self._shp_frame_export_mode:
            frame_filter = self._shp_frame_filter
            if frame_filter is None:
                frame_count = len(result.frames)
                if self._combine_shp_shadow_frames and frame_count % 2 == 0:
                    frame_count //= 2
                frame_filter = tuple(range(1, frame_count + 1))
            dialog.set_export_frame_filter(
                frame_filter,
                combine_shadow_frames=self._combine_shp_shadow_frames,
            )
            self._sync_segments_dialog_empty_frame_filter(result)
        dialog.set_current_frame_number(
            self._current_preview_shp_frame_number()
        )
        dialog.position_left_of(self)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def set_shp_segment_dropdown_wheel_disabled(
        self,
        disabled: bool,
    ) -> None:
        self._shp_segment_dropdown_wheel_disabled = bool(disabled)
        dialog = self._shp_segments_dialog
        if dialog is not None and is_qobject_valid(dialog):
            dialog.set_disable_dropdown_wheel(
                self._shp_segment_dropdown_wheel_disabled
            )

    def set_shp_segment_presets_exempt_from_multi_select(
        self,
        enabled: bool,
    ) -> None:
        self._shp_segment_presets_exempt_from_multi_select = bool(enabled)
        dialog = self._shp_segments_dialog
        if dialog is not None and is_qobject_valid(dialog):
            dialog.set_presets_exempt_from_multi_select(
                self._shp_segment_presets_exempt_from_multi_select
            )

    def _on_shp_segment_selection_changed(
        self,
        selections: tuple[ShpFrameSegmentSelection, ...],
        include_other_frames: bool = False,
    ) -> None:
        self._shp_segment_selections = selections
        result = self._result
        if result is None or not result.is_shp:
            self.set_shp_playback_frame_filter(None)
            return
        frame_numbers = {
            frame_number
            for selection in selections
            for frame_number in self._to_display_frame_numbers(
                result,
                selection.frame_numbers(len(result.frames)),
            )
        }
        if include_other_frames:
            covered_frames = {
                frame_number
                for segment in result.shp_frame_segments
                for frame_number in self._to_display_frame_numbers(
                    result,
                    segment.frame_numbers(len(result.frames)),
                )
            }
            frame_numbers.update(
                set(
                    range(
                        1,
                        self._base_shp_display_frame_count(result) + 1,
                    )
                )
                - covered_frames
            )
        self.set_shp_playback_frame_filter(tuple(sorted(frame_numbers)))

    def shp_segment_selections(
        self,
    ) -> tuple[ShpFrameSegmentSelection, ...]:
        return self._shp_segment_selections

    def current_shp_frame_number(self) -> int | None:
        result = self._result
        frame_numbers = (
            self._display_frame_numbers(result)
            if result is not None and result.is_shp
            else ()
        )
        if (
            result is None
            or not result.is_shp
            or self._shp_frame_filter is None
            or not 0 <= self._frame_index < len(frame_numbers)
        ):
            return None
        return frame_numbers[self._frame_index]

    def set_current_shp_frame(self, frame_number: int) -> None:
        result = self._result
        if result is None or not result.is_shp or self._shp_frame_filter is None:
            return
        try:
            frame_index = self._display_frame_numbers(result).index(frame_number)
        except ValueError:
            return
        if frame_index == self._frame_index:
            return
        self._frame_index = frame_index
        blocker = QSignalBlocker(self._frame_picker)
        self._frame_picker.setCurrentIndex(frame_index)
        del blocker
        self._refresh_image()
        self._refresh_animation_config_preview()

    def set_active(self, active: bool) -> None:
        if active == self._is_active:
            return
        self._is_active = active
        if not active:
            self._resume_animation_on_activate = self._animation_timer.isActive()
            if self._resume_animation_on_activate:
                self._animation_timer.stop()
                self._play_button.setText(self.tr("Play"))
            self._resume_media_on_activate = (
                self._media_is_playing()
                or (
                    self._resume_media_on_activate
                    and self._media_player.has_pending_media
                )
            )
            if self._resume_media_on_activate:
                self._pause_media()
            return

        result = self._result
        if (
            self._resume_animation_on_activate
            and result is not None
            and self._display_frame_count(result) > 1
        ):
            self._start_animation_timer()
            self._play_button.setText(self.tr("Pause"))
        self._resume_animation_on_activate = False
        if self._resume_media_on_activate and self._media_play.isEnabled():
            self._resume_media_on_activate = False
            self._play_media()

    def show_document(self, result, encoding: str) -> DecodedDocument:
        return self._document.show_result(result, encoding)

    def prepare_video_surface(self) -> None:
        self._media_player.prepare_video_surface()

    def shp_export_snapshot(
        self,
    ) -> tuple[EntryPreviewResult, int, bool, bool] | None:
        result = self.shp_export_result()
        if result is None:
            return None
        return (
            result,
            self._normalized_palette_index(result, self._palette_index),
            self._transparent_index_is_transparent,
            self._combine_shp_shadow_frames,
        )

    def shp_export_result(self) -> EntryPreviewResult | None:
        result = self._result
        if (
            result is None
            or not result.is_shp
            or not result.frames
            or not result.palettes
        ):
            return None
        return result

    def _prepare_image(self, result: EntryPreviewResult) -> None:
        self._animation_timer.stop()
        self._resume_animation_on_activate = False
        self._frame_index = 0
        self._animation_sequence_cursor = None
        self._animation_sequence_start_frame = None
        self._shp_frame_filter = None
        self._shp_playback_frame_filter = None
        self._shp_segment_selections = ()
        self._shp_segment_filter_paused_playback = False
        self._sync_shp_segments_dialog(result)
        self._palette_manually_selected = False
        is_voxel_model = result.voxel_model is not None
        self._image_view.setVisible(not is_voxel_model)
        self._voxel_view.setVisible(is_voxel_model)
        self._voxel_view_mode_combo.setVisible(is_voxel_model)
        self._animation_controls.setVisible(
            self._supports_animation_playback(result)
        )
        self._animation_game_version_combo.setVisible(
            result.is_shp and self._supports_animation_playback(result)
        )
        self._sync_game_config_version(result)
        self._model_controls.setVisible(is_voxel_model)
        image_notices = tuple(
            self.tr(notice)
            for notice in (result.preview_notice, result.message)
            if notice
        )
        self._image_notice.setText("\n".join(image_notices))
        self._image_notice.setVisible(bool(image_notices))
        self._refresh_shadow_merge_option(result)
        self._refresh_empty_frame_filter_option()
        can_pair_shadow_frames = (
            result.is_shp
            and len(result.frames) >= 2
            and len(result.frames) % 2 == 0
        )
        self._shadow_combine_checkbox.setVisible(result.is_shp)
        self._shadow_combine_checkbox.setEnabled(can_pair_shadow_frames)
        self._shadow_color_button.setVisible(can_pair_shadow_frames)
        self._export_shp_frames_button.setVisible(
            result.is_shp and bool(result.frames) and bool(result.palettes)
        )
        blocker = QSignalBlocker(self._shadow_combine_checkbox)
        self._shadow_combine_checkbox.setChecked(
            can_pair_shadow_frames and self._combine_shp_shadow_frames
        )
        del blocker
        self._populate_frame_choices(result)
        self._play_button.setText(self.tr("Play"))
        self._populate_palette_choices(
            result,
            result.default_palette_index,
            reflow_controls=False,
        )
        if result.voxel_model is not None and result.palettes:
            self._voxel_view.set_model(
                result.voxel_model,
                result.palettes[self._palette_index],
            )
            self._zoom_reset_button.setToolTip(self.tr("Reset VXL view to native scale"))
            self._zoom_level_label.setToolTip(self.tr("Current VXL zoom"))
        else:
            self._zoom_reset_button.setToolTip(self.tr("Reset image size and position to 100%"))
            self._zoom_level_label.setToolTip(self.tr("Current image zoom"))
        self._refresh_image()
        self._update_animation_timing_controls()
        self._reflow_preview_controls()

    def _display_frame_count(self, result: EntryPreviewResult) -> int:
        if result.voxel_model is not None:
            return result.voxel_model.frame_count
        if result.is_shp and (
            self._shp_frame_filter is not None
            or self._shp_playback_frame_filter is not None
            or self._exclude_empty_shp_frames
        ):
            return len(self._display_frame_numbers(result))
        return self._base_shp_display_frame_count(result)

    def _base_shp_display_frame_count(self, result: EntryPreviewResult) -> int:
        if (
            self._combine_shp_shadow_frames
            and result.is_shp
            and len(result.frames) % 2 == 0
        ):
            return len(result.frames) // 2
        return len(result.frames)

    def _to_display_frame_numbers(
        self,
        result: EntryPreviewResult,
        frame_numbers: tuple[int, ...],
    ) -> tuple[int, ...]:
        frame_count = len(result.frames)
        if (
            self._combine_shp_shadow_frames
            and result.is_shp
            and frame_count % 2 == 0
        ):
            half_frame_count = frame_count // 2
            return tuple(
                dict.fromkeys(
                    frame_number
                    if frame_number <= half_frame_count
                    else frame_number - half_frame_count
                    for frame_number in frame_numbers
                    if 1 <= frame_number <= frame_count
                )
            )
        return tuple(
            dict.fromkeys(
                frame_number
                for frame_number in frame_numbers
                if 1 <= frame_number <= frame_count
            )
        )

    def _display_frame_numbers(
        self,
        result: EntryPreviewResult,
    ) -> Sequence[int]:
        if not result.is_shp:
            return range(1, self._display_frame_count(result) + 1)
        if (
            self._display_frame_numbers_cache_valid
            and self._display_frame_numbers_cache_result is result
            and self._display_frame_numbers_cache_frame_filter
            is self._shp_frame_filter
            and self._display_frame_numbers_cache_playback_filter
            is self._shp_playback_frame_filter
            and self._display_frame_numbers_cache_combine_shadows
            == self._combine_shp_shadow_frames
            and self._display_frame_numbers_cache_exclude_empty_shp_frames
            == self._exclude_empty_shp_frames
        ):
            return self._display_frame_numbers_cache
        base_numbers = (
            self._to_display_frame_numbers(result, self._shp_frame_filter)
            if self._shp_frame_filter is not None
            else range(1, self._base_shp_display_frame_count(result) + 1)
        )
        if self._shp_playback_frame_filter is None:
            display_numbers = base_numbers
        else:
            playback_numbers = set(
                self._to_display_frame_numbers(
                    result,
                    self._shp_playback_frame_filter,
                )
            )
            display_numbers = tuple(
                frame_number
                for frame_number in base_numbers
                if frame_number in playback_numbers
            )
        if self._exclude_empty_shp_frames:
            display_numbers = tuple(
                frame_number
                for frame_number in display_numbers
                if not shp_export_frame_is_empty(
                    result,
                    frame_number,
                    combine_shadow_frames=self._combine_shp_shadow_frames,
                )
            )
        self._display_frame_numbers_cache_valid = True
        self._display_frame_numbers_cache_result = result
        self._display_frame_numbers_cache_frame_filter = self._shp_frame_filter
        self._display_frame_numbers_cache_playback_filter = (
            self._shp_playback_frame_filter
        )
        self._display_frame_numbers_cache_combine_shadows = (
            self._combine_shp_shadow_frames
        )
        self._display_frame_numbers_cache_exclude_empty_shp_frames = (
            self._exclude_empty_shp_frames
        )
        self._display_frame_numbers_cache = display_numbers
        return display_numbers

    def _source_frame_index(
        self,
        result: EntryPreviewResult,
        display_index: int,
    ) -> int:
        if result.is_shp and (
            self._shp_frame_filter is not None
            or self._shp_playback_frame_filter is not None
            or self._exclude_empty_shp_frames
        ):
            return self._display_frame_numbers(result)[display_index] - 1
        return display_index

    def _supports_animation_playback(self, result: EntryPreviewResult) -> bool:
        return (
            self._animation_preference_for_result(result) is not None
            and self._display_frame_count(result) > 1
        )

    @staticmethod
    def _animation_preference_for_result(
        result: EntryPreviewResult,
    ) -> str | None:
        if result.is_shp:
            return "shp_animations"
        if result.voxel_model is not None and result.voxel_model.has_hva:
            return "hva_animations"
        return None

    def _auto_play_animation_preference(self, preference: str) -> bool:
        if preference == "hva_animations":
            return self._auto_play_hva_animations
        return self._auto_play_shp_animations

    def _auto_play_animation_for_result(self, result: EntryPreviewResult) -> bool:
        preference = self._animation_preference_for_result(result)
        return (
            preference is not None
            and self._auto_play_animation_preference(preference)
        )

    def _populate_frame_choices(
        self,
        result: EntryPreviewResult,
        *,
        reflow_controls: bool = True,
    ) -> None:
        frame_numbers = self._display_frame_numbers(result)
        blocker = QSignalBlocker(self._frame_picker)
        self._frame_number_model.set_frame_numbers(frame_numbers)
        if frame_numbers:
            self._frame_picker.setCurrentIndex(
                min(max(self._frame_index, 0), len(frame_numbers) - 1)
            )
        else:
            self._frame_picker.setCurrentIndex(-1)
        del blocker
        has_multiple_frames = len(frame_numbers) > 1
        supports_animation_playback = self._supports_animation_playback(result)
        self._frame_label.setVisible(has_multiple_frames)
        self._frame_picker.setVisible(has_multiple_frames)
        self._play_button.setVisible(supports_animation_playback)
        self._animation_sequence_button.setVisible(
            supports_animation_playback
        )
        self._animation_loop_combo.setVisible(
            supports_animation_playback and result.is_shp
        )
        self._animation_loop_checkbox.setVisible(
            supports_animation_playback
        )
        self._shp_segments_button.setVisible(
            result.is_shp and bool(result.frames)
        )
        self._auto_play_animation_checkbox.setVisible(supports_animation_playback)
        self._animation_playback_button.setVisible(supports_animation_playback)
        for mode, action in self._animation_sequence_actions.items():
            action.setChecked(mode == self._animation_sequence_mode)
        selected_action = self._animation_sequence_actions.get(
            self._animation_sequence_mode
        )
        if selected_action is not None:
            self._refresh_animation_sequence_button_label()
        self._sync_animation_sequence_cursor(preserve_cursor=False)
        loop_blocker = QSignalBlocker(self._animation_loop_combo)
        loop_index = self._animation_loop_combo.findData(
            self._effective_animation_loop_mode()
        )
        self._animation_loop_combo.setCurrentIndex(loop_index)
        del loop_blocker
        loop_enabled_blocker = QSignalBlocker(
            self._animation_loop_checkbox
        )
        self._animation_loop_checkbox.setChecked(
            self._animation_loop_enabled
        )
        del loop_enabled_blocker
        animation_preference = self._animation_preference_for_result(result)
        if animation_preference is not None:
            if animation_preference == "hva_animations":
                self._auto_play_animation_checkbox.setToolTip(
                    self.tr("Automatically play HVA animations when previewed")
                )
                self._auto_play_animation_checkbox.setAccessibleName(
                    self.tr("Auto-play HVA animations")
                )
            else:
                self._auto_play_animation_checkbox.setToolTip(
                    self.tr("Automatically play SHP animations when previewed")
                )
                self._auto_play_animation_checkbox.setAccessibleName(
                    self.tr("Auto-play SHP animations")
                )
        blocker = QSignalBlocker(self._auto_play_animation_checkbox)
        self._auto_play_animation_checkbox.setChecked(
            animation_preference is not None
            and self._auto_play_animation_preference(animation_preference)
        )
        del blocker
        if reflow_controls:
            self._reflow_preview_controls()

    def _populate_palette_choices(
        self,
        result: EntryPreviewResult,
        selected_palette_index: int,
        *,
        reflow_controls: bool = True,
    ) -> None:
        self._palette_index = self._normalized_palette_index(
            result,
            selected_palette_index,
        )
        self._palette_tree.setProperty(
            _PALETTE_APPLIED_INDEX_PROPERTY,
            self._palette_index,
        )
        signal_blocker = QSignalBlocker(self._palette_combo)
        self._palette_model.clear()
        grouped_entries: dict[str, list[tuple[int, str, tuple[str, ...]]]] = {}
        cycle_entries: list[tuple[int, QModelIndex]] = []
        palette_display_labels: dict[int, str] = {}
        palette_model_indices: dict[int, QModelIndex] = {}
        selected_item: QStandardItem | None = None
        selected_label = ""
        group_labels = {key: self.tr(label) for key, label in PALETTE_GROUPS}
        use_labels = {key: self.tr(label) for key, label in PALETTE_USE_GROUPS}
        for index, palette in enumerate(result.palettes):
            group = palette.group
            if group == "other" or group not in group_labels:
                group = "game"
            source = palette.source
            if source.startswith("User library: "):
                source = self.tr("User library: {0}").format(source[len("User library: "):])
            elif source.startswith("Game: "):
                source = self.tr("Game: {0}").format(source[len("Game: "):])
            elif source:
                source = self.tr(source)
            palette_name = self.tr("Grayscale") if palette.group == "fallback" else palette.name
            use_categories = tuple(
                category
                for category, _label in PALETTE_USE_GROUPS
                if category != "other" and category in palette.use_categories
            )
            if len(use_categories) > 1:
                palette_name = self.tr("{0} (multiple uses)").format(palette_name)
            label = f"{palette_name} ({source})" if source else palette_name
            palette_display_labels[index] = label
            grouped_entries.setdefault(group, []).append(
                (index, label, use_categories)
            )

        for group, _group_label in PALETTE_GROUPS:
            entries = grouped_entries.get(group)
            if not entries:
                continue
            group_item = QStandardItem(group_labels[group])
            group_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self._palette_model.appendRow(group_item)
            sorted_entries = sorted(
                entries,
                key=lambda entry: (entry[1].casefold(), entry[1]),
            )
            if not self._palette_use_categories_enabled:
                for index, label, _uses in sorted_entries:
                    palette_item = QStandardItem(label)
                    palette_item.setData(index, Qt.ItemDataRole.UserRole)
                    group_item.appendRow(palette_item)
                    item_index = palette_item.index()
                    palette_model_indices.setdefault(index, item_index)
                    cycle_entries.append((index, item_index))
                    if index == self._palette_index:
                        selected_item = palette_item
                        selected_label = label
                continue

            categorized_entries: dict[str, list[tuple[int, str]]] = {}
            for index, label, uses in sorted_entries:
                categories = uses or ("other",)
                for category in categories:
                    categorized_entries.setdefault(category, []).append(
                        (index, label)
                    )
            for category, _label in PALETTE_USE_GROUPS:
                category_entries = categorized_entries.get(category)
                if not category_entries:
                    continue
                category_item = QStandardItem(use_labels[category])
                category_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                group_item.appendRow(category_item)
                for index, label in category_entries:
                    palette_item = QStandardItem(label)
                    palette_item.setData(index, Qt.ItemDataRole.UserRole)
                    category_item.appendRow(palette_item)
                    item_index = palette_item.index()
                    palette_model_indices.setdefault(index, item_index)
                    cycle_entries.append((index, item_index))
                    if index == self._palette_index and selected_item is None:
                        selected_item = palette_item
                        selected_label = label
        self._palette_cycle_entries = cycle_entries
        self._palette_display_labels = palette_display_labels
        self._palette_model_indices = palette_model_indices
        self._palette_tree.expandAll()
        if selected_item is not None:
            selected_index = selected_item.index()
            self._palette_tree.setCurrentIndex(selected_index)
            self._palette_tree.selectionModel().select(
                selected_index,
                QItemSelectionModel.SelectionFlag.ClearAndSelect
                | QItemSelectionModel.SelectionFlag.Rows,
            )
            self._palette_tree.scrollTo(
                selected_index,
                QAbstractItemView.ScrollHint.PositionAtCenter,
            )
        self._palette_combo.set_display_text(selected_label)
        palette_combo_width = set_popup_combo_width(
            self._palette_combo,
            palette_display_labels.values(),
        )
        self._palette_combo.setFixedWidth(
            min(palette_combo_width, _MAX_PREVIEW_PALETTE_COMBO_WIDTH)
        )
        self._palette_tree.setMinimumWidth(0)
        self._palette_tree.resizeColumnToContents(0)
        popup_width = (
            self._palette_tree.columnWidth(0)
            + 2 * self._palette_tree.frameWidth()
            + self._palette_tree.verticalScrollBar().sizeHint().width()
            + 12
        )
        self._palette_tree.setMinimumWidth(
            max(self._palette_combo.width(), popup_width)
        )
        del signal_blocker
        has_palette_choice = len(result.palettes) > 0
        self._palette_label.setVisible(has_palette_choice)
        self._palette_combo.setVisible(has_palette_choice)
        self._palette_use_categories_checkbox.setVisible(has_palette_choice)
        self._palette_help_button.setVisible(has_palette_choice)
        self._palette_combo.setEnabled(len(result.palettes) > 1)
        if reflow_controls:
            self._reflow_preview_controls()

    def set_palette_use_categories_enabled(self, enabled: bool) -> None:
        if self._palette_use_categories_enabled == enabled:
            return
        self._palette_use_categories_enabled = enabled
        blocker = QSignalBlocker(self._palette_use_categories_checkbox)
        self._palette_use_categories_checkbox.setChecked(enabled)
        del blocker
        result = self._result
        if result is not None and result.kind in {"image", "model"}:
            self._populate_palette_choices(result, self._palette_index)

    def set_voxel_view_mode(self, mode: str) -> None:
        if mode not in {
            _VoxelModelView._OBLIQUE_VIEW,
            _VoxelModelView._FREE_ROTATION_VIEW,
        }:
            mode = _VoxelModelView._OBLIQUE_VIEW
        blocker = QSignalBlocker(self._voxel_view_mode_combo)
        index = self._voxel_view_mode_combo.findData(mode)
        if index >= 0:
            self._voxel_view_mode_combo.setCurrentIndex(index)
        del blocker
        self._voxel_view.set_view_mode(mode)

    def _select_voxel_view_mode(self, index: int) -> None:
        mode = self._voxel_view_mode_combo.itemData(index)
        if mode not in {
            _VoxelModelView._OBLIQUE_VIEW,
            _VoxelModelView._FREE_ROTATION_VIEW,
        }:
            return
        self._voxel_view.set_view_mode(mode)
        self.voxel_view_mode_preference_changed.emit(mode)

    def _on_palette_use_categories_toggled(self, enabled: bool) -> None:
        self.set_palette_use_categories_enabled(enabled)
        self.palette_use_categories_preference_changed.emit(enabled)

    @staticmethod
    def _normalized_palette_index(
        result: EntryPreviewResult,
        palette_index: int,
    ) -> int:
        if 0 <= palette_index < len(result.palettes):
            return palette_index
        if 0 <= result.default_palette_index < len(result.palettes):
            return result.default_palette_index
        return 0

    def update_palette_sources(self, result: EntryPreviewResult) -> bool:
        current = self._result
        if (
            current is None
            or current.kind not in {"image", "model"}
            or result.kind != current.kind
        ):
            return False
        selected_palette = None
        if (
            self._palette_manually_selected
            and 0 <= self._palette_index < len(current.palettes)
        ):
            selected_palette = current.palettes[self._palette_index]
        self._result = result
        self._sync_game_config_version(result)
        self._sync_shp_segments_dialog(result)
        if result.is_shp:
            frame_numbers = self._display_frame_numbers(result)
            preferred_frame = self._current_preview_shp_frame_number()
            if preferred_frame not in frame_numbers:
                preferred_frame = frame_numbers[0] if frame_numbers else None
            self._frame_index = (
                frame_numbers.index(preferred_frame)
                if preferred_frame is not None
                else 0
            )
            self._populate_frame_choices(result, reflow_controls=False)
        selected_index = result.default_palette_index
        if selected_palette is not None:
            selected_index = next(
                (
                    index
                    for index, palette in enumerate(result.palettes)
                    if palette == selected_palette
                ),
                result.default_palette_index,
            )
        image_notices = tuple(
            self.tr(notice)
            for notice in (result.preview_notice, result.message)
            if notice
        )
        self._image_notice.setText("\n".join(image_notices))
        self._image_notice.setVisible(bool(image_notices))
        self._populate_palette_choices(
            result,
            selected_index,
            reflow_controls=False,
        )
        self._update_animation_timing_controls()
        if result.voxel_model is not None and result.palettes:
            self._voxel_view.set_palette(result.palettes[self._palette_index])
        else:
            self._refresh_image()
        self._reflow_preview_controls()
        return True

    @property
    def current_result(self) -> EntryPreviewResult | None:
        return self._result

    def show_palette_lookup_failure(self) -> None:
        result = self._result
        if result is None or result.kind not in {"image", "model"}:
            return
        notices = [
            self.tr(notice)
            for notice in (result.preview_notice, result.message)
            if notice and notice != "Checking configured game palettes..."
        ]
        notices.append(
            self.tr("Game palettes could not be loaded; the current palette is shown.")
        )
        self._image_notice.setText("\n".join(notices))

    def _show_palette_selection_help(self) -> None:
        existing_dialog = getattr(self, "_palette_selection_help_dialog", None)
        if existing_dialog is not None and is_qobject_valid(existing_dialog):
            if existing_dialog.isVisible():
                existing_dialog.close()
                return
        dialog = QDialog(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        dialog.destroyed.connect(
            lambda _object=None: setattr(
                self,
                "_palette_selection_help_dialog",
                None,
            )
        )
        self._palette_selection_help_dialog = dialog
        bind_question_mark_popup(self._palette_help_button, dialog)
        dialog.setWindowTitle(self.tr("Palette Selection"))
        dialog.resize(760, 620)
        dialog.setMinimumSize(560, 360)

        def render_stage(stage) -> str:
            detail_arguments = dict(stage.detail_format_arguments)
            details = []
            for index, detail in enumerate(stage.details):
                translated_detail = self.tr(detail)
                arguments = detail_arguments.get(index)
                if arguments is not None:
                    translated_detail = translated_detail.format(*arguments)
                details.append(f"<li>{escape(translated_detail)}</li>")
            return (
                f"<li><b>{escape(self.tr(stage.title))}</b><ul>"
                f"{''.join(details)}</ul></li>"
            )

        stage_items = "".join(
            render_stage(stage) for stage in PALETTE_SELECTION_STAGES
        )
        group_titles = ", ".join(
            f"<code>{escape(self.tr(title))}</code>" for _, title in PALETTE_GROUPS
        )
        use_group_titles = ", ".join(
            f"<code>{escape(self.tr(title))}</code>"
            for _, title in PALETTE_USE_GROUPS
        )
        help_browser = QTextBrowser(dialog)
        install_shape_aware_scrollbars(help_browser)
        help_browser.setOpenExternalLinks(False)
        help_browser.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        help_browser.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        automatic_priority = self.tr(
            QT_TRANSLATE_NOOP(
                "EntryPreviewPane",
                "Automatic selection priority",
            )
        )
        candidate_groups_heading = self.tr(
            QT_TRANSLATE_NOOP(
                "EntryPreviewPane",
                "Candidate list groups, in display order:",
            )
        )
        grayscale_group_note = self.tr(
            QT_TRANSLATE_NOOP(
                "EntryPreviewPane",
                "The first group contains the always-available grayscale palette.",
            )
        )
        group_order_note = self.tr(
            QT_TRANSLATE_NOOP(
                "EntryPreviewPane",
                "The candidate list order is separate from automatic selection priority.",
            )
        )
        use_categories_heading = self.tr(
            QT_TRANSLATE_NOOP(
                "EntryPreviewPane",
                "Use categories, in display order:",
            )
        )
        use_categories_note = self.tr(
            QT_TRANSLATE_NOOP(
                "EntryPreviewPane",
                "Use categories follow Art references and built-in palette rules; candidates without a recognized use appear under Other or Unclassified.",
            )
        )
        multiple_use_note = self.tr(
            QT_TRANSLATE_NOOP(
                "EntryPreviewPane",
                "A palette with more than one identified use appears in every matching category and is marked as multiple uses.",
            )
        )
        help_browser.setHtml(
            f"<p><b>{escape(automatic_priority)}</b></p>"
            f"<ol>{stage_items}</ol>"
            f"<p><b>{escape(candidate_groups_heading)}</b> {group_titles}. "
            f"{escape(grayscale_group_note)} {escape(group_order_note)}</p>"
            f"<p><b>{escape(use_categories_heading)}</b> {use_group_titles}. "
            f"{escape(use_categories_note)} {escape(multiple_use_note)}</p>"
        )
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, dialog)
        close_button = buttons.button(QDialogButtonBox.StandardButton.Close)
        if close_button is not None:
            close_button.setText(self.tr("Close"))
        buttons.rejected.connect(dialog.reject)
        naming_guide = buttons.addButton(
            self.tr("Asset Filename Guide..."),
            QDialogButtonBox.ButtonRole.ActionRole,
        )
        naming_guide.clicked.connect(
            lambda: PaletteNamingGuideDialog(dialog).exec()
        )
        layout = QVBoxLayout(dialog)
        layout.addWidget(help_browser, 1)
        layout.addWidget(buttons)
        dialog.show()
        dialog.raise_()

    def _refresh_image(self) -> None:
        result = self._result
        if result is None:
            return
        image_notices = tuple(
            self.tr(notice)
            for notice in (result.preview_notice, result.message)
            if notice
        )
        empty_frame = False
        no_filtered_frames = False
        try:
            if result.is_shp and result.frames:
                frame_count = self._display_frame_count(result)
                no_filtered_frames = frame_count == 0
                if frame_count > 0:
                    frame_index = min(
                        max(self._frame_index, 0),
                        frame_count - 1,
                    )
                    source_frame_index = self._source_frame_index(
                        result,
                        frame_index,
                    )
                    displayed_frames = [result.frames[source_frame_index]]
                    if (
                        self._combine_shp_shadow_frames
                        and len(result.frames) % 2 == 0
                    ):
                        displayed_frames.append(
                            result.frames[
                                len(result.frames) // 2 + source_frame_index
                            ]
                        )
                    empty_frame = all(
                        frame.is_empty for frame in displayed_frames
                    )
        except (OSError, ValueError) as exc:
            self._frame_notice.clear()
            self._frame_notice.hide()
            self._image_notice.setText("\n".join((*image_notices, str(exc))))
            self._image_notice.show()
            self._image_item.setPixmap(QPixmap())
            self._image_scene.setSceneRect(self._image_item.boundingRect())
            self._update_image_boundary_visibility()
            return
        self._image_notice.setText("\n".join(image_notices))
        self._image_notice.setVisible(bool(image_notices))
        self._frame_notice.setText(
            self.tr("The selected SHP frame is empty and contains no image data.")
            if empty_frame
            else (
                self.tr(
                    "No non-empty SHP frames match the current filters."
                    if self._exclude_empty_shp_frames
                    else "No selected segment frames are in the current preview range."
                )
                if no_filtered_frames
                else ""
            )
        )
        self._frame_notice.setVisible(empty_frame or no_filtered_frames)
        if result.voxel_model is not None:
            self._image_boundary.hide()
            self._image_boundary_shadow.hide()
            self._image_view.hide()
            self._voxel_view.set_frame(self._frame_index)
            self._voxel_view.show()
            return
        self._voxel_view.hide()
        self._image_view.show()
        if result.image is not None:
            image = result.image
        elif result.frames and result.palettes:
            frame_count = self._display_frame_count(result)
            if frame_count <= 0:
                self._image_item.setPixmap(QPixmap())
                self._image_scene.setSceneRect(self._image_item.boundingRect())
                self._update_image_boundary_visibility()
                return
            self._frame_index = min(
                max(self._frame_index, 0),
                frame_count - 1,
            )
            source_frame_index = self._source_frame_index(
                result,
                self._frame_index,
            )
            self._palette_index = self._normalized_palette_index(
                result,
                self._palette_index,
            )
            palette = result.palettes[self._palette_index]
            if (
                self._combine_shp_shadow_frames
                and result.is_shp
                and len(result.frames) % 2 == 0
            ):
                frame = result.frames[source_frame_index]
                shadow = result.frames[
                    len(result.frames) // 2 + source_frame_index
                ]
                image = indexed_shp_frame_with_shadow_image(
                    frame,
                    shadow,
                    palette,
                    transparent_zero=self._transparent_index_is_transparent,
                    shadow_color=self._shp_shadow_color,
                )
            else:
                shadow_mask = (
                    result.is_shp
                    and result.has_recognized_shp_shadow_layout
                    and is_shp_shadow_frame(
                        len(result.frames),
                        source_frame_index + 1,
                    )
                )
                image = indexed_frame_image(
                    result.frames[source_frame_index],
                    palette,
                    transparent_zero=self._transparent_index_is_transparent,
                    shadow_mask=shadow_mask,
                    shadow_color=self._shp_shadow_color,
                )
        else:
            image = QImage()
        pixmap = QPixmap.fromImage(image) if not image.isNull() else QPixmap()
        self._image_item.setPixmap(pixmap)
        self._image_scene.setSceneRect(self._image_item.boundingRect())
        image_bounds = self._image_item.boundingRect()
        if not pixmap.isNull():
            boundary = image_bounds.adjusted(0.5, 0.5, -0.5, -0.5)
            self._image_boundary_shadow.setRect(boundary)
            self._image_boundary.setRect(boundary)
        self._update_image_boundary_visibility()

    def _update_image_boundary_visibility(self) -> None:
        result = self._result
        pixmap = self._image_item.pixmap()
        visible = bool(
            self._asset_boundaries_visible
            and result is not None
            and result.kind == "image"
            and not pixmap.isNull()
        )
        self._image_boundary.setVisible(visible)
        self._image_boundary_shadow.setVisible(visible)

    def _step_image_zoom(
        self,
        steps: float,
        anchor: QPointF | None = None,
    ) -> None:
        zoom = min(
            8.0,
            max(self._MIN_IMAGE_ZOOM, self._image_zoom + steps * 0.1),
        )
        if zoom == self._image_zoom:
            return
        self._apply_image_zoom(zoom, anchor)

    def _apply_image_zoom(
        self,
        zoom: float,
        anchor: QPointF | None = None,
    ) -> None:
        self._default_fit_pending = False
        if self._result is not None and self._result.voxel_model is not None:
            self._voxel_view.set_zoom(zoom)
            self._image_zoom = zoom
            self._sync_image_zoom_controls()
            return
        if anchor is None:
            anchor = QPointF(self._image_view.viewport().rect().center())
        anchor_point = anchor.toPoint()
        image_point = self._image_item.mapFromScene(
            self._image_view.mapToScene(anchor_point)
        )
        scale_factor = zoom / self._image_zoom
        self._image_view.scale(scale_factor, scale_factor)
        mapped_anchor = self._image_view.mapFromScene(
            self._image_item.mapToScene(image_point)
        )
        offset = anchor - QPointF(mapped_anchor)
        scale_x = max(abs(self._image_view.transform().m11()), 0.001)
        scale_y = max(abs(self._image_view.transform().m22()), 0.001)
        self._image_item.moveBy(offset.x() / scale_x, offset.y() / scale_y)
        self._image_zoom = zoom
        self._sync_image_zoom_controls()

    def _zoom_image_at_cursor(self, steps: float, position: QPointF) -> None:
        self._step_image_zoom(steps, position)

    def _reset_image_zoom(self) -> None:
        self._default_fit_pending = False
        self._image_item.setPos(0, 0)
        self._image_scene.setSceneRect(self._image_item.boundingRect())
        self._image_view.resetTransform()
        if self._result is not None and self._result.voxel_model is not None:
            self._voxel_view.reset_view()
            self._image_zoom = self._VXL_DEFAULT_DISPLAY_SCALE
            self._zoom_reset_button.setToolTip(
                self.tr("Reset VXL view to native scale")
            )
        else:
            self._image_zoom = 1.0
            self._image_view.centerOn(self._image_item)
            self._zoom_reset_button.setToolTip(
                self.tr("Reset image to its default size, fitting the preview area up to 100%")
            )
        self._default_fit_pending = True
        self._apply_default_fit()
        self._sync_image_zoom_controls()

    def reset_image_zoom(self) -> None:
        self._reset_image_zoom()

    def _apply_default_fit(self) -> None:
        if (
            not self._default_fit_pending
            or self._result is None
            or self._result.kind not in {"image", "model"}
        ):
            return
        if self._result.voxel_model is not None:
            self._image_zoom = self._VXL_DEFAULT_DISPLAY_SCALE
            self._voxel_view.set_zoom(self._image_zoom)
        else:
            bounds = self._image_item.boundingRect()
            viewport = self._image_view.viewport().size()
            if bounds.width() <= 0 or bounds.height() <= 0:
                self._default_fit_pending = False
                return
            if viewport.width() <= 1 or viewport.height() <= 1:
                self._queue_default_fit()
                return
            self._image_zoom = max(
                self._MIN_IMAGE_ZOOM,
                min(
                    1.0,
                    viewport.width() / bounds.width(),
                    viewport.height() / bounds.height(),
                ),
            )
            if self._image_zoom < 1.0:
                self._image_zoom = max(
                    self._MIN_IMAGE_ZOOM,
                    self._image_zoom * 0.98,
                )
            self._image_view.scale(self._image_zoom, self._image_zoom)
            self._image_view.centerOn(self._image_item)
        self._default_fit_pending = False
        self._sync_image_zoom_controls()

    def _queue_default_fit(self) -> None:
        if self._default_fit_scheduled:
            return
        self._default_fit_scheduled = True
        QTimer.singleShot(0, self._complete_default_fit)

    def _complete_default_fit(self) -> None:
        self._default_fit_scheduled = False
        self._apply_default_fit()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if getattr(self, "_default_fit_pending", False):
            self._queue_default_fit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._reflow_preview_controls()
        if getattr(self, "_default_fit_pending", False):
            self._queue_default_fit()

    def _sync_image_zoom_controls(self) -> None:
        zoom_text = (
            f"{self._image_zoom:.1%}"
            if self._image_zoom < 0.01
            else f"{self._image_zoom:.0%}"
        )
        self._zoom_level_label.setText(zoom_text)
        self._zoom_out_button.setEnabled(self._image_zoom > self._MIN_IMAGE_ZOOM)
        self._zoom_in_button.setEnabled(self._image_zoom < 8.0)

    def _sync_voxel_zoom(self, zoom: float) -> None:
        self._image_zoom = zoom
        self._default_fit_pending = False
        self._sync_image_zoom_controls()

    def _select_frame(self, index: int) -> None:
        result = self._result
        if result is None or not 0 <= index < self._display_frame_count(result):
            return
        self._animation_sequence_start_frame = None
        self._frame_index = index
        self._sync_animation_sequence_cursor(preserve_cursor=False)
        frame_number = self.current_preview_shp_frame_number()
        cycle_plan = self.current_shp_game_cycle_plan()
        self._shp_game_cycle_cursor = (
            cycle_plan.frame_numbers.index(frame_number)
            if cycle_plan is not None
            and frame_number in cycle_plan.frame_numbers
            else None
        )
        self._refresh_image()
        frame_number = self.current_shp_frame_number()
        if frame_number is not None:
            self.shp_frame_changed.emit(frame_number)
        self._update_animation_timing_controls()
        if self._animation_timer.isActive():
            self._animation_interval_phase = 0.0
            self._schedule_next_animation_interval()

    def _select_palette(self, index: QModelIndex) -> None:
        palette_index = index.data(Qt.ItemDataRole.UserRole)
        palette_label = index.data(Qt.ItemDataRole.DisplayRole)
        self._apply_palette_choice(
            palette_index,
            str(palette_label or ""),
            close_popup=True,
            tree_index=index,
        )

    def _step_palette(self, step: int) -> None:
        entries = self._palette_cycle_entries
        if not entries or not step:
            return
        current_tree_index = self._palette_tree.currentIndex()
        current_position = next(
            (
                position
                for position, (_palette_index, tree_index) in enumerate(entries)
                if tree_index == current_tree_index
            ),
            -1,
        )
        if current_position < 0:
            current_position = next(
                (
                    position
                    for position, (palette_index, _tree_index) in enumerate(entries)
                    if palette_index == self._palette_index
                ),
                0,
            )
        target_position = min(
            max(current_position + step, 0),
            len(entries) - 1,
        )
        if target_position == current_position:
            return
        palette_index, target_tree_index = entries[target_position]
        self._apply_palette_choice(
            palette_index,
            self._palette_display_labels[palette_index],
            close_popup=False,
            tree_index=target_tree_index,
        )

    def _apply_palette_choice(
        self,
        palette_index: object,
        palette_label: str,
        *,
        close_popup: bool,
        tree_index: QModelIndex | None = None,
    ) -> None:
        result = self._result
        if (
            result is None
            or not isinstance(palette_index, int)
            or not 0 <= palette_index < len(result.palettes)
        ):
            return
        self._palette_combo.set_display_text(palette_label)
        if tree_index is None or not tree_index.isValid():
            tree_index = self._palette_model_indices.get(palette_index)
        if tree_index is not None and tree_index.isValid():
            self._palette_tree.setCurrentIndex(tree_index)
            self._palette_tree.selectionModel().select(
                tree_index,
                QItemSelectionModel.SelectionFlag.ClearAndSelect
                | QItemSelectionModel.SelectionFlag.Rows,
            )
            if self._palette_tree.isVisible():
                self._palette_tree.scrollTo(
                    tree_index,
                    QAbstractItemView.ScrollHint.PositionAtCenter,
                )
        self._palette_tree.setProperty(
            _PALETTE_APPLIED_INDEX_PROPERTY,
            palette_index,
        )
        self._palette_tree.viewport().update()
        if close_popup:
            self._palette_combo.hidePopup()
        self._palette_manually_selected = True
        if palette_index == self._palette_index:
            return
        self._palette_index = palette_index
        self.shp_export_state_changed.emit()
        palette = result.palettes[palette_index]
        if (
            palette.name != "Grayscale"
            and self._image_notice.text().startswith(
                "No matching palette could be identified;"
            )
        ):
            self._image_notice.clear()
            self._image_notice.hide()
        if result.voxel_model is not None:
            self._voxel_view.set_palette(palette)
            return
        self._refresh_image()

    def _toggle_animation(self) -> None:
        if not self._is_active:
            return
        if self._animation_timer.isActive():
            self._animation_timer.stop()
            self._play_button.setText(self.tr("Play"))
        else:
            result = self._result
            frame_count = (
                self._display_frame_count(result)
                if result is not None
                else 0
            )
            if not self._animation_loop_enabled and frame_count > 1:
                if self._animation_playback_at_end():
                    sequence = self._animation_frame_sequence()
                    if sequence:
                        self._animation_sequence_cursor = 0
                        self._set_current_animation_frame(sequence[0])
            self._start_animation_timer()
            self._play_button.setText(self.tr("Pause"))

    def _toggle_auto_play_preference(
        self,
        preference: str,
        enabled: bool,
    ) -> None:
        result = self._result
        if preference == "animation":
            animation_preference = (
                self._animation_preference_for_result(result)
                if result is not None
                else None
            )
            if animation_preference is None:
                return
            if animation_preference == "hva_animations":
                self._auto_play_hva_animations = enabled
            else:
                self._auto_play_shp_animations = enabled
            if self._supports_animation_playback(result):
                if enabled:
                    if self._is_active:
                        self._start_animation_timer()
                        self._play_button.setText(self.tr("Pause"))
                    else:
                        self._resume_animation_on_activate = True
                else:
                    self._animation_timer.stop()
                    self._resume_animation_on_activate = False
                    self._play_button.setText(self.tr("Play"))
            preference = animation_preference
        else:
            is_video = preference == "video"
            if is_video:
                self._auto_play_video = enabled
            else:
                self._auto_play_audio = enabled
            if (
                result is not None
                and result.kind == "media"
                and result.is_video == is_video
                and (
                    self._media_play.isEnabled()
                    or self._media_player.has_pending_media
                )
            ):
                if enabled:
                    if self._is_active:
                        self._play_media()
                    else:
                        self._resume_media_on_activate = True
                else:
                    self._pause_media()
                    self._resume_media_on_activate = False
        self.auto_play_preference_changed.emit(preference, enabled)

    def _advance_frame(self) -> None:
        result = self._result
        frame_count = self._display_frame_count(result) if result is not None else 0
        if result is None or frame_count < 2:
            self._animation_timer.stop()
            return
        display_numbers = self._display_frame_numbers(result)
        cycle_plan = self.current_shp_game_cycle_plan()
        sequence = self._animation_frame_sequence()
        sequence_cursor = self._sync_animation_sequence_cursor()
        if not sequence or sequence_cursor is None:
            sequence = tuple(display_numbers)
            sequence_cursor = 0
        at_playback_end = sequence_cursor == len(sequence) - 1
        if at_playback_end and not self._animation_loop_enabled:
            self._animation_timer.stop()
            self._play_button.setText(self.tr("Play"))
            return
        next_sequence_cursor = (
            (
                self._animation_repeat_start_index
                if (
                    at_playback_end
                    and self._animation_repeat_start_index is not None
                )
                else 0
            )
            if at_playback_end
            else (sequence_cursor + 1) % len(sequence)
        )
        next_frame_number = sequence[next_sequence_cursor]
        if next_frame_number not in display_numbers:
            self._animation_sequence_cursor = None
            return
        next_frame_index = display_numbers.index(next_frame_number)
        self._animation_sequence_cursor = next_sequence_cursor
        if cycle_plan is not None:
            try:
                self._shp_game_cycle_cursor = (
                    cycle_plan.frame_numbers.index(next_frame_number)
                )
            except ValueError:
                self._shp_game_cycle_cursor = None
        self._frame_index = next_frame_index
        blocked = self._frame_picker.blockSignals(True)
        self._frame_picker.setCurrentIndex(self._frame_index)
        self._frame_picker.blockSignals(blocked)
        self._refresh_image()
        frame_number = self.current_shp_frame_number()
        if frame_number is not None:
            self.shp_frame_changed.emit(frame_number)
        self._update_animation_timing_controls()
        if self._animation_timer.isActive():
            self._schedule_next_animation_interval()

    def _prepare_media(
        self,
        result: EntryPreviewResult,
        *,
        media_ready: bool | None = None,
    ) -> None:
        self._media_started = False
        self._media_canvas.set_video_mode(result.is_video)
        self._media_canvas.set_placeholder_text("")
        self._media_player.setVisible(result.is_video)
        self._media_placeholder.setVisible(not result.is_video)
        self._auto_play_audio_checkbox.setVisible(not result.is_video)
        self._auto_play_video_checkbox.setVisible(result.is_video)
        for button, enabled in (
            (self._auto_play_audio_checkbox, self._auto_play_audio),
            (self._auto_play_video_checkbox, self._auto_play_video),
        ):
            blocker = QSignalBlocker(button)
            button.setChecked(enabled)
            del blocker
        if not result.is_video:
            self._media_canvas.set_placeholder_text(self.tr("WAV audio"))
        self._position.setRange(0, 0)
        self._time.setText(self.tr("00:00 / 00:00"))
        self._media_play.setEnabled(False)
        ready = (
            self._media_player.set_media_data(
                result.media_data,
                result.media_suffix or (".bik" if result.is_video else ".wav"),
            )
            if media_ready is None
            else media_ready
        )
        self._media_play.setEnabled(ready)
        if ready:
            if result.is_video:
                self._show_video_ready_prompt()
            else:
                self._media_player.hide()
                self._media_canvas.set_placeholder_text(self.tr("WAV audio"))
                self._media_placeholder.show()
        elif self._media_player.has_pending_media:
            self._media_player.hide()
            self._media_canvas.set_placeholder_text(
                self.tr("Preparing media playback...")
            )
            self._media_placeholder.show()

    def _show_video_ready_prompt(self) -> None:
        self._media_player.hide()
        self._media_canvas.set_placeholder_text(
            self.tr("Click Play to start the video preview.")
        )
        self._media_placeholder.show()

    def _reset_media(self, *, block_interaction: bool = True) -> None:
        self._animation_timer.stop()
        self._media_canvas.set_video_mode(False)
        self._auto_play_audio_checkbox.hide()
        self._auto_play_video_checkbox.hide()
        self._default_fit_pending = False
        self._resume_animation_on_activate = False
        self._resume_media_on_activate = False
        self._media_started = False
        self._media_play.setEnabled(False)
        self._media_player.hide()
        self._media_player.stop(block_interaction=block_interaction)

    def shutdown(self) -> None:
        self._reset_media(block_interaction=False)
        self._media_player.shutdown()
        self._voxel_view.release_gl_resources()

    def _toggle_media(self) -> None:
        if not self._is_active:
            return
        if self._media_is_playing():
            self._pause_media()
        else:
            self._play_media()

    def _media_is_playing(self) -> bool:
        return self._media_player.is_playing

    def _play_media(self) -> None:
        if self._media_player.has_pending_media:
            self._resume_media_on_activate = True
            return
        if not self._media_play.isEnabled():
            return
        result = self._result
        if result is not None and result.is_video:
            self._media_started = True
            self._media_placeholder.hide()
            self._media_player.show()
        self._media_player.play()

    def _pause_media(self) -> None:
        self._media_player.pause()

    def _sync_vlc_media_controls(self, playing: bool) -> None:
        self._media_play.setText(
            self.tr("Pause") if playing else self.tr("Play")
        )

    def _on_media_ready_changed(self, ready: bool) -> None:
        self._media_play.setEnabled(ready)
        if not ready:
            return
        pending_result = self._pending_transition_media_result
        if pending_result is not None:
            self._finish_media_preview_transition(
                pending_result,
                ready=True,
            )
            return
        result = self._result
        if result is None or result.kind != "media":
            return
        if result.is_video:
            if self._media_started:
                self._media_player.show()
                self._media_placeholder.hide()
            else:
                self._show_video_ready_prompt()
        else:
            self._media_player.hide()
            self._media_canvas.set_placeholder_text(self.tr("WAV audio"))
            self._media_placeholder.show()
        if self._resume_media_on_activate and self._is_active:
            self._resume_media_on_activate = False
            self._play_media()

    def _sync_media_position(self, position: int) -> None:
        if not self._scrubbing:
            blocked = self._position.blockSignals(True)
            self._position.setValue(position)
            self._position.blockSignals(blocked)
        self._update_time_label()

    def _sync_media_duration(self, duration: int) -> None:
        self._position.setRange(0, max(0, duration))
        self._update_time_label()

    def _begin_scrubbing(self) -> None:
        self._scrubbing = True

    def _end_scrubbing(self) -> None:
        self._seek_media(self._position.value())
        self._scrubbing = False

    def _seek_media(self, position: int) -> None:
        if self._scrubbing:
            self._media_player.seek(position)

    def _update_time_label(self) -> None:
        position = self._media_player.position_ms
        duration = self._media_player.duration_ms
        current = max(0, position) // 1000
        duration = max(0, duration) // 1000
        self._time.setText(self.tr('{0} / {1}').format(self._format_time(current), self._format_time(duration)))

    @staticmethod
    def _format_time(seconds: int) -> str:
        return f"{seconds // 60:02d}:{seconds % 60:02d}"

    def _on_vlc_media_error(self, message: str) -> None:
        pending_result = self._pending_transition_media_result
        if pending_result is not None:
            self._finish_media_preview_transition(
                pending_result,
                ready=False,
                error_message=message,
            )
            return
        self._media_started = False
        self._media_play.setEnabled(False)
        self._resume_media_on_activate = False
        self._media_player.hide()
        self._media_canvas.set_placeholder_text(message)
        self._media_placeholder.setVisible(True)
